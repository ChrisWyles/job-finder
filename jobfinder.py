"""Job Finder: parse a resume, pull jobs posted in the last N hours, score and report them.

Usage:
    (first time: copy config.example.toml to config.toml and fill it in)
    python jobfinder.py                # run with config.toml
    python jobfinder.py --hours 48     # override the posting window
    python jobfinder.py --no-open      # don't open the report
    python jobfinder.py --all          # include jobs already seen in earlier runs
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import os
import re
import shutil
import sys
import time
import tomllib
import urllib.parse
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "output"
SEEN_FILE = HERE / "seen.json"
UA = {"User-Agent": "job-finder/1.0 (personal job search script)"}
NOW = datetime.now(timezone.utc)

# Skills/tech vocabulary. Anything here that appears in the resume becomes a "resume skill";
# a job earns points for each resume skill its description mentions.
VOCAB = {
    "powershell": 3, "c#": 3, ".net": 3, "asp.net": 2, "azure": 3, "azure devops": 3, "ado": 1,
    "arm template": 2, "bicep": 2, "service fabric": 2, "entra": 2, "active directory": 2,
    "sql": 2, "kusto": 2, "kql": 2, "wireshark": 1, "windows server": 2, "windows": 1,
    "desired state configuration": 2, "dsc": 1, "ci/cd": 3, "pipelines": 2, "yaml": 1, "json": 1,
    "sre": 3, "site reliability": 3, "incident response": 2, "on-call": 2, "live site": 2,
    "slo": 1, "sla": 1, "monitoring": 2, "alerting": 2, "observability": 2, "automation": 2,
    "infrastructure as code": 2, "terraform": 2, "code signing": 3, "codesigning": 3, "pki": 3,
    "certificate": 2, "sbom": 3, "supply chain security": 3, "vulnerability": 2, "compliance": 2,
    "jit": 1, "rbac": 2, "least privilege": 2, "security": 2, "networking": 2, "cisco": 2,
    "ccnp": 2, "network administration": 2, "system administration": 2, "sysadmin": 2,
    "clearance": 2, "secret clearance": 3, "top secret": 2, "ts/sci": 2, "veteran": 1,
    "ai agents": 2, "llm": 1, "documentation": 1, "deployment": 2, "release": 1,
    "linux": 1, "git": 1, "github actions": 1, "kubernetes": 1, "docker": 1, "aws": 1,
}
ALIASES = {"azure dev ops": "azure devops", "codesigning": "code signing", "system administrator": "system administration"}
# Add your own terms/weights in config.toml [skills] (e.g. python = 3, kubernetes = 3).


@dataclass
class Job:
    source: str
    title: str
    company: str
    location: str
    url: str
    posted: datetime
    description: str = ""
    salary: str = ""
    remote: bool = False
    score: int = 0
    matched: list[str] = field(default_factory=list)
    ai_reason: str = ""
    pay_max: float | None = None   # best-guess annual top of the posted range, USD
    letter: str = ""               # path of the generated cover letter
    target: bool = False           # from a [targets] company (any location, always shown)
    is_new: bool = True            # False = a full-search target job already shown in an earlier run

    @property
    def key(self) -> str:
        return re.sub(r"\W+", "", f"{self.company}|{self.title}".lower())[:120] or self.url


# ---------------------------------------------------------------- helpers
def fetch_json(url: str, headers: dict | None = None, timeout: int = 30):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def strip_html(s: str | None) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def parse_time(v) -> datetime | None:
    if v in (None, ""):
        return None
    try:
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
            n = float(v)
            return datetime.fromtimestamp(n / 1000 if n > 1e12 else n, timezone.utc)
        s = str(v).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, OSError):
        return None


def log(msg: str):
    print(msg, flush=True)


# ---------------------------------------------------------------- resume
def read_resume(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        return "\n".join(p.extract_text() or "" for p in PdfReader(str(path)).pages)
    if path.suffix.lower() == ".docx":
        from docx import Document
        return "\n".join(p.text for p in Document(str(path)).paragraphs)
    return path.read_text(encoding="utf-8", errors="ignore")


def contains_term(text: str, term: str) -> bool:
    # word-ish boundary match that tolerates symbols like c#, .net, ci/cd
    return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text) is not None


def resume_skills(text: str, extra: dict | None = None) -> dict[str, int]:
    t = text.lower()
    for a, canon in ALIASES.items():
        t = t.replace(a, canon)
    vocab = {**VOCAB, **{k.lower(): int(v) for k, v in (extra or {}).items()}}
    return {k: w for k, w in vocab.items() if w > 0 and contains_term(t, k)}


# ---------------------------------------------------------------- sources
def src_remoteok(cfg) -> list[Job]:
    data = fetch_json("https://remoteok.com/api")
    return [Job("RemoteOK", d.get("position", ""), d.get("company", ""), d.get("location") or "Remote",
                d.get("url") or d.get("apply_url", ""), parse_time(d.get("epoch")) or NOW,
                strip_html(d.get("description")) + " " + " ".join(d.get("tags") or []),
                f"${d['salary_min']:,}-${d['salary_max']:,}" if d.get("salary_min") else "", True)
            for d in data if isinstance(d, dict) and d.get("position")]


def src_remotive(cfg) -> list[Job]:
    out = []
    for cat in ("devops", "software-dev"):
        data = fetch_json(f"https://remotive.com/api/remote-jobs?category={cat}&limit=300")
        out += [Job("Remotive", d["title"], d["company_name"], d.get("candidate_required_location") or "Remote",
                    d["url"], parse_time(d.get("publication_date")) or NOW, strip_html(d.get("description")),
                    d.get("salary", ""), True) for d in data.get("jobs", [])]
    return out


def src_himalayas(cfg) -> list[Job]:
    out = []
    for q in cfg["search"]["queries"]:
        data = fetch_json(f"https://himalayas.app/jobs/api/search?q={urllib.parse.quote(q)}&sort=recent")
        for d in data.get("jobs", []):
            locs = ", ".join(d.get("locationRestrictions") or []) or "Remote (anywhere)"
            cur = "$" if d.get("currency") in (None, "", "USD") else f"{d['currency']} "
            per = "/hr" if (d.get("salaryPeriod") or "").lower().startswith("hour") else ""
            sal = f"{cur}{d['minSalary']:,}{per}-{cur}{d.get('maxSalary') or d['minSalary']:,}{per}" if d.get("minSalary") else ""
            out.append(Job("Himalayas", d.get("title", ""), d.get("companyName", ""), f"Remote - {locs}",
                           d.get("applicationLink") or d.get("guid", ""), parse_time(d.get("pubDate")) or NOW,
                           strip_html(d.get("description") or d.get("excerpt")), sal, True))
    return out


def src_greenhouse(slug: str) -> list[Job]:
    data = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true")
    return [Job("Greenhouse", d["title"], d.get("company_name") or slug, (d.get("location") or {}).get("name", ""),
                d["absolute_url"], parse_time(d.get("first_published") or d.get("updated_at")) or NOW,
                strip_html(d.get("content"))) for d in data.get("jobs", [])]


def src_lever(slug: str) -> list[Job]:
    data = fetch_json(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    return [Job("Lever", d["text"], slug.title(), (d.get("categories") or {}).get("location", ""),
                d["hostedUrl"], parse_time(d.get("createdAt")) or NOW,
                d.get("descriptionPlain", "") + " " + " ".join(strip_html(l.get("content")) for l in d.get("lists", [])),
                remote=(d.get("workplaceType") == "remote")) for d in data]


def src_ashby(slug: str) -> list[Job]:
    data = fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true")
    out = []
    for d in data.get("jobs", []):
        if not d.get("isListed", True):
            continue
        comp = (d.get("compensation") or {}).get("compensationTierSummary") or ""
        out.append(Job("Ashby", d["title"], slug.title(), d.get("location", ""), d.get("jobUrl", ""),
                       parse_time(d.get("publishedAt")) or NOW, d.get("descriptionPlain", ""), comp,
                       bool(d.get("isRemote"))))
    return out


def src_adzuna(cfg) -> list[Job]:
    app_id, app_key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        return []
    out = []
    days = max(1, round(cfg["max_age_hours"] / 24))
    home, radius = cfg["location"].get("home", ""), cfg["location"].get("radius_miles", 40)
    for q in cfg["search"]["queries"]:
        for where in ("", home) if home else ("",):
            params = {"app_id": app_id, "app_key": app_key, "what": q, "max_days_old": days,
                      "results_per_page": 50, "sort_by": "date", "content-type": "application/json"}
            if where:
                params.update(where=where, distance=round(radius * 1.609))
            else:
                params["what_or"] = "remote"
            data = fetch_json("https://api.adzuna.com/v1/api/jobs/us/search/1?" + urllib.parse.urlencode(params))
            for d in data.get("results", []):
                loc = (d.get("location") or {}).get("display_name", "")
                desc = strip_html(d.get("description"))
                sal = f"${int(d['salary_min']):,}-${int(d.get('salary_max') or 0):,}" if d.get("salary_min") else ""
                out.append(Job("Adzuna", strip_html(d.get("title")), (d.get("company") or {}).get("display_name", ""),
                               loc, d.get("redirect_url", ""), parse_time(d.get("created")) or NOW, desc, sal,
                               "remote" in (desc + loc + d.get("title", "")).lower()))
    return out


def src_usajobs(cfg) -> list[Job]:
    key, email = os.environ.get("USAJOBS_API_KEY"), os.environ.get("USAJOBS_EMAIL")
    if not (key and email):
        return []
    hdr = {"Host": "data.usajobs.gov", "User-Agent": email, "Authorization-Key": key}
    out = []
    days = max(1, round(cfg["max_age_hours"] / 24))
    home, radius = cfg["location"].get("home", ""), cfg["location"].get("radius_miles", 40)
    for q in cfg["search"]["queries"]:
        for extra in [{"RemoteIndicator": "True"}] + ([{"LocationName": home, "Radius": radius}] if home else []):
            params = {"Keyword": q, "DatePosted": days, "ResultsPerPage": 100, **extra}
            data = fetch_json("https://data.usajobs.gov/api/search?" + urllib.parse.urlencode(params), hdr)
            for item in data.get("SearchResult", {}).get("SearchResultItems", []):
                d = item["MatchedObjectDescriptor"]
                pay = (d.get("PositionRemuneration") or [{}])[0]
                per = "/hr" if pay.get("RateIntervalCode") == "PH" else ""
                sal = f"${float(pay.get('MinimumRange', 0)):,.2f}{per}-${float(pay.get('MaximumRange', 0)):,.2f}{per}" if pay else ""
                desc = d.get("QualificationSummary", "") + " " + " ".join(
                    (d.get("UserArea", {}).get("Details", {}) or {}).get("MajorDuties", []) or [])
                out.append(Job("USAJobs", d["PositionTitle"], d.get("OrganizationName", ""),
                               d.get("PositionLocationDisplay", ""), d.get("PositionURI", ""),
                               parse_time(d.get("PublicationStartDate")) or NOW, desc, sal,
                               "RemoteIndicator" in extra))
    return out


def src_jsearch(cfg) -> list[Job]:
    key = os.environ.get("JSEARCH_API_KEY")
    if not key:
        return []
    hdr = {"X-RapidAPI-Key": key, "X-RapidAPI-Host": "jsearch.p.rapidapi.com"}
    js = cfg.get("jsearch", {})
    # Each entry is one API request; the free tier allows ~200/month, so keep the daily total around 5-6.
    searches = [(q, True) for q in js.get("remote_queries", [])]
    searches += [(q, False) for q in js.get("local_queries", [])]
    searches += [(c, True) for c in js.get("companies", [])]
    tg = cfg.get("targets", {})
    sites = tg.get("career_sites", {})
    searches += [(c, None) for c in tg.get("companies", []) if c not in sites]  # None = targeted: any location
    full = full_search_names(cfg)
    out = []
    for q, remote in searches:
        window = tg.get("max_age_hours", 72) if remote is None else cfg["max_age_hours"]
        date = "all" if remote is None and q in full else \
            "today" if window <= 24 else "3days" if window <= 72 else "week"
        params = {"query": q, "date_posted": date, "num_pages": 1, "country": "us"}
        if remote:
            params["work_from_home"] = "true"
        data = fetch_json("https://jsearch.p.rapidapi.com/search-v2?" + urllib.parse.urlencode(params), hdr, timeout=90)  # JSearch is often slow
        for d in (data.get("data") or {}).get("jobs", []):
            loc = ", ".join(x for x in (d.get("job_city"), d.get("job_state")) if x) or "USA"
            per = "/hr" if (d.get("job_salary_period") or "").upper() == "HOUR" else ""
            sal = f"${d['job_min_salary']:,.2f}{per}-${d.get('job_max_salary') or d['job_min_salary']:,.2f}{per}" if d.get("job_min_salary") else ""
            out.append(Job(f"JSearch/{d.get('job_publisher', '')}", d.get("job_title", ""), d.get("employer_name", ""),
                           ("Remote - " if d.get("job_is_remote") else "") + loc, d.get("job_apply_link", ""),
                           parse_time(d.get("job_posted_at_datetime_utc")) or NOW, d.get("job_description", ""),
                           sal, bool(d.get("job_is_remote"))))
    return out


# ---------------------------------------------------------------- job boards read from their web pages
# Built In, Remote100k, Flexa and NoDesk have no public API. Each run reads their listing pages (or RSS feed), which
# their robots.txt allows, then opens the job page only for postings that are new enough, have a wanted title and
# weren't shown before, and reads the schema.org JobPosting data those pages publish for search engines.
def fetch_text(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={**UA, "Accept": "text/html,application/xhtml+xml,application/xml"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode(r.headers.get_content_charset() or "utf-8", errors="replace")


def ld_jobposting(page: str) -> dict:
    """The schema.org JobPosting object embedded in a job page, or {}."""
    for m in re.finditer(r"<script[^>]*application/ld(?:\+|&#x2B;|&#43;)json[^>]*>(.*?)</script>", page, re.S | re.I):
        try:
            stack = [json.loads(m.group(1).strip())]
        except ValueError:
            continue
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack += d
            elif isinstance(d, dict):
                t = d.get("@type")
                if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
                    return d
                if isinstance(d.get("@graph"), list):
                    stack += d["@graph"]
    return {}


def ld_location(d: dict) -> str:
    def names(x) -> list[str]:
        out = []
        for e in x if isinstance(x, list) else [x] if x else []:
            if isinstance(e, str):
                out.append(e)
            elif isinstance(e, dict):
                a = e.get("address") if isinstance(e.get("address"), dict) else {}
                c = a.get("addressCountry")
                c = c.get("name") if isinstance(c, dict) else c
                parts = [str(v) for v in (a.get("addressLocality"), a.get("addressRegion"), c) if v]
                if parts:
                    out.append(", ".join(parts))
                elif e.get("name"):
                    out.append(str(e["name"]))
        return out
    if "TELECOMMUTE" in str(d.get("jobLocationType", "")).upper():
        req = names(d.get("applicantLocationRequirements"))
        return "Remote - " + " / ".join(req) if req else "Remote"
    return " / ".join(names(d.get("jobLocation")))


def ld_salary(d: dict) -> str:
    b = d.get("baseSalary")
    if not isinstance(b, dict):
        return ""
    v = b.get("value") if isinstance(b.get("value"), dict) else {"value": b.get("value")}
    try:
        lo = float(v.get("minValue") or v.get("value") or 0)
        hi = float(v.get("maxValue") or lo)
    except (TypeError, ValueError):
        return ""
    if not lo and not hi:
        return ""
    unit = str(v.get("unitText") or b.get("unitText") or "").upper()
    per = "/hr" if unit.startswith("HOUR") else ""
    cur = str(b.get("currency") or "USD").upper()
    cur = "$" if cur == "USD" else f"{cur} "   # only "$" amounts count toward the pay filter
    fmt = (lambda n: f"{n:,.2f}") if per else (lambda n: f"{n:,.0f}")
    return f"{cur}{fmt(lo)}{per}-{cur}{fmt(hi)}{per}"


def add_details(jobs: list[Job], cfg, use_date: bool = True) -> list[Job]:
    """Open the job page of postings that can make the report and fill in description, location, pay and date."""
    seen = {}
    if cfg.get("hide_seen") and not cfg.get("_show_all") and SEEN_FILE.exists():
        seen = json.loads(SEEN_FILE.read_text())
    cutoff = NOW - timedelta(hours=cfg["max_age_hours"])

    def wanted(j: Job) -> bool:
        if j.key in seen or j.posted < cutoff:
            return False
        return target_title_ok(j, cfg) if is_target(j, cfg) else title_ok(j, cfg)

    def detail(j: Job):
        try:
            d = ld_jobposting(fetch_text(j.url))
        except Exception:
            return   # keep what the listing said
        if not d:
            return
        j.description = strip_html(d.get("description")) or j.description
        j.location = ld_location(d) or j.location
        j.remote = j.remote or j.location.lower().startswith("remote")
        j.salary = j.salary or ld_salary(d)
        posted = parse_time(d.get("datePosted"))
        if use_date and posted and "T" in str(d.get("datePosted")):
            j.posted = posted   # a bare date is less exact than what the listing said

    todo = [j for j in jobs if wanted(j)][: cfg["sources"].get("detail_limit", 40)]
    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(detail, todo))
    return jobs


def ago(text: str) -> datetime:
    """'4 Days Ago', '13 Hours Ago', 'Yesterday' -> a time."""
    t = text.lower()
    m = re.search(r"(\d+)\s*(minute|hour|day|week|month)", t)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        return NOW - timedelta(minutes=n) if unit == "minute" else NOW - timedelta(
            hours=n * {"hour": 1, "day": 24, "week": 168, "month": 720}[unit])
    return NOW - timedelta(days=1) if "yesterday" in t else NOW


def src_builtin(cfg) -> list[Job]:
    s = cfg["sources"]
    hours = cfg["max_age_hours"]
    days = 1 if hours <= 24 else 3 if hours <= 72 else 7 if hours <= 168 else 30
    out, ids = [], set()
    for cat in s.get("builtin_categories", ["dev-engineering"]):
        for page in range(1, s.get("builtin_pages", 10) + 1):
            # Category pages with a date filter; Built In's robots.txt disallows its ?search= pages.
            url = f"https://builtin.com/jobs/remote/{cat}?daysSinceUpdated={days}" + (f"&page={page}" if page > 1 else "")
            cards = fetch_text(url).split('data-id="job-card"')[1:]
            new = 0
            for c in cards:
                c = c.split("data-id=\"job-card\"")[0]
                link = re.search(r'<a href="(/job/[^"]+/(\d+))"[^>]*data-id="job-card-title"[^>]*>(.*?)</a>', c, re.S)
                if not link or link.group(2) in ids:
                    continue
                ids.add(link.group(2))
                new += 1
                company = re.search(r'data-id="company-title"[^>]*>\s*<span[^>]*>(.*?)</span>', c, re.S)
                age = re.search(r'fa-clock[^>]*></i>\s*([^<]+)<', c)
                where = re.search(r'fa-house-building[^>]*></i>\s*</div>\s*<span[^>]*>([^<]+)<', c)
                locs = re.search(r'fa-location-dot[^>]*></i>\s*</div>\s*(?:<div[^>]*>\s*)?<span([^>]*)>([^<]+)<', c)
                pay = re.search(r'fa-sack-dollar[^>]*></i>\s*</div>\s*<span[^>]*>([^<]+)<', c)
                loc = ""
                if locs:
                    tip = re.search(r'data-bs-title="([^"]*)"', locs.group(1))
                    loc = " / ".join(x.strip() for x in re.findall(r">([^<]+)<", html.unescape(tip.group(1)))) if tip \
                        else locs.group(2).strip()
                sal = ""
                if pay and re.search(r"\d", pay.group(1)):
                    p = pay.group(1).strip()
                    sal = re.sub(r"(\d[\d,.]*)\s*([kK]?)", lambda m: f"${m.group(1)}{m.group(2).lower()}", p.split(" ")[0])
                    sal += "/hr" if "hour" in p.lower() else ""
                remote = "remote" in (where.group(1).lower() if where else "remote")
                drop = c.split('id="drop-data-', 1)
                desc = strip_html(drop[1]) if len(drop) > 1 else ""
                out.append(Job("Built In", strip_html(link.group(3)), strip_html(company.group(1)) if company else "",
                               ("Remote - " if remote else "") + (loc or "USA"), "https://builtin.com" + link.group(1),
                               ago(age.group(1)) if age else NOW, desc, sal, remote))
            if not new:
                break
    return add_details(out, cfg, use_date=False)


def src_remote100k(cfg) -> list[Job]:
    out = []
    for cat in cfg["sources"].get("remote100k_categories", ["engineering"]):
        page = fetch_text(f"https://remote100k.com/remote-jobs/{cat}")
        for m in re.finditer(r'<a href="(/remote-job/[^"]+)" data-days="(\d+)"[^>]*>(.*?)</a>', page, re.S):
            card = m.group(3)
            title = re.search(r"<h3[^>]*>(.*?)</h3>", card, re.S)
            company = re.search(r'alt="([^"]+?) logo"', card)
            pay = re.search(r"</i>\s*([^<]*\d[^<]*)</div>", card)
            where = re.search(r"</i>\s*(Remote[^<]*)</span>", card)
            loc = re.sub(r"[\U0001F1E6-\U0001F1FF\U0001F300-\U0001FAFF]", "", where.group(1)) if where else "Remote"
            loc = re.sub(r"\s+", " ", loc).strip()
            out.append(Job("Remote100k", strip_html(title.group(1)) if title else "",
                           html.unescape(company.group(1)) if company else "", loc, "https://remote100k.com" + m.group(1),
                           NOW - timedelta(days=int(m.group(2))), "", strip_html(pay.group(1)) if pay else "", True))
    return add_details([j for j in out if j.title], cfg)


def src_flexa(cfg) -> list[Job]:
    out, ids = [], set()
    for page in range(1, cfg["sources"].get("flexa_pages", 2) + 1):
        html_ = fetch_text("https://flexa.careers/jobs/categories/jobs-remote-us" + (f"?page={page}" if page > 1 else ""))
        for c in html_.split('data-type="flex-card" data-company')[1:]:
            c = re.sub(r"<svg.*?</svg>", "", c[:8000], flags=re.S)
            h = re.search(r'<h2[^>]*><a [^>]*href="(/jobs/[^"]+-([0-9a-f]{24}))"[^>]*>(.*?)</a></h2>(.*?)</section>', c, re.S)
            if not h or h.group(2) in ids:
                continue
            ids.add(h.group(2))
            company = re.search(r'href="/companies/[^"]+"[^>]*>(.*?)</a>', c, re.S)
            info = [strip_html(x) for x in re.findall(r"<div[^>]*>(.*?)</div>", h.group(4), re.S)]
            info = [x for x in info if x]
            # Flexa job ids are MongoDB ObjectIds, whose first 8 hex digits are the creation time.
            posted = datetime.fromtimestamp(int(h.group(2)[:8], 16), timezone.utc)
            out.append(Job("Flexa", strip_html(h.group(3)), strip_html(company.group(1)) if company else "",
                           "Remote - United States", "https://flexa.careers" + h.group(1), posted, "",
                           info[1] if len(info) > 1 else "", True))
    return add_details(out, cfg)


def src_nodesk(cfg) -> list[Job]:
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    out, urls = [], set()
    for feed in ("https://nodesk.co/remote-jobs/index.xml", "https://nodesk.co/remote-jobs/engineering/index.xml"):
        for item in ET.fromstring(fetch_text(feed)).iter("item"):
            url = (item.findtext("link") or "").strip()
            if not url or url in urls:
                continue
            urls.add(url)
            title, _, company = strip_html(item.findtext("title")).rpartition(" at ")   # "Engineer at Company"
            if not title:
                title, company = company, ""
            try:
                posted = parsedate_to_datetime(item.findtext("pubDate") or "")
            except (TypeError, ValueError):
                posted = NOW
            out.append(Job("NoDesk", title, company, "Remote", url, posted,
                           strip_html(item.findtext("description")), "", True))
    return add_details([j for j in out if j.title], cfg, use_date=False)


def short_locations(locs: list[str], n: int = 3) -> str:
    """'Austin, Texas, United States of America' x 20 -> 'Austin, Texas / Dallas, Texas / Tampa, Florida + 17 more'."""
    out = []
    for l in locs:
        l = re.sub(r",\s*(United States of America|United States|USA|US)$", "", l.strip())
        if l and l.lower() not in (x.lower() for x in out):
            out.append(l)
    return " / ".join(out[:n]) + (f" + {len(out) - n} more" if len(out) > n else "")


def src_eightfold(company: str, site: dict, cfg) -> list[Job]:
    """Every open job on an Eightfold careers site (e.g. careers.example.com), via the search API its robots.txt allows."""
    host, domain = site["host"], site["domain"]
    base = f"https://{host}/api/pcsx"
    full = company in full_search_names(cfg)
    cutoff = NOW - timedelta(hours=cfg.get("targets", {}).get("max_age_hours", 72))
    out, start = [], 0
    while start < 3000:   # safety stop
        q = urllib.parse.urlencode({"domain": domain, "query": "", "location": "", "start": start, "sort_by": "timestamp"})
        page = (fetch_json(f"{base}/search?{q}").get("data") or {}).get("positions") or []
        if not page:
            break
        for d in page:
            out.append(Job(f"{company} careers", d.get("name", ""), company, short_locations(d.get("locations") or []),
                           f"https://{host}{d.get('positionUrl', '')}", parse_time(d.get("postedTs")) or NOW,
                           "", "", d.get("workLocationOption") == "remote"))
        start += len(page)
        if not full and all((parse_time(d.get("postedTs")) or NOW) < cutoff for d in page):
            break   # newest first: the rest are older than the window
        time.sleep(0.25)   # be gentle: this is one request per 10 jobs

    def detail(j: Job):
        try:
            pid = j.url.rstrip("/").rsplit("/", 1)[-1]
            d = fetch_json(f"{base}/position_details?" + urllib.parse.urlencode(
                {"position_id": pid, "domain": domain, "hl": "en"})).get("data") or {}
            j.description = strip_html(d.get("jobDescription")) or j.description
        except Exception:
            pass
    todo = [j for j in out if target_title_ok(j, cfg)][: cfg["sources"].get("detail_limit", 40)]
    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(detail, todo))
    return out


def gather(cfg) -> list[Job]:
    s = cfg["sources"]
    tasks = []
    for company, site in cfg.get("targets", {}).get("career_sites", {}).items():
        if site.get("type") == "eightfold":
            tasks.append((f"{company} careers", (lambda c=company, st=site: src_eightfold(c, st, cfg))))
    for name, fn in (("builtin", src_builtin), ("remote100k", src_remote100k), ("flexa", src_flexa),
                     ("nodesk", src_nodesk)):
        if s.get(name):
            tasks.append((name, (lambda f=fn: f(cfg))))
    if s.get("remoteok"):
        tasks.append(("RemoteOK", lambda: src_remoteok(cfg)))
    if s.get("remotive"):
        tasks.append(("Remotive", lambda: src_remotive(cfg)))
    if s.get("himalayas"):
        tasks.append(("Himalayas", lambda: src_himalayas(cfg)))
    for fn, kind in ((src_greenhouse, "greenhouse"), (src_lever, "lever"), (src_ashby, "ashby")):
        for slug in s.get(kind, []):
            tasks.append((f"{kind}:{slug}", (lambda f=fn, sl=slug: f(sl))))
    tasks += [("Adzuna", lambda: src_adzuna(cfg)), ("USAJobs", lambda: src_usajobs(cfg)),
              ("JSearch", lambda: src_jsearch(cfg))]

    jobs: list[Job] = []

    def run(t):
        name, fn = t
        try:
            return name, fn(), None
        except Exception as e:  # one dead source should never kill the run
            return name, [], e

    with ThreadPoolExecutor(max_workers=12) as ex:
        for name, got, err in ex.map(run, tasks):
            if err:
                log(f"  ! {name}: {err}")
            elif got:
                log(f"  {name}: {len(got)} postings")
            jobs += got
    return jobs


# ---------------------------------------------------------------- pay
PAY_RE = re.compile(
    r"\$\s?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*([kK])?\b"
    r"(?:\s*(?:/|per|an|a)\s*(hr|hour|hourly|yr|year|annum|annually))?")


def annual_amounts(text: str, structured: bool) -> list[float]:
    """Dollar amounts in text, converted to annual USD. `structured` = a salary field, not free text."""
    out = []
    for num, k, unit in PAY_RE.findall(text or ""):
        n = float(num.replace(",", ""))
        if k:
            n *= 1000
        if unit and unit.startswith("h"):
            n *= 2080
        elif n < 1000 and not k:
            if not (structured and n < 500):
                continue  # "$50 stipend" etc. in free text
            n *= 2080      # bare small numbers in a salary field are hourly
        if 30_000 <= n <= 1_000_000:
            out.append(n)
    return out


def estimate_pay(j: Job) -> None:
    amounts = annual_amounts(j.salary, True) or annual_amounts(j.description, False)
    j.pay_max = max(amounts) if amounts else None
    if not j.salary and amounts:
        lo = min(amounts)
        j.salary = f"${lo/1000:.0f}k-${j.pay_max/1000:.0f}k" if lo != j.pay_max else f"${lo/1000:.0f}k"


# ---------------------------------------------------------------- filter & score
def location_ok(j: Job, cfg) -> bool:
    loc = cfg["location"]
    text = j.location.lower()
    is_remote = j.remote or "remote" in text or "anywhere" in text
    if any(t in text for t in loc["local_terms"]):
        return True
    if not (is_remote and loc["remote_ok"]):
        return False
    restriction = re.sub(r"remote\s*[-:(]?", "", text).strip(" -()")
    if not restriction or restriction in ("anywhere", "remote"):
        return True
    # Compare region-by-region so "Virgin Islands, U.S." or the country Georgia don't count as the US.
    entries = [e.strip(" .()") for e in re.split(r"[,;/|]| or ", restriction) if e.strip(" .()")]
    regions = [r.lower() for r in loc["remote_regions"]]
    return any(e == r or e.startswith(r + " ") or e.startswith(r + ":") or e.endswith(" " + r)
               for e in entries for r in regions)


def is_target(j: Job, cfg) -> bool:
    norm = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
    tg = cfg.get("targets", {})
    return any(norm(c) in norm(j.company) for c in tg.get("companies", []) + tg.get("match_names", []))


def target_title_ok(j: Job, cfg) -> bool:
    tg = cfg["targets"]
    t = f" {j.title.lower()} "
    if any(x in t for x in tg.get("exclude_titles", [])):
        return False
    return any(x in t for x in cfg["search"]["titles"] + tg.get("extra_titles", []))


def full_search_names(cfg) -> list[str]:
    """[targets].full_search: true = every target company, false = none, or a list of company names."""
    tg = cfg.get("targets", {})
    fs = tg.get("full_search", False)
    return list(tg.get("companies", [])) if fs is True else list(fs) if isinstance(fs, list) else []


def is_full_search(j: Job, cfg) -> bool:
    """A job from a full-search company: shown from any location, any posting date, on every run."""
    norm = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
    co = norm(j.company)
    names = [norm(m) for m in cfg.get("targets", {}).get("match_names", [])]
    for c in map(norm, full_search_names(cfg)):
        if c and (c in co or any(m and m in c and m in co for m in names)):
            return True
    return False


def title_ok(j: Job, cfg) -> bool:
    if any(c in j.company.lower() for c in cfg["search"].get("exclude_companies", [])):
        return False
    t = f" {j.title.lower()} "
    if any(x in t for x in cfg["search"]["exclude_titles"]):
        return False
    return any(x in t for x in cfg["search"]["titles"])


def score(j: Job, skills: dict[str, int], cfg) -> None:
    t = j.title.lower()
    title_hits = [x for x in cfg["search"]["titles"] if x in t]
    core = cfg["search"].get("core_titles", [])   # your favorite titles score higher than other title matches
    title_pts = 30 if any(c in t for c in core) else 18 if title_hits else 0
    desc = f"{j.title} {j.description}".lower()
    for a, canon in ALIASES.items():
        desc = desc.replace(a, canon)
    j.matched = sorted((k for k in skills if contains_term(desc, k)), key=lambda k: -skills[k])
    skill_pts = min(60, sum(skills[k] * 3 for k in j.matched))
    fresh_pts = 10 if (NOW - j.posted) <= timedelta(hours=12) else 5
    boost = cfg.get("targets", {}).get("score_boost", 15) if j.target else 0
    j.score = min(100, title_pts + skill_pts + fresh_pts + boost)


# ---------------------------------------------------------------- optional Claude re-ranking
def ai_rerank(jobs: list[Job], resume_text: str, cfg) -> None:
    if not cfg["ai"].get("enabled") or not os.environ.get("ANTHROPIC_API_KEY") or not jobs:
        return
    try:
        import anthropic
    except ImportError:
        log("  (pip install anthropic to enable AI re-ranking)")
        return
    top = jobs[: cfg["ai"]["top_n"]]
    listing = "\n\n".join(
        f"<job id=\"{i}\">\nTitle: {j.title}\nCompany: {j.company}\nLocation: {j.location}\n"
        f"Description: {j.description[:2500]}\n</job>" for i, j in enumerate(top))
    schema = {
        "type": "object",
        "properties": {"ratings": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": {"type": "integer"}, "fit": {"type": "integer"}, "reason": {"type": "string"}},
            "required": ["id", "fit", "reason"], "additionalProperties": False}}},
        "required": ["ratings"], "additionalProperties": False,
    }
    prompt = (
        "You are screening job postings for a candidate. Rate how well each job fits the candidate's resume "
        "from 0-100: weigh required skills and years of experience they actually have, seniority match, and "
        "obvious dealbreakers (required stack they lack, clearance they don't hold, wrong domain). Be honest: "
        "a stretch is fine, but don't inflate. Give a one-sentence reason naming the strongest match and the "
        "biggest gap.\n\n<resume>\n" + resume_text + "\n</resume>\n\n<jobs>\n" + listing + "\n</jobs>")
    try:
        client = anthropic.Anthropic()
        resp = client.beta.messages.create(
            model=cfg["ai"]["model"],
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": prompt}],
        )
        if resp.stop_reason == "refusal":
            log("  ! Claude declined the ranking request; keeping keyword scores")
            return
        text = next(b.text for b in resp.content if b.type == "text")
        for r in json.loads(text)["ratings"]:
            if 0 <= r["id"] < len(top):
                j = top[r["id"]]
                j.score = round(0.7 * r["fit"] + 0.3 * j.score)
                j.ai_reason = r["reason"]
        log(f"  Claude re-ranked {len(top)} jobs")
    except anthropic.AuthenticationError:
        log("  ! ANTHROPIC_API_KEY was rejected; keeping keyword scores")
    except anthropic.RateLimitError:
        log("  ! Claude rate limited; keeping keyword scores")
    except anthropic.APIStatusError as e:
        log(f"  ! Claude API error {e.status_code}: {e.message}; keeping keyword scores")
    except anthropic.APIConnectionError:
        log("  ! Could not reach the Claude API; keeping keyword scores")


# ---------------------------------------------------------------- output
def age(dt: datetime) -> str:
    h = (NOW - dt).total_seconds() / 3600
    if h < 1:
        return f"{max(0, int(h * 60))}m ago"
    if h <= 48:
        return f"{int(h)}h ago"
    d = int(h // 24)   # past 48 hours, whole days read better ("12 days ago", not "290h ago")
    return f"{d} days ago"


def safe_url(url: str) -> str:
    """Job links come from job boards: only http(s) links go in the report (never javascript: or file:)."""
    return url if re.match(r"https?://", url or "", re.I) else "#"


def csv_cell(v):
    """Text from job boards starting with = + - @ would run as an Excel formula; store it as plain text."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def csv_value(v: str) -> str:
    """Undo csv_cell when an earlier CSV of the same day is read back."""
    return v[1:] if isinstance(v, str) and v[:1] == "'" and v[1:2] in ("=", "+", "-", "@", "\t", "\r") else v


