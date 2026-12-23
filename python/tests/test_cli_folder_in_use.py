"""One agent per folder, across CLI sessions and the app (app_specs.md 5.7.4).
Uses real processes and real OS locks: that's what tells a running session
from one that crashed."""
import json
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "scripts"))
sys.path.insert(0, str(ROOT / "python" / "scripts" / "hooks"))

import agent_deck_guard as guard  # noqa: E402
from cli import app as cli_app  # noqa: E402
from cli import engines, sessions  # noqa: E402

HOLDER = """
import sys
from contextlib import contextmanager
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from cli import sessions
try:
    with sessions.claim(sys.argv[3], Path(sys.argv[2]), sys.argv[4]):
        print("held", flush=True)
        sys.stdin.readline()
except sessions.FolderInUse:
    print("refused", flush=True)
"""


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "install"
    for d in (root / "tmp", tmp_path / "proj" / "sub", tmp_path / "proj2"):
        d.mkdir(parents=True)
    procs = []

    def hold(folder, sid):
        p = subprocess.Popen([sys.executable, "-c", HOLDER, str(ROOT / "python" / "scripts"), str(root), str(folder), sid],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        procs.append(p)
        return p, p.stdout.readline().strip()
    yield root, tmp_path, hold
    for p in procs:
        p.kill()
        p.communicate()


def app_running(root, cwd):
    """The app's tab list, plus its lock (returned open: keep it)."""
    (root / "tmp" / sessions.APP_REGISTRY).write_text(
        json.dumps({"sessions": [{"id": "tab-a", "label": "レポート", "cwd": str(cwd)}]}), encoding="utf-8")
    fh = open(root / "tmp" / sessions.APP_LOCK, "a+b")
    assert sessions._try_lock(fh, shared=True)
    return fh


def test_same_and_nested_folders_are_refused_while_a_session_runs(world):
    root, base, hold = world
    p, said = hold(base / "proj", "cli-1")
    assert said == "held"
    assert hold(base / "proj", "cli-2")[1] == "refused"
    assert hold(base / "proj" / "sub", "cli-3")[1] == "refused"
    assert hold(base, "cli-4")[1] == "refused"
    assert hold(base / "proj2", "cli-5")[1] == "held", "a sibling with the same prefix is another folder"
    p.communicate("\n")
    assert hold(base / "proj", "cli-6")[1] == "held", "free again after a normal exit"


def test_a_killed_session_doesnt_block_the_folder(world):
    root, base, hold = world
    p, _ = hold(base / "proj", "cli-1")
    p.kill()
    p.wait()
    record = root / "tmp" / sessions.CLI_DIR / "cli-1.json"
    assert record.exists(), "left behind"
    assert hold(base / "proj", "cli-2")[1] == "held"
    assert not record.exists(), "and cleaned up"


def test_simultaneous_starts_let_only_one_through(world):
    root, base, _ = world
    procs = [subprocess.Popen([sys.executable, "-c", HOLDER, str(ROOT / "python" / "scripts"), str(root),
                               str(base / "proj"), f"cli-{i}"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
             for i in range(5)]
    said = [p.stdout.readline().strip() for p in procs]
    for p in procs:
        p.communicate("\n")
    assert sorted(said) == ["held"] + ["refused"] * 4


def test_app_tabs_count_only_while_the_app_runs(world):
    root, base, _ = world
    fh = app_running(root, base / "proj")
    with pytest.raises(sessions.FolderInUse) as e:
        with sessions.claim(base / "proj" / "sub", root, "cli-1"):
            pass
    assert e.value.conflict["source"] == "app" and e.value.conflict["label"] == "レポート"
    assert sessions.live_cli_sessions(root) == [], "a refused session leaves no record"
    fh.close()  # the app crashed: its tab list stays, its lock doesn't
    with sessions.claim(base / "proj", root, "cli-1"):
        pass


def test_symlink_is_the_same_folder(world):
    root, base, hold = world
    link = base / "link"
    try:
        link.symlink_to(base / "proj", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks not allowed here")
    hold(base / "proj", "cli-1")
    assert hold(link, "cli-2")[1] == "refused"


def test_letter_case_and_unicode_form():
    assert sessions.folders_overlap("/no/Proj", "/no/proj/x", case_insensitive=True)
    assert not sessions.folders_overlap("/no/Proj", "/no/proj/x", case_insensitive=False)
    assert sessions.folders_overlap("/no/\u30ac", "/no/\u30ab\u3099", case_insensitive=False)
    assert sessions.folders_overlap("/", "/no/proj", case_insensitive=False)


def test_run_session_doesnt_launch_the_engine(world, monkeypatch):
    root, base, hold = world
    hold(base / "proj", "cli-1")
    monkeypatch.setattr(engines.subprocess, "call", lambda *a, **k: pytest.fail("launched"))
    with pytest.raises(sessions.FolderInUse):
        engines.run_session({"id": "x", "args": []}, "/bin/x", base / "proj", root=root)


def test_start_command_explains_and_fails(world, monkeypatch, capsys):
    root, base, _ = world

    def refuse(*a, **k):
        raise sessions.FolderInUse({"id": "tab-a", "label": "レポート", "cwd": "/used", "source": "app"})
    monkeypatch.setattr(engines, "run_session", refuse)
    monkeypatch.setattr(cli_app, "save_state", lambda s, path=None: None)
    monkeypatch.setattr(cli_app.App, "chosen_engine", lambda self, status=None: ({"id": "x", "name": "X"}, "/bin/x"))
    for s in (sys.stdin, sys.stdout):
        monkeypatch.setattr(s, "isatty", lambda: True, raising=False)
    assert cli_app.main(["--lang", "ja", "start", "--cwd", str(base / "proj")]) == 1
    err = capsys.readouterr().err
    assert "レポート" in err and "/used" in err


def test_guard_hook_protects_a_cli_sessions_folder_and_the_records(world):
    root, base, hold = world
    p, _ = hold(base / "proj", "cli-1")
    env = {"AGENT_DECK_SESSION_ID": "tab-z", "AGENT_DECK_ROOT": str(root)}

    def write(path):
        return guard.run("claude", json.dumps({"tool_name": "Write", "cwd": str(base / "proj2"),
                                               "tool_input": {"file_path": str(path), "content": "x"}}), env)
    assert '"deny"' in write(base / "proj" / "a.txt")
    assert '"deny"' in write(root / "tmp" / sessions.CLI_DIR / "cli-1.json")
    assert '"deny"' in write(root / "tmp" / sessions.APP_LOCK)
    p.communicate("\n")
    assert '"deny"' not in write(base / "proj" / "a.txt")


def test_file_names_match_the_hook():
    assert (guard.CLI_SESSIONS_DIR, guard.APP_LOCK_NAME, guard.REGISTRY_NAME) == \
        (sessions.CLI_DIR, sessions.APP_LOCK, sessions.APP_REGISTRY)

# ── A menu left open across an update runs the old code ────────────────────

class _Term:
    @contextmanager
    def suspended(self):
        yield


def _menu_app(monkeypatch):
    app = cli_app.App.__new__(cli_app.App)
    app.term, app.lang, app.state, app.here = _Term(), "ja", {}, "/"
    shown = []
    monkeypatch.setattr(cli_app.widgets, "message", lambda term, bg, text, *a, **k: shown.append(text))
    monkeypatch.setattr(cli_app.widgets, "pause", lambda *a, **k: None)
    return app, shown


def test_code_stamp_follows_content(tmp_path):
    (tmp_path / "a.py").write_text("1")
    before = cli_app.code_stamp(tmp_path)
    (tmp_path / "a.py").write_text("1")
    assert cli_app.code_stamp(tmp_path) == before
    (tmp_path / "b.py").write_text("2")
    assert cli_app.code_stamp(tmp_path) != before
    assert cli_app.code_stamp() == cli_app.CODE_AT_START


def test_an_outdated_menu_doesnt_start_sessions(monkeypatch):
    app, shown = _menu_app(monkeypatch)
    monkeypatch.setattr(cli_app, "CODE_AT_START", "older")
    monkeypatch.setattr(engines, "run_session", lambda *a, **k: pytest.fail("started"))
    app.start_session()
    assert shown == [app.T("restartNeeded")]


@pytest.mark.parametrize("code", [0, 1])
def test_the_menu_quits_after_a_successful_update_only(monkeypatch, code):
    app, _ = _menu_app(monkeypatch)
    info = subprocess.CompletedProcess([], 0, '{"update_available": true, "latest_tag": "v9"}', "")
    monkeypatch.setattr(cli_app, "is_dev_checkout", lambda: False)
    monkeypatch.setattr(cli_app, "org_release_ids", lambda: {})
    monkeypatch.setattr(cli_app.widgets, "busy", lambda *a, **k: info)
    monkeypatch.setattr(cli_app.widgets, "confirm", lambda *a, **k: True)
    monkeypatch.setattr(cli_app.subprocess, "call", lambda *a, **k: code)
    if code == 0:
        with pytest.raises(SystemExit) as e:
            app.update(None, "stable")
        assert e.value.code == 0
    else:
        app.update(None, "stable")


@pytest.mark.parametrize("result, waits", [(0, False), (3, True), (OSError("x"), True),
                                           (sessions.FolderInUse({"cwd": "/used", "source": "cli"}), True)])
def test_only_a_normal_quit_returns_to_the_menu_without_enter(monkeypatch, result, waits):
    app, _ = _menu_app(monkeypatch)
    paused = []
    monkeypatch.setattr(cli_app.widgets, "pause", lambda *a, **k: paused.append(1))
    monkeypatch.setattr(cli_app.App, "engine_status", lambda self: [])
    monkeypatch.setattr(cli_app.App, "chosen_engine", lambda self, status=None: ({"id": "x", "name": "X"}, "/bin/x"))

    def run(*a, **k):
        if isinstance(result, Exception):
            raise result
        return result, []
    monkeypatch.setattr(engines, "run_session", run)
    app.start_session()
    assert bool(paused) == waits
