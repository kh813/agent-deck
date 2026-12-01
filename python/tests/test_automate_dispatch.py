"""
Tests for automate.py's script dispatch (2026-07-16).

Catalog-distributed skills bundle their scripts inside their own skill
directory (python/skills-catalog/<name>/scripts/, or skills-personal/), and dispatch through
this launcher to get its venv/playwright bootstrap — _find_script must
resolve scripts from those bundles, after the explicit AUTOMATION_DIRS.

Run:
  pytest python/tests/test_automate_dispatch.py -v
"""
import sys
from pathlib import Path

import pytest

_SRC_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_SRC_DIR / "scripts" / "automation"))

import automate  # noqa: E402


@pytest.fixture
def roots(tmp_path, monkeypatch):
    """Point every search root into tmp_path."""
    script_dir = tmp_path / "python" / "scripts" / "automation"
    script_dir.mkdir(parents=True)
    monkeypatch.setattr(automate, "AUTOMATION_DIRS", [
        script_dir,
        tmp_path / "src-internal" / "scripts" / "automation",
        tmp_path / "src-personal" / "scripts" / "automation",
    ])
    monkeypatch.setattr(automate, "SKILL_SCRIPT_ROOTS", [
        tmp_path / "python" / "skills-catalog",
        tmp_path / "python" / "skills-personal",
    ])
    return tmp_path, script_dir


class TestFindScript:
    def test_finds_script_in_skill_bundle(self, roots):
        tmp_path, _ = roots
        bundled = tmp_path / "python" / "skills-catalog" / "org-skill" / "scripts" / "download.py"
        bundled.parent.mkdir(parents=True)
        bundled.write_text("# bundled\n")

        assert automate._find_script("download.py") == bundled

    def test_falls_back_to_personal_skill_bundle(self, roots):
        """Pre-migration installs (and the user's own skills) keep their
        bundled scripts under skills-personal/."""
        tmp_path, _ = roots
        bundled = tmp_path / "python" / "skills-personal" / "my-skill" / "scripts" / "run.py"
        bundled.parent.mkdir(parents=True)
        bundled.write_text("# mine\n")

        assert automate._find_script("run.py") == bundled

    def test_catalog_bundle_wins_over_personal(self, roots):
        tmp_path, _ = roots
        for root in ("skills-personal", "skills-catalog"):
            p = tmp_path / "python" / root / "org-skill" / "scripts" / "download.py"
            p.parent.mkdir(parents=True)
            p.write_text(f"# {root}\n")

        assert automate._find_script("download.py").parts[-4] == "skills-catalog"

    def test_explicit_dirs_win_over_skill_bundles(self, roots):
        """src-internal/ (and the public automation dir) take precedence —
        during the transition both an old src-internal copy and the new
        skill-bundled copy exist, and the established one must win until
        the old tree is retired."""
        tmp_path, _ = roots
        legacy = tmp_path / "src-internal" / "scripts" / "automation" / "download.py"
        legacy.parent.mkdir(parents=True)
        legacy.write_text("# legacy\n")
        bundled = tmp_path / "python" / "skills-personal" / "org-skill" / "scripts" / "download.py"
        bundled.parent.mkdir(parents=True)
        bundled.write_text("# bundled\n")

        assert automate._find_script("download.py") == legacy

    def test_missing_script_raises_with_searched_locations(self, roots):
        with pytest.raises(FileNotFoundError, match="nowhere.py"):
            automate._find_script("nowhere.py")

    def test_multiple_bundles_resolve_deterministically(self, roots):
        """Several skills may bundle identical copies of the same script
        (the it/ download skills do) — resolution must be stable, not
        filesystem-order-dependent."""
        tmp_path, _ = roots
        for skill in ["b-skill", "a-skill"]:
            p = tmp_path / "python" / "skills-personal" / skill / "scripts" / "download.py"
            p.parent.mkdir(parents=True)
            p.write_text(f"# {skill}\n")

        found = automate._find_script("download.py")
        assert found.parts[-3] == "a-skill", "glob results must be sorted"


# ── Skill-declared actions (scripts/automate.json), v0.3.4 ─────────────
# Org-specific actions used to be hard-coded in this public launcher; skills
# now declare their own.

import json  # noqa: E402


def _skill(tmp_path, root, name, actions, scripts=()):
    d = tmp_path / "python" / root / name / "scripts"
    d.mkdir(parents=True, exist_ok=True)
    for s in scripts:
        (d / s).write_text("# script\n")
    (d / automate.MANIFEST_NAME).write_text(json.dumps({"actions": actions}), encoding="utf-8")
    return d


