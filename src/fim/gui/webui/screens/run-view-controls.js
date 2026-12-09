"use strict";

/* The unified run view's always-present controls (unified-run-view
 * design §3.1.4, §3.7, §8 Phase E) -- Run simulation/Cancel/Open
 * output folder, plus File-menu-driven load/save/open-run actions, and
 * the shared
 * status banner/reason line, none of which depend on which of
 * `initial`/`running`/`completed` is currently showing. `run-view-
 * initial.js`/`run-view-running.js`/`run-view-completed.js` each only
 * toggle `cancelButton.disabled`/`openFolderButton.hidden` to match
 * their own state, rather than owning a second copy of either button.
 */

const runBanner = document.getElementById("run-banner");
const runReason = document.getElementById("run-reason");
const runButton = document.getElementById("run-button");
const cancelButton = document.getElementById("cancel-run-button");
const openFolderButton = document.getElementById("open-folder-button");
const editConfigurationButton = document.getElementById(
    "edit-configuration-button"
);
const runStudySelect = document.getElementById("run-study-select");
const runStudyNewRow = document.getElementById("run-study-new-row");
const runStudyNewNameInput = document.getElementById("run-study-new-name");
const runStudyNewCreateButton = document.getElementById("run-study-new-create-button");
const runStudyNewCancelButton = document.getElementById("run-study-new-cancel-button");
const runStudyNewExperimentSelect = document.getElementById("run-study-new-experiment");
const runStudyNewDescriptionInput = document.getElementById("run-study-new-description");
const runDetailsRow = document.getElementById("run-details-row");
const runNameInput = document.getElementById("run-name-input");
const runDescriptionInput = document.getElementById("run-description-input");

// Every Study `refreshRunStudySelectOptions` last listed, by id, so the
// select's tooltip can show the chosen Study's description.
let runStudiesById = new Map();
let renderedRunControlsTabId = null;

function runControlsState(tabId = window.fim.workspace.selectedId()) {
    const documentState = window.fim.workspace.get(tabId);
    if (!documentState) {
        return null;
    }
    if (!documentState.runControls) {
        documentState.runControls = {
            runName: "",
            runDescription: "",
            studySelection: "",
            newStudyName: "",
            newStudyDescription: "",
            newStudyExperimentId: "",
        };
    }
    return documentState.runControls;
}

function restoreRunControls() {
    const state = runControlsState();
    if (!state) {
        return;
    }
    runNameInput.value = state.runName;
    runDescriptionInput.value = state.runDescription;
    runStudySelect.value = state.studySelection;
    runStudyNewNameInput.value = state.newStudyName;
    runStudyNewDescriptionInput.value = state.newStudyDescription;
    renderedRunControlsTabId = window.fim.workspace.selectedId();
    window.fim.refreshRunButton();
    syncRunStudySelectTooltip();
    syncRunStudyNewRowVisibility();
    // Re-show (or clear) *this* document's own banner -- `showRunBanner`
    // below writes into the one shared `#run-banner` element regardless
    // of which document is selected, so switching away from a document
    // with a stale message and back to one with none left it showing
    // through `showRunBannerFor`'s stored text never being re-applied.
    showRunBanner(
        window.fim.workspace.get(window.fim.workspace.selectedId())
            ?.runBannerMessage || ""
    );
}

/** Reflect the selected document's validation and worker admission state. */
window.fim.refreshRunButton = function refreshRunButton() {
    const state = window.fim.workspace.get(
        window.fim.workspace.selectedId()
    );
    runButton.textContent =
        state?.runObjectState === "paused" ? "Resume run" : "Run simulation";
    const active = state?.jobState === "starting" || Boolean(
        state?.attachedJobId &&
        state.jobState !== "finished" &&
        state.jobState !== "terminal"
    );
    runButton.disabled = active || state?.validationResult?.ok === false;
};

// Job events and attachment changes notify the workspace, including events
// for background documents; always render only the selected document.
window.fim.workspace.onChange(window.fim.refreshRunButton);
window.fim.workspace.onSelectionChange(restoreRunControls);
restoreRunControls();

// Prevent duplicate requests from one document without blocking starts
// from other documents.
const runStartPending = new Set();

function showRunBanner(message) {
    if (!message) {
        runBanner.hidden = true;
        runBanner.textContent = "";
        return;
    }
    runBanner.hidden = false;
    runBanner.textContent = message;
}

/**
 * Show the run-card banner for one specific document, not necessarily
 * the selected one.
 *
 * `showRunBanner` above only ever writes the one shared `#run-banner`
 * element -- correct for a direct, synchronous response to whatever the
 * user just did on the document they are already looking at, but wrong
 * for an event that names a *different* document (a background tab's
 * own run finishing, cancelling, or erroring): writing straight into
 * the shared element regardless of which tab is selected painted that
 * event's own message onto whichever unrelated document happened to be
 * showing when it arrived, and left it there -- a real, reported defect.
 * This instead records the message on `tabId`'s own document state, so
 * `restoreRunControls` re-shows (or clears) the *right* document's own
 * banner on every later tab switch, and renders immediately only when
 * `tabId` is already the one selected.
 *
 * @param {string} tabId
 * @param {string} message empty clears the stored banner
 */
