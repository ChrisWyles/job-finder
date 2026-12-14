# Job Finder + Job Apply Helper

Two tools for a job search:

- **Job Finder** (`jobfinder.py`) reads your resume, pulls jobs posted in the last 24 hours from several job boards, keeps the ones that match your titles, location and pay floor, scores them against your resume skills, writes a tailored one-page cover letter for each, and opens a ranked report.
- **Job Apply Helper** (`apply-helper/`) is an Edge/Chrome extension that fills job application forms from your saved profile, attaches your resume, and remembers your answers to recurring questions. See [apply-helper/README.md](apply-helper/README.md).

Nothing personal is stored in this repo. Your details live in files git ignores (`config.toml`, your resume, `output/`, `seen.json`) and in your browser's extension storage. API keys are only read from environment variables.

## Setup (Job Finder)

Needs Python 3.11 or newer.

```
pip install -r requirements.txt
copy config.example.toml config.toml        # macOS/Linux: cp config.example.toml config.toml
```

Then edit `config.toml`:

1. **`resume_path`**: put your resume in this folder as `resume.pdf` (or `.docx`/`.txt`), or give the full path to it.
2. **`[candidate]`**: your name and contact line for the cover letters.
3. **`[search]`**: the job titles you want, titles to exclude, and search terms.
4. **`[location]`**: `home` (e.g. `"Denver, Colorado"`) and `local_terms` (lowercase place names that count as local for on-site jobs). Set `remote_ok = false` to skip remote jobs.
5. **`[salary]`**: your minimum annual pay.
6. **`[targets]`**: companies you especially want. Their jobs come from any location, are always kept and get a ★ Target badge. The report lists them on their own **Targeted companies** tab, separate from **General search**. Each company is one JSearch request (needs `JSEARCH_API_KEY`) unless it's listed under `[targets.career_sites]`, which reads every open job straight from the company's Eightfold careers site.
   - `full_search` (`true`, `false`, or a list of company names): those companies aren't limited by posting date either. All their open jobs with a wanted title are listed on every run. Jobs you haven't seen before get a "New" badge and an automatic cover letter; the rest keep their Generate Cover Letter button.
   - Without full search, target jobs are limited to the last `max_age_hours` and shown once.
7. **`[letter]`**: your accomplishments, used to build cover letters when you don't have an Anthropic API key. Optional if you set `ANTHROPIC_API_KEY`.

Run it:

```
python jobfinder.py              # normal run
python jobfinder.py --hours 72   # widen the posting window
python jobfinder.py --top 20     # keep only the 20 best matches
python jobfinder.py --all        # include jobs already shown in earlier runs
python jobfinder.py --no-open    # don't open the report
```

## What it does

- **Filtering:** a job's title must match one of your `titles` and none of `exclude_titles`. On-site jobs are kept only if their location matches `local_terms`; remote jobs must be open to one of your `remote_regions`.
- **Scoring (0-100):** title fit, plus resume skills mentioned in the posting, plus freshness. The skill list is built into `jobfinder.py`; add your own under `[skills]`.
- **Pay filter:** drops jobs whose posted pay tops out under `min_annual` (hourly × 2,080). Jobs with no listed pay are kept unless `keep_unlisted = false`.
- **Cover letters:** each run creates `<folder>/YYYY-MM-DD/` with one `.docx` per match and the day's `_Job Matches.html`/`.csv`. With `ANTHROPIC_API_KEY`, Claude writes each letter from your resume. Without it, letters are assembled from your `[letter.themes]`, and stack gaps (e.g. the posting wants Kubernetes and your resume never mentions it) are named honestly. On Windows with Microsoft Word installed, each letter is checked to fit on one page and saved as a PDF; elsewhere you get the `.docx` only.
- **Generate Cover Letter button (Windows):** every job in the report has one, including matches past the `max_letters` cap. Clicking it writes that job's letter and PDF into the day's folder (or reuses the one already there) and opens the PDF in your default browser, in about a minute. The button is a `jobletter:` link. Each run registers `letter_button.py` as its handler for your Windows user (`HKCU\Software\Classes\jobletter`, no admin rights). The browser asks once before opening it. The job data comes from `<day>/_jobs.json`, which each run writes, so reports from before this feature don't have working buttons. Errors show in a message box and in `output/letter_button.log`.
- **Already seen:** `seen.json` remembers jobs already shown for 60 days. Delete it to reset.