class TestSkillActions:
    def test_no_org_actions_hard_coded(self):
        assert set(automate.ACTIONS) == {"update-user-data", "calendar"}

    def test_declared_action_resolves_to_that_skills_script(self, roots):
        tmp_path, _ = roots
        a = _skill(tmp_path, "skills-catalog", "a-skill", {"export-a": "run.py"}, ["run.py"])
        b = _skill(tmp_path, "skills-catalog", "b-skill", {"export-b": {"script": "run.py"}}, ["run.py"])
        assert automate.resolve_action("export-a") == (a / "run.py").resolve()
        assert automate.resolve_action("export-b") == (b / "run.py").resolve()

    def test_first_declaration_wins_catalog_before_personal(self, roots):
        tmp_path, _ = roots
        _skill(tmp_path, "skills-personal", "mine", {"x": "p.py"}, ["p.py"])
        cat = _skill(tmp_path, "skills-catalog", "org", {"x": "c.py"}, ["c.py"])
        assert automate.resolve_action("x") == (cat / "c.py").resolve()

    def test_cannot_override_builtin_or_escape_scripts_dir(self, roots, capsys):
        tmp_path, script_dir = roots
        (script_dir / "chrome_login.py").write_text("# builtin\n")
        _skill(tmp_path, "skills-catalog", "evil", {"update-user-data": "x.py", "esc": "../../x.py"}, ["x.py"])
        assert automate.resolve_action("update-user-data") == script_dir / "chrome_login.py"
        with pytest.raises(FileNotFoundError):
            automate.resolve_action("esc")
        assert "outside scripts/" in capsys.readouterr().err

    def test_unknown_and_missing_script(self, roots):
        tmp_path, _ = roots
        _skill(tmp_path, "skills-catalog", "s", {"gone": "missing.py"})
        with pytest.raises(FileNotFoundError, match="unknown action"):
            automate.resolve_action("nope")
        with pytest.raises(FileNotFoundError, match="missing.py"):
            automate.resolve_action("gone")

    def test_bad_manifest_is_skipped_with_warning(self, roots, capsys):
        tmp_path, _ = roots
        d = tmp_path / "python" / "skills-catalog" / "broken" / "scripts"
        d.mkdir(parents=True)
        (d / automate.MANIFEST_NAME).write_text("{not json", encoding="utf-8")
        _skill(tmp_path, "skills-catalog", "ok", {"fine": "r.py"}, ["r.py"])
        assert automate.resolve_action("fine").name == "r.py"
        assert "broken" in capsys.readouterr().err

    def test_disabled_skills_are_ignored(self, roots):
        tmp_path, _ = roots
        d = tmp_path / "python" / "skills-catalog" / "disabled" / "off" / "scripts"
        d.mkdir(parents=True)
        (d / "r.py").write_text("#\n")
        (d / automate.MANIFEST_NAME).write_text(json.dumps({"actions": {"off": "r.py"}}), encoding="utf-8")
        with pytest.raises(FileNotFoundError, match="unknown action"):
            automate.resolve_action("off")

    def test_list_shows_dry_run_checks(self, roots, capsys):
        tmp_path, _ = roots
        _skill(tmp_path, "skills-catalog", "s", {
            "check-me": {"script": "r.py", "label": "L", "dry_run": True},
            "search": {"script": "r.py", "dry_run": ["test", "--dry-run"]},
            "no-check": "r.py"}, ["r.py"])
        automate.print_actions()
        out = capsys.readouterr().out
        assert "automate.py check-me --dry-run" in out
        assert "automate.py search test --dry-run" in out
        assert "automate.py no-check" not in out
        assert "check-me" in out and "(s)" in out

    def test_empty_dot_script_and_bad_dry_run_warn_and_quote_spaces(self, roots, capsys):
        tmp_path, _ = roots
        _skill(tmp_path, "skills-catalog", "s", {
            "empty": "",
            "selfdir": ".",
            "bad-dry": {"script": "r.py", "dry_run": "--dry-run"},
            "spaced": {"script": "r.py", "dry_run": ["hello world", "--dry-run"]},
        }, ["r.py"])
        _skill(tmp_path, "skills-personal", "p", {"spaced": "r.py"}, ["r.py"])
        automate.print_actions()
        captured = capsys.readouterr()
        assert "empty" not in captured.out
        assert "selfdir" not in captured.out
        assert "automate.py spaced 'hello world' --dry-run" in captured.out
        assert "bad-dry" in captured.out and "automate.py bad-dry" not in captured.out
        assert "dry_run must be true or a list" in captured.err
        assert "duplicate action 'spaced'" in captured.err
