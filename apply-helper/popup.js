const status = document.getElementById("status");
const btn = document.getElementById("fill");

document.getElementById("opts").addEventListener("click", (e) => {
  e.preventDefault();
  chrome.runtime.openOptionsPage();
});

btn.addEventListener("click", async () => {
  btn.disabled = true;
  status.textContent = "Filling…";
  status.className = "";
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const r = await chrome.runtime.sendMessage({ type: "fill", tabId: tab.id });
  btn.disabled = false;
  if (!r || r.error) {
    status.textContent = "Couldn't fill this page" + (r && r.error ? `: ${r.error}` : "") +
      ". Browser pages (edge://) and the Web Store can't be filled.";
    status.className = "warn";
    return;
  }
  if (!r.fields) {
    status.textContent = "No form fields found here. If the form is on the next step, click Apply first." +
      (r.failed && r.failed.length ? ` (Couldn't reach: ${r.failed.join("; ")})` : "");
    status.className = "warn";
    return;
  }
  status.textContent = `Filled ${r.filled} field${r.filled === 1 ? "" : "s"}` +
    (r.attached ? ", attached resume" : "") +
    (r.replaced ? ` (replaced ${r.replaced} pre-filled, blue)` : "") +
    (r.needs ? `. ${r.needs} required still empty (amber).` : ".");
  status.className = r.needs ? "warn" : "ok";
  if (r.failed && r.failed.length) {
    status.textContent += ` Couldn't fill part of this page (${r.failed.join("; ")}).`;
    status.className = "warn";
  }
});

const rem = document.getElementById("remember");
rem.addEventListener("click", async () => {
  rem.disabled = true;
  status.textContent = "Saving answers…";
  status.className = "";
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const r = await chrome.runtime.sendMessage({ type: "rememberAll", tabId: tab.id });
  rem.disabled = false;
  if (!r || r.error) {
    status.textContent = "Couldn't read this page" + (r && r.error ? `: ${r.error}` : "") + ".";
    status.className = "warn";
    return;
  }
  status.textContent = (r.added || r.updated || r.profile)
    ? `Remembered ${r.added} new${r.updated ? `, updated ${r.updated}` : ""}` + (r.profile ? `, ${r.profile} added to profile` : "") + "." + (r.skipped ? ` Skipped ${r.skipped} essay/private.` : "")
    : "No new answers to save on this page.";
  status.className = "ok";
});

async function showAutofill() {
  const r = await chrome.runtime.sendMessage({ type: "autofillStatus" });
  const box = document.getElementById("af");
  box.hidden = !(r && r.paused);
  if (r && r.until) {
    document.getElementById("afUntil").textContent =
      "until " + new Date(r.until).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) + " or you close the tab";
  }
}
document.getElementById("afResume").addEventListener("click", async (e) => {
  e.preventDefault();
  await chrome.runtime.sendMessage({ type: "resumeAutofill" });
  showAutofill();
});
btn.addEventListener("click", () => setTimeout(showAutofill, 300));
showAutofill();
