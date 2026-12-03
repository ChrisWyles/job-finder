// Injected by "Remember all answers on this page": saves every answered question on the form at once.
// What you typed always wins: questions that match a profile field update that field, everything else
// becomes a saved answer.
(async () => {
  const store = await chrome.storage.local.get(["profile", "answers"]);
  const profile = { ...JAH_DEFAULT_PROFILE, ...(store.profile || {}) };
  const answers = store.answers || [];

  // Never store these, even if they're on the form.
  const PRIVATE = /social security|\bssn\b|date of birth|birth ?date|\bdob\b|password|passcode|verification code|one.?time|\botp\b|credit card|card number|cvv|bank|routing|account number|driver.?s? licen[cs]e|passport/;
  // Answers that only make sense for this one job.
  const JOB_SPECIFIC = /cover letter|why (do you|are you|would you)|interest(ed)? in (this|the|our|us)|why .*(company|role|position|team|us)\b|tell us about|anything else|additional information/;
  const SKIP_TYPES = new Set(["hidden", "submit", "button", "image", "reset", "password", "search", "file"]);
  const PLACEHOLDER = /^(select( one| an option)?|choose( one| an option)?|please (select|choose)|--+|none selected|\.\.\.)?[.…\s]*$/i;

  // Sanity checks so a misread question can't put junk in the profile (e.g. "Yes" as your city).
  const YESNO_KEYS = new Set(["workAuth", "sponsorship", "over18", "relocate"]);
  const VALID = {
    email: (v) => /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v),
    phone: (v) => (v.match(/\d/g) || []).length >= 7 && !/[a-z]{3}/i.test(v),
    linkedin: (v) => /linkedin\./i.test(v),
    github: (v) => /github\./i.test(v),
    website: (v) => /\.[a-z]{2,}|https?:/i.test(v),
    zip: (v) => /\d{5}/.test(v),
    yearsExperience: (v) => /\d/.test(v),
  };
  const plausible = (key, v) => {
    if (VALID[key] && !VALID[key](v)) return false;
    if (!YESNO_KEYS.has(key) && /^(yes|no|y|n|true|false)$/i.test(v)) return false;
    // Text fields (country, city, names...) need letters: a phone widget's "+1" is not a country.
    if (!["phone", "zip", "yearsExperience", "startDate"].includes(key) && !/[a-z]{2}/i.test(v)) return false;
    return true;
  };

  const fields = [...document.querySelectorAll("input, textarea, select")].filter((el) =>
    !SKIP_TYPES.has(el.type) && !el.disabled && !el.closest("#jah-toast") && JAH.visible(el));

  // Text shown for a custom dropdown after a pick (react-select etc. often clear the input itself).
  function comboValue(el) {
    if (el.value && el.value.trim()) return el.value;
    // react-select: the chosen value sits in the control, next to (not inside) the input's own container
    for (const sel of ["[class*='control' i]", "[class*='container' i]", "[class*='select' i]", "[class*='combobox' i]"]) {
      const box = el.closest(sel);
      const shown = box && box.querySelector("[class*='singleValue' i], [class*='single-value' i], [class*='selected-value' i]");
      if (shown) return JAH.text(shown);
    }
    return "";
  }

  // Every answered question on the page: {el, q (question text), desc (for matching), value}
  const items = [];
  const doneGroups = new Set();
  for (const el of fields) {
    try {
      let value = "";
      if (el.type === "radio") {
        const key = el.name || JAH.questionText(el);
        if (doneGroups.has(key)) continue;
        doneGroups.add(key);
        const group = el.name ? fields.filter((f) => f.type === "radio" && f.name === el.name) : [el];
        const checked = group.find((g) => g.checked);
        if (!checked) continue;
        value = JAH.text(checked.labels && checked.labels[0]) || checked.getAttribute("aria-label") || checked.value;
      } else if (el.type === "checkbox") {
        // Only single yes/no checkboxes; multi-choice checkbox lists are left alone.
        if (el.name && fields.filter((f) => f.type === "checkbox" && f.name === el.name).length > 1) continue;
        if (!el.checked) continue;
        value = "Yes";
      } else if (el.tagName === "SELECT") {
        if (el.selectedIndex <= 0 && !el.value) continue;
        value = el.options[el.selectedIndex].text;
      } else {
        const isCombo = el.getAttribute("role") === "combobox" || el.getAttribute("aria-autocomplete") === "list";
        value = isCombo ? comboValue(el) : el.value;
      }
      items.push({ el, value });
    } catch (e) { console.warn("[Job Apply Helper]", e); }
  }
  // Dropdowns that are buttons/divs (Workday etc.): the button shows the chosen option.
  for (const t of document.querySelectorAll("button[aria-haspopup='listbox'], [role='combobox']:not(input):not(select)")) {
    if (!JAH.visible(t) || t.querySelector("input, select")) continue;
    items.push({ el: t, value: JAH.text(t).replace(/\s*required\s*$/i, "") });
  }
  // Yes/No button pairs (Ashby etc.): the pressed one is the answer.
  const isOn = (b) => b.getAttribute("aria-pressed") === "true" || b.getAttribute("aria-checked") === "true" ||
    b.getAttribute("aria-selected") === "true" || /\b(selected|active|checked|is-selected|isSelected)\b/.test(b.className || "");
  const groups = new Map();
  for (const b of document.querySelectorAll("button, [role='button'], [role='radio']:not(input)")) {
    if (!JAH.visible(b) || !/^(yes|no)$/i.test(JAH.text(b).trim())) continue;
    if (!groups.has(b.parentElement)) groups.set(b.parentElement, []);
    groups.get(b.parentElement).push(b);
  }
  for (const [g, btns] of groups) {
    const on = btns.length >= 2 && btns.find(isOn);
    if (on) items.push({ el: btns[0], value: JAH.text(on).trim(), q: JAH.norm(JAH.questionText(btns[0]) || JAH.questionText(g)) });
  }

  const found = [];             // saved answers {q, a}
  const profileSet = {};        // profile updates {key: value}
  let skippedLong = 0, skippedPrivate = 0, blank = 0, rejected = 0;

  for (const it of items) {
    try {
      const value = (it.value || "").trim();
      if (!value || PLACEHOLDER.test(value)) continue;
      const q = it.q || JAH.ownQuestion(it.el);
      if (q.replace(/[^a-z]/g, "").length < 3) { blank++; continue; }          // blank question: ignore
      const desc = it.q ? it.q : JAH.describe(it.el);
      if (PRIVATE.test(q) || JAH_NEVER.test(q) || JAH_NEVER.test(desc)) { skippedPrivate++; continue; }
      if (JOB_SPECIFIC.test(q) || value.length > 300) { skippedLong++; continue; }

      // Pattern-match the question to a profile field. Your input always wins over the stored value.
      const p = JAH.resolve(desc, it.el, profile, []);
      if (p && p.key !== "saved answer" && it.el.type !== "checkbox") {
        if (!plausible(p.key, value)) { rejected++; continue; }   // e.g. "+1" for Country: ignore, don't learn it
        // A form that pre-filled your legal name with your preferred name ("Teddy" for "Theodore")
        // must not overwrite your legal name in the profile.
        const nick = (profile.preferredName || "").trim().toLowerCase();
        const last = (profile.lastName || "").trim().toLowerCase();
        if (nick && profile.firstName && ((p.key === "firstName" && value.toLowerCase() === nick) ||
            (p.key === "fullName" && value.toLowerCase() === `${nick} ${last}`))) { rejected++; continue; }
        if (!(p.key in profileSet)) profileSet[p.key] = value;
        continue;
      }
      found.push({ q: JAH.norm(q).replace(/\s*\|\s*/g, " ").slice(0, 160).trim(), a: value });
    } catch (e) { console.warn("[Job Apply Helper]", e); }
  }

  let added = 0, updated = 0;
  const now = new Date().toISOString();
  let list = answers.slice();
  for (const f of found) {
    const old = list.find((a) => a.q === f.q);
    if (old && old.a === f.a) continue;
    if (old) updated++; else added++;
    list = list.filter((a) => a.q !== f.q);
    list.unshift({ q: f.q, a: f.a, saved: now });
  }
  // Only count profile fields whose value actually changes.
  const flat = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]/g, "");   // "(555) 010-0000" = "555-010-0000"
  const changed = Object.keys(profileSet).filter((k) => flat(profile[k]) !== flat(profileSet[k]));
  if (added || updated) await chrome.storage.local.set({ answers: list });
  if (changed.length) {
    const cur = (await chrome.storage.local.get("profile")).profile || {};
    const next = { ...JAH_DEFAULT_PROFILE, ...cur };
    for (const k of changed) next[k] = profileSet[k];
    await chrome.storage.local.set({ profile: next });
  }
  const label = (k) => (JAH_FIELDS.find((f) => f.key === k) || { label: k }).label;

  if (added || updated || changed.length || window === window.top) {
    const lines = [];
    if (changed.length) lines.push(`Updated your profile: ${changed.map(label).join(", ")}.`);
    if (added || updated) lines.push(`Remembered ${added} new answer${added === 1 ? "" : "s"}${updated ? `, updated ${updated}` : ""}.`);
    if (!lines.length) lines.push(items.length ? "Everything on this page is already saved." : "No answers found on this page.");
    if (skippedLong) lines.push(`Skipped ${skippedLong} job-specific/essay answer${skippedLong === 1 ? "" : "s"}.`);
    if (skippedPrivate) lines.push(`Skipped ${skippedPrivate} private field${skippedPrivate === 1 ? "" : "s"} (pay, SSN, birth date, etc.).`);
    lines.push("Review or edit them in the extension options.");
    JAH.toast(lines.join("\n"), true);
  }
  return { added, updated, profile: changed.length, skipped: skippedLong + skippedPrivate, blank, rejected };
})();
