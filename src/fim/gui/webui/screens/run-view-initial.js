"use strict";

/* The unified run view's `initial` state (unified-run-view design
 * §3.2.1, §3.2.2, §8 Phase E/F) -- renders the p_0 scatter, axis
 * labels, six statistics, and a generation-0 progress bar as soon as
 * the form has valid values (Phase F: `Api.get_initial_state_panels`),
 * so the canvas is never blank at startup or after a reset.
 */

// Declared here, not in `run-view-running.js`/`run-view-completed.js`
// (both of which need most of these too): every classic script on this
// page shares one global scope, so a `const` declared in one file is
// visible by bare name in every other -- declaring it twice would be a
// `SyntaxError`, not a shadow (`test_webui_global_scope.py`'s own
// module docstring). `run-view-initial.js` loads first among the three
// state files, so it is the natural, single owner.
const runCanvas = document.getElementById("run-canvas");
const runProgress = document.getElementById("run-progress");
const runCompleted = document.getElementById("run-completed");
const batchResultsTable = document.getElementById("batch-results-table");
const runResultsTable = document.getElementById("run-results-table");
const scrubberControls = document.getElementById("scrubber-controls");
const runDemePairSelector = document.getElementById("run-deme-pair-selector");
const runXDeme = document.getElementById("run-x-deme");
const runYDeme = document.getElementById("run-y-deme");
const runDemePairSelfNote = document.getElementById("run-deme-pair-self-note");

// The progress bar / label elements (declared in run-view-running.js
// but needed here too -- run-view-initial.js loads before run-view-
// running.js, so these declarations must live here). Run-view-running.js
// reads these by bare name without re-declaring them.
const progressBar = document.getElementById("progress-generation");
const progressLabel = document.getElementById("progress-generation-label");

// The p_0 statistics panel: a `<div>` inside `run-completed` whose
// six `[data-stat]` children are the same meter slots the completed
// state uses, reused here to show gen-0 statistics without duplicating
// the meter markup.
const initialStats = document.getElementById("initial-stats");

const alleleCompositionCard = document.getElementById("allele-composition-card");
const alleleCompositionTitle = document.getElementById("allele-composition-title");
const alleleCompositionCanvas = document.getElementById("allele-composition-canvas");
const alleleCompositionLegend = document.getElementById("allele-composition-legend");
const alleleCompositionNote = document.getElementById("allele-composition-note");
const frequencySpectrumCard = document.getElementById("frequency-spectrum-card");
const frequencySpectrumTitle = document.getElementById("frequency-spectrum-title");
const frequencySpectrumCanvas = document.getElementById("frequency-spectrum-canvas");
const frequencySpectrumNote = document.getElementById("frequency-spectrum-note");
const ibdCard = document.getElementById("ibd-card");
const ibdTitle = document.getElementById("ibd-title");
const ibdCanvas = document.getElementById("ibd-canvas");
const ibdNote = document.getElementById("ibd-note");

function clearRunCanvas() {
    window.fim.clearScatterPanel();
    runCanvas.getContext("2d").clearRect(0, 0, runCanvas.width, runCanvas.height);
}

/**
 * Draw the per-deme stacked allele-composition barplot
 * (`fim.gui.literature_visuals.allele_composition_payload`'s own
 * docstring has the full "why a dense 1-based legend, not the raw
 * internal allele id" account -- `payload.alleles`/`payload.demes`
 * already carry that remapped, display-ready shape, so this function
 * only draws what it is given.
 */
