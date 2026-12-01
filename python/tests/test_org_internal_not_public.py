"""Org-internal skills must never be in the public repository.

The TeamSpirit clock-in/out skill is org-internal: it is shared only through
the org's skill catalog (python/skills-personal/ on the author's machine,
python/skills-catalog/ for whoever imports it -- both gitignored).
It used to ship as a standard skill named "attendance" (python/skills/attendance
+ python/scripts/automation/routine.py); removed 2026-12-01, renamed to
"teamspirit" and moved from the catalog's _default/ to its author's own
catalog folder 2026-12-02."""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _tracked():
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return out.stdout.splitlines()


def test_attendance_skill_is_not_tracked():
    tracked = _tracked()
    assert not [p for p in tracked if p.startswith("python/skills/teamspirit/")]
    assert not [p for p in tracked if p.startswith("python/skills/attendance/")]
    assert "python/scripts/automation/routine.py" not in tracked
    assert not [p for p in tracked if p.startswith("python/scripts/attendance/")]


def test_org_skill_dirs_stay_ignored():
    _tracked()  # skips outside a git checkout
    for rel in ("python/skills-personal/teamspirit/SKILL.md", "python/skills-catalog/teamspirit/SKILL.md",
                "python/skills-personal/attendance/SKILL.md", "python/skills-catalog/attendance/SKILL.md"):
        r = subprocess.run(["git", "check-ignore", "-q", rel], cwd=ROOT)
        assert r.returncode == 0, f"{rel} is not gitignored"


def test_no_tracked_file_mentions_teamspirit():
    _tracked()  # skips outside a git checkout
    r = subprocess.run(["git", "grep", "-l", "-i", "teamspirit", "--", ".", ":!python/tests/test_org_internal_not_public.py"],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.stdout.strip() == "", f"org-internal attendance details in public files:\n{r.stdout}"


# Org-specific service / skill names must not appear in what the public app
# ships to everyone or documents as standard: the standard skills, the
# public launcher, docs, release files and the config template. (Code
# comments and test fixtures elsewhere may still name example skills.)
ORG_NAMES = r"teamspirit|docusign|actionpassport|sansan|ext-devices|ask-portal|portal_search|slide-generator|slide-interviewer|salesforce|clockin|clockout|SEG_|seg_skills|download-[a-z]+-users"
PUBLIC_SURFACES = ["python/skills", "docs", "release", "README.md", "config",
                   "python/config", "python/scripts/automation/automate.py"]


def test_public_surfaces_name_no_org_services():
    _tracked()  # skips outside a git checkout
    r = subprocess.run(["git", "grep", "-n", "-i", "-E", ORG_NAMES, "--", *PUBLIC_SURFACES],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.stdout.strip() == "", f"org-specific names in public files:\n{r.stdout}"