function showRunBannerFor(tabId, message) {
    const documentState = window.fim.workspace.get(tabId);
    if (documentState) {
        documentState.runBannerMessage = message || "";
    }
    if (tabId === window.fim.workspace.selectedId()) {
        showRunBanner(message);
    }
}
window.fim.showRunBannerFor = showRunBannerFor;

/**
 * Start a run after checking that its worker slot is available.
 *
 * Asks Python first (`Api.can_start_run`), before anything on screen
 * changes: entering the running state resets the live view, so a start
 * that Python then refused would wipe the view of the run still in
 * flight and leave nothing to watch or cancel it with. `Api.start_run`
 * and `Api.start_run_object` recheck admission atomically. `window.
 * __fimRunStartSettled` is false while a
 * start is being decided and true once it is, for tests (the
 * `__fimCancelRunSettled` pattern).
 *
 * @param {() => Promise<void>} start Begins the run; called only when
 *     Python says a run can start now.
 * @param {(message: string) => void} [showRefusal] Shows why not, where
 *     the request came from (default: the Run card's banner).
 * @param {{tabId: string, jobKind: string}|null} [startingDocument]
 *     The document whose start is waiting for admission.
 * @returns {Promise<void>}
 */
async function startRunExclusively(
    start,
    showRefusal = showRunBanner,
    startingDocument = null
) {
    const pendingKey = startingDocument?.tabId ?? "__legacy__";
    if (runStartPending.has(pendingKey)) {
        return;
    }
    const documentState = startingDocument
        ? window.fim.workspace.get(startingDocument.tabId)
        : null;
    if (
        documentState?.attachedJobId &&
        documentState.jobState !== "finished" &&
        documentState.jobState !== "terminal"
    ) {
        const message =
            "a run is in progress; wait for it to finish or cancel it first";
        documentState.startRefusal = message;
        window.fim.workspace.notifyChange();
        showRefusal(message);
        return;
    }
    runStartPending.add(pendingKey);
    if (
        startingDocument &&
        window.fim.workspace.get(startingDocument.tabId)
    ) {
        window.fim.workspace.settle(startingDocument.tabId, "runStart", false);
    } else {
        window.__fimRunStartSettled = false;
    }
    if (documentState) {
        documentState.jobKind = startingDocument.jobKind;
        documentState.jobState = "starting";
        documentState.startRefusal = null;
        window.fim.workspace.notifyChange();
    }
    try {
        const allowed = await window.pywebview.api.can_start_run();
        // `null` once the window is committed to closing: start nothing.
        if (!allowed) {
            return;
        }
        if (!allowed.ok) {
            clearPendingRunStart(startingDocument, documentState);
            if (documentState) {
                documentState.startRefusal = allowed.message;
                window.fim.workspace.notifyChange();
            }
            if (
                !startingDocument ||
                window.fim.workspace.selectedId() === startingDocument.tabId
            ) {
                showRefusal(allowed.message);
            }
            return;
        }
        await start();
    } finally {
        clearPendingRunStart(startingDocument, documentState);
        runStartPending.delete(pendingKey);
        if (
            startingDocument &&
            window.fim.workspace.get(startingDocument.tabId)
        ) {
            window.fim.workspace.settle(
                startingDocument.tabId,
                "runStart",
                true
            );
        } else {
            window.__fimRunStartSettled = true;
        }
    }
}

function clearPendingRunStart(startingDocument, documentState) {
    if (!startingDocument || !documentState) {
        return;
    }
    if (documentState.jobState === "starting") {
        documentState.jobKind = null;
        documentState.jobState = null;
        window.fim.workspace.notifyChange();
    }
    if (documentState.closeAfterStart) {
        documentState.closeAfterStart = false;
        window.fim.requestCloseDocument(startingDocument.tabId);
    }
}

/**
 * "Run simulation" -- works identically from any state (design §3.2.1:
 * a fresh click while `completed` is showing is itself one of the two
 * ways `completed → initial → running` happens, reusing the current
 * form values, no separate "New run" step needed), except while another
 * run or a sweep is in flight: then it only says so
 * (`startRunExclusively`).
 */
async function onRunClicked() {
    const tabId = window.fim.workspace.selectedId();
    const state = window.fim.workspace.get(tabId);
    if (
        state?.runObjectState === "paused" &&
        typeof window.fim.resumeRunObjectFromTab === "function"
    ) {
        await window.fim.resumeRunObjectFromTab(tabId);
        return;
    }
    await startRunExclusively(
        () => startConfiguredRun(tabId),
        (message) => showStartRefusal(tabId, message),
        {
            tabId,
            jobKind: window.fim.isSweepEnabled(tabId) ? "sweep" : "saved-run",
        }
    );
}

