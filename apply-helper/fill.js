// Injected into the page (and job-board iframes) to fill the application form.
(async () => {
  const store = await chrome.storage.local.get(["profile", "answers", "resume", "overwrite"]);
  // Replace values Edge autofill or the site's resume parser put in (on by default; switch in options).
  const overwrite = store.overwrite !== false;
  // Same value? Capitalization counts ("JANE" gets replaced with "Jane"), extra spaces don't.
  // Number-like values (phones, ZIPs) only compare their digits: "(555) 010-0000" = "555-010-0000".
  const same = (a, b) => {
    const A = String(a || "").trim(), B = String(b || "").trim();
    const digits = (s) => s.replace(/\D/g, "");
    if (!/[a-z]/i.test(A + B)) return digits(A) === digits(B);
    return A.replace(/\s+/g, " ") === B.replace(/\s+/g, " ");
  };
  const profile = { ...JAH_DEFAULT_PROFILE, ...(store.profile || {}) };
  profile.phone = JAH.nationalPhone(profile.phone);   // never type the "+1" country code
  const answers = store.answers || [];
  const resume = store.resume || null;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const GREEN = "2px solid #2e9d5b", AMBER = "2px solid #e0a020", BLUE = "2px solid #2f6fe0";
  let filled = 0, attached = 0, replaced = 0;
  const filledKeys = [];
  const typed = new Map();   // plain text fields we set -> the value we set

  function setValue(el, v) {
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype
      : el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, v);  // React-safe
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.dispatchEvent(new Event("blur", { bubbles: true }));
  }

  function mark(el, key, wasReplaced = false) {
    el.style.outline = wasReplaced ? BLUE : GREEN;
    if (wasReplaced) replaced++;
    filled++;
    filledKeys.push(key);
  }

  // ---- Custom dropdowns (Workday buttons, react-select, ARIA comboboxes, select2...) -------------
  // A real mouse "press": many widgets open on mousedown/pointerdown, not on click.
  function press(el) {
    try { el.scrollIntoView({ block: "center" }); } catch (e) { /* not in layout */ }
    const o = { bubbles: true, cancelable: true, button: 0, buttons: 1, view: window };
    if (window.PointerEvent) el.dispatchEvent(new PointerEvent("pointerdown", { ...o, pointerType: "mouse", isPrimary: true }));
    el.dispatchEvent(new MouseEvent("mousedown", o));
    if (window.PointerEvent) el.dispatchEvent(new PointerEvent("pointerup", { ...o, buttons: 0, pointerType: "mouse", isPrimary: true }));
    el.dispatchEvent(new MouseEvent("mouseup", { ...o, buttons: 0 }));
    el.dispatchEvent(new MouseEvent("click", { ...o, buttons: 0 }));
  }

  function key(el, k) {
    el.dispatchEvent(new KeyboardEvent("keydown", { key: k, code: k, bubbles: true, cancelable: true }));
  }

  // Type into a search box without the blur that setValue sends (blur closes most dropdown menus).
  function typeInto(el, v) {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, v);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }

  // The options this dropdown opened: its own listbox if it says which one, else any visible option list.
  function openOptions(trigger, ownOnly = false) {
    const ids = trigger.id ? ["react-select-" + trigger.id + "-listbox"] : [];
    for (const n of [trigger, trigger.closest("[aria-controls], [aria-owns]")]) {
      if (!n) continue;
      for (const a of ["aria-controls", "aria-owns"]) ids.push(...(n.getAttribute(a) || "").split(/\s+/).filter(Boolean));
    }
    let opts = [];
    for (const id of ids) {
      const box = JAH.byId(trigger, id);
      if (box) opts.push(...box.querySelectorAll("[role='option']"));
    }
    if (!opts.length && trigger.id) opts = JAH.deepAll(`[id^="react-select-${trigger.id}-option"]`);
    if (!opts.length && !ownOnly) opts = JAH.deepAll("[role='option'], .select2-results__option, li.active-result");
    return opts.filter((o) => JAH.visible(o) && o.getAttribute("aria-disabled") !== "true")
      .map((o) => ({ label: JAH.norm(JAH.text(o)), el: o }));
  }

  async function waitAndPick(trigger, value, tries = 6) {
    for (let i = 0; i < tries; i++) {
      await sleep(120);
      const hit = JAH.pickOption(openOptions(trigger), value);
      if (hit) {
        // A plain click first: a full press's mouse-up can close some menus (Greenhouse) before the click lands.
        hit.el.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
        hit.el.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, button: 0, view: window }));
        await sleep(120);
        if (hit.el.isConnected && JAH.visible(hit.el) && hit.el.getAttribute("aria-selected") !== "true") { press(hit.el); await sleep(80); }
        return true;
      }
    }
    return false;
  }

  // Open a dropdown and choose the option matching `value`. Types into it if it's searchable.
  // Tell the widget it has focus. el.focus() alone fires no focus event when the page isn't the
  // focused window (e.g. you clicked the toolbar popup), and react-select won't open without one.
  function fakeFocus(el) {
    el.focus();
    el.dispatchEvent(new FocusEvent("focus", { bubbles: false }));
    el.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));   // what React listens to
  }

  // Short search terms to type: the whole answer, its alternative spellings, then just its first word
  // ("decline" finds "Decline To Self Identify" even when hyphens/case differ).
  function searchTerms(value) {
    const alts = JAH.alternatives(value).slice(0, 3).map((t) => (t === JAH.norm(value) ? value : t));
    const first = JAH.norm(value).split(/[^a-z0-9]+/).filter((w) => w.length > 2)[0];
    return [...new Set([...alts, first].filter(Boolean))];
  }

  const isOpen = (trigger) => trigger.getAttribute("aria-expanded") === "true" || openOptions(trigger, true).length > 0;

  async function chooseFromDropdown(trigger, value) {
    const typable = trigger.tagName === "INPUT" && !trigger.readOnly;
    const control = trigger.closest("[class*='control' i]") || trigger;
    const mouse = (el, t) => el.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, button: 0, view: window }));
    // Widgets open on different events, and a full click can open then immediately close some
    // (Greenhouse opens on mouse-UP). Try each way in turn and stop as soon as the list is open.
    // One event per step (several at once can open and then close the same menu), checking after each.
    const openers = [
      () => mouse(trigger, "mouseup"),                                            // Greenhouse wrapper
      () => fakeFocus(trigger),                                                   // opens on focus
      () => mouse(control, "mousedown"),                                          // react-select & most widgets
      () => mouse(control, "click"),                                              // click-to-open widgets
      () => key(trigger, "ArrowDown"),                                            // keyboard-only widgets
      () => trigger.dispatchEvent(new KeyboardEvent("keyup", { key: "ArrowDown", code: "ArrowDown", bubbles: true })),
      () => press(control),                                                       // full pointer sequence
    ];
    for (const open of openers) {
      if (!isOpen(trigger)) open();
      if (await waitAndPick(trigger, value, 3)) return true;
      if (isOpen(trigger)) break;                    // list is open but nothing matches: try typing
    }
    if (typable) {                                   // typing opens searchable lists even without focus
      for (const typed of searchTerms(value)) {
        typeInto(trigger, typed);
        if (await waitAndPick(trigger, value)) return true;
      }
      typeInto(trigger, "");
    }
    key(trigger, "Escape");
    return false;
  }

  // What a custom dropdown currently shows ("" when it's still on its placeholder).
  const PLACEHOLDER = /^(select( one| an option)?|choose( one| an option)?|please (select|choose)|--+|none selected|\.\.\.)?[.…\s]*$/i;
  function shownValue(trigger) {
    let t = "";
    if (trigger.tagName === "INPUT") {
      t = trigger.value;
      if (!t) {
        const box = trigger.closest("[class*='container' i], [class*='control' i]") || trigger.parentElement;
        const sv = box && box.querySelector("[class*='singleValue' i], [class*='single-value' i]");
        t = sv ? JAH.text(sv) : "";
      }
    } else {
      t = JAH.text(trigger);
    }
    t = t.replace(/\s*required\s*$/i, "").trim();
    return PLACEHOLDER.test(t) ? "" : t;
  }

  // "Apply/autofill with your resume" boxes: the site parses the file and overwrites the form. Never used.
  const AUTOFILL_UPLOAD = /apply.?with|auto.?fill|pre.?fill|quick.?apply/;
  // ids, data-test ids, classes and tag names of the few containers around a file box (crossing shadow roots).
  function fileHint(el) {
    const parts = [];
    for (let n = el, i = 0; n && i < 6; i++) {
      n = n.parentElement || (n.parentNode && n.parentNode.host) || null;
      if (!n || !n.getAttribute) break;
      parts.push(n.tagName, n.id, n.getAttribute("data-test"), n.getAttribute("data-testid"), n.getAttribute("data-automation-id"),
        typeof n.className === "string" ? n.className : "");
    }
    return JAH.norm(parts.filter(Boolean).join(" ").replace(/[-_]/g, " "));
  }

  async function attachResume(el) {
    if (!resume || (el.files && el.files.length)) return false;
    const blob = await (await fetch(resume.data)).blob();
    const dt = new DataTransfer();
    dt.items.add(new File([blob], resume.name, { type: resume.type || blob.type }));
    el.files = dt.files;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  const SKIP_TYPES = new Set(["hidden", "submit", "button", "image", "reset", "password", "search"]);
  // Answers that are free text even when the box offers suggestions (never pick a "closest" option for these).
  const FREE_TEXT = new Set(["address", "zip", "county", "firstName", "lastName", "fullName", "preferredName", "email", "phone"]);
  const isCombo = (el) => el.getAttribute("role") === "combobox" || el.getAttribute("aria-autocomplete") === "list" ||
    el.getAttribute("aria-haspopup") === "listbox";
  // A native <select> hidden behind a styled widget (select2, chosen, bootstrap-select...).
  const enhancedSelect = (el) => el.tagName === "SELECT" && !JAH.visible(el) && el.parentElement && JAH.visible(el.parentElement);
  const collect = () => JAH.deepAll("input, textarea, select").filter((el) =>
    !SKIP_TYPES.has(el.type) && !el.disabled && (!el.readOnly || isCombo(el)) && !el.closest("#jah-toast") &&
    (el.type === "file" || JAH.visible(el) || enhancedSelect(el)));

  // Filling one answer can reveal more questions (UKG keeps the address block collapsed until a
  // Country is chosen; other forms add follow-ups after a Yes). So after each pass that changed
  // something, wait for the page to update and fill any fields that have newly appeared.
  const fields = [];
  const doneGroups = new Set();
  let blank = 0;
  for (let pass = 0; pass < 4; pass++) {
    const batch = collect().filter((el) => !fields.includes(el));
    if (!batch.length) break;
    fields.push(...batch);
    const changedBefore = filled + replaced;
    for (const el of batch) {
      try {
        // Blank question (no label, aria text, placeholder or group question): leave it alone.
        if (el.type !== "file" && !JAH.hasQuestion(el)) { blank++; continue; }
        const desc = JAH.describe(el);

        if (el.type === "file") {
          // Upload boxes often just say "Choose a file"; the surrounding containers say what they're for
          // (SmartRecruiters: "resume-upload" vs "apply-with-resume", which re-fills the form from the file).
          const hint = fileHint(el);
          if (AUTOFILL_UPLOAD.test(desc) || AUTOFILL_UPLOAD.test(hint)) continue;
          if (/resume|\bcv\b|curriculum/.test(desc) || (/resume|\bcv\b|curriculum/.test(hint) && !/cover/.test(desc + " " + hint)) ||
              (!/cover/.test(desc) && fields.filter((f) => f.type === "file").length === 1)) {
            if (await attachResume(el)) { attached++; (el.closest("div") || el).style.outline = GREEN; }
          }
          continue;
        }

        if (el.type === "radio") {
          const groupKey = el.name || JAH.questionText(el);
          if (doneGroups.has(groupKey)) continue;
          doneGroups.add(groupKey);
          const group = el.name ? fields.filter((f) => f.type === "radio" && f.name === el.name) : [el];
          const had = group.some((g) => g.checked);
          if (had && !overwrite) continue;
          const r = JAH.resolve(desc, el, profile, answers);
          if (!r || !r.value) continue;
          const hit = JAH.pickOption(group.map((g) => ({ label: JAH.optionLabel(g), el: g })), r.value);
          if (hit && !hit.el.checked) { hit.el.click(); mark(hit.el.closest("label") || hit.el, r.key, had); }
          continue;
        }

        if (el.type === "checkbox") {
          const r = JAH.resolve(desc, el, profile, answers);
          if (r && ["workAuth", "over18", "saved answer"].includes(r.key) && /^y/i.test(r.value) && !el.checked) { el.click(); mark(el, r.key); }
          // "I have a preferred name": tick it when your preferred name differs from your legal first name.
          else if (r && r.key === "preferredName" && r.value && !same(r.value, profile.firstName) && !el.checked) { el.click(); filled++; mark(el, r.key); }
          continue;
        }

        const r = JAH.resolve(desc, el, profile, answers);
        if (!r || !r.value) continue;

        if (el.tagName === "SELECT") {
          const had = el.selectedIndex > 0 && !!el.value;
          if (had && !overwrite) continue;
          const opts = [...el.options].filter((o) => o.value !== "").map((o) => ({ label: JAH.norm(o.text), el: o }));
          const hit = JAH.pickOption(opts, r.value);
          if (hit && !hit.el.selected) {
            setValue(el, hit.el.value);
            mark(JAH.visible(el) ? el : el.parentElement, r.key, had);
          }
          continue;
        }

        if (isCombo(el)) {
          const cur = shownValue(el);
          if (cur && (!overwrite || same(cur, r.value) || JAH.pickOption([{ label: JAH.norm(cur), el }], r.value))) continue;
          const want = r.key === "city" && profile.state ? `${r.value}, ${profile.state}` : r.value;
          if (await chooseFromDropdown(el, want)) { mark(el.closest("[class*='control' i]") || el, r.key, !!cur); continue; }
          // Free-text boxes with suggestions (address lookups): no suggestion matched, so type the plain value.
          if (FREE_TEXT.has(r.key) && el.tagName === "INPUT" && !el.readOnly) {
            setValue(el, r.value);
            typed.set(el, r.value);
            mark(el, r.key, !!cur);
          }
          continue;
        }

        const had = !!(el.value && el.value.trim());
        if (had && (!overwrite || same(el.value, r.value))) continue;
        setValue(el, r.value);
        typed.set(el, r.value);
        mark(el, r.key, had);
      } catch (e) {
        console.warn("[Job Apply Helper]", e);
      }
    }
    if (filled + replaced === changedBefore) break;
    await sleep(700);
  }

  // ---- Dropdowns that aren't inputs at all (Workday's buttons, ARIA div/span comboboxes) ----------
  const triggers = JAH.deepAll(
    "button[aria-haspopup='listbox'], [role='combobox']:not(input):not(select), [aria-haspopup='listbox']:not(input):not(select):not(button)")
    .filter((t) => {
      if (!JAH.visible(t) || t.closest("#jah-toast") || t.querySelector("input, select")) return false;
      if (t.parentElement && t.parentElement.closest("[role='combobox']")) return false;
      // the select2/chosen face of a native <select> that was already set above
      const face = t.closest(".select2-container, .chosen-container");
      return !(face && face.previousElementSibling && face.previousElementSibling.tagName === "SELECT");
    });
  for (const t of triggers) {
    try {
      if (!JAH.hasQuestion(t)) { blank++; continue; }
      const desc = JAH.describe(t);
      const r = JAH.resolve(desc, t, profile, answers);
      if (!r || !r.value) continue;
      const cur = shownValue(t);
      if (cur && (!overwrite || same(cur, r.value) || JAH.pickOption([{ label: JAH.norm(cur), el: t }], r.value))) continue;
      if (await chooseFromDropdown(t, r.value)) mark(t, r.key, !!cur);
    } catch (e) {
      console.warn("[Job Apply Helper]", e);
    }
  }

  // ---- Yes / No answered with a pair of buttons (Ashby and others) ------------------------------
  const yn = /^(yes|no)$/i;
  const btnGroups = new Map();
  for (const b of JAH.deepAll("button, [role='button'], [role='radio']:not(input)")) {
    if (!JAH.visible(b) || b.closest("#jah-toast") || !yn.test(JAH.text(b).trim())) continue;
    const g = b.parentElement;
    if (!btnGroups.has(g)) btnGroups.set(g, []);
    btnGroups.get(g).push(b);
  }
  const isOn = (b) => b.getAttribute("aria-pressed") === "true" || b.getAttribute("aria-checked") === "true" ||
    b.getAttribute("aria-selected") === "true" || /\b(selected|active|checked|is-selected|isSelected)\b/.test(b.className || "");
  for (const [g, btns] of btnGroups) {
    try {
      if (btns.length < 2) continue;
      const desc = JAH.norm(JAH.questionText(btns[0]) || JAH.questionText(g));
      if (desc.replace(/[^a-z]/g, "").length < 4) continue;
      const r = JAH.resolve(desc, btns[0], profile, answers);
      if (!r || !r.value) continue;
      const hit = JAH.pickOption(btns.map((b) => ({ label: JAH.norm(JAH.text(b)), el: b })), r.value);
      if (!hit || isOn(hit.el)) continue;
      const had = btns.some(isOn);
      if (had && !overwrite) continue;
      press(hit.el);
      mark(g, r.key, had);
    } catch (e) {
      console.warn("[Job Apply Helper]", e);
    }
  }

  if (typed.size) {
    await sleep(600);
    for (const [el, v] of typed) {
      if (el.isConnected && !same(el.value, v)) { setValue(el, v); el.style.outline = BLUE; }
    }
  }

  // Flag required fields that are still empty so they're easy to find.
  let needs = 0;
  for (const el of fields) {
    const required = el.required || el.getAttribute("aria-required") === "true";
    if (!required) continue;
    const empty = el.type === "file" ? !(el.files && el.files.length)
      : el.type === "radio" ? !fields.some((f) => f.type === "radio" && f.name === el.name && f.checked)
      : el.type === "checkbox" ? false
      : isCombo(el) ? !shownValue(el) : !String(el.value || "").trim();
    if (empty && !(el.type === "radio" && el !== fields.find((f) => f.type === "radio" && f.name === el.name))) {
      (el.type === "file" || el.type === "radio" ? (el.closest("fieldset, div") || el)
        : isCombo(el) ? (el.closest("[class*='control' i]") || el) : el).style.outline = AMBER;
      needs++;
    }
  }

  if (fields.length) {
    const lines = [`Filled ${filled} field${filled === 1 ? "" : "s"}${attached ? " · attached resume" : ""}`];
    if (replaced) lines.push(`Replaced ${replaced} pre-filled value${replaced === 1 ? "" : "s"} (blue outline)`);
    if (needs) lines.push(`${needs} required field${needs === 1 ? "" : "s"} still need you (amber outline)`);
    if (!resume && fields.some((f) => f.type === "file")) lines.push("Tip: add your resume in the extension options to attach it automatically");
    JAH.toast(lines.join("\n"), !needs);
  }
  return { host: location.host, fields: fields.length, filled, attached, needs, replaced, blank };
})();
