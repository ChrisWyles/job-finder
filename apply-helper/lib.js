// Field-description helpers shared by fill.js and capture.js (injected together).
var JAH = (() => {
  const AUTOCOMPLETE = {
    "given-name": "firstName", "family-name": "lastName", "name": "fullName", "email": "email",
    "tel": "phone", "tel-national": "phone", "street-address": "address", "address-line1": "address",
    "address-level2": "city", "address-level1": "state", "postal-code": "zip", "country": "country",
    "country-name": "country", "organization": "currentCompany", "organization-title": "currentTitle", "url": "website",
  };
  const ALT = {
    "united states": ["us", "usa", "u.s.", "united states of america", "u.s.a."],
    "yes": ["y", "true"], "no": ["n", "false"],
  };
  // US states, DC and territories: full name <-> postal abbreviation, matched in both directions.
  const STATES = {
    alabama: "al", alaska: "ak", arizona: "az", arkansas: "ar", california: "ca", colorado: "co", connecticut: "ct",
    delaware: "de", florida: "fl", georgia: "ga", hawaii: "hi", idaho: "id", illinois: "il", indiana: "in", iowa: "ia",
    kansas: "ks", kentucky: "ky", louisiana: "la", maine: "me", maryland: "md", massachusetts: "ma", michigan: "mi",
    minnesota: "mn", mississippi: "ms", missouri: "mo", montana: "mt", nebraska: "ne", nevada: "nv",
    "new hampshire": "nh", "new jersey": "nj", "new mexico": "nm", "new york": "ny", "north carolina": "nc",
    "north dakota": "nd", ohio: "oh", oklahoma: "ok", oregon: "or", pennsylvania: "pa", "rhode island": "ri",
    "south carolina": "sc", "south dakota": "sd", tennessee: "tn", texas: "tx", utah: "ut", vermont: "vt",
    virginia: "va", washington: "wa", "west virginia": "wv", wisconsin: "wi", wyoming: "wy",
    "district of columbia": "dc", "puerto rico": "pr", guam: "gu", "u.s. virgin islands": "vi",
    "american samoa": "as", "northern mariana islands": "mp",
  };
  for (const [name, ab] of Object.entries(STATES)) {
    ALT[name] = [ab, ab.split("").join(".") + "."];   // "georgia" -> "ga", "g.a."
    ALT[ab] = [name];                                   // "ga" -> "georgia"
  }
  ALT["washington dc"] = ALT["washington d.c."] = ["district of columbia", "dc"];
  ALT["dc"].push("washington dc", "washington d.c.");
  // Every spelling worth trying for a value (used when typing into searchable dropdowns too).
  const alternatives = (value) => { const v = norm(value).replace(/\.$/, ""); return [v, ...(ALT[v] || [])]; };

  // Lowercase, accents dropped ("Résumé" -> "resume"), punctuation and spacing tidied.
  const norm = (s) => (s || "")
    .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .toLowerCase()
    .replace(/[_\[\]*:]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();

  const text = (n) => (n ? (n.innerText || n.textContent || "") : "");

  // Like document.querySelectorAll, but also looks inside open shadow roots (SmartRecruiters and
  // other web-component forms keep every input inside one).
  function deepAll(sel, root = document) {
    const out = [...root.querySelectorAll(sel)];
    for (const n of root.querySelectorAll("*")) if (n.shadowRoot) out.push(...deepAll(sel, n.shadowRoot));
    return out;
  }
  // A US phone number without its "+1" country code: "+1 555-010-0000" -> "555-010-0000".
  // Phone boxes want the national number (Workday rejects "+1 ..."). Other numbers are left as they are.
  function nationalPhone(v) {
    const s = String(v || "").trim(), d = s.replace(/\D/g, "");
    if (d.length !== 11 || d[0] !== "1") return s;
    const rest = s.replace(/^\+?\s*1(?=\D)[\s.\-)]*/, "").replace(/^\(\s*1\s*\)\s*/, "").trim();
    return rest.replace(/\D/g, "").length === 10 ? rest : `${d.slice(1, 4)}-${d.slice(4, 7)}-${d.slice(7)}`;
  }

  // getElementById from the element's own root (a shadow root has its own ids), then the page.
  const byId = (el, id) => {
    const root = el && el.getRootNode ? el.getRootNode() : document;
    return (root.getElementById && root.getElementById(id)) || document.getElementById(id);
  };
  // The parent element, stepping out of a shadow root to its host.
  const up = (n) => n.parentElement || (n.parentNode && n.parentNode.host) || null;
  // A label's text, plus the text it points to with aria-labelledby (Rippling wraps the file box in a
  // <label> whose visible text is "Drop or select..." and whose aria-labelledby names "Résumé").
  const labelText = (l) => {
    const lb = l.getAttribute && l.getAttribute("aria-labelledby");
    const extra = lb ? lb.split(/\s+/).map((id) => text(byId(l, id))).join(" ") : "";
    return (extra + " " + text(l)).trim();
  };

  const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);

  // Text of the question a field belongs to (fieldset legend, or the nearest label-like element above it).
  function questionText(el) {
    const fs = el.closest("fieldset");
    if (fs) {
      const lg = fs.querySelector("legend");
      if (lg && text(lg).trim()) return text(lg);
    }
    let node = el;
    for (let i = 0; i < 5 && up(node); i++) {
      node = up(node);
      const cand = node.querySelector(
        ":scope > label, :scope > legend, :scope > [class*='label' i], :scope > [class*='question' i], " +
        ":scope > [id*='label' i], :scope > h3, :scope > h4, :scope > p, :scope > div > label");
      const ownedElsewhere = cand && cand.htmlFor && cand.htmlFor !== el.id;
      if (cand && !cand.contains(el) && !ownedElsewhere && text(cand).trim().length > 1) return text(cand);
    }
    return "";
  }

  // Everything that describes one input: its label(s), attributes, and (if weak) its question.
  function describe(el) {
    const parts = [];
    if (el.labels) for (const l of el.labels) parts.push(labelText(l));
    const lb = el.getAttribute("aria-labelledby");
    if (lb) for (const id of lb.split(/\s+/)) parts.push(text(byId(el, id)));
    for (const a of ["aria-label", "placeholder", "title", "name", "id", "data-automation-id", "data-qa", "data-testid"]) {
      const v = el.getAttribute(a);
      if (v && !/^[0-9a-f-]{16,}$/i.test(v)) parts.push(v);
    }
    let d = norm(parts.join(" | "));
    const hasHumanLabel = (el.labels && el.labels.length) || el.getAttribute("aria-label") ||
      el.getAttribute("aria-labelledby") || el.getAttribute("placeholder");
    if (!hasHumanLabel || d.replace(/[^a-z]/g, "").length < 4 || el.type === "radio" || el.type === "checkbox") {
      d = norm(questionText(el)) + " | " + d;
    }
    return d;
  }

  // The question as a person reads it (label, aria text or placeholder), without ids/names, for saved answers.
  function humanQuestion(el) {
    if (el.type === "radio" || (el.type === "checkbox" && !(el.labels && el.labels.length))) {
      return JAH_clean(questionText(el));
    }
    const parts = [];
    if (el.labels) for (const l of el.labels) parts.push(labelText(l));
    const lb = el.getAttribute("aria-labelledby");
    if (lb) for (const id of lb.split(/\s+/)) parts.push(text(byId(el, id)));
    if (!parts.join("").trim()) parts.push(el.getAttribute("aria-label") || el.getAttribute("placeholder") || "");
    let q = JAH_clean(parts.join(" "));
    if (q.replace(/[^a-z]/g, "").length < 4) q = JAH_clean(questionText(el)) || JAH_clean(describe(el));
    return q;
  }
  function JAH_clean(s) { return norm(s).replace(/\s*\|\s*/g, " ").slice(0, 160).trim(); }

  // The question this field itself carries: its label(s), aria text, placeholder or title; for radio and
  // checkbox groups, the group's question. Never ids/names. "" means a blank question -> not filled.
  function ownQuestion(el) {
    const parts = [];
    if (el.labels) for (const l of el.labels) parts.push(labelText(l));
    const lb = el.getAttribute("aria-labelledby");
    if (lb) for (const id of lb.split(/\s+/)) parts.push(text(byId(el, id)));
    for (const a of ["aria-label", "placeholder", "title"]) parts.push(el.getAttribute(a) || "");
    let q = norm(parts.join(" ")).replace(/\s*\|\s*/g, " ").trim();
    if (q.replace(/[^a-z]/g, "").length < 3 || el.type === "radio" || el.type === "checkbox" || el.tagName !== "INPUT") {
      q = (q + " " + norm(questionText(el))).trim();
    }
    return q;
  }
  const hasQuestion = (el) => ownQuestion(el).replace(/[^a-z]/g, "").length >= 3;

  function optionLabel(el) {
    if (el.labels && el.labels.length) return norm(text(el.labels[0]));
    return norm(el.getAttribute("aria-label") || el.value || text(el.parentElement));
  }

  // Best matching option for a value, from a list of {label, el}.
  // "Springfield, IL" -> { city: "springfield", names: ["illinois", "il"] } (null if not City, State).
  function cityState(v) {
    const m = v.match(/^(.+?),\s*([a-z .]+?)(,\s*(us|usa|united states))?$/);
    if (!m) return null;
    const st = m[2].replace(/\./g, "").trim();
    const full = STATES[st] ? st : Object.keys(STATES).find((k) => STATES[k] === st);
    return full ? { city: m[1].trim(), names: [full, STATES[full]] } : null;
  }
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

  function pickOption(options, value) {
    const v = norm(value);
    if (!v) return null;
    const wants = alternatives(v);
    const cs = cityState(v);
    if (cs) {
      const cityRx = new RegExp("^(city of )?" + esc(cs.city) + "\\b");
      const stRx = new RegExp("(^|[^a-z])(" + cs.names.map(esc).join("|") + ")($|[^a-z])");
      const hit = options.find((o) => o.label && cityRx.test(o.label) && stRx.test(o.label.replace(cityRx, "")));
      if (hit) return hit;
    }
    const scored = [];
    for (const o of options) {
      const t = o.label;
      if (!t) continue;
      let s = 0;
      const flat = (x) => x.replace(/[^a-z0-9]+/g, " ").trim();
      // Every way forms say "I'd rather not answer" counts as the same answer.
      const DECLINE = /decline|not (wish|want|like) to|don.?t (wish|want)|prefer not|choose not|rather not|not to (answer|disclose|say|self)/;
      for (const w of wants) {
        if (t === w) s = Math.max(s, 100);
        else if (flat(t) === flat(w)) s = Math.max(s, 95);            // "self-identify" = "Self Identify"
        else if (DECLINE.test(w) && DECLINE.test(t)) s = Math.max(s, 70);
        else if (t.startsWith(w + " ") || t.startsWith(w + ",") || t.startsWith(w + ".")) s = Math.max(s, 80);
        else if (w.length > 3 && t.includes(w)) s = Math.max(s, 60);
        else if (w.length <= 3 && new RegExp("(^|[^a-z])" + w.replace(/\./g, "\\.") + "($|[^a-z])").test(t) &&
                 t.split(/[^a-z.]+/).filter(Boolean).length <= 4) s = Math.max(s, 55);  // "Georgia (GA)", "GA-Georgia"
        else if (t.length > 3 && w.includes(t)) s = Math.max(s, 50);
      }
      if (s) scored.push([s, o]);
    }
    scored.sort((a, b) => b[0] - a[0]);
    return scored.length ? scored[0][1] : null;
  }

  function tokens(s) { return new Set(norm(s).split(/[^a-z0-9]+/).filter((w) => w.length > 2)); }

  // Share of the saved question's words that appear in the field's text. One-directional on purpose:
  // a field labeled just "Phone" must not match a saved "Phone device type" question.
  function covers(field, question) {
    const Q = tokens(question), F = tokens(field);
    if (!Q.size || !F.size) return 0;
    let inter = 0;
    for (const w of Q) if (F.has(w)) inter++;
    return inter / Q.size;
  }

  // Can this field hold this answer at all? (A phone box can't take "Mobile".)
  function fits(el, v) {
    const t = String(el.type || "").toLowerCase(), s = String(v || "");
    if (t === "tel") return (s.match(/\d/g) || []).length >= 7;
    if (t === "email") return /@/.test(s);
    if (t === "number") return /\d/.test(s);
    return true;
  }

  // Which profile value (or saved answer) fits this field description?
  // Is this field part of a work-history, education or reference entry? Those describe an employer,
  // school or reference, not you, so your address/phone/city must never go there.
  const HISTORY = /work.?history|work.?experience|employment.?history|job.?history|previous.?employ|prior.?employ|employer.?(address|phone|city|state|zip)|education.?history|educationhistory|references?|referee/;
  const EDUCATION = /education|school|degree/;
  function historySection(el) {
    for (let n = el, i = 0; n && n.getAttribute && i < 8; n = n.parentElement, i++) {
      const s = [n.id, n.getAttribute("name"), n.getAttribute("data-automation-id"), typeof n.className === "string" ? n.className : ""]
        .join(" ").replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase();
      if (HISTORY.test(s)) return EDUCATION.test(s) ? "education" : "work";
    }
    return "";
  }

  function resolve(desc, el, profile, answers) {
    if (JAH_NEVER.test(desc)) return null;   // pay questions: never answered
    if (JAH_SKIP.test(desc)) return null;    // address line 2 etc.: always left for you
    const hist = el && el.getAttribute ? historySection(el) : "";
    if (hist) {
      // Inside an education entry only the school/degree/field of study may come from your profile.
      if (hist !== "education") return null;
      const edu = JAH_FIELDS.find((f) => ["school", "degree", "discipline"].includes(f.key) && f.rx.test(desc) && !(f.not && f.not.test(desc)));
      return edu ? { key: edu.key, value: profile[edu.key] || "" } : null;
    }
    const rule = (f) => f.rx.test(desc) && !(f.not && f.not.test(desc));
    const pre = JAH_FIELDS.find((f) => f.pre && rule(f));
    if (pre) return { key: pre.key, value: profile[pre.key] || "" };  // blank -> not filled
    for (const a of answers) {
      if (!a.q || !fits(el, a.a)) continue;
      if (desc.includes(a.q) || (tokens(a.q).size >= 3 && covers(desc, a.q) >= 0.8)) return { key: "saved answer", value: a.a };
    }
    const ac = (el.getAttribute("autocomplete") || "").toLowerCase().split(/\s+/).pop();
    if (AUTOCOMPLETE[ac] && profile[AUTOCOMPLETE[ac]]) return { key: AUTOCOMPLETE[ac], value: profile[AUTOCOMPLETE[ac]] };
    for (const f of JAH_FIELDS) {
      if (!rule(f)) continue;
      let value = profile[f.key] || "";
      // Hispanic/Latino left blank but race says "decline" -> decline here too.
      if (f.key === "hispanic" && !value && /decline|not wish|prefer not|don.?t wish|choose not/i.test(profile.race || "")) value = profile.race;
      return { key: f.key, value };
    }
    return null;
  }

  function toast(msg, ok = true) {
    const old = document.getElementById("jah-toast");
    if (old) old.remove();
    const t = document.createElement("div");
    t.id = "jah-toast";
    t.textContent = msg;
    t.style.cssText = "position:fixed;z-index:2147483647;right:16px;bottom:16px;max-width:380px;padding:12px 14px;" +
      "border-radius:8px;font:13px/1.4 system-ui,Segoe UI,sans-serif;color:#fff;box-shadow:0 4px 16px rgba(0,0,0,.25);" +
      "white-space:pre-line;background:" + (ok ? "#1f6f43" : "#8a5a00");
    document.documentElement.appendChild(t);
    setTimeout(() => t.remove(), 7000);
  }

  return { norm, alternatives, text, visible, deepAll, byId, nationalPhone, describe, questionText, humanQuestion, ownQuestion, hasQuestion, optionLabel, pickOption, resolve, toast };
})();