function showStartRefusal(tabId, message) {
    const state = window.fim.workspace.get(tabId);
    if (!state) {
        return;
    }
    const label = savedRunDisplayName({
        name: runControlsState(tabId)?.runName?.trim() ||
            state.runTitle?.state?.runName || state.label,
        configSummary: state.savedRunConfigSummary,
        objectId: state.label || "Configuration",
    });
    state.startRefusal = `${label}: ${message}`;
    window.fim.workspace.notifyChange();
    if (window.fim.workspace.selectedId() === tabId) {
        showRunBanner(state.startRefusal);
    }
    if (state.closeAfterStart) {
        state.closeAfterStart = false;
        window.fim.requestCloseDocument(tabId);
    }
}

/**
 * Start the document's configuration after admission.
 * @param {string} [tabId]
 * @returns {Promise<void>}
 */
async function startConfiguredRun(tabId = window.fim.workspace.selectedId()) {
    const controls = runControlsState(tabId);
    if (!controls) {
        return;
    }
    const selected = window.fim.workspace.selectedId() === tabId;
    if (selected) {
        controls.runName = runNameInput.value;
        controls.runDescription = runDescriptionInput.value;
        controls.studySelection = runStudySelect.value;
    }
    const studyId = controls.studySelection || null;
    const runName = controls.runName.trim();
    const runDescription = controls.runDescription.trim();
    // "New study…" selected but never actually created (or cancelled)
    // -- `Api.start_run` would otherwise reject this as an unknown
    // study id, a confusing failure mode for a botanist who simply
    // has not finished the inline row yet. Checked before `revalidate`
    // below so this reads as its own, more specific message rather
    // than piggybacking on the form's own field-level errors.
    if (studyId === "__new__") {
        if (selected) {
            showRunBanner("create or cancel the new study first");
            runStudyNewNameInput.focus();
        }
        return;
    }
    const result = await revalidate(tabId);
    if (!result.ok) {
        if (window.fim.workspace.selectedId() === tabId) {
            window.fim.focusInvalidField(result.field);
        }
        return;
    }
    // Configure's Sweep box: Run means Run, so with it on this same button
    // starts the sweep (`sweep.js`) into the same study choice.
    if (window.fim.isSweepEnabled(tabId)) {
        await window.fim.runConfiguredSweep(studyId || null, tabId);
        return;
    }
    // Configure starts a fresh object, so check unsaved settings as well as
    // the Saved runs action that starts the saved object itself.
    if (!await window.fim.confirmConfiguredCloneStart(tabId, collectFormValues(tabId))) {
        return;
    }
    // Design §3.1: "clicking 'Run simulation' anywhere in Configure
    // jumps to the Run destination" -- `fim.menu.runSimulation` (the
    // Configure footer's own button, and the native Run menu) already
    // gets this by navigating *before* clicking this same button, but a
    // valid submission through this handler is the one genuine
    // "starting a run" event regardless of which caller reached it, so
    // it belongs here too, not only in one caller's own wrapper. Real
    // usage never needed this explicitly before Home became this app's
    // own default landing screen (`run-button` physically lives inside
    // `screen-run`, unreachable by a real click while hidden), but a
    // scripted `.click()` can still reach it from elsewhere (`test/
    // gui/*.py`'s own trigger scripts), and this handler's own
    // trajectory/scatter canvases both size themselves from `client
    // Width`/`clientHeight` at draw time -- a canvas drawn while its
    // section is `hidden` (`display: none`, `clientWidth === 0`) sticks
    // at a stale, wrong size until something else happens to redraw it
    // later. Showing the real destination unconditionally, before any
    // of that drawing starts, is simpler and more robust than teaching
    // every canvas its own resize-recovery path; the graph stage's own
    // per-pane `ResizeObserver` wiring (`run-graph-stage.js`) is the
    // uniform backstop for any draw path that still lands on a hidden
    // section (an opened run's own `enterCompletedState` draws before
    // its own `showScreen`).
    if (window.fim.workspace.selectedId() === tabId) {
        window.fim.showScreen("screen-run");
    }
    const values = collectFormValues(tabId);
    // Enter `running` now, synchronously, before awaiting the bridge
    // call -- not after it resolves. `Api.start_run` starts the run
    // and returns as soon as the worker thread is launched, so for a
    // fast run the whole thing (including its own `onRunDone` push)
    // can land before this `await` ever continues; leaving whatever
    // `completed` was still showing on screen for that entire window
    // means a fresh run started from `completed` briefly (or, for a
    // fast enough run, never visibly) looks like nothing happened --
    // the prior run's own results just sit there. Clearing to
    // `running` first removes that stale view immediately, the same
    // "the state a click causes has to be visible before its own
    // bridge round-trip, not after" fix already needed for Cancel's
    // button-enable timing.
    if (window.fim.workspace.selectedId() === tabId) {
        showRunBanner("");
    }
    // `n_replicates` is a Settings-only default now (Configure's own
    // `<form>` never submits it), so `values` alone cannot say whether
    // this is a batch -- entering a provisional scalar-shaped `running`
    // state first (clearing any stale `completed` view immediately, the
    // same "visible before its own bridge round trip" reasoning as
    // Cancel's button-enable timing) and correcting it below from
    // `start_run`'s own real, validated answer (`started.isBatch`)
    // once it resolves -- the "batch or scalar" toggle design §4.1
    // already established server-side (`Api._start_batch_run`'s own
    // dispatch), reported back explicitly since this caller can no
    // longer compute it locally.
    window.fim.enterRunningState(false, tabId);
    // `run-study-select`'s own current value (Run/Study/Experiment
    // workflow-ergonomics design `20260917-claude-sonnet-5-run-study-
    // experiment-workflow-ergonomics.md`, `selby/restricted`, item 3)
    // -- read here, at the moment "Run" is actually clicked, not
    // wherever the click originated from; see that `<select>`'s own
    // comment in `index.html` for why this works regardless of which
    // screen was showing a moment ago. Empty string (its own "No
    // study" default option) becomes `null`, `Api.start_run`'s own
    // "attach nothing" case -- identical to a plain `fim run` with no
    // `--study` flag at the CLI layer.
    // The run's own optional name and description: shown in the Run
    // card's title while it runs, then stored with it once it finishes.
    window.fim.setRunCardTitle(
        { phase: "running", runName: runName || null },
        tabId
    );
    const documentState = window.fim.workspace.get(tabId);
    if (documentState) {
        documentState.jobKind = "saved-run";
        documentState.jobState = "starting";
        documentState.startRefusal = null;
        window.fim.workspace.notifyChange();
    }
    const started = await window.fim.jobs.startWithMemoryConfirmation(
        "start_run",
        [values, studyId, runName, runDescription]
    );
    if (!started.ok) {
        // Rare (an output-directory collision retry timing out, or a
        // validation edge case `revalidate` above did not catch) --
        // revert to `initial` so the form stays editable and the
        // error is visible, matching the pre-Phase-E behavior of
        // never leaving the input screen on a failed start.
        if (window.fim.workspace.selectedId() === tabId) {
            window.fim.enterInitialState();
        }
        if (documentState) {
            documentState.jobKind = null;
            documentState.jobState = null;
            window.fim.workspace.notifyChange();
        }
        showStartRefusal(tabId, started.message);
        return;
    }
    // Started (or reused): the name belonged to this run, not the next.
    const currentControls = runControlsState(tabId);
    if (currentControls) {
        currentControls.runName = "";
        currentControls.runDescription = "";
    }
    if (window.fim.workspace.selectedId() === tabId) {
        runNameInput.value = "";
        runDescriptionInput.value = "";
    }
    // The configuration now belongs to a run, so it is nothing left to save.
    window.fim.markFormClean(tabId);
    if (started.reused) {
        if (documentState) {
            documentState.jobKind = null;
            documentState.jobState = null;
        }
        // Already computed: nothing was started. Show the existing run the
        // way Home opens it, and say so.
        if (window.fim.workspace.selectedId() === tabId) {
            window.fim.enterInitialState();
        }
        await window.fim.openComputedRun(
            started.directory,
            Boolean(started.isBatch),
            tabId,
            started.resourceKey
        );
        if (window.fim.workspace.selectedId() === tabId) {
            showRunBanner(
                "This configuration was already computed, so nothing was run. " +
                    "Showing the existing result."
            );
        }
        if (documentState?.closeAfterStart) {
            documentState.closeAfterStart = false;
            window.fim.requestCloseDocument(tabId);
        }
        return;
    }
    if (documentState && started.jobId) {
        if (
            documentState.jobState !== "finished" &&
            documentState.jobState !== "terminal"
        ) {
            documentState.jobState = "running";
            window.fim.workspace.attachJob(
                tabId,
                started.jobId,
                started.priority
            );
        }
    }
    if (documentState && started.objectId) {
        const alreadyFinished =
            documentState.jobState === "finished" ||
            documentState.jobState === "terminal";
        if (!alreadyFinished) {
            documentState.kind = "saved-run";
        }
        documentState.runObjectId = started.objectId;
        documentState.runObjectState = alreadyFinished ? "finished" : "running";
        if (started.resourceKey) {
            window.fim.workspace.setResourceKey(tabId, started.resourceKey);
        }
        window.fim.activateRunObjectForDocument(tabId, started.objectId);
    }
    if (documentState?.closeAfterStart) {
        documentState.closeAfterStart = false;
        window.fim.requestCloseDocument(tabId);
    }
    // Only the run-kind-dependent panels, not the whole running state:
    // the run has been going since `start_run` executed server-side, so
    // its first progress pushes can already have landed while this same
    // call was still being awaited. Re-entering the full state here
    // would throw those away -- see `applyRunKind`'s own comment
    // (`run-view-running.js`) for the list, and for the intermittent CI
    // failure that surfaced it.
    if (window.fim.workspace.selectedId() !== tabId) {
        return;
    }
    window.fim.applyRunKind(Boolean(started.isBatch));
    // The live trajectory panel's own predicted-equilibrium reference
    // line (design §6.2) -- `started.equilibrium` is `undefined` for a
    // batch (`_start_batch_run` sends no such field at all) and `null`
    // for a scalar run whose `N`/`m`/`mu` are not all plain scalars;
    // `setLiveEquilibriumReference` treats both the same as "nothing to
    // overlay," matching `renderTrajectory`'s own "nothing to show,
    // don't draw anything" discipline.
    window.fim.setLiveEquilibriumReference(started.equilibrium, tabId);
    // The live trajectory panel's own identity-recovery curve overlay
    // (design §6.2) -- same reasoning and the same `undefined`-for-a-
    // batch/`null`-for-a-non-scalar-configuration shape as `started.
    // equilibrium` immediately above.
    window.fim.setLiveIdentityRecoveryReference(started.identityRecovery, tabId);
    window.fim.setLiveClosedForm(started.closedForm, tabId);
    window.fim.setLiveConvergence(started.convergence, tabId);
}