def write_report(jobs: list[Job], skills: dict[str, int], cfg, total: int, day_dir: Path | None = None) -> Path:
    OUT.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    # A second run on the same day adds to that day's report instead of replacing it.
    prior_csv = day_dir / "_Job Matches.csv" if day_dir else None
    if prior_csv and prior_csv.exists():
        have = {j.key for j in jobs}
        with prior_csv.open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                r = {k: csv_value(v) for k, v in r.items()}
                old = Job(r["source"], r["title"], r["company"], r["location"], r["url"],
                          datetime.fromisoformat(r["posted_utc"]), salary=r["salary"], score=int(r["score"] or 0),
                          matched=[m for m in r["matched_skills"].split("; ") if m], ai_reason=r["ai_reason"],
                          letter=r["cover_letter"], target=r.get("target") == "1", is_new=r.get("new", "1") == "1")
                if old.key not in have:
                    jobs.append(old)
                    have.add(old.key)
        jobs.sort(key=lambda j: -j.score)
    csv_path = OUT / f"jobs_{stamp}.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["score", "title", "company", "location", "posted_utc", "salary", "source", "url", "matched_skills",
                    "ai_reason", "cover_letter", "target", "new"])
        for j in jobs:
            w.writerow([csv_cell(x) for x in (j.score, j.title, j.company, j.location, j.posted.isoformat(), j.salary,
                        j.source, j.url, "; ".join(j.matched), j.ai_reason, j.letter, int(j.target), int(j.is_new))])

    def row(j: Job) -> str:
        e = html.escape
        cls = "hi" if j.score >= 70 else "mid" if j.score >= 45 else "lo"
        chips = "".join(f"<span class=chip>{e(m)}</span>" for m in j.matched[:10])
        reason = f"<div class=reason>{e(j.ai_reason)}</div>" if j.ai_reason else ""
        sal = f" · <b>{e(j.salary)}</b>" if j.salary else " · <i>pay not listed</i>"
        links = []
        if day_dir and re.fullmatch(r"\w{1,120}", j.key):
            # jobletter: links run letter_button.py (registered by register_letter_button), which writes the
            # letter + PDF for this job and opens the PDF in the default browser.
            q = urllib.parse.urlencode({"day": day_dir.name, "key": j.key})
            links.append(f"<a class=btn href='jobletter:make?{e(q)}' onclick=\"letterClick(this)\">Generate Cover Letter</a>")
        if j.letter:
            links.append(f"<a class=small href='{e(Path(j.letter).as_uri())}'>Cover letter (.docx)</a>")
        letter = f"<div class=letter>{' '.join(links)}</div>" if links else ""
        return (f"<article><div class='score {cls}'>{j.score}</div><div class=body>"
                f"{'<span class=tgt>★ Target</span> ' if j.target else ''}"
                f"{'<span class=new>New</span> ' if j.target and j.is_new and is_full_search(j, cfg) else ''}"
                f"<a href='{e(safe_url(j.url))}' target=_blank rel=noopener>{e(j.title)}</a>"
                f"<div class=meta>{e(j.company)} · {e(j.location)}{sal} · {age(j.posted)} · {e(j.source)}</div>"
                f"{reason}<div class=chips>{chips}</div>{letter}</div></article>")

    targeted = [j for j in jobs if j.target]
    general = [j for j in jobs if not j.target]
    tg = cfg.get("targets", {})
    full = full_search_names(cfg)
    partial = [c for c in tg.get("companies", []) if c not in full]
    target_note = "Any location. " + "; ".join(
        ([f"All open jobs (any posting date) from {', '.join(full)}"] if full else []) +
        ([f"posted in the last {tg.get('max_age_hours', 72)}h from {', '.join(partial)}"] if partial else [])) + "."
    page = f"""<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>Job Matches {stamp[:10]}</title>
<style>
:root{{--bg:#f6f7f9;--card:#fff;--fg:#1b1f24;--mute:#5d6672;--line:#e3e6ea;--acc:#2457c5;--hi:#1f8a4c;--mid:#b7791f;--lo:#8a94a3}}
@media (prefers-color-scheme:dark){{:root{{--bg:#111418;--card:#1a1e24;--fg:#e8ebef;--mute:#9aa3ae;--line:#2a3038;--acc:#7aa2ff;--hi:#4cc27f;--mid:#e0a84a;--lo:#7d8794}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,Segoe UI,sans-serif}}
main{{max-width:900px;margin:0 auto;padding:24px 16px}}
h1{{font-size:22px;margin:0 0 4px}} .sub{{color:var(--mute);margin-bottom:18px}}
article{{display:flex;gap:14px;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;margin-bottom:10px}}
.score{{flex:0 0 46px;height:46px;border-radius:8px;display:grid;place-items:center;font-weight:700;color:#fff}}
.hi{{background:var(--hi)}} .mid{{background:var(--mid)}} .lo{{background:var(--lo)}}
.body{{min-width:0}} a{{color:var(--acc);font-weight:600;text-decoration:none;font-size:16px}} a:hover{{text-decoration:underline}}
.meta{{color:var(--mute);font-size:13px;margin-top:2px}} .reason{{margin-top:6px;font-size:14px}}
.letter{{margin-top:8px;display:flex;align-items:center;gap:12px}} a.small{{font-size:13px;font-weight:500}}
a.btn{{font-size:13px;font-weight:600;color:#fff;background:var(--acc);border-radius:6px;padding:4px 10px}}
a.btn:hover{{text-decoration:none;filter:brightness(1.1)}} a.btn.busy{{background:var(--lo)}} .meta b{{color:var(--fg);font-weight:600}}
.tgt{{font-size:12px;font-weight:700;color:#fff;background:#7b3fc4;border-radius:4px;padding:1px 6px;margin-right:4px}}
.new{{font-size:12px;font-weight:700;color:#fff;background:var(--hi);border-radius:4px;padding:1px 6px;margin-right:4px}}
.tabs{{display:flex;gap:4px;border-bottom:1px solid var(--line);margin-bottom:14px}}
.tabs button{{font:inherit;font-weight:600;color:var(--mute);background:none;border:0;border-bottom:3px solid transparent;padding:8px 14px;cursor:pointer}}
.tabs button[aria-selected=true]{{color:var(--fg);border-bottom-color:var(--acc)}}
.tab-note{{color:var(--mute);font-size:13px;margin:-4px 0 12px}}
.chips{{margin-top:6px;display:flex;flex-wrap:wrap;gap:4px}} .chip{{font-size:12px;padding:1px 8px;border-radius:99px;border:1px solid var(--line);color:var(--mute)}}
</style>
<script>
function letterClick(a){{a.classList.add('busy');a.textContent='Writing letter... the PDF opens in about a minute';
setTimeout(function(){{a.classList.remove('busy');a.textContent='Generate Cover Letter';}},90000);}}
function showTab(id){{document.querySelectorAll('.tabs button').forEach(function(b){{b.setAttribute('aria-selected',b.dataset.tab===id);}});
document.querySelectorAll('section[data-tab]').forEach(function(s){{s.hidden=s.dataset.tab!==id;}});history.replaceState(null,'','#'+id);}}
document.addEventListener('DOMContentLoaded',function(){{showTab(location.hash==='#general'?'general':'targeted');}});
</script></head><body><main>
<h1>{len(jobs)} job matches</h1>
<div class=sub>Pay ≥ ${cfg['salary']['min_annual']:,} or not listed · scanned {total} postings · {datetime.now():%b %d, %Y %I:%M %p}<br>
Resume skills used: {html.escape(', '.join(sorted(skills)))}</div>
<nav class=tabs role=tablist>
<button role=tab data-tab=targeted onclick="showTab('targeted')">Targeted companies ({len(targeted)})</button>
<button role=tab data-tab=general onclick="showTab('general')">General search ({len(general)})</button>
</nav>
<section data-tab=targeted><div class=tab-note>{html.escape(target_note)}</div>
{''.join(row(j) for j in targeted) or '<p>No target-company matches.</p>'}</section>
<section data-tab=general hidden><div class=tab-note>Posted in the last {cfg['max_age_hours']}h, remote or near home, new since earlier runs.</div>
{''.join(row(j) for j in general) or '<p>No new matches this run.</p>'}</section>
</main></body></html>"""
    html_path = OUT / f"jobs_{stamp}.html"
    html_path.write_text(page, encoding="utf-8")
    (OUT / "latest.html").write_text(page, encoding="utf-8")
    if day_dir:
        html_path = day_dir / "_Job Matches.html"
        html_path.write_text(page, encoding="utf-8")
        shutil.copy(csv_path, day_dir / "_Job Matches.csv")
    log(f"\nReport: {html_path}\nCSV:    {csv_path}")
    return html_path