function drawAlleleComposition(canvas, payload) {
    const context = canvas.getContext("2d");
    canvas.width = canvas.clientWidth || canvas.width;
    canvas.height = canvas.clientHeight || canvas.height;
    const width = canvas.width;
    const height = canvas.height;
    context.clearRect(0, 0, width, height);
    if (!payload || !payload.demes || payload.demes.length === 0) {
        return;
    }
    const colors = Object.fromEntries(
        (payload.alleles || []).map((allele) => [allele.key, allele.color])
    );
    const margin = ALLELE_COMPOSITION_PLOT_MARGIN;
    const plotLeft = margin.left;
    const plotRight = width - margin.right;
    const plotTop = margin.top;
    const plotBottom = height - margin.bottom;
    const barGap = ALLELE_COMPOSITION_BAR_GAP;
    const barWidth =
        (plotRight - plotLeft - barGap * (payload.demes.length - 1)) /
        payload.demes.length;
    const style = getComputedStyle(document.documentElement);
    const borderColor = style.getPropertyValue("--fim-border").trim();
    const mutedColor = style.getPropertyValue("--fim-muted").trim();

    context.strokeStyle = borderColor;
    context.strokeRect(plotLeft, plotTop, plotRight - plotLeft, plotBottom - plotTop);
    // The y axis is a proportion scale, `[0, 1]` by construction --
    // the same fifths tick spacing every other probability-scale axis
    // here uses; the x axis is categorical (one bar per deme), so its
    // marks sit beneath each bar's own center, labels already drawn
    // below them.
    context.fillStyle = mutedColor;
    drawAxisTickMarks(
        context,
        "y",
        plotLeft,
        plotBottom,
        (value) => plotBottom - value * (plotBottom - plotTop),
        PROBABILITY_TICK_VALUES,
        AXIS_TICK_FONT_SIZE,
        (value) => value.toFixed(PROBABILITY_TICK_DECIMALS)
    );
    drawAxisTickMarks(
        context,
        "x",
        plotLeft,
        plotBottom,
        (index) => plotLeft + index * (barWidth + barGap) + barWidth / 2,
        payload.demes.map((_, index) => index),
        AXIS_TICK_FONT_SIZE,
        null
    );
    context.font = FONT_AXIS_SMALL;
    context.textAlign = "center";
    context.textBaseline = "top";
    for (const [index, deme] of payload.demes.entries()) {
        const left = plotLeft + index * (barWidth + barGap);
        let top = plotBottom;
        for (const segment of deme.segments) {
            const segmentHeight = segment.value * (plotBottom - plotTop);
            top -= segmentHeight;
            context.fillStyle = colors[segment.key] || colors.other || ALLELE_FALLBACK_COLOR;
            context.fillRect(left, top, barWidth, segmentHeight);
        }
        context.fillStyle = mutedColor;
        context.fillText(String(deme.deme), left + barWidth / 2, plotBottom + AXIS_LABEL_DROP);
    }
}

function drawFrequencySpectrum(canvas, payload) {
    const context = canvas.getContext("2d");
    canvas.width = canvas.clientWidth || canvas.width;
    canvas.height = canvas.clientHeight || canvas.height;
    const width = canvas.width;
    const height = canvas.height;
    context.clearRect(0, 0, width, height);
    const bins = payload ? payload.bins || [] : [];
    if (bins.length === 0) {
        return;
    }
    const margin = FREQUENCY_SPECTRUM_PLOT_MARGIN;
    const plotLeft = margin.left;
    const plotRight = width - margin.right;
    const plotTop = margin.top;
    const plotBottom = height - margin.bottom;
    const overlay = payload.betaOverlay || [];
    const maxCount = Math.max(
        1,
        ...bins.map((bin) => bin.count),
        ...overlay.map((point) => point.expectedCount)
    );
    const style = getComputedStyle(document.documentElement);
    const borderColor = style.getPropertyValue("--fim-border").trim();
    const accentColor = style.getPropertyValue("--fim-accent").trim();
    const mutedColor = style.getPropertyValue("--fim-muted").trim();

    context.strokeStyle = borderColor;
    context.strokeRect(plotLeft, plotTop, plotRight - plotLeft, plotBottom - plotTop);
    // Axis ticks: the x axis is a frequency scale, `[0, 1]` by
    // construction -- the same fifths every probability-scale axis here
    // uses; the y axis is a bar count, so it ticks at nicely-rounded
    // whole numbers fit to the actual maximum (`niceAxisTicks`), the
    // endpoints already read off the frame itself.
    context.fillStyle = mutedColor;
    drawAxisTickMarks(
        context,
        "x",
        plotLeft,
        plotBottom,
        (value) => plotLeft + value * (plotRight - plotLeft),
        PROBABILITY_TICK_VALUES,
        AXIS_TICK_FONT_SIZE,
        (value) => value.toFixed(PROBABILITY_TICK_DECIMALS)
    );
    drawAxisTickMarks(
        context,
        "y",
        plotLeft,
        plotBottom,
        (value) => plotBottom - (value / maxCount) * (plotBottom - plotTop),
        niceAxisTicks(0, maxCount, SPECTRUM_COUNT_TICK_TARGET).filter(
            (value) => Number.isInteger(value) && value > 0 && value < maxCount
        ),
        AXIS_TICK_FONT_SIZE,
        (value) => String(value)
    );
    context.fillStyle = accentColor;
    bins.forEach((bin, index) => {
        const left = plotLeft + (index / bins.length) * (plotRight - plotLeft);
        const right = plotLeft + ((index + 1) / bins.length) * (plotRight - plotLeft);
        const barHeight = (bin.count / maxCount) * (plotBottom - plotTop);
        context.fillRect(
            left + SPECTRUM_BAR_INSET,
            plotBottom - barHeight,
            right - left - 2 * SPECTRUM_BAR_INSET,
            barHeight
        );
    });
    if (overlay.length > 0) {
        context.strokeStyle = SUPPLEMENTAL_MODEL_COLOR;
        context.lineWidth = CURVE_LINE_WIDTH;
        context.beginPath();
        overlay.forEach((point, index) => {
            const x = plotLeft + point.x * (plotRight - plotLeft);
            const y =
                plotBottom -
                (point.expectedCount / maxCount) * (plotBottom - plotTop);
            if (index === 0) {
                context.moveTo(x, y);
            } else {
                context.lineTo(x, y);
            }
        });
        context.stroke();
    }
    context.fillStyle = mutedColor;
    context.font = FONT_AXIS_SMALL;
    context.textAlign = "center";
    context.fillText("0", plotLeft, plotBottom + AXIS_LABEL_DROP);
    context.fillText("1", plotRight, plotBottom + AXIS_LABEL_DROP);
}