async function onLoadYamlClicked() {
    const tabId = window.fim.workspace.selectedId();
    const documentState =
        tabId === null ? null : window.fim.workspace.get(tabId);
    const result = await window.pywebview.api.load_yaml();
    if (window.fim.workspace.get(tabId) !== documentState) {
        showRunBanner("The document was closed before the configuration loaded.");
        return;
    }
    if (!result.ok) {
        if (result.message && window.fim.workspace.selectedId() === tabId) {
            showRunBanner(result.message);
        }
        return;
    }
    const selected = window.fim.workspace.selectedId() === tabId;
    if (selected) {
        showRunBanner("");
    }
    applyFormValues(result.values, { tabId, render: selected });
    // The file's run settings apply to this run only
    // (`run-settings-notice.js`).
    window.fim.applyLoadedRunSettings(result, tabId);
    if (selected) {
        await revalidate(tabId);
    }
}

async function onSaveYamlClicked() {
    const tabId = window.fim.workspace.selectedId();
    const values = collectFormValues(tabId);
    const result = await window.pywebview.api.save_yaml(values);
    if (!result.ok) {
        if (result.message && window.fim.workspace.selectedId() === tabId) {
            showRunBanner(result.message);
        }
        return;
    }
    if (window.fim.workspace.selectedId() === tabId) {
        showRunBanner("");
        runReason.textContent = `Saved to ${result.path}`;
    }
    window.fim.markFormClean(tabId);
}

