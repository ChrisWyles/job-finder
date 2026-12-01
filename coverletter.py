"""Cover-letter generation for jobfinder.py.

Writes one .docx per job. Uses Claude for a fully tailored letter when ANTHROPIC_API_KEY is set;
otherwise assembles one from the accomplishments you list in config.toml [letter.themes], chosen to
fit the posting. Every claim comes from you, never invented.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.shared import Inches, Pt

# Your accomplishments, hooks and closing phrases live in config.toml under [letter] (see
# config.example.toml), so this file holds no personal details.

# Stack the posting may require that the resume doesn't show. (pattern, display name)
GAP_TERMS = [
    (r"\baws\b|amazon web services", "AWS"), (r"\bgcp\b|google cloud", "GCP"),
    (r"kubernetes|\bk8s\b|\beks\b|\baks\b", "Kubernetes"), (r"\bdocker\b|container", "containers"),
    (r"\bpython\b", "Python"), (r"\bgolang\b|\bgo\b(?= |,|/)", "Go"), (r"\bjava\b(?!script)", "Java"),
    (r"typescript|javascript|node\.js", "JavaScript/TypeScript"), (r"\brust\b", "Rust"),
    (r"terraform", "Terraform"), (r"ansible|chef|puppet", "Ansible/Chef/Puppet"),
    (r"\blinux\b", "Linux"), (r"datadog|prometheus|grafana|splunk|new relic", "observability platforms like Datadog or Prometheus"),
]


# ---------------------------------------------------------------- text generation
def _hits(text: str, terms: list[str]) -> int:
    # short terms (ai, vm, iac...) need a full word match; longer ones may be prefixes ("vulnerab")
    return sum(len(re.findall(rf"(?<![a-z0-9]){re.escape(t)}" + (r"(?![a-z0-9])" if len(t) <= 3 else ""), text))
               for t in terms)


def _gaps(jd: str, resume_text: str = "") -> list[str]:
    """Stack the posting asks for that the resume never mentions."""
    have = resume_text.lower()
    return [name for pat, name in GAP_TERMS if re.search(pat, jd) and not re.search(pat, have)]


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " or " + items[-1]


_warned = False


def template_letter(job, cfg: dict, resume_text: str = "") -> list[str]:
    global _warned
    lc = cfg.get("letter", {})
    themes = lc.get("themes", {})
    usable = {k: v for k, v in themes.items() if v.get("sentence") and v.get("terms")}
    jd = f"{job.title} {job.description}".lower()
    fallback = lc.get("fallback_lead", next(iter(usable), ""))

    ranked = sorted(usable, key=lambda k: -_hits(jd, usable[k]["terms"]))
    picks = [k for k in ranked if _hits(jd, usable[k]["terms"]) > 0][: lc.get("max_points", 4)]
    picks = picks or [k for k in lc.get("default_themes", list(usable)[:3]) if k in usable]
    # Themes marked last = true (e.g. an earlier career) go after the current-job ones.
    picks = [k for k in picks if not usable[k].get("last")] + [k for k in picks if usable[k].get("last")]
    if picks and usable[picks[0]].get("last") and fallback in usable:
        picks.insert(0, fallback)

    lead = next((k for k in picks if themes[k].get("hook")), fallback)
    t = job.title.lower()
    for k, v in themes.items():   # a theme can claim the lead for certain job titles
        if v.get("hook") and v.get("lead_if_title") and re.search(v["lead_if_title"], t)                 and not (v.get("unless_title") and re.search(v["unless_title"], t)):
            lead = k
            break
    hook = themes.get(lead, {}).get("hook", "")

    if not usable and not _warned:
        print("    ! No [letter.themes] in config.toml and no ANTHROPIC_API_KEY: letters will be bare. "
              "See config.example.toml.")
        _warned = True

    opening = f"I am writing to apply for the {job.title} role at {job.company}." + (f" {hook}" if hook else "")
    paras = [opening]
    if picks:
        intro = lc.get("intro", "").strip()
        points = " ".join(usable[k]["sentence"] for k in picks)
        paras.append(f"{intro} {points}" if intro else points)

    gaps = _gaps(jd, resume_text)
    if gaps:
        stack = lc.get("stack", "").strip()
        g = "I want to be direct about where my background differs: " + (
            f"my production experience is in {stack}, and I have not worked hands-on with {_join(gaps)}." if stack
            else f"I have not worked hands-on with {_join(gaps)}.")
        for name, note in lc.get("gap_notes", {}).items():
            if name in gaps:
                g += " " + note
        g += " " + lc.get("gap_close", "I would rather name these gaps plainly than overstate them. "
                                       "The engineering fundamentals are what transfer directly.")
        paras.append(g)

    close = themes.get(lead, {}).get("close", "experience")
    paras.append(f"I would welcome the opportunity to bring that {close} to the "
                 f"{job.company} team. Thank you for your consideration, and I look forward to speaking with you.")
    return paras


CLAUDE_PROMPT = """Write the body of a cover letter for the candidate below, applying to the job below.

Rules:
- Use only experience stated in the resume. Never invent skills, tools, numbers or employers.
- 4 paragraphs, 300-360 words total, so the letter fits on one page.
  1. Name the role and company, then a hook connecting the candidate's strongest relevant work to what this team needs.
  2. {intro_rule} and give 3-5 specific, quantified accomplishments from the resume chosen for this posting.
  3. Name the main required skills or stack they lack, plainly ("I want to be direct about where my background differs...").{gap_rules} Skip this paragraph only if there are no real gaps.
  4. A short close: they would welcome the opportunity to bring <their relevant strength> to the team; thanks; looks forward to speaking.