function drawIbdCurve(canvas, payload) {
    const context = canvas.getContext("2d");
    canvas.width = canvas.clientWidth || canvas.width;
    canvas.height = canvas.clientHeight || canvas.height;
    const width = canvas.width;
    const height = canvas.height;
    context.clearRect(0, 0, width, height);
    const points = payload ? payload.points || [] : [];
    if (points.length === 0) {
        return;
    }
    const plotLeft = IBD_PLOT_MARGIN.left;
    const plotRight = width - IBD_PLOT_MARGIN.right;
    const plotTop = IBD_PLOT_MARGIN.top;
    const plotBottom = height - IBD_PLOT_MARGIN.bottom;
    const maxDistance = Math.max(...points.map((point) => point.distance));
    const maxIdentity = Math.max(1, ...points.map((point) => point.meanIdentity));
    const style = getComputedStyle(document.documentElement);
    const borderColor = style.getPropertyValue("--fim-border").trim();
    const accentColor = style.getPropertyValue("--fim-accent").trim();
    const mutedColor = style.getPropertyValue("--fim-muted").trim();

    function xToPixel(distance) {
        return plotLeft + (distance / maxDistance) * (plotRight - plotLeft);
    }
    function yToPixel(value) {
        return plotBottom - (value / maxIdentity) * (plotBottom - plotTop);
    }

    context.strokeStyle = borderColor;
    context.strokeRect(plotLeft, plotTop, plotRight - plotLeft, plotBottom - plotTop);
    if (payload.fit && payload.fit.points) {
        context.strokeStyle = SUPPLEMENTAL_MODEL_COLOR;
        context.setLineDash(DASH_MODEL_CURVE);
        context.beginPath();
        payload.fit.points.forEach((point, index) => {
            const x = xToPixel(point.distance);
            const y = yToPixel(point.meanIdentity);
            if (index === 0) {
                context.moveTo(x, y);
            } else {
                context.lineTo(x, y);
            }
        });
        context.stroke();
        context.setLineDash([]);
    }
    context.fillStyle = accentColor;
    for (const point of points) {
        context.beginPath();
        context.arc(
            xToPixel(point.distance),
            yToPixel(point.meanIdentity),
            IBD_POINT_RADIUS,
            0,
            TAU
        );
        context.fill();
    }
    context.fillStyle = mutedColor;
    context.font = FONT_AXIS_SMALL;
    context.textAlign = "center";
    context.fillText(
        "migration-graph distance",
        (plotLeft + plotRight) / 2,
        height - IBD_TITLE_RISE
    );
}