window.fim.openConfiguration = async function openConfiguration() {
    await onLoadYamlClicked();
};

window.fim.saveConfiguration = async function saveConfiguration() {
    await onSaveYamlClicked();
};

/**
 * Open the configuration file given at launch, if there is one: a file
 * dropped onto the executable or opened with it (`fim.launcher`), or
 * `fim-gui CONFIG`. Called once, by `initializeRunView`, after the
 * first screen is ready. Opens it in a new document on Configure, the
 * same way an example loads (`applyLoadedExample`), but without an
 * example's name, description, or preset title. A file that failed to
 * load was already reported in the startup warning banner.
 */
window.fim.openStartupConfiguration = async function openStartupConfiguration() {
    const result = await window.pywebview.api.take_startup_configuration();
    if (!result.ok) {
        return;
    }
    if (window.fim.workspace.documentTabsEnabled()) {
        window.fim.workspace.createDocument({
            kind: "draft",
            label: result.label || "Untitled",
        });
    }
    applyFormValues(result.values);
    // The file's run settings apply to this run only
    // (`run-settings-notice.js`); set before revalidating.
    window.fim.applyLoadedRunSettings(result);
    if (document.getElementById("screen-configure").hidden) {
        await window.fim.showConfigureScreen();
    } else {
        await revalidate();
    }
    if (window.fim.getRunViewState() === "initial") {
        window.fim.renderInitialPreview();
    }
};

async function onCancelClicked() {
    cancelButton.disabled = true;
    // `window.__fimCancelRunSettled`, not only `cancelButton.disabled`
    // (which flips synchronously, before this bridge call's own promise
    // ever resolves): a test that tears its window down the instant a
    // DOM-visible effect appears can destroy the window while `cancel_
    // run()`'s own return value is still in flight back to pywebview's
    // own JS bridge, throwing on that now-orphaned delivery thread and
    // hanging the whole interpreter at shutdown -- confirmed live,
    // `screens/run-view-running.js`'s own module docstring has the
    // full history.
    window.__fimCancelRunSettled = false;
    const tabId = window.fim.workspace.selectedId();
    const documentState = window.fim.workspace.get(tabId);
    await window.pywebview.api.cancel_run(documentState?.attachedJobId ?? null);
    window.__fimCancelRunSettled = true;
}

