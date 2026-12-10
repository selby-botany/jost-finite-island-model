# Changelog

All notable changes to this project are documented in this file. The format is
based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Crash reports.** An unexpected error, in any thread, now writes a
  `crash-*.txt` report beside `fim.log`. The report starts with the
  version, platform, and paths, followed by the full traceback, so a
  failure leaves evidence even when there is no console to show it,
  such as a double-clicked Windows launch. On macOS and Linux, native
  faults are also recorded, in `native-faults.log`. See
  [crash reports](doc/fim-logging-design.md#61-crash-reports-and-native-faults).
- **`fim doctor`.** Checks this computer's setup and saves a report
  beside `fim.log`: version and platform, processor emulation, whether
  every location fim writes is writable and has free space, OneDrive,
  the native web view (WebView2 and .NET Framework on Windows,
  WebKitGTK on Linux), a tiny test simulation, and earlier crash
  reports. Exits with status 1 when it finds a problem. See
  [check this computer's setup](doc/usage.md#check-this-computers-setup).
- **`fim support-bundle`.** Saves one zip file to attach to a problem
  report, on the Desktop by default: the `fim doctor` report, `fim.log`,
  recent crash reports, the desktop app's settings, and the settings
  and summary results of the 5 most recent runs. Trajectories, images,
  and files over 2 MiB are left out, and the home folder's path is
  shown as `~`. `--list` shows the contents without writing anything.
  See [gather files for a problem report](doc/usage.md#gather-files-for-a-problem-report).
- **Problem-report tools in the Help menu.** **Diagnostics…** shows the
  `fim doctor` report with a copy button. **Create support bundle…**
  lists the files, saves the zip, and opens its folder. **Open log
  folder** opens the folder holding `fim.log` and crash reports. **Copy
  version info** copies one line naming the version and platform.
  **About fim** now shows where results, logs, and preferences are kept.
  See [report a problem](doc/gui/troubleshooting.md#report-a-problem).
- **Safe mode.** Hold Shift while the desktop app starts (Windows and
  macOS), or use `--safe-mode` or `FIM_SAFE_MODE=1`, to open it with
  default settings. The saved settings, including a changed storage
  location, are neither used nor changed, and a banner says safe mode
  is on. See
  [safe mode](doc/gui/troubleshooting.md#start-with-default-settings-safe-mode).
- **Diagnostic logging in Settings.** **Detailed (for a problem
  report)** records DEBUG lines in `fim.log`, at once and at every
  launch, without setting an environment variable. The field is
  read-only while `FIM_LOG_LEVEL`, `FIM_LOG_OPTIONS`,
  `FIM_LOGGING_CONFIG`, or `--logging-config` sets logging. See
  [settings](doc/gui/settings.md#startup-and-display).
- **Open a configuration file by dropping it onto fim.** A single
  `.yaml` file argument (`fim lou-config.yaml`, `fim-gui lou-config.yaml`,
  a file dropped onto the Windows executable, or **Open with**) now opens
  the file in Configure, instead of failing as an unknown command. See
  the [usage guide](doc/usage.md#desktop-gui-fim-gui).
- **Error messages stay on screen on Windows.** When `fim.exe` is
  started from File Explorer (double-clicked, a file dropped onto it, or
  **Open with**) and stops with an error, its window now waits for
  **Enter** instead of closing with the message still on it. A window
  shared with Command Prompt, PowerShell, or Windows Terminal is
  unaffected.
- **A message when the desktop app stops unexpectedly.** Instead of a
  window that never appears, fim now shows a dialog naming its crash
  report and asking you to send it, with an option to open the report's
  folder (Windows) or reveal it in Finder (macOS). See
  [if fim stops unexpectedly](README.md#if-fim-stops-unexpectedly).
- **Startup milestones in `fim.log`.** Each launch now logs its version,
  platform, and the front end it started, and the desktop app logs each
  startup step through to the page reaching Python. The file handler now
  records INFO and above by default (`-l` still sets the terminal's
  level, and `-L file_level=` still overrides the file's), so the log of
  a launch that never showed a window names the step that failed. See
  the [logging design](doc/fim-logging-design.md#41--l--log-level).
- **GUI-first desktop Help.** Help now opens a topic list instead of the
  command-line reference. A new [desktop app guide](doc/gui/README.md)
  covers each screen, with an
  [implementation conventions](doc/gui/conventions.md) page that states
  the choices to check before comparing results with published values
  (units of `N`, the migration convention, generation order, estimands,
  stopping). The convergence, saved-run, migration-convention,
  differentiation-measure, and Nei-distance documents are now bundled
  offline. Help has its own Back and Forward, **Return to work**,
  **Help for** the current screen, offline section search, and recovery
  when a page fails to load. **F1** opens the focused Configure field's
  configuration-reference entry, or the visible screen's topic. The Help
  menu's **Usage guide** item is now **Desktop help**, and the command
  reference is **Command-line reference**. See the
  [GUI-first help design](doc/fim-gui-help-design.md).
- **GUI runs are resumable Run objects.** Starting from **Run simulation**
  creates a saved Run object, associates completed results with the selected
  Study, and exposes pause/resume from the same document. Matching completed
  Run objects are reused rather than recomputed.
- **Concurrent desktop jobs with CPU and memory safeguards.** Jobs run in
  separate child processes and share a configurable worker budget. Settings
  control child priority and the CPU and memory reserves. The app asks before
  a start that is estimated to cross the memory reserve and warns when
  available memory later falls below it, with a Pause action for each job.
- **`dear-nolan-high` now validates the approach from founders, as the
  default adaptive batch.** The worked example evolves the ordinary
  seeded two-allele founder population instead of starting at a prepared
  equilibrium, and runs like every other default-batch example rather
  than a fixed single run: the batch stopped at 10 replicates with mean
  `G_ST` 0.02193 ± 0.00004 and mean `D` 0.9016 ± 0.0055, matching the
  published targets. A separate functional test
  (`test/validation/test_dear_nolan_founder.py`) evolves the same
  population as one fixed-horizon, fixed-seed 5000-generation run and
  checks both published values in the final state and the trailing
  window; it pins its own horizon since the example itself no longer
  pins one. The derived-start stationarity test remains separate and
  internal, under its original name and fixed-point bands, and now uses
  `auto` to avoid paying lineal-engine latency when Numba is available.

- **Source-line links in generated references.** API and test-suite headings
  now link modules, classes, functions, methods, tests, and documented data
  to their Python declarations on GitHub, preserving section anchors.
  Links adapt to custom output locations; freshness checks render beside
  the committed references to retain identical relative paths.
- **Independent documents in the desktop GUI.** Open configurations, saved
  runs, completed results, and studies side by side. Switching documents
  preserves each document's state without stopping its work; closing one
  uses the save/discard and job controls already provided by its close
  guard. New, close, and tab-cycling shortcuts are available from the
  keyboard and File menu. Close other tabs and Close all results are
  available from the File menu and each tab's context menu; a notice appears
  above 12 open documents.

- **The benchmark tools share the sweep layer's axes and grid.**
  `dev/bin/benchmark-engines` reads `--values` through the sweep layer, so a
  value that does not fit its axis (a fractional deme count, a repeated value)
  is refused up front with the sweep's own message, and `generate-heatmap-queue`
  takes its (locus length, d) grid from `fim.sweep.enumerate_values`. Execution
  stays separate. The documentation says where the boundary is.

- **`fim sweep compact`: make a finished sweep smaller.** Reduces the points of
  a sweep to tapered logs or to statistics only after the fact (`--to`), leaving
  chosen points alone (`--keep corners`, `every=K`, `none`), with `--dry-run`. No
  reported number changes, manifests are rewritten with the new settings and
  digests, a run shared with another study is refused unless `--all-studies`,
  and a repeat does nothing.

- **Choose what a sweep keeps: `--recording`, `--keep-last`, `--history`.** A
  sweep file's `recording:` block (or the flags of `fim sweep plan` and `run`, or
  the Keep choice in the Sweep dialog) sets each point's trajectory level (full,
  thinned, tapered, statistics), the number of recent generations kept in full,
  whether burn-in frames are kept, and the statistic history (compact by default
  in a sweep, exact on request). `plan` prints the disk every level would take
  side by side; a sweep whose estimate for its level reaches 50 GB needs
  `--yes` (`--confirm-disk` changes the limit). The cost probe now also measures
  the files a point always writes.

- **`trajectory_retention: statistics`, and reuse that knows what a run kept.**
  A statistics-only run keeps no trajectory log: it holds its report, scatter
  plot, deme-pair statistics and a decimated statistic history (`history.json`,
  at most 2,048 generations), and the app opens it as a report. A sweep reuses a
  point only if its existing run kept at least what is asked (full serves every
  level; tapered serves a smaller `trajectory_keep_last` and statistics; an
  exact history serves a compact one), and a recomputed point is compared with
  the old run on the artifacts both kept the same way. `fim sweep` plans mark
  only the points that can be reused.

- **A compact statistic history: `history_format: compact`.** Writes
  `convergence.fhist` in place of `convergence.jsonl`: each value is rounded to
  a fixed step of about one hundredth of `precision` and the differences
  between generations are packed and compressed. A real 355,470-generation
  replicate takes 0.32 MB instead of 25.4 MB (79 times smaller), every value is
  within 0.000015 of the one computed at the default precision, and reading it
  back is about 15 times faster. `report.json`, `summary.json` and every
  reported number are unaffected. The setting is outside a run's identity.

- **Tapered trajectory storage: `trajectory_retention: tapered`.** Keeps the
  last `trajectory_keep_last` generations (1,000 by default) in full and thins
  the past by a stride that doubles with its distance from the end, so the
  number of frames grows with the logarithm of a run's length: 355,470
  generations of a real replicate keep 9,012 frames, 9.2 MB becomes 0.47 MB.
  Generation 0 and the last burn-in generation stay; the other burn-in frames
  are dropped unless `trajectory_keep_burn_in: true`. The settings are outside a
  run's identity and are recorded in `manifest.json` only for a tapered run.
  A batch cuts each replicate's log down the moment that replicate stops, so
  it holds the full logs of only the replicates still running; a single run is
  cut down when it is published.

- **A "How each point got there" view on the sweep results card.** Draws the
  statistic against generation, one curve per value of the "Curves by" axis,
  with the interval of the mean, the burn-in end, the stretch where fewer than
  half the replicates are still running, the health of the point and, on
  request, the closed-form value. Opening a study that holds a sweep with the
  pooling call is now refused, since pooling would blend points that differ on
  purpose.

- **`fim sweep trajectories`.** Writes how each point of a sweep approached
  equilibrium as CSV: at most 512 generations per point, with the mean over the
  replicates still running, its interval, the spread and how many replicates
  contribute. The size does not depend on how long the runs were; a disposable
  cache makes the second read fast.

- **More parameters, any number of axes, and a choice of grid or together in
  the Sweep dialog.** The parameter menu lists the common parameters, then
  **More parameters** (every other scalar setting); add as many axes as
  there are parameters; **Combine the axes** picks every combination or values
  taken together. The results card still draws two axes at a time.

- **A `Nm` axis (migrants per deme per generation).** A sweep can vary `Nm`
  instead of `m`, alone or with `N`, to hold the number of migrants fixed as
  population size changes. `N` counts individuals per deme, as everywhere
  else; the plan shows the `m` it worked out and the stored sweep records the
  convention.

- **`zip` and `list` sweeps, and a points file.** Besides the full grid, a
  sweep can advance its axes together (`strategy: zip`) or run a hand-picked
  set of points (`points:` in the sweep file, or `points_file: design.csv`),
  which is also how a Latin hypercube or Sobol design is run. A sweep of more
  than 5,000 points stores a fingerprint and the count, not the list. Stored
  sweeps now carry `spec_version` 2; version 1 is still read.

- **Any scalar setting can be a sweep axis, and `fim sweep keys`.** A sweep can
  vary `n_loci`, `locus_lengths`, `initial_allele_count`, `mutation_model`,
  `migrant_sampling`, `ploidy`, `precision` and every other setting that is one
  number, word or on/off switch, not only the six it offered. `fim sweep keys`
  lists them with their types and legal values. Settings that are lists or
  groups, and `seed`, are refused with the reason.
- Bundled statistics reference with formulas, interpretation, and links to
  mathematical guides, Python API entries, and source. Statistic names in
  desktop tables and the Help menu open this reference without a network
  connection. Help navigation preserves trajectory visibility.

- Neutral, current-state documentation and help text across scientific
  guides, operational references, worked examples, and command-line help.

- **Retry failed and Recompute all on Home.** A study that holds a sweep shows
  **Retry failed (N)** while any point has failed, and **Recompute all…**
  (after a confirmation) once it has results. They are the desktop app's
  `fim sweep resume --retry-failed` and `--rerun`.

- **A sweep's fingerprint, its sweep file, and `fim sweep verify`.** `plan`
  prints a digest of the experiment; `fim sweep spec STUDY_ID` writes the sweep
  file that regenerates a study (the same digest); `fim sweep verify STUDY_ID`
  recomputes every finished point, says in one line whether each matched its
  stored result bit for bit, and records the verdict. The export's sidecar now
  carries the digest, the last verification, and each point's seed, engine and
  software version.

- **Limits for a sweep run: `--max-hours`, `--max-new-points`, `--max-disk`.**
  A run that reaches one starts no more points, pauses those in flight where
  it can, and exits with status 3 and a line naming the limit; the points it
  did not start wait for `fim sweep resume`, nothing is marked failed, and the
  caller's own cancel is not touched. `run_sweep(budget=SweepBudget(...))` is
  the same for programs.

- **Time and disk in the Sweep dialog, time left in the progress view.** The
  dialog shows the same time, disk and measured lines as `fim sweep plan` for
  the points that have not run yet; a running sweep shows the time left,
  worked out from the points that have finished, and how long each point took.

- **`fim sweep status`, `--pilot`, and costliest-first order.** `fim sweep
  status STUDY_ID` shows a sweep's points by state, whether a process is
  running it, its failures, and the time left, calibrated from the points that
  have finished (`--watch SECONDS` repeats it). `fim sweep run --pilot K` runs
  the K costliest points first, shows planned against actual, and asks before
  continuing. A sweep now starts its longest points first, which shortens it
  when several run at once and changes no result, and each finished point's
  line says how long it took.

- **`fim sweep plan` estimates time and disk.** It times a short run of your
  own configuration (a few seconds, thrown away, remembered for next time) and
  prints how long the sweep may take, how many points run at once, how much
  disk it may use with and without the trajectory logs, and how many size
  classes were measured. The figures are ranges, because no one knows in
  advance how soon a run settles. `--no-probe` skips the measurement; `run`
  prints the same lines before it starts.

- **Editable per-run execution settings.** Configure's Run settings editor
  can override loaded examples, presets, YAML, and fresh configurations
  without changing saved Settings. The shared controls can use a snapshot
  of saved defaults or restore originally loaded values; invalid edits
  leave the configuration unchanged.
- **Compare sweeps in the app.** On Home, an experiment's **Compare sweeps…**
  button, or **Select** and **Compare selected sweeps…** across experiments,
  opens a screen with one curve per sweep on the axes they share, error bars,
  optional theory, a note of what differs between the sweeps and whether their
  seeds were shared, and, for two sweeps, a panel with their difference and its
  interval. Nothing is saved.
- **`fim sweep compare`: sweeps side by side.** Lines up two or more sweeps on
  the axes they share and prints a statistic from each at every shared value,
  the base settings that differ between them, and, for two sweeps, the
  difference with a Welch interval. It reports whether the compared runs used
  the same seeds (the interval assumes they did not) and refuses a comparison
  that cannot be made, with the reason. `--csv` writes the table.
- **Families of curves on the sweep results screen.** **Curves by** draws one
  curve for each value of a second axis, each with its own color and marker
  shape, error bars (the interval of the mean, the spread across replicates,
  or both), optional theory, and a key. The x and y axes can be linear or log,
  and the arrow keys walk the points. The difference from theory can also be
  shown as a fraction of the theory, and `fim sweep export --with-theory`
  adds a `residual_relative` column beside `residual`.

- **Sweep results show which points to trust.** On the sweep results screen, a
  point whose replicates did not all settle before the generation limit is
  drawn as a hollow ring (with an X through it when none settled) on the chart
  and the heat map, listed with its reason in a new **health** column, and
  named in the readout when you point at it. Flagged points stay on the screen
  and in every export; none is dropped.

- **Save a sweep's table and chart from the app.** The sweep results screen
  has **Save table…** (the same tidy table as `fim sweep export`, with its
  `.meta.json` file, for every statistic you have chosen to show) and **Save
  chart…** (the chart as a PNG image), each through the system's Save dialog.

- **`fim sweep export`: a sweep's results as data.** One command writes a
  tidy CSV or JSON Lines table (one row per point and statistic, or one row per
  point with `--wide`) with the mean, its confidence interval, the spread, the
  replicate counts, the seed, the engine and the software version, plus a
  `.meta.json` file that holds the sweep's settings and a dictionary of the
  columns. `--with-theory` adds the closed-form prediction and the residual.
  `fim sweep report` now shows each point's health too.
- **Each sweep point has a health mark.** A point whose replicates all stopped
  at the generation limit is `unreliable`, one where some did, or whose interval
  is wider than the requested precision, is `degraded`, and the rest are
  `healthy`. It is worked out from the files a run already wrote, so existing
  runs have it too, and points that are not healthy are flagged, never dropped.

- **A Python guide.** [Using fim from Python](doc/python-api.md) walks a
  researcher through describing a run, reading its result, saving and
  reopening it, and pausing and resuming it, with code that a test runs as
  written. The engine API reference now documents the `fim` front door and the
  renamed engine entry point.
- **`fim.Workspace`: saved, resumable runs from Python.** `Workspace(path)`
  is a results directory (always named explicitly; a library never writes to
  the current directory unasked). `plan(spec)` saves a run and returns a
  `RunHandle`; `handle.start()` runs it with checkpoints and returns the
  `Result`, or `None` if it paused or was cancelled; `handle.resume()` continues
  from the last checkpoint to exactly the numbers an uninterrupted run gives;
  `pause()`, `cancel()`, `delete()`, `state`, and `open()` (the completed
  files as a `StoredRun`) complete the lifecycle. `Workspace.run(spec)` plans
  and runs in one call, and `handles()` lists the saved runs. It wraps the
  Run objects `fim object` uses.
- **Save and reopen a run from Python.** `simulate(spec, recording=
  Recording(directory=...))` publishes the run in the layout `fim run` writes
  (atomically, refusing an existing directory), and `fim.open_run(directory)`
  reads it back as `StoredRun` and `StoredReplicate` objects with the same
  `Report`, `Stop`, `Histories`, and `Summary` types a fresh run returns, the
  spec read from the manifest, stored rows by generation, `verify()` against
  the manifest digests, and `reanalyze()`. `Execution(workers=N)` runs a
  `lineal` batch in worker processes when saving.
- **`fim.simulate` and the `fim` facade.** `import fim` now exports the
  names a Python user needs: `simulate`, `load_config`, `run_identity`,
  `RunSpec` and its parts (`Model`, `Population`, `Locus`, `InfiniteAlleles`,
  `FiniteAlleles`, `FoundingAlleles`, `ExplicitFrequencies`,
  `EquilibriumSplit`, `Stopping`, `Replication`), `Execution`, `Recording`,
  `RunConfig`, `Result`, `Replicate`, `Report`, and the errors. They load on
  first use, so `import fim` stays light. `simulate(spec)` runs a
  specification in memory and always returns a `Result`; saving to a
  directory arrives with `Workspace`.
- **One exception root.** Every exception the package raises on purpose is a
  `fim.errors.FimError`. `ConfigurationError` (bad specification),
  `UnsupportedError` (valid, but no available engine can run it), and
  `StoreError` (damaged, closed, or read-only stores) are also `ValueError`s
  where they were before, so existing `except ValueError` still works.
  `LifecycleError`, `LockUnavailableError`, `TlogError`, `ReadOnlyError`,
  `ClosedGroupError`, `SnapshotError`, `GroupBusyError`,
  `UnsupportedSessionError`, `SessionRestoreError`, and
  `VectorMemoryCeilingError` now sit under it.
- **Result types (`fim.results`).** A run returns a `Result` holding its
  `Replicate` tuple, an across-replicate `Summary` (statistic ID to interval),
  why the batch stopped (`BatchStop`), and a `Provenance` (versions, platform,
  requested and resolved backend, derived burn-in and cap). A replicate has a
  `Stop`, a `Report` (a read-only mapping of catalog statistic IDs with
  `D`, `G_ST`, `H_S`, and `H_T` as attributes, and `to_dict()` giving exactly
  `report.json`), aligned `Histories`, its final state, and a read-only
  `TrajectoryReader`. A single replicate is a `Result` of length one
  (`Result.only()`). `result_from_runs` builds one from the engine's output;
  the entry point that calls it is added in the next change.
- **Configuration codec for the grouped specification.** `fim.spec.to_params`
  compiles a `RunSpec` with its `Execution` and `Recording` into the engine's
  validated `SimulationParams`; `from_params` reads one back; `RunConfig` and
  `load_config` hold a configuration file as grouped objects with its labels.
  The file keeps exactly one parser, `SimulationParams.from_mapping`, so every
  shipped example compiles to equal parameters and the same run-identity form
  by either route (a test checks all 17). `fim.spec.fields.FIELD_MAP` lists
  each one-to-one key once, for both directions and for anything that must
  address a setting by name.
- **Grouped run specification (`fim.spec`).** `RunSpec` holds everything that
  determines a run's numbers, grouped as `Model` (population and ploidy,
  migration, `InfiniteAlleles` or `FiniteAlleles`, loci, and a
  `FoundingAlleles`, `ExplicitFrequencies`, or `EquilibriumSplit` start),
  `Stopping`, `Replication`, and `Analysis`. `Execution` and `Recording` sit
  beside it because they never change a result. The types are frozen,
  keyword-only, picklable, and report a bad value by field path
  (`stopping.precision must be greater than 0`) through the new
  `fim.errors.ConfigurationError`. They are not yet used by the engine; the
  next changes compile them to `SimulationParams`.
- **Public-surface guard and parity recorder.** `test/test_public_surface.py`
  requires each public module to declare an importable `__all__` and fails on
  any module importing another module's underscore-prefixed name.
  `dev/bin/record-parity-digests` records SHA-256 digests of trajectory rows,
  reports, histories, and manifests across the backends and the shipped
  examples, so a refactor can prove it changed no bit (`--check` compares).
- **Saved runs: pause, resume, and recover.** `fim object` saves a
  configuration as a Run object under `results/objects/` and runs it with
  `start`, `pause`, `resume`, `cancel`, `clone`, `delete`, `list`, `status`,
  and `reclaim`. An invalid configuration is saved as a Draft and becomes
  Planned when it is fixed (`fim object edit`). A run writes a checkpoint at
  generation 0, every 1,000 generations or 60 seconds, and when it pauses,
  and a resumed run gives exactly the result of one that never stopped. This
  works for single runs and batches on every engine backend. Ctrl-C, a crash,
  or a power failure leaves the run `interrupted` and resumable, and SIGTERM
  pauses it. A run that published every artifact before it was killed is
  recovered as completed. The desktop app adds **Save for later**, a **Saved
  runs** table on Home, and **Pause**; closing the window pauses a saved run.
  Each sweep point is a saved run, so a cancelled sweep resumes its points
  from their checkpoints. Study and Experiment lists show a lifecycle
  summary, and groups can be closed and reopened. See
  [saved runs](doc/run-lifecycle.md).
- **`fim sweep resume --rerun`.** Recomputes the points of a sweep study that
  are already complete, from the stored specification, and compares each with
  its existing run. A bit-for-bit match replaces the old run; a difference
  keeps both and is reported. See [sweeps](doc/usage.md#sweep-a-parameter).
- **Benchmark axis for the replicate lane window.** `benchmark-engines
  --sweep max-concurrent-replicates` times the generational backends across
  lane windows. Its peak-RSS runs now receive the window and use a store that
  keeps no rows, so the store no longer sets every backend's peak.
- **Close dialog in the desktop app.** Closing the window now asks first when
  it would lose something: a Configure form with unsaved changes, or work that
  is still running. **Save and close** keeps the configuration under Saved
  runs (a Draft if it is not complete yet, Planned if it is ready to run) and
  **Pause and close** checkpoints a running saved run so it resumes later.
  Closing also stops a run, batch, or sweep that was started from the form,
  so no worker is left to hold the process open. The shutdown log now names
  any bridge call that blocked the close, and the page's late calls are
  declined once the window is closing. See [closing the
  window](doc/gui/troubleshooting.md#closing-the-window).
- **Expert Settings.** The policy constants behind the new rule (the burn-in
  floor of 5 relaxation times, the cap's 15, the first check, the effective
  sample size floor, the spectrum burn-in multiplier, and the rest) live in an
  `expert:` mapping in the configuration, in Settings' Expert section, and in
  a commented block that `fim init` writes. Each has a tooltip, and a run
  whose Expert values differ from the defaults says so.
- **Trajectory thinning.** `trajectory_retention: thinned` keeps every
  generation before `trajectory_thinning_start`, then one in every
  `trajectory_stride`, which makes the trajectory file of a very long run a
  tenth of the size. The convergence statistics and `convergence.jsonl` are
  never thinned, so reports are unchanged. See
  [configuration](doc/configuration.md#trajectory_retention-trajectory_stride-trajectory_thinning_start-trajectory_keep_last-trajectory_keep_burn_in).
- **Seeded calibration of the rule.** `test/validation/test_convergence_rule_calibration.py`
  and `dev/bin/calibrate-convergence-defaults` check, with fixed seeds in
  three regimes, that averages land on their targets and that the error bar
  misses about one time in twenty; the evidence is in
  `test/validation/convergence-rule-calibration-evidence.json`. The same
  measurement shows the allele-spectrum statistics settle as fast as `D`.
- **A run's trajectory is a compact binary log, and the text is an export.**
  `fim run` and the app now write `trajectory.tlog` (and, for an
  equilibrium-split run, `equilibrium_trajectory.tlog`) instead of
  `trajectory.jsonl`. The log stores most generations as only what changed
  since the one before, with a full snapshot every 256 generations, in blocks
  whose checksums chain from one to the next, so a run that is killed keeps
  every complete block and loses at most the one being filled. It is written
  by a background thread, so recording costs the simulation a fraction of a
  microsecond per locus-generation instead of about 16. Measured on the
  shipped examples: the 295,391 generations of Dear-Nolan low take 7.2 MB
  (129 MB as compressed JSON Lines, 4.8 GB as text), and `doc/examples` and
  the app's bundled examples shrink from 214 MB to 112 MB. `fim export RUN`
  writes the familiar `trajectory.jsonl`, byte for byte what the old store
  wrote (checked against all 61 committed example trajectories, each of which
  reproduces its recorded SHA-256), after checking the log against its
  manifest and the disk for room, and leaves a receipt with both digests.
  The scrubber, history graphs, animation, `fim stats` and the live batch
  view read single generations straight from the log (a random generation in
  about 0.13 ms; no row of any other generation is built). For `fim run`, the
  file is a pure function of the run, so its digest in `manifest.json` is
  reproducible; the app asks for its open block to be written every second
  so a live view is never stale, and rewrites the finished log with the
  canonical block boundaries, so it is byte-identical to a command-line
  run's. A log can be checkpointed and resumed (the
  engine does not write run checkpoints yet). See
  [the trajectory log](doc/trajectory-log.md).
- **The array engine runs the default model, and gives the same numbers.**
  `engine_backend: generational-vector` now runs `infinite_alleles` (it used
  to refuse everything but `finite_alleles`) and reproduces `lineal` and
  `generational` exactly: for the same seed on the same machine, every
  trajectory row (each allele identity and frequency, bit for bit), the
  report, the final state and the manifest (apart from the `engine_backend`
  field) are identical, under both mutation models, with a scalar or a
  matrix `m`, for any number of loci, in batches, adaptive batches and the
  within-run σ band. Each generation, every locus, is one compiled step;
  the convergence statistics D, G<sub>ST</sub>, H<sub>S</sub>, H<sub>T</sub>
  and H<sub>ST</sub> are computed inside it. Measured per locus-generation
  (writing rows, discarding them, a shared machine at load 11 to 15):
  dear-nolan-low at 30 loci 12 µs against 353 (`lineal`) and 368
  (`generational`); 100 demes at μ = 0.001 about 1 ms against 30 ms; 50 demes
  at θ = 10 about 9 ms against 281 ms. A table that would not fit in memory
  (2 GiB per replicate; `FIM_VECTOR_MEMORY_CEILING_BYTES` changes it) stops
  at the start with a message naming the remedies. See
  [engine_backend](doc/configuration.md#engine_backend).
- **The array engine draws stochastic migrant counts too.**
  `migrant_sampling: stochastic` now runs on `generational-vector`, and
  `engine_backend: auto` picks it for those runs instead of
  `generational`. The compiled step draws one binomial migrant count per
  destination deme per generation, shared by every locus and ahead of
  drift, in the same order as `lineal`, so the numbers are identical for
  the same seed on the same machine (every trajectory row, the report, the
  final state, with a scalar or matrix `m`, in batches, and a trajectory
  log byte for byte). The shipped `stochastic-migrant-counts`
  example reproduces its committed output on `auto` and runs about 3.5
  times faster. A run on `generational-vector` that asked for stochastic
  sampling used to be rejected; it now runs. See
  [migrant_sampling](doc/configuration.md#migrant_sampling).
- **Say what each Experiment, Study, and Run is, and why.** Experiments and
  Studies gain longer free-form documentation beside their one-line
  description; Runs gain a name and description in the desktop app
  (Configure's Run name/Run description boxes, or later from Home). Hovering
  any of these names shows its description, and clicking it opens a dialog
  to read and edit all of it. The Run card's title now names the run's
  Experiment instead of "FIM simulation", then the run. Each sweep point's
  run is named after its study and its values, with a description placing it
  in the sweep. `fim study create` and `fim experiment create` take
  `--documentation`. See
  [Names, descriptions, and documentation](doc/gui/organize.md#names-descriptions-and-documentation).
- **Nei's genetic distance, two ways, for a pair of demes and for all of
  them.** Every run now reports Nei's distance with Nei's own geometric-mean
  denominator and with the arithmetic-mean denominator (Jost, L. (2026)
  private communication), for the two demes the scatter plot shows and
  across all demes, combining loci by Nei's rule or by averaging per-locus
  distances, together with the matching identities. The pair values follow
  the scatter's deme selectors live, after the run, and while scrubbing; a
  batch shows their mean and interval across replicates. The all-demes
  geometric form can be negative when within-deme diversity is very uneven;
  [Nei distances in fim](doc/nei-distances.md) explains how to read that.
- **More measures captured with every run.** Nei's D<sub>m</sub> and
  R<sub>ST</sub>, Nei's logarithmic and Hedrick's standardized G'<sub>ST</sub>,
  coancestry F<sub>ST</sub>, pairwise F<sub>ST</sub>, and the gene identities
  G<sub>s</sub> and G<sub>d</sub> are now in `report.json`, `summary.json` and
  the statistics panel.
- **Choose which statistics are shown.** Settings, "Statistics shown" (or
  "Choose…" in the statistics panel's caption) picks the statistics the
  panel, results tables, trajectory chart and sweep charts show, with
  presets and a filter. Hidden statistics are still saved with every
  run's results. The new measures start hidden, and so do the five
  expensive ones (E<sub>ST</sub>, K<sub>ST</sub>, A<sub>CGD</sub>,
  δ<sub>G</sub>, I): showing any of them makes new runs compute all five
  every generation, which takes longer, and the chooser says so.
- **`pairwise.json`: every deme pair's statistics.** Each run, and each batch
  replicate, saves every pair's Nei identities and pairwise F<sub>ST</sub> at
  the final generation, up to a deme-count limit (default 1024, about 52 MB
  per run at that size; Settings or `fim run --pairwise-max-demes`). A large
  run shows a status line with a spinner while the file is written.
- **One definition per statistic.** `fim.statistics.catalog` now defines every
  statistic once; the engine, the GUI's rows, columns and checkboxes, and
  the Settings list all derive from it. H<sub>ST</sub> gains its missing
  convergence checkbox.

- **Sweep points run in their own processes, so sweeps fill the machine.**
  Points that run at the same time (several at once, automatic by default) each
  get a worker process. The generational engines, which "auto" always picks,
  step a whole batch inside one process and cannot use more than about one
  core there (measured 0.7 to 0.9), so an automatic sweep of them was using
  one core of ten. Measured on four such points: 45 s one at a time, 18 s on
  four threads, 10 s in four processes; a ten-point sweep took 76 s against
  197 s. Automatic now counts one core for every batch except a lineal one and
  runs a point per core.
- **Sweeps run several points at once.** Points used to run one after another,
  leaving cores idle whenever a point was a single run or a small batch. A
  sweep now runs as many points at the same time as fill the machine (a single
  run needs one core, a batch about as many as its replicates), and the
  Settings value "max workers", which a sweep ignored before, applies to each
  batch point. The Sweep dialog has **Points at once** (Automatic, 1, 2, 4, 8),
  with a note of what Automatic chose, and `fim sweep run` and `resume` take
  `--points-at-once`, `--workers` and `--sequential`. Measured on a 10-core
  machine, eight single-run points took 22 s one at a time and 4.5 s four at a
  time; eight four-replicate batches 31 s and 14 s. Results are identical
  either way (tested byte for byte).
- **Runs are matched by software version, and a difference is reported.** A
  run is only reused (by **Run** or by a sweep) when the software version that
  made it matches the current one. A configuration whose only run came from
  another version is recomputed and compared, bit for bit, with the old run:
  a match replaces the old run and says so; a difference shows a warning that
  names the changed values, keeps both runs, and writes
  `reproducibility.json` beside the new one. `fim sweep` prints the same and
  exits with status 1. A sweep point whose only run is from another version
  shows as "older version".
- **Running a configuration you already ran shows the existing result.** A
  run is fully determined by its configuration and seed, so **Run** on a
  configuration that has already been computed adds the existing run to the
  chosen study and shows it, with a note that nothing was run, instead of
  computing an identical copy. A sweep already worked this way.
- **Parameter sweeps from the command line.** `fim sweep plan`, `run`,
  `resume` and `report` run one configuration over a range of `N`, `d`, `m`,
  `mu`, the migration topology or the deme weighting as a single study. Every
  point is an ordinary run with its own trajectories; the plan is checked
  before anything runs; an interrupted sweep resumes, and points already
  computed are reused. An `N` axis counts individuals per deme. See "Sweep a
  parameter" in the usage guide.
- **Sweeps are part of Configure.** Tick **Sweep** beside **Run**, choose
  what varies in **Set up sweep…** (a range with a count and linear or log
  spacing, or a list of values; a live count of the points, with every point
  on request), and press **Run** as always: with **Sweep** on, Run runs the
  configuration over those ranges into the study chosen on Configure, which
  then holds the sweep. A summary line under the buttons says a sweep is set.
  A sweep of 100 points or more asks for a second press of Run. A progress
  table follows each point. A sweep and a single run cannot overlap. A new
  study made from Configure can be placed in an experiment.
- **Explore can look at two parameters, and start a sweep.** A new **View**
  choice on Explore switches from the curve (one parameter, still the
  default) to a **Surface**: a heat map of one closed-form statistic over two
  parameters, with a probe you move by clicking, dragging or the arrow keys
  (the statistics table follows it) and two small charts along the probe's row
  and column. **Choose a sweep…** picks an interval, a count and a spacing
  for each parameter shown, lists and draws the exact points (on the map too)
  and counts them with the same plan a sweep uses; removing a point turns the
  axis into a list of your own values. Spacing can be even on the axis's scale
  or **even in the predicted response**, which crowds points where the
  prediction changes. **Sweep this for real** carries the choice, and the four
  fields, to Configure with **Sweep** on (N is converted from gene copies to
  individuals).
- **Sweep results.** After a sweep, **View results** (and **Sweep results…**
  on the study's row in Home, next to **Continue sweep** for an unfinished
  one) shows the statistic across the points: with one axis, each value with
  its confidence interval and an optional dashed closed-form theory curve;
  with two, a heat map that can show the simulation, the theory, or their
  difference. A sweep with more axes holds the others at a chosen value. A
  table lists every planned point, and clicking a point or a cell opens that
  run's own Results card.
- **Several graphs on the Run card at once.** The scatter plot and the
  statistic trajectories now show side by side by default, so people can see
  how the two connect (the scatter is one moment; the trajectory's dashed
  line marks that moment). A **Graphs** menu on the card chooses which
  graphs to show together and remembers the choice; Settings has **Run card
  graph columns** (1-4; rows follow, and narrow windows use fewer). The
  scrubber drives every visible graph, double-click zooms the graph under
  the pointer, the scatter carries a caption naming the generation, and the
  statistics table stays beside the graphs at every width because it is the
  colour legend and the on/off control for each trajectory line.
- **Scatter plot point styles.** The original encoding grew a marker with the
  number of alleles at the same coordinates, so in a pooled batch the pile of
  alleles absent from both demes at (0, 0) became the biggest mark on the
  plot. Settings, **Scatter plot points**, offers seven styles to choose by
  looking: colour for count with the origin pile as a labelled badge (the
  default), colour for count, circles with the origin badge, a density map,
  translucent dots, circles with a trail of earlier generations, and the
  original circles.
- **The initial window is 16:9 and sized to the display** (about 90% of it,
  between 960x540 and 1920x1080) so the two default graphs render well;
  tests keep a fixed 900x700 window.
- **Migration topology `torus`**: `m: {topology: torus, rate, rows,
  columns}`, a rows-by-columns grid that wraps in both directions so no
  deme is on an edge (the usual stepping-stone topology); every deme has
  four neighbors and splits `rate` four ways. `rows * columns` must equal
  `d` and each side is at least 3. Available in the desktop app's
  topology selector too.
- **`ploidy`** (1-4, optional) in the configuration and the run manifest:
  gene copies per individual, recorded so a run can say "225 diploid
  individuals" and the app can show individuals again when a run is
  reopened. Provenance only: the simulator runs on gene copies (`N`) and
  never reads it, so it changes no result; when set, each deme's `N` must
  be a multiple of it. Omitted from the recorded configuration when
  unset, so existing run ids are unchanged.

- Four new worked examples in `doc/usage.md` (ten → fourteen), each
  actually run to record its own real numbers before being written up:
  "Equilibrium-split founding" and "Within-run sigma band" fill genuine
  gaps against `configuration.md` (the equilibrium-split starting
  condition and the within-run σ band extension had no worked example
  of their own before now); "A large-d batch under generational-vector"
  and "A long-locus batch under the generational engine" are this
  guide's first examples to name a specific `engine_backend` and run a
  real, several-second batch (every other example finishes in well
  under a second under the `auto` default, which never resolves to
  either at this small a scale) — loading either one in the desktop app
  also updates Settings' own execution-engine default to match, so
  clicking "Run simulation" afterward actually uses the engine the
  example demonstrates (see the "Changed" entry on preset-loading,
  below). Two existing examples also gained a field each:
  "Literature distance statistics from an explicit founder split" now
  sets `track_expensive_statistics: true` (its own report values are
  unchanged — the flag only affects per-generation tracking, not the
  final report); "Unequal island sizes with a migration hub" gained a
  `deme_weighting: equal` comparison paragraph, using its own
  already-unequal per-deme `N` as the precondition where the setting
  matters.
- An **execution engine** control in the desktop app's Configure screen
  (Structure panel), the first graphical way to choose
  `engine_backend` — until now every run the app could start was
  unconditionally the `lineal` reference engine, the one engine this
  project's own recorded benchmarks never found fastest at any tested
  configuration. All four values are offered, with `lineal` and `auto`
  listed first and a brand-new form defaulting to `auto`, the
  recommended choice: it picks whichever engine measured fastest for the
  configuration at hand and records the engine it actually chose in the
  run's own `manifest.json`, so an `auto` run replays from its saved
  configuration exactly like one that named an engine explicitly.
  `generational` and `generational-vector` appear below them as
  secondary choices rather than being hidden — a configuration file or
  reopened run naming either must load and save back unchanged, which a
  `<select>` with no matching option cannot do. The within-run σ band
  toggle above it needs no gating against this selector: every one of
  the four engine backends computes a σ band. That was not true when
  this control was designed — only `lineal` did, and the design
  accordingly called for disabling the σ band checkbox whenever a
  different engine was chosen, with a note explaining the limitation.
  The engine-side work extending the band to the remaining backends
  landed first, so that gate was never built: a disabled checkbox would
  now describe a restriction that no longer exists (design doc
  `20260911-claude-sonnet-5-gui-engine-backend-selector-design.md`,
  `selby/restricted`, approach D and commit-schedule step 3).
- Each across-replicate confidence interval now reports the equivalent
  sample standard deviation alongside its half-width, completing
  botanist GUI design doc §7.2's own requirement that "the meter's
  tooltip states both the confidence-interval half-width and the
  equivalent sample standard deviation" (sample-standard-deviation
  tooltip design `20260912-claude-sonnet-5-sample-std-dev-tooltip-
  design.md`, `selby/restricted`). A batch summary row's hover tooltip
  states both numbers, spelled out rather than as a sigma glyph, which
  this GUI reserves for the separate within-run sigma band; and a batch
  `summary.json` gains a `sample_std` field per statistic. The two
  numbers answer different questions — the half-width is how precisely
  the *average* is known and shrinks as replicates are added, while the
  sample standard deviation is how much the *replicates* differ from one
  another and does not. `sample_std` is `null` for an interval built by
  resampling rather than by the Student's-t formula
  (`fim.engine.bootstrap_replicate_summary`), whose two sides are not
  generally the same width; the tooltip then omits both numbers rather
  than stating a symmetric summary that interval's own construction
  disclaims. A `summary.json` written by an earlier version needs no
  conversion: a missing `sample_std` reads as `null`.
- `doc/configuration.md` entries for `equilibrium_convergence_window`,
  `equilibrium_convergence_tolerance`, and `equilibrium_max_generations`
  — the equilibrium-split starting condition's three configuration keys,
  which shipped accepted by `SimulationParams.from_mapping` and settable
  from a config file but documented nowhere user-facing. One shared
  section (they must be set together, or not at all) covering what the
  two ancestral-population phases do, what each key controls, why the
  generation cap is fatal here unlike `max_generations`, and the mutual
  exclusivity with an explicit p<sub>0</sub>, plus seven new validation-summary
  rows. Found by comparing `_CONFIG_KEYS` against the document
  programmatically rather than by eye; see the 2026-09-12
  API-compatibility-policy design, Approach E.
- Deterministic structural regression tests for the engine-backend
  performance work, in place of any wall-clock gate. A new cross-backend
  test runs all six backend/advancer combinations `fim` can reach
  (`lineal`; `generational` with `SequentialAdvancer`, with and without
  `jit`; `generational` with `ThreadedAdvancer`, with and without
  `jit="numba"`; and `generational-vector`) against one identical
  migration-active configuration and asserts what every backend must
  agree on regardless of value: the generations visited are exactly
  `0 .. max_generations`, each `(generation, deme, locus)` appears once
  with frequencies summing to one, and the stop reason, stopping
  generation, `converged` flag, persisted row keys, and report keys are
  the same everywhere. This is a gap the existing value-level parity
  tests could not cover — with migration active, `generational-vector`
  diverges from `lineal` bit-for-bit by design, so a backend that
  stopped a generation early, wrote generation zero twice, dropped a
  locus, or emitted an unnormalized distribution was
  indistinguishable from that accepted divergence. A second new file
  keeps the benchmark *record* honest rather than timing anything:
  every `B.x` table in
  [`doc/fim-engine-backend-benchmarks.md`](doc/fim-engine-backend-benchmarks.md)
  must state the commit, machine, and date behind its numbers; the
  shipped `auto_vector_min_d`/`auto_vector_max_capacity` defaults must
  match the values that document's own recorded sweep concluded, so
  neither can be changed without naming its evidence; and no benchmark
  script may be invoked by `build` or by `ci.yml`, since a benchmark's
  result is a property of the machine and its momentary load rather
  than of the commit.
- A trajectory panel for a batch run, both while it is still running
  and once it finishes (batch trajectory panel design `20260912-
  claude-sonnet-5-batch-trajectory-panel-design.md`, `selby/
  restricted`) — previously scalar-only. While running,
  `_push_batch_progress` gains `meanReportedGeneration` (the average
  generation across whichever replicates have reported this tick — no
  single tick has one shared generation the way a scalar run's own
  progress push does, since replicates report at different generations
  by construction); the client accumulates it, paired with each
  statistic's own pooled mean/low/high, into a live mean-and-band
  approximation, replaced outright once the batch actually finishes by
  a real cross-replicate aggregate computed from every replicate's own
  full recorded history. New `fim.engine.pooled_convergence_histories`
  pools each replicate's own `convergence_generations`/`convergence_
  histories` into one confidence interval per generation per statistic
  — replicates stop at different generations by construction, so each
  replicate's own final value is held constant for every later
  generation too, once it stops, rather than dropped from the pool (a
  replicate stopping is usually *because it converged*, not a random
  dropout, so counting only the replicates still running at a later
  generation would systematically pool the stragglers alone — a real,
  confirmed defect, not merely a hypothetical one). `_batch_done_
  payload` gains `pooledConvergenceHistories`; `run-view-
  completed.js` gains a dedicated `renderBatchTrajectory`/
  `drawBatchTrajectoryCurve` (a shaded low/high band plus a mean line
  per statistic, each on its own generation axis, with the same
  legend-toggle visibility mechanism the scalar panel already has),
  shared by both the live and completed views, rather than extending
  the scalar panel's own single-shared-generation-list drawing code,
  which does not fit this shape. The live view's own x-axis starts at
  generation 0, not wherever the first two-or-more-replicates tick
  happened to land: `_push_batch_progress` also reads (once per
  replicate, cached) each reporting replicate's own generation-0 row —
  `trajectory.jsonl` is append-only, so it stays readable even once a
  replicate has moved well past it — and pools it into a growing
  `initialStatistics` baseline the client keeps updated in place at
  generation 0. A confidence interval computed from only two or three
  replicates is mathematically correct but can be enormous (Student's-t
  with 1 degree of freedom has a two-tailed 95% critical value near
  12.7); the plotted axis now excludes a thin-sample point's own
  `low`/`high` from its own range calculation (its `mean` still counts,
  and the point itself is still drawn, possibly clipped) rather than
  letting one unstable late point squash every earlier, better-
  supported generation into an unreadable sliver. The exclusion
  threshold is relative, not absolute — a point counts toward the axis
  once its own `sampleCount` reaches half of the largest `sampleCount`
  seen anywhere in the current view — so a uniformly small completed
  batch (fewer replicates than an absolute cutoff would require) still
  gets its own real, stable band sized into the axis rather than
  excluded outright.
- A completed batch run gains the same generation scrubber a completed
  scalar run already has (`wireCompletedBatchScrubber`, reusing the
  existing `Api.get_animation_frames`/`wireCompletedScrubber`/
  `window.fim.setScrubberFrames` pipeline's own client-side code
  unchanged): dragging it replays the pooled scatter across every
  recorded generation, backed by a new `Api.get_batch_animation_frames`
  bridge method and `fim.gui.animation.pre_render_batch_frames`, which
  pools each replicate's own trajectory file the same carried-forward
  way `pooled_convergence_histories` now does, so a replicate that
  stopped early still contributes its own frozen final state at every
  later sampled generation rather than dropping out of the scrub
  entirely. Scoped to the completed view only — a live run's scrubber
  remains hidden for both scalar and batch runs, matching scalar's own
  existing (never live) behavior; this closes the batch side of that
  same gap, not a new asymmetry.
- `dev/bin/validate-repository` now runs automatically in two places
  rather than only by hand. The `pre-push` hook runs it before every
  push, where the pinned Docker images are already warm and a failure
  costs seconds instead of a CI round trip; set
  `PRE_PUSH_SKIP_VALIDATE=true` to skip it, and it skips itself, with a
  message, when no Docker daemon is running. A new `lint-assets` CI job
  re-runs it for `staging`, `main`, and release tags as a backstop
  against a push made with the hook bypassed. It deliberately does not
  run on `dev`, where the hook is the gate and CI turnaround matters;
  secret scanning is the exception and keeps running on every branch in
  its own workflow, since a leaked credential is already irreversible by
  the time it reaches `staging`. CI now also triggers on `staging`.

- JavaScript, CSS, and HTML linting for the desktop GUI, closing the
  last gap in the repository's lint coverage: `bin/eslint`,
  `bin/stylelint`, and `bin/htmlhint` join the existing Docker-backed
  wrappers in `bin/` and are run by `dev/bin/validate-repository`. Each
  is pinned two ways — the Node image by digest and the tool release by
  exact version — because no first-party container image exists for any
  of the three. Their configurations (`eslint.config.mjs`,
  `.stylelintrc.json`, `.htmlhintrc`, and `.htmlhintrc-fragment` for the
  generated Help partials) are checked in. `eslint.config.mjs` derives
  the GUI's shared cross-file globals by reading the scripts, since they
  are classic `<script>` tags sharing one global scope rather than
  modules; hand-maintaining that list would have silently rotted.
- `dev/bin/check-webui-assets`, the desktop GUI's counterpart to
  `dev/bin/check-doc-links`, answering the questions no single-file
  linter can: that no stylesheet rule is unreachable, that no class is
  applied without either styling or a script that reads it, that every
  local `href`/`src` resolves, and that every `<use href="...#icon">`
  names a symbol really present in the icon sprite. It needs no Docker
  and runs in `./build`, after the Help pages are regenerated.
- `fim()` gains an `engine_backend` keyword selecting which of three
  engine implementations actually runs a batch, all behind the same
  public API and producing the same `RunResult`/`FinalReport` shape:
  `"lineal"` (the default, every earlier release's own behavior,
  unchanged), `"generational"` (real thread-based replicate fan-out,
  bit-identical trajectory to `"lineal"` for the same seed), and
  `"generational-vector"` (array-native, fused `migrate`/`mutate`/
  `drift` for the bounded-K finite-alleles model, scoped to
  `mutation_model="finite_alleles"` and `migrant_sampling="continuous"`
  — a config outside that scope raises `ValueError` naming the
  violated constraint). `"generational-vector"` matches `"lineal"`
  exactly, same seed, when migration is off; with migration active it
  matches statistically rather than bit-for-bit (the same mean
  differentiation statistics across many seeds, confirmed to carry no
  directional bias) rather than necessarily the same individual
  trajectory, since its own dense-matrix migration blend and
  `"lineal"`'s own arithmetic are two different, equally valid
  floating-point paths to the identical computation. A fourth choice,
  `"auto"`, picks between `"generational"` and `"generational-vector"`
  based on deme count (`auto_vector_min_d`, default 35 — measured to be
  roughly where `"generational-vector"`'s own fixed per-generation
  overhead stops outweighing `"lineal"`'s linear-in-`d` cost) and
  config eligibility, never `"lineal"`. `jit="numba"` additionally
  JIT-compiles `"generational"`'s own `drift` step (optional `numba`
  dependency, `pip install fim[jit]`; bit-identical output).
  `"generational-vector"` needs the same optional dependency
  unconditionally, with no separate `jit` toggle of its own. Whichever
  backend actually ran — the resolved choice, never the literal string
  `"auto"` — and whether `jit` was on are both recorded on the run's
  own `manifest.engine_backend`/`manifest.jit`.
- `engine_backend`, `jit`, and `auto_vector_min_d` are now real
  `SimulationParams` fields, reachable from a `fim run` YAML config
  (previously Python-API-only, `fim()` keyword arguments with no
  config-file surface). See `doc/configuration.md`'s own "Engine
  backend and JIT" section for every accepted value, and `doc/
  fim-simulator-design.md`'s own §4.6 for when each one is actually
  worth reaching for.
- `fim gui` gains a persistent rail (Home, Configure, Explore, Run,
  Results, Compare, Help) and an always-visible N/d/m/mu parameter
  strip beneath the title bar, the first slice of the botanist GUI
  redesign's own §16 delivery phasing ("Shell and Configure," phase 1;
  design doc `20260907-claude-sonnet-5-botanist-gui-redesign.md` §3.1,
  §3.2). Run and Results deliberately both resolve to the existing
  unified run view for now — splitting its own content into the
  design's genuinely separate side-by-side layouts is phase 4, not part
  of this slice — and Configure is a new, minimal landing destination
  listing the same six section dialogs the (still-present, not yet
  trimmed) native Configure/View menus already open; the two-panel
  FIM-parameters/Structure layout that replaces both is a follow-up
  change. The parameter strip is read-only and always current
  (`revalidate()`'s own live form scan, not only a validated submit);
  clicking any of its four values jumps straight to Configure.
- `fim gui`'s Configure destination is now the real two-panel layout
  design doc `20260907-claude-sonnet-5-botanist-gui-redesign.md` §4.1/
  §4.2 describes — FIM parameters (N, d, m, mu, seed) and Structure
  (initial conditions, migrant sampling, mutation model, deme
  weighting, loci, the full convergence group, the full batch group,
  and a new significant-digits field), every field always visible and
  independently scrollable, replacing both the six per-section modals
  this screen used to open and the prior commit's own interim landing
  page. The native menu bar shrinks to File/Run/Help (§3.3): Configure
  and View are gone entirely — every field either used to reach,
  including the three former quick-toggle leaves ("Deme weighting"/
  "Mutation model"/"Convergence statistic") and the View menu's own
  "Significant digits" submenu, now lives directly on the Configure
  screen, reachable the same way regardless of how quick a toggle it
  used to be. An invalid field on "Run simulation" (from anywhere) now
  navigates to Configure and marks the specific field, replacing the
  six-modal era's own "open that field's modal" behavior with something
  more precise — naming the exact field, not only the section it used
  to live in.
- `fim gui`'s Configure workspace gains a "same for every deme /
  per-deme" toggle for `N`, revealing a `d`-row table when the latter
  is selected (design doc `20260907-claude-sonnet-5-botanist-gui-
  redesign.md` §4.1, §4.4) — `config_form.form_values_to_payload`
  already accepted a comma-separated per-deme `N` list in the same
  field; this is the visual editor for that shape design §4.4 already
  named as one of its four non-scalar-editor field applications
  (migration matrix, loci, and explicit `p_0` already had theirs).
  Switching modes never discards already-entered data; loading a
  configuration with a genuine per-deme `N` auto-selects the per-deme
  view rather than showing the raw comma list in the scalar field.
- The Run destination's statistic-vs-generation trajectory panel
  (design §6.2) now appears and grows while a run is still going, not
  only once it finishes — "updating in lockstep as the run advances,"
  design's own words for the gap this closes. Accumulated entirely
  client-side from the same per-tick statistic snapshot the live stats
  table already reads (no new bridge traffic); once the run finishes,
  it is replaced outright by the real, authoritative trajectory the
  engine's own convergence monitor recorded, unchanged from before.
  Plots all six report statistics live, not only whichever
  `convergence_statistic` is being watched — design's own named
  alternative to a legend-toggle, and simpler to build first.
- Every Configure field and mode-selector group now carries a hover/
  focus tooltip (design §4.6), closing an item the redesign's own
  source material named as scoped but never shipped or tracked. A new
  `webui/field-help.js` holds the one content source every tooltip
  draws from, keyed by field name; a field derived from an opt-in
  shorthand (μ<sub>b</sub> → per-locus `mu`) states that provenance
  directly in its own tooltip, per design's own example. A `<legend>`
  is not natively focusable, so each mode-selector group's own legend
  gains `tabindex="0"` — a keyboard-only user reaches it the same way
  they already reach every other interactive control. Kept honest
  against real field names by a static test asserting both directions
  (every tooltip names a real field/group; every field/group has a
  tooltip), so a field added to Configure later without one — or a
  stale tooltip left behind after a field is renamed — fails a fast,
  no-window test rather than going unnoticed.
- `fim gui` follows the OS-level light/dark preference by default, with
  a new explicit override (design §11.2) in Configure's own Structure
  panel — "Follow system" (the default)/"Light"/"Dark", applied
  immediately, not only on the next launch, and persisted the same way
  significant digits already is (design §12: "one more scalar value,
  following the exact precedent"). `None`/absent means "follow the OS,"
  a real, first-class choice, not merely an unset value.
- `fim gui` shows a one-time welcome panel on a genuinely first launch
  (design §10: "a one-time, dismissible panel on first open offers
  exactly two actions"), offering "Try a worked example…" (opens the
  same presets gallery the File menu's own "Load example…" already
  does) or "Start from scratch" (the current, already-showing starter
  form). Dismissal is tracked by the dialog's own native `close` event,
  not by either button individually, so every way of leaving it — either
  button, Escape, backdrop-click — records "seen" exactly once via a new
  `GuiPreferences.welcome_dismissed` field, persisted the same way
  `dark_mode_override`/significant digits already are; it never
  reappears on a later launch once dismissed.
- `fim gui`'s Presets picker gains a "View YAML" button on every row,
  built-in and user-saved alike, opening a plain-text YAML view of that
  preset's own configuration with a "Copy to clipboard" action (design
  §10's "examples library": "every worked example ... is available
  in-app as a preset *and* as a plain-text YAML view with a Copy to
  clipboard action, so a user who wants the file ... never has to leave
  the app to get it"). A built-in preset shows its own bundled YAML
  text unmodified; a user-saved preset renders fresh through the same
  `payload_to_yaml_text` "Save current as…"/"Save YAML…" already use,
  so what is shown always matches what saving to a file would produce.
- `fim gui`'s Compare workspace gains the trajectory-over-generations
  overlay design doc §8 describes ("overlay their trajectory plots on
  one set of axes, one color per run"), closing the one piece that
  workspace's own first slice deliberately deferred. A new statistic
  selector (one of `D`/`G_ST`/`E_ST`/`K_ST`/`H_S`/`H_T` at a time —
  plotting all six across two or more runs at once would be an
  unreadable tangle of same-hued lines) redraws instantly, client-side,
  from data already fetched by the one "Compare ▶" click: a new
  `fim.gui.trajectory_history.sampled_statistic_history` recomputes an
  evenly-spaced sample of every persisted generation's own statistics
  for each compared run (reusing the animation screen's own sampling
  density, `GUI_ANIMATION_MAX_FRAMES`, rather than a new one), so a run
  that was never watched live gets the identical curve a live run's own
  trajectory panel already shows.
- `fim gui`'s Configure workspace gains a "Duplicate current
  configuration" action (design §4.5), enabled once a preset has been
  loaded via "Load example…"/"Start from an example." Reuses the
  existing "Save current as…" dialog, pre-filled with "`<preset title>`
  copy" instead of blank — saving whatever the live form currently
  holds, tweaks included, under a new name — so sweeping one parameter
  across several runs starts from "everything held fixed" without
  risking an accidental overwrite of the original preset under "Save
  current as…" reusing its exact name. Disables again after an
  explicit "New configuration" reset, since there is nothing left to
  fork at that point.
- `fim gui`'s Home/"Open a run…" recent-runs table (one shared screen,
  design §9) gains a config-summary column and a final-statistics/
  outcome column per row — a scalar run shows a point value per
  statistic, a batch shows its own confidence interval, both read from
  the small `report.json`/`summary.json` file a completed run already
  writes once at completion time (no `trajectory.jsonl` read, no new
  engine computation; home enrichment design doc `20260909-claude-
  sonnet-5-home-enrichment-design.md`, `selby/restricted`, approach
  A1). A row whose own report file is missing or unreadable still
  appears, with that one column simply blank, matching this screen's
  own existing "skip rather than fail the whole scan" behavior for a
  malformed manifest, one file deeper.
- A batch row on Home/"Open a run…" is now expandable to its own
  replicate list (design §9), via a small toggle beside its outcome
  text. Fetched lazily, only the first time a given row is actually
  expanded, and cached for the rest of that visit — a `results/`
  directory with many old batches never pays for a replicate list
  nobody looks at (home enrichment design doc `20260909-claude-
  sonnet-5-home-enrichment-design.md`, `selby/restricted`, approach
  B1). Clicking one replicate row selects that replicate's own
  trajectory for "Open ▶", the identical selection mechanism a scalar
  row's own click already uses — no more separately hunting down a
  specific replicate from its own batch results screen just to open
  it directly.
- Home gains two shortcut cards, "New run" and "Explore" (design §9),
  above its own recent-runs table — pure navigation to destinations
  the rail already reaches from anywhere (`showConfigureScreen`/
  `menu.explore`), no new bridge call. "New run" opens
  Configure showing whatever is already loaded (the last-used
  configuration); a worked example remains one click away there via
  "Load example…", unchanged. Closes the last item from home
  enrichment design doc `20260909-claude-sonnet-5-home-enrichment-
  design.md` (`selby/restricted`).
- `fim gui`'s cross-replicate confidence interval is now explicitly
  labeled "uncertainty across N independent replicates" everywhere it
  appears (the Results view's own CI meter tooltip, Home's own compact
  per-row statistics cell), so it is never visually confusable with the
  within-run σ band design doc `20260910-claude-sonnet-5-gui-sigma-
  band-design.md` (`selby/restricted`) goes on to add. Slice 1 of that
  document's own 4-slice commit schedule.
- `fim gui`'s Configure workspace gains a "within-run σ band" toggle in
  its convergence group (design §7.2), off by default and one toggle
  away — checking it reveals a multiplier (2σ/3σ) and a trailing-window
  size (pre-filled `100`, the design's own suggested starting value,
  never overwritten by unchecking and rechecking). Slice 2 of the
  sigma-band design doc's own 4-slice commit schedule: the toggle
  itself, and a real, already-working round trip through the engine's
  already-shipped backend (a run started with it on already produces a
  real `sigma_band` in its own manifest) — nothing shows the resulting
  band on screen yet, that is slices 3 and 4.
- `fim gui`'s trajectory panel now shows the within-run σ band on a
  just-completed live run (design §7.2, slice 3 of 4): a translucent,
  statistic-colored shaded region behind the tail of the curve,
  spanning the trailing window the extension actually covered, plus a
  caption line with the exact `mean [lower, upper]` numbers per
  statistic. Nothing to show, nothing draws — a run that never
  requested a band, or one that hit the hard generation cap without
  converging, looks exactly as it always has. A reopened (persisted)
  run's own band is slice 4, not yet shipped.
- `fim gui`'s trajectory panel now also shows the within-run σ band for
  a reopened (persisted) run — design §7.2, slice 4 of 4, closing out
  the sigma-band design doc in full. A reopened run has no full
  statistic-vs-generation history of its own to draw a curve from
  (re-analysis recomputes one chosen generation, never every one) — the
  panel still shows: the shaded band and its caption alone, axes sized
  to the band's own trailing window, with no line running through it,
  rather than requiring a curve that does not exist just to show a
  band that does. A reopened run without a band still shows nothing,
  unchanged.
- `fim gui`'s trajectory panel now also draws the predicted equilibrium
  as a light dashed reference line, closing out botanist GUI design doc
  §6.2's own final paragraph — the one piece of the side-by-side
  scatter/trajectory design that shipped without it. Drawn for whichever
  of `D`/`G_ST`/`E_ST` the panel is already plotting a curve for (the
  only three of the six report statistics with a closed-form
  equilibrium at all — `K_ST`/`H_S`/`H_T` have none), in that
  statistic's own color but dashed rather than solid, with its own
  legend entry ("D (predicted equilibrium)") distinct from the
  simulated curve's own ("D (simulated)"); a statistic with no defined
  prediction at the current configuration (`D` at `mu == 0`, say) simply
  skips its own line rather than the whole overlay. Deliberately
  recomputed directly from the run's own `(N, m, mu, d)` every time
  (`fim.statistics`'s `equilibrium_d`/`equilibrium_g_st`/
  `equilibrium_shannon_differentiation`, the identical, free, no-
  simulation functions Explore already uses) rather than reused from a
  prior Explore visit as the design text's own wording frames it —
  strictly more correct, since it can never go stale against a since-
  edited Explore visit or a configuration Explore was never opened for
  at all, and costs nothing extra to compute fresh. Scoped to a scalar
  `N`/`m`/`mu` configuration (matching Explore's own scalar-only fields,
  and this panel's own pre-existing scalar-run scope) and to a scalar
  run (`n_replicates == 1`; a batch's own pooled-final-state view has no
  trajectory panel to draw onto at all). Wired into all three places the
  panel can appear: live, updating from the very first progress tick of
  a still-running scalar run (not only in retrospect once it finishes,
  per the design text's own explicit point); the "done" push a live run
  ends with, reusing the identical value already computed at run-start
  rather than a second computation; and a reopened persisted run, computed
  fresh from its own manifest params — including, there, the one case the
  design text does not directly name: no live curve at all to sit beside
  (re-analysis recomputes one generation, never a full history), where
  the line still draws against whatever trailing window the run's own σ
  band already established, on the same "nothing plotted, nothing to
  annotate" reasoning a σ-band-less, curve-less reopened run already
  applied to hide the whole panel.
- Home's own "Generation" and "Differentiation-q sweep" controls (the
  browse-for-a-`trajectory.jsonl` re-analysis form) now carry the same
  hover/focus tooltips Configure's fields already have, explaining
  what each does and, for the q sweep, which order matches the
  report's own `K_ST`/`D`/`E_ST` — these two controls were the only
  fields in the GUI without one.
- Explore's sweep-curve plot (design doc `20260907-claude-sonnet-5-
  botanist-gui-redesign.md` §5.2) now labels both axes, names its
  plotted lines with a real legend, and plots a third statistic,
  `E_ST`, that `Api.get_equilibrium_sweep` computed but never actually
  drew. The x-axis title reuses `#explore-axis`'s own `<option>`
  wording — the same four swept-quantity labels the dropdown already
  shows, never a second, separately maintained copy of them; the
  y-axis title, "Differentiation," names the shared `[0, 1]` scale
  every plotted statistic lives on. The legend reuses `run-view-
  completed.js`'s own `STATISTIC_TRAJECTORY_COLORS` rather than a
  second, independently chosen palette — design §11.3's "disciplined
  statistic color language" names "the axis label on Explore" directly
  as part of that one contract, so a color learned as `D` on Results
  or Compare means the same thing here. `equilibrium_shannon_
  differentiation` (`E_ST`) joins `equilibrium_d`/`equilibrium_g_st` in
  `get_equilibrium_sweep`'s own response, sharing their identical
  `[0, 1]` domain and gap-handling (a point undefined at this
  configuration, e.g. every one of the three at `mu == 0`, breaks the
  line rather than interpolating across it). `identity_recovery_half_
  life` (generations, unbounded) stays deliberately off this chart — it
  shares none of that `[0, 1]` domain, and is already shown as its own
  single-number prediction; a second, small chart for it against `N`/
  `m` is a reasonable, explicitly deferred follow-up, not built here.
- Home's "New run" card gains a "Try a worked example…" pulldown beside
  its existing "Configure a new run" button — a second, independent way
  in, reaching the identical apply mechanism the File menu's own "Load
  example…" picker already uses (`screens/presets.js`'s `applyPreset`,
  now also exported as `window.fim.applyPreset`) rather than a second,
  parallel one. Lists this visit's own built-in worked examples only
  (`Api.list_presets`'s `builtin` entries), not user-saved
  configurations — a full combined list stays reachable only from the
  existing picker. A plain, immediately-acting `<select>`: choosing an
  example applies its values and navigates straight to Configure, then
  resets to its own "Try a worked example…" placeholder, so the control
  always reads as an action rather than "currently showing example X."
  Navigates only on a successful apply — the previous rejected-values
  path (a built-in example whose configuration no longer validates)
  still shows its existing alert, without also landing on an unchanged
  Configure screen right after it. The "Configure a new run" button
  itself is unchanged.
- The trajectory panel's own `D`/`G_ST`/`H_S`/`H_T` curves now always
  show real, continuously updated values — live and in a finished run's
  own completed view — regardless of which statistic `convergence_
  statistic` is actually watching, closing botanist GUI design doc
  §6.2's own "all six report statistics" text against the common case
  (watching only `D`). Before this, `fim.engine._watched_statistic_
  values` discarded any statistic not actually watched from `RunResult.
  convergence_histories`, even though `fim.statistics.differentiation.
  statistics_report` already computes `D`/`G_ST`/`H_S`/`H_T`
  unconditionally every generation regardless (each is either the
  shared `H_S`/`H_T` input every other field derives from, or an O(1)
  step once those are known) — a watched-`D` run's own trajectory panel
  updated live with all four while running (a separate, always-full
  `report_for_state` snapshot already fed the live statistics table),
  then visibly narrowed down to just `D` the instant the run finished,
  since the *persisted* `convergence_histories` never had the other
  three at all. `E_ST`/`K_ST` are different: each is a genuine,
  independent O(total allele entries) pass over every locus's own
  frequency table, repeated every generation — the exact cost commit
  `b12679b` (`FIM-24`/`FIM-32`) measured skipping, when neither is
  watched, at roughly a 38% reduction in per-generation convergence-
  check cost at a many-alleles configuration. A new opt-in,
  `SimulationParams.track_expensive_statistics` (`doc/configuration.md`,
  a new checkbox in Configure's convergence group, off by default),
  computes both anyway, deliberately paying that same cost back, when
  their own display value in the trajectory panel/live statistics table
  is worth it. `ConvergenceMonitor` gained a new constructor-only
  `extra_statistics` parameter to carry this: it records a history for
  additional statistics alongside the watched ones without ever letting
  them influence the stop decision — the class does not need to know,
  and a caller never has to tell it twice, which of its own recorded
  histories is the subset actually deciding convergence versus which
  are merely along for the ride. The within-run sigma band (§7.2) stays
  scoped to exactly the watched statistics, its own documented contract,
  unaffected by either change.
- The trajectory panel (design §6.2) now also draws Whitlock (1992)'s
  identity-recovery closed-form curve, `f0(generation) = f_hat_0 * (1 -
  L**generation)` — a second, different theoretical overlay from the
  predicted-equilibrium reference line: a full curve over generations,
  not a single asymptote, and a genuinely different quantity (identity
  by descent, not `D`/`G_ST`/`E_ST`) under different modeling
  assumptions (an infinite-island, zero-mutation model, unlike the
  finite-island, nonzero-mutation formulas the equilibrium line already
  uses). Drawn in its own fixed color (`--fim-accent`) and dotted style
  (a new `.swatch-dotted` legend swatch), so it is never confusable with
  the dashed equilibrium/scrub-marker conventions already on this
  canvas, with its own legend entry, "f₀ (identity recovery, theoretical
  founder event)." `f0_initial` is fixed at `0.0` — Whitlock's own
  primary scenario, a deme founded from a single common ancestor — not
  derived from a run's own actual initial condition; fitting this curve
  to a run's own real starting state is tracked as its own, larger
  design question (`20260911-claude-sonnet-5-derived-differentiation-
  trajectory-design.md`, `selby/restricted`), not attempted here. Drawn
  unconditionally whenever `N`/`m` alone are plain scalars (matching
  `identity_recovery_half_life`'s own existing, identically
  unconditional presentation on Explore), regardless of the run's own
  chosen initial-conditions mode. Wired into the same three places the
  equilibrium line already reaches: live (from the first progress tick),
  the "done" push a live run ends with, and a reopened persisted run.
- The trajectory panel's own `D`/`G_ST`/`H_S`/`H_T` curves now always
- The trajectory panel's own legend is now a display-only toggle
  (design §6.2's own "user-selectable via a small legend-toggle, each
  watched or not"): clicking (or focusing and pressing Enter/Space on)
  a legend entry hides that one statistic's own curve — and its
  predicted-equilibrium companion, if drawn — from the canvas, without
  touching what is recorded, requested, or shown for any other
  statistic on the same plot (the sigma band, the identity-recovery
  curve, and the scrub marker are all unaffected). Purely a client-side
  filter over data already on the page; toggling a curve off never
  stops recording its own history. Resets to "everything visible" only
  when a genuinely new run starts or a different persisted run is
  opened — not on the ordinary running-to-completed transition of the
  same run, so a mid-run choice to hide a noisy curve survives into
  that run's own completed view.
- The GUI's own in-app Help screen now shows a short reframing note at
  the top of "Usage guide" and "Configuration reference," pointing out
  that a `fim run`/`fim stats` command line names the terminal
  equivalent of what the rail's own screens already do, and that every
  configuration field is also a Configure-screen control — closing a
  documentation-review finding that the two embedded docs (written for
  every reader alike, on purpose — see `dev/bin/generate-help-html`'s
  own module docstring on why a second, GUI-only copy is not built
  instead) can otherwise read as CLI-only inside an app with no
  terminal in sight. The note is generated-only (`dev/bin/
  generate-help-html`'s new `_GUI_REFRAME_NOTE`), never written into
  `doc/usage.md`/`doc/configuration.md` themselves, so the single-
  source-of-truth property the whole mechanism exists for is
  unaffected; a fuller restructuring of either document was considered
  and set aside as the wrong-sized fix — see
  `20260911-claude-sonnet-5-gui-help-content-tailoring-design.md`
  (`selby/restricted`) for the full investigation.

- Two additions to the Configure screen's own footer actions: a
  "Try a worked example…" pulldown, the identical shortcut Home's own
  card already offers — applies a built-in example's values in place,
  with no navigation away from Configure, since there is nowhere else
  to jump to; and a "Back" button, returning to whichever screen was
  showing right before Configure opened (the rail, the parameter
  strip, Home's own shortcuts, and the File menu can all reach
  Configure, so a fixed destination would be wrong most of the time).
  Both share their existing mechanism rather than a second,
  independent one: the pulldown reuses `home-example-select`'s own
  `applyPreset` and now-shared option-list builder, and "Back" is the
  identical `screen-help`/`screen-explore`/`screen-compare` return-
  screen contract, extended to Configure.
- The one built-in worked example this form has no way to represent (a
  genuinely per-locus `mu` — deliberate, documented scope, `doc/fim-
  gui-design.md` §6.2, not a bug) is now labeled "(view YAML only)" in
  every place it can be picked from — both worked-example pulldowns and
  the full "Load example…" picker — rather than looking identical to
  the other six until actually picked and failing. Picking it anyway
  now shows a small, non-blocking inline notice on whichever screen is
  showing, instead of a blocking native `window.alert`.
- Configurable storage locations: `--root`/`FIM_HOME`, `-R`/
  `--results-directory`/`FIM_RESULTS_DIRECTORY`, `--log-directory`/
  `FIM_LOG_DIRECTORY`, and `--preferences-file`/`FIM_PREFERENCES_FILE`
  each independently override where results, logs, and the desktop
  app's own preferences are written, in place of `fim.paths`/`fim.gui.
  preferences`'s own previously fixed resolution. `fim` and `fim-gui`
  accept all four as real flags; `fim --graphical`/a double-clicked
  packaged build honors the matching environment variables only, with
  no new flags of its own. The desktop app's Welcome panel confirms the
  results location once, on first launch, with a "Change…" folder
  picker; Settings offers the identical field afterward (read-only,
  with an explanatory hint, whenever a flag/variable already governs
  it), taking effect at the next launch rather than live. A fifth
  addition, `--logging-config PATH`/`FIM_LOGGING_CONFIG`, reads a
  standard-library `logging.config.dictConfig` YAML file in place of
  `-l`/`-L` entirely, for a logging setup — several loggers, several
  handlers, a custom formatter — `-L`'s own inline `key=value` options
  cannot express; it is not layered with `-l`/`-L`, whichever one is
  actually given wins outright, and every one of `fim`/`fim-gui`/`fim
  --graphical` honors it identically. See `20260918-claude-sonnet-5-
  configurable-storage-root-design.md` (`selby/restricted`) for the
  full design, including the four GUI-launch options considered and why
  a Settings change takes effect only at the next launch rather than
  live.
- A real "▶ Run this for real" handoff from Explore into an actual,
  executed run: seeds Configure with Explore's own current N/d/m/mu,
  navigates there, and pre-selects Configure's own Study picker at
  "New study…" (inline, no navigation away from Configure to create
  one first) — a soft nudge, not a requirement. Configure's own
  existing "🔮 Explore" button gains the identical treatment in the
  other direction, carrying its current N/d/m/mu into Explore rather
  than relying on a once-per-launch seed. A Study group's own row in
  Home's tree gains "Re-run all…", re-submitting every one of its
  member runs' own already-saved configurations as brand-new runs and
  attaching the results to the same Study — a fresh seed for each by
  default, or each run's own original seed, per a new Settings choice
  ("When re-running a study"). Explore's own axis selector drops its
  redundant "Sweep" label (the chosen axis was already named twice
  over without it) to leave that word free for a future feature. See
  `20260918-claude-sonnet-5-explore-to-study-run-handoff-design.md`
  (`selby/restricted`) for the full design and the usability reasoning
  behind each choice.
- Home is now one opinionated Experiment/Study/Run tree, replacing the
  former top-of-page shortcut cards ("New experiment," "New study,"
  "New run," "Explore") and the flat "Unsorted" bucket every run
  without a Study used to fall into. A run always belongs to a Study
  now — the CLI's own bare `fim run` (no `--study`) and the GUI's own
  unattached submissions both attach to an always-present default
  Study, inside a default Experiment, created automatically the first
  time either is needed, so a checkout that has never run anything
  still shows a real, clickable row to start from. Creation moved onto
  the row that receives it: an Experiment row's own "Create study…"
  creates and nests a Study in one action instead of two separate
  steps, and a Study row's own "Create run…" opens Configure with that
  Study already selected; a Study/Experiment can still also be deleted
  or copied from its own row. "Create experiment…," beside the filter
  bar, is the one action that stays at the page level, since a brand
  new Experiment has no row of its own to hang the action off yet.
  Deletion is now a universal Select/Select all/Delete idiom across
  every row kind (Run, Study, Experiment) — a checkbox per row and one
  "Delete selected" action, itemizing every kind involved in its own
  confirmation, replacing each Study/Experiment row's former standalone
  "Delete…" button. A Study's own expanded run list keeps the
  Today/Yesterday/Earlier date-bucket grouping "Unsorted" used to have,
  now generalized to any Study so a large default Study stays as
  browsable as Unsorted once was. Two narrower, related removals: the
  per-run "Add to study…" picker (its own "unclaimed by any Study" pool
  no longer exists to draw from) and Home's own free-text run filter
  (it only ever applied inside the now-removed Unsorted bucket; a
  Study's own expanded view was never filtered by free text even
  before this change — filtering now narrows by Study/Experiment name
  instead). See `20260918-claude-sonnet-5-home-tree-reorg-design.md`
  (`selby/restricted`) for the full design, the critique that motivated
  it, and each amendment made while building it.
- Double-clicking (or selecting and clicking "Open") a batch row on
  Home now opens the identical Results card a live batch's own
  completion shows, rebuilt fresh from its own persisted replicates
  (`Api.open_batch`) rather than the former "batch runs have no single
  trajectory" dead end — batch and scalar rows are symmetric now, with
  "Open replicate" (reached by expanding the row) unchanged as a
  separate way to open one specific replicate's own scalar result. A
  Study row's own new "Open…" pools every member run, and every
  replicate of every member batch, into that same card one level up;
  pooling never refuses on a mismatched parameter across members (say,
  two different `d` values) — only names it in a "varies across
  members" note, since intentionally pooling runs in the same
  parameter neighborhood is a legitimate, botanist's-own choice, not
  always a mistake. See `20260919-claude-sonnet-5-unified-batch-and-
  study-results-reopen-design.md` (`selby/restricted`) for the full
  design, including the supporting finding that motivated it: `fim.
  engine.deterministic_run_id` genuinely is a pure function of a run's
  own full configuration, engine backend included, so two runs sharing
  one deterministic id really are the identical computation, not merely
  similar ones.

### Changed

- **The worked examples run as the default batch.** Ten examples that pinned
  `n_replicates: 1` (a leftover from when the default changed from 1 to 200)
  now run as `fim run` does by default, an adaptively stopped batch: the
  K-allele, per-base mutation, stochastic migrant counts, stepping-stone,
  Kimura-Weiss, unequal-islands, equilibrium-split, Wright-Takahata, Jost
  Part VI and Dear-Nolan low examples. Their READMEs and the usage guide quote
  the batch mean and its confidence interval, the replicates that ran and the
  measured running time (20 seconds to about 55 minutes on a loaded 10-core
  machine). Three examples stay single runs because their subject is one run
  (the stopping combinator, the σ band, and a one-generation computation); each
  states why on its `n_replicates` line and in a "Why a single run" section,
  and a test enforces that. A few findings changed: the Jost Part VI batch
  gives D = 0.625 ± 0.010, a little above the published 0.604, and the
  stochastic-migrant batch (D = 0.082 ± 0.010) is indistinguishable from the
  continuous-migration batch (0.077 ± 0.010). The Dear-Nolan low single run's
  report is kept as test data for the convergence rule.
- **A batch's results say how it stopped, in sentences.** The results card
  states how many replicates ran and why the batch stopped (interval met, cap
  reached, planned replicates, or early stop off), each watched statistic's
  mean and confidence interval against its target, what an interval across
  replicates does and does not say, and, collapsed, every other statistic's
  meaning and interval. The statistics a batch watches are underlined, as in a
  single run.
- **The README leads with what the default writes.** The "Outputs" section
  describes the default batch's files first and the single-run files as the
  explicit `n_replicates: 1` case. The configuration reference's complete
  example and the usage guide's paragraph on an unconfigured run describe the
  default.
- **A sweep's plan states its work as a range.** `fim sweep plan` and the
  Sweep dialog used to give only an upper bound ("up to N generations").
  They now give the replicates and the generations each point may take, from
  the fewest (the burn-in, the batch minimum) to the most (the cap, every
  replicate), and the total in replicate-generations. A cap set below the
  burn-in counts as the whole range. The groundwork for estimated time and
  disk, which need the engine measured.
- **The statistics panel shows averages, and the explanations are messages.**
  A statistic's cell now shows its mean and standard error over the run's
  evidence window ("0.29 ± 0.06"), not the last generation's value, which is
  one noisy draw; the tooltip gives the average and the last value, labeled.
  What used to be crammed into the tooltip is now full sentences in the run
  messages: each watched statistic's average and whether it meets the target,
  one sentence on what a settled statistic still does, and a collapsed
  "Details for each statistic" group (meaning, spread, comparison with the
  prediction). The messages sit between the graphs and the results tables
  instead of at the bottom of the page, and the statistics a run watches are
  underlined in the table. A live statistic still inside its burn-in keeps its
  last value, dimmed.
- **`n_replicates` and `p_0` are named literally in the configuration
  reference.** Their headings no longer use `<sub>` markup, so searching for
  `n_replicates` finds its section, and a settings index near the top lists
  every setting with a link. The anchors are now `#n_replicates` and `#p_0`.
  The Wright-Takahata example explains why a settled statistic's line still
  wanders.

- **Replicate seeds come from `SeedSequence`.** Replicate `i` of a batch uses
  child `i` of `numpy.random.SeedSequence(seed)` (a 64-bit integer), not
  `seed + i`. Two batches with nearby seeds used to share replicates (`seed=100`'s
  replicate 2 repeated `seed=102`'s replicate 0); now they share none. A single
  run still uses `seed` itself, and a replicate's seed no longer depends on the
  batch size. **Every batch's numbers change** (the batch's first replicate no
  longer equals the single run with the same seed), so example outputs are
  regenerated. A seeded test of the Ryman and Leimar ancestral-heterozygosity
  effect had passed only because of the old seeds' luck on a step smaller than
  its own interval; it now checks the claim it can support.
- **The engine entry point states a configuration once.** `fim.engine.fim`
  (renamed `simulate_params`) repeated `gene_copies`, `m`, `mu`, and `d`
  beside `params`, with a check that the two agreed, and accepted
  `engine_backend`, `jit`, and the `auto` thresholds as overrides of `params`.
  It is now `simulate_params(params, *, store, run_id, clock, max_workers,
  store_factory)`; the backend settings are read from `params` only, so a
  configuration has one source of truth. Most code should call `fim.simulate`.
- **One module saves a run to a directory.** `fim.persistence.saved_run`
  holds the flow the command line and the desktop app each wrote their own
  copy of: run, build in a hidden directory, write every replicate's files,
  the summary and the batch manifest, publish atomically. `fim run` and the
  desktop batch runner now call it; the files written are unchanged.
- **One writer for a saved run's files.** `fim.persistence.artifacts` now
  holds `run_artifact_targets`, `convergence_history_rows`, and
  `write_run_artifacts`. They had been written twice, once private to the
  command line and once in the desktop runner, and the library needed the
  command line to supply the writer for saved runs. Now `execute_run_object`
  uses the shared writer by default (`write_artifacts` stays as an optional
  test seam), and `fim object` no longer passes it in. The files written are
  unchanged.
- **A run's ID names its science.** The ID no longer covers the engine
  backend, JIT, the `auto` thresholds, trajectory retention, or the storage
  settings under `expert`, so one configuration has one ID on every backend
  (`SimulationParams.identity_dict`; `to_dict`, and so the manifest, still
  records them). `max_concurrent_replicates` stays in the ID: in an adaptive
  batch it changes the numbers, because the first wave of replicates sets
  the averaging window of the later ones. Every run ID differs from earlier
  builds, and `fim.spec.run_identity(spec)` returns the ID for a `RunSpec`.
- **Statistics accept typed allele keys, and the package is typed.** The
  differentiation and distance functions now declare the allele-key type they
  already required (anything `operator.index` accepts) instead of `Any`, so a
  type checker rejects string or float keys at the call. `fim` ships a
  `py.typed` marker, so a researcher's mypy checks calls into it.
- **`fim.engine` is a package.** The 5,000-line `engine.py` became
  `fim/engine/` with `records`, `identity`, `tracking`, `report`, `summary`,
  `monitors`, `lanes`, `batch`, `lineal`, `backends`, and `api` modules. Every
  public name is still importable from `fim.engine` (it now declares
  `__all__`), and no trajectory, report, or manifest changed. Helpers that
  other modules imported by an underscore name are now public in their module
  (for example `fim.engine.lanes.build_replica_lane`,
  `fim.engine.backends.numba_is_available`, `fim.model.operators.
  expand_population_sizes`), and a new test (`test/test_public_surface.py`)
  fails on any new cross-module underscore import.
- **A run stops when its average is known to the precision you asked for:
  burn in, then average.** The old rule watched a trailing window and stopped
  when it looked flat, which a short window can do by chance: an earlier
  version of the Golden Part VI example stopped at generation 400 on a lucky
  stretch. A run now waits out a burn-in (`convergence_burn_in`, derived as
  `ceil(k tau)` generations with `k = max(5, ln(2 / precision))`, where `tau`
  is the model's relaxation time), then averages, and stops only when the
  average's standard error, corrected for how correlated consecutive
  generations are (Geyer's estimator), is at most `precision` divided by the
  normal quantile of `confidence`, with at least 50 effective samples. Checks
  fall at doubling window lengths. `precision` (default 0.01, plus or minus)
  and `confidence` (default 0.95) replace `convergence_tolerance` and
  `convergence_window`; `max_generations` stays a derived safety cap
  (`burn_in + 15 tau`, never below 200,000). A run that reaches the cap says
  "hit the cap", reports the average and error bar it really has, and, in
  `report.json`, projects how many generations the precision would need. The
  report gains `window_statistics` for every recorded statistic: the average,
  its standard error, the window, the effective sample size, a Geweke
  z-score and whether the noise was adequate. Results and run ids differ from
  earlier versions. See [Convergence](doc/convergence.md).
- **`D` and `G_ST` are watched together by default.**
  `convergence_statistic` now defaults to `["D", "G_ST"]` with the `all`
  combinator, so a run stops only when both are settled. Any global statistic
  (all 25) can be watched; an unbounded one such as an allele count takes a
  relative precision, and `statistic_precision` sets a per-statistic
  plus-or-minus.
- **Batches average each replicate, then compare the replicates.** Each
  replicate burns in and averages over a window that all replicates share,
  so a batch's interval is an across-replicate Student's-t interval of
  independent averages. The first wave's window is a multiple of `tau`; later
  replicates use a window measured from the earlier ones
  (`precision_method: interval`) or from a planned replicate count
  (`planned_replicates`), and `replicate_averaging_window` fixes it. The
  window depends only on the configuration, never on the number of CPUs or the
  engine backend, so a batch gives the same numbers on every machine.
- **Both ways of averaging `D` and `G_ST` are reported.** `convergence_estimate`
  chooses between the mean of the per-generation values (`mean_of_values`,
  the default), the value of the means by the delta method (`value_of_means`),
  or `auto`, which picks per check. The report records both estimates and the
  one used.
- **The worked examples are regenerated under the new rule.** The two
  engine-timing batches average 100 generations; Golden Part VI converges at
  generation 176,575 with `D` = 0.608 +/- 0.004; Dear-Nolan low reaches its
  cap and says so. The temporary 10,000-generation caps are gone; six
  long examples thin their trajectory files. Every example names its
  `engine_backend`, so it runs the same way from the command line and from the
  desktop app.
- **Trajectory files are written through one open handle.** The JSON Lines
  trajectory writer re-opened `trajectory.jsonl` for every generation, which
  cost several milliseconds per generation on macOS, about three quarters of
  the writing time at 30 loci. It now keeps one append handle open per run
  and still flushes every generation, so an interrupted run keeps every
  complete line and the live view still sees each generation. The files are
  byte for byte the same. A run releases the handle when it ends, fails, or
  is cancelled, before its output directory is published. Rows are also
  encoded without calling `json.dumps` for each one (about six times faster),
  with identical output.

- **`engine_backend: auto` now picks the array engine for infinite alleles,
  and no longer fails without numba.** `auto` chooses `generational-vector`
  whenever migration is continuous, `jit` is off, `numba` is installed and `d`
  is at least `auto_vector_min_d` (and, under finite alleles, every locus fits
  under `auto_vector_max_capacity`, which infinite alleles does not need).
  Because the engines give identical results, this changes how fast a run
  finishes and nothing in its output but the manifest's `engine_backend`
  field. A machine without `numba` gets `generational` instead of an error,
  and `jit: numba` under `auto` gets `generational`, the one engine that has
  the toggle. Finite-alleles `generational-vector` runs now follow
  `lineal`'s realization, not the earlier engine's, so a finite-alleles run
  archived under the earlier engine does not reproduce row for row (its
  statistics agree).
- **Loading a configuration no longer changes your Settings.** In the
  desktop app, loading an example, a preset, a YAML file, or a saved run
  (Home's Clone, or Run it) used to copy its execution engine,
  n<sub>replicates</sub>, generation cap, convergence timing and the other
  run settings into Settings for good, so one lineal, one-replicate example
  left every later New configuration on lineal with one replicate. The
  loaded values now apply to that run only, and New configuration starts
  from your Settings again. When they differ from your Settings, a notice
  on Configure and on the Run card lists each difference (this run's value
  beside your Settings value) with a **Make these my Settings** button and
  a Dismiss button; a "run settings" item in the parameter strip stays
  while they differ. Max workers, a machine setting no configuration
  names, is unchanged. See
  [Loading a configuration does not change your Settings](doc/gui/configure.md#loaded-run-settings).
- **Settings decides whether the expensive statistics are tracked.**
  Configure's "track E<sub>ST</sub>/K<sub>ST</sub>/A<sub>CGD</sub>/δ<sub>G</sub>/I
  for display" checkbox is gone. The desktop app now sets
  `track_expensive_statistics` on every run, batch, sweep and saved file
  from Settings, "Statistics shown": on while any of the five is shown,
  off once all are hidden. `fim run` and `fim sweep` still use the key as
  written in the file. See
  [track_expensive_statistics](doc/configuration.md#track_expensive_statistics).
- **The convergence combinator is a pair of radio buttons.** "Stop the run
  when all watched statistics have settled" (the default) or "any one
  has", at the foot of Configure's "convergence statistic(s)" panel. The
  help now explains that under `any` the other watched statistics may
  still be trending or imprecise when the run stops.
- **Settings sections are easier to read.** Each section's explanatory
  text is now separated from its first field the way the top section's
  fields are, and "Convergence timing" is now "Convergence".
- **Every example has a name, a description, a class, and its committed
  output.** `doc/examples/classes.yaml` groups the examples for the
  Examples dialog, each `config.yaml` carries its labels and
  `_read_only: true`, and each example directory holds its run's
  `manifest.json` and `report.json` (or `summary.json` and the
  replicates' files for a batch), regenerated by
  `dev/bin/regenerate-example-outputs` and checked by the slow
  `test/test_doc_examples.py`. Dear-Nolan high gains a `config.yaml`:
  `reproduce.py` now derives its near-equilibrium start into it as an
  explicit `p_0`, and the example runs with `fim run` like the others.
- **New configurations start diploid.** The desktop app's ploidy used to start
  blank, and a blank ploidy refuses to run ("ploidy must be chosen"), so a
  first-time botanist could not start a run and saw no graphs until they found
  the ploidy field. New configurations now start on diploid (Settings'
  "Default ploidy", still changeable; "Ask me each time" keeps the blank
  behavior and is remembered). The simulator is unchanged: it counts gene
  copies, so 225 diploid individuals is 450 gene copies.

- **The scatter's color key sits under the plot, and the two default graphs
  are the same height.** The key (the ring for the most frequent allele, and
  what each count color means) used to be drawn inside the plot, on top of the
  data; it is now a row beneath it, replacing the "Generation" caption, since
  the scrubber already names the generation. The scatter and trajectory panes
  now share one height: the scatter stays square and the width the two share
  moves between them.
- **`deme_weighting` now defaults to `equal`** (was `size`). It only
  affects E_ST, and only when demes differ in size; `D` and K_ST already
  weight demes equally, so E_ST now follows the same convention unless
  `size` is asked for. Because the value is part of the recorded
  configuration, a configuration that omits the key gets a different
  auto-generated run id than before (so earlier default runs are not
  cache hits); set `deme_weighting: size` to reproduce them.
- **The desktop app asks for ploidy, then individuals, instead of gene
  copies.** Configure's first population field is now **ploidy** (haploid,
  diploid, triploid, tetraploid) with no default, and `N` is the number of
  *individuals* per deme; the app multiplies them into the gene-copy `N`
  the simulator and the YAML format use. A blank ploidy is refused with
  "ploidy must be chosen". Settings gains a **Default ploidy** so new
  configurations can start on one. The Run card's parameter strip and
  Home's run summaries show individuals with their ploidy ("225
  diploid"); Explore stays in gene copies and converts when handing off to
  Configure. Worked examples declare `ploidy: 2` (their `N` is unchanged,
  so every documented number still holds).

- The desktop app's Settings dialog (top-right of the top menu bar) now
  holds every field that describes *how the computation runs*, as
  global defaults every new configuration starts from: execution
  engine, `n_replicates`, `max_generations`, the convergence-loop
  timing pair (window/tolerance), `replicate_confidence`, `jit`,
  `auto_vector_min_d`, `auto_vector_max_capacity`, `max_workers`, and
  `max_concurrent_replicates`. Configure's own form has no separate copy
  of any of these — editing them in Settings is the only way to change
  them, and a submitted run always uses whatever Settings currently
  holds; `jit`/`auto_vector_min_d`/`auto_vector_max_capacity` are new
  here, with no prior GUI representation at all. Significant digits and
  appearance (dark-mode override) relocated into Settings too, from
  Configure's Structure panel, where they had never really belonged
  (neither is a `SimulationParams` field). `convergence_statistic`
  (which statistic(s) to watch) and `convergence_combinator`,
  `track_expensive_statistics`, and the within-run σ band all stayed in
  Configure, judged experimental/scientific per-run choices rather than
  administrative defaults — a fresh configuration already gets a
  sensible single-statistic default for the first of those two, so no
  system-wide Settings copy is needed. A real, reported request, revised
  once after an initial version duplicated the convergence-selection
  group into both places: "settings that are about selecting and
  controlling the backend definitely go in Settings, and experimental
  parameters are on Config card." Saving Settings now also dismisses the
  dialog, fixing a real, reported bug where a successful save left it
  open, indistinguishable at a glance from a save that silently failed.
- `fim init`'s starter config now sets `n_replicates: 200`, the
  documented library default, rather than pinning it to `1`. The
  desktop app's own fresh-configuration default follows the same value
  (via `fim.gui.config_form.starter_form_values`, the single source both
  already shared) — reversing the explicit `n_replicates: 1` override
  introduced when the library default itself first changed from `1` to
  `200` (to preserve a first-time user's one quick scalar run at the
  time), on a real, reported request: the target default behavior for a
  new configuration is to converge on confidence intervals out of the
  box, not to hand a first-time user an unannounced single scalar run.
  `fim init`'s own regression test is renamed and inverted to match. The
  packaging smoke tests in `.github/workflows/beta.yml`/`ci.yml` (which
  shrink a freshly `fim init`'d config for a fast CI run) now explicitly
  pin `n_replicates: 1` of their own, preserving their existing
  scalar-run assertions rather than inheriting the new default.
- Loading a preset or a hand-picked YAML file (File → "Open
  configuration…") now also updates Settings' own execution-default
  fields to match whatever was just loaded — the one deliberate
  exception to "no per-run override" the Settings-dialog redesign above
  otherwise established. Without this, a loaded configuration naming a
  specific `engine_backend`/`n_replicates`/etc. would have been silently
  ignored in favor of whatever Settings already held, since Configure's
  own form no longer submits any of those fields itself. Merely opening
  the preset picker (which probes every preset's own loadability) never
  triggers this — only actually choosing one does.
- `fim.statistics.differentiation`'s `FrequencyTable` type alias narrowed
  from `Sequence[Mapping[Any, Any]]` to `Sequence[Mapping[Any, float]]`,
  and `DemeWeights` from `Sequence[Any] | None` to
  `Sequence[float] | None`. A type-annotation change only — a `TypeAlias`
  has no runtime representation here, so every input accepted before is
  still accepted, and no validation, coercion, or arithmetic path
  changes. A `str`, `None`, or `Decimal` frequency, all of which already
  raised `TypeError` at runtime, is now also caught by the type checker;
  a `fractions.Fraction` or `numpy.float32` frequency stays legal at
  runtime but becomes a static type error, a freedom nothing in `src/` or
  `test/` exercises (both production callers already coerce with
  `float(...)`). The *key* half stays `Any` deliberately and is now
  commented as such: `Mapping`'s key parameter is invariant, so
  `Mapping[AlleleId, float]` — what `ModelState.frequency_map` returns
  and `fim.model.initial` passes straight through — is not a
  `Mapping[int, float]`, and no concrete key type admits every legal
  caller. See the 2026-09-12 API-compatibility-policy design, Approach D,
  for the measurements behind both halves.
- Documentation review: `README.md`, `doc/usage.md`, `doc/configuration.md`,
  `doc/fim-simulator-design.md`, and `doc/examples/*/config.yaml` corrected
  against the current codebase. `n_replicates`'s default changing from `1`
  to `200` (below) had left several worked examples, the "complete example"
  in `doc/configuration.md`, `doc/fim-simulator-design.md`'s own §12
  walkthrough, and two `doc/examples/*/config.yaml` files silently
  describing a scalar run while actually running as a 200-replicate
  adaptive batch on the current default — every one now states
  `n_replicates: 1` explicitly, the same fix `fim init`'s own starter
  config already needed and got. `locus_aggregation` (below) had shipped
  with no `doc/configuration.md` entry at all; added, with a validation-
  summary row and a corrected description of `report.json`'s own `D`/G<sub>ST</sub>
  aggregation in `doc/usage.md`. `doc/fim-gui-design.md` and `doc/fim-
  gui-test-plan.md` had fallen behind the botanist GUI redesign's own
  shipped reality (the persistent rail, the two-panel Configure screen,
  and the File/Run/Help-only menu bar superseding the six-tab modal
  system and five-menu bar both documents still described; the test-plan
  table listed 18 of the real 37 `test/gui/` files and 202 of the real 446
  tests) — both corrected, with a documented gap remaining (Explore/
  Compare/Home enrichment, tooltips, dark mode, the welcome panel, and the
  σ-band/predicted-equilibrium overlays still need a fuller design-doc
  pass in `doc/fim-gui-design.md`). `doc/usage.md`'s own GUI screen table
  gained the Home recent-runs enrichment, the live/σ-band/predicted-
  equilibrium trajectory panel, the Compare trajectory overlay, and the
  Presets/dark-mode/welcome-panel saved-preference additions it was
  missing.
- `doc/fim-simulator-design.md`'s own Appendix B (the engine backend
  benchmark tables, B.1 through B.6) moves to a new standalone document,
  [`doc/fim-engine-backend-benchmarks.md`](doc/fim-engine-backend-benchmarks.md) —
  a living reference doc like `doc/configuration.md`, not a dated design
  note, so it carries no version-pinned metadata footer, matching that
  precedent. The appendix's own tables and provenance stamps moved
  verbatim; `doc/fim-simulator-design.md` keeps a short pointer in the
  appendix's place, and every cross-reference to it (§9.1's own table,
  `dev/bin/generate-heatmap-queue`'s inline comment) now points at the new
  file.
- `n_replicates`'s own default changes from `1` to `200`, and
  `replicate_tolerance`'s own default changes from unset (`None`) to
  `0.01` (matching `convergence_tolerance`'s own default) — an
  unconfigured run now computes a real, adaptively-stopped confidence
  interval by default instead of a single, uncertainty-free-looking
  point estimate. An explicit `n_replicates: 1` still gives the exact
  same single-run behavior as before; an explicit `replicate_tolerance:
  null` disables the adaptive stop entirely (an absent
  `replicate_tolerance` key now means "use the `0.01` default," not
  "disabled" — those were the same thing when `None` was the default).
  `SimulationParams.to_dict()` now always includes `replicate_tolerance`
  (`null` for `None`), never omits it, so `from_mapping(params.to_dict())
  == params` holds unconditionally regardless of which default is
  current.
- `report_for_state`'s own `"D"`/`"G_ST"` fields now pool `H_S`/`H_T`
  across loci first and compute one `D`/`G_ST` from those pooled values
  ("ratio of means"), instead of averaging each locus's own `D`/`G_ST`
  ratio across loci ("mean of ratios") — a real, measured accuracy
  improvement, not a stylistic change: against the exact gene-identity
  recursion at this project's own reference scale, "ratio of means"
  landed within 0.25% of the recursion's own prediction where "mean of
  ratios" was off by 1.88% (up to 4.84% of `D` alone, 3.4 standard
  errors of the mean, in the worst individually measured scenario;
  `G_ST`'s own denominator blends both identities and damps the effect
  to 0.73%). "Mean of ratios" suffers a Jensen's-inequality-style bias
  from unstable small-denominator per-locus ratios that pooling before
  dividing avoids; "ratio of means" is also what the exact recursion
  itself predicts, since `G_ST`/`D` are both linear in `H_S`/`H_T`.
  A new `locus_aggregation` setting (`"ratio_of_means"`, the new
  default, or `"mean_of_ratios"`, this project's own original behavior)
  lets a caller opt back into the old numbers for comparability with
  literature or prior analyses that used them, not because "mean of
  ratios" is the better estimator. `H_S`, `H_T`, `H_ST`, `E_ST`, and
  `K_ST` are all unaffected — each is already a linear mean across
  loci, with no such ambiguity to resolve. R3 in `20260903-claude-
  opus-5-gene-identity-recursion-fim-implications.md`'s own remediation
  sequencing (a private companion document, not part of this
  repository — see `doc/migration-conventions.md`'s own "Who this
  document is for" section); pinned against this project's own
  validation-harness oracle by `test_report_for_state_ratio_of_means_
  matches_the_pooled_oracle`.
- `fim.reanalyze.reanalyze_trajectory` no longer materializes an
  entire persisted trajectory into one list before selecting the one
  requested generation's rows out of it (`doc/20260906-gpt-5.6-open-
  issues.md`, the restricted-repo open-issues tracker, item 9) — it now
  streams `JSONLTrajectoryStore.read` in a single pass, retaining only
  the selected generation's own rows. This is a narrower win than the
  issue's own "stream rows and retain only the requested generation"
  wording suggests: `verify_trajectory_integrity`'s full-file SHA-256
  digest check already reads every byte in fixed-size chunks regardless
  (unweakened, still required — the tamper/corruption check this
  project relies on), and the independent distinct-generation-count
  consistency check genuinely needs every row's own generation number,
  not just the requested generation's. Neither check is skipped or
  shortened. The real, achievable savings is holding only one
  generation's rows in memory at a time instead of every row the
  trajectory has ever recorded — for `generation=None` (the "final
  generation" default), a single-pass rolling-maximum buffer resolves
  which generation is highest without assuming `JSONLTrajectoryStore.
  read`'s own file-order guarantee ("oldest first") implies rows arrive
  sorted by generation, which it does not promise. Every existing error
  case (a missing/malformed requested generation, an empty trajectory,
  a generation-count mismatch, a tampered file) raises with unchanged
  wording and type. New `weakref`-based liveness regression tests
  (`test/test_reanalyze.py`) prove peak simultaneously-live rows stays
  near one generation's own row count regardless of total trajectory
  size, rather than a wall-clock timing measurement.
- Home's own recent-runs list (`open-run.js`): the "Ended" column drops
  its fractional seconds (`2026-09-12T13:54:36Z`, not `...:36.292444Z`)
  for display only — grouping and free-text filtering still use the
  full, untrimmed timestamp. Every date-bucket group (`Today`,
  `Yesterday`, `Earlier`, and `Earlier`'s own per-date sub-groups, see
  below) now starts collapsed by default rather than expanded, and a
  group's collapsed/expanded state now persists across visits to the
  screen for the life of the window instead of resetting on every
  visit — a group id is tracked the first time it is ever seen
  (`ensureGroupDefaults`) so a newly-appeared group still defaults
  closed without disturbing a group the user already toggled earlier.
  `Earlier` is now itself a parent group broken down by literal
  calendar date (`Earlier > 2026-09-09`, `Earlier > 2026-09-05`, ...,
  newest first), each with its own independent collapse state, rather
  than one flat, potentially very long bucket.
- `_run_config_summary`'s own field order moves `seed` to the end
  (`N`, `d`, `m`, `mu`, `mutation_model`, `seed`) — the field a reader
  cares about least when scanning Home's own Configuration column (or
  Compare's differing-fields legend, which shares this same summary)
  for "what's different about this run."
- Double-clicking a run row on Home opens it directly (final
  generation, no differentiation-q sweep), the same shortcut a batch's
  own "Open replicate" button already gave one replicate at a time —
  no separate click into the row, then a second click on "Open." A
  batch row's own double-click is a safe no-op (its single-click
  handler already explains why there is no single trajectory to open
  this way).
- The Generation/differentiation-q sweep controls move from the old
  "Open a run…" screen to the Results card itself
  (`#results-reanalyze-controls`, inside the unified run view's own
  `completed` state) — choosing a different persisted generation, or
  requesting a sweep, now happens *after* a run is already showing
  (live-just-finished or reopened alike), re-analyzing it in place via
  a "Re-analyze" button, rather than having to be chosen blind before
  opening. Opening a run (via the "Open" button, a recent-run row's own
  double-click, or a batch's own "Open replicate") always starts at the
  final generation with no sweep now; `Api.open_run`'s own return
  payload and `_drain_run_messages`'s own live `"done"` push both gained
  a `trajectoryPath` field so the Results card knows what to re-analyze
  either way. Hidden for a batch's own `completed` view, which has no
  single trajectory of its own.
- The Results card's two effective-allele rows relabeled from the
  verbose "Effective alleles (within-deme)"/"Effective alleles (total)"
  to `<sup>H</sup>D<sub>S</sub>`/`<sup>H</sup>D<sub>T</sub>` — the
  differentiation-measures guide's own notation (`doc/jost-
  differentiation-measures.md`) for the effective number of alleles
  derived from `H_S`/`H_T`, `1/(1-H)`. Matches this same statistics
  panel's own established convention of rendering a name's `_`-suffix
  as a real subscript rather than spelling out what a statistic means.
  A batch's own Results card (`n_replicates` greater than one) never
  showed these two rows at all — found immediately after the relabel,
  from a real user's own comparison of the scalar and batch views.
  `renderBatchSummary`'s own six-row batch summary table now carries
  the identical two rows too, each the cross-replicate confidence
  interval for its own statistic (`Api._effective_allele_interval_
  summary`, the batch counterpart of the scalar transform above) rather
  than a single point. Building this surfaced a real, previously
  unexercised crash: `replicate_summary`'s own Student's-t interval is
  symmetric and knows nothing about `H_S`/`H_T`'s own true `[0, 1)`
  domain, so a small, high-variance batch (confirmed live with as few
  as two replicates) can produce a `low`/`high` edge at or past `1.0`,
  which `effective_allele_count` rejects outright — `Api._clamped_
  effective_allele_count` now clamps each interval edge to that domain
  before the transform, the identical "the true value cannot lie
  outside a statistic's own known range" reasoning already applied
  elsewhere in this codebase, just newly needed here.

### Removed

- **The within-run sigma band and the old stopping settings.** The engine's
  within-run sigma band (and Configure's toggle for it) is gone, because the
  run view now draws its bands from the evidence window: a standard-deviation
  band and a standard-error band of the average, `trajectory_band_width` 1 or
  2. `convergence_tolerance` and `convergence_window` are replaced by
  `precision` and `convergence_burn_in`.
- **The JSON Lines trajectory store is gone.** `JSONLTrajectoryStore` and its
  hand-built row encoder (`fim.persistence.jsonl_store`) are removed, and
  `fim.persistence` now exports `BinaryLogStore` in its place. A trajectory is
  always a `trajectory.tlog`; run folders that hold only a
  `trajectory.jsonl` from an earlier version are no longer read, so rerun them
  or keep the older release for them. Text is made on request with
  `fim export`. The stores' tests and the benchmark tool follow:
  `dev/bin/benchmark-engines --save-trajectories` now writes one `.tlog` per
  replicate in a directory per backend.
- `fim.convergence.criteria.AnyCriterion`/`AllCriterion`, the two
  criterion-combinator classes for stacking several stability *rules*
  over one shared statistic's history. They were exported publicly
  (`fim.convergence.__all__`) but never constructed anywhere in
  production code (`src/fim/engine.py`'s three `ConvergenceMonitor`
  call sites, and `src/fim/model/initial.py`'s own equilibrium monitor,
  build only `TrailingWindowCriterion`/`ConfidenceIntervalCriterion`),
  and no configuration key ever offered a way to request one; the only
  tests exercising them were direct, isolated unit tests of the classes
  themselves, never through `ConvergenceMonitor`. They combine a
  different axis than `ConvergenceMonitor`'s own `combinator` setting
  (which agrees across several *statistics*, each judged by the *same*
  criterion, and remains unchanged) — retrofitting them onto that
  existing logic would not have been a behavior-preserving refactor,
  only new, currently unneeded configuration surface for combining
  several *criteria* on one statistic. Removed as dead public API
  rather than left in place on the chance of a future use; see the
  2026-09-06 open-issues rollup, item 11, for the full analysis and
  rejected "wire them in" alternative. No deprecation cycle: this is a
  manually versioned, internally developed library with no known
  external consumers, so a straight removal with this note is this
  project's own established practice for a pre-existing but unused
  public name.

- **"Re-run all…" and its setting.** A run is fully determined by its
  configuration and seed: running the same configuration again gives
  byte-identical trajectories and reports (checked for a single run and for a
  batch, run sequentially and in parallel), so re-running with each run's own
  seed changed nothing, and re-running with new seeds is simply new runs.
  **Re-run all…** on a study and **When re-running a study** in Settings are
  gone.
- **"Add to experiment…" on a study row.** A study is placed in an experiment
  when it is created.

### Fixed

- **Opening a second document could crash the page outright.** A Run-card
  cache (`window.fim._lastRunCardLayout`) is updated one key at a time —
  `setGraphColumns` writes `columns` alone, `setVisibleGraphs` writes
  `graphs` alone — so the cache could legitimately hold only one of the
  two keys at once, reachable in the narrow window before the page's own
  initial Settings fetch (`loadRunCardLayout`) has resolved. Opening a
  second document while the cache was in that state (`columns` set,
  `graphs` never touched — `showGraph`, unlike `setVisibleGraphs`, does
  not update the cache at all) threw `TypeError: Spread syntax requires
  ...iterable not be null or undefined` and left the page dead, caught
  live by CI (`test_scrubber_and_graph_state_restore_for_each_document`).
  `getGraphStageState`'s own lazy initializer now checks `graphs` and
  `columns` independently rather than assuming a truthy cache always
  carries both, falling each back to its own default on its own. A new
  deterministic regression test forces exactly this partial-cache state
  (rather than relying on winning the same race CI happened to lose) and
  confirms opening a second document no longer crashes.
- **The desktop Configure form silently dropped four loaded configuration
  settings — and, in between, "Run" stopped running anything at all.**
  `locus_aggregation`, `trajectory_keep_last`, `trajectory_keep_burn_in`,
  and `history_format` were real, loadable `SimulationParams` fields that
  neither `all_fields()` nor `params_to_form_values` named, so "Open
  configuration…" on a YAML file setting any of them rendered the form
  with no error and then silently reverted the field to its default the
  moment the form was submitted — for `locus_aggregation`, a
  `D`/`G_ST`-changing, run-ID-changing difference with no warning at all,
  contradicting `load_yaml`'s own "loads identically here, error for
  error." All four are now plain form fields (`locus_aggregation` beside
  `deme_weighting`; `trajectory_keep_last`/`trajectory_keep_burn_in`/
  `history_format` beside the rest of the trajectory-retention cluster),
  round-tripped by `params_to_form_values` the same way every other field
  already was, and all four are also Settings-level run defaults
  (`DEFAULT_RUN_SETTING_FIELD_NAMES`): none has a live Configure widget,
  and a field without one needs that membership for its value to reach a
  submission at all — `collectFormValues` builds a submission from the
  `<form>`'s own `FormData`, so a name with no element is simply absent
  from it, and a first attempt at this fix that added the four fields
  without also adding them there briefly made every "Run" submission —
  not only one touching a non-default value — fail validation silently,
  redrawing the same screen with no visible error. New tests enumerate
  every `SimulationParams` field against `all_fields()` and
  `params_to_form_values` directly, and submit a form missing exactly
  these four keys, the way the real page actually does, so both failure
  modes are now caught by the suite.
- **A saved run's checkpoint pointer could name a checkpoint already
  deleted.** `commit_checkpoint` deletes a run object's previous checkpoint
  right after writing `run.json`'s pointer to the new one, on the strength
  of a comment claiming the pointer was already durable at that point — it
  was only atomically renamed, never flushed to disk. Power loss in that
  narrow window could leave `run.json` still naming the just-deleted
  checkpoint, making the object unresumable. `run.json` is now written
  with the same flush-then-rename-then-flush-the-directory durability
  `publish_checkpoint` already gives a checkpoint's own files
  (`paths.write_text_atomically`'s new `durable` flag). New tests confirm
  the flush actually happens, by intercepting it, at both layers.
- **Compacting a sweep could leave a run's manifest truncated, or stale
  relative to its own trajectory.** `write_manifest`/`write_batch_manifest`
  wrote `manifest.json` in place (`open("w")` then `json.dump`); a crash
  mid-write left a truncated file, and `fim sweep compact`'s own
  `compact_run`/`_compact_replicate` call these on an already-published,
  live run directory, not a fresh one about to be renamed into place.
  Both now write through `paths.write_text_atomically`, so a reader always
  sees the old manifest or the new one, never a half-written one. A
  narrower, inherent gap remains between tapering a trajectory (its own
  atomic rename) and writing the manifest that names its new digest: a
  crash in between still leaves the manifest's recorded digest stale
  against the already-tapered file, which `verify_trajectory_integrity`
  then (correctly) refuses. A new regression test confirms the documented
  recovery holds: re-running compaction on a run left in exactly that
  state repairs it, rather than raising on a file it did not expect to
  already be tapered.
- **`fim sweep resume` recomputed every point `fim sweep compact` had just
  reduced.** A compacted point's run holds less than the sweep's own
  `recording:` block still asked for (compaction never touched it), so
  `run_satisfies` saw every compacted point as `short`, and a routine
  `fim sweep resume` recomputed each one in full, silently reverting the
  compaction and re-spending the sweep's CPU and disk. `compact_sweep`
  now lowers the Study's own stored `recording:` block to the target
  level once it actually reduces a point, so a later resume (or `fim
  sweep status`) asks the same question compaction already answered. A
  point left alone by `--keep`, a read-only run, or one shared with
  another Study is unaffected: its own recording already satisfies a
  request this can only ever lower, never raise. New regression test:
  compact, then confirm nothing is pending and a real resume changes
  nothing.
- **Study/Experiment deletion and the GUI's bulk Run delete trusted any
  path they were handed.** `fim study delete`, `fim experiment delete`,
  the GUI's `delete_runs`/`delete_selected`, `supersede_run`, and
  `add_run_to_study` all `shutil.rmtree`ed, or recorded for later
  deletion, a directory with no check that it was actually a Run: a
  Study/Experiment manifest entry pointing at an unrelated directory (a
  `..`-escaping relative entry, or any other path) was deleted outright,
  and an empty string resolved to, and deleted, the process's own
  working directory (`delete_runs([""])`). Every one of those call
  sites now requires the target to be an actual Run or Run object
  (`manifest.json` or `run.json` present) before deleting it or
  recording it into a Study; a target that fails this check is refused,
  loudly, instead of silently deleted or silently skipped. A Run
  published outside the results directory on purpose (`fim run -o
  SOME/OTHER/PATH --study X`) is still deleted along with its Study,
  exactly as before — that deliberate, tested feature is unaffected.
  `fim study delete`/`fim experiment delete` also gained `--dry-run`
  (print which run directories would be deleted; delete nothing) and
  `--keep-runs` (delete only the grouping; keep every run it
  referenced). New regression tests cover an empty-string entry, a
  path with no manifest, and a `..`-escaping manifest entry, at both
  the persistence layer and the GUI bridge.
- **A legitimately configured run could abort at generation 0.** `G_ST`,
  `H_ST`, and `D` clamped their result to `[0, 1]` only within a flat
  `1e-12` margin, then raised `ArithmeticError` beyond it. $G_{ST}$'s
  `/ H_T` and $D$'s/$H_{ST}$'s shared `/ (1 - H_S)` amplify an ordinary,
  fixed rounding error as their own denominator shrinks toward zero, so a
  run approaching fixation (a small `initial_concentration`, or many
  per-deme-private alleles pushing `H_S` toward `1`) could raise instead
  of reporting a bounded statistic — reproduced through `fim.simulate`
  with `initial_concentration: 0.05` and at the statistics layer with
  Dirichlet-sampled and 15,000-allele-per-deme tables. The clamp's
  tolerance is now conditioning-aware: it widens by the formula's own
  denominator, keeping the hard error only for a value actually beyond
  that widened margin. Mirrored in Backend V's compiled kernel so its
  status flag does not force every such generation back onto the slower
  Python path. New regression and property tests cover both the
  near-fixation and many-allele routes to a tiny denominator.
- **Saved runs fail at their first checkpoint without `numba`.** On an
  install without the optional `numba` dependency (including the Windows
  ARM64 and Intel macOS builds), the trajectory log's plain-Python codec
  returned a NumPy `int32` row count. It reached the checkpoint document,
  which refused it ("checkpoint payload is not JSON-safe"), so a saved run
  stopped with a run error and could not pause or resume. The plain codec
  now returns the same built-in types as the compiled one. New tests compare
  result types, not only values, and write a real checkpoint with `numba`
  hidden, so the suite catches this even where `numba` is installed.
- **Test suite fails without `numba`.** Seventeen Backend V
  (`generational-vector`) tests failed instead of skipping on an install
  without the optional `numba` dependency. Tests that run Backend V now
  skip without it. Backend-selection tests (capacity ceilings and the
  `auto` choice) no longer need `numba` at all: they mark it as available
  and still run, because selection never compiles anything.
- Desktop statistic tooltips, result messages, comparison summaries, and
  sweep/Explore readouts and chart labels use scientific subscripts and
  superscripts from the statistic catalog. Native statistic menus spell out
  script positions and show the selected mathematical symbol alongside.
  Configuration keys, command-line names, and saved output fields are unchanged.
- Generated references now render statistical symbols with the same
  scientific notation as the hand-written docs. Docstrings use math
  forms such as `$G_{ST}$`, `$H_S$`, `$H_T$`, `$D_m$`, and
  `$G^\prime_{ST}$` in prose contexts, while configuration keys and
  output-field names remain code-form identifiers where the text
  refers to machine interfaces. Convergence, identity-recursion, migration,
  and comparison equations use TeX math fences instead of code blocks.
  The generated `src/fim/API.md` and `test/TESTS.md` now render correctly
  under GitHub Flavored Markdown.

- **Run simulation no longer starts a second run during a run.** The desktop
  app accepted a second run while one was in flight, from Run, the Run menu,
  or Configure's own Run button. The second run took over the first run's
  Cancel, and closing the window could then report nothing running. A start
  during a run, or during a sweep, now says why it cannot start and leaves the
  running view alone; a saved run's Start or Resume on Home does the same. Two
  starts that arrive together cannot both begin.

- **Separate CI artifact assembly from the test budget.** Every Python
  version still runs all non-slow tests, coverage, documentation checks,
  and installed-wheel smoke tests. Distribution assembly now has its own
  bounded step instead of consuming the test step's remaining time.

- **The packaged macOS and Linux builds are smoke-tested on the default.** Their
  smoke steps pinned one run and never ran the default batch (the Windows steps
  already did); they now also run a shrunken default batch and expect
  `summary.json` and at least 10 replicates. The steps' size edit had matched
  `N: 450`, which the starter configuration (`N: 225`) stopped matching, so it
  changed nothing; it now matches, and a test checks every smoke edit against
  the starter.
- **The Sweep dialog now counts runs a sweep already made.** "Already
  computed" ignored runs stored as Run objects (which is what a sweep makes),
  and did not check the software version, so after a finished sweep the
  dialog still called every point new while the sweep itself would reuse
  them. It now applies the rule the sweep applies.
- **The founder-split example now demonstrates something.** The
  one-generation endpoint check is replaced by a dynamic allele-sharing
  example that watches all five advertised measures. The allelic-distance
  normalization is documented and the saved outputs are regenerated.
- **A capped run is shown as a warning.** The raw stop reason is retained
  so the final results row receives its intended warning marker.
- **A sweep's theory overlay now uses gene copies, not individuals.** The
  closed-form predictions on the sweep results card were evaluated at `N`
  individuals per deme, while Explore and a run's own overlay use `N` times
  the ploidy gene copies, so for a diploid, triploid or tetraploid sweep the
  theory curve, heat map and difference map were computed at too small a
  population. `D` has no `N` term and was unaffected.
- **The in-app Help index can jump to `_read_only`.** Heading generation
  no longer parses rendered code as Markdown emphasis, which removed the
  leading underscore and broke the index link. Generated Help pages now
  have regression checks for literal identifiers, escaped text, duplicate
  headings, freshness, and local links.
- **The statistics-message GUI test no longer depends on browser locale
  data.** It controls number formatting and checks both grouped and
  ungrouped generation counts, preserving locale-aware application output
  while avoiding a Linux WebKit CI failure.
- **A sweep stored before a run-id change can be repaired.** When a release
  changed what a run id covers, every stored sweep refused to run and the only
  advice was to create it again. The error now names `fim sweep replan
  STUDY_ID`, which re-identifies the points by their coordinates, moves the
  recorded failures with them, and leaves the Study's runs alone;
  `--dry-run` previews it.
- **Two processes can no longer run one sweep at once.** A second
  `fim sweep resume`, or the app, on a Study that another process is running
  stopped nothing: both wrote the same failure file and raced to create the
  same runs. A sweep now holds a lock on its Study, and a second start is
  refused with a message that says so. The system frees the lock if the
  process dies.
- **A worker process that dies no longer ends a sweep.** One worker ended by
  the system broke the whole pool; the next point then raised outside the
  sweep's error handling, the sweep stopped, and in the app the page showed a
  sweep that never finished with the busy guard stuck on. The pool is now
  replaced, only the points in flight are reported as failed, and the app
  shows any sweep error and frees the guard.
- **A sweep tries a point again after a transient failure.** A point that
  failed because a worker died or a file system call failed is tried once more
  (`fim sweep run|resume --max-attempts N` sets the total; the app uses 2). A
  failure the engine reports is not tried again. The failure record now keeps
  the failure's class and the attempts made.
- **Statistics can be hidden and shown during a live run again.** Every
  progress tick replaced the cells of every statistics row, removing the
  element under a pointer between its press and its release, so the browser
  dropped the click and the faster the run the more clicks were lost. Rows now
  update their cells in place.
- **The trajectory graph averages over the run's evidence window.** The
  trailing mean used the span of the monitor's first check (3,370 generations
  in the Wright-Takahata example) while the monitor had judged the whole
  13,487-generation evidence window, so a converged statistic swung visibly
  and nothing on screen reproduced the report. The trailing mean, the
  cumulative mean and the statistics cells now end on the report's mean and
  standard error.
- **Axis labels no longer overlap.** "20000" was printed over "gen 21910".
  Every graph's tick labels are now left off when they would touch another
  label or a corner label, and runs of 100,000 generations or more label
  whole thousands as "200k".

- **A shutdown test no longer depends on the host's old test output.** The
  nested pytest run in `test_finished_worker_can_wait_for_a_peer_beyond_
  shutdown_timeout` ended by cleaning the host's shared `pytest-of-<user>`
  directory, and on a host with enough leftovers from earlier runs that
  outlasted the 30 s watchdog the test arms, so it failed in about half of
  full parallel runs. The nested run now has its own temporary directory.
- Full lineal worked-example replays run in the nightly/on-demand slow
  layer, like the archive replays, instead of using stale automatic-engine
  timings to select per-push tests. Run 38650093650 exhausted the
  30-minute gate after its non-GUI layer took 25m43s. Policy guards and
  focused engine parity checks stay per push; replay assertions and the
  gate's timeout and coverage threshold are unchanged.
- GUI run-settings notice tests use an isolated lineal, one-replicate
  example rather than assuming a shipped example's engine policy. This
  preserves coverage of per-run overrides, unchanged saved Settings,
  adoption, dismissal, and New configuration when teaching examples change.
- `fim run` stops cleanly on SIGTERM: it exits with status 143 and removes
  its unfinished output instead of leaving a hidden staging directory.
- The complete CI gate has a bounded 30-minute allowance for tests,
  documentation, package builds, and installed-wheel smoke checks. The
  former 20-minute limit terminated source-distribution packaging after
  every test passed; test selection and coverage thresholds are unchanged.
- Worked-example archive checks also permit tightly bounded platform rounding
  in Shannon-entropy statistics `E_ST` and `MI`. Replaying identical final
  allele frequencies on Linux reproduced system-logarithm differences of
  about `2e-16`; local backend parity and other report fields remain exact.
- The interpreter-shutdown watchdog no longer runs when an xdist worker
  finishes its pytest session: execnet keeps that interpreter alive until
  all workers finish. Standalone/controller shutdown remains monitored.
  Rounded example archives now check local `auto` parity against its
  resolved backend rather than rerunning a potentially much slower archived
  backend; cross-backend identity remains covered by engine tests.
- Worked-example archive checks tolerate only platform rounding in
  FFT/BLAS-derived evidence-window floats, on every engine backend. Other
  report fields and local configured/`auto` parity remain exact. This fixes
  Linux CI failures against examples generated on macOS without widening
  statistical bounds or changing simulation outputs.

- **Mutation follows the textbook Wright-Fisher model.** Each generation now
  runs migration, then drift (drawing the `N` new gene copies), then
  mutation, with every new gene copy mutating independently with
  probability `mu` — under infinite alleles to a brand-new allele, under
  finite alleles to one of the other `K - 1` states. Mutation used to come
  before drift, drawing one event count per deme and scaling every allele's
  frequency down in proportion, which added a small excess of identity each
  generation (`O(mu / N)`): with 20 gene copies and `mu` 0.025, the long-run
  heterozygosity was 0.466 instead of the textbook 0.484. The closed-form
  `D`/`G_ST`/`H` trajectories, the equilibrium-split burn-in and its
  expected heterozygosity use the textbook recursion
  `F' = (1 - mu)^2 [1/N + (1 - 1/N) F]` too, and now agree with the
  simulation and with Ryman & Leimar (2008) to floating-point precision.
  Every seeded run draws a different trajectory than before; the bundled
  examples' committed outputs predate this and will be regenerated. See
  [the generation-update pipeline](doc/fim-simulator-design.md#34-the-generation-update-pipeline).
- **An adaptive batch on the `generational` engines no longer keeps the
  fastest replicates.** With `replicate_tolerance` set, `generational`,
  `generational-vector` and `auto` counted replicates toward the stopping
  rule in the order they finished, so a batch kept whichever replicates
  converged first. Convergence time is related to the statistics being
  estimated: in the adaptive worked example, `generational` kept 19
  early-converging replicates and reported mean D 0.269 where `lineal`
  kept replicates 1 to 22 and reported 0.280. Every engine now counts
  replicates in replicate order, so `lineal` and `generational` keep the
  same replicates and write the same `summary.json` for the same seed.
  Earlier adaptive batches run on those engines should be rerun.
- **The worked examples' documented numbers match their runs again.**
  Eight example READMEs and the usage guide still quoted results from
  before the noise-adequacy check (for example "converges at generation
  113"); every figure now comes from the committed output. The usage
  guide also no longer claims that the default engine is `auto` and that
  `auto` resolves to `lineal` at small scale: the default is `lineal`,
  and `auto` never picks it.
- **A loaded example keeps its own run settings.** Settings judged its run
  defaults (engine, replicates, window, cap, tolerance and the rest) by
  applying them to the starter configuration, which cannot use the
  `generational-vector` engine. Loading
  `a-large-d-batch-under-generational-vector` therefore threw its run
  settings away without saying so and ran 200 replicates with derived window
  and cap instead of its own 16 replicates, window 10 and cap 100, and
  Settings refused to save `generational-vector` at all. Run defaults are now
  checked on their own; whether a model can use them is checked when that
  model is run, with a message naming the conflict. A saved default that is
  itself invalid is reported when the app starts, and only that one field
  falls back to its starter value.
- **`converged_on` says what the run actually converged on.** `report.json`'s
  `converged_on` repeated the configured statistics, so a run watching D and
  G<sub>ST</sub> with `convergence_combinator: any` that stopped on
  G<sub>ST</sub> alone claimed both, and a run that hit its cap claimed to have
  converged on its statistic. It now lists only the statistics that had
  settled when the run stopped, and is `null` for a run that reached its cap.
  The trailing-window lines `fim run` prints are unchanged: every watched
  statistic, converged or not.
- **The per-base mutation-rate example loads in the desktop app.** A
  configuration with `mu_b` and loci of unequal length was refused as "a
  per-locus mu", because only the per-locus rates `mu_b` expands to were
  kept. The form now recovers the one `mu_b` that produces them and shows it,
  so a run from the form has the same parameters as one from the file. Rates
  that no single `mu_b` produces are still refused, with a message that says
  so.
- **Equilibrium-split founding reaches equilibrium, and can finish.** The
  ancestral phase waited for one population's diversity to stop changing,
  which at equilibrium it never does: drift keeps it wandering. Since the
  noise-adequacy check it could not finish at any cap (the bundled example
  failed at 100,000 generations); before that check it stopped on a chance
  lull after 20 generations, far from equilibrium. It now runs for a burn-in
  worked out from the model: about ln(1 / equilibrium_convergence_tolerance)
  relaxation times, 1/(2μ + 1/N) generations each, so that the population's
  expected diversity is within the tolerance of its equilibrium value from any
  start. equilibrium_convergence_window is now the fewest generations the
  phase runs, equilibrium_convergence_tolerance must be greater than 0, and a
  phase needing more than equilibrium_max_generations stops the run before it
  starts, saying how many generations it needs. See
  [equilibrium_convergence_window, equilibrium_convergence_tolerance,
  equilibrium_max_generations](doc/configuration.md#equilibrium_convergence_window-equilibrium_convergence_tolerance-equilibrium_max_generations).
- **The sweep dialog no longer throws away edits.** Only Done saved the
  dialog; closing it any other way (Escape) kept the earlier settings, so a
  sweep could run with fewer axes than the dialog had shown. Now every way of
  closing except the Cancel button keeps what the dialog shows when it is
  valid. The sweep's summary on Configure and the sweep screen both now say
  which parameters vary and how many points there are.
- **Deleting a study never deletes a run another study also contains.** A run
  is a link to a computed configuration and can be in several studies.
  Deleting a study, or **Delete runs…**, removes its own links and deletes only
  the runs no other study contains (and says how many it kept). Deleting a run
  itself removes it from every study, so no study keeps counting a run that is
  gone.
- **An experiment no longer lists studies that were deleted.** Deleting a
  study left its name in the experiment, so Home said "4 studies" and the
  experiment opened to nothing. Deleting now removes the study from its
  experiments, Home counts only the studies that exist (and repairs a
  listing left behind by the old behavior), and an empty group says so.
- **Emptying a study.** Selecting a study row removes the study as well as its
  runs, and there was no way to remove every run in a study at once. Each study
  row now has **Delete runs…**, which removes the runs and keeps the study. The
  built-in default study and default experiment are emptied, not removed, when
  deleted; the confirmation says so.
- **Windows: a large batch no longer dies with `[WinError 5] Access is
  denied` on a replicate's `.progress` file.** Every replicate rewrites its
  `.progress` sidecar each generation (write a temporary file, rename it
  over the old one) while the app reads it; on Windows the rename is
  refused if the reader has the file open at that instant, and with
  enough replicates the collision is certain. The rename is now retried
  briefly (`fim.paths.replace_with_retry`, ten attempts 20 ms apart),
  the reader treats a refused open as "nothing new yet", and the same
  helper covers every other write-then-rename in the package. Found on a
  botanist's first Windows run of a beta build; modeled by tests, not yet
  observed on a Windows machine here.

- Six worked examples in `doc/usage.md` had their own documented
  generation/statistic numbers corrected against a real re-run:
  "Unequal island sizes with a migration hub," "Stepping-stone (spatial)
  migration," "Stochastic migrant counts," "Per-base mutation rate
  across unequal locus lengths," "Several convergence statistics," and
  "An adaptive replicate batch with a confidence interval" had all
  drifted from what the current engine actually produces for the same
  seed and configuration — found while auditing the guide for an
  unrelated documentation update. The other four ("Literature distance
  statistics from an explicit founder split," "Finite-length alleles,"
  "Wright-Takahata finite-deme correction," "Kimura-Weiss isolation by
  distance") were re-verified and already matched.
- The desktop app now opens to **Home**, not **Run**. Botanist GUI
  redesign doc §9 calls Home "a richer landing destination reachable
  from anywhere via the rail," but the rail's own default highlight and
  `index.html`'s static markup still both named `screen-run` — a fresh
  launch landed on the initial-conditions preview instead, with Home's
  own recent-runs/example content never fetched until something else
  navigated there. `index.html`'s `.screen` sections now default the
  other way (`screen-open-run` visible, `screen-run` hidden), `nav-
  rail.js`'s own startup highlight matches, and `run-view-initial.js`'s
  launch sequence now calls `showOpenRunScreen()` explicitly so Home
  shows real, current data immediately rather than a static empty
  shell. Opening a run from Home, clicking "Run" in the rail, and a
  run's own start/finish still jumping to Run/Results are all
  unaffected — none of those paths depended on which screen happened to
  be showing at launch.
- Packaged builds for Apple Silicon macOS, Windows x64, and Linux x64
  now bundle `numba`, so the new execution engine control's recommended
  `auto` choice actually works in the artifact a tester or user
  downloads on those platforms. Every beta and release packaging job
  installed the `dev` extra only, which never pulls in `numba`; `auto`
  resolves to the `generational-vector` engine for essentially every
  eligible configuration, and that engine requires `numba` outright —
  so `auto` would have failed nearly every real run in a packaged build
  with "needs the optional numba dependency." **Downloads for those
  three platforms will be noticeably larger** as a result; that is the
  bundled `numba` compiler, and it is what makes the recommended engine
  choice real rather than a promise the download could not keep.
  Windows ARM64 and Intel macOS packaged builds do not bundle `numba` —
  confirmed live that `numba`'s own required `llvmlite` release ships
  no installable wheel for either, a real upstream gap this project
  cannot pin its way around, not an oversight. The app relabels the two
  options that need `numba` whenever the running install genuinely
  lacks it — a source checkout without the `[jit]` extra, or one of
  these two specific packaged platforms — rather than offering a choice
  that fails only once a run starts.
- `dev/bin/check-webui-assets`'s own JS scanning ran its class-name
  regexes directly against raw source, comments included — an
  apostrophe inside an ordinary prose `//` comment (this codebase's own
  dominant comment style: "doesn't," "the run's own") is indistinguishable
  from a real string's opening quote to a regex with no concept of
  "comment," so a stray one could pair up with some later apostrophe or
  quote anywhere else in the file and silently swallow everything
  between them as one giant bogus "string," hiding every real class
  reference in that span from both the orphan check and the unstyled-
  class check without printing anything to say so. Confirmed live:
  adding a few unremarkable prose comments to `run-view-completed.js`
  (no code change at all) was enough to shift this parity and make
  three classes very much still in real use newly report as orphaned.
  New `strip_js_comments` (a small hand-rolled, string-literal-aware
  scanner, not a comment-matching regex of its own — that regex would
  have the identical chicken-and-egg problem one level up) blanks out
  `//`/`/* */` comments before `script_classes()`'s own regexes run,
  mirroring `css_classes()`'s own established comment-stripping for
  stylesheets.
- Home's own worked-example pulldown (`#home-example-select`) overflowed
  its "New run" card's left edge at a narrow window width, instead of
  wrapping or shrinking the way `.actions`'s own `flex-wrap` already
  lets every other child do. A `<select>` defaults to `min-width: auto`
  inside a flex container, so it refuses to shrink below its own widest
  `<option>`'s rendered width — several real worked-example titles are
  long enough (e.g. "Per-base mutation rate across unequal locus
  lengths") to exceed the card's own available width well before the
  window gets uncomfortably narrow. `.actions select` now sets
  `min-width: 0` (the actual fix — it is what let the browser refuse to
  shrink the control at all) plus `max-width: 100%` (the shrink target
  once `min-width` no longer forbids it). Confirmed live at 420px and
  760px window widths, both before (reproduced `selectLeft: -2.5`, past
  the viewport's own left edge) and after the fix; new regression test
  `test_home_example_select_stays_inside_its_card_at_a_narrow_window_
  width` (`test/gui/test_open_run_screen.py`) confirmed to fail against
  the pre-fix CSS before confirming it passes against the fix.
- The unified run view's `completed` state scrubber (`screens/run-view-
  completed.js`) now updates the six-row stats table and the trajectory
  panel while scrubbing a just-finished (or reopened) scalar run's own
  persisted history, not only the scatter plot — botanist GUI redesign
  doc §6.2/§6.3's own "a scrubber... letting a user drag back through
  already-computed history" had only ever been implemented for a *live*
  run (`run-view-running.js`), never extended to `completed`'s own
  scrubber replaying history after the fact. Confirmed live with a real
  run (`doc/examples/golden-part-vi/config.yaml`, one replicate,
  converged at generation 177): before this fix, scrubbing from frame
  1/100 to frame 100/100 left every displayed statistic and the
  trajectory canvas unchanged. Scrubbing to a non-final frame now shows
  the watched convergence statistic's own real value recorded at the
  nearest generation (`ConvergenceMonitor.record` only ever records the
  statistic(s) actually being watched); the other five statistics show
  "not known at this generation" — reusing `buildOmittedMeter`'s
  existing "nothing to show" rendering rather than a possibly-misleading
  final value — and the trajectory panel draws a moving vertical marker
  at the scrubbed generation over the unchanged curve, following the
  same dashed-line convention `explore.js`'s own current-value marker
  already established. Scrubbing back to the scrubber's own last frame
  restores the exact original statistics and removes the marker.
- `dev/bin/generate-test-docs` and `dev/bin/generate-help-html` no
  longer depend on the invoking shell having already activated a
  project virtualenv. Both scripts previously assumed a bare
  `pydoc-markdown` (the former, via `subprocess.run`) or a bare
  `python3` shebang with `markdown-it-py` already importable (the
  latter) would resolve correctly on the caller's own `PATH` — an
  assumption a background agent repeatedly broke this session by
  forgetting `source .venv-312/bin/activate` entirely, or by activating
  a *different* worktree's own `.venv-312`, either crashing the
  generator outright (`FileNotFoundError: pydoc-markdown`,
  `ModuleNotFoundError: No module named 'markdown_it'`) or — worse —
  silently regenerating committed documentation from the wrong source
  tree. `generate-test-docs` now widens its subprocess `PATH` with this
  repository's own `bin/` before invoking `pydoc-markdown`, the same
  technique `dev/bin/generate-api-docs` already used; `bin/pydoc-
  markdown` resolves a real project virtualenv purely from the
  repository's own path (via `bin/python3`), with no dependency on
  shell activation. `generate-help-html` now checks, before importing
  `markdown_it`, whether its own interpreter already has the package
  and — if not — re-execs itself once under `bin/python3`. Both
  generators fall back to `bin/python3`'s own clear, actionable message
  ("Python 3.12 or newer was not found — create .venv with Python
  3.12+...") instead of a raw traceback when no project virtualenv
  exists at all, and `generate-test-docs`'s own top-level error handling
  now reports a failed `pydoc-markdown` invocation the same way rather
  than an unhandled `subprocess.CalledProcessError`. An already-activated
  virtualenv's own tools still take precedence when present — one
  consistent rule (prefer what's already active, fall back to the
  repository's own resolution), not a "sometimes uses `PATH`, sometimes
  doesn't" hybrid. `dev/bin/generate-api-docs` needed no change: its
  existing `PATH="${root}/bin:${PATH}"` widening already routed through
  the same `bin/pydoc-markdown` wrapper. Verified with a genuinely clean
  environment (`env -i PATH=/usr/bin:/bin`, no venv activated and no
  `pydoc-markdown` on `PATH` at all): all three generators now produce
  output byte-identical to a normal activated-venv run, and all three
  fail with the same clear message (rather than a traceback) when no
  `.venv*` directory exists anywhere under the repository root at all.
  `test/validation/test_api_docs.py` and `test/validation/
  test_test_docs.py` each gained a regression test running their
  generator under this same unactivated `PATH` and asserting its output
  matches an ordinary run byte-for-byte.
- The secret scan in `dev/bin/validate-repository` now scans the
  project's commit history (`gitleaks git`) rather than the working
  tree (`gitleaks dir`). Scanning files on disk meant reading three
  classes of file git will never carry, and which therefore cannot
  leak: git-ignored local configuration such as `.envrc`, which
  legitimately holds live tokens on a developer's own machine;
  untracked scratch (`.wip/`, `.attic/`); and installed dependencies
  (`.venv*/`). On this repository that was ~148 MB scanned and four
  unactionable findings, against ~7.7 MB and none — and a check that
  fails on every developer's machine for reasons nobody can fix is a
  check that gets skipped. No coverage is lost: a secret leaks by being
  committed, and history is exactly what is now scanned. Verified
  against a scratch repository holding both a committed token and a
  git-ignored one: history mode reported the committed token alone,
  working-tree mode reported both.
- Heading anchors containing an underscore were computed incorrectly by
  `dev/lib/docslug.py`, which stripped every `_` as emphasis markup.
  CommonMark forbids *intraword* `_` emphasis precisely so identifiers
  survive unmangled, so `### mutation_model` anchors at
  `#mutation_model` on GitHub, not `#mutationmodel`. Twenty-four
  configuration-key headings were affected, and because the same wrong
  algorithm both generated and validated them, `dev/bin/check-doc-links`
  accepted four links that were in fact broken for every real reader:
  one in `README.md` and three in `doc/usage.md`. The slugger now keeps
  an underscore that is flanked by word characters and still strips
  underscores that genuinely delimit emphasis; both behaviors are
  pinned by tests.
- `G'_{ST}` appeared as raw LaTeX in the prose of
  `doc/finite-island-model-introduction.md` and
  `doc/jost-differentiation-measures.md`. Because the apostrophe is
  punctuation, `'_{` is a valid emphasis opener, so the underscore
  paired with a later one and italicized the intervening text instead
  of subscripting `ST`. These now use the `G'<sub>ST</sub>` form already
  used for `F<sub>ST</sub>` and `G<sub>ST</sub>` throughout; the `_{ST}`
  form remains, correctly, inside the LaTeX math blocks.
- Markdown lint violations throughout `doc/fim-simulator-design.md`,
  `doc/configuration.md`, and `doc/finite-island-model-introduction.md`
  — list indentation, list and heading spacing, list-marker style,
  emphasis style, over-long lines, and one invalid link fragment — so
  `dev/bin/validate-repository` now reaches its later linters instead of
  stopping at `markdownlint`. Two prose typos were fixed alongside them.
- `.wip/`, which is git-ignored scratch space like the already-excluded
  `.attic/`, is no longer scanned by `markdownlint` or
  `dev/bin/check-doc-links`.
- Four dead references in the desktop GUI, all found by the new checks
  on their first run: an orphaned `.loaded-summary` stylesheet rule, a
  `rail-label` class on seven nav-rail labels with no rule behind it, an
  `error-dots` wrapper class nothing styled or read, and a `p0-row`
  class a script applied to the batch baseline row but nothing ever
  used.
- A misplaced pair of backticks in `doc/usage.md` that emitted an
  unbalanced `</sub>` into the generated in-app Help page.
- Two wrappers, `bin/fim-gui` and `bin/poppler`, were absent from
  `dev/bin/validate-repository`'s hand-maintained ShellCheck list and so
  had never been checked. A new test now derives that list from `bin/`
  itself, so the omission cannot recur.
- `dev/bin/README.md` no longer claims `dev/bin/validate-repository`
  runs as part of `./build --ci`; it never has, and cannot, since every
  tool it runs requires Docker and `./build` deliberately does not.
- The scatter plot's "most frequent allele" marker (`scatter.png` and
  the GUI's own live view alike) now draws as a hollow ring, not merely
  a differently colored disc — design principle 5/§11.4 (botanist GUI
  redesign doc `20260907-claude-sonnet-5-botanist-gui-redesign.md`):
  color alone distinguishing two states is itself the shape the
  original "two blue dots" defect took, and remains one even after that
  defect's own root cause (a 5%-threshold flag, replaced by
  deterministic per-deme selection) was fixed. The self-comparison note
  on the deme-pair selector (design §7.3) now states what a self-
  comparison plot actually means — "Deme 3 vs. itself — under no
  differentiation, every point should fall on the diagonal; spread away
  from it reflects sampling noise at this population size, not a
  modeling error" — not merely that one is showing, on its own caption
  line beneath the plot rather than the axis selectors' own narrow
  corner cell.
- `Api.get_initial_form` (`fim gui`'s own fresh-launch form loader) no
  longer crashes silently when a saved `preferences.json` predates a
  form field added since it was written — confirmed live with a real
  `preferences.json` written before `loci_mode` existed: the app
  launched to a permanently blank Run-destination canvas with no error
  visible anywhere a double-clicked `.app` user could see, since the
  missing field surfaced as a bare `KeyError` inside
  `form_values_to_payload`, not the `ValueError` `get_initial_form`'s
  own re-validation already knew to catch and discard in favor of the
  starter form. `form_values_to_payload` now raises `ValueError` for
  any field `values` is missing, matching its own documented contract
  (it already raised `ValueError` for a field present but malformed);
  every existing caller — `get_initial_form`, `validate_form`,
  `start_run` — already only ever expected that one exception type from
  it.
- `fim init`'s starter configuration now pins `n_replicates: 1`
  explicitly. It never set the field at all, relying on the default —
  which changed from `1` to `200` in the `n_replicates`/
  `replicate_tolerance` default change above, silently turning a
  first-time user's very first `fim run` from one quick scalar run into
  an unannounced 200-replicate batch (a different output directory
  layout entirely: `manifest.json`/`summary.json`/`replicate-*/`
  instead of the flat four-artifact scalar layout). Found via the
  "Beta builds" packaging pipeline's own smoke test, which hardcodes
  and expects that flat layout from exactly this config.
- A `replicate_minimum` left above `n_replicates` (the GUI's own "new
  run" form pre-populates both from the shipped defaults, so simply
  changing `n_replicates` without separately touching `replicate_
  minimum` was enough to trigger this) is now silently capped at
  `n_replicates` instead of raising `ValueError` — a real regression
  the `n_replicates`/`replicate_tolerance` default change above
  introduced for exactly this combination, found by every GUI batch
  test failing in CI immediately after that change shipped.
- `"generational"` (`ThreadedAdvancer`) no longer rebuilds its own
  thread pool every generation — a real, measured ~2.5x wall-clock
  improvement at this project's own reference scale, entirely from
  removing repeated OS thread creation/teardown that used to happen on
  every tick regardless of thread count. Real multi-thread scaling
  remains limited for other reasons (documented in the design doc, not
  yet addressed).
- `"generational-vector"` (`VectorizedAdvancer`) no longer reconstructs
  a `ModelState` every generation just to immediately read a statistic
  off it — a real, measured ~37% wall-clock reduction at a large
  finite-alleles capacity, where that reconstruction alone was larger
  than the actual migrate/mutate/drift step it sat next to. Convergence
  statistics are now computed directly from the same dense array
  representation the step itself already produces; a real `ModelState`
  is materialized once per replicate, only when it stops, not once per
  generation. No change to what any run computes (existing bit-for-bit
  and statistical parity tests against `"lineal"` pass unchanged).
- `migrate_vectorized` no longer builds a dense `(d, d)` weight matrix
  for a plain scalar migration rate — a new `migrate_vectorized_
  symmetric` computes the identical blend directly, `O(d * capacity)`
  instead of `O(d^2 * capacity)` to build the matrix alone. Measured at
  several-thousand-fold for the matrix build itself at large `d`
  (`d=2000`: 8.88s → <0.0004s); the dense-matrix path stays available,
  unchanged, for a genuine caller-supplied weight matrix.
- `engine_backend="auto"` now also checks every locus's own capacity
  (`4 ** length` under `finite_alleles`), not `d` alone, against a new
  `auto_vector_max_capacity` setting (default 1024) before resolving to
  `"generational-vector"` — closes a real gap where a large-`d`,
  large-capacity config could resolve to the array-native backend
  inside a range it actually loses in.
- `fim.statistics.differentiation`'s public functions (`h_s`, `h_t`,
  `g_st`, `jost_d`, `e_st`, `k_st`) no longer each independently
  re-validate the same frequency table `statistics_report` already
  validated — roughly eleven redundant validation passes per
  `statistics_report()` call down to one. Measured at the reference
  scale: `_convergence_values_vectorized`'s own share of the per-
  generation step+convergence loop dropped from 60% to 17.5% of loop
  total, a 4.36x reduction in its own cost.
- `mutate_vectorized`'s per-deme renormalization no longer converts an
  entire `capacity`-wide, almost-all-zero row to a Python list just to
  sum it — restricted to the row's own nonzero entries first, which
  `math.fsum`'s own running-sum semantics make bit-for-bit equivalent
  to the full-width call, not an approximation. Measured at the
  reference scale: the whole step+convergence loop dropped from 3.227s
  to 1.452s (2.22x), `mutate_vectorized`'s own share from 2.026s to
  0.585s (3.46x). A same-shaped sibling bug in `vectorized_state_to_
  model_state` (`enumerate(row)` instead of `np.flatnonzero(row)`)
  fixed the same way.
- `step()`'s `migrate`/`mutate`/`drift` chain no longer pays full
  `ModelState` validation three times per generation — only `drift`'s
  own final, generation-ending output needs it; `migrate`'s and
  `mutate`'s own intermediate output is immediately consumed by the
  next operator, never exposed raw. `ModelState` gained a `validate:
  InitVar[bool]` (not a stored field) that skips only the per-allele
  checks, never the structural ones, and never the transform either
  way — confirmed bit-for-bit identical to `"lineal"`'s own output by
  the full test suite (1034 passed, 0 failures), not merely reasoned
  about.
- `install.sh` no longer fails at the very end of an otherwise-successful
  install with `bash: line 1: tmp_dir: unbound variable`. `tmp_dir` was
  declared `local` to `main`, but the `trap ... EXIT` referencing it
  fires only once the whole script exits — after `main` has already
  returned and the local has gone out of scope — so cleanup failed
  under `set -o nounset` on every run, real or fake. `tmp_dir` is now a
  script-global; confirmed against a real end-to-end dry run (exit 0,
  no stray error, temp directory actually removed).
- `install.sh` no longer prints an alarming, misleading `curl: (23)
  Failure writing output to destination` line on every single
  successful run. `resolve_version` piped `curl` straight into `grep
  -m1`, which closes its own stdin the instant it finds a match while
  `curl` may still be mid-write on the response's later bytes —
  confirmed directly on a real Ubuntu 24.04 host, not assumed. The
  install itself was never actually broken by this (the failing
  pipeline runs inside `version=$(resolve_version)`'s own command
  substitution, a subshell bash does not run under `errexit` by
  default), but the stderr noise looked exactly like a real failure
  right before "Installed fim 1.2.0". Fixed by capturing the response
  once before parsing it, removing the live pipe entirely.
- `TrajectoryStore.write_generation` (both `InMemoryTrajectoryStore` and
  `JSONLTrajectoryStore`) no longer re-validates every row `fim.engine`'s
  own five internal call sites hand it, via a new `validate: bool = True`
  keyword those five sites pass `False` for — each one builds its own
  rows, in the same expression, from `ModelState.to_rows`/`fim.model.
  vectorized.vectorized_state_to_rows`, both already-well-typed and
  in-bounds by construction. Profiling a representative Backend V run
  found this the single largest cost center in the whole run, ~36% of
  wall clock, ahead of the actual migrate/mutate/drift step. `validate`
  defaults to `True` — an externally-supplied row (a hand-edited one, or
  one read back off disk) is still fully validated; only the redundant
  re-validation of a row this project's own code just built is gone.
- `fim.statistics.differentiation.statistics_report` no longer
  re-validates a frequency table `fim.engine`'s own convergence monitor
  hands it every generation, via the same kind of new `validate: bool =
  True` keyword its two internal callers pass `False` for. The same
  profiling pass that found the fix above found this as the second-
  largest cost center, ~31% of wall clock, of which 17.6 percentage
  points was pure validation, not the `G_ST`/`D`/`H_S`/`H_T` math
  itself — the same class of redundant work that function's own
  docstring already described fixing once *within* one call (eleven
  validation passes down to one); this closes the remaining gap
  *across* calls. `isinstance` call count across the whole run dropped
  95% between the two fixes (33.5M to 1.6M), with no change targeting
  `isinstance` directly — it was never its own cost, only the tax these
  two validation gauntlets carried.
- Every JIT-compiled hot-path function (`fim.model.vectorized`'s and
  `fim.model.operators`'s own lazy `numba.jit(nogil=True)` wrappers, 8
  in total) now also passes `cache=True`, persisting the compiled
  machine code to an on-disk file (keyed by module, qualified name, and
  source hash) instead of recompiling on every fresh process. Measured
  directly: a representative wrapper function's own first call dropped
  from ~1.5s (cold compile) to ~0.37s (on-disk cache hit) in a second,
  genuinely separate process. Confirmed to degrade gracefully, not
  raise, when the cache cannot be written at all (a read-only install
  location) — falls back to recompiling every time, exactly the
  pre-`cache=True` behavior, never a new failure mode.
- `engine_backend="generational-vector"` (explicit, or `"auto"`
  resolving to it) now fails at `build_engine_backend`/`fim()` call time
  with a named `ValueError` — naming the missing dependency, or the
  offending capacity against the configured ceiling — instead of a raw
  `ImportError` mid-run (numba not installed) or attempting an
  unrepresentable allocation (a locus capacity exceeding
  `auto_vector_max_capacity`, reachable only through explicit selection
  — `"auto"` already refused this on its own). Both failure modes used
  to strike only after generation zero had already been persisted to
  the trajectory store.
- Public `migrate`/`migrate_vectorized_symmetric` no longer disagree on
  how a single-deme state fails: `d == 1` is now a well-defined identity
  (no other deme to migrate with) on both paths, instead of
  `ZeroDivisionError` on one and a silent `NaN` on the other.
  `drift_vectorized` now raises a named `ValueError` for a non-positive
  deme size instead of silently dividing by zero; `fim.model.operators.
  drift`'s own dict-based path already rejected this.
- The convergence monitor's watched `D`/`G_ST` now respect
  `SimulationParams.locus_aggregation`, the same way `report_for_state`'s
  own final `D`/`G_ST` fields already do. A multi-locus run at the
  default `locus_aggregation="ratio_of_means"` used to watch a
  materially different estimator (`"mean_of_ratios"`, unconditionally)
  than the one its own final report showed — this project's own
  `params.py` docstring measures the two differing by 0.25% vs. 1.88%
  from the exact gene-identity recursion at reference scale — so a run
  could stop its trailing window on a `D` value its own `FinalReport`
  never actually printed. `n_loci=1` (the default) never reached this;
  any multi-locus config at the default aggregation did.
- Documented, rather than silently assumed, that `"generational-vector"`'s
  bit-identity guarantee against `"lineal"`/`"generational"` holds only
  for a single-locus run with migration off. With two or more loci,
  tracked regardless of migration, `step_vectorized` fuses `migrate`/
  `mutate`/`drift` per locus (one whole locus's own dense array per
  call) while the dict-based backends run each stage across every locus
  first, in a deme-major order — the two draw from the shared random
  stream in a genuinely different sequence the instant more than one
  locus is tracked. A new statistical-parity test (mean `D`/`G_ST` across
  many seeds, `m=0` to isolate this from migration's own separate,
  already-documented floating-point divergence) covers the multi-locus
  case the sole prior exact-match test never exercised.
- The finite-alleles ("K-allele") mutation model's "mint a fresh state"
  branch (`FiniteAlleleSpace.mutate_target`, and its two duplicated
  array-native copies) now draws uniformly at random among every
  not-yet-minted state, as already documented — it previously always
  returned the single smallest not-yet-minted state, deterministically:
  every other unminted state had probability exactly zero of ever being
  selected, silently narrower than the "uniformly at random" contract
  both the docstring and every call site described. Aggregate,
  label-invariant statistics (`D`, `G_ST`, heterozygosity) were
  unaffected (the two prior cross-backend parity tests validated
  agreement on the same wrong distribution, which cannot detect a defect
  every implementation shares); anything reading allele identity
  directly — a labeled lineage, a cross-check against an external
  K-allele simulator — was not. A new, independent target-identity
  distribution test (not cross-backend parity) checks the actual
  distribution directly. The array-native copies also regain a capacity
  guard (a named `RuntimeError`, matching the dict-based original) that
  a prior version had silently dropped, indexing out of bounds instead.
- `_multinomial_rows_batched` (the array-native multinomial decomposition
  `mutate_vectorized`/`drift_vectorized` both use) now matches the
  dict-based backends' own probability normalization exactly whenever a
  deme-locus has 8 or more present alleles, not only below that count.
  NumPy's own array `.sum()` — what the dict-based path actually calls,
  on its own short, present-values-only array — is sequential only
  below 8 elements, switching to pairwise summation from 8 up; the
  array-native path's own hand-rolled sequential accumulation could not
  reproduce that once 8 or more alleles were present, occasionally
  landing one ULP away and flipping which side of a discrete drift
  decision boundary the draw fell on. Every existing exact-match test
  stayed below that threshold, so this stayed invisible until fixing the
  mint-branch uniformity defect above made 8-present-allele demes newly
  reachable in already-existing tests — confirmed live via a direct
  trace, not merely reasoned about.
- The Help menu's "About fim" dialog, three things at once: opening it
  showed a focus ring around the Selby attribution link the keyboard
  user never actually chose (`showModal()`'s own default of focusing
  the first focusable element in DOM order, with nothing in the dialog
  claiming that default instead — the Close button's own new
  `autofocus` attribute now does); the attribution itself read "Built
  for Marie Selby Botanical Gardens," which is not what it actually is
  — now a proper copyright line, "© 2026 Marie Selby Botanical
  Gardens"; and the license line named only the code's own AGPLv3+
  license, silently implying the whole distribution — orchid mark
  included — was as freely licensed as the code, when `LICENSE.md`'s
  own branding-exclusion section reserves the Selby name and mark
  separately, all rights, apart from the AGPL. A new line states that
  exclusion plainly, right beside the license itself.
- `fim init`'s starter configuration now sets `engine_backend: auto`
  explicitly, matching the desktop app's own fresh-form default instead
  of silently falling back to `lineal` — this project's own recorded
  benchmark history never found `lineal` fastest at any tested
  configuration, and the earlier entry above claiming the app's
  brand-new form "defaults to `auto`, the recommended choice" was only
  true of `index.html`'s static markup for a fraction of a second: the
  GUI's own `starter_form_values()` immediately overwrote it with
  `lineal`, since `STARTER_CONFIG` never set the field and
  `PARAMETER_DEFAULTS["engine_backend"]` is `lineal`. Both a fresh `fim
  init` file and a fresh GUI form now genuinely start at `auto`, closing
  that gap for both front ends at once (`STARTER_CONFIG` is the shared
  source `fim.gui.config_form.starter_form_values()` itself loads
  through `SimulationParams.from_mapping`). `mutation_model` stays at
  its own `infinite_alleles` default in this file, so `auto` resolves to
  plain `generational` here — no `numba` dependency risk from this
  change. Raising `n_replicates` above 1 from this same starter file
  (a batch under `auto`) is now a genuinely working combination under
  every engine backend — see the batch-execution entry below.
- A batch (`n_replicates` above 1) now runs under any `engine_backend`
  — `lineal`, `generational`, `generational-vector`, and `auto` — from
  both `fim run` and the desktop app, not `lineal` alone. Until now,
  choosing a batch together with any other backend (including `auto`,
  the recommended default in both front ends) either crashed with
  `fim.engine.fim`'s own deep, generic `max_workers/store_factory are
  lineal-backend-only` error, or — a same-cycle, intermediate fix this
  entry replaces — was refused outright by a synchronous guard added to
  both front ends, matching one restriction to the other's instead of
  building the missing capability (`ISSUES.md`'s former "Batch runs are
  lineal-backend-only" entry, now closed rather than merely updated: the
  underlying gap it described no longer exists). A new
  `ReplicateFanoutStore` (`fim.persistence.store`) is the whole fix:
  it wraps the same `store_factory` shape `LinealBackend` already used
  and routes each replicate's own rows to a real, independent store,
  built lazily on first use — `GenerationalBackend` (driving both
  `generational` and `generational-vector`) now accepts one the
  identical way `LinealBackend` already did, needing no change at all
  to `fim.engine.run_batch`, `ReplicaLane`, or any `Advancer`
  implementation, since every one of them already treats a store as
  opaque and keys every call by replicate id. A batch under any backend
  now produces the exact same `replicate-NNN/` + `manifest.json` +
  `summary.json` artifact layout, so every existing consumer (the
  Results screen, the batch trajectory panel, `fim stats`) needed no
  changes either. `max_workers`/`--workers`/`--sequential` stay
  `lineal`-only — sizing or disabling a `ProcessPoolExecutor` no other
  backend ever builds — now enforced by the CLI as a `parser.error`
  (`--workers`/`--sequential` combined with a non-`lineal` backend) and
  by simply never reaching the GUI's own equivalent path; both front
  ends also gain a new, matching control for
  `max_concurrent_replicates` — the `generational`/`generational-vector`
  path's own real concurrency/memory-bounding knob, already a validated
  `SimulationParams` field with no control in either front end before
  now — `--max-concurrent-replicates` on the CLI (the CLI's first flag
  to override a real config field rather than pure execution mechanics)
  and a matching Configure-screen field in the GUI
  (`20260914-claude-sonnet-5-non-lineal-batch-execution-design.md`,
  `selby/restricted`).
- The unified run view's trajectory panel and six-row statistics table
  at the app's own default window size (`create_window`'s own
  `width=900, height=700`): a completed scalar (or batch) run's scatter
  plot rendered, but the trajectory chart (D/G_ST/H_S/H_T curves,
  predicted-equilibrium overlays, generation scrubber) and stats table
  beside it were pushed almost entirely below the window — only a
  sliver of the stats table visible at the very bottom — needing a
  manual window resize to a much wider size before either became
  visible, even though both already rendered cleanly side by side at
  that wider size. The scatter frame's own vh-based width formula and
  the trajectory frame's fixed 480px width neither shrunk in response
  to available *width* (only height), so `.run-plot-row`'s `flex-wrap`
  correctly dropped the trajectory frame and stats table to a second,
  stacked line, but at their full, wide-window sizes — taller, stacked,
  than the whole 700px-tall window. `app.css` now shrinks both frames
  together, but only when a trajectory panel is actually competing for
  the row (`#run-plot-row`'s own `run-plot-row-has-trajectory` class,
  set by a new `setTrajectoryFrameHidden` helper in `run-view-
  completed.js`, alongside the existing `hidden` toggle) — the `initial`
  p_0 view and a trajectory-less completed run already fit and are left
  unshrunk. Confirmed live at 900x700: before, the document needed
  roughly 640px of scroll past the window to reach the trajectory
  panel; after, both it and the stats table render on the scatter
  plot's own row, fully visible, with well under 150px of scroll
  remaining (the completed-run summary text/scrubber/reason line below
  the plot row, unrelated to this fix). Confirmed unchanged at a wide
  window (1400x900). New regression tests in `test/gui/test_results_
  screen.py`: `test_run_view_fits_the_default_window_without_excess_
  scrolling` and `test_run_view_initial_state_canvas_is_unaffected_by_
  the_trajectory_fix`. That fix's own two shrink targets had only about
  2px of margin, verified solely on macOS/Cocoa: CI's `ubuntu-latest`/
  WebKitGTK job failed the same test on both Python versions with the
  stats table landing 410px past its 30px budget, from that platform's
  own slightly different font-metric rounding tipping a near-zero
  margin over. Reproduced byte-for-byte in a local `ubuntu:24.04`
  Docker container matching CI's exact package list, then fixed with
  real margin instead — the canvas formula's height-subtrahend
  `332px→380px`, the trajectory frame's fixed-width cap `300px→250px`
  — giving roughly 95px of headroom rather than 2px.
- **Resuming against a checkpoint from an incompatible release now names
  cloning as the fix.** A format upgrade has no migration path by design,
  so resuming is correctly refused — but the message only ever said which
  schema versions disagreed, not what to do about it. `fim object status`
  and a resume attempt (from the command line or the desktop app) now both
  say to clone the object, which starts the same configuration over from
  generation 0.
- **The Linux release and beta builds move off end-of-life Debian 11.**
  `linux-x64` and `linux-beta-x64` now build inside `python:3.12-slim-
  bookworm` (Debian 12) instead of `python:3.12-slim-bullseye`, removing
  the pinned `snapshot.debian.org` mirror and its `Acquire::Check-Valid-
  Until=false` waiver that stood in for bullseye's own expired package
  repositories. The packaged executable now links WebKitGTK 4.1/libsoup
  3.0, the pair `pywebview`'s GTK backend prefers, rather than falling
  back to the older 4.0/2.4 pair bullseye offered only that one of.
  Confirmed with real local builds of the frozen executable against the
  new image (CLI smoke checks, the default batch, a GUI stay-alive check
  under `xvfb`, and the dependency-purged fail-loudly check).
- **The Run card no longer strands a botanist who wants to change a
  setting.** Home's "Edit" action on a saved run opened the Run card,
  whose own N/d/m/mu are plain text, not editable fields — only
  Configure's own form is, reachable only through the always-visible
  parameter strip or rail, neither of which look clickable. Starting an
  already-computed configuration had the same gap: its "already
  computed, so nothing was run" banner showed the existing result with
  no way back to the settings that produced it. An "Edit configuration"
  button on the Run card now opens Configure directly, shown whenever a
  run has not started or is showing results reused this way, hidden
  only while a run is actually in progress.
- **Run simulation never started in a packaged desktop build.** Starting a
  run (scalar or batch) from a built `.app`/`.exe` created the Run object
  and then froze: the worker process that should carry it forward never
  launched. The GUI always spawned its worker as `[sys.executable, "-m",
  "fim.launcher", "--gui-job", object_id]`, but in a packaged build
  `sys.executable` is the frozen executable itself, not a Python
  interpreter, so `-m` is not a flag it understands — the relaunched
  process exited immediately with `invalid choice: 'fim.launcher'` before
  it ever reached the code that records a failure, leaving the Run stuck
  in its initial `planned` state with no error shown. Confirmed against a
  real packaged `.app` and fixed by mirroring the frozen-build detection
  `fim.launcher.launch_gui` already uses for its own relaunch: a frozen
  build now spawns `[sys.argv[0], "--gui-job", object_id]` instead.

---

## [1.2.0] - 2026-08-31

### Added

- Operational logging, built on Python's own `logging`/`warnings`
  standard-library modules and documented end to end in `doc/
  fim-logging-design.md`: every command gains a top-level `-l`/`--log
  LEVEL` (`debug`, `info`, `warn`, `error`, or `critical`; default
  `warning`) and `-L`/`--log-options KEY=VALUE[,KEY=VALUE]...` flag
  pair (`fim -l debug run CONFIG` — before the subcommand only, an
  `argparse` `parents=`-sharing constraint documented in the design
  doc's own §4), and the desktop app picks up the same configuration
  from `FIM_LOG_LEVEL`/`FIM_LOG_OPTIONS` environment variables (no new
  GUI control). Logs go to both a rotating file
  (`logs/fim.log` beside `results/` by default, 1 MiB times 5 backups)
  and stderr; either destination, or either one's own level,
  can be overridden independently via `-L`. `warnings.warn` calls are
  captured through the same handlers as ordinary log calls
  (`logging.captureWarnings`), so a caller-actionable condition (a
  deprecated configuration key, a statistic silently dropped from a
  stopping window) obeys the same `-l`/`-L` configuration as everything
  else. INFO-level messages narrate status and progress (a run/batch
  starting and finishing, every durable artifact written, a re-analysis
  or update check's own outcome); DEBUG covers the rest, including a
  guarded, performance-conscious per-generation trace through the
  simulation engine's own hottest loop and every `fim.gui` bridge call
  (by method name only — arguments, which can carry a full
  configuration form, are never logged by default). Covered by
  `test/test_logging_setup.py` and per-module tests threaded through
  `test/cli/`, `test/test_launcher.py`, `test/gui/`, and
  `test/validation/test_python_wrappers.py`'s own subprocess isolation.

- `test/TESTS.md`: the test-suite counterpart to `src/fim/API.md`,
  generated by the new `dev/bin/generate-test-docs` from every test
  module's own docstrings under `test/`. Wired into the same freshness
  gates as `API.md` (`build`, `pre-commit`, `pre-push`,
  `dev/bin/validate-repository`'s own markdownlint exclude list) and
  covered by a companion completeness test,
  `test/validation/test_test_docs.py`. `doc/fim-simulator-detailed-
  test-plan.md` now links every test file/function it names directly
  into this new reference, roughly 40 occurrences, rather than leaving
  them as plain, unclickable names.

- `dev/docker/hierfstat/` (a pinned `r-base:4.6.1` image with hierfstat
  0.5-11 installed) and `dev/bin/compare-against-hierfstat`: this
  project's first cross-implementation comparison against a genuinely
  independent simulator of the same model, rather than another way of
  checking this project's own math against itself. hierfstat's own
  summary statistics are deliberately never called (they are finite-
  sample, bias-corrected estimators, a different quantity from this
  project's exact `h_s`/`h_t`/`g_st`/`jost_d` -- the same trap already
  found for Weir & Cockerham and Chao et al.'s starling estimates,
  confirmed a third time this session against mmod's own test suite);
  instead the tool reads hierfstat's raw simulated genotypes directly
  and runs this project's own statistics on them. Not wired into
  `build`/`ci.yml`, matching `dev/bin/calibrate-statistical-bands`'s own
  precedent -- a report, not a pass/fail assertion. Run for real this
  session at this project's own Part VI scenario (`population_size=100,
  m=0.01, mu=0.005, d=4`, 200 loci, 4000 generations): hierfstat's own
  simulated `G_ST=0.1775, D=0.5922`, against this project's own engine's
  characterized mean (`G_ST=0.175765, D=0.603904`,
  `test/validation/statistical-calibration-evidence.json`) and the
  closed-form prediction (`G_ST=0.1698, D=0.6000`) -- all three within a
  few percent of each other, hierfstat's own `G_ST` landing closer to
  this project's engine than to the diffusion-limit theory.

- A new deterministic, parametrized test,
  `test_stepping_stone_differentiation_is_at_least_the_island_models`
  (`test/validation/test_simulator_equilibrium.py`), checking Kimura &
  Weiss (1964)'s claim (cited by Whitlock & McCauley 1999) that
  stepping-stone differentiation is at least as large as the island
  model's at matched per-deme migration rate. No new production code:
  reuses the existing `_identity_fixed_point` (island) and
  `_pairwise_identity_fixed_point` (stepping stone, on a ring matrix
  from `fim.model.topology.stepping_stone_neighbors`) oracles end to
  end. Seven scenarios (weak/strong migration, few/many demes,
  small/large `N`/`mu`), all confirmed numerically before the assertion
  was written; the `d=3` case is a deliberate boundary check -- a ring
  and the island model are the same graph at `d=3`, so `G_ST`/`D` come
  out exactly equal there, which is why the assertion is `>=`, not `>`.
  Closes the one item a double-check of this session's own "open items"
  tracking found dropped rather than deliberately deferred -- flagged
  twice (once against the Crow & Aoki torus scenario's own open
  questions, and once implicitly by a same-day monotonicity build that
  covered migration/mutation-rate monotonicity but not this topology
  comparison) and picked up by neither.

- Four new closed-form functions in `src/fim/statistics/
  differentiation.py`, from Whitlock (1992, *Evolution* 46:608-615):
  `identity_recovery_rate`, `_equilibrium`, `_trajectory`, and
  `_half_life`, predicting how *fast* a single population's identity by
  descent moves toward equilibrium after a disturbance, in Wright's
  classical infinite-island model -- a genuinely new kind of prediction
  for this project, whose existing literature-grounded functions all
  predict an equilibrium *value*, never a convergence *speed*. Shown,
  not just cited, to be an exact algebraic reduction of this project's
  own already-validated `_iterate_identities` recursion (the Crow &
  Aoki torus scenario's own Tier 1 oracle) in the `d -> infinity`,
  `mu = 0` limit -- confirmed by a new deterministic test,
  `test_identity_recursion_reduces_to_whitlock_infinite_island_
  trajectory` (`test/validation/test_simulator_equilibrium.py`), at
  `d=100,000` against a new `_ONE_OVER_D_TOL` bound (an `O(1/d)`
  residual, the same shape of approximation `equilibrium_g_st`/
  `equilibrium_d` already carry as `O(1/N)`). Closes a citation gap an
  earlier pass had left open (Whitlock (1992b) itself was not
  available at the time). An engine-level empirical convergence-speed
  test and the paper's own demographic-variability material are both
  explicitly out of scope for this change. Adds five new tests to `test/statistics/
  test_differentiation.py`, and fixes a pre-existing `mypy` gap that
  same file's Nei `R_ST` test carried since it was added
  (`r_st(table)`'s own `float | None` return type was never narrowed
  before comparison -- caught only now because this session, unlike the
  Nei session, ran `mypy` over the test file directly, not just the
  statistics module it exercises).

- Three more Nei (1973) statistics in `src/fim/statistics/
  differentiation.py`: `d_m`/`r_st` (Eqs. 10-11, the mean pairwise
  between-deme gene diversity and its ratio to within-deme diversity —
  an absolute, deliberately not-`[0, 1]`-bounded measure, unlike every
  other differentiation statistic already in this module) and
  `g_st_log` (the paper's own unnumbered closing-discussion "better
  estimate" of `G_ST` for strong, subspecies-level differentiation,
  never named or numbered in the source). This project's existing
  `h_s`/`h_t`/`g_st` already matched the paper's central result (Eqs.
  8-9) exactly; these three close the remaining gap short of the
  three-level hierarchical decomposition (Eqs. 12-14), which is
  explicitly out of scope — this project's `FrequencyTable` data model
  has no nested-deme concept to build it on. `g_st_log` is proven
  (not just tested) to be bounded in `[0, 1]`, from the same two facts
  `g_st` already relies on (`H_S <= H_T` always; both are
  probabilities) — the source paper states no such bound itself. Adds
  four new tests to `test/statistics/
  test_differentiation.py` and extends three existing ones (bounds,
  the shared-fixation `None` case, and the multiple-demes requirement)
  to cover the new functions alongside the ones they already checked,
  plus a short Appendix A addition (symbol table rows and two formula
  blocks) to `doc/jost-differentiation-measures.md`.

- A fifth engine-level scientific test,
  `test_chao_shannon_equilibrium_scenario_via_engine`
  (`test/validation/test_simulator_equilibrium.py`), comparing the real
  `fim()` engine's own simulated Shannon-entropy statistics against
  Chao et al. (2015)'s closed-form equilibrium predictions
  (`equilibrium_shannon_entropy_total`/`_subpopulation`/
  `equilibrium_shannon_differentiation`) — the first engine-level test
  in this project validating a genuinely independent statistic family
  (Shannon entropy, not heterozygosity) against the real, stochastic
  simulator, not just the closed-form theory. Reuses this file's own
  already-proven-convergent Part VI scenario (`N=100, m=0.01, mu=0.005,
  d=4`) rather than searching for a new one, but at double Part VI's own
  horizon (2000 generations, not 1000) — deliberately, not arbitrarily:
  Chao et al. (2015) state directly that Shannon-based statistics
  converge more slowly than `G_ST`, confirmed for this exact scenario
  (a quick single-seed horizon sweep, 1000 through 8000) before
  committing to 2000. Adds `_run_engine_replicates` (factoring the
  shared engine-running step out of `_run_engine_pooled`, which now
  builds on it, so a scenario's own trajectory is never simulated twice
  for two different statistic families), `_run_engine_pooled_shannon`,
  and `_pooled_shannon_statistics` (reading `log(within_hill_number(
  table, 1))`/`log(total_hill_number(table, 1))` off a final state —
  already-exact quantities, not an approximation). `dev/bin/
  calibrate-statistical-bands` gained the matching
  `_characterize_chao_shannon_equilibrium` scenario (its own three-
  named-statistic schema, distinct from every other scenario's `G_ST`/
  `D` one — merged into the same evidence file directly rather than
  forced through the shared `G_ST`/`D` rendering path) and a
  `--replicates-chao-shannon`/`--seed-chao-shannon` flag pair. A real
  10-replicate characterization pass found `H_S`'s own empirical mean
  within `0.009` of its theoretical prediction, and `H_T`/Shannon
  differentiation both within about 1.5 characterized standard
  deviations — reported plainly in `doc/statistical-calibration-
  evidence.md` rather than investigated further to force an exact
  match.

- A fourth engine-level "published scenario" scientific test,
  `test_crow_aoki_torus_scenario_via_engine`
  (`test/validation/test_simulator_equilibrium.py`), reproducing Crow &
  Aoki (1984)'s own two-dimensional toroidal stepping-stone `G_ST`
  value (Table 1, `n=9, N=20, M=1.0, u=10⁻⁵`, published `G_ST=0.172`) —
  a genuinely independent migration topology from every existing
  scenario (a 3-by-3 torus with four-nearest-neighbor migration, versus
  the symmetric island model every prior scenario used) and, more
  importantly, from an author with no connection at all to the Jost/Chao
  cluster every other literature-grounded test in this project traces
  back to. Adds `_crow_aoki_torus_matrix` (`test/validation/
  test_simulator_equilibrium.py`), building the dense migration matrix
  for an `L`-by-`L` toroidal lattice by hand via `fim.model.topology.
  dense_matrix_from_neighbors` — no new topology-sugar keyword was
  needed. `dev/bin/calibrate-statistical-bands` gained the matching
  fourth `_characterize_crow_aoki_torus` scenario and
  `--replicates-crow-aoki-torus`/`--seed-crow-aoki-torus` flags.
  Configuration (150 loci, horizon 6000 generations, `N=20`) was found
  empirically, not guessed: a first attempt at 100 loci / horizon 2000
  converged too slowly (a single seed's own `G_ST` trended `0.361 ->
  0.255 -> 0.213` as horizon lengthened to 4000 then 8000, without
  leveling off), and 60 loci proved too thin to reliably avoid all-loci
  global fixation. Unlike the three existing scenarios, this one has no
  independent exact-recursion oracle (the existing `_identity_
  coefficients` are specific to the symmetric island model, not a torus
  lattice) — an acknowledged, documented gap in rigor relative to them,
  scoped separately as a possible follow-up rather than built here.  The
  characterization pass's own empirical mean (`0.272`) lands measurably
  above the published value, well inside the resulting 5-sigma band but
  not centered on it; documented directly (`doc/statistical-
  calibration-evidence.md`) as a plausible `O(1/N)`-scale residual at
  `N=20`, the smallest population size used anywhere in this file, and
  reported honestly rather than adjusted away. That evidence document's
  own `crow_aoki_torus` section also documents a provenance deviation
  from the other three scenarios: assembled from two exploratory runs
  sharing the same seeded code path rather than one full script
  invocation, with `D` captured for only 6 of the 10 replicates — noted
  directly rather than silently normalized to look identical to the
  other three.

- A native File/Configure/Run/View/Help menu bar in the desktop GUI,
  reachable from every screen (including mid-run): File covers
  configuration/run file-system actions (New/Open/Save configuration,
  Open run…, Reveal output folder, Quit); Configure jumps straight to
  any one of the model input screen's own six sections
  (Population/Migration/Mutation/Initial conditions/Convergence/Batch),
  now the only visible navigation for them — the on-canvas tab bar that
  used to be the sole way there is hidden, decluttering the input
  screen down to just the current section's own fields; Run covers the
  simulation lifecycle (Run simulation, Cancel run); View
  holds a "Significant digits" submenu (2/3/4/5/6/8, default 3) that
  changes how many digits every displayed statistic rounds to — cosmetic
  only, never touching the full-precision values every run's own
  `report.json`/`manifest.json` still records; Help opens a new in-app
  Help screen rendering the [usage guide](doc/usage.md) and
  [configuration reference](doc/configuration.md) with working
  cross-links, links out to the full documentation on GitHub, and adds
  "Check for updates" — the same opt-in GitHub Releases check `fim
  update --check` already performs from the command line, now also
  reachable from the GUI.

- The Results and Batch results screens now show every deme-pair panel
  at once, as a small-multiples grid, once `d` is 3 or more (previously
  only the first pair was ever drawn, even though the data for every
  pair was already computed); every scatter panel gains a labeled,
  numbered `0.0`–`1.0` probability scale on both axes, matching the
  reference visualization's own figures. Every named statistic — a
  scalar run's own six, and the batch confidence intervals — now
  renders through the same meter widget.

- The five separate screens (Model input, Running, Results, Batch
  results, Animated trajectory) are now one unified run view, in
  exactly one of three states — `initial` (an editable form, nothing
  run yet), `running` (live progress), `completed` (a finished run's
  own summary) — at a time, reached by "Run simulation" from wherever
  it is clicked and never a full-window navigation. Interrupting a run
  (Cancel, or an error) freezes the view exactly as it last rendered,
  with a banner overlaid, rather than switching anywhere. There is no
  longer a separate "Animate" trigger: any scalar run with more than
  one persisted generation — freshly finished, or re-opened later —
  auto-populates the same time slider directly within its own
  `completed` view, in the background, without blocking that view's
  own display of the run's final state. Re-running from `completed`
  reuses the same "Run simulation" control that started the first run,
  with no separate "New run"/reset step.

- The live Running screen gains the same "Compare demes directly" pair
  selector too, live: picking a pair tells the in-progress simulation's
  own background thread to start including that pair's own panel in
  every subsequent push (one bridge call per selection, not one per
  tick), for both a scalar run's own generations and a batch's own
  pooled replicates. "Show overview" reverts instantly, from whichever
  view the screen already had on hand.

- Every Configure section (Population, Migration, Mutation, Initial
  conditions, Convergence, Batch) now opens as a small dialog floating
  over whatever screen is currently showing, instead of switching the
  whole window to the Model input screen — including the auto-jump to
  an invalid field's own section on "Run simulation".

- Configure also gains three direct value-selector submenus that set a
  field immediately, no dialog: Deme weighting, Mutation model, and
  Convergence statistic — the last one adds or removes one statistic
  from the active set on each click, rather than replacing the whole
  selection, so it can never silently discard a multi-statistic
  combination already configured in the Convergence dialog.

- A desktop GUI (`fim-gui`, or double-click the packaged executable /
  `fim.app` / run `fim` with no arguments) alongside the existing command
  line: six screens covering model input, a live scatter plot while a run
  or batch is in progress, results (scalar and batch), opening and
  re-analyzing a previous run, and an animated playback of any persisted
  trajectory. Reads and writes the exact same `results/` folder and file
  formats the command line already does — a GUI-authored run with the same
  parameters and seed produces byte-identical output to the same
  configuration run from the terminal. Ships on every platform: Windows
  (x64/ARM64), macOS (`.dmg`, both architectures), and Linux
  (`fim-linux-x64`, needs the system's own WebKitGTK package). See the
  [desktop GUI section of the command reference](doc/usage.md#desktop-gui-fim-gui).

- macOS (`fim-macos-arm64.dmg`, `fim-macos-x64.dmg`) and Linux
  (`fim-linux-x64`) release executables, alongside the existing Windows
  ones — every platform in the project's own support matrix now has a
  self-contained, no-Python-required distribution. Linux also gains
  `install.sh`, a `curl | bash` installer matching the rustup/uv
  pattern (no root, installs to `~/.local/bin`, verifies a checksum
  before installing anything).

- A native Windows ARM64 release executable, `fim-windows-arm64.exe`,
  built and smoke-tested alongside the existing x64 executable. PyInstaller
  never cross-compiles — the executable it produces always matches the
  architecture of the interpreter that ran it — so this required a second,
  independent `windows-arm64` job in `ci.yml` running on GitHub's hosted
  `windows-11-arm` runner with a native ARM64 CPython 3.12
  (`actions/setup-python`'s `architecture: arm64`), not a flag on the
  existing job. `publish` now downloads, verifies, and ships both
  executables, each with its own `.sha256` sidecar, in the same
  consolidated `SHA256SUMS` manifest.

### Changed

- Every named statistic's own `_`-suffix (`G_ST`, `E_ST`, `K_ST`, `H_S`,
  `H_T`) now renders as a real subscript (`G`, then a smaller, lowered
  `ST`) everywhere it appears as a label — the Results and Batch results
  screens' own meters, the Batch results table's column headers, and the
  Convergence tab's own statistic checkboxes — instead of a literal
  underscore character. `μ` (mutation rate) replaces the literal word
  "mu" throughout the Mutation tab's own labels for the same reason;
  every field's own name/id (what `config_form.py` and `input.js` key
  off of) is unchanged, only the human-visible text.

- A batch replicate's own "Run ID" table column now shows just its own
  `rNNN` suffix (e.g. `r001`), not the whole batch id repeated on every
  row — that id is already shown once, in full, directly above the
  table.

- A converged replicate's own Status column now reads "Converged"
  instead of "Converged (statistic converged)" — the parenthetical
  restated the same word a second time; a non-converged replicate keeps
  its own reason (e.g. "Not converged (hit the cap)"), which still adds
  real information.

- A run with more than six demes no longer defaults to a PCA
  projection, in either the GUI or `fim run`'s own `scatter.png` — both
  now default to one explicit pair (Deme 1 vs. Deme 2), matching every
  smaller-`d` panel's own bounded `[0, 1]` frequency axes and the
  reference visualization's own figures, which never use PCA at any
  `d`. PCA rendering itself is unchanged and still directly reachable
  for whoever wants that exploratory view; it is no longer chosen
  automatically.

- Bumped the pinned `numpy` dependency from `2.1.*` to `2.3.*` and
  `matplotlib` from `3.9.*` to `3.11.*` — the first minor series of each to
  publish `win_arm64` wheels for CPython 3.12, which the new
  `windows-arm64` release job needs to install natively rather than
  attempting a source build against an ARM64 MSVC/OpenBLAS toolchain no
  GitHub-hosted runner provides. Verified compatible before landing: the
  full test suite (519 tests, plus the `slow`/`statistical` layer `--ci`
  adds, 528 of 529 total with only the `packaging` marker excluded) passes
  unchanged against both new pins, and `mypy --strict` remains clean.

### Fixed

- The live Running screen's "Compare demes directly" selector could,
  under real system load, still show the overview for one more tick
  than necessary after clicking "Show pair" — the client-side flag
  deciding which one to draw used to flip only after the full
  bridge round trip resolved, which is later than the moment the pair
  itself was actually selected. It now flips immediately, so a chosen
  pair is never delayed behind an in-flight bridge call.

- A large-`d` run's scatter (the PCA fallback for `d > 6`) no longer
  plots its genuinely unbounded, signed coordinates through the same
  `[0, 1]` probability-scale frame every other panel uses — that frame
  was clipping and mis-scaling real points, some of which have a
  negative coordinate on one or both axes by construction (a PCA
  projection is not a probability). PCA panels now auto-scale to their
  own actual coordinate range, with plain numeric ticks instead of a
  probability scale, and each axis is labeled with its own explained
  variance and top-loading demes (e.g. "Principal component 1 (57% of
  variance; demes 2, 11, 4)") instead of a bare, uninterpretable
  "Component 1"/"Component 2".

- A batch run's live progress bar no longer visibly regresses late in
  a run with an adaptive `replicate_tolerance` stop set. The replicate
  count itself was never wrong — a worker that overshoots the
  triggering replicate can still be mid-run when the stop is decided,
  and its now-orphaned directory is pruned a moment later, so the very
  next poll legitimately sees fewer valid replicates than before — but
  the displayed count now tracks a high-water mark instead of the raw
  reported figure, so the bar only ever moves forward.

- Clicking "Run simulation" again from `completed` no longer leaves the
  just-finished run's own summary showing, unresponsively, for the
  full round trip of starting the next one — the view now clears to
  `running` the instant the click is accepted, not only once the
  bridge call that starts the run has returned.

- The scrubber auto-populating within `completed` no longer risks
  silently repainting the canvas over whatever "Show pair"/"Show
  overview" (or a fresh run started while the previous one's own
  frames were still loading) had just drawn — loading a frame set no
  longer draws anything on its own; only an explicit scrub or Play
  does.

- Closing the app (or, in this project's own test suite, a background
  bridge call outliving the specific window it was headed for) while a
  "Run simulation"/"Load configuration"/"Save configuration"/"Open a
  run…" click is still in flight no longer risks an unhandled crash —
  every bridge method that needs the app's own window now declines
  gracefully instead of indexing an empty window list.

- `.github/workflows/ci.yml`'s "Run the full CI gate" step's
  `timeout-minutes` (`30`) was too tight for the suite's own legitimate,
  already-documented cost, not a hang: GitHub Actions run 33320621024
  (`build (3.12)`/`build (3.13)`, commit `10f3c9f`) and, before it, run
  33287369208 (commit `0dd4282`, the first push to include the two
  newest `slow`+`statistical` engine scenarios in
  `test/validation/test_simulator_equilibrium.py`) both stalled at the
  identical point — immediately after that file's own fast items print
  their progress dots, no further pytest output before the 30-minute
  kill — which is not what a hang looks like across two independent
  attempts. Those five `slow`+`statistical` tests carry their own
  measured runtimes in their docstrings (~60 s, ~12 s, ~130 s, ~23 min,
  ~52 s, summing to ~27.2 min alone); added to the last known-green
  run's own real 624 s full-suite time (`2dd1ea3`, before the two
  newest scenarios existed), the legitimate total comes to roughly
  34-35 minutes before the ~30 s of lint/mypy/docs/package overhead the
  same step also carries — already past 30 minutes with no CI-runner
  slowdown assumed. Raised to 45 minutes.
  Still insufficient: run 33326916619 (commit `5085719`, a
  documentation-only push touching no test file or CI config at all)
  again timed out, both matrix jobs again stalling at the identical
  point, this time 41-42 minutes past it (46m51s/47m2s total) before
  the 45-minute kill — a real further increase over the ~27-34 minute
  range above, with nothing in the intervening commits able to add
  engine runtime. Most likely explanation: CI-runner speed variance (a
  known property of shared runners) on top of docstring runtimes that
  were only ever measured locally, never against actual CI-runner
  throughput. Raised again, to 75 minutes this time, with real margin
  rather than a minimal bump. A further recommendation, not yet acted
  on: `slow`-marked tests are already documented (`doc/
  fim-simulator-detailed-test-plan.md` §3) as intended for "CI nightly
  / on demand," not a blocking per-push gate, but no scheduled workflow
  exists in this repository at all — splitting them out would stop
  this class of problem recurring by construction rather than by
  raising this number again the next time a slow test is added or a
  runner has a slow day.
  A third timeout, run 33330448601 (commit `6db08c0`, the 75-minute
  raise itself -- again touching no test-affecting code), again
  stalled at the identical point, this time 71+ minutes past it
  (1h16m50s total) before the 75-minute kill. Three raises in a row,
  each insufficient almost immediately and each on a commit unable to
  add engine runtime, is not distinguishable from "the next raise will
  hold" -- it is the recurring-by-construction problem the previous
  entry already named. Acted on this time instead of raised again: the
  five `slow`+`statistical` engine scenario tests move out of the
  per-push gate entirely, into a new `slow-tests` job that only runs
  on `schedule` (nightly cron) or manual `workflow_dispatch`, with its
  own 90-minute budget and no effect whatsoever on push/pull-request
  latency. `build` gained a `--slow-only` flag (runs only `-m slow`,
  no coverage) for that job to call, and `--ci`'s own marker filter
  changed from excluding nothing to excluding `slow` (`-m 'not
  slow'`), keeping every other marker -- `statistical`, `gui`,
  `packaging` -- included by default rather than excluded by omission.
  The "Run the full CI gate" step's own `timeout-minutes`
  drops back to 20 now that it no longer carries the scenario suite's
  cost at all. `build`/`homebrew` are gated off the two new triggers so
  a scheduled/dispatched run adds only `slow-tests`, not a second full
  pipeline run alongside it.

---

## [1.1.0] - 2026-08-19

### Fixed

- Generation 0 (the Dirichlet-drawn, or explicit `p_0`, initial state) is
  a continuous prior, not a state the run's `N` gene copies could
  themselves produce — only generation 1 onward, once `drift` has
  resampled at `N` gene copies, lands on the model's own `1/N` lattice.
  This was previously undocumented, so the first trajectory row, the
  first convergence observation, and `fim stats --generation 0` all
  described a state the README's own model contract implied was
  impossible. Documented as deliberate (not a defect to fix in code) in
  `README.md`'s model contract, `doc/configuration.md`'s "Initial
  conditions" section, `doc/fim-simulator-design.md` §3.3, and
  `DirichletInitialCondition`'s docstring.
- Several docstrings and `doc/usage.md`/`doc/fim-simulator-test-plan.md`
  described the atomic-publish write path as making output
  "durable," including `_atomic_directory`'s claim that "no matter when
  a crash happens (a hard kill or power loss...)" no partial state is
  observable. There is no `fsync` anywhere in `src/`; the only
  synchronization is `handle.flush()` in `jsonl_store.py`, which reaches
  the OS page cache, not physical disk. Against process death — a
  crash, `^C`, `kill -9` — the guarantee holds exactly as described:
  the rename is atomic and either the whole directory exists or none of
  it does. Against power loss it does not: a directory that looks
  complete after an unclean shutdown can still contain a file whose
  content never reached disk. Narrowed every claim to the crash class
  actually covered ("flushed," not "durable") rather than adding
  `fsync` calls, which would trade this reproducibility tool's write
  throughput for a guarantee the design doesn't currently promise
  anywhere else.
- `ModelState`'s own constructor and `ModelState.from_rows` validated
  allele identity and row frequency more loosely than the config
  parser and `fim.persistence.store.normalize_row` did for the
  identical value shapes. `ModelState`'s frequency-map constructor
  accepted a truncated float allele ID (`1.9` silently becoming `1`)
  and a negative one; `from_rows` accepted `True` (coerced to `1.0`)
  and the string `"1"` as a frequency, and enforced no `(0, 1]` bound
  at all. Added `fim.model.identifiers` with
  `parse_integer_identifier` (moved from the config parser, unchanged)
  and `parse_bounded_frequency`, now the single rule used by the
  config parser, `ModelState`'s constructor, `ModelState.from_rows`,
  and `fim.persistence.store.normalize_row` — three call sites
  reading the same two value shapes can no longer drift apart
  piecemeal the way they already had once.
- `fim stats --q 1` ignored the run's `deme_weighting`, so one JSON
  report document could state two different values for the same
  concept: its own `E_ST` and `Differentiation_q`'s `"1.0"` entry,
  differing by up to 32% on a live run with unequal deme sizes.
  `_differentiation_q_for_state` called `differentiation_q` with no
  weights at all; `report_for_state` passed size weights whenever
  `deme_weighting` was `"size"`, the default. `q = 0` and `q = 2`
  already matched `K_ST` and `D` exactly — only `q = 1`, the order
  `deme_weighting` actually has any effect on, drifted. Threaded
  `params.deme_weighting`/`population_sizes` into the CLI's
  `Differentiation_q` computation the same way
  `fim.engine._statistics_for_locus` already does for the report.
- `fim stats` rejected every manifest `fim` 1.0.0 wrote — the only
  released version so far — with `manifest is missing: schema_version`,
  a message naming the absent JSON key rather than the cause: 1.0.0
  predates the `schema_version`/`artifacts` contract entirely.
  `RunManifest.from_dict` now recognizes this specific case (only
  `schema_version` missing, a recognizable `software_version` present)
  and raises an error naming both the cause and the remedy — there is no
  automated migration for a pre-schema-version manifest; re-run the same
  configuration with the current `fim`. Documented in `doc/usage.md`'s
  `manifest.json` section as a compatibility note.
- A parallel batch (`--workers` greater than one, the CLI default)
  published orphan `replicate-NNN/` directories: `fim.engine.
  _run_batch_parallel` submits a whole worker batch and applies an
  adaptive `replicate_tolerance` stop only afterward, in ascending
  replicate order, so a worker beyond the replicate that triggered the
  stop still ran to completion and fully wrote its own directory before
  its result was discarded. `_command_run_batch` now prunes any
  `replicate-*` directory not among the published results before the
  atomic rename, so the published set always equals `manifest.json`'s
  `replicate_run_ids` exactly. Confirmed live: `--workers 4` with a
  generous `replicate_tolerance` reliably left `replicate-003` and
  `replicate-004` behind before the fix.
- The batch-level `manifest.json` was a raw, unversioned dict that
  `fim.persistence.manifest.read_manifest` could not parse at all
  (`missing: convergence, schema_version`) and carried no digest of
  `summary.json` or of any child manifest, unlike every scalar run's own
  manifest. Added `BatchManifest`, `read_batch_manifest`, and
  `write_batch_manifest`, parallel to the existing `RunManifest`
  machinery: a `schema_version`, and an `artifacts` map digesting
  `summary.json` and every replicate's own `manifest.json`, computed
  once every sibling artifact is flushed.
- `replicate_summary` omitted `H_ST` — every per-replicate `report.json`
  printed it, but the batch-level statistic loop never named it, so a
  batch could not interval-estimate the correctly partitioned
  between-deme heterozygosity. Added, plus a self-asserting test that
  parses `FinalReport`'s own field annotations so a future statistic
  added there and never propagated to `replicate_summary` fails
  immediately.
- An unpicklable `clock` or `store_factory` closure reached
  `ProcessPoolExecutor` under `max_workers` and failed as raw pickling
  noise from inside worker-process spawn machinery, with nothing at the
  call site naming which argument was at fault. `fim.engine.fim` now
  preflight-checks both with `pickle.dumps` before starting any worker
  process. Separately, `fim.cli.main`'s exception handler now also
  catches `ArithmeticError`, `TypeError`, and `pickle.PicklingError`,
  which could previously escape as raw tracebacks instead of the CLI's
  own `fim: error: ...` reporting.
- `fim run`'s `--workers` and `--sequential` flags parsed successfully
  together and silently ignored `--workers`. They are now declared as an
  `argparse` mutually exclusive group, so combining them is a clear
  argument-parsing error instead of a silent no-op.
- `--workers 0` silently became the CPU-count default
  (`arguments.workers or _cpu_count()` treats `0` as falsy) instead of
  reaching `fim.engine.fim`'s own `max_workers must be at least 1`
  rejection — the one value it explicitly validates never got there.
  Changed to an explicit `is not None` check.
- `dev/bin/validate-repository`'s `markdownlint` invocation and
  `.markdownlintignore` did not exclude `doc/dev/` review scratch, so a
  documented contributor command failed on a clean `dev` checkout the
  moment any review file crossed 120 columns. `dev/bin/check-doc-links`
  already excluded the directory; both now match.
- `CONTRIBUTING.md` and `doc/fim-simulator-detailed-design.md` still
  instructed `mypy --strict src` in three places, the exact scope
  narrowing commit `4d29387` removed from `build` and
  `dev/git-hooks/pre-push` (and `test/test_mypy_scope.py` guards
  against). All three now say bare `mypy`.
- `doc/fim-simulator-design.md` §4.3 claimed `deme_weighting` governs
  `E_ST` "and, if configured, the convergence statistic." It affects
  `E_ST` alone: `fim.statistics.differentiation.statistics_report`
  forwards deme weights only to its own `e_st()` call, so the setting is
  a no-op for every other reported statistic and for any
  `convergence_statistic` other than `E_ST`. This was flagged and
  marked fixed in the prior remediation round without the wording
  actually changing.
- `doc/configuration.md`'s validation summary omitted three rejection
  rules added by commit `d8c3bd5` (`seed < 0`, `convergence_window`
  exceeding `max_generations + 1`, `replicate_minimum` exceeding
  `n_replicates`) and still typed `seed` as plain "integer" rather than
  non-negative. Documented in both the per-key sections and the summary
  table.
- `SECURITY.md` had no version-support table and its dependency list
  omitted `pyparsing`, a deliberate transitive pin on a Matplotlib 3.9
  compatibility issue recorded only in `CHANGELOG.md` and the detailed
  design until now.
- `trailing_window_stable`'s odd-window half-split (`window // 2`
  observations in the first half, one more in the second) was legal and
  deliberate but undocumented. Documented in the function's docstring
  and `doc/configuration.md`'s `convergence_window` section.
- `JSONLTrajectoryStore.read`'s tolerance of a partial trailing line had
  no stated reason. Documented that trajectory completeness is a
  manifest/CLI-level guarantee (`fim.cli._verify_trajectory_integrity`'s
  digest check and `fim.cli._command_stats`'s generation-count
  cross-check), not one this store makes on its own.
- The `_SIGMA_*` constants that set the pass/fail boundary of the three
  most important scientific tests (`test/validation/
  test_simulator_equilibrium.py`) came from an unretained characterization
  pass — no program, seeds, raw output, or environment fingerprint, only
  a value and a rough note in a code comment. Added
  `dev/bin/calibrate-statistical-bands`, a versioned characterization
  program that runs each scenario's exact configuration (via the assertion
  test's own scenario-construction functions, loaded by path, so it can
  never silently drift from what is actually tested) at a distinct seed
  and a larger replicate count, and writes its raw per-replicate output,
  seeds, and environment fingerprint to
  `test/validation/statistical-calibration-evidence.json`. An analytic bound was
  considered (the per-replicate `G_ST`/`D` estimate is a ratio-of-means
  statistic sampled from a multi-generation stochastic recursion; a
  closed-form variance would need delta-method propagation through that
  recursion's higher moments, not currently derived) and is documented as
  not currently available rather than silently skipped. Deliberately not
  wired into `build` or `ci.yml`: a characterization pass is itself
  stochastic by design, so it stays out of the deterministic PR gate.
  Re-running the new script found two deployed constants
  (`_SIGMA_PART_VI_D`, `_SIGMA_DEAR_NOLAN_LOW_G`) narrower than a larger,
  retained sample supports; both were widened accordingly (the assertion
  tests continue to pass at their existing fixed seeds, since a wider band
  only relaxes the check). Added
  `test/validation/test_calibration_provenance.py`, checking the script
  stays out of the gate and the evidence document stays populated.
- `ci.yml` ran the entire test suite as one `./build --ci` step, so the
  `slow`/`statistical` scenario suite's own wall-clock cost (18m07s at
  review time) was invisible in the Actions run summary — indistinguishable
  from lint, type-checking, docs, and packaging, all bundled into the same
  opaque step, with no budget bounding any of it. Split into two named
  steps: a fast step re-running `build`'s own default marker-filtered
  layer (no coverage, `--no-lint --no-type --no-docs --no-package`) to
  fail in seconds before the expensive layer runs at all, then the
  unchanged authoritative `./build --ci` gate. Each step declares its
  own `timeout-minutes` (5 / 30) — a hard budget enforced by the runner
  itself, not a wall-clock assertion inside the test run, which
  machine-speed variance would make a non-deterministic pass/fail
  signal. Added `test/validation/test_ci_runtime_budget.py`, statically
  checking both steps stay present, correctly ordered, and budgeted.
- The across-replicate Student's-t critical value interpolates an
  untabled degrees of freedom in `1/df` between two printed-table
  rows — a defensible dependency-free choice, but nothing previously
  bounded the interpolation's actual error against a reference
  independent of that same table and formula; every existing test
  either read a tabled row back or recomputed the identical 1/df
  formula the production code already used, so a wrong interpolation
  weight or a transposed table row would have passed as long as it
  was internally self-consistent. Added a test-only oracle
  (`test/statistics/test_interval.py`) that numerically integrates
  the closed-form Student's-t density via Simpson's rule and checks
  each interpolated critical value's implied tail probability against
  it, for ten untabled degrees-of-freedom values across the whole
  table; verified sensitive by deliberately breaking the production
  interpolation weight and confirming the new test fails from its own
  computation, not merely alongside the pre-existing formula-echo
  test. Pure standard library — no new runtime or test dependency.
- `SimulationParams` accepted stopping rules that could structurally
  never fire. `convergence_window` could exceed `max_generations + 1`
  (the most generations a run can ever record — generation 0 plus
  `max_generations` steps), so `TrailingWindowCriterion.is_stable`
  could never see a full window before the generation cap ended the
  run; independently, `replicate_minimum` could exceed `n_replicates`
  whenever `replicate_tolerance` was set (and `n_replicates > 1`), so
  the adaptive replicate-batch criterion could never even be
  evaluated before the batch's own `n_replicates` cap ended it. Both
  configs ran to completion and reported an ordinary-looking "hit the
  cap" / "batch ended" result with no indication the stopping rule
  they described was unreachable from the start. Added
  `_validate_stopping_rules`, called from `SimulationParams.
  __post_init__`, rejecting both at construction. The per-replicate
  `dataclasses.replace()` reconstruction inside `fim.engine` forces
  `n_replicates=1` for each individual replicate run while copying
  `replicate_minimum`/`replicate_tolerance` through unchanged, which
  would otherwise make the new check spuriously reject every adaptive
  batch's internal replicates; guarded with `n_replicates > 1` since
  the adaptive-replicate machinery is provably inert at
  `n_replicates == 1` (`fim()` returns a scalar result before ever
  constructing the replicate monitor). Added a parametrized rejection
  case to `test/model/test_params.py`'s scalar-contract table for the
  window rule, `test_replicate_minimum_exceeding_n_replicates_is_
  rejected` to `test/engine/test_engine.py` for the replicate rule,
  and fixed the four existing tests whose fixtures happened to
  construct a now-invalid combination.
- `src/fim/viz/*` was entirely excluded from the coverage gate
  (`omit = ["src/fim/viz/*"]`), and its own test file
  (`test/viz/test_plots.py`) covered only happy paths — none of six
  `ValueError` guards across `scatter.py`/`diagnostics.py`, the
  pairwise-matrix grid-cell-hiding branch, the PCA single-point
  special case (which skips `numpy.linalg.svd` entirely), the
  legend-count cap, or either diagnostic view's file-writing branch
  had a test. Removed the coverage omit and added ten tests covering
  every reachable branch; `viz/` is now at 100% branch coverage (the
  overall gate moved from 95.76% to 96.06%). One guard
  (`_frequency_points`'s empty-point-matrix check) is unreachable
  through any validly constructed `ModelState` — marked
  `# pragma: no cover` with the specific invariant it depends on
  stated inline, rather than forced to pass via a contrived fixture
  that doesn't represent a real caller.
- Nothing guarded the test suite's own Hypothesis configuration:
  `test/conftest.py` registers and loads a `derandomize=True` profile
  so every property-based test is a pure function of its seed, but a
  silent future edit to that registration — or a competing
  `load_profile` call sequenced after it — would only have shown up as
  an intermittently flipping property test, not a named, immediate
  failure. Added `test/test_hypothesis_profile.py`, asserting
  `settings.default.derandomize` directly (the profile actually active
  for whatever test runs next, not merely that a correctly configured
  one exists somewhere unused).
- `dev/bin/check-doc-links` scanned `doc/dev/` — scratch and review
  material declared out of scope by its own `doc/.gitignore` ("dev")
  — as if it were reviewable documentation, reporting broken links,
  broken anchors, and orphan-document errors for content never meant
  to be linked into the doc set at all. The checker now excludes the
  `doc/dev/` subtree specifically (by path, not by directory name —
  a bare `"dev"` exclusion would have incorrectly also skipped the
  real, wanted `dev/git-hooks/README.md` at the repository root, which
  happens to share the same bare directory name one level up). Added
  `test_checker_skips_doc_dev_but_not_repository_root_dev` asserting
  both halves of that distinction.
- The `packaging` pytest marker (`"requires a built distribution"`) was
  declared in `pyproject.toml` but carried by zero tests, and `build`'s
  `--ci` invocation hard-coded `not packaging` even in CI mode — so
  wheel/sdist validation lived only in `build`'s own venv-based smoke
  step (raw shell, not `pytest`), which no contributor exercised under
  plain `pytest` and which a `packaging`-marked test could never reach
  through any path CI or a contributor actually runs. `build`'s
  coverage-mode test invocation now drops its `-m` marker filter
  entirely under `--ci` (`pytest_marker_args=()`) instead of hard-coding
  `not packaging`, so a marker added in the future is included by
  default rather than silently excluded; the local (non-`--ci`) default
  still excludes `slow`, `statistical`, and `packaging` for fast
  iteration. The `packaging`-marked test added alongside this fix
  (`test/validation/test_sdist_contents.py`) is the first test this
  marker has ever actually carried.
- The source distribution (`sdist`) excluded `doc/`, `test/`, `dev/`,
  `CHANGELOG.md`, and `SECURITY.md` — only `LICENSE.md`, `README.md`,
  `src/fim`, and `version.txt` shipped, leaving a scientific package's
  source archive without the documentation, test suite, maintainer
  tooling, or release metadata a reviewer or downstream packager needs
  to actually review or rebuild it end to end. `[tool.hatch.build.
  targets.sdist]`'s `include` now also lists `/CHANGELOG.md`,
  `/CONTRIBUTING.md`, `/SECURITY.md`, `/dev`, `/doc`, and `/test`.
  Building a real sdist to verify surfaced a second, undocumented
  defect this change would otherwise have introduced silently:
  `hatchling`'s explicit `include` for `/doc` walks the filesystem
  rather than consulting `doc/.gitignore` (a *nested* `.gitignore`,
  which `hatchling` does not read), sweeping the entire gitignored
  `doc/dev/` scratch directory — AI review drafts and reference PDFs
  never meant for distribution — straight into the built archive. Added
  a matching `exclude = ["/doc/dev"]`. Added
  `test/validation/test_sdist_contents.py`: one static test asserting
  the required paths are declared, and one `packaging`-marked test
  that builds a real sdist and asserts `doc/dev/` is genuinely
  absent from it — a config-only test cannot see `hatchling`'s own
  file-walk behavior.
- Release-workflow dependencies and permissions were not immutably
  pinned or scoped, and `publish` had several rough edges. Every
  `uses:` reference in `ci.yml` and `gitleaks-ci.yml` (`actions/
  checkout`, `actions/setup-python`, `actions/upload-artifact`,
  `actions/download-artifact`, `gitleaks/gitleaks-action`) now names a
  full 40-character commit SHA instead of a mutable major-version tag
  a repository owner could silently repoint. Added `.github/
  dependabot.yml` tracking both `pip` and `github-actions` on a weekly
  cadence, so those pins and version ranges move forward on a
  reviewable schedule instead of drifting or never moving at all.
  `publish` now generates one consolidated `SHA256SUMS` manifest
  covering the wheel, sdist, and Windows executable (previously only
  the executable had a checksum, via its own pre-existing sidecar,
  kept as-is since `README.md` documents it specifically). Separately:
  `contents: write` — previously workflow-wide in the old
  `release.yml` — was already scoped to the `publish` job alone as a
  side effect of folding the release jobs into `ci.yml`; this pass
  adds the regression test formalizing it. The Windows inter-job
  artifact now has `retention-days: 1` (it exists only to hand the exe
  from `windows` to `publish` within one run; its durable home is the
  GitHub Release itself). `publish` now verifies the downloaded exe
  against its own `.sha256` sidecar before shipping either, rather than
  trusting the inter-job hand-off blindly. The tag/version check now
  requires the tag to match `vX.Y.Z` before comparing it to
  `version.txt`, rather than a bare string-equality check with no
  shape guard. Deliberately deferred: a hash-locked pip constraints
  file, which needs a lock-file tool (`pip-tools` or `uv`) this project
  does not currently depend on and an ongoing regeneration process —
  left as a follow-up rather than adopted silently as a side effect of
  this pass.
- The Windows executable was built with `upx=True` in
  `packaging/fim.spec`. UPX-compressed executables are a well-known
  antivirus/SmartScreen false-positive trigger — for a project whose
  README already has to talk Windows users past SmartScreen for the
  unsigned binary alone — and `upx` is an undeclared build dependency
  that PyInstaller silently skips compression for when it is absent, so
  a compressed build was a function of whichever runner image happened
  to build it, not of the tag. Set to `upx=False`; added a regression
  test (`test/validation/test_packaging_spec.py`) so it cannot come
  back without also pinning `upx` as an explicit, versioned build
  dependency.
- Any `v*` tag published a release from any branch with no CI gate.
  `release.yml`'s `windows` and `publish` jobs were triggered
  independently by the same tag push as `ci.yml`, with no dependency
  between the two workflows — a tag could publish a release before CI
  had even started, let alone passed, and nothing checked that the
  tag's commit was reachable from `main` or that the tag was more than
  a bare, message-less ref. `windows` and `publish` now live inside
  `ci.yml` itself, gated by `needs: [build, verify-tag]` and
  `needs: windows` respectively — a structural dependency GitHub
  Actions enforces, not an independent trigger that merely happened to
  fire around the same time. The new `verify-tag` job requires the tag
  to be annotated (`git rev-parse --verify "$GITHUB_REF_NAME^{tag}"`,
  which only an annotated tag object satisfies) and an ancestor of
  `main` (`git merge-base --is-ancestor`). `release.yml` is removed;
  `dev/bin/validate-repository`'s `yamllint` invocation updated to
  match. Repository-level branch protection on `main` and tag
  protection on `v*` are GitHub settings outside version control and
  are documented as a one-time manual checklist in `CONTRIBUTING.md`
  rather than applied automatically.
- A run's output directory was neither atomic nor integrity-checked. A
  scalar or batch run wrote its files directly at the final `-o` path as
  it went, so an interrupted run (a crash, a killed process, a full
  disk) left a partial directory with no way to tell it apart from a
  complete one; nothing recorded whether `trajectory.jsonl` still
  matched what the run actually wrote, so an edited or truncated
  trajectory re-analyzed silently under `fim stats`. Every run's output
  directory (the whole four-file set for a scalar run, or the whole
  `replicate-NNN/` tree plus `summary.json`/`manifest.json` for a batch)
  is now built in a hidden temporary sibling and published at the final
  path with a single atomic rename, only once every artifact is durable
  — see `_atomic_directory` in `fim.cli`. `manifest.json` is now written
  *last*, augmented with each sibling artifact's SHA-256 digest and byte
  count (`fim.persistence.manifest.hash_file`); `RunManifest` gained
  `schema_version`, `generation_count`, and an optional `artifacts`
  field recording those digests. `fim stats` now recomputes and checks
  the trajectory's digest and generation count against the manifest
  before reading a single row, refusing a tampered or mismatched file
  with a named error instead of silently proceeding. `-o` now refuses
  *any* pre-existing output directory, empty or not — stricter than the
  prior any-artifact-file check, and necessary for the atomic rename to
  be unambiguous. Added failure-injection tests at the trajectory-write,
  report-write, and plot-render boundaries (both the scalar and batch
  paths) confirming the target directory never exists after an
  interruption at any of them.
- The mypy type gate's configuration and its actual invocations disagreed
  with each other. `[tool.mypy]` set both `files = ["src", "test"]` and
  `packages = ["fim"]`, which mypy rejects together (it accepts at most
  one of `files`, `packages`, or explicit CLI arguments), so a bare
  `mypy` failed immediately with "May only specify one of: module/
  package, files, or command" — before checking anything. `build` and
  `dev/git-hooks/pre-push` both sidestepped the crash by always passing
  an explicit `mypy --strict src`, which happens to override a
  conflicting config instead of erroring, but that same explicit `src`
  argument also silently narrowed the checked scope away from `test/`
  regardless of what `files` said — so the type gate actually run in CI
  and at push time had never covered `test/` at all. Running `mypy src
  test` directly surfaced 13 real errors across four test files that had
  been accumulating unnoticed. Dropped `packages` from `[tool.mypy]`;
  moved `build` and `pre-push` to the bare `mypy` invocation so the
  config is the single source of truth for scope; fixed all 13 errors,
  preferring the real underlying issue over a suppression in every case
  — a private `Figure._suptitle` access became the public
  `get_suptitle()`; two return-type/annotation gaps in
  `test/statistics/test_differentiation.py` and
  `test/model/test_state_validation.py` got explicit type narrowing or
  annotations; two 3D/scatter-specific matplotlib return types
  (`Axes3D.get_zlabel`, `PathCollection.get_sizes`) got `isinstance`
  narrowing that doubles as a genuine runtime assertion instead of an
  ignore; one deliberately-invalid-type test call and one genuinely
  unstubbed alias method (`get_facecolors`, matplotlib's own
  `_api.define_aliases`-generated alias for the stubbed
  `get_facecolor`) kept the project's existing targeted
  `# type: ignore[arg-type/attr-defined]` pattern; and one
  `urllib.error.HTTPError` test construction switched from a bare `{}`
  to a real `email.message.Message()` for its `hdrs` argument. Added
  `test/test_mypy_scope.py`, asserting statically (no mypy subprocess)
  that `[tool.mypy]` never declares a conflicting `packages` key
  alongside `files`, and that neither `build` nor `pre-push` passes mypy
  a positional path argument that would narrow it away from that
  config again.
- Adaptive `G_ST` batches raised `ValueError` on partial monomorphism
  (one tracked locus fixed for the same allele while another locus is
  still polymorphic) because three layers disagreed about what an
  undefined `G_ST` means: within-run watching substituted `0.0` per
  locus, the final report voided the whole multi-locus average if *any*
  locus was undefined, and the adaptive replicate-batch monitor tried to
  rescue a `None` report value only when the run's *averaged* `H_T` was
  exactly zero — a condition partial monomorphism never satisfies, since
  the polymorphic locus keeps the average above zero, so it raised
  instead. All three layers now agree on one rule: drop whatever is
  undefined and average what remains, at both locus and replicate
  granularity, and never fabricate a substitute or raise for a
  legitimately undefined value.
  - `_mean_g_st_across_loci` (new, in `fim.engine`) drops any locus
    where `G_ST` is undefined and averages the rest, returning `None`
    only when *every* locus is undefined. `report_for_state` and the
    within-run convergence watcher (`_convergence_values` /
    `_mean_statistic_across_loci`) both use it, so they can no longer
    disagree with each other.
  - `_replicate_stopping_values` now drops an undefined statistic for a
    replicate instead of raising or substituting `0.0` — the same rule
    `replicate_summary` already used for the *published* interval, so
    the stopping decision is now judged against the same sample the
    summary reports from, not a different one.
  - `ConvergenceMonitor.record()` accepts a mapping that omits any
    statistic undefined this round (previously it required exact
    coverage of every configured name); an omitted statistic simply
    does not advance its own trailing window that round. An unknown
    statistic name not in the configured set still raises.
  - Net effect on a run/batch watching only `G_ST` where it is
    *permanently* undefined (every locus, every generation or
    replicate, monomorphic): its trailing window never fills, so the
    run/batch now correctly falls back to `max_generations`/
    `n_replicates` instead of the prior behavior, where padding the
    window with fabricated `0.0`s reported spurious immediate
    "convergence" regardless of what the run was actually doing.
- `FiniteAlleleSpace` (the finite-alleles/K-allele mutation model) minted
  allele IDs outside `0 .. capacity - 1` whenever the generation-zero
  founding IDs at a locus were non-contiguous (for example `{0, 3}` at
  capacity 4). `_next_unminted` was seeded from `max(initial_ids) + 1`,
  so the gap between founders (`1`, `2`) was never mintable and later
  mutations walked past `capacity - 1` instead. A `finite_alleles` run
  seeded from a sparse `p_0` therefore silently modeled more than `K`
  alleles and never surfaced an error. New allele IDs are now allocated
  from the smallest unminted state in `0 .. capacity - 1`, and minting a
  state at or beyond `capacity` now raises instead of succeeding
  silently. `FiniteAlleleSpace` also now rejects a `capacity` below 2 at
  construction, rather than dividing by zero on the first mutation.
- `p_0` allele IDs and sparse `m` deme keys silently truncated a
  non-integral float and accepted a negative identifier through a bare
  `int(raw_value)` coercion. A truncated float (`1.9` parsed as `1`) ran
  the wrong allele to completion with no error; a negative allele ID was
  accepted at config-parse time and only failed much later inside
  `store.write_generation`, with an error naming persistence rather than
  the config. `SimulationParams.from_mapping` and direct
  `SimulationParams(...)` construction both reach this coercion (the
  latter only through `_normalize_initial_frequencies`, independently of
  the former's own parsing), so both paths are now guarded by a shared
  `_parse_integer_identifier` helper that accepts a native integer, an
  integral float, or a numeric string, and rejects a non-integral float,
  a boolean, or any other type outright. `p_0` allele IDs are further
  rejected if negative.
- The engine-validation test suite's equilibrium oracle
  (`test/validation/test_simulator_equilibrium.py`) approximated the
  mutation step's per-generation survival factor as `(1 - mu) ** 2`, its
  mean-only value, while the recursion actually needs that factor's
  second moment because it tracks a pairwise (two-lineage) identity
  quantity. The exact second moment is `(1 - mu) ** 2 + mu * (1 - mu) /
  N`; the omitted `mu * (1 - mu) / N` term was documented as an `O(1/N)`
  residual in five places even though the file's own module docstring
  calls the recursion "exact". Every scientific test's verdict is judged
  against this oracle, so the gap was invisible to every other test. Now
  computed exactly via a new `_mutation_survival` helper, with a
  derivation showing the fix is a closed-form identity rather than a
  truncated series (there is no missing `O(1/N^2)` or higher term to add
  on top of it).
- `SimulationParams.__post_init__` validated `seed` as "any integer",
  with no lower bound, so a negative seed passed config validation and
  was only ever rejected once `fim()` actually started and constructed
  NumPy's `PCG64` — by which point, in the CLI, the output directory
  could already exist. `seed` is now required to be `>= 0` at
  construction time, matching PCG64's actual legal range (its
  `SeedSequence` hashes any non-negative integer into a fixed-size
  entropy pool rather than enforcing an upper bound, verified up to a
  1024-bit seed, so non-negativity is the whole constraint). Every
  batch replicate's derived seed (`seed + replicate_index`) is
  therefore also always in range, with no separate bound needed, since
  `n_replicates` is already required to be at least 1 and Python
  integers never overflow.
- `dev/bin/check-doc-links` stripped every underscore and asterisk from a
  heading's anchor, including ones inside a `` `code span` `` where they
  are literal identifier characters, not markdown emphasis syntax — so a
  heading like `` ### `convergence_statistic` `` anchored at
  `#convergencestatistic` instead of GitHub's actual
  `#convergence_statistic`, and any link to it was rejected as broken.
  No heading anchor with an underscore had ever been linked to before, so
  the defect was latent rather than previously caught. Code-span content
  is now unwrapped to its literal text before anchor slugging, instead of
  going through markup stripping a second time.

### Added

- Support for watching several convergence statistics at once:
  `convergence_statistic` accepts a list of statistic names (in addition
  to the existing single-statistic default) and a new
  `convergence_combinator` (`"all"`, the default, or `"any"`) decides
  whether every watched statistic must be simultaneously stable before a
  run stops, or just one of them. `ConvergenceMonitor` now tracks an
  independent trailing-window history per watched statistic; a single
  statistic remains that mechanism's one-element special case, with no
  change to its existing behavior, report shape, or manifest format.
  `RunResult` gained `convergence_histories`, exposing every watched
  statistic's recorded trajectory, not only the primary one.
- Dedicated test coverage for the several-statistic feature: monitor-level
  tests for the `"all"`/`"any"` combinator semantics and the mapping
  contract `record()` requires once more than one statistic is watched; a
  params test for list acceptance, duplicate/unknown rejection, and
  round-tripping; an engine-level test proving the ordinary
  single-statistic report shape is unchanged; a reproducible
  several-statistic engine run reporting every statistic's history; a
  deterministic, seed-pinned test proving `"any"` stops a real run earlier
  than `"all"` (generation 5 vs. 15 for the same seed and parameters); a
  CLI test running a config with several statistics and a combinator; and
  manifest round-trip and malformed-input tests for the widened
  `statistic` field.
- Dedicated test coverage for per-deme island sizes (`N` as a length-`d`
  array): a per-deme drift-variance statistical test, an end-to-end engine
  run that bounds every generation's per-deme support by its own `N_i`,
  an engine-level check that `deme_weighting: size` uses actual per-deme
  sizes rather than an equal split, a params test bounding
  `initial_allele_count` by the smallest configured `N_i`, and a CLI test
  running a config with `N` as a list.
- Dedicated test coverage for a full asymmetric migration matrix (`m` as a
  `d` by `d` matrix): an operator test with genuinely directional, per-row
  weights (not merely a symmetric square matrix), a test proving the
  matrix path ignores `population_size` even when deme sizes differ by
  three orders of magnitude, a test proving the scalar rate is exactly the
  matrix's equal-size symmetric special case, a reproducible three-deme
  engine run over an asymmetric matrix, and a CLI test running a config
  with `m` as a matrix.
- Dedicated test coverage for per-locus length (`LocusSpec.length`
  varying across a run's `loci`): a params test with genuinely distinct
  lengths per locus rather than one shared value, an engine-level test
  proving the report is bit-identical regardless of which locus carries
  which length (length is inert data — it drives no statistic), a
  reproducible end-to-end run over loci with very different lengths, and
  a CLI test running a config with unequal per-locus lengths.
- Sparse, 1D stepping-stone migration topologies. `m` accepts two new
  compact config forms, both expanding to the existing dense matrix at
  load time: a one-based sparse neighbor map (`{deme: {neighbor: weight,
  ...}, ...}`, self-retention implied) covering any irregular topology
  by hand, and `{topology: ring|linear, rate}` sugar for the two classic
  1D stepping-stone cases. New module `fim.model.topology` provides
  `stepping_stone_neighbors` (generates the sparse map) and
  `dense_matrix_from_neighbors` (validates and densifies any sparse map,
  hand-written or generated) for direct use from Python.
- Dedicated test coverage for stepping-stone migration: exact hand-
  derived matrices for both topologies; confirming every row is
  row-stochastic across a range of deme counts; every documented
  validation rule (non-positive `d`, a ring below 3 demes, an
  out-of-range or self-referencing neighbor, weights summing past 1); a
  params test covering both the sparse-map and topology-sugar config
  forms, including JSON's string-keyed variant and round-tripping; an
  operator-level test proving migration through a ring/linear matrix is
  actually local — an allele
  private to one deme reaches only its direct neighbors after one
  generation, completely absent everywhere else, with the ring's
  wraparound neighbor as the one distinguishing data point from the
  linear chain; a reproducible end-to-end engine run; and a CLI test.
- An opt-in stochastic migrant-count model. A new `migrant_sampling`
  config key (`"continuous"`, the default and the only behavior in every
  prior release, or `"stochastic"`) controls whether each deme's migrant
  count is applied as the exact `rate * N` fraction it always was, or
  drawn fresh every generation from `Binomial(N_i, rate)` — mean
  `N_i * rate`, matching the continuous case in expectation but varying
  generation to generation. Migrant composition is unaffected either
  way: migrants still carry exactly the deterministic, weighted pool
  average, so `drift()` remains the pipeline's only operator that
  resamples every gene copy — the new option adds one random process
  (how many migrate) without duplicating the one already there. Applies
  uniformly to the scalar, matrix, and topology-derived `m` forms.
  `migrate()` gained an optional `rng` parameter; the default
  `"continuous"` path never passes one, so `migrate()`'s deterministic
  arithmetic, iteration order, and every existing exact-value test are
  unchanged, and no run that omits the new key is affected in any way.
- Dedicated test coverage for stochastic migrant-count sampling: a
  requires-`population_size` validation test; fixed-seed statistical
  tests (mirroring `drift`'s own variance-check style) confirming the
  sampled migrant fraction's mean and variance match `Binomial` theory
  for both the scalar and matrix code paths independently; a
  composition-preservation test proving two pool-only alleles always
  arrive in the pool's exact ratio regardless of the random count drawn
  that generation; a self-weight-of-1 edge case proving the stochastic
  and continuous matrix paths agree exactly when there is nothing left
  to sample; a params test for the new key's default, validation, and
  round-trip; two engine-level reproducible-run tests (one exercising
  `"stochastic"` directly, one proving a config that omits the key is
  byte-identical to one that spells out `"continuous"`); and a CLI test.
- An opt-in finite-alleles (K-allele) mutation model. A new
  `mutation_model` config key (`"infinite_alleles"`, the default and the
  only behavior in every prior release, or `"finite_alleles"`) controls
  whether a mutation event always mints a globally novel allele identity,
  or instead targets one of a bounded `4 ** length` states per locus
  (`fim.model.locus.finite_allele_capacity`), landing uniformly on any
  state other than its own current one — including, unlike the
  infinite-alleles model, a state that already exists elsewhere in the
  run (a *recurrence*). This removes an artifact of the infinite-alleles
  assumption at short loci, where treating every mutation as novel
  stops being a good approximation. The new `FiniteAlleleSpace` (one
  bounded state space per locus) and `FiniteAlleleRegistry` (dispatches
  to the right locus's space) never materialize the full state space,
  even when astronomically large: a target is decided as "a specific
  already-minted state" or "any not-yet-minted state" via one float
  probability that underflows cleanly toward `0.0` as capacity grows,
  recovering the infinite-alleles model in that limit without ever
  overflowing a fixed-width integer type. `mutate()` gained an optional
  `finite_alleles` parameter; the default `"infinite_alleles"` path never
  passes one, so `mutate()`'s existing arithmetic, iteration order, and
  every existing exact-value test are unchanged, and no run that omits
  the new key is affected in any way. `SimulationParams` also validates,
  per locus, that every starting allele ID (the founding range, or an
  explicit `p_0`'s specific IDs) fits inside that locus's own capacity.
- Dedicated test coverage for the finite-alleles model: `FiniteAlleleSpace`
  construction-validation tests; a deterministic property test proving a
  small state space's targets never equal their own source and never
  exceed capacity; an exhausted-capacity edge case where every draw must
  be a recurrence; an astronomically large capacity case proving
  recurrence becomes exactly impossible, not merely rare; a
  `@pytest.mark.statistical` test confirming the sampled recurrence rate
  matches theory within a pre-derived five-sigma band; a
  `FiniteAlleleRegistry` dispatch test proving two loci keep independent
  state spaces; `mutate()`-level tests covering per-locus capacity
  enforcement, mass accumulation (rather than overwriting) when two
  mutation events land on the same target, the opt-in contract (omitting
  `finite_alleles` matches passing `None` explicitly), and an end-to-end
  statistical recurrence-rate check through `mutate()`'s own
  source-attribution logic; two engine-level reproducible-run tests (one
  exercising `finite_alleles` directly and confirming the global capacity
  bound holds across an entire run, one proving a config that omits
  `mutation_model` is byte-identical to one that spells out
  `"infinite_alleles"`); and a CLI test.
- Per-locus mutation rates. `mu` generalizes to accept either a scalar
  (shared by every locus, unchanged from every prior release) or an
  explicit list with exactly one rate per locus, mirroring `N`'s own
  scalar-or-per-deme shape. A new `mu_b` config key, mutually exclusive
  with `mu`, derives each locus's own rate from a single per-base-pair
  probability and that locus's own `length`, via the differentiation-
  measures guide's exact Eq. 5 relation `mu = 1 - (1 - mu_b) ** length`
  (not its linear `mu_b * length` approximation). Previously, `mu` was a
  single value applied identically to every locus regardless of length,
  so two loci of very different lengths silently mutated at the same
  rate — an artifact this closes. `mu_b` is config-file sugar, exactly
  like the compact `n_loci`/`locus_lengths` locus form, the migration
  sparse map, and the stepping-stone topology mapping: it always expands
  to an explicit per-locus `mu` at load time, and `to_dict()`/
  `manifest.json` record only the expanded form, never `mu_b` itself. A
  per-locus list that happens to be uniform collapses back to a scalar
  for storage, matching `N`'s own collapsing behavior. `mutate()`'s `mu`
  parameter widens from `float` to accept either shape; every existing
  call site (which always passes a plain scalar) is unaffected, since a
  scalar broadcasts to every locus exactly as it always implicitly did.
- Dedicated test coverage for per-locus mutation rates: params tests for
  an explicit per-locus list, list-to-scalar collapsing when uniform, the
  exact `mu_b` derivation formula, `mu_b`'s own probability validation,
  and `mu`/`mu_b` mutual exclusivity (both given, or neither); `mutate()`
  tests proving a per-locus rate tuple only mutates the locus it belongs
  to and that a uniform tuple matches scalar-broadcast behavior exactly;
  an engine-level test proving a `mu_b` run is byte-identical to the
  equivalent hand-expanded per-locus `mu` list, not just equal in the
  derived rates; an engine-level test proving `mu_b` composes correctly
  with the (separately shipped) `finite_alleles` mutation model; and a
  CLI test.
- Adaptive, confidence-interval-driven replicate batching, and CLI support
  for replicate batches at all. A new opt-in `replicate_tolerance`
  (default: unset, `n_replicates` runs in full exactly as before) stops a
  batch early, once at least `replicate_minimum` replicates exist and
  every statistic named in `convergence_statistic` has an across-replicate
  Student's-t confidence interval (`fim.statistics.interval`, a
  dependency-free table-based critical value with linear interpolation in
  `1/df` and an exact normal-quantile tail) tightened to at most
  `replicate_tolerance` — combined across several watched statistics by
  the same `convergence_combinator` used within one run. `n_replicates`
  becomes the hard cap rather than a fixed count; a new
  `ConfidenceIntervalCriterion` implements the existing
  `ConvergenceCriterion` protocol and plugs into the unmodified
  `ConvergenceMonitor`, so nothing about the monitor itself changed. A new
  `fim.engine.replicate_summary` computes each reported statistic's
  across-replicate confidence interval from a batch of results; `G_ST` is
  dropped from a replicate whose locus is monomorphic across every deme
  (`H_T == 0`) rather than papered over with a substitute value, and a
  statistic left with fewer than two defined replicates is omitted
  entirely. `fim`'s batch loop also gained opt-in parallel execution
  (`max_workers`, real worker processes, not threads, since per-generation
  state is Python-object sparse maps that never release the GIL) and a
  `store_factory` for giving each replicate its own trajectory store —
  required across a process boundary, and available for the ordinary
  sequential loop too. `fim run` no longer rejects `n_replicates` greater
  than one: each replicate gets its own `replicate-NNN/` subdirectory
  keeping the existing four-file scalar-run contract, plus a batch-level
  `summary.json` and `manifest.json`; a new `--workers`/`--sequential`
  flag pair controls execution (parallel, one worker per CPU, by default).
- Dedicated test coverage for adaptive replicate batching: a table-based
  Student's-t critical-value test against published values plus
  interpolated and normal-quantile-tail cases; a confidence-interval test
  against a hand-computed interval and a zero-width identical-sample case;
  `ConfidenceIntervalCriterion` validation and monitor-composition tests;
  params tests for every new field's validation and `to_dict()`
  round-tripping (including that `replicate_tolerance` is omitted unless
  configured); engine tests proving the unset default is unaffected, an
  adaptive stop before the cap, a fallback to the cap when the minimum is
  unreachable, and the `G_ST`-substitution/summary-omission split; a
  parallel-versus-sequential equivalence test, worker-count and
  shared-store-rejection validation tests, a `store_factory` test in both
  execution modes, and a `MappingProxyType` pickle round-trip test (the
  defect that first surfaced this need); and CLI tests for the batch
  directory/summary/manifest contract, the default-parallel and
  explicit-`--workers` paths, adaptive early stopping through the CLI, and
  the non-empty-output-directory guard.

### Changed

- Updated the simulator design document (§9, §12) to record that unequal
  deme sizes, a full migration matrix, and per-locus length all shipped
  in the very first `SimulationParams`/`locus.py` implementation rather
  than remaining deferred, and to point at the new tests and
  `doc/configuration.md` as the supporting evidence and user-facing
  contract.
- Expanded `doc/configuration.md`'s `m` section with a worked asymmetric
  matrix example and two explicit behavioral notes: a matrix's rows are
  authoritative and are never rescaled by `N`, and the scalar rate is the
  matrix's equal-size symmetric special case.
- Expanded `doc/configuration.md`'s `loci` section with a worked example
  of two loci with different lengths and a note that length currently has
  no effect on simulation behavior.
- Updated the simulator design document (§5, §9) and `doc/developer.md`'s
  "Adding a new what-if" table to record that watching several convergence
  statistics is implemented, and to distinguish it from the pre-existing
  `AnyCriterion`/`AllCriterion` combinators (which combine several
  *criteria* over one shared history — a different axis from combining
  several *statistics*, each with their own history).
- Added `doc/configuration.md`'s `convergence_combinator` key and expanded
  `convergence_statistic` to document the list form.
- Updated the simulator design document (§9, §12) and `doc/developer.md`'s
  "Adding a new what-if" table to record that 1D stepping-stone migration
  shipped, narrowing the design document's stepping-stone out-of-scope
  entry to what is genuinely still unbuilt (a 2D lattice topology and a
  `MigrantPoolStrategy` interface for neighbor-selection logic that is
  not reducible to a precomputed matrix).
- Added `doc/configuration.md`'s sparse-map and topology-sugar `m`
  subsection, with worked examples of both compact forms and the
  validation rules each enforces.
- Corrected §9's several-convergence-statistics note, mislabeled "Note on
  the seventh row" when it documents the table's ninth row, and reordered
  all five "shipped" notes to match the table's own row order (they had
  drifted to 1st, 2nd, 4th, 9th, 3rd as each was added across separate
  passes).
- Corrected two rows of §9's extensibility table that had drifted from
  what the code actually does: `n_replicates` batches sequentially
  (`engine.py`'s own run loop), not as a vectorized NumPy array dimension
  as the row previously claimed; and "a different statistic should drive
  convergence" is retitled to be about swapping the convergence *rule*
  (`ConvergenceCriterion`, still unexposed via config — only
  `TrailingWindowCriterion` exists and `engine.py` hardcodes it) rather
  than about choosing which statistic to watch, which has always been
  free via `convergence_statistic` and predates every row in this table.
- Renamed the five pre-production, dated/model-tagged design documents to
  clean, user-facing names: `finite-island-model-introduction.md`,
  `jost-differentiation-measures.md`, `fim-simulator-design.md`,
  `fim-simulator-detailed-design.md`, and `fim-simulator-test-plan.md`
  (each previously prefixed with its generation date and model, e.g.
  `20260814-claude-sonnet-5-fim-simulator-design.md`). Also renamed
  `doc/img/20260814-fim-simulator-design/` to
  `doc/img/fim-simulator-design/` to match, and updated every internal
  and external cross-reference (`README.md`, `CONTRIBUTING.md`,
  `doc/developer.md`, and the five documents' own links to each other).
- Removed development-history narration from `doc/fim-simulator-design.md`,
  `doc/fim-simulator-detailed-design.md`, `doc/fim-simulator-test-plan.md`,
  `doc/configuration.md`, and `doc/developer.md`, now that every "what if"
  extension the design document originally deferred (per-deme island
  sizes, an asymmetric migration matrix, per-locus length, several
  convergence statistics, 1D stepping-stone topology) has shipped and is
  documented as current behavior elsewhere in the same document set.
  Deleted `fim-simulator-design.md`'s "Open questions requiring a
  decision" section (a resolved drafting-history log) and
  `fim-simulator-detailed-design.md`'s commit-by-commit milestone plan and
  "definition of done" section (both describing work that is complete);
  folded the milestone plan's still-relevant documentation-navigation
  content into a new engineering-reference subsection instead of
  discarding it. Stripped "ships with commit N.N" cross-references
  throughout the test plan, "(mocked)"/"initial pass"/"this pass" framing
  from the design document, and "fully supported in version 1.0.0"
  defensive phrasing from the configuration reference, keeping only the
  one genuinely version-scoped limitation (`n_replicates` on the CLI).
  Replaced the design document's fabricated walkthrough transcript with
  real, reproducible `fim run` console output, `report.json`, and
  `trajectory.jsonl` captured from an actual run of the document's own
  example scenario. Renumbered sections and fixed every resulting
  in-document and cross-document section reference; `usage.md`,
  `finite-island-model-introduction.md`, and
  `jost-differentiation-measures.md` needed no changes.
- Reviewed the whole documentation set for completeness, currency,
  language, and fit to its stated audience. The test plan gained the
  coverage it had no entry for — `fim.statistics.interval`,
  `ConfidenceIntervalCriterion`, the replicate-batch configuration keys,
  adaptive stopping, parallel replicate execution, and the batch artifact
  contract — and lost the stale claim that the CLI rejects a
  multi-replicate configuration. The engineering reference now describes
  `pre-push` as the working-tree gate it is rather than a check of the
  pushed commits, records the repository-file checks as digest-pinned
  Docker wrappers driven by `dev/bin/validate-repository` rather than a
  nonexistent markdownlint GitHub action, lists `bin/`,
  `include/dot-bashrc`, and the remaining `dev/bin` programs in its
  repository layout, and documents the deliberate `pyparsing` pin. The
  design document gained `statistics/interval.py` and the replicate-batch
  layer, split its extensibility table into variations reachable from
  configuration and landing spots for changes that are not built, moved
  the graphical front-end sketches into an appendix, and had its
  walkthrough transcript's run identity corrected against a re-run of the
  documented scenario. Remaining version-anchored and
  development-relative phrasing was removed from `doc/usage.md`,
  `doc/configuration.md`, `doc/developer.md`, and `src/README.md`, along
  with an implementation aside about worker processes and the interpreter
  lock that did not belong in a user guide. Each design document now
  records this review in a `Revisions` subsection beneath its original
  generation metadata.

## [1.0.0] - 2026-08-16

### Added

- Deterministic finite island model simulation with migration, infinite-alleles
  mutation, genetic drift, and configurable convergence monitoring.
- Incremental JSON Lines persistence for every generation, replayable manifests,
  final differentiation reports, and headless visualizations.
- Command-line workflows for initialization, simulation, persisted-trajectory
  analysis, version reporting, and opt-in update checks.
- Python library API, deterministic tests, local quality gates, release
  packaging, and user and maintainer documentation.

### Fixed

- Moved default starter configurations and run artifacts from the user
  `Documents` directory to the portable, space-free `project-root/results/`
  directory.
- Added repository-local Python, Ruff, mypy, pytest, API-documentation, and
  PyInstaller wrappers so `./build --ci` works without activating a virtual
  environment.
- Made the Git-hook installer portable to native macOS utilities.
- Constrained Pyparsing to the warning-free line supported by Matplotlib 3.9.
- Made API generation enumerate every source module explicitly so Linux and
  macOS editable installs produce identical documentation.

[Unreleased]: https://github.com/selby-botany/jost-finite-island-model/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/selby-botany/jost-finite-island-model/releases/tag/v1.0.0