/**
 * Render the three literature-derived supplemental graphs.
 *
 * Does not draw them: fills in each pane's title, legend, and note,
 * tells the graph stage which of them now have data, and registers how
 * to repaint each one. The stage draws whichever is showing, because a
 * hidden pane has no layout box to size a canvas against.
 *
 * @param {{alleleComposition: object, frequencySpectrum: object, isolationByDistance: object|null}|undefined} visuals
 */
function renderSupplementalPanels(visuals) {
    const hasComposition = Boolean(visuals && visuals.alleleComposition);
    const hasSpectrum = Boolean(visuals && visuals.frequencySpectrum);
    if (hasComposition) {
        alleleCompositionTitle.textContent = visuals.alleleComposition.title;
        alleleCompositionNote.replaceChildren(scientificText(visuals.alleleComposition.note));
        alleleCompositionLegend.replaceChildren();
        for (const allele of visuals.alleleComposition.alleles) {
            const item = document.createElement("span");
            item.className = "run-supplemental-legend-item";
            const swatch = document.createElement("span");
            swatch.className = "swatch";
            swatch.style.background = allele.color;
            item.appendChild(swatch);
            item.append(allele.label);
            alleleCompositionLegend.appendChild(item);
        }
        const composition = visuals.alleleComposition;
        window.fim.registerGraphDraw("alleleComposition", () =>
            drawAlleleComposition(alleleCompositionCanvas, composition)
        );
    }
    if (hasSpectrum) {
        frequencySpectrumTitle.textContent = visuals.frequencySpectrum.title;
        frequencySpectrumNote.replaceChildren(scientificText(visuals.frequencySpectrum.note));
        const spectrum = visuals.frequencySpectrum;
        window.fim.registerGraphDraw("frequencySpectrum", () =>
            drawFrequencySpectrum(frequencySpectrumCanvas, spectrum)
        );
    }
    window.fim.setGraphAvailable("alleleComposition", hasComposition);
    window.fim.setGraphAvailable("frequencySpectrum", hasSpectrum);
    // The Run/Result card is a fixed four-graph card: scatter,
    // trajectory, allele composition, and allele-frequency spectrum.
    // IBD stays available in the Python payload for future/specialized
    // views, so its pane is still populated and its repaint still
    // registered -- but the stage does not offer it a selector slot.
    if (visuals && visuals.isolationByDistance) {
        ibdTitle.textContent = visuals.isolationByDistance.title;
        ibdNote.replaceChildren(scientificText(visuals.isolationByDistance.note));
        const isolationByDistance = visuals.isolationByDistance;
        window.fim.registerGraphDraw("ibd", () => drawIbdCurve(ibdCanvas, isolationByDistance));
    }
    window.fim.setGraphAvailable("ibd", false);
}

/**
 * Render the p_0 scatter and decorations (Phase F).
 *
 * Fetches `Api.get_initial_state_panels` with the current form values,
 * then draws panels, statistics, and the gen-0 progress bar. Silently
 * leaves everything blank if the form does not yet have valid values.
 */
async function renderInitialPreview() {
    const values = collectFormValues();
    const result = await window.pywebview.api.get_initial_state_panels(values);
    // State may have changed while the bridge call was in flight --
    // only draw if still in `initial`.
    if (window.fim.getRunViewState() !== "initial") {
        return;
    }
    if (!result.ok) {
        return;
    }
    // Progress bar at generation 0.
    runProgress.hidden = false;
    progressBar.max = result.maxGenerations;
    progressBar.value = 0;
    progressLabel.textContent = `0 / ${result.maxGenerations}`;

    // Statistics for p_0.
    if (initialStats) {
        initialStats.hidden = false;
        for (const name of STATISTIC_NAMES) {
            const value = result.statistics[name];
            const slot = initialStats.querySelector(`[data-stat="${name}"]`);
            if (slot) {
                applyStatRow(slot, buildPointMeter(name, value));
            }
        }
    }

    // Scatter panel.
    const panels = result.panels;
    if (panels && panels.length > 0) {
        if (window.fim.setGraphAvailable) {
            window.fim.setGraphAvailable("scatter", true);
        }
        drawScatter(runCanvas, panels[0]);
    }

    // Initial-state axis selectors.
    runDemePairSelector.hidden = !panels || result.demeCount < 2;
    if (panels && panels.length > 0 && result.demeCount >= 2) {
        window.fim.wireDemePairSelector({
            xSelect: runXDeme,
            ySelect: runYDeme,
            container: runDemePairSelector,
            selfComparisonNote: runDemePairSelfNote,
            demeCount: result.demeCount,
            onShowPair: async (x, y) => {
                const pairResult =
                    await window.pywebview.api.get_initial_state_deme_pair_panel(
                        values,
                        x,
                        y
                    );
                if (pairResult.ok) {
                    drawScatter(runCanvas, pairResult.panel);
                }
            },
        });
    }
}

