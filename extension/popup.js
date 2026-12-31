// COVER policy capture (MV3). No network calls; only activeTab + local download.
const POLICY_RE = /(return|refund|exchange|replacement|non[- ]?returnable|no returns|warranty|delivery)/i;

function capturePage() {
  const bodyText = (document.body && document.body.innerText) ? document.body.innerText : "";
  const trimmed = bodyText.slice(0, 300000);
  const lines = trimmed.split(/\r?\n/).map((l) => l.replace(/\s+/g, " ").trim()).filter(Boolean);
  const policyLines = lines.filter((l) => POLICY_RE.test(l) && l.length >= 12 && l.length <= 500).slice(0, 80);
  const selection = window.getSelection ? String(window.getSelection() || "").trim() : "";
  return {
    format: "cover.page_capture/v1",
    url: location.href,
    title: document.title || "",
    captured_at: new Date().toISOString(),
    user_agent: navigator.userAgent,
    selection: selection.slice(0, 20000),
    policy_lines: policyLines,
    visible_text: trimmed,
  };
}

function filenameFor(capture) {
  let host = "page";
  try { host = new URL(capture.url).hostname.replace(/[^a-z0-9.-]/gi, "_"); } catch (e) {}
  const stamp = capture.captured_at.replace(/[:.]/g, "-");
  return `cover_capture_${host}_${stamp}.json`;
}

document.getElementById("capture").addEventListener("click", async () => {
  const btn = document.getElementById("capture");
  const status = document.getElementById("status");
  btn.disabled = true;
  status.className = "";
  status.textContent = "Capturing…";
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab || !tab.id) throw new Error("No active tab");
    const results = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: capturePage });
    const capture = results && results[0] && results[0].result;
    if (!capture) throw new Error("Page returned no data");
    const blob = new Blob([JSON.stringify(capture, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const filename = filenameFor(capture);
    const downloadId = await chrome.downloads.download({ url, filename, saveAs: false });
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    status.className = "ok";
    status.textContent = `Saved ${filename} (${capture.policy_lines.length} candidate policy lines, download #${downloadId}).`;
  } catch (err) {
    status.className = "err";
    status.textContent = "Capture failed: " + (err && err.message ? err.message : String(err));
  } finally {
    btn.disabled = false;
  }
});
