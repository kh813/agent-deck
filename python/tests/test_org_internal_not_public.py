"""Org-internal skills must never be in the public repository.

The attendance (TeamSpirit clock-in/out) skill is org-internal: it is
distributed only through the org's skill catalog (python/skills-personal/ on
the author's machine, python/skills-catalog/ elsewhere -- both gitignored).
It used to ship as a standard skill (python/skills/attendance +
python/scripts/automation/routine.py); removed 2026-12-01."""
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
    assert not [p for p in tracked if p.startswith("python/skills/attendance/")]
    assert "python/scripts/automation/routine.py" not in tracked
    assert not [p for p in tracked if p.startswith("python/scripts/attendance/")]


def test_org_skill_dirs_stay_ignored():
    for rel in ("python/skills-personal/attendance/SKILL.md", "python/skills-catalog/attendance/SKILL.md"):
        r = subprocess.run(["git", "check-ignore", "-q", rel], cwd=ROOT)
        assert r.returncode == 0, f"{rel} is not gitignored"


def test_no_tracked_file_mentions_teamspirit():
    r = subprocess.run(["git", "grep", "-l", "-i", "teamspirit", "--", ".", ":!python/tests/test_org_internal_not_public.py"],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.stdout.strip() == "", f"org-internal attendance details in public files:\n{r.stdout}"