## Sources

No key needed: RemoteOK, Remotive, Himalayas, and company career boards on Greenhouse, Lever and Ashby (add slugs under `[sources]`).

Also no key needed: Built In, Remote100k, Flexa and NoDesk. They have no API, so the script reads their listing pages (or NoDesk's RSS feed), only pages their robots.txt allows. It opens a job page only for postings that are new, have a wanted title and weren't shown before (at most `detail_limit` per site). It reads the schema.org JobPosting data there for the full description, location and pay. Turn each one off under `[sources]`. If a site changes its page layout, that source just returns nothing and the run continues.

Optional, each needs a free key in an **environment variable** (never put keys in `config.toml`):

| Source | Adds | Environment variables |
|---|---|---|
| [Adzuna](https://developer.adzuna.com) | Broad US listings, including on-site jobs near `home` | `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` |
| [USAJobs](https://developer.usajobs.gov) | Federal jobs | `USAJOBS_API_KEY`, `USAJOBS_EMAIL` |
| [JSearch](https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch) (RapidAPI) | LinkedIn, Indeed and Glassdoor postings; used for `[targets]` without a career site | `JSEARCH_API_KEY` |
| [Claude](https://console.anthropic.com) | Re-ranks the top matches against your resume and writes the cover letters | `ANTHROPIC_API_KEY` |

Set one on Windows with `setx NAME value` and open a new terminal; on macOS/Linux add `export NAME=value` to your shell profile.

JSearch budget: each `[jsearch]` query and each `[targets]` company is one request per run. The free tier is 200 requests a month, so keep it to about 6 per daily run.

## Privacy and security

- **Your data stays out of git.** `config.toml` (name, contact line, letter themes), your resume, `seen.json`, `output/`, `private/`, logs, `.env` files and every `.pdf`/`.docx` are in `.gitignore`. Start from `config.example.toml`. Before committing, search the diff for your name, email, phone and city.
- **API keys are environment variables only** (`JSEARCH_API_KEY`, `ANTHROPIC_API_KEY`, `ADZUNA_APP_ID`/`ADZUNA_APP_KEY`, `USAJOBS_API_KEY`/`USAJOBS_EMAIL`). Never put them in a config file.
- **Job boards are untrusted input.** Report links are limited to `http(s)`. CSV cells that start with `=`, `+`, `-` or `@` are stored as text, so Excel won't run them as formulas. Letter file names are stripped of path characters.
- **Sites without an API** are read politely: only pages their robots.txt allows, one listing page at a time, and job pages only for new, matching postings (capped by `detail_limit`).
- **The `jobletter:` link handler** can be started by any web page, but the browser asks first. It accepts only a date and a job key, checked strictly. It can only write a letter for a job already saved in that day's `_jobs.json` by your own run. To remove it, delete `HKCU\Software\Classes\jobletter`.
- **Cover letters and the report** are written to your own folder (`[cover_letters].folder`) and never uploaded anywhere.

## Run it daily (Windows Task Scheduler)

From this folder in PowerShell:

```powershell
$a = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PWD\run.ps1`""
$t = New-ScheduledTaskTrigger -Daily -At 8:00AM
Register-ScheduledTask -TaskName "Job Finder" -Action $a -Trigger $t -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable)
```

Remove it with `Unregister-ScheduledTask -TaskName "Job Finder"`. On macOS/Linux, use cron to run `python jobfinder.py --no-open` from this folder.