# ---------------------------------------------------------------- "Generate Cover Letter" buttons
def letters_dir(cfg) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(cfg["cover_letters"]["folder"])))


def resume_file(cfg) -> Path:
    resume = Path(os.path.expandvars(os.path.expanduser(cfg["resume_path"])))
    return resume if resume.is_absolute() else HERE / resume


def save_jobs(jobs: list[Job], day_dir: Path) -> None:
    """Keep each match's full posting in <day>/_jobs.json so a report button can write its letter later."""
    path = day_dir / "_jobs.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for j in jobs:
        if j.description or j.key not in data:   # jobs merged from an earlier run's CSV have no description
            data[j.key] = {**asdict(j), "posted": j.posted.isoformat()}
    day_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def load_job(day_dir: Path, key: str) -> Job:
    d = json.loads((day_dir / "_jobs.json").read_text(encoding="utf-8"))[key]
    return Job(**{**d, "posted": datetime.fromisoformat(d["posted"])})


def register_letter_button() -> None:
    """Let jobletter: links (the report's buttons) run letter_button.py. Per-user; no admin rights needed."""
    if os.name != "nt":
        return
    try:
        import winreg
        exe = Path(sys.executable)
        exe = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe   # no console window
        cmd = f'"{exe}" "{HERE / "letter_button.py"}" "%1"'
        base = r"Software\Classes\jobletter"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:Job Finder cover letter")
            winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + r"\shell\open\command") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, cmd)
    except OSError as e:
        log(f"  ! couldn't set up the Generate Cover Letter buttons: {e}")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(HERE / "config.toml"))
    ap.add_argument("--hours", type=int)
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--all", action="store_true", help="include jobs seen in earlier runs")
    ap.add_argument("--top", type=int, help="keep only the N best matches (report + letters); the rest stay unseen")
    args = ap.parse_args()

    cfg_path = Path(args.config)
    if not cfg_path.exists():
        raise SystemExit(f"No {cfg_path.name} found. Copy config.example.toml to config.toml and fill in your details.")
    cfg = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    if args.hours:
        cfg["max_age_hours"] = args.hours
    cfg["_show_all"] = args.all

    resume = resume_file(cfg)
    if not resume.exists():
        raise SystemExit(f"Resume not found: {resume}  (set resume_path in config.toml)")
    resume_text = read_resume(resume)
    skills = resume_skills(resume_text, cfg.get("skills"))
    log(f"Resume parsed: {len(skills)} skills -> {', '.join(sorted(skills))}")

    log("Fetching jobs...")
    jobs = gather(cfg)
    total = len(jobs)

    cutoff = NOW - timedelta(hours=cfg["max_age_hours"])
    uniq: dict[str, Job] = {}
    t_cutoff = NOW - timedelta(hours=cfg.get("targets", {}).get("max_age_hours", 72))
    for j in jobs:
        if is_target(j, cfg):
            # Targeted employers: any location, a wider window (seen.json stops repeats), their own title rules.
            # Full-search employers: any posting date too.
            if (j.posted >= t_cutoff or is_full_search(j, cfg)) and target_title_ok(j, cfg):
                j.target = True
                uniq.setdefault(j.key, j)
        elif j.posted >= cutoff and title_ok(j, cfg) and location_ok(j, cfg):
            uniq.setdefault(j.key, j)
    jobs = list(uniq.values())
    log(f"{len(jobs)} of {total} postings are fresh, on-target and location-compatible"
        f" ({sum(j.target for j in jobs)} from targeted companies)")

    seen = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else {}
    for j in jobs:
        j.is_new = j.key not in seen
    if cfg.get("hide_seen") and not args.all:
        # Full-search target jobs stay in the report while they're open; the rest are shown once.
        jobs = [j for j in jobs if j.is_new or (j.target and is_full_search(j, cfg))]

    for j in jobs:
        score(j, skills, cfg)
    jobs.sort(key=lambda j: -j.score)
    ai_rerank(jobs, resume_text, cfg)
    jobs = sorted((j for j in jobs if j.score >= cfg["min_score"] or j.target), key=lambda j: (-j.score, j.posted))

    min_pay, keep_unknown = cfg["salary"]["min_annual"], cfg["salary"]["keep_unlisted"]
    for j in jobs:
        estimate_pay(j)
    pay_ok = lambda j: (j.pay_max is None and keep_unknown) or (j.pay_max is not None and j.pay_max >= min_pay)
    for j in jobs:
        if not pay_ok(j):
            log(f"  - pay too low: {j.title} - {j.company} ({j.salary or 'not listed'})")
    jobs = [j for j in jobs if pay_ok(j)]
    if args.top and len(jobs) > args.top:
        log(f"Keeping the top {args.top} of {len(jobs)} matches (the rest stay unseen for later runs)")
        jobs = jobs[: args.top]
    log(f"{sum(j.pay_max is None for j in jobs)} kept with pay not listed")

    day_dir = None
    if cfg["cover_letters"].get("enabled") and jobs:
        from coverletter import write_letters
        day_dir = letters_dir(cfg) / datetime.now().strftime("%Y-%m-%d")
        log(f"Writing cover letters to {day_dir} ...")
        # Letters for jobs new this run (full-search jobs shown before keep their Generate button).
        for key, path in write_letters([j for j in jobs if j.is_new], resume_text, day_dir, cfg).items():
            for j in jobs:
                if j.key == key:
                    j.letter = str(path)
        log(f"  {sum(bool(j.letter) for j in jobs)} letters ready")

    if day_dir:
        save_jobs(jobs, day_dir)
        register_letter_button()

    for j in jobs:
        if j.target and is_full_search(j, cfg):
            seen[j.key] = NOW.isoformat()   # still open: keep remembering it past the 60-day cleanup
        else:
            seen.setdefault(j.key, NOW.isoformat())
    keep_after = (NOW - timedelta(days=60)).isoformat()
    SEEN_FILE.write_text(json.dumps({k: v for k, v in seen.items() if v >= keep_after}, indent=0))

    report = write_report(jobs, skills, cfg, total, day_dir)
    log(f"{len(jobs)} matches scored >= {cfg['min_score']}")
    for j in jobs[:10]:
        log(f"  [{j.score:3}] {j.title} - {j.company} ({j.location})")
    if cfg.get("open_report") and not args.no_open:
        webbrowser.open(report.as_uri())


if __name__ == "__main__":
    sys.exit(main())
