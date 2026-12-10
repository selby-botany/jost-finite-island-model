"""Command-line interface for simulation, analysis, and run organization.

The `fim` commands parse configuration and options, delegate simulation,
analysis, and persistence to package modules, and report results. The
interface includes `init`, `run`, `stats`, `study`, `experiment`, `object`,
`sweep`, and `update`.
"""

from __future__ import annotations

import argparse
import json
import logging
import pickle
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml

from fim import (
    __version__,
    diagnostics,
    logging_setup,
    paths,
    reanalyze,
    support_bundle,
    update,
)
from fim.cli_objects import add_object_subcommands, command_object
from fim.cli_sweep import add_sweep_subcommands, command_sweep
from fim.config.convergence import BATCH_WIDTH
from fim.config.defaults import DEFAULT_PAIRWISE_MAX_DEMES
from fim.config.expert import expert_template
from fim.convergence.defaults import describe_derived_convergence
from fim.engine import (
    FinalReport,
    default_replicate_concurrency,
    deterministic_run_id,
)
from fim.group_lifecycle import (
    GroupSummary,
    close_experiment,
    close_study,
    experiment_summary,
    reopen_experiment,
    reopen_study,
    study_summary,
)
from fim.model.params import SimulationParams, describe_population
from fim.persistence.artifacts import run_artifact_targets
from fim.persistence.groups import (
    ExperimentManifest,
    StudyManifest,
    add_run_to_study,
    add_study_to_experiment,
    copy_experiment,
    copy_study,
    create_experiment,
    create_study,
    delete_experiment,
    delete_study,
    ensure_default_study,
    list_experiments,
    list_studies,
    preview_experiment_deletion,
    preview_study_deletion,
    resolve_run_directory,
)

# Explicit re-export (not a rename): test/cli/test_cli.py patches
# `cli.write_report` directly to inject a failure at a specific artifact
# boundary, so it must resolve as this module's own attribute under
# mypy strict, not merely an unexported transitive import.
from fim.persistence.report import write_report as write_report  # noqa: PLC0414
from fim.persistence.run_metadata import (
    RunLabels,
    replace_run_metadata,
    run_metadata_path,
    write_run_labels,
)
from fim.persistence.saved_run import replicate_output_directory, save_run
from fim.persistence.tlog_export import DEFAULT_EXPORT_WORKERS, export_trajectory
from fim.termination import sigterm_raises_exit

logger = logging.getLogger(__name__)

STARTER_CONFIG = """\
# Finite island model starter configuration
# N is individuals per deme; ploidy sets gene copies per individual.
# 225 diploid individuals = 450 gene copies.
N: 225
ploidy: diploid
d: 20
m: 0.001
mu: 0.0000003
seed: 20260814
loci:
  - locus_id: 1
    length: 200
initial_allele_count: 2
initial_concentration: 1.0
deme_weighting: equal
convergence_statistic: [D, G_ST]
# `auto` derives burn-in and the generation cap from model parameters.
# Set an integer to choose a fixed value.
convergence_burn_in: auto
precision: 0.01
max_generations: auto
# Number of independent replicates to run.
n_replicates: 200
# Select the execution backend automatically from the configuration.
engine_backend: auto
""" + expert_template()


def load_config(path: Path | str) -> SimulationParams:
    """Load one YAML config file into validated simulation parameters.

    YAML is the plain-text, human-editable file format every
    configuration in this project is written in (see `fim init`'s own
    starter config, below, for a real example) — this function is what
    turns that text file into the fully checked, ready-to-use
    `SimulationParams` object every other part of the program actually
    works with. "Validated" here means every value has already been
    checked for being sensible on its own (a population size cannot be
    negative, a probability must be between 0 and 1, and so on) — by the
    time this function returns successfully, nothing downstream needs to
    re-check any of that.

    Args:
        path: YAML file path.

    Returns:
        Validated immutable parameters.
    """
    return SimulationParams.from_mapping(_read_config_mapping(path))


def _read_config_mapping(path: Path | str) -> Mapping[str, Any]:
    """Read one YAML config file into its raw, unvalidated mapping.

    Shared by `load_config` and `fim run`, which also needs the
    configuration's labels (`name`, `description`, `class`) that
    `SimulationParams.from_mapping` deliberately drops.

    Args:
        path: YAML file path.

    Returns:
        The parsed top-level mapping.

    Raises:
        ValueError: The document's root is not a mapping.
    """
    config_path = Path(path)
    with config_path.open("r", encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)
    if not isinstance(payload, Mapping):
        raise ValueError("configuration root must be a mapping")
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    """Parse command-line arguments and dispatch one operation.

    Expected input, validation, and file-operation errors are reported as
    concise command-line messages with a nonzero status. Unexpected
    exceptions propagate with a traceback.

    Args:
        argv: Arguments excluding the program name, or ``None`` to use
            ``sys.argv``.

    Returns:
        Process-style exit status.
    """
    parser = _parser()
    arguments = parser.parse_args(argv)
    # Applied before logging configuration: `--log-directory` changes
    # where `logging_setup.configure`'s own default log file lands
    # (`20260918-claude-sonnet-5-configurable-storage-root-design.md`,
    # `selby/restricted`, §3). `--preferences-file` is meaningful only
    # to a later GUI launch (`fim.gui.preferences.preferences_file_
    # path`) — accepted and stored here regardless, via a deferred
    # import so a plain `fim run`/`fim init`/... invocation never
    # imports `fim.gui` at all, the same "only pay for it if actually
    # used" discipline `fim.launcher.main`'s own deferred imports
    # already establish.
    if arguments.root is not None:
        paths.set_root_override(Path(arguments.root))
    if arguments.results_directory is not None:
        paths.set_results_directory_override(Path(arguments.results_directory))
    if arguments.log_directory is not None:
        paths.set_log_directory_override(Path(arguments.log_directory))
    if arguments.preferences_file is not None:
        from fim.gui.preferences import set_preferences_file_override  # noqa: PLC0415

        set_preferences_file_override(Path(arguments.preferences_file))
    try:
        if arguments.logging_config is not None:
            logging_setup.apply_logging_config_file(Path(arguments.logging_config))
        else:
            logging_setup.configure(
                arguments.log, logging_setup.parse_log_options(arguments.log_options)
            )
    except (ValueError, OSError, yaml.YAMLError) as error:
        # A malformed `-l`/`-L`/`--logging-config` value is a command-
        # line mistake, exactly like any other `parser.error` case
        # below — `argparse`'s own usage-line-plus-message shape, not a
        # traceback, and not yet routed through the run-the-actual-work
        # `except` block below (logging is not configured until this
        # succeeds, so nothing past this point should run at all).
        parser.error(str(error))
    logger.debug("parsed arguments: %s", arguments)
    try:
        status = _dispatch_command(arguments, parser)
    except (
        ArithmeticError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
        pickle.PicklingError,
        yaml.YAMLError,
    ) as error:
        logger.error("fim %s failed: %s", arguments.command, error)
        print(f"fim: error: {error}", file=sys.stderr)
        return 2
    if status is None:
        parser.error("a command is required")
    return status


