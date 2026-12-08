"""Runs when you click "Generate Cover Letter" in a job report.

The button is a jobletter:make?day=YYYY-MM-DD&key=<job key> link; jobfinder.py registers this script as its handler
(per user, under HKCU\\Software\\Classes\\jobletter). It writes the cover letter (.docx + PDF) for that job into the
day's folder, or reuses the one already there, and opens the PDF in your default web browser.

Any web page could open a jobletter: link, so the link carries only a date and a job key, both checked strictly;
the job itself must already be in that day's _jobs.json, written by your own run.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tomllib
import traceback
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
LOG = HERE / "output" / "letter_button.log"


def message(text: str, error: bool = False) -> None:
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, "Job Finder - cover letter", 0x10 if error else 0x40)
    except Exception:
        print(text)


def open_in_browser(path: Path) -> None:
    """Open a file in the default web browser (not the default PDF app)."""
    uri = path.as_uri()
    try:
        import shlex
        import winreg
        key = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            prog_id = winreg.QueryValueEx(k, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id + r"\shell\open\command") as k:
            cmd = winreg.QueryValueEx(k, "")[0]
        exe = shlex.split(cmd, posix=False)[0].strip('"')
        subprocess.Popen([exe, uri])
    except Exception:
        os.startfile(str(path))   # fall back to the PDF app


def main(link: str) -> None:
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)
    day, key = q.get("day", [""])[0], q.get("key", [""])[0]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not re.fullmatch(r"\w{1,120}", key):
        raise ValueError(f"Not a cover letter link: {link[:200]}")

    import jobfinder as jf
    from coverletter import write_letters
    cfg = tomllib.loads((HERE / "config.toml").read_text(encoding="utf-8"))
    day_dir = jf.letters_dir(cfg) / day
    try:
        job = jf.load_job(day_dir, key)
    except (FileNotFoundError, KeyError):
        raise ValueError("This job isn't in that day's saved data, so its letter can't be written from here. "
                         "(Reports from before the button was added don't have it.)") from None
    cfg["cover_letters"].update(max_letters=1, pdf=True)
    path = write_letters([job], jf.read_resume(jf.resume_file(cfg)), day_dir, cfg)[job.key]
    pdf = path.with_suffix(".pdf")
    if not pdf.exists():
        message(f"The letter was saved, but Word couldn't make a PDF:\n{path}", error=True)
        os.startfile(str(path))
        return
    open_in_browser(pdf)


if __name__ == "__main__":
    try:
        main(sys.argv[1] if len(sys.argv) > 1 else "")
    except Exception as e:
        LOG.parent.mkdir(exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(traceback.format_exc() + "\n")
        message(f"Couldn't write the cover letter:\n{e}\n\nDetails: {LOG}", error=True)
