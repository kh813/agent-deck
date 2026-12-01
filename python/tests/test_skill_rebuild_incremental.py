"""setup.py's per-launch skill rebuild only rewrites what changed.

Every launch runs `setup.py skills rebuild` (preflight). It used to rebuild
every skills/*.skill package via PowerShell/bash and delete + recreate every
installed skill folder in four places; on Windows (slow process start,
Defender scanning each new file) that made startup noticeably slower than on
the Mac (reported on v0.3.2). These tests pin the incremental behavior."""
import importlib.util
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def env(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "agent_setup_incremental", ROOT / "python" / "scripts" / "setup" / "setup.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    project = tmp_path / "project"
    (project / "python" / "scripts" / "setup").mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(mod, "SCRIPT_DIR", str(project / "python" / "scripts" / "setup"))
    monkeypatch.setattr(mod.Path, "home", classmethod(lambda cls: home))
    monkeypatch.chdir(project)
    return mod, project, home


def _skill(project, name, body="", root="skills"):
    d = project / "python" / root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\n{body}\n", encoding="utf-8")
    return d


def _snapshot(*bases):
    """{path: mtime_ns} of every file and dir under bases."""
    return {p: p.stat().st_mtime_ns for b in bases for p in [b, *b.rglob("*")]}


def _all_dirs(project, home):
    return [project / "skills", project / ".gemini" / "skills", project / ".claude" / "skills",
            home / ".gemini" / "skills", home / ".claude" / "skills"]


def _rebuild(mod):
    mod.build_skills()
    mod.install_skills()


def test_packages_built_in_python_with_same_layout(env):
    mod, project, _ = env
    _skill(project, "alpha", "a")
    _skill(project, "beta", "b", root="skills-personal")
    mod.build_skills()
    assert sorted(p.name for p in (project / "skills").iterdir()) == ["alpha.skill", "beta.skill"]
    with zipfile.ZipFile(project / "skills" / "alpha.skill") as zf:
        assert zf.namelist() == ["SKILL.md"]
        assert zf.read("SKILL.md") == (project / "python" / "skills" / "alpha" / "SKILL.md").read_bytes()


def test_second_rebuild_without_changes_writes_nothing(env):
    mod, project, home = env
    for n in ("alpha", "beta", "gamma"):
        _skill(project, n, n)
    _rebuild(mod)
    before = _snapshot(*_all_dirs(project, home))
    _rebuild(mod)
    assert _snapshot(*_all_dirs(project, home)) == before


def test_changed_skill_is_rewritten_everywhere_others_untouched(env):
    mod, project, home = env
    _skill(project, "alpha", "v1")
    _skill(project, "beta", "same")
    _rebuild(mod)
    beta_files = [b / "beta" / "SKILL.md" for b in _all_dirs(project, home)[1:]] + [project / "skills" / "beta.skill"]
    beta_before = {p: p.stat().st_mtime_ns for p in beta_files}
    _skill(project, "alpha", "v2")
    _rebuild(mod)
    for base in _all_dirs(project, home)[1:]:
        assert "v2" in (base / "alpha" / "SKILL.md").read_text(encoding="utf-8"), base
    assert {p: p.stat().st_mtime_ns for p in beta_files} == beta_before


def test_removed_and_disabled_skills_are_cleaned_up(env):
    mod, project, home = env
    _skill(project, "alpha")
    old = _skill(project, "old")
    _rebuild(mod)
    (old / "SKILL.md").unlink()
    (project / "python" / "skills" / "disabled").mkdir()
    _skill(project, "alpha").rename(project / "python" / "skills" / "disabled" / "alpha")
    _skill(project, "keep")
    (project / ".gemini" / "skills" / "junk.txt").write_text("x")
    _rebuild(mod)
    assert sorted(p.name for p in (project / "skills").iterdir()) == ["keep.skill"]
    for base in _all_dirs(project, home)[1:]:
        assert sorted(p.name for p in base.iterdir() if not p.name.startswith(".")) == ["keep"], base


def test_duplicate_name_first_root_wins(env, capsys):
    mod, project, _ = env
    _skill(project, "dup", "common")
    _skill(project, "dup", "personal", root="skills-personal")
    mod.build_skills()
    with zipfile.ZipFile(project / "skills" / "dup.skill") as zf:
        assert "common" in zf.read("SKILL.md").decode()
    assert "Duplicate skill name 'dup'" in capsys.readouterr().err


def test_hand_edited_installed_copy_is_restored(env):
    mod, project, home = env
    _skill(project, "alpha", "real")
    _rebuild(mod)
    (home / ".gemini" / "skills" / "alpha" / "SKILL.md").write_text("tampered")
    (project / ".claude" / "skills" / "alpha" / "extra.md").write_text("extra")
    _rebuild(mod)
    assert "real" in (home / ".gemini" / "skills" / "alpha" / "SKILL.md").read_text(encoding="utf-8")
    assert not (project / ".claude" / "skills" / "alpha" / "extra.md").exists()


def test_user_owned_claude_skill_still_untouched(env):
    mod, project, home = env
    _skill(project, "alpha", "ours")
    mine = home / ".claude" / "skills" / "alpha"
    mine.mkdir(parents=True)
    (mine / "SKILL.md").write_text("my own")
    _rebuild(mod)
    _rebuild(mod)
    assert (mine / "SKILL.md").read_text() == "my own"


def test_duplicate_warning_emitted_once_per_rebuild(env, capsys):
    mod, project, _ = env
    _skill(project, "dup", "common")
    _skill(project, "dup", "personal", root="skills-personal")
    _rebuild(mod)
    err = capsys.readouterr().err
    assert err.count("Duplicate skill name 'dup'") == 1


def test_zip_slip_archive_is_rejected_without_writing_outside(env, capsys):
    mod, project, _ = env
    _skill(project, "good", "ok")
    mod.build_skills()
    evil_pkg = project / "skills" / "evil.skill"
    with zipfile.ZipFile(evil_pkg, "w") as zf:
        zf.writestr("../../escaped.txt", "pwned")
    mod.install_skills()
    assert not (project / "escaped.txt").exists()
    assert not (project / ".gemini" / "escaped.txt").exists()
    assert (project / ".gemini" / "skills" / "good" / "SKILL.md").exists()
    assert "Unsafe path" in capsys.readouterr().err
    with pytest.raises(ValueError):
        mod._write_tree_if_changed(project / ".gemini" / "skills" / "x", {"../escape.txt": b"x"})


def test_write_tree_replaces_symlink_and_broken_symlink(env):
    mod, project, _ = env
    target_dir = project / "elsewhere"
    target_dir.mkdir()
    (target_dir / "keep.txt").write_text("do not delete")

    dest = project / ".gemini" / "skills" / "alpha"
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        dest.symlink_to(target_dir, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable in this environment")

    assert mod._write_tree_if_changed(dest, {"SKILL.md": b"fresh"}) is True
    assert not dest.is_symlink()
    assert (dest / "SKILL.md").read_bytes() == b"fresh"
    # The original symlink target must remain untouched (no files deleted or written into it).
    assert (target_dir / "keep.txt").read_text() == "do not delete"
    assert not (target_dir / "SKILL.md").exists()

    # Broken symlink must also be cleanly replaced.
    broken = project / ".gemini" / "skills" / "broken"
    broken.symlink_to(project / "does-not-exist")
    assert mod._write_tree_if_changed(broken, {"SKILL.md": b"ok"}) is True
    assert not broken.is_symlink()
    assert (broken / "SKILL.md").read_bytes() == b"ok"