def _dispatch_command(
    arguments: argparse.Namespace, parser: argparse.ArgumentParser
) -> int | None:
    """Call whichever command function matches `arguments.command`.

    A dict, not `main`'s own former flat `if`/`elif` chain — six
    commands (once `study`/`experiment` joined `init`/`run`/`stats`/
    `update`) pushed a per-branch chain past this project's own
    configured `PLR0911` limit; a table keeps every command exactly as
    easy to find and add to, with one line and one return in `main`
    itself.

    Returns:
        The called command's exit status, or `None` if `arguments.
        command` matches nothing — unreachable in practice, since
        `_parser`'s own top-level subparsers are `required=True`.
    """
    handlers: dict[str, Callable[[], int]] = {
        "init": lambda: _command_init(arguments),
        # SIGTERM unwinds like ^C, so the run's staging directory is
        # discarded rather than orphaned (`fim.termination`).
        "run": lambda: _terminable(lambda: _command_run(arguments, parser)),
        "study": lambda: _command_study(arguments, parser),
        "experiment": lambda: _command_experiment(arguments, parser),
        "sweep": lambda: command_sweep(arguments, parser),
        "object": lambda: command_object(arguments, parser),
        "stats": lambda: _command_stats(arguments),
        "export": lambda: _command_export(arguments),
        "update": lambda: _command_update(arguments, parser),
        "doctor": lambda: _command_doctor(arguments),
        "support-bundle": lambda: _command_support_bundle(arguments),
    }
    handler = handlers.get(arguments.command)
    return handler() if handler is not None else None


def _command_doctor(arguments: argparse.Namespace) -> int:
    """Print and save a diagnostic report on this computer's setup.

    `fim doctor` — `fim.diagnostics`: the build, the system, every
    location fim writes, the native web view, and a tiny test
    simulation. The report is saved beside `fim.log` unless `--output`
    names a file.

    Returns:
        1 when any check found a problem, so a script can act on it;
        otherwise 0.
    """
    checks = diagnostics.collect(self_test=not arguments.no_self_test)
    text = diagnostics.format_report(checks)
    print(text, end="")
    target = (
        Path(arguments.output)
        if arguments.output is not None
        else diagnostics.default_report_path()
    )
    saved = diagnostics.write_report(text, target)
    logger.info("wrote diagnostic report: %s", saved)
    print(f"Saved this report to {saved}")
    return 1 if diagnostics.has_problem(checks) else 0


def _command_support_bundle(arguments: argparse.Namespace) -> int:
    """Gather logs, diagnostics, and recent run summaries into one zip.

    `fim support-bundle` — `fim.support_bundle`: the zip a botanist
    attaches to a problem report. `--list` prints what would go in
    without writing anything.

    Returns:
        0 once the bundle is written or listed; 2 when `--runs` is
        negative.
    """
    if arguments.runs < 0:
        print("--runs must be 0 or more", file=sys.stderr)
        return 2
    bundle = support_bundle.plan(
        run_count=arguments.runs, self_test=not arguments.no_self_test
    )
    if arguments.list:
        for entry in bundle.entries:
            print(f"{entry.archive_name}  ({entry.size} bytes)")
        for item in bundle.skipped:
            print(f"skipped: {item}")
        return 0
    destination = Path(arguments.output) if arguments.output is not None else None
    saved = support_bundle.create(bundle, destination)
    print(f"Saved the support bundle to {saved}")
    print("Attach this file to an email describing the problem.")
    return 0