async function onOpenFolderClicked() {
    const outputDirectory = window.fim.getCompletedOutputDirectory();
    if (outputDirectory === null) {
        return;
    }
    // `window.__fimOpenFolderSettled` -- the same settle-flag fix, and
    // the same reason, as `onCancelClicked` above: a fire-and-forget
    // bridge call left in flight when a test's window is destroyed can
    // hang interpreter shutdown, and this button has no DOM-visible
    // effect at all to (mis-)use as a settle signal.
    window.__fimOpenFolderSettled = false;
    await window.pywebview.api.open_output_folder(outputDirectory);
    window.__fimOpenFolderSettled = true;
}

// Bumped by every `refreshRunStudySelectOptions` call, at its own
// start -- lets a call whose own fetch resolves *after* a later call
// already started (both in flight at once: launch's own `wireRunView
// Controls` call, still pending, and a near-immediate `showConfigure
// Screen` visit) recognize it is now stale and skip mutating the
// select at all, rather than clobbering whatever the newer call (or a
// selection made in between) already wrote. A real, reproduced race,
// not a hypothetical one -- confirmed live, driving Configure this
// same way a fraction of a second after launch.
let runStudyRefreshToken = 0;
let runStudyNewExperimentRefreshToken = 0;

/**
 * Repopulate `run-study-select` from `Api.list_studies()` -- called once
 * at launch (`wireRunViewControls`, below) and again every time
 * Configure is shown (`screens/nav-rail.js`'s own `showConfigureScreen`)
 * so a Study created since app launch appears with no restart needed,
 * the same "never trust a stale fetch across visits" precedent `screens/
 * open-run.js`'s own `refreshHomeExampleOptions` already established.
 * Preserves each document's selected Study, rather than silently resetting
 * to "Default study" underneath a choice the botanist already made.
 */
async function refreshRunStudySelectOptions() {
    const token = ++runStudyRefreshToken;
    const studies = await window.pywebview.api.list_studies();
    if (token !== runStudyRefreshToken) {
        return;
    }
    runStudySelect.replaceChildren();
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "Default study";
    runStudySelect.appendChild(placeholder);
    // Re-added on every rebuild -- `replaceChildren()` just above wipes
    // `index.html`'s own static copy along with every real Study option.
    const newStudyOption = document.createElement("option");
    newStudyOption.value = "__new__";
    newStudyOption.textContent = "New study…";
    runStudySelect.appendChild(newStudyOption);
    // A read-only example Study cannot take a new run (read-only examples
    // design §3), and neither can a closed Study, so neither is offered.
    const editable = studies.filter((study) => !study.readOnly && !study.closed);
    for (const study of editable.filter((study) => study.studyId !== "study-default")) {
        const option = document.createElement("option");
        option.value = study.studyId;
        option.textContent = study.name;
        option.title = study.description ?? "";
        runStudySelect.appendChild(option);
    }
    runStudiesById = new Map(editable.map((study) => [study.studyId, study]));
    const controls = runControlsState();
    if (controls) {
        if (
            controls.studySelection === "study-default" ||
            (controls.studySelection &&
                controls.studySelection !== "__new__" &&
                !editable.some(
                    (study) => study.studyId === controls.studySelection
                ))
        ) {
            controls.studySelection = "";
        }
        runStudySelect.value = controls.studySelection;
    }
    syncRunStudySelectTooltip();
    // A refresh mid-creation (rare -- Configure is only re-shown by
    // navigating to it, which the inline row itself never triggers) is
    // still handled correctly rather than left showing a stale row: the
    // preservation check above never matches `"__new__"` (no real Study
    // ever has that id), so the select falls back to its own first
    // option ("Default study") on any refresh that does not restore it.
    syncRunStudyNewRowVisibility();
}

window.fim.refreshRunStudySelectOptions = refreshRunStudySelectOptions;

/**
 * The selected Study, or `null` for the implicit default destination
 * (or "New study…" not yet created) -- the Run card's title
 * (`screens/run-title.js`) names that Study's Experiment.
 * @returns {string|null}
 */
window.fim.getSelectedRunStudyId = function getSelectedRunStudyId(tabId) {
    const selectedId = tabId ?? window.fim.workspace.selectedId();
    const controls = runControlsState(selectedId);
    if (
        controls &&
        selectedId === window.fim.workspace.selectedId() &&
        renderedRunControlsTabId === selectedId
    ) {
        controls.studySelection = runStudySelect.value;
    }
    const value = controls?.studySelection ?? "";
    return value && value !== "__new__" ? value : null;
};

window.fim.setRunDetails = function setRunDetails(name, description) {
    const controls = runControlsState();
    if (!controls) {
        return;
    }
    controls.runName = name || "";
    controls.runDescription = description || "";
    runNameInput.value = controls.runName;
    runDescriptionInput.value = controls.runDescription;
};

/** Give `run-study-select` the chosen Study's description as its tooltip. */
function syncRunStudySelectTooltip() {
    const study = runStudiesById.get(runStudySelect.value || "study-default");
    runStudySelect.title = study
        ? window.fim.detailsTooltipText({ kind: "study", ...study })
        : "New runs are saved in the Default study";
}

