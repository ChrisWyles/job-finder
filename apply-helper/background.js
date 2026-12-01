// Service worker: keyboard shortcut, context menu, and injection.
importScripts("defaults.js");

async function purgePayAnswers() {
  const { profile, answers } = await chrome.storage.local.get(["profile", "answers"]);
  const upd = {};
  if (profile && "salary" in profile) { const p = { ...profile }; delete p.salary; upd.profile = p; }
  if (answers && answers.some((a) => JAH_NEVER.test(a.q || ""))) upd.answers = answers.filter((a) => !JAH_NEVER.test(a.q || ""));
  if (Object.keys(upd).length) await chrome.storage.local.set(upd);
}
chrome.runtime.onStartup.addListener(purgePayAnswers);

chrome.runtime.onInstalled.addListener(async () => {
  await purgePayAnswers();
  await resumeAutofill();  // never leave a stale pause behind after an update/reload
  const { profile } = await chrome.storage.local.get("profile");
  if (!profile) await chrome.storage.local.set({ profile: JAH_DEFAULT_PROFILE, answers: [] });
  chrome.contextMenus.create({ id: "remember", title: "Remember this answer", contexts: ["all"] });
  chrome.contextMenus.create({ id: "fill", title: "Fill this application", contexts: ["all"] });
  chrome.contextMenus.create({ id: "rememberAll", title: "Remember all answers on this page", contexts: ["all"] });
});

// ---- Pause Edge's own autofill while an application is being filled --------------------------
// Edge's address/card suggestions pop up over the fields and can overwrite what we fill. While paused,
// the extension holds those two settings at "off"; resuming *clears* the extension's control, which
// hands the setting back to whatever you had in Edge settings (it never forces autofill on).
const PAUSE_MINUTES = 30;
const AUTOFILL_PREFS = () => [chrome.privacy.services.autofillAddressEnabled,
  chrome.privacy.services.autofillCreditCardEnabled].filter(Boolean);

async function pauseAutofill(tabId) {
  const { pauseAutofill: enabled = true } = await chrome.storage.local.get("pauseAutofill");
  if (!enabled) return false;
  let paused = false;
  for (const pref of AUTOFILL_PREFS()) {
    try {
      const d = await pref.get({});
      if (d.levelOfControl === "controllable_by_this_extension" || d.levelOfControl === "controlled_by_this_extension") {
        await pref.set({ value: false });
        paused = true;
      }
    } catch (e) { console.warn("[Job Apply Helper] autofill pause", e); }
  }
  if (!paused) return false;  // e.g. a policy or another extension controls it
  const { pausedTabs = [] } = await chrome.storage.session.get("pausedTabs");
  if (!pausedTabs.includes(tabId)) pausedTabs.push(tabId);
  await chrome.storage.session.set({ pausedTabs, pausedUntil: Date.now() + PAUSE_MINUTES * 60000 });
  await chrome.alarms.create("resumeAutofill", { delayInMinutes: PAUSE_MINUTES });  // restarts the timer
  return true;
}

async function resumeAutofill() {
  for (const pref of AUTOFILL_PREFS()) {
    try { await pref.clear({}); } catch (e) { console.warn("[Job Apply Helper] autofill resume", e); }
  }
  await chrome.storage.session.remove(["pausedTabs", "pausedUntil"]);
  await chrome.alarms.clear("resumeAutofill");
}

async function autofillStatus() {
  const { pausedUntil } = await chrome.storage.session.get("pausedUntil");
  return { paused: !!pausedUntil, until: pausedUntil || null };
}

chrome.alarms.onAlarm.addListener((a) => { if (a.name === "resumeAutofill") resumeAutofill(); });
// Done with the application tab (closed it) -> give autofill back once no filled tab is left open.
chrome.tabs.onRemoved.addListener(async (tabId) => {
  const { pausedTabs } = await chrome.storage.session.get("pausedTabs");
  if (!pausedTabs || !pausedTabs.includes(tabId)) return;
  const rest = pausedTabs.filter((t) => t !== tabId);
  if (rest.length) await chrome.storage.session.set({ pausedTabs: rest });
  else await resumeAutofill();
});
// The setting outlives a browser restart, the pause shouldn't.
chrome.runtime.onStartup.addListener(resumeAutofill);

async function fillTab(tabId) {
  await pauseAutofill(tabId);
  let results;
  try {
    results = await chrome.scripting.executeScript({
      target: { tabId, allFrames: true }, files: ["defaults.js", "lib.js", "fill.js"],
    });
  } catch (e) {
    // Some cross-origin frame we lack access to; fall back to the top frame.
    results = await chrome.scripting.executeScript({ target: { tabId }, files: ["defaults.js", "lib.js", "fill.js"] });
  }
  const sum = { fields: 0, filled: 0, attached: 0, needs: 0, replaced: 0 };
  for (const r of results || []) {
    if (!r.result) continue;
    for (const k of Object.keys(sum)) sum[k] += r.result[k] || 0;
  }
  return sum;
}

async function rememberAll(tabId) {
  const files = ["defaults.js", "lib.js", "capture-all.js"];
  let results;
  try {
    results = await chrome.scripting.executeScript({ target: { tabId, allFrames: true }, files });
  } catch (e) {
    results = await chrome.scripting.executeScript({ target: { tabId }, files });
  }
  const sum = { added: 0, updated: 0, profile: 0, skipped: 0 };
  for (const r of results || []) {
    if (!r.result) continue;
    for (const k of Object.keys(sum)) sum[k] += r.result[k] || 0;
  }
  return sum;
}

chrome.commands.onCommand.addListener(async (cmd, tab) => {
  if (!tab) return;
  if (cmd === "fill-page") await fillTab(tab.id);
  if (cmd === "remember-all") await rememberAll(tab.id);
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (!tab) return;
  if (info.menuItemId === "fill") return fillTab(tab.id);
  if (info.menuItemId === "rememberAll") return rememberAll(tab.id);
  if (info.menuItemId === "remember") {
    await chrome.scripting.executeScript({
      target: { tabId: tab.id, frameIds: [info.frameId || 0] }, files: ["defaults.js", "lib.js", "capture.js"],
    });
  }
});

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg.type === "fill") {
    fillTab(msg.tabId).then(reply, (e) => reply({ error: String(e.message || e) }));
    return true;
  }
  if (msg.type === "autofillStatus") {
    autofillStatus().then(reply);
    return true;
  }
  if (msg.type === "resumeAutofill") {
    resumeAutofill().then(() => reply({ ok: true }));
    return true;
  }
  if (msg.type === "rememberAll") {
    rememberAll(msg.tabId).then(reply, (e) => reply({ error: String(e.message || e) }));
    return true;
  }
});
