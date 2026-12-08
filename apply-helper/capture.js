// Injected by the "Remember this answer" context-menu item: saves the focused field's question + answer.
(async () => {
  let el = document.activeElement;
  while (el && el.shadowRoot && el.shadowRoot.activeElement) el = el.shadowRoot.activeElement;
  if (!el || !/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) {
    JAH.toast("Click into the field (or select the option) first, then right-click it and choose \"Remember this answer\".", false);
    return { saved: false };
  }
  let value = "";
  if (el.type === "radio" || el.type === "checkbox") {
    const group = el.name ? [...el.getRootNode().querySelectorAll("input")].filter((i) => i.name === el.name) : [el];
    const checked = group.find((g) => g.checked);
    value = checked ? JAH.text(checked.labels && checked.labels[0]) || checked.value : "";
  } else if (el.tagName === "SELECT") {
    value = el.selectedIndex >= 0 ? el.options[el.selectedIndex].text : "";
  } else {
    value = el.value;
  }
  value = (value || "").trim();
  const question = JAH.humanQuestion(el);
  if (JAH_NEVER.test(question) || JAH_NEVER.test(JAH.describe(el))) {
    JAH.toast("Not saved: pay/salary questions are never remembered or filled.", false);
    return { saved: false };
  }
  if (!value || question.length < 4) {
    JAH.toast("Nothing to save: answer the question first.", false);
    return { saved: false };
  }
  const { answers = [], profile: stored } = await chrome.storage.local.get(["answers", "profile"]);
  // A question that matches a profile field updates that field (your input wins).
  const profile = { ...JAH_DEFAULT_PROFILE, ...(stored || {}) };
  const p = JAH.resolve(JAH.describe(el), el, profile, []);
  const yesNo = /^(yes|no|y|n|true|false)$/i.test(value);
  if (p && p.key !== "saved answer" && el.type !== "checkbox" &&
      !(yesNo && !["workAuth", "sponsorship", "over18", "relocate"].includes(p.key))) {
    profile[p.key] = value;
    await chrome.storage.local.set({ profile });
    const label = (JAH_FIELDS.find((f) => f.key === p.key) || { label: p.key }).label;
    JAH.toast(`Updated your profile: ${label} = "${value.slice(0, 80)}"`);
    return { saved: true };
  }
  const rest = answers.filter((a) => a.q !== question);
  rest.unshift({ q: question, a: value, saved: new Date().toISOString() });
  await chrome.storage.local.set({ answers: rest });
  JAH.toast(`Saved. Next time I'll answer:\n"${question.slice(0, 90)}"\nwith "${value.slice(0, 80)}"`);
  return { saved: true };
})();