window.fim.renderInitialPreview = renderInitialPreview;

/**
 * Enter `initial`: hide every other state's own content, disable the
 * controls only `running`/`completed` make sense for, and optionally render
 * the p_0 preview (Phase F: scatter, statistics, gen-0 progress bar).
 *
 * @param {boolean} renderPreview
 */
function enterInitialState(renderPreview = true) {
    window.fim.setRunViewState("initial");
    window.fim.setCompletedOutputDirectory(null);
    runCompleted.hidden = true;
    batchResultsTable.hidden = true;
    runResultsTable.hidden = true;
    scrubberControls.hidden = true;
    runDemePairSelector.hidden = true;
    runProgress.hidden = true;
    cancelButton.disabled = true;
    openFolderButton.hidden = true;
    // Not started yet: offer a way back to Configure to change it
    // (`screens/run-view-controls.js`'s own doc comment on the button).
    editConfigurationButton.hidden = false;
    // "<Experiment> — initial conditions (p₀)" (`screens/run-title.js`).
    window.fim.setRunCardTitle({ phase: "initial" });
    // `resultsBackButton`/`resultsStats`/`batchResultsTableEl` are all
    // declared in run-view-completed.js (loads after this file) but
    // always present by the time any user event or `whenApiReady`
    // callback fires. `resultsStats`/`batchResultsTableEl` now sit
    // beside the canvas as their own `.stats-table`s rather than inside
    // `runCompleted` (moved there so the active table renders next to
    // the plot instead of in a row underneath it), so hiding
    // `runCompleted` above no longer hides them for free -- each needs
    // its own `hidden` here.
    if (typeof resultsBackButton !== "undefined") {
        resultsBackButton.hidden = true;
    }
    if (typeof resultsHistoryBackButton !== "undefined") {
        resultsHistoryBackButton.hidden = true;
    }
    if (typeof resultsHistoryForwardButton !== "undefined") {
        resultsHistoryForwardButton.hidden = true;
    }
    if (typeof resultsStats !== "undefined") {
        resultsStats.hidden = true;
    }
    if (typeof batchResultsTableEl !== "undefined") {
        batchResultsTableEl.hidden = true;
    }
    if (initialStats) {
        initialStats.hidden = true;
    }
    // `run-messages` sits beside `run-reason` at the foot of the run
    // view now, not inside `runCompleted` (that div's own comment, and
    // `run-view-completed.js`'s own comment on this same element, have
    // the full account) -- hiding `runCompleted` above no longer hides
    // it for free, the identical reason `resultsStats`/
    // `batchResultsTableEl` above already need their own line here.
    if (typeof runMessagesList !== "undefined") {
        runMessagesList.hidden = true;
    }
    alleleCompositionCard.hidden = true;
    frequencySpectrumCard.hidden = true;
    ibdCard.hidden = true;
    // Hides a previous run's own live/completed trajectory panel
    // (`run-view-completed.js`'s own `renderTrajectory`, guarded the
    // same "declared in a file that loads after this one" way as
    // `resultsBackButton` above) -- entering `initial` should never
    // leave stale trajectory data on screen, the same reason
    // `clearRunCanvas()` below clears the scatter canvas too.
    if (typeof renderTrajectory === "function") {
        renderTrajectory(undefined, undefined);
    }
    window.fim.resetScrubber();
    clearRunCanvas();
    // Render p_0 preview asynchronously -- do not await here since
    // `enterInitialState` is called synchronously from many sites.
    if (renderPreview) {
        renderInitialPreview();
    }
}

window.fim.enterInitialState = enterInitialState;