def _command_init(arguments: argparse.Namespace) -> int:
    """Write the documented starter configuration.

    `fim init` — writes `STARTER_CONFIG` (a real, complete, ready-to-run
    configuration, defined near the top of this file) to disk exactly as
    written, so a first-time user has a working example to run
    immediately (`fim run` on the file this writes) or to copy and edit,
    rather than starting from an empty file and this project's own
    reference documentation alone.
    """
    output = (
        Path(arguments.output)
        if arguments.output is not None
        else paths.results_directory() / "example-run.yaml"
    )
    if output.exists() and not arguments.force:
        raise ValueError(f"starter config already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(STARTER_CONFIG, encoding="utf-8")
    logger.info("wrote starter config: %s", output)
    print(f"Wrote starter config: {output}")
    return 0


def _command_run(arguments: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Execute one config and write its documented artifacts.

    `fim run CONFIG` — the dispatcher for this project's own two shapes
    of "run a simulation": a single, ordinary run
    (`_command_run_scalar`) whenever the loaded configuration's own
    `n_replicates` is 1 (the default), or a whole batch of independently
    seeded repeats (`_command_run_batch`) whenever it is set higher than
    that — see `fim.engine`'s own docstring for why running several
    repeats of the same configuration is useful in the first place.

    `parser` is threaded through to `_command_run_batch` only to reach
    `parser.error` for a CLI-flag-level mistake (`--workers`/
    `--sequential` combined with a non-`lineal` `engine_backend`) — the
    same "usage: ...\\nfim: error: ..." shape `argparse`'s own built-in
    mutual-exclusion check already gives `--workers`/`--sequential`
    combined with *each other*, rather than the plain `ValueError` this
    module's own `main` already turns into a one-line `fim: error: ...`
    for a *configuration file's* own invalid content (e.g. the
    `n_replicates`/`engine_backend` batch conflict `_command_run_batch`
    itself still raises `ValueError` for). Both land as a clear,
    single-line, non-traceback message and exit status 2 either way;
    which mechanism is used follows whether the mistake is in a
    command-line flag or in the loaded config's own data.

    Once the run itself succeeds, `_record_run_organization` attaches
    any `--name`/`--description`/`--study` given, and the
    configuration's own labels — entirely optional, entirely after the
    fact, and never able to affect the run itself. The labels are read
    and checked (an unknown `class` is an error) before the run starts,
    so a typo costs nothing.
    """
    logger.debug("loading config: %s", arguments.config)
    config = _read_config_mapping(arguments.config)
    params = SimulationParams.from_mapping(config)
    labels = RunLabels.from_config(config)
    if arguments.max_concurrent_replicates is not None:
        # The one CLI flag that overrides a real `SimulationParams` field
        # rather than pure execution mechanics (`--workers`/`--sequential`
        # size or disable a process pool that is not part of `params` at
        # all) -- deliberate, not a precedent for overriding scientific
        # parameters (`N`/`m`/`mu`/etc.) from the command line, which
        # stays config-file-only. `max_concurrent_replicates` is a
        # concurrency/memory-tuning knob for the `"generational"`/
        # `"generational-vector"` batch path
        # (`fim.engine.run_batch`'s own docstring), the closest analogue
        # `--workers` has outside `"lineal"` -- exposing it only as a
        # config-file field while `--workers` got a CLI flag years ago
        # would be the real inconsistency
        # (`20260914-claude-sonnet-5-non-lineal-batch-execution-design.md`,
        # `selby/restricted`, §5.5). `replace` re-runs `SimulationParams.
        # __post_init__`, so this override is validated (rejects a
        # non-positive count, clamps down to `n_replicates` if given
        # larger) exactly like the same field loaded from a config file
        # would be.
        params = replace(
            params, max_concurrent_replicates=arguments.max_concurrent_replicates
        )
    output_directory = (
        Path(arguments.output)
        if arguments.output is not None
        else paths.default_output_directory()
    )
    logger.debug(
        "config loaded: %s, d=%s, m=%s, mu=%s, seed=%s, n_replicates=%s, "
        "output_directory=%s",
        describe_population(params),
        params.d,
        params.m,
        params.mu,
        params.seed,
        params.n_replicates,
        output_directory,
    )
    if params.n_replicates == 1:
        status = _command_run_scalar(
            params,
            output_directory,
            arguments.quiet,
            pairwise_max_demes=arguments.pairwise_max_demes,
        )
    else:
        status = _command_run_batch(params, output_directory, arguments, parser)
    if status == 0:
        _record_run_organization(output_directory, arguments, labels)
    return status


def _record_run_organization(
    output_directory: Path,
    arguments: argparse.Namespace,
    labels: RunLabels | None = None,
) -> None:
    """Attach the run's labels and `--name`/`--description`; always attach a Study.

    Reached only once `output_directory` has actually been published by
    `_command_run_scalar`/`_command_run_batch` (`status == 0`) — a run
    that failed or was interrupted leaves nothing here to attach
    metadata to. `--name`/`--description` remain independently optional
    and do nothing to a plain `fim run` that sets neither (`fim.
    persistence.run_metadata`'s own docstring;
    `20260917-claude-sonnet-5-run-study-experiment-hierarchy-design.md`,
    `selby/restricted`, milestone 1/§9).

    `--study` is no longer optional in its *effect*, only in whether it
    is spelled out: an unset `--study` now attaches to the always-
    present default Study (`ensure_default_study`) rather than leaving
    the run unattached, mirroring `fim.gui.app._attach_finished_run_to_
    study`'s own identical resolution (`20260918-claude-sonnet-5-home-
    tree-reorg-design.md`, `selby/restricted`, §2) — the CLI and GUI
    already converge on this same `add_run_to_study` call, so a run
    made from a terminal is exactly as visible in Home's own tree as
    one made from the GUI, never a silent gap only discoverable by
    counting `results/*/manifest.json` files by hand. Only an
    explicitly-named `--study` prints a confirmation; the implicit
    default attachment stays silent, matching a plain `fim run`'s own
    existing quiet behavior.

    The configuration's labels (`labels`, from `RunLabels.from_config`)
    are written to `metadata.json` unless the run already has one
    (read-only examples design, 2026-10-05, section 1), with `--name`/
    `--description` overriding the matching label for this one run.
    Writing a new sidecar is creation, not an edit, so it works for a
    read-only run too (`write_run_labels`). Only if a sidecar already
    exists do explicit flags fall back to `replace_run_metadata`, the
    edit path, which refuses a read-only run; the configuration's
    labels never overwrite an existing sidecar.

    Args:
        output_directory: The just-published run directory.
        arguments: The parsed `fim run` arguments.
        labels: The configuration's labels, or `None` for none.
    """
    name = arguments.name
    description = arguments.description
    flags_given = name is not None or description is not None
    base = labels if labels is not None else RunLabels()
    merged = RunLabels(
        name=name if name is not None else base.name,
        description=description if description is not None else base.description,
        run_class=base.run_class,
    )
    if not run_metadata_path(output_directory).exists():
        write_run_labels(output_directory, merged)
    elif flags_given:
        replace_run_metadata(output_directory, name=name, description=description)
    if arguments.study is not None:
        study = add_run_to_study(arguments.study, output_directory)
        print(f"Added to study {study.study_id} ({study.run_count} run(s))")
    else:
        add_run_to_study(ensure_default_study().study_id, output_directory)


def _positive_integer(text: str) -> int:
    """Parse a strictly positive integer command-line value.

    Raises:
        argparse.ArgumentTypeError: For anything else, so argparse reports
            the bad value instead of a traceback.
    """
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not an integer") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"{value} is not a positive integer")
    return value


def _command_run_scalar(
    params: SimulationParams,
    output_directory: Path,
    quiet: bool,
    *,
    pairwise_max_demes: int = DEFAULT_PAIRWISE_MAX_DEMES,
) -> int:
    """Execute one scalar run and write its documented artifacts.

    The ordinary "run one simulation" path — every `fim run` invocation
    whose configuration does not set `n_replicates` above 1 reaches this
    function. Produces exactly four files in `output_directory`:
    `trajectory.tlog` (every generation's own full state, for later
    replay or re-analysis — see `fim.reanalyze`), `report.json` (the
    final differentiation statistics, see `fim.engine.FinalReport`),
    `scatter.png` (a plot of the final population), and `manifest.json`
    (this run's own bookkeeping and integrity record).

    Every artifact is built inside a hidden temporary sibling directory
    and published at `output_directory` with one atomic rename, only
    once `trajectory.tlog`, `report.json`, and `scatter.png` are all
    flushed and `manifest.json` — written last, and only then — records
    each of their own checksums, a short fingerprint of each file's
    exact content that later reveals whether it has been altered since
    (`_write_run_artifacts`, and see `fim.paths.atomic_directory`'s own
    docstring for why building everything in a temporary location first,
    then publishing all at once, matters). A run interrupted anywhere
    along the way leaves no trace at `output_directory` at all, rather
    than a partial directory silently indistinguishable from a complete
    one.
    """
    run_id = deterministic_run_id(params)
    logger.info(
        "starting scalar run %s (%s, d=%s, m=%s, mu=%s, seed=%s)",
        run_id,
        describe_population(params),
        params.d,
        params.m,
        params.mu,
        params.seed,
    )
    if not quiet:
        print(
            f"Running {run_id} "
            f"({describe_population(params)}, d={params.d}, m={params.m}, "
            f"mu={params.mu}, seed={params.seed})"
        )
        _print_derived_convergence(params)
    (output,) = save_run(
        params, output_directory, pairwise_max_demes=pairwise_max_demes
    )

    logger.info(
        "run %s finished: %s at generation %s (D=%.6g)",
        run_id,
        output.report["reason"],
        output.report["generation"],
        output.report["D"],
    )
    if not quiet:
        print(
            f"{output.report['reason'].capitalize()}: generation "
            f"{output.report['generation']}, D={output.report['D']:.6g}, "
            f"G_ST={_format_optional(output.report['G_ST'])}"
        )
        _print_window_statistics(params, output.report)
        if not output.report["converged"]:
            _print_cap_note(params, output.report)
        # Only what this run wrote: `_run_artifact_targets` names every
        # artifact a run *can* have (the equilibrium trajectory exists only
        # for an equilibrium-split run).
        for label, path in run_artifact_targets(
            output_directory, history_format=params.history_format
        ).items():
            if path.exists():
                print(f"{label.capitalize():10} -> {path}")
    return 0


def _command_run_batch(
    params: SimulationParams,
    output_directory: Path,
    arguments: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> int:
    """Execute a multi-replicate batch and write its documented artifacts.

    Reached whenever the loaded configuration's own `n_replicates` is
    set above 1 — runs that many independently seeded repeats of the
    identical configuration (see `fim.engine`'s own docstring for why),
    by default using several worker processes at once to run more than
    one replicate's own generations simultaneously (`--workers`/
    `--sequential`, see `_parser`), rather than one replicate fully
    finishing before the next one starts.

    Each replicate gets its own subdirectory keeping the exact four-file
    scalar-run contract; a batch-level ``manifest.json`` (schema-versioned
    and digest-verified, like each replicate's own — `BatchManifest`) and
    ``summary.json`` (each watched statistic's across-replicate
    confidence interval, from `fim.engine.replicate_summary`) sit
    alongside them. The whole tree is built inside one hidden temporary
    sibling directory and published at `output_directory` with a single
    atomic rename (`fim.paths.atomic_directory`), so a batch interrupted at any
    replicate, or between the last replicate and the batch-level
    summary/manifest, leaves no trace at `output_directory` at all.

    Under `max_workers` (parallel, the default), an adaptive
    early stop is only ever applied after a whole
    concurrent worker batch completes (`fim.engine.lineal.run_batch_parallel`),
    so a worker whose replicate is not among the returned results can
    still have fully written its own `replicate-*` directory before the
    stop was decided. `_prune_orphan_replicate_directories` removes any
    such directory before publishing, so the published `replicate-*` set
    always equals `manifest.json`'s `replicate_run_ids` exactly.

    `--workers`/`--sequential` only ever mean anything under
    `engine_backend="lineal"` — they size (or disable) the
    `ProcessPoolExecutor` only `LinealBackend` ever builds
    (`fim.engine.simulate_params`'s own `max_workers` docstring). A
    `"generational"`/`"generational-vector"`/`"auto"` batch runs via
    `fim.engine.run_batch` instead, whose own concurrency/memory control
    is `max_concurrent_replicates` (`--max-concurrent-replicates`,
    below), a genuinely different knob. Given either flag under a
    non-`"lineal"` `engine_backend`, this command exits through
    `parser.error` rather than silently ignoring the flag or running as
    if it had been honored — the same "usage: ...\\nfim: error: ..."
    shape `--workers`/`--sequential`'s own mutual exclusion already uses
    when combined with each other
    (`20260914-claude-sonnet-5-non-lineal-batch-execution-design.md`,
    `selby/restricted`, §5.4). This replaces this function's own earlier
    outright rejection of every non-`"lineal"` batch (`e238699`): the
    underlying capability now exists (`GenerationalBackend`'s own
    `store_factory` support, previous commits in this sequence), so the
    only thing left to guard against is a command-line flag that no
    longer means anything under the chosen backend, not the backend
    choice itself.

    Raises:
        SystemExit: Via `parser.error`, if `--workers` or `--sequential`
            is given alongside a non-`"lineal"` `engine_backend`.
    """
    if params.engine_backend != "lineal" and (
        arguments.workers is not None or arguments.sequential
    ):
        given = "--sequential" if arguments.sequential else "--workers"
        parser.error(
            f"{given} applies only to engine_backend='lineal' (this run "
            f"uses {params.engine_backend!r}) — see "
            "--max-concurrent-replicates for the generational/"
            "generational-vector equivalent concurrency control"
        )
    run_id = deterministic_run_id(params)
    max_workers = (
        None
        if params.engine_backend != "lineal" or arguments.sequential
        else (
            arguments.workers
            if arguments.workers is not None
            else _cpu_count(params.n_replicates)
        )
    )
    logger.info(
        "starting batch run %s %s", run_id, _batch_description(params, max_workers)
    )
    if not arguments.quiet:
        print(f"Running batch {run_id} {_batch_description(params, max_workers)}")
        _print_derived_convergence(params)

    output = save_run(
        params,
        output_directory,
        max_workers=max_workers,
        pairwise_max_demes=arguments.pairwise_max_demes,
    )

    logger.info("batch %s finished: %d replicate(s)", run_id, len(output))
    if not arguments.quiet:
        print(f"Completed {len(output)} replicate(s)")
        for result in output:
            directory = replicate_output_directory(
                output_directory, run_id, result.run_id
            )
            print(f"Replicate  -> {directory}")
        print(f"Summary    -> {output_directory / 'summary.json'}")
        print(f"Manifest   -> {output_directory / 'manifest.json'}")
    return 0


def _command_study(
    arguments: argparse.Namespace, parser: argparse.ArgumentParser
) -> int:
    """Dispatch one `fim study create/add-run/list/delete/copy/close/reopen`.

    Every one of these is a purely local bookkeeping operation on a
    small JSON index file (`fim.paths.studies_directory`) — no engine
    execution involved (`fim.persistence.groups`, `20260917-claude-
    sonnet-5-run-study-experiment-hierarchy-design.md`, `selby/
    restricted`, §5/§9 milestone 2). `parser` is threaded through only
    for the unreachable-in-practice fallthrough below, matching `main`'s
    own defensive final `parser.error` — `study_command` is already
    `required=True` in `_parser`, so `argparse` itself rejects a bare
    `fim study` before this function is ever reached.
    """
    if arguments.study_command == "create":
        study = create_study(
            arguments.name,
            arguments.description,
            documentation=arguments.documentation,
        )
        print(f"Created study {study.study_id}: {study.name}")
        return 0
    if arguments.study_command == "add-run":
        directory = resolve_run_directory(arguments.run)
        study = add_run_to_study(arguments.study_id, directory)
        print(
            f"Added {directory.name} to study {study.study_id} "
            f"({study.run_count} run(s))"
        )
        return 0
    if arguments.study_command == "list":
        _print_studies(list_studies())
        return 0
    if arguments.study_command == "delete":
        return _study_delete(arguments)
    if arguments.study_command == "copy":
        copied = copy_study(arguments.study_id, name=arguments.name)
        print(
            f"Copied study {arguments.study_id} to {copied.study_id}: "
            f"{copied.name} ({copied.run_count} run(s))"
        )
        return 0
    if arguments.study_command in {"close", "reopen"}:
        closing = arguments.study_command == "close"
        study = (close_study if closing else reopen_study)(arguments.study_id)
        verb = "Closed" if closing else "Reopened"
        print(f"{verb} study {study.study_id}: {study.name}")
        return 0
    parser.error("a study subcommand is required")


def _study_delete(arguments: argparse.Namespace) -> int:
    """Run `fim study delete`'s plain, `--dry-run`, and `--keep-runs` forms.

    Split out of `_command_study` only to keep that function's own
    return count under this project's own configured `PLR0911` limit
    (`_dispatch_command`'s own docstring gives the identical precedent)
    -- `--dry-run` and `--keep-runs` are this project's own 2026-10-25
    project review, finding P-1's "print the directories to be
    removed" and a non-destructive alternative to a full delete.
    """
    if arguments.dry_run:
        _print_deletion_preview(preview_study_deletion(arguments.study_id))
        return 0
    deleted = delete_study(arguments.study_id, delete_runs=not arguments.keep_runs)
    if arguments.keep_runs:
        print(f"Deleted study {deleted.study_id}; kept its {deleted.run_count} run(s)")
    else:
        print(f"Deleted study {deleted.study_id} and {deleted.run_count} run(s)")
    return 0


def _format_summary(summary: GroupSummary) -> str:
    """Render a group's derived lifecycle summary as one short phrase.

    Each state with Runs is listed as `count state`, in lifecycle order,
    followed by the planned sweep points that have no Run yet.
    """
    parts = [f"{count} {state}" for state, count in summary.to_dict()["states"].items()]
    if summary.unmaterialized:
        parts.append(f"{summary.unmaterialized} not started")
    return ", ".join(parts) if parts else "empty"


def _print_deletion_preview(directories: Sequence[Path]) -> None:
    """Print `study`/`experiment delete --dry-run`'s own preview, one line each.

    `preview_study_deletion`/`preview_experiment_deletion`'s shared
    report: every directory a real delete would remove, with nothing
    actually removed (this project's own 2026-10-25 project review,
    finding P-1's "print the directories to be removed").
    """
    if not directories:
        print("Would delete no run directories.")
        return
    for directory in directories:
        print(f"Would delete {directory}")


def _print_studies(studies: Sequence[StudyManifest]) -> None:
    """Print one row per Study: id, run count, open/closed, creation, name.

    A plain, fixed-width table — `fim` has no dependency on a terminal
    table-formatting library. An indented second line shows the Study's
    derived lifecycle summary (`fim.group_lifecycle.study_summary`).
    """
    if not studies:
        print("No studies.")
        return
    print(f"{'STUDY_ID':<20}{'RUNS':>6}  {'STATE':<7}{'CREATED':<28}  NAME")
    for study in studies:
        state = "closed" if study.closed else "open"
        print(
            f"{study.study_id:<20}{study.run_count:>6}  {state:<7}"
            f"{study.created_at:<28}  {study.name}"
        )
        print(f"{'':<20}{'':>6}  {_format_summary(study_summary(study))}")


def _command_experiment(
    arguments: argparse.Namespace, parser: argparse.ArgumentParser
) -> int:
    """Dispatch one `fim experiment create/add-study/list/delete/copy/close/reopen`.

    The Experiment-level counterpart to `_command_study`, above —
    identical shape, one level up (`fim.persistence.groups`).
    """
    if arguments.experiment_command == "create":
        experiment = create_experiment(
            arguments.name,
            arguments.description,
            documentation=arguments.documentation,
        )
        print(f"Created experiment {experiment.experiment_id}: {experiment.name}")
        return 0
    if arguments.experiment_command == "add-study":
        experiment = add_study_to_experiment(
            arguments.experiment_id, arguments.study_id
        )
        print(
            f"Added {arguments.study_id} to experiment "
            f"{experiment.experiment_id} ({experiment.study_count} study(ies))"
        )
        return 0
    if arguments.experiment_command == "list":
        _print_experiments(list_experiments())
        return 0
    if arguments.experiment_command == "delete":
        return _experiment_delete(arguments)
    if arguments.experiment_command == "copy":
        copied = copy_experiment(arguments.experiment_id, name=arguments.name)
        print(
            f"Copied experiment {arguments.experiment_id} to "
            f"{copied.experiment_id}: {copied.name} "
            f"({copied.study_count} study(ies))"
        )
        return 0
    if arguments.experiment_command in {"close", "reopen"}:
        closing = arguments.experiment_command == "close"
        action = close_experiment if closing else reopen_experiment
        experiment = action(arguments.experiment_id)
        verb = "Closed" if closing else "Reopened"
        print(f"{verb} experiment {experiment.experiment_id}: {experiment.name}")
        return 0
    parser.error("an experiment subcommand is required")


def _experiment_delete(arguments: argparse.Namespace) -> int:
    """Run `fim experiment delete`'s plain, `--dry-run`, and `--keep-runs` forms.

    `_study_delete`'s own counterpart one level up, split out for the
    identical `PLR0911` reason.
    """
    if arguments.dry_run:
        _print_deletion_preview(preview_experiment_deletion(arguments.experiment_id))
        return 0
    deleted = delete_experiment(
        arguments.experiment_id, delete_runs=not arguments.keep_runs
    )
    kept = " (kept every run)" if arguments.keep_runs else ""
    print(
        f"Deleted experiment {deleted.experiment_id} and "
        f"{deleted.study_count} study(ies){kept}"
    )
    return 0


def _print_experiments(experiments: Sequence[ExperimentManifest]) -> None:
    """Print one row per Experiment, then its derived lifecycle summary."""
    if not experiments:
        print("No experiments.")
        return
    print(f"{'EXPERIMENT_ID':<24}{'STUDIES':>8}  {'STATE':<7}{'CREATED':<28}  NAME")
    for experiment in experiments:
        state = "closed" if experiment.closed else "open"
        print(
            f"{experiment.experiment_id:<24}"
            f"{experiment.study_count:>8}  {state:<7}"
            f"{experiment.created_at:<28}  {experiment.name}"
        )
        summary = _format_summary(experiment_summary(experiment))
        print(f"{'':<24}{'':>8}  {summary}")


def _command_export(arguments: argparse.Namespace) -> int:
    """Export a run's binary trajectory log as the canonical `trajectory.jsonl`.

    A thin wrapper over `fim.persistence.tlog_export.export_trajectory`,
    which checks the log against its manifest, checks the free space, writes
    the file atomically and leaves a receipt with both SHA-256 digests.
    """
    receipt = export_trajectory(
        arguments.trajectory,
        arguments.output,
        workers=arguments.workers,
        overwrite=arguments.force,
    )
    print(
        f"Exported {receipt.generations} generations ({receipt.rows} rows) "
        f"-> {receipt.output}"
    )
    print(f"  {receipt.size} bytes, sha256 {receipt.sha256}")
    print(f"  receipt -> {receipt.receipt}")
    return 0


def _command_stats(arguments: argparse.Namespace) -> int:
    """Recompute statistics from a persisted generation.

    Delegates to `fim.reanalyze.reanalyze_trajectory` (`doc/
    fim-gui-design.md` §12) — the exact algorithm this command has
    always run, extracted so `fim.gui`'s "open an existing run" (§9)
    and animated-trajectory (§8) screens share it rather than a second,
    independently maintained copy.
    """
    trajectory_path = Path(arguments.trajectory)
    manifest_path = Path(arguments.manifest) if arguments.manifest is not None else None
    # `fim.reanalyze.reanalyze_trajectory` logs the "re-analyzing ..." INFO
    # line itself, once, so both this command and every other caller
    # (`fim.gui`'s own re-analysis screens) get it without duplication.
    reanalyzed = reanalyze.reanalyze_trajectory(
        trajectory_path,
        manifest_path=manifest_path,
        generation=arguments.generation,
        differentiation_orders=(
            tuple(float(order) for order in arguments.q) if arguments.q else ()
        ),
    )
    rendered = json.dumps(reanalyzed.report, indent=2, sort_keys=True, allow_nan=False)
    if arguments.output is not None:
        output_path = Path(arguments.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(f"{rendered}\n", encoding="utf-8")
        logger.info("wrote re-analysis report: %s", output_path)
    print(rendered)
    return 0


def _command_update(
    arguments: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> int:
    """Perform the explicit, opt-in release check.

    `fim update --check` — see `fim.update`'s own module docstring for
    the full explanation of what this checks, why `--check` itself is
    required (there is genuinely nothing else `fim update` can do; this
    command never downloads or installs anything), and why this is the
    only network access anywhere in this whole program.
    """
    if not arguments.check:
        parser.error("fim update requires --check")
    logger.info("checking for a newer release (current: %s)", __version__)
    latest_tag, release_url = update.latest_release()
    comparison = update.compare_versions(__version__, latest_tag.removeprefix("v"))
    if comparison < 0:
        logger.info("newer release available: %s", latest_tag)
        print(f"A newer fim release is available: {latest_tag}")
        print(release_url)
    elif comparison == 0:
        logger.info("fim %s is current", __version__)
        print(f"fim {__version__} is current")
    else:
        logger.info(
            "fim %s is newer than the latest release %s", __version__, latest_tag
        )
        print(f"fim {__version__} is newer than the latest release {latest_tag}")
    return 0


def _print_window_statistics(params: SimulationParams, report: FinalReport) -> None:
    """Print the watched statistic(s)' own trailing-window mean and precision.

    `report["D"]` (or whichever statistic was watched) is a single
    generation's own point value — real, but exactly as noisy as one
    stochastic draw is; the trailing-window mean this prints alongside it
    is the average of `window` generations, a materially better estimate
    of the model's own long-run value (see `doc/convergence.md`), whether
    or not it happened to also satisfy the noise-adequacy gate. Printed
    for every watched statistic, converged or capped alike — a capped run
    still has a real, if imprecise, window mean worth reading. The
    watched statistics come from `params`, not `report["converged_on"]`,
    which names only those that passed and is `None` for a capped run.

    Args:
        params: The run's parameters (`convergence_statistic`).
        report: The run's own final report.

    Returns:
        None. Prints nothing for a statistic with no `window_statistics`
        entry (a window shorter than `fim.convergence.window_statistics.
        MINIMUM_NOISE_CHECK_WINDOW`, or `convergence_statistics` an empty
        placeholder — neither reachable from an ordinary CLI run today,
        guarded anyway since this reads a dict `report_for_state` itself
        already documents as sometimes empty).
    """
    names = (
        [params.convergence_statistic]
        if isinstance(params.convergence_statistic, str)
        else list(params.convergence_statistic)
    )
    for name in names:
        stats = report["window_statistics"].get(name)
        if stats is None:
            continue
        precision = "" if stats["noise_adequate"] else ", not yet noise-adequate"
        print(
            f"{name} trailing-window mean: {stats['mean']:.6g} ± "
            f"{stats['standard_error']:.4g} (1 sigma, last {stats['window']:,} "
            f"generations{precision})"
        )


def _print_cap_note(params: SimulationParams, report: FinalReport) -> None:
    """Explain a run that reached its generation cap.

    Args:
        params: The run's configuration.
        report: The run's own final report — read for `window_statistics`,
            so a capped run says not just *that* it never reached the
            requested tolerance but how far off its own best estimate
            still is (see `_print_window_statistics`'s own docstring for
            why that is worth printing even for a capped run).

    Returns:
        None.
    """
    if params.relaxation_time is not None:
        print(
            f"The statistic did not settle within {params.max_generations:,} "
            f"generations; this model needs about "
            f"{params.relaxation_time:,.0f} generations to forget its "
            "starting state"
        )
    names = (
        [params.convergence_statistic]
        if isinstance(params.convergence_statistic, str)
        else list(params.convergence_statistic)
    )
    for name in names:
        stats = report["window_statistics"].get(name)
        if stats is None or stats["noise_adequate"]:
            continue
        print(
            f"{name}'s own trailing-window mean is not yet known to the "
            f"requested tolerance: {stats['mean']:.4g} ± "
            f"{stats['standard_error']:.4g} (1 sigma, last "
            f"{stats['window']:,} generations) against a requested ±"
            f"{params.precision / 2:.4g}"
        )
        projected = stats.get("projected_generations")
        if projected is not None:
            print(
                f"At this precision {name} needs about {projected:,} "
                "generations; more loci or more replicates reach it faster"
            )


def _print_derived_convergence(params: SimulationParams) -> None:
    """Print the derived window and cap, so a long run is not a surprise.

    Args:
        params: The run's configuration.

    A run whose Expert Settings differ from their defaults says so, listing the
    changes, so a number is never read without knowing what shaped it.

    Returns:
        None. Prints nothing when both values were given explicitly and no
        Expert Setting was changed.
    """
    changes = params.expert.changes()
    if changes:
        listed = ", ".join(f"{name}={value}" for name, value in sorted(changes.items()))
        print(f"Expert settings changed: {listed}")
    if not params.auto_derived:
        return
    print(
        describe_derived_convergence(
            burn_in=params.convergence_burn_in or None,
            max_generations=params.max_generations,
            relaxation_time=params.relaxation_time,
            derived=params.auto_derived,
        )
    )


def _batch_description(params: SimulationParams, max_workers: int | None) -> str:
    """Return the batch-run progress line's parameter summary.

    The bracketed concurrency tag only ever describes `LinealBackend`'s
    own `max_workers`/sequential-loop choice — meaningless under any
    other `engine_backend`, which names its own backend instead
    (`max_concurrent_replicates`, `run_batch`'s own real concurrency
    control there, has no CLI-level default worth summarizing the same
    way `_cpu_count()` does for `max_workers`).
    """
    adaptive = (
        f", precision={params.precision:g}"
        if params.batch_precision is not None
        else ""
    )
    if params.engine_backend == "lineal":
        concurrency = "sequential" if max_workers is None else f"{max_workers} workers"
    else:
        concurrency = f"engine_backend={params.engine_backend!r}"
    return (
        f"({describe_population(params)}, d={params.d}, m={params.m}, "
        f"mu={params.mu}, seed={params.seed}, "
        f"n_replicates={params.n_replicates}{adaptive}) "
        f"[{concurrency}]"
    )


def _cpu_count(n_replicates: int) -> int:
    """Return the default parallel worker count for a CLI batch run.

    Used as the default `max_workers` for a batch run when neither
    `--workers` nor `--sequential` is given (see `_parser`) — one
    worker process per available processor core, the same rule of
    thumb most parallel command-line tools use for a sensible default,
    on the theory that using every available core (and no more, which
    would just make separate processes compete with each other for the
    same limited cores) gets the most work done in the least wall-clock
    time. Delegates to `fim.engine.default_replicate_concurrency`
    (`"lineal"`'s own worker processes get the identical, genuine,
    hardware-scaled fan-out benefit `"generational"`'s thread pool
    does), rather than computing `os.cpu_count()` a second, separate
    way — `fim.gui.batch_runner.default_max_workers` does the same.
    """
    return default_replicate_concurrency("lineal", n_replicates, BATCH_WIDTH)


def _terminable(command: Callable[[], int]) -> int:
    """Run `command`, turning the first SIGTERM into `SystemExit(143)`.

    The exit unwinds every `with` block, so `fim.paths.atomic_directory`
    discards an unfinished run's staging directory; a second SIGTERM ends
    the process at once.
    """
    with sigterm_raises_exit():
        return command()


def _format_optional(value: float | None) -> str:
    """Format a statistic, using `undefined` for a missing value."""
    return "undefined" if value is None else f"{value:.6g}"


def _parser() -> argparse.ArgumentParser:
    """Build the parser for the `fim` command and its subcommands."""
    parser = argparse.ArgumentParser(
        prog="fim",
        description="Simulate and analyze the finite island model.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    # Declared once, here, and nowhere else — never repeated on a
    # subcommand's own parser (`doc/fim-logging-design.md` §4: a
    # subparser-level copy would let its own default silently overwrite
    # a value already set from before the subcommand name, an
    # `argparse` `parents=`-sharing gotcha). Must therefore appear
    # before the subcommand: `fim -l debug run CONFIG`, not
    # `fim run CONFIG -l debug`.
    parser.add_argument(
        "-l",
        "--log",
        default="warning",
        metavar="LEVEL",
        help="log level: debug, info, warn, error, or critical (default: warning)",
    )
    parser.add_argument(
        "-L",
        "--log-options",
        metavar="KEY=VALUE[,KEY=VALUE]...",
        help="log configuration overrides (see doc/fim-logging-design.md)",
    )
    parser.add_argument(
        "--logging-config",
        metavar="PATH",
        help=(
            "a logging.config.dictConfig YAML file, used instead of "
            "-l/-L/--log-options entirely (see doc/fim-logging-design.md)"
        ),
    )
    # `--root`/`--results-directory`/`--log-directory`/`--preferences-
    # file` (`20260918-claude-sonnet-5-configurable-storage-root-
    # design.md`, `selby/restricted`): the identical "declared once,
    # here, before the subcommand" placement as `-l`/`-L`, above, for
    # the identical reason -- `fim --root <path> run CONFIG`, not `fim
    # run CONFIG --root <path>`.
    parser.add_argument(
        "--root",
        metavar="PATH",
        help=(
            "default location for both results/ and logs/, unless "
            "--results-directory/--log-directory names one specifically "
            "(or FIM_HOME/FIM_RESULTS_DIRECTORY/FIM_LOG_DIRECTORY)"
        ),
    )
    parser.add_argument(
        "-R",
        "--results-directory",
        metavar="PATH",
        help="where runs/batches/Studies/Experiments are written (see --root)",
    )
    parser.add_argument(
        "--log-directory",
        metavar="PATH",
        help="where fim.log is written (see --root)",
    )
    parser.add_argument(
        "--preferences-file",
        metavar="PATH",
        help=(
            "GUI preferences file for form defaults, presets, and settings; "
            "used when launching graphical mode"
        ),
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    init_parser = subcommands.add_parser(
        "init",
        help="write a starter YAML configuration",
    )
    init_parser.add_argument(
        "--output",
        metavar="PATH",
        help=(
            "config path (default: project-root/results/example-run.yaml; "
            "project-root is your checkout, or your current directory "
            "otherwise)"
        ),
    )
    init_parser.add_argument(
        "--force",
        action="store_true",
        help="replace an existing starter config",
    )

    run_parser = subcommands.add_parser(
        "run",
        help="run a simulation from YAML configuration",
    )
    run_parser.add_argument("config", metavar="CONFIG")
    run_parser.add_argument(
        "-o",
        "--output",
        metavar="DIRECTORY",
        help=(
            "artifact directory (default: project-root/results/"
            "run-TIMESTAMP; project-root is your checkout, or your "
            "current directory otherwise)"
        ),
    )
    run_parser.add_argument(
        "--quiet",
        action="store_true",
        help="suppress progress and artifact messages",
    )
    run_parser.add_argument(
        "--pairwise-max-demes",
        type=_positive_integer,
        default=DEFAULT_PAIRWISE_MAX_DEMES,
        metavar="N",
        help=(
            "save every deme pair's Nei identities (pairwise.json) when the "
            f"run has at most N demes (default: {DEFAULT_PAIRWISE_MAX_DEMES}); "
            "the file grows with N squared, about 52 MB per run at 1024"
        ),
    )
    workers_group = run_parser.add_mutually_exclusive_group()
    workers_group.add_argument(
        "--workers",
        type=int,
        metavar="N",
        help=(
            "batch (n_replicates > 1) worker-process count, engine_backend="
            "'lineal' only (default: the CPU count; ignored for a scalar run)"
        ),
    )
    workers_group.add_argument(
        "--sequential",
        action="store_true",
        help=(
            "run a batch's replicates one at a time instead of in parallel, "
            "engine_backend='lineal' only"
        ),
    )
    run_parser.add_argument(
        "--max-concurrent-replicates",
        type=int,
        metavar="N",
        help=(
            "cap how many replicate lanes are advanced at once under "
            "engine_backend='generational'/'generational-vector' (default: "
            "this machine's CPU count under 'generational', or 8 under "
            "'generational-vector' (no fan-out to feed, so a wider window "
            "buys no throughput); ignored for a scalar run or under "
            "'lineal', which has no such lane concept — see "
            "max_concurrent_replicates in doc/configuration.md); "
            "overrides the loaded configuration for this run only"
        ),
    )
    run_parser.add_argument(
        "--name",
        metavar="NAME",
        help=(
            "short name recorded for this run, once it completes; "
            "overrides the configured name"
        ),
    )
    run_parser.add_argument(
        "--description",
        metavar="TEXT",
        help=(
            "longer description recorded for this run, once it completes; "
            "overrides the configured description"
        ),
    )
    run_parser.add_argument(
        "--study",
        metavar="STUDY_ID",
        help="add this run to an existing study once it completes",
    )

    _add_study_subcommands(subcommands)
    _add_experiment_subcommands(subcommands)
    add_sweep_subcommands(subcommands)
    add_object_subcommands(subcommands)

    stats_parser = subcommands.add_parser(
        "stats",
        help="re-analyze a persisted trajectory",
    )
    stats_parser.add_argument("trajectory", metavar="TRAJECTORY")
    stats_parser.add_argument(
        "--manifest",
        metavar="PATH",
        help="manifest path (default: beside trajectory)",
    )
    stats_parser.add_argument(
        "--generation",
        type=int,
        help="generation to analyze (default: final)",
    )
    stats_parser.add_argument(
        "--q",
        action="append",
        type=float,
        help="also compute Differentiation_q; repeat to sweep q",
    )
    stats_parser.add_argument(
        "-o",
        "--output",
        metavar="PATH",
        help="also write the JSON result",
    )

    export_parser = subcommands.add_parser(
        "export",
        help="write a run's trajectory log as trajectory.jsonl",
        description=(
            "Write the canonical trajectory.jsonl (one JSON object per allele "
            "frequency per generation) from a run's binary trajectory log. "
            "The file can be very large: it is checked against the free "
            "space first, and a receipt with its SHA-256 is written beside it."
        ),
    )
    export_parser.add_argument(
        "trajectory",
        metavar="RUN",
        help="a run directory, or its trajectory.tlog",
    )
    export_parser.add_argument(
        "-o",
        "--output",
        metavar="PATH",
        help="JSON Lines file to write (default: beside the log)",
    )
    export_parser.add_argument(
        "--workers",
        type=_positive_integer,
        default=DEFAULT_EXPORT_WORKERS,
        metavar="N",
        help="processes to format with (default: %(default)s)",
    )
    export_parser.add_argument(
        "--force",
        action="store_true",
        help="replace an existing output file",
    )

    update_parser = subcommands.add_parser(
        "update",
        help="perform an opt-in version check",
    )
    update_parser.add_argument(
        "--check",
        action="store_true",
        help="query the latest GitHub release without downloading",
    )

    _add_support_subcommands(subcommands)
    return parser


def _add_support_subcommands(subcommands: argparse._SubParsersAction[Any]) -> None:
    """Wire `fim doctor` and `fim support-bundle`, the problem-report commands.

    Split out of `_parser` to keep that function under this project's
    configured `PLR0915` statement-count limit.
    """
    doctor_parser = subcommands.add_parser(
        "doctor",
        help="check this computer's setup and save a diagnostic report",
    )
    doctor_parser.add_argument(
        "--output",
        metavar="FILE",
        help="where to save the report (default: logs/doctor-<time>.txt)",
    )
    doctor_parser.add_argument(
        "--no-self-test",
        action="store_true",
        help="skip the tiny test simulation",
    )

    bundle_parser = subcommands.add_parser(
        "support-bundle",
        help="gather logs and diagnostics into one zip for a problem report",
    )
    bundle_parser.add_argument(
        "--output",
        metavar="DIR",
        help="the folder to save the zip in (default: Desktop, else Downloads)",
    )
    bundle_parser.add_argument(
        "--runs",
        type=int,
        default=support_bundle.DEFAULT_RUN_COUNT,
        metavar="N",
        help="how many recent runs to include "
        f"(default: {support_bundle.DEFAULT_RUN_COUNT})",
    )
    bundle_parser.add_argument(
        "--list",
        action="store_true",
        help="list what the bundle would contain, without writing it",
    )
    bundle_parser.add_argument(
        "--no-self-test",
        action="store_true",
        help="skip the tiny test simulation in diagnostics.txt",
    )


def _add_study_subcommands(subcommands: argparse._SubParsersAction[Any]) -> None:
    """Wire `fim study create/add-run/list/delete/copy/close/reopen` subcommands.

    Split out of `_parser` purely to keep that function under this
    project's own configured `PLR0915` statement-count limit — the
    Experiment-level counterpart is `_add_experiment_subcommands`, below.
    """
    study_parser = subcommands.add_parser(
        "study",
        help="organize completed runs into a named study",
    )
    study_subcommands = study_parser.add_subparsers(dest="study_command", required=True)
    study_create_parser = study_subcommands.add_parser(
        "create",
        help="create a new, empty study",
    )
    study_create_parser.add_argument(
        "--name", required=True, help="short human name for the study"
    )
    study_create_parser.add_argument(
        "--description", help="optional one-line description"
    )
    study_create_parser.add_argument(
        "--documentation",
        help="optional longer notes: the study's question, rationale, findings",
    )
    study_add_run_parser = study_subcommands.add_parser(
        "add-run",
        help="add one existing run to a study",
    )
    study_add_run_parser.add_argument("study_id", metavar="STUDY_ID")
    study_add_run_parser.add_argument(
        "run",
        metavar="RUN",
        help="a run directory, a path to its manifest.json, or its run_id",
    )
    study_subcommands.add_parser("list", help="list every study")
    study_delete_parser = study_subcommands.add_parser(
        "delete",
        help="delete a study and every run it references",
    )
    study_delete_parser.add_argument("study_id", metavar="STUDY_ID")
    study_delete_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print which run directories would be deleted; delete nothing",
    )
    study_delete_parser.add_argument(
        "--keep-runs",
        action="store_true",
        help="delete only the study itself; keep every run it referenced",
    )
    study_copy_parser = study_subcommands.add_parser(
        "copy",
        help="copy a study's run list into a new, independent study",
    )
    study_copy_parser.add_argument("study_id", metavar="STUDY_ID")
    study_copy_parser.add_argument(
        "--name", required=True, help="name for the new study"
    )
    study_close_parser = study_subcommands.add_parser(
        "close",
        help="freeze a study's run list; refused while one of its runs is running",
    )
    study_close_parser.add_argument("study_id", metavar="STUDY_ID")
    study_reopen_parser = study_subcommands.add_parser(
        "reopen",
        help="let a closed study's run list change again",
    )
    study_reopen_parser.add_argument("study_id", metavar="STUDY_ID")


def _add_experiment_subcommands(subcommands: argparse._SubParsersAction[Any]) -> None:
    """Wire `fim experiment create/.../copy/close/reopen` onto `subcommands`.

    The Experiment-level counterpart to `_add_study_subcommands`, above.
    """
    experiment_parser = subcommands.add_parser(
        "experiment",
        help="organize studies into a named experiment",
    )
    experiment_subcommands = experiment_parser.add_subparsers(
        dest="experiment_command", required=True
    )
    experiment_create_parser = experiment_subcommands.add_parser(
        "create",
        help="create a new, empty experiment",
    )
    experiment_create_parser.add_argument(
        "--name", required=True, help="short human name for the experiment"
    )
    experiment_create_parser.add_argument(
        "--description", help="optional one-line description"
    )
    experiment_create_parser.add_argument(
        "--documentation",
        help="optional longer notes: the experiment's goal, rationale, findings",
    )
    experiment_add_study_parser = experiment_subcommands.add_parser(
        "add-study",
        help="add one existing study to an experiment",
    )
    experiment_add_study_parser.add_argument("experiment_id", metavar="EXPERIMENT_ID")
    experiment_add_study_parser.add_argument("study_id", metavar="STUDY_ID")
    experiment_subcommands.add_parser("list", help="list every experiment")
    experiment_delete_parser = experiment_subcommands.add_parser(
        "delete",
        help="delete an experiment and every study (and run) it references",
    )
    experiment_delete_parser.add_argument("experiment_id", metavar="EXPERIMENT_ID")
    experiment_delete_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print which run directories would be deleted; delete nothing",
    )
    experiment_delete_parser.add_argument(
        "--keep-runs",
        action="store_true",
        help="delete only the experiment and its studies; keep every run",
    )
    experiment_copy_parser = experiment_subcommands.add_parser(
        "copy",
        help="copy an experiment's study list into a new, independent experiment",
    )
    experiment_copy_parser.add_argument("experiment_id", metavar="EXPERIMENT_ID")
    experiment_copy_parser.add_argument(
        "--name", required=True, help="name for the new experiment"
    )
    experiment_close_parser = experiment_subcommands.add_parser(
        "close",
        help="freeze an experiment's study list; refused while a run is running",
    )
    experiment_close_parser.add_argument("experiment_id", metavar="EXPERIMENT_ID")
    experiment_reopen_parser = experiment_subcommands.add_parser(
        "reopen",
        help="let a closed experiment's study list change again",
    )
    experiment_reopen_parser.add_argument("experiment_id", metavar="EXPERIMENT_ID")


if __name__ == "__main__":
    raise SystemExit(main())