/**
 * Hide the run name/description while Configure's Sweep box is on: a
 * sweep names each point's run after its Study instead.
 */
function syncRunDetailsRowVisibility() {
    const sweepBox = document.getElementById("configure-sweep-checkbox");
    runDetailsRow.hidden = sweepBox !== null && sweepBox.checked;
}

/** Show/hide `run-study-new-row` to match `run-study-select`'s own current value. */
function syncRunStudyNewRowVisibility() {
    runStudyNewRow.hidden = runStudySelect.value !== "__new__";
    if (!runStudyNewRow.hidden) {
        populateRunStudyNewExperiments();
    }
}

/**
 * Fill the new-study row's experiment choice: no experiment, or one that
 * exists. A study is placed in an experiment when it is created.
 */
async function populateRunStudyNewExperiments() {
    const tabId = window.fim.workspace.selectedId();
    const token = ++runStudyNewExperimentRefreshToken;
    const experiments = await window.pywebview.api.list_experiments();
    if (
        token !== runStudyNewExperimentRefreshToken ||
        window.fim.workspace.selectedId() !== tabId ||
        runStudyNewRow.hidden
    ) {
        return;
    }
    const controls = runControlsState(tabId);
    if (!controls) {
        return;
    }
    runStudyNewExperimentSelect.replaceChildren();
    const none = document.createElement("option");
    none.value = "";
    none.textContent = "No experiment";
    runStudyNewExperimentSelect.appendChild(none);
    for (const experiment of experiments) {
        const option = document.createElement("option");
        option.value = experiment.experimentId;
        option.textContent = experiment.name;
        runStudyNewExperimentSelect.appendChild(option);
    }
    if (
        experiments.some(
            (experiment) =>
                experiment.experimentId === controls.newStudyExperimentId
        )
    ) {
        runStudyNewExperimentSelect.value = controls.newStudyExperimentId;
    } else {
        controls.newStudyExperimentId = "";
    }
}

runStudySelect.addEventListener("change", () => {
    const controls = runControlsState();
    if (controls) {
        controls.studySelection = runStudySelect.value;
    }
    syncRunStudyNewRowVisibility();
    syncRunStudySelectTooltip();
    // The title names the chosen Study's Experiment until a run finishes.
    if (window.fim.getRunViewState() !== "completed") {
        window.fim.refreshRunCardTitle();
    }
    if (!runStudyNewRow.hidden) {
        runStudyNewNameInput.focus();
    }
});

/**
 * Create the Study named in `run-study-new-row`'s own input, then select
 * it -- the inline counterpart to `open-run.js`'s own `createGroup`,
 * scoped to Configure's own footer rather than a Home card (§1 Option B).
 */
async function onRunStudyNewCreateClicked() {
    const tabId = window.fim.workspace.selectedId();
    const controls = runControlsState(tabId);
    const name = runStudyNewNameInput.value.trim();
    if (!name) {
        showRunBanner("a study needs a name");
        return;
    }
    if (controls) {
        controls.newStudyName = name;
        controls.newStudyDescription = runStudyNewDescriptionInput.value.trim();
        controls.newStudyExperimentId = runStudyNewExperimentSelect.value;
    }
    const result = await window.pywebview.api.create_study(
        name,
        controls?.newStudyDescription ?? "",
        controls?.newStudyExperimentId || null
    );
    if (!result.ok) {
        if (window.fim.workspace.selectedId() === tabId) {
            showRunBanner(result.message);
        }
        return;
    }
    if (controls) {
        controls.newStudyName = "";
        controls.newStudyDescription = "";
        controls.newStudyExperimentId = "";
        controls.studySelection = result.studyId;
    }
    if (window.fim.workspace.selectedId() === tabId) {
        showRunBanner("");
        runStudyNewNameInput.value = "";
        runStudyNewDescriptionInput.value = "";
    }
    await refreshRunStudySelectOptions();
    // Not covered by `refreshRunStudySelectOptions`'s own previous-value
    // preservation (that logic matches `"__new__"` against nothing,
    // §"refreshRunStudySelectOptions" above) -- the freshly created
    // study's own id is only known here, after this call resolves.
    if (window.fim.workspace.selectedId() === tabId) {
        runStudySelect.value = result.studyId;
        syncRunStudyNewRowVisibility();
    }
}

function onRunStudyNewCancelClicked() {
    const controls = runControlsState();
    if (controls) {
        controls.newStudyName = "";
        controls.newStudyDescription = "";
        controls.newStudyExperimentId = "";
        controls.studySelection = "";
    }
    runStudyNewNameInput.value = "";
    runStudyNewDescriptionInput.value = "";
    runStudySelect.value = "";
    syncRunStudyNewRowVisibility();
}

runStudyNewCreateButton.addEventListener("click", onRunStudyNewCreateClicked);
runStudyNewCancelButton.addEventListener("click", onRunStudyNewCancelClicked);

