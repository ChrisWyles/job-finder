# Job Apply Helper (Edge extension)

Fills job applications from your saved profile, attaches your resume, and learns your answers to recurring questions. Everything is stored locally in your browser. The extension makes no network requests.

## Install
1. Open `edge://extensions`.
2. Turn on **Developer mode** (bottom-left).
3. Click **Load unpacked** and pick this `apply-helper` folder. (Chrome works the same way at `chrome://extensions`.)
4. Pin it: puzzle-piece icon → eye icon next to "Job Apply Helper".
5. Click the icon → **Edit profile, resume & saved answers**. Fill in your details and upload your resume PDF. The profile starts empty and is stored only in your browser; use **Export** there to back it up.

## Use
- On an application form, press **Alt+Shift+F**, click the toolbar icon, or right-click → **Fill this application**.
- Fields it filled get a **green** outline. Required fields it couldn't fill get an **amber** outline.
- Values already in the form, from Edge autofill or the site's resume parser, are replaced with your profile and saved answers. Replaced fields get a **blue** outline. Fields it has no answer for are left alone, an attached resume file is never swapped, and formatting-only differences like "(555) 010-0000" vs "555-010-0000" are kept. Turn this off in options under **Filling**. It never clicks Submit.
- States match by full name or abbreviation in either direction ("Georgia", "GA", "Georgia (GA)", "GA - Georgia"), including searchable dropdowns. DC and US territories are included.
- **To teach it everything on a form at once:** when you've finished a form, before clicking Submit, click the toolbar icon → **Remember all answers on this page**. You can also press **Alt+Shift+R** or right-click → **Remember all answers on this page**.
  - Answers to new questions (notice period, on-site willingness, "have you worked here before", etc.) are saved and reused on similar questions on any site.
  - Questions that match a profile field (name, email, phone, location, EEO, work authorization...) **update your profile with what you entered**: your latest input always wins. Sanity checks stop a misread question from adding junk: an email must look like an email, and "Yes" or "+1" can't become your city or country. Formatting-only differences, like "(555) 010-0000" vs "555-010-0000", don't count as changes.
  - Never saved: essay or "why this company" answers, anything over 300 characters, and private fields (SSN, date of birth, passwords, bank, license or passport numbers).
  - Multi-page forms like Workday: click it on each page before going to the next.
- **To teach it one answer:** answer the question yourself, click into the field (or select the option), then right-click → **Remember this answer**. Similar questions on later forms get the same answer.

## Never filled
- **Address line 2, apartment and suite fields** are always left for you.
- **Secondary, alternate or additional phone and email fields** are left blank.
- **Blank questions:** fields with no label, placeholder or question text are left alone. They're never guessed from a nearby label or a hidden field name.
- **Preferred first name** is its own profile field. It's left blank unless you set it, and it never gets your legal first name.
  When it differs from your first name, the helper ticks "I have a preferred name" (Workday) and fills the preferred-name boxes; a preferred *last* name gets your last name. Remember all never saves your preferred name as your legal first name.
- **"Are you Hispanic/Latino?"** has its own profile field. If you leave it blank and your race answer is a "decline", it declines here too.

## Never filled: pay
Questions about salary, pay rate, compensation, wages, income or earnings are **never** filled, saved or learned. This applies to text boxes, dropdowns and buttons, and saved answers can't override it. Any pay answer stored from earlier is deleted when the extension reloads.

## Replacing pre-filled values
- Capitalization counts: a resume parser's "JANE" is replaced with your "Jane". Phone numbers and ZIPs compare only their digits, so "(555) 010-0000" and "555-010-0000" are the same.
- Address boxes that suggest matches as you type get your full address when no suggestion matches.
- About half a second after filling, the helper checks what it typed. If the page cleared or reverted a value (a resume parser finishing late, a State change wiping the ZIP), it puts yours back.

## Work history, education and references
Your address, phone, city and other details are never put into an employer, school or reference entry (for example the employer address boxes Paylocity builds from your resume). In education entries only school, degree and field of study come from your profile.