/**
 * `fim.menu.newConfiguration` (native File menu) -- a genuine, explicit
 * reset to the true `STARTER_CONFIG` values, unlike `configureTab`'s
 * own "never resets a field" contract. No longer the same as a first
 * app launch (`initializeRunView`, below, prefers a saved form there
 * instead) -- an explicit "New configuration" click always means
 * starter values regardless of what got saved, which is exactly the
 * distinction P1 item 4's own design doc draws between the two.
 * Cycles `window.__fimRunViewReady` false-then-true around the reset so
 * a test (or anything else) waiting for "the form is in a fully settled
 * state" has one reliable signal, instead of racing a DOM value change
 * alone -- `resetInputForm` still has a real bridge call in flight
 * (`revalidate`'s own `validate_form`) after `field-N` itself already
 * shows the new value.
 */
window.fim.menu.newConfiguration = async function newConfiguration() {
    const workspace = window.fim.workspace;
    if (workspace.documentTabsEnabled()) {
        workspace.createDocument({ kind: "draft", label: "Untitled" });
    }
    window.fim.showScreen("screen-run");
    window.__fimRunViewReady = false;
    // The reset below supplies the values for the preview. Starting one
    // before that reset would leave an untracked bridge call in flight.
    enterInitialState(false);
    await resetInputForm();
    // Render after the form genuinely holds starter values.
    await renderInitialPreview();
    // An explicit reset to `STARTER_CONFIG` values is not "the loaded
    // preset, plus edits" any more (`screens/presets.js`'s own
    // `lastLoadedPresetTitle` docstring) -- "Duplicate current
    // configuration" has nothing left to fork until a preset is loaded
    // again.
    window.fim.clearLastLoadedPreset();
    window.__fimRunViewReady = true;
};

async function initializeRunView() {
    // First, before any form or table exists to fill: the statistic
    // catalog builds the statistics rows, results columns and
    // convergence checkboxes every later step reads.
    await window.fim.loadStatisticsCatalog();
    // Avoid starting a preview against the blank form before its initial
    // load has completed. `loadInitialForm` (not `resetInputForm`): a
    // fresh launch prefers the last successfully submitted form over
    // the true starter values -- `fim.menu.newConfiguration` above is
    // the only caller that still wants an unconditional reset.
    enterInitialState(false);
    // Before the form is populated, not after: this only rewrites two
    // `engine_backend` option *labels* (never a value), but doing it
    // first means no frame ever shows a label this install cannot
    // honor.
    await window.fim.applyEngineBackendAvailability();
    await loadInitialForm();
    await renderInitialPreview();
    // Home, not Run, is this app's landing destination on a fresh
    // launch (botanist GUI design doc §9: "Home replaces the current
    // 'Open a run' screen with a richer landing destination"). Routed
    // through the exact same entry point the rail's own Home button
    // uses (`open-run.js`'s `showOpenRunScreen`) rather than leaving
    // `index.html`'s static markup (already `screen-open-run` by
    // default -- see that file's own `.screen` sections) to stand on
    // its own: a real launch should show current recent-runs/example
    // data immediately, the same as clicking Home ever after, not a
    // static empty shell that only populates once something else
    // navigates there. Awaited, unlike every click-driven caller of
    // `showOpenRunScreen` -- this is the one caller that also needs to
    // know the real bridge calls it starts (`list_home_runs`, `list_
    // presets`) have actually settled before flipping `window.
    // __fimRunViewReady` below, the same "no un-awaited bridge call
    // still in flight when a test's own teardown destroys the window"
    // discipline `test/gui/conftest.py`'s own module docstring records
    // at length for this exact function's other call site.
    await window.fim.showOpenRunScreen();
    // Awaited before the ready flag flips, like the two calls above --
    // not fire-and-forget: an un-awaited bridge call still in flight
    // when a test's own teardown destroys the window is exactly the
    // stranded-non-daemon-thread hazard `test/gui/conftest.py`'s own
    // module docstring records at length (`screens/welcome.js`'s own
    // `maybeShowWelcome` awaits `Api.get_welcome_dismissed` internally).
    // The panel itself, once shown, still floats over an already-
    // correct initial view rather than blocking it from ever rendering
    // -- this only delays the *ready flag*, not the preview above it.
    await window.fim.maybeShowWelcome();
    // Last, over Home: a configuration file given at launch opens in
    // Configure (`run-view-controls.js`). Awaited for the same reason
    // as the calls above.
    await window.fim.openStartupConfiguration();
    window.__fimRunViewReady = true;
}

whenApiReady(initializeRunView);