/**
 * Pre-select "New study…" and reveal its own inline row -- the Explore
 * handoff's own soft nudge (§2's "New study…" default rather than "No
 * study," `20260918-claude-sonnet-5-explore-to-study-run-handoff-
 * design.md`, `selby/restricted`, §5/§8), exposed so `explore.js` can
 * reach it after navigating to Configure without reaching into this
 * file's own private `<select>` reference directly.
 */
window.fim.preselectNewStudy = function preselectNewStudy() {
    const controls = runControlsState();
    if (controls) {
        controls.studySelection = "__new__";
    }
    runStudySelect.value = "__new__";
    syncRunStudyNewRowVisibility();
    runStudyNewNameInput.focus();
};

/**
 * Hard-select an existing Study on `run-study-select` -- the Home
 * tree's own "Create run…" button (`open-run.js`, `20260918-claude-
 * sonnet-5-home-tree-reorg-design.md`, `selby/restricted`, §4), reached
 * after a botanist has already explicitly chosen this Study by
 * clicking its own row, unlike `preselectNewStudy`'s own soft nudge.
 * Still fully changeable afterward on Configure itself -- this only
 * sets the initial value, exactly like any other selection.
 * @param {string} studyId
 */
window.fim.selectStudyForNewRun = function selectStudyForNewRun(studyId) {
    const value = studyId === "study-default" ? "" : studyId;
    const controls = runControlsState();
    if (controls) {
        controls.studySelection = value;
    }
    runStudySelect.value = value;
    syncRunStudyNewRowVisibility();
    syncRunStudySelectTooltip();
};

function wireRunViewControls() {
    runButton.addEventListener("click", onRunClicked);
    // The Run menu has no disabled state, so it calls the handler itself
    // rather than clicking a button that is disabled while a run is
    // active; the handler then explains why nothing starts.
    window.fim.runSimulation = onRunClicked;
    cancelButton.addEventListener("click", onCancelClicked);
    openFolderButton.addEventListener("click", onOpenFolderClicked);
    editConfigurationButton.addEventListener("click", () => {
        window.fim.showConfigureScreen();
    });
    const sweepBox = document.getElementById("configure-sweep-checkbox");
    if (sweepBox !== null) {
        sweepBox.addEventListener("change", syncRunDetailsRowVisibility);
    }
    runNameInput.addEventListener("input", () => {
        const controls = runControlsState();
        if (controls) {
            controls.runName = runNameInput.value;
        }
    });
    runDescriptionInput.addEventListener("input", () => {
        const controls = runControlsState();
        if (controls) {
            controls.runDescription = runDescriptionInput.value;
        }
    });
    runStudyNewNameInput.addEventListener("input", () => {
        const controls = runControlsState();
        if (controls) {
            controls.newStudyName = runStudyNewNameInput.value;
        }
    });
    runStudyNewDescriptionInput.addEventListener("input", () => {
        const controls = runControlsState();
        if (controls) {
            controls.newStudyDescription = runStudyNewDescriptionInput.value;
        }
    });
    runStudyNewExperimentSelect.addEventListener("change", () => {
        const controls = runControlsState();
        if (controls) {
            controls.newStudyExperimentId = runStudyNewExperimentSelect.value;
        }
    });
    syncRunDetailsRowVisibility();
    refreshRunStudySelectOptions();
}

// A Study renamed or redescribed elsewhere shows in the select at once.
window.addEventListener("fim:details-saved", (event) => {
    if (event.detail && event.detail.kind === "study") {
        refreshRunStudySelectOptions();
    }
});

window.fim.showRunBanner = showRunBanner;
window.fim.startRunExclusively = startRunExclusively;

whenApiReady(wireRunViewControls);

/**
 * Report a reproducibility annotation for an open job's document
 * (`Api._check_reproducibility`).
 * The simulator guarantees bit-for-bit reproducibility, so a difference is
 * a warning, not a detail.
 * @param {string} jobId
 * @param {{identical: boolean, oldVersion: string, newVersion: string,
 *     differences: Array<{label: string, old: *, new: *}>}} comparison
 */
window.fim.onJobAnnotation = function onJobAnnotation(jobId, comparison) {
    if (window.fim.jobs.isDocumentClosed(jobId)) {
        return;
    }
    if (comparison.identical) {
        showRunBanner(
            `Recomputed with version ${comparison.newVersion}: the earlier result ` +
                `from version ${comparison.oldVersion} matches it bit for bit, so it ` +
                "was replaced."
        );
        return;
    }
    const changed = comparison.differences
        .map((item) => `${item.label}: ${item.old} → ${item.new}`)
        .slice(0, REPRODUCIBILITY_DIFFERENCE_LIMIT)
        .join("; ");
    showRunBanner(
        `Reproducibility warning: version ${comparison.oldVersion} computed this ` +
            `configuration differently (${changed}). Both runs are kept.`
    );
};
