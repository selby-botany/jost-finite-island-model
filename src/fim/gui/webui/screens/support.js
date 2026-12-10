/**
 * The Help menu's problem-report tools: Diagnostics…, Create support
 * bundle…, Open log folder, and Copy version info.
 *
 * Each is a `fim.menu.*` method `fim.gui.app._build_menu` dispatches to.
 * The work happens in the bridge (`Api.get_diagnostics`,
 * `Api.plan_support_bundle`, `Api.create_support_bundle`,
 * `Api.open_log_folder`, `Api.get_version_info`); this file only shows
 * the results. Each async action sets a `window.__fim*` flag when it
 * finishes, so a test waits on a real signal rather than a guess at how
 * long the bridge takes.
 */

const diagnosticsDialog = document.getElementById("modal-diagnostics");
const diagnosticsStatus = document.getElementById("diagnostics-status");
const diagnosticsText = document.getElementById("diagnostics-text");
const diagnosticsCopyButton = document.getElementById("diagnostics-copy-button");
const diagnosticsCopiedNote = document.getElementById("diagnostics-copied-note");

const bundleDialog = document.getElementById("modal-support-bundle");
const bundleStatus = document.getElementById("support-bundle-status");
const bundleFiles = document.getElementById("support-bundle-files");
const bundleSaveButton = document.getElementById("support-bundle-save-button");
const bundleRevealButton = document.getElementById("support-bundle-reveal-button");

// The zip `create_support_bundle` last wrote, for "Show in folder".
let savedBundlePath = null;

/**
 * Format a byte count for a person: bytes, KB, or MB.
 * @param {number} size
 * @returns {string}
 */
function formatSize(size) {
    if (size < 1024) {
        return `${size} bytes`;
    }
    if (size < 1024 * 1024) {
        return `${(size / 1024).toFixed(1)} KB`;
    }
    return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

window.fim.menu.diagnostics = async function diagnostics() {
    window.__fimDiagnosticsReady = false;
    diagnosticsStatus.textContent = "Checking this computer… This takes a few seconds.";
    diagnosticsText.value = "";
    diagnosticsCopyButton.disabled = true;
    diagnosticsCopiedNote.hidden = true;
    window.fim.wireModal("modal-diagnostics");
    diagnosticsDialog.showModal();
    const result = await window.pywebview.api.get_diagnostics();
    diagnosticsText.value = result.report;
    const verdict = result.problem
        ? "fim found a problem on this computer."
        : "fim found no problem on this computer.";
    diagnosticsStatus.textContent = result.saved
        ? `${verdict} This report was saved to ${result.saved}`
        : `${verdict} The report could not be saved; copy it instead.`;
    diagnosticsCopyButton.disabled = false;
    window.__fimDiagnosticsReady = true;
};

window.__fimDiagnosticsCopyReady = false;

diagnosticsCopyButton.addEventListener("click", async () => {
    window.__fimDiagnosticsCopyReady = false;
    await navigator.clipboard.writeText(diagnosticsText.value);
    diagnosticsCopiedNote.hidden = false;
    window.__fimDiagnosticsCopyReady = true;
});

window.fim.menu.supportBundle = async function supportBundle() {
    window.__fimSupportBundleReady = false;
    savedBundlePath = null;
    bundleStatus.textContent = "Preparing the list of files… This takes a few seconds.";
    bundleFiles.value = "";
    bundleSaveButton.hidden = false;
    bundleSaveButton.disabled = true;
    bundleRevealButton.hidden = true;
    window.fim.wireModal("modal-support-bundle");
    bundleDialog.showModal();
    const bundle = await window.pywebview.api.plan_support_bundle();
    const lines = bundle.files.map((file) => `${file.name}  (${formatSize(file.size)})`);
    if (bundle.skipped.length > 0) {
        lines.push("", "Left out:");
        lines.push(...bundle.skipped);
    }
    bundleFiles.value = lines.join("\n");
    bundleStatus.textContent =
        `These ${bundle.files.length} files will be saved as one zip file ` +
        `in ${bundle.destination}.`;
    bundleSaveButton.disabled = false;
    window.__fimSupportBundleReady = true;
};

bundleSaveButton.addEventListener("click", async () => {
    window.__fimSupportBundleSaved = false;
    bundleSaveButton.disabled = true;
    bundleStatus.textContent = "Saving…";
    const result = await window.pywebview.api.create_support_bundle();
    if (result.ok) {
        savedBundlePath = result.path;
        bundleStatus.textContent =
            `Saved to ${result.path}. Attach this file to an email ` +
            "describing the problem.";
        bundleSaveButton.hidden = true;
        bundleRevealButton.hidden = false;
    } else {
        bundleStatus.textContent = `Could not save the support bundle: ${result.message}`;
        bundleSaveButton.disabled = false;
    }
    window.__fimSupportBundleSaved = true;
});

bundleRevealButton.addEventListener("click", async () => {
    if (savedBundlePath !== null) {
        await window.pywebview.api.reveal_support_bundle(savedBundlePath);
    }
});

window.fim.menu.openLogFolder = async function openLogFolder() {
    await window.pywebview.api.open_log_folder();
};

window.fim.menu.copyVersionInfo = async function copyVersionInfo() {
    window.__fimVersionInfoCopied = false;
    const line = await window.pywebview.api.get_version_info();
    try {
        await navigator.clipboard.writeText(line);
        window.alert(`Copied to the clipboard:\n\n${line}`);
    } catch {
        // Some web views refuse clipboard access; show the line so it
        // can still be copied by hand.
        window.alert(`Copy this line into your message:\n\n${line}`);
    }
    window.__fimVersionInfoCopied = true;
};
