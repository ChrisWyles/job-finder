// Shared profile schema and matching rules. Loaded by the options page and injected with fill.js.
// `rx` is tested against a field's label/question text (lowercased, with _ - [ ] turned into spaces).
// Order matters: the first rule that matches wins. `not` vetoes a match.
// Questions about pay are NEVER answered, saved or learned (his standing rule).
var JAH_NEVER = /\bpay\b|\bincome\b|\bearnings?\b|salary|salaries|compensation|\bcomp\b|rate of pay|pay ?rate|hourly rate|\bwages?\b|base pay|desired pay|expected pay|current pay|\bpay\b.{0,30}(expect|desire|requir|range|rate|looking)|(expect|desire|requir|target)\w*.{0,30}\bpay\b|how much .{0,40}(paid|earn|make)|\bote\b|on.target earnings|\$ ?amount|annual(ized)? (base|income|earnings)|income (expect|requir)/;

// Fields that are never filled (left for you): address line 2 / apartment / suite, secondary phone or email.
var JAH_SKIP = /address (line )?(2|two)\b|\baddress ?2\b|\bline 2\b|apartment|\bapt\b|\bsuite\b|unit (number|no|#)|(secondary|alternat\w*|additional|second|other) ?(phone|telephone|tel|mobile|cell|e-?mail)/;

var JAH_FIELDS = [
  // Preferred name comes first and beats the browser's autocomplete hint (pre: true), so it never gets your legal first name.
  { key: "preferredName", label: "Preferred first name", pre: true,
    rx: /preferred (first )?name|name (you.?d|you would) prefer|prefer(red)? .{0,25}\bname\b|\bnick ?name\b|name you (prefer|go by)|\bgo(es)? by\b/,
    not: /\b(last|family|sur|middle)\s*name\b|lastname|surname/ },
  { key: "firstName", label: "First name", rx: /\b(first|given)\s*name\b|\bfname\b|firstname/ },
  { key: "lastName", label: "Last name", rx: /\b(last|family|sur)\s*name\b|\blname\b|lastname|surname/ },
  { key: "email", label: "Email", rx: /e[- ]?mail/ },
  { key: "phone", label: "Phone", rx: /phone|mobile|\bcell\b|telephone/, not: /type|extension|country code/ },
  { key: "linkedin", label: "LinkedIn URL", rx: /linked\s*in/ },
  { key: "github", label: "GitHub URL", rx: /github/ },
  { key: "website", label: "Website / portfolio", rx: /website|portfolio|personal (site|url)|\bblog\b|other url/ },
  { key: "address", label: "Street address", rx: /street|address line 1|\baddress 1\b|^\s*address\b|mailing address/, not: /e-?mail|ip address/ },
  { key: "city", label: "City", rx: /\bcity\b|\btown\b/ },
  { key: "state", label: "State", rx: /^\s*state\b|\bstate( or |\/)?province\b|\bstate\s*$|\bregion\b/ },
  { key: "zip", label: "ZIP code", rx: /\bzip\b|postal/ },
  { key: "country", label: "Country", rx: /\bcountry\b/, not: /code|citizen/ },
  { key: "location", label: "Location (City, ST)", rx: /\blocation\b|where are you (located|based)|current(ly)? (located|based|reside)|city.{0,5}state/,
    not: /within \d+ ?(miles|km)|\bmiles\b|commut|willing|relocat|office|on.?site|hybrid|^\s*(are|do|will|can|would|have) you/ },
  { key: "currentCompany", label: "Current / most recent company", rx: /current (company|employer)|most recent (company|employer)|^\s*(company|employer)( name)?\s*$/,
    not: /notice|reason|why|leav|may we|contact|permission|still employed|currently employed|are you/ },
  { key: "currentTitle", label: "Current / most recent title", rx: /current (job )?title|current role|most recent (job )?title|^\s*(job )?title\s*$|position title/ },
  { key: "yearsExperience", label: "Years of experience", rx: /years of (professional |relevant |industry )?experience|how many years/ },
  { key: "school", label: "School", rx: /\bschool\b|university|college|institution/ },
  { key: "degree", label: "Degree", rx: /\bdegree\b/, not: /\bdegree in\b/ },
  { key: "discipline", label: "Field of study", rx: /\bmajor\b|discipline|field of study|area of study|concentration/ },
  { key: "workAuth", label: "Authorized to work in the US?", rx: /authori[sz]ed to work|eligib\w* to work|legal(ly)? (able|permitted) to work|right to work|work authori[sz]ation/ },
  { key: "sponsorship", label: "Require visa sponsorship?", rx: /sponsor/ },
  { key: "over18", label: "At least 18?", rx: /18 years|age of 18|at least 18|over 18|18 or (older|over|above)|18\+|\b18\b.{0,25}\b(older|age)\b|legal (working )?age|minimum age/ },
  { key: "relocate", label: "Willing to relocate?", rx: /relocat/ },
  { key: "clearance", label: "Security clearance", rx: /clearance/ },
  { key: "startDate", label: "Start date / notice", rx: /start date|notice period|how much notice|notice (do|to|would)|when (can|could) you start|earliest (start|availability)/ },
  { key: "hearAbout", label: "How did you hear about us?", rx: /how did you (hear|find|learn)|hear about|where did you (hear|find|see)/ },
  { key: "pronouns", label: "Pronouns", rx: /pronoun/ },
  { key: "gender", label: "Gender (EEO)", rx: /\bgender\b|\bsex\b/ },
  // Must precede race: "Are you Hispanic/Latino?" is its own (usually Yes/No) question.
  { key: "hispanic", label: "Hispanic or Latino? (EEO)", rx: /hispanic|latin[oax]\b/ },
  { key: "race", label: "Race / ethnicity (EEO)", rx: /\brace\b|ethnic/ },
  { key: "veteran", label: "Veteran status (EEO)", rx: /veteran/ },
  { key: "disability", label: "Disability status (EEO)", rx: /disabilit/ },
  { key: "fullName", label: "Full name", rx: /\b(full|legal|your)\s*name\b|^\s*name\s*$/, not: /company|school|employer|university|refer|manager|emergency|contact|preferred/ },
];

// Starts empty: fill in your details on the extension's Options page (stored only in your browser).
var JAH_DEFAULT_PROFILE = {
  firstName: "", preferredName: "", lastName: "", fullName: "",
  email: "", phone: "",
  linkedin: "", github: "", website: "",
  address: "", city: "", state: "", zip: "", country: "United States", location: "",
  currentCompany: "", currentTitle: "", yearsExperience: "",
  school: "", degree: "", discipline: "",
  workAuth: "", sponsorship: "", over18: "", relocate: "",
  clearance: "",
  startDate: "", hearAbout: "Online job board",
  pronouns: "", gender: "", hispanic: "", race: "", veteran: "", disability: "",
};