- Confident and specific, no clichés, no exclamation points, no em dashes.
- Return only the paragraphs; no greeting, sign-off, date or address.

<resume>
{resume}
</resume>

<job>
Title: {title}
Company: {company}
Location: {location}
Description: {description}
</job>"""


def claude_letter(job, resume_text: str, cfg: dict) -> list[str] | None:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    import anthropic
    lc = cfg.get("letter", {})
    intro = lc.get("intro", "").strip()
    intro_rule = (f'Start "{intro}"' if intro else "Open with the candidate's current or most recent role")
    gap_rules = "".join(f" If the posting requires {k}, add: {v}" for k, v in lc.get("gap_notes", {}).items())
    if lc.get("gap_extra"):
        gap_rules += " " + lc["gap_extra"]
    schema = {"type": "object", "properties": {"paragraphs": {"type": "array", "items": {"type": "string"}}},
              "required": ["paragraphs"], "additionalProperties": False}
    try:
        resp = anthropic.Anthropic().beta.messages.create(
            model=cfg["ai"]["model"], max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": CLAUDE_PROMPT.format(
                intro_rule=intro_rule, gap_rules=gap_rules, resume=resume_text, title=job.title, company=job.company, location=job.location,
                description=job.description[:8000])}],
        )
        if resp.stop_reason != "end_turn":
            return None
        paras = json.loads(next(b.text for b in resp.content if b.type == "text"))["paragraphs"]
        return [p.strip() for p in paras if p.strip()] or None
    except (anthropic.APIError, StopIteration, ValueError, KeyError) as e:
        print(f"    Claude letter failed for {job.company} ({e.__class__.__name__}); using template")
        return None


# ---------------------------------------------------------------- docx
def _safe(s: str, n: int = 70) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", s)
    return re.sub(r"\s+", " ", s).strip(" .")[:n].strip()


def build_docx(path: Path, paras: list[str], job, cand: dict, body_pt: float = 10.5, after_pt: float = 6) -> None:
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.left_margin = sec.right_margin = Inches(0.833)
    sec.top_margin = sec.bottom_margin = Inches(0.556)
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(body_pt)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.0

    def add(text, size=None, bold=False, after=0.0):
        p = doc.add_paragraph()
        r = p.add_run(text)
        r.bold = bold
        if size:
            r.font.size = Pt(size)
        p.paragraph_format.space_after = Pt(after)
        return p

    add(cand["name"], 16, True)
    add(cand["contact"], 10, after=after_pt * 2)
    add(datetime.now().strftime("%B %d, %Y").replace(" 0", " "), after=after_pt)
    add("Hiring Manager")
    add(job.company)
    add(f"Re: {job.title}", after=after_pt * 1.5)
    add("Dear Hiring Manager,", after=after_pt)
    for t in paras:
        add(t, after=after_pt)
    add("Sincerely,", after=after_pt * 2)
    add(cand["name"])
    doc.save(path)


class PageChecker:
    """Counts pages with a private, hidden Word instance (never touches documents you have open)."""

    def __init__(self):
        self.word = None
        try:
            import win32com.client
            self.word = win32com.client.DispatchEx("Word.Application")
            self.word.Visible = False
            self.word.DisplayAlerts = 0
        except Exception:
            self.word = None

    def pages(self, path: Path) -> int | None:
        if not self.word:
            return None
        doc = self.word.Documents.Open(str(path), ReadOnly=True, AddToRecentFiles=False)
        try:
            return int(doc.ComputeStatistics(2))
        finally:
            doc.Close(SaveChanges=0)

    def to_pdf(self, path: Path) -> Path | None:
        if not self.word:
            return None
        pdf = path.with_suffix(".pdf")
        doc = self.word.Documents.Open(str(path), ReadOnly=True, AddToRecentFiles=False)
        try:
            doc.ExportAsFixedFormat(str(pdf), 17)  # 17 = wdExportFormatPDF
        finally:
            doc.Close(SaveChanges=0)
        return pdf

    def close(self):
        if self.word:
            self.word.Quit()


def write_letters(jobs, resume_text: str, folder: Path, cfg) -> dict:
    """Write one letter per job into folder. Returns {job.key: letter path}."""
    lc, cand = cfg["cover_letters"], cfg["candidate"]
    if not cand.get("name"):
        raise SystemExit("Set [candidate].name in config.toml before writing cover letters.")
    folder.mkdir(parents=True, exist_ok=True)
    out, checker = {}, PageChecker()
    try:
        for job in jobs[: lc.get("max_letters", 30)]:
            path = folder / f"{cand['name']} - Cover Letter - {_safe(job.company, 40)} - {_safe(job.title)}.docx"
            if path.exists():
                if lc.get("pdf", True) and not path.with_suffix(".pdf").exists():
                    checker.to_pdf(path)
                out[job.key] = path
                continue
            paras = (claude_letter(job, resume_text, cfg) if cfg["ai"].get("enabled") else None) \
                or template_letter(job, cfg, resume_text)
            for body_pt, after_pt in ((10.5, 6), (10.5, 4), (10, 4), (10, 2)):
                build_docx(path, paras, job, cand, body_pt, after_pt)
                n = checker.pages(path)
                if n is None or n <= 1:
                    break
            else:
                print(f"    ! {path.name} is still {n} pages; trim it by hand")
            if lc.get("pdf", True) and checker.to_pdf(path) is None:
                print("    ! Word is not available, so no PDF was made")
            out[job.key] = path
    finally:
        checker.close()
    return out