## Forms inside frames
Some sites (iCIMS and others) put the whole application inside an embedded frame. The helper fills each frame of the page separately, so a frame it isn't allowed into (a captcha, a password manager's button) doesn't stop the rest. This uses Edge's `webNavigation` permission to list the page's frames; Edge describes it as "read your browsing history", but the helper only uses it to find the frames of the tab you asked it to fill. If part of a page can't be filled, the popup says which site and why.

## Forms built from web components
Some sites (SmartRecruiters) keep every field inside shadow DOM, which a normal page search can't see. The helper looks inside open shadow roots, so those fields are filled and remembered like any other.

## Phone numbers
US numbers are typed without the "+1" country code ("555-010-0000"), since forms like Workday reject it. A "+1" already on the form is replaced, and Remember all saves your number without it.

## Resume upload boxes
Upload boxes often just say "Choose a file". When the label doesn't name the resume, the helper checks the containers around the box (for example SmartRecruiters' `resume-upload`). Boxes that "apply with" or "autofill from" your resume are skipped: the site would parse the file and overwrite the form.

## Saved answers vs. your profile
A saved answer is only used when most of its question's words appear in the field's own question, and only if it fits the field (a phone box never gets "Mobile").

## Fields that appear while filling
Some forms reveal questions only after an earlier answer. UKG (UltiPro) keeps the address block hidden until a Country is chosen, and other forms add follow-up questions after a Yes. After each pass that changes something, the filler waits briefly and fills any fields that have appeared, up to 4 passes.

## Tested on real Greenhouse forms
The fill was checked on live Greenhouse applications (PagerDuty, GitLab, Twilio, and the embedded form) in Edge. Dropdowns, EEO questions, sponsorship and work authorization, country, and the city search ("City, ST" picks that city in that state, not a same-named city elsewhere) all fill. "I'd rather not answer" options match each other in any wording ("Decline to self-identify" = "I don't wish to answer").

## Dropdowns it handles
Plain dropdowns; Greenhouse/react-select style (searchable or not); Workday-style buttons that pop up a list; ARIA comboboxes; select2/chosen-style dropdowns that hide a real `<select>`; and Yes/No questions answered with two buttons (Ashby and others).

## Edge autofill pause
When the helper fills a form, it turns off Edge's own address and card autofill so Edge's suggestions don't pop up over the fields or overwrite them. Saved passwords aren't affected. Edge autofill goes back to your normal setting:
- when you close the application tab (after all tabs it filled are closed),
- after 30 minutes (filling again restarts the timer),
- when Edge restarts, or
- right away: click the toolbar icon → **Turn it back on now**.

It never forces autofill on. It just stops overriding your setting. You can turn this behavior off in options under **Edge autofill**.

## Works best on
Greenhouse, Lever, Ashby, Workday, SmartRecruiters, iCIMS, Workable, Jobvite, BambooHR and Eightfold forms, including when they're embedded on a company's own site. It works on most other sites too.

## Privacy and security

- Your profile, saved answers and resume are stored only in this browser (`chrome.storage.local`). The extension makes no network requests and has no server.
- Host permissions cover the common applicant tracking systems. On other sites it runs only when you click it (`activeTab`).
- Passwords, SSNs, dates of birth, card and bank numbers, driver's license and passport numbers and one-time codes are never saved by Remember all. Pay and salary questions are never filled or saved.
- Filling covers every frame of the tab, because some career sites (iCIMS, for example) put the form in a frame from another domain. So only click Fill on an application page you trust. A third-party frame with matching fields (name, email, phone) would be filled too.
- The `privacy` permission is used only to pause Edge's address and card autofill while you fill a form. Resuming hands the setting back to whatever you had.
- Don't commit an exported profile. The repo's `.gitignore` keeps `private/` out of git.

## Limits
- Cover letters are per-job, so upload those yourself. They're in `Desktop\Cover Letters\<date>\`.
- Free-text essay questions are left for you.
- Workday's multi-page flow needs one fill per page.
- Some custom dropdowns may need a manual pick.

After editing these files, click **Reload** on the extension card in `edge://extensions`.
