const $ = (id) => document.getElementById(id);
let state = { profile: {}, answers: [], resume: null };

function renderProfile() {
  const box = $("profile");
  box.innerHTML = "";
  for (const f of JAH_FIELDS) {
    const wrap = document.createElement("div");
    const lab = document.createElement("label");
    lab.textContent = f.label;
    lab.htmlFor = "p_" + f.key;
    const inp = document.createElement("input");
    inp.type = "text";
    inp.id = "p_" + f.key;
    inp.value = state.profile[f.key] ?? "";
    inp.addEventListener("input", () => { state.profile[f.key] = inp.value; dirty(); });
    wrap.append(lab, inp);
    box.append(wrap);
  }
}

function renderAnswers() {
  const tb = $("answers");
  tb.innerHTML = "";
  state.answers.forEach((a, i) => {
    const tr = document.createElement("tr");
    const q = document.createElement("textarea"); q.value = a.q; q.setAttribute("aria-label", "Question");
    const v = document.createElement("textarea"); v.value = a.a; v.setAttribute("aria-label", "Answer");
    q.addEventListener("input", () => { a.q = q.value.toLowerCase().trim(); dirty(); });
    v.addEventListener("input", () => { a.a = v.value; dirty(); });
    const del = document.createElement("button"); del.className = "del"; del.textContent = "Delete";
    del.addEventListener("click", () => { state.answers.splice(i, 1); renderAnswers(); dirty(); });
    const c1 = document.createElement("td"), c2 = document.createElement("td"), c3 = document.createElement("td");
    c1.append(q); c2.append(v); c3.append(del);
    tr.append(c1, c2, c3);
    tb.append(tr);
  });
  if (!state.answers.length) tb.innerHTML = "<tr><td colspan=3 class=sub>No saved answers yet.</td></tr>";
}

function renderResume() {
  $("resumeName").textContent = state.resume ? `Current: ${state.resume.name} (${Math.round(state.resume.size / 1024)} KB)` : "No resume saved";
  $("resumeClear").hidden = !state.resume;
}

let saveTimer;
function dirty() { $("saved").textContent = "Unsaved"; clearTimeout(saveTimer); saveTimer = setTimeout(save, 800); }

async function save() {
  state.answers = state.answers.filter((a) => a.q && a.a !== undefined && !JAH_NEVER.test(a.q));
  await chrome.storage.local.set({ profile: state.profile, answers: state.answers, resume: state.resume });
  $("saved").textContent = "Saved ✓";
}

$("save").addEventListener("click", save);
$("addAnswer").addEventListener("click", () => { state.answers.unshift({ q: "", a: "" }); renderAnswers(); });

$("resumeFile").addEventListener("change", (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const r = new FileReader();
  r.onload = async () => {
    state.resume = { name: file.name, type: file.type, size: file.size, data: r.result };
    renderResume();
    await save();
  };
  r.readAsDataURL(file);
});
$("resumeClear").addEventListener("click", async () => { state.resume = null; renderResume(); await save(); });

$("export").addEventListener("click", () => {
  const blob = new Blob([JSON.stringify({ profile: state.profile, answers: state.answers }, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "job-apply-helper-backup.json";
  a.click();
});
$("importBtn").addEventListener("click", () => $("importFile").click());
$("importFile").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const data = JSON.parse(await file.text());
  state.profile = { ...state.profile, ...(data.profile || {}) };
  state.answers = data.answers || state.answers;
  renderProfile(); renderAnswers(); await save();
});

(async () => {
  const s = await chrome.storage.local.get(["profile", "answers", "resume"]);
  state.profile = { ...JAH_DEFAULT_PROFILE, ...(s.profile || {}) };
  delete state.profile.salary;                                   // pay is never stored
  state.answers = (s.answers || []).filter((a) => !JAH_NEVER.test(a.q || ""));
  state.resume = s.resume || null;
  renderProfile(); renderAnswers(); renderResume();
})();

(async () => {
  const box = $("pauseAutofill");
  const { pauseAutofill = true } = await chrome.storage.local.get("pauseAutofill");
  box.checked = pauseAutofill;
  box.addEventListener("change", () => chrome.storage.local.set({ pauseAutofill: box.checked }));
})();

(async () => {
  const box = $("overwrite");
  const { overwrite = true } = await chrome.storage.local.get("overwrite");
  box.checked = overwrite;
  box.addEventListener("change", () => chrome.storage.local.set({ overwrite: box.checked }));
})();
