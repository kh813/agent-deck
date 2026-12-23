"""agent-deck's CLI mode (agent-deck.sh/.bat --cli -> python/scripts/setup/preflight.py -> python/scripts/cli/).

Covers: preflight.py's argument handling, the engine launch rules shared
with the app (pty.rs), the catalog logic ported from src/lib/skillCatalog.ts,
the terminal text helpers, and the catalog screen driven by scripted keys
against a fake terminal and a fake catalog API.
"""
import importlib.util
import json
import os
import sys
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "scripts"))

from cli import app as cli_app  # noqa: E402
from cli import catalog, engines, folder_dialog, term, widgets  # noqa: E402
from cli.text import TEXT, detect_lang, pick_lang, t  # noqa: E402


def _preflight():
    spec = importlib.util.spec_from_file_location("preflight_under_test", ROOT / "python" / "scripts" / "setup" / "preflight.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

# ── preflight.py ───────────────────────────────────────────────────────────

class TestPreflightArgs:
    def test_cli_flag_forms(self):
        pf = _preflight()
        assert pf.split_args([]) == (False, False, [])
        assert pf.split_args(["--cli"]) == (True, False, [])
        assert pf.split_args(["cli", "skills"]) == (True, False, ["skills"])
        assert pf.split_args(["--cli", "--skip-preflight", "start", "--engine", "claude"]) == \
            (True, True, ["start", "--engine", "claude"])
        assert pf.split_args(["start", "--cli"]) == (True, False, ["start"])

    def test_plain_run_does_only_the_checks(self, monkeypatch):
        pf = _preflight()
        called = []
        monkeypatch.setattr(pf, "run_checks", lambda **kw: called.append(kw) or 0)
        monkeypatch.setattr(pf, "run_cli", lambda args: pytest.fail("no CLI without --cli"))
        assert pf.main([]) == 0
        assert called == [{"interactive": False}]

    def test_cli_runs_checks_then_the_cli(self, monkeypatch):
        pf = _preflight()
        order = []
        monkeypatch.setattr(pf, "run_checks", lambda **kw: order.append("checks") or 0)
        monkeypatch.setattr(pf, "run_cli", lambda args: order.append(("cli", args)) or 0)
        assert pf.main(["--cli", "skills"]) == 0
        assert order == ["checks", ("cli", ["skills"])]

    def test_failed_checks_stop_the_cli(self, monkeypatch):
        pf = _preflight()
        monkeypatch.setattr(pf, "run_checks", lambda **kw: 3)
        monkeypatch.setattr(pf, "run_cli", lambda args: pytest.fail("must not start"))
        assert pf.main(["--cli"]) == 3

    def test_skip_preflight_and_script_commands_skip_the_checks(self, monkeypatch):
        pf = _preflight()
        monkeypatch.setattr(pf, "run_checks", lambda **kw: pytest.fail("no checks"))
        monkeypatch.setattr(pf, "run_cli", lambda args: 0)
        assert pf.main(["--cli", "--skip-preflight"]) == 0
        assert pf.main(["--cli", "catalog", "local"]) == 0
        assert pf.main(["--cli", "--help"]) == 0

    def test_checks_run_config_then_rebuild_with_the_venv_python(self, monkeypatch, tmp_path):
        pf = _preflight()
        py = pf.venv_python(tmp_path)
        py.parent.mkdir(parents=True)
        py.symlink_to(sys.executable) if sys.platform != "win32" else py.write_bytes(b"")
        monkeypatch.setattr(pf, "_runs", lambda p: True)
        calls = []
        monkeypatch.setattr(pf.subprocess, "call", lambda cmd, **kw: calls.append(cmd[1:]) or 0)
        cwd = Path.cwd()
        try:
            assert pf.run_checks(tmp_path) == 0
        finally:
            import os
            os.chdir(cwd)
        assert [c[1:] for c in calls] == [["config"], ["skills", "rebuild"]]
        assert all(c[0].endswith("setup.py") for c in calls)

    def test_cli_missing_from_an_old_python_folder(self, tmp_path, capsys):
        pf = _preflight()
        assert pf.run_cli([], root=tmp_path) == 1
        assert "python/scripts/cli/" in capsys.readouterr().out

    def test_checks_flag_means_checks_only(self, monkeypatch):
        # agent-deck.bat --checks (with no arguments the .bat starts the app)
        pf = _preflight()
        assert pf.split_args(["--checks"]) == (False, False, [])
        ran = []
        monkeypatch.setattr(pf, "run_checks", lambda **kw: ran.append(kw) or 0)
        monkeypatch.setattr(pf, "run_cli", lambda a: pytest.fail("no CLI for --checks"))
        assert pf.main(["--checks"]) == 0
        assert ran == [{"interactive": False}]

    def test_preflight_py_finds_the_install_root_three_folders_up(self):
        # python/scripts/setup/preflight.py since 2026-12-20 (it was at the root)
        assert _preflight().ROOT == ROOT

    def test_preflight_py_is_ascii_safe_and_lf(self):
        raw = (ROOT / "python" / "scripts" / "setup" / "preflight.py").read_bytes()
        assert b"\r\n" not in raw
        raw.decode("utf-8")

# ── Engines ────────────────────────────────────────────────────────────────

class TestEngines:
    def test_install_commands_copy_matches_the_apps(self):
        """python/scripts/cli/install_commands.json must equal the app's
        src-tauri/resources/install_commands.json (copy it over after a change)."""
        a = json.loads((ROOT / "python/scripts/cli/install_commands.json").read_text(encoding="utf-8"))
        b = json.loads((ROOT / "src-tauri/resources/install_commands.json").read_text(encoding="utf-8"))
        assert a == b

    def test_config_prefers_the_orgs_own(self, tmp_path):
        (tmp_path / "config").mkdir()
        (tmp_path / "agent_config.json").write_text(json.dumps({"engines": [{"id": "agy"}]}))
        assert engines.load_app_config(tmp_path)["engines"] == [{"id": "agy"}]
        (tmp_path / "config" / "agent_config.json").write_text(json.dumps({"engines": [{"id": "claude"}]}))
        assert engines.load_app_config(tmp_path)["engines"] == [{"id": "claude"}]

    def test_shipped_config_is_read(self):
        ids = [e["id"] for e in engines.engines(ROOT)]
        assert ids[:2] == ["agy", "claude"]

    def test_pick_engine_falls_back_to_an_installed_one(self):
        assert engines.pick_engine("agy", {"agy": False, "claude": True}, ["agy", "claude"]) == "claude"
        assert engines.pick_engine("claude", {"agy": True, "claude": True}, ["agy", "claude"]) == "claude"
        assert engines.pick_engine("agy", {}, ["agy", "claude"]) == "agy"

    def test_detect_prefers_the_install_bin(self, tmp_path):
        exe = "agy.exe" if sys.platform == "win32" else "agy"
        (tmp_path / "bin").mkdir()
        (tmp_path / "bin" / exe).write_text("")
        assert engines.detect("agy", root=tmp_path, commands={"agy": {"binary": "agy"}}) == str(tmp_path / "bin" / exe)

    def test_launch_args_like_pty_rs(self, tmp_path):
        (tmp_path / "AGENTS.md").write_text("RULES", encoding="utf-8")
        (tmp_path / "s.json").write_text("{}")
        args, warn = engines.resolve_launch_args(
            ["--settings", "${PROJECT_ROOT}/s.json", "--append-system-prompt", "${GUARDRAILS}", "--add-dir", "${PROJECT_ROOT}"],
            tmp_path)
        assert args[:2] == ["--settings", f"{tmp_path}/s.json"]
        assert args[3].startswith("# agent-deck guardrails") and args[3].endswith("RULES")
        assert args[4:] == ["--add-dir", str(tmp_path)]
        assert warn == []

    def test_missing_settings_file_is_dropped_with_a_warning(self, tmp_path):
        args, warn = engines.resolve_launch_args(["--settings", "${PROJECT_ROOT}/nope.json", "-x"], tmp_path)
        assert args == ["-x"]
        assert len(warn) == 1 and "nope.json" in warn[0]

    def test_guardrails_wording_matches_pty_rs(self):
        rs = (ROOT / "src-tauri/src/pty.rs").read_text(encoding="utf-8")
        text = engines.format_guardrails(Path("/X"), "BODY")
        for piece in ["# agent-deck guardrails", "the agent-deck install folder", "never touch folders other agent-deck tabs are working in"]:
            assert piece in text and piece in rs

    def test_session_env(self, tmp_path):
        env = engines.session_env("cli-1", tmp_path, base={"PATH": "/usr/bin", "AGENT_DECK_NONINTERACTIVE": "1"})
        assert env["AGENT_DECK_SESSION_ID"] == "cli-1"
        assert env["AGENT_DECK_ROOT"] == str(tmp_path)
        assert Path(env["AGENT_DECK_TMP"]).is_dir()
        assert "AGENT_DECK_NONINTERACTIVE" not in env
        assert env["PATH"].split(engines.os.pathsep)[0] == str(tmp_path / "bin")
        assert env["PATH"].endswith("/usr/bin")

    def test_run_session_passes_args_and_cleans_tmp(self, tmp_path, monkeypatch):
        seen = {}

        def fake_call(cmd, cwd=None, env=None):
            seen.update(cmd=cmd, cwd=cwd, tmp=env["AGENT_DECK_TMP"])
            return 7
        monkeypatch.setattr(engines.subprocess, "call", fake_call)
        code, _ = engines.run_session({"id": "claude", "args": ["--add-dir", "${PROJECT_ROOT}"]}, "/bin/claude",
                                      tmp_path, ["hello"], root=tmp_path)
        assert code == 7
        assert seen["cmd"] == ["/bin/claude", "--add-dir", str(tmp_path), "hello"]
        assert not Path(seen["tmp"]).exists()

# ── App helpers ────────────────────────────────────────────────────────────

class TestAppHelpers:
    def test_parse_args(self):
        assert cli_app.parse_args([]) == ("menu", {"lang": None, "engine": None, "cwd": None, "channel": None}, [])
        cmd, opts, rest = cli_app.parse_args(["start", "--engine", "claude", "--cwd", "/tmp", "--", "-p", "hi"])
        assert (cmd, opts["engine"], opts["cwd"], rest) == ("start", "claude", "/tmp", ["-p", "hi"])
        assert cli_app.parse_args(["--help"])[0] == "help"
        assert cli_app.parse_args(["--engine"])[0] is None

    def test_folder_history(self):
        st = {}
        for f in ["a", "b", "a", "c", "d", "e", "f"]:
            cli_app.remember_folder(st, f)
        assert st["folders"] == ["f", "e", "d", "c", "a"]
        assert st["cwd"] == "f"

    def test_state_roundtrip(self, tmp_path):
        p = tmp_path / "x" / "s.json"
        cli_app.save_state({"engine": "claude"}, p)
        assert cli_app.load_state(p) == {"engine": "claude"}
        p.write_text("not json")
        assert cli_app.load_state(p) == {}

    def test_update_channel(self, tmp_path):
        assert cli_app.update_kind({}) == "github"
        (tmp_path / "config.toml").write_text('[drive]\norg_release_prod_file_id = "P1"\norg_release_test_file_id = ""\n')
        ids = cli_app.org_release_ids(tmp_path)
        assert ids == {"org-prod": "P1"}
        assert cli_app.update_kind(ids) == "org-prod"
        assert cli_app.update_args("org-prod", ids, "apply") == ["apply", "--drive-file-id", "P1"]
        assert cli_app.update_kind({"org-test": "T"}) == "none"

    def test_update_test_channel(self):
        # Plain install: GitHub's latest release, or its newest pre-release (--test).
        assert cli_app.update_kind({}, "test") == "github-test"
        assert cli_app.update_args("github-test", {}, "check") == ["check", "--test"]
        assert cli_app.update_args("github", {}, "check") == ["check"]
        assert cli_app.update_channels({}) == [("stable", "github"), ("test", "github-test")]
        # Org-managed install: only its own Drive channels, never raw GitHub.
        ids = {"org-prod": "P1", "org-test": "T1"}
        assert cli_app.update_kind(ids, "stable") == "org-prod"
        assert cli_app.update_kind(ids, "test") == "org-test"
        assert cli_app.update_args("org-test", ids, "apply") == ["apply", "--drive-file-id", "T1"]
        assert cli_app.update_channels(ids) == [("stable", "org-prod"), ("test", "org-test")]
        assert cli_app.update_kind({"org-prod": "P1"}, "test") == "none"
        assert cli_app.update_channels({"org-prod": "P1"}) == [("stable", "org-prod")]
        assert cli_app.update_channels({"org-test": "T1"}) == [("test", "org-test")]

    def test_update_channel_options(self):
        assert cli_app.parse_args(["update"])[1]["channel"] is None
        assert cli_app.parse_args(["update", "--test"])[1]["channel"] == "test"
        assert cli_app.parse_args(["update", "--stable"])[1]["channel"] == "stable"
        cmd, opts, rest = cli_app.parse_args(["--test", "update"])
        assert (cmd, opts["channel"], rest) == ("update", "test", [])

    def test_never_updates_a_dev_checkout(self):
        assert cli_app.is_dev_checkout(ROOT)

    def test_main_rejects_unknown_commands(self, capsys):
        assert cli_app.main(["bogus"]) == 2
        assert cli_app.main(["--help"]) == 0

# ── Text ───────────────────────────────────────────────────────────────────

class TestAbout:
    def test_version_matches_the_app(self):
        """Bump python/scripts/cli/__init__.py together with package.json."""
        pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        assert cli_app.__version__ == pkg["version"]

    @pytest.mark.parametrize("lang,title,version", [
        ("ja", "agent-deck について", "バージョン"), ("en", "About agent-deck", "Version")])
    @pytest.mark.parametrize("size", [(120, 30), (60, 16)])
    def test_menu_opens_it_as_a_dialog_and_comes_back(self, monkeypatch, lang, title, version, size):
        app = cli_app.App.__new__(cli_app.App)
        app.lang, app.state = lang, {}
        monkeypatch.setattr(app, "engine_status", lambda: [({"id": "agy", "name": "agy"}, "/bin/agy")])
        app.term = FakeTerm(["up", "up", "enter", "esc", "q"], size=size)  # just above Quit
        app.main_menu()
        dialog, after = app.term.frames[-2:]
        assert f"┌ {title} ─" in dialog
        assert f"{version} {cli_app.__version__}" in dialog
        assert "└" in dialog
        assert f"▸ {title}" in after and "┌" not in after


class TestText:
    def test_every_used_key_exists(self):
        import re
        pat = re.compile(r"""(?:\bt\(\s*(?:self\.)?lang\s*,|self\.T\()\s*["']([A-Za-z_]+)["']""")
        for f in (ROOT / "python/scripts/cli").glob("*.py"):
            for key in pat.findall(f.read_text(encoding="utf-8")):
                assert key in TEXT, f"{f.name}: missing text {key}"

    def test_lang(self):
        assert detect_lang(["ja_JP.UTF-8"]) == "ja"
        assert detect_lang(["en_US.UTF-8"]) == "en"
        assert detect_lang([]) == "en"
        assert t("en", "exported", path="/x.zip") == "Saved to /x.zip."
        assert pick_lang("日本語 / English", "ja") == "日本語"

    def test_catalog_wording_matches_the_app(self):
        ts = (ROOT / "src/lib/skillCatalog.ts").read_text(encoding="utf-8")
        for key in ["confirmShare", "confirmUnshare", "confirmDelete", "confirmUninstall", "tabCatalog", "tabMine"]:
            assert TEXT[key][0] in ts, key

# ── Terminal helpers ───────────────────────────────────────────────────────

class TestTerm:
    def test_width_counts_japanese_as_two(self):
        assert term.width("abc") == 3
        assert term.width("経費") == 4
        assert term.fit("経費精算", 5) == "経費…"[:2] + "…" + " " * (5 - term.width("経費…"))
        assert term.width(term.fit("経費精算です", 7)) == 7

    def test_wrap_and_slice(self):
        assert term.wrap("abcdef", 3) == ["abc", "def"]
        assert term.wrap("a\nb", 10) == ["a", "b"]
        assert all(term.width(l) <= 4 for l in term.wrap("あいうえお", 4))
        assert term.slice_cols("あいう", 1, 5) == " い "
        assert term.width(term.slice_cols("abc", 0, 6)) == 6

    def test_seg_line_is_exact_width(self):
        line = term.seg_line([("名前", "bold"), (" tail", "")], 10)
        import re
        assert term.width(re.sub(r"\x1b\[[0-9;]*m", "", line)) == 10

    def test_escape_sequences(self):
        assert term._parse_esc("[A") == "up"
        assert term._parse_esc("[5~") == "pgup"
        assert term._parse_esc("[1;5C") == "right"
        assert term._parse_esc("OB") == "down"
        assert term._parse_esc("[Z") == "backtab"

# ── Catalog logic (skillCatalog.ts) ────────────────────────────────────────

def L(name, root="personal", **kw):
    return {"name": name, "root": root, "enabled": True, "owner": "", "mine": root == "personal",
            "shared": False, "description": "", **kw}


class TestCatalogLogic:
    def test_parse_api_output(self):
        out = 'noise\n@@AGENT_DECK_JSON@@ {"ok":false}\n@@AGENT_DECK_JSON@@ {"ok":true,"data":{"n":1}}\n'
        assert catalog.parse_api_output(out) == {"ok": True, "data": {"n": 1}}
        assert catalog.parse_api_output("Traceback") is None

    def test_marker_matches_the_script(self):
        py = (ROOT / "python/scripts/setup/skills_catalog.py").read_text(encoding="utf-8")
        assert f'API_MARKER = "{catalog.API_MARKER}"' in py

    def test_call_api_runs_the_real_script(self):
        r = catalog.call_api("read", ["my-skills", "common"])
        assert r["ok"], r
        assert r["data"]["name"] == "my-skills"

    def test_outdated_script(self, tmp_path):
        old = tmp_path / "old.py"
        old.write_text("print('help')")
        assert catalog.call_api("local", script=old)["error"]["code"] == "script_outdated"

    def test_filter(self):
        skills = [{"name": "expense", "owner": "taro", "description": "経費精算"},
                  {"name": "pdf", "owner": "hanako", "description": "けいひ"},
                  {"name": "other", "owner": "expense-team", "description": ""}]
        assert [s["name"] for s in catalog.filter_skills(skills, "expense")] == ["expense", "other"]
        assert [s["name"] for s in catalog.filter_skills(skills, "ケイヒ")] == ["pdf"]
        assert [s["name"] for s in catalog.filter_skills(skills, "ＰＤＦ")] == ["pdf"]
        assert catalog.filter_skills(skills, "") == skills

    def test_local_actions(self):
        assert catalog.local_actions(L("x", "common")) == ["view"]
        assert catalog.local_actions(L("x", "catalog")) == ["view", "disable", "export", "uninstall"]
        assert catalog.local_actions(L("x", "catalog", auto_sync=True)) == ["view", "disable", "export"]
        assert catalog.local_actions(L("x")) == ["edit", "share", "disable", "export", "delete"]
        assert catalog.local_actions(L("x", shared=True)) == ["edit", "reshare", "unshare", "disable", "export", "delete"]
        assert catalog.local_actions(L("x", shared=True, enabled=False)) == ["edit", "unshare", "enable", "export", "delete"]
        assert catalog.op_for_action("reshare") == "share"
        assert catalog.op_for_action("edit") is None

    def test_owners_and_cards(self):
        sk = [{"owner": "zed"}, {"owner": "_default"}, {"owner": "me"}, {"owner": "amy"}]
        assert catalog.catalog_owners(sk, "me") == ["_default", "me", "amy", "zed"]
        assert catalog.catalog_card_action({"installed": None})[0] == "import"
        assert catalog.catalog_card_action({"installed": "catalog"})[0] == "reimport"
        assert catalog.catalog_card_action({"installed": "common"}) == (None, "builtin")

    def test_export_names(self):
        assert catalog.export_file_name(["a"]) == "a.zip"
        assert catalog.export_file_name(["a", "b"], date(2026, 12, 19)) == "agent-deck-skills-20261219.zip"

    def test_drafts_and_skill_md_roundtrip(self):
        md = catalog.compose_skill_md("weekly-report", "週報を作る", "# 手順\n1. やる")
        d = catalog.parse_skill_md(md)
        assert d == {"name": "weekly-report", "description": "週報を作る", "body": "# 手順\n1. やる"}
        assert catalog.draft_problem(d, True) is None
        assert catalog.draft_problem({**d, "name": "Bad Name"}, True) == "name"
        assert catalog.draft_problem({**d, "description": " "}, False) == "description"
        assert catalog.parse_skill_md("no header") is None
        assert catalog.parse_skill_md('---\r\nname: x\r\ndescription: "a: b"\r\n---\r\nbody')["description"] == "a: b"

    def test_template_matches_the_app(self):
        ts = (ROOT / "src/lib/skillCatalog.ts").read_text(encoding="utf-8")
        for lang in ("ja", "en"):
            body = catalog.skill_template(lang, "x").split("\n", 1)[1]  # past the title line
            assert body in ts.replace("\\`", "`")

# ── The catalog screen, driven by keys ─────────────────────────────────────

class FakeTerm:
    def __init__(self, keys, size=(120, 30)):
        self.keys = list(keys)
        self._size = size
        self.frames = []

    def size(self):
        return self._size

    def draw(self, lines):
        self.frames.append("\n".join(term.plain(l) for l in lines))

    def read_key(self, timeout=None):
        if timeout == 0:
            return None
        if not self.keys:
            raise AssertionError("ran out of keys; last frame:\n" + (self.frames[-1] if self.frames else ""))
        return self.keys.pop(0)

    @contextmanager
    def suspended(self):
        yield


class FakeApi:
    def __init__(self):
        self.calls = []
        self.local = [L("mine-1", shared=True), L("added", "catalog", owner="taro", mine=False), L("builtin-1", "common")]

    def __call__(self, op, args, data):
        self.calls.append((op, args, data))
        if op in ("catalog-cached", "catalog"):
            return {"ok": True, "data": {"skills": [
                {"name": "expense", "owner": "taro", "modified": "2026-12-01", "description": "経費精算", "installed": None},
                {"name": "slides", "owner": "_default", "modified": "2026-11-01", "description": "スライド", "installed": "catalog"},
            ], "offline": False, "me": "hiro"}}
        if op == "local":
            return {"ok": True, "data": {"skills": self.local}}
        if op == "read":
            return {"ok": True, "data": {"name": args[0], "root": args[1], "content": "---\nname: x\n---\nBODY",
                                         "editable": args[1] == "personal", "description": "d", "body": "BODY"}}
        return {"ok": True, "data": {}}


def ops(api):
    return [(op, args) for op, args, _ in api.calls if op not in ("catalog-cached", "catalog", "local")]


class TestCatalogScreen:
    def test_browse_filter_and_import(self):
        api = FakeApi()
        keys = ["/", "e", "x", "p", "enter", "i", "q"]
        ft = FakeTerm(keys)
        catalog.CatalogScreen(ft, "ja", api=api).loop()
        assert ("import", ["taro/expense"]) in ops(api)
        assert ("rebuild", []) in ops(api)
        assert any("expense" in f and "経費精算" in f for f in ft.frames)
        assert any("完了しました" in f for f in ft.frames)

    def test_unshare_asks_first(self):
        api = FakeApi()
        # catalog -> My Skills, actions for mine-1: edit, improve?, reshare, unshare ...
        ft = FakeTerm(["tab", "enter", "down", "down", "enter", "n", "enter", "down", "down", "enter", "y", "q"])
        catalog.CatalogScreen(ft, "en", api=api).loop()
        # the first confirmation was answered No, the second Yes
        assert ops(api).count(("unshare", ["mine-1"])) == 1
        assert any("Remove \"mine-1\" from the catalog?" in f for f in ft.frames)

    def test_view_builtin_skill(self):
        api = FakeApi()
        ft = FakeTerm(["3", "end", "v", "q", "q"])
        catalog.CatalogScreen(ft, "en", api=api).loop()
        assert ("read", ["builtin-1", "common"]) in ops(api)
        assert any("BODY" in f for f in ft.frames)
        assert any("Built-in skills (1)" in f for f in ft.frames)

    def test_no_catalog_hides_the_tab(self):
        class NoCatalog(FakeApi):
            def __call__(self, op, args, data):
                if op.startswith("catalog"):
                    self.calls.append((op, args, data))
                    return {"ok": False, "error": {"code": "no_catalog", "message": ""}}
                return super().__call__(op, args, data)
        api = NoCatalog()
        ft = FakeTerm(["q"])
        s = catalog.CatalogScreen(ft, "en", api=api)
        s.loop()
        assert s.tab == "mine" and s.no_catalog
        assert "Catalog " not in ft.frames[-1].split("\n")[0].replace("Skill Catalog", "")

    def test_errors_are_shown(self):
        class Failing(FakeApi):
            def __call__(self, op, args, data):
                if op == "import":
                    return {"ok": False, "error": {"code": "timeout", "message": ""}}
                return super().__call__(op, args, data)
        ft = FakeTerm(["i", "q"])
        catalog.CatalogScreen(ft, "en", api=Failing()).loop()
        assert any("Timed out" in f for f in ft.frames)

    def test_narrow_terminal_still_draws(self):
        ft = FakeTerm(["down", "q"], size=(60, 16))
        catalog.CatalogScreen(ft, "ja", api=FakeApi()).loop()
        assert all(len(f.split("\n")) == 16 for f in ft.frames)

    def test_create_new_skill_through_the_editor(self, monkeypatch):
        api = FakeApi()

        def fake_editor(cmd):
            path = Path(cmd[-1])
            text = path.read_text(encoding="utf-8").replace("description: \n", "description: 週報を作る\n")
            path.write_text(text, encoding="utf-8")
            return 0
        monkeypatch.setattr(catalog, "editor_command", lambda: ["fake-editor"])
        monkeypatch.setattr(catalog.subprocess, "call", fake_editor)
        typed = list("weekly-report")
        ft = FakeTerm(["tab", "n", *typed, "enter", "q"])
        catalog.CatalogScreen(ft, "ja", api=api).loop()
        create = [d for op, _, d in api.calls if op == "create"]
        assert create and create[0]["name"] == "weekly-report"
        assert create[0]["description"] == "週報を作る"
        assert "## 手順" in create[0]["body"]


class TestWidgets:
    def test_confirm_and_select(self):
        bg = widgets.blank
        assert widgets.confirm(FakeTerm(["y"]), bg, "ok?", "en") is True
        assert widgets.confirm(FakeTerm(["esc"]), bg, "ok?", "en") is False
        assert widgets.confirm(FakeTerm(["left", "enter"]), bg, "ok?", "en", default=False) is True
        assert widgets.select(FakeTerm(["down", "enter"]), bg, "T", ["a", "b"], "en") == 1
        assert widgets.select(FakeTerm(["2"]), bg, "T", ["a", "b"], "en") == 1
        assert widgets.prompt(FakeTerm(list("ab") + ["backspace", "c", "enter"]), bg, "T", "en") == "ac"
        assert widgets.prompt(FakeTerm(["esc"]), bg, "T", "en", initial="x") is None

    def test_busy_returns_and_raises(self):
        assert widgets.busy(FakeTerm([]), widgets.blank, "w", lambda: 5) == 5
        with pytest.raises(ValueError):
            widgets.busy(FakeTerm([]), widgets.blank, "w", lambda: (_ for _ in ()).throw(ValueError()))


# ── Choosing the working folder (2026-12-20: arbitrary folders failed) ───────

class TestFolderChoice:
    """A folder dragged from Finder into Terminal arrives shell-escaped
    (`My\\ Folder `) and was "not found"; the field also started with the
    current folder in it, so whatever was typed or dropped was appended to
    that; and the CLI had already moved into the install root, so the
    folder it was started from was never offered."""

    @pytest.fixture
    def folders(self, tmp_path):
        target = tmp_path / "my folder (1)" / "日本語 & co"
        target.mkdir(parents=True)
        return tmp_path, target

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell escapes")
    def test_dragged_in_paths_are_unescaped(self, folders):
        base, target = folders
        escaped = str(target).replace(" ", "\\ ").replace("(", "\\(").replace(")", "\\)").replace("&", "\\&")
        for typed in (str(target), escaped + " ", f"'{target}'", f'"{target}"', f"  {target}  "):
            assert cli_app.parse_folder_input(typed, "/", is_windows=False) == str(target.resolve()), typed

    def test_windows_quotes_and_backslashes(self, folders, monkeypatch):
        base, target = folders
        assert cli_app.parse_folder_input(f'"{target}"', "/", is_windows=True) == str(target.resolve())
        assert cli_app.parse_folder_input(str(target), "/", is_windows=True) == str(target.resolve())

    def test_relative_paths_are_taken_from_where_the_cli_started(self, folders):
        base, target = folders
        rel = str(target.relative_to(base))
        assert cli_app.parse_folder_input(rel, str(base)) == str(target.resolve())

    def test_home_and_missing(self, folders, monkeypatch):
        base, target = folders
        monkeypatch.setenv("HOME", str(base))
        monkeypatch.setenv("USERPROFILE", str(base))
        assert cli_app.parse_folder_input("~/" + target.relative_to(base).as_posix(), "/") == str(target.resolve())
        assert cli_app.parse_folder_input(str(base / "nope"), "/") is None
        assert cli_app.parse_folder_input("   ", "/") is None
        assert cli_app.parse_folder_input("'unbalanced", str(base)) is None

    def test_typing_replaces_the_prefilled_folder(self):
        bg = widgets.blank
        got = widgets.prompt(FakeTerm(list("/new") + ["enter"]), bg, "T", "en", initial="/old", replace_initial=True)
        assert got == "/new"
        # an editing key first keeps the text to edit
        got = widgets.prompt(FakeTerm(["backspace"] + list("x") + ["enter"]), bg, "T", "en", initial="/old",
                             replace_initial=True)
        assert got == "/olx"
        got = widgets.prompt(FakeTerm(["enter"]), bg, "T", "en", initial="/old", replace_initial=True)
        assert got == "/old"
        # without replace_initial: appended, as before
        assert widgets.prompt(FakeTerm(list("x") + ["enter"]), bg, "T", "en", initial="/old") == "/oldx"

    def _app(self, keys, here, state=None):
        app = cli_app.App.__new__(cli_app.App)
        app.term, app.lang, app.state, app.here = FakeTerm(keys), "en", state or {}, here
        return app

    def test_pick_folder_with_a_dropped_folder(self, folders, monkeypatch):
        base, target = folders
        monkeypatch.setattr(cli_app, "save_state", lambda s, path=None: None)
        typed = str(target) if sys.platform == "win32" else str(target).replace(" ", "\\ ").replace("(", "\\(") \
            .replace(")", "\\)").replace("&", "\\&") + " "
        # "Browse…" -> the folder dialog -> Tab Tab to its folder-name field
        app = self._app(["end", "enter", "tab", "tab", *typed, "enter"], str(base), {"cwd": str(base)})
        app.pick_folder(widgets.blank)
        assert app.state["cwd"] == str(target.resolve())
        assert app.folder() == str(target.resolve())

    def test_pick_folder_offers_the_folder_the_cli_started_in(self, folders, monkeypatch):
        base, target = folders
        monkeypatch.setattr(cli_app, "save_state", lambda s, path=None: None)
        app = self._app(["down", "enter"], str(target))  # [default, current dir, other]
        app.pick_folder(widgets.blank)
        assert app.state["cwd"] == str(target)
        assert "Current directory" in app.term.frames[0]

    def test_a_missing_folder_says_so_and_keeps_the_choice(self, folders, monkeypatch):
        base, target = folders
        monkeypatch.setattr(cli_app, "save_state", lambda s, path=None: None)
        app = self._app(["end", "enter", "tab", "tab", *"/no/such/folder", "enter", "esc"], str(base),
                        {"cwd": str(target)})
        app.pick_folder(widgets.blank)
        assert app.state["cwd"] == str(target)
        assert "/no/such/folder" in app.term.frames[-1].replace("\n", "")

    def test_caller_cwd_comes_from_the_environment_once(self, folders, monkeypatch):
        base, target = folders
        monkeypatch.setenv("AGENT_DECK_CALLER_CWD", str(target))
        assert cli_app.caller_cwd() == str(target)
        assert "AGENT_DECK_CALLER_CWD" not in os.environ, "a session must not inherit it"
        assert cli_app.caller_cwd() == os.getcwd()
        monkeypatch.setenv("AGENT_DECK_CALLER_CWD", str(base / "gone"))
        assert cli_app.caller_cwd() == os.getcwd()

    def test_preflight_py_records_it_before_changing_folder(self, monkeypatch, tmp_path):
        pf = _preflight()
        monkeypatch.delenv("AGENT_DECK_CALLER_CWD", raising=False)
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(pf, "run_cli", lambda a: 0)
        assert pf.main(["--cli", "--skip-preflight"]) == 0
        assert os.environ["AGENT_DECK_CALLER_CWD"] == os.getcwd()
        # set by a wrapper already: kept
        monkeypatch.setenv("AGENT_DECK_CALLER_CWD", "/from/wrapper")
        pf.main(["--cli", "--skip-preflight"])
        assert os.environ["AGENT_DECK_CALLER_CWD"] == "/from/wrapper"

    @pytest.mark.skipif(sys.platform == "win32", reason="runs agent-deck.sh with bash")
    def test_agent_deck_sh_passes_the_callers_folder(self, tmp_path):
        import shutil
        import subprocess
        tree = tmp_path / "install"
        (tree / "python" / "scripts" / "setup").mkdir(parents=True)
        (tree / "python" / "scripts" / "cli").mkdir(parents=True)
        shutil.copy(ROOT / "agent-deck.sh", tree / "agent-deck.sh")
        shutil.copy(ROOT / "python" / "scripts" / "setup" / "preflight.py", tree / "python" / "scripts" / "setup")
        (tree / "python" / "scripts" / "cli" / "__init__.py").write_text("", encoding="utf-8")
        (tree / "python" / "scripts" / "cli" / "app.py").write_text(
            "import os, pathlib\n"
            "def main(args):\n"
            "    pathlib.Path(__file__).resolve().parents[3].joinpath('seen.txt').write_text(\n"
            "        os.environ['AGENT_DECK_CALLER_CWD'] + '|' + os.getcwd(), encoding='utf-8')\n"
            "    return 0\n", encoding="utf-8")
        elsewhere = tmp_path / "work dir"
        elsewhere.mkdir()
        bindir = tmp_path / "_bin"
        bindir.mkdir()
        (bindir / "python3").symlink_to(sys.executable)
        env = dict(os.environ, PATH=f"{bindir}:/usr/bin:/bin")
        env.pop("AGENT_DECK_CALLER_CWD", None)
        subprocess.run(["bash", str(tree / "agent-deck.sh"), "--cli", "--skip-preflight"], cwd=elsewhere, env=env,
                       check=True, capture_output=True, text=True)
        caller, cwd = (tree / "seen.txt").read_text(encoding="utf-8").split("|")
        assert Path(caller).resolve() == elsewhere.resolve()
        assert Path(cwd).resolve() == tree.resolve()



# ── The folder dialog (modelled on zee's "Open Folder") ──────────────────────

class TestFolderDialog:
    @pytest.fixture
    def tree(self, tmp_path):
        root = tmp_path / "t"
        for d in ("", "alpha", "beta", "Bravo", "プロジェクト", ".secret", "alpha/inner"):
            (root / d).mkdir()
        (root / "zfile.txt").write_text("x" * 2048, encoding="utf-8")
        (root / ".dotfile").write_text("", encoding="utf-8")
        return root

    def names(self, b):
        return [e.name for e in b.entries]

    def test_lists_parent_then_folders_then_files_without_hidden(self, tree):
        b = folder_dialog.FolderBrowser(tree)
        assert self.names(b) == ["..", "alpha", "beta", "Bravo", "プロジェクト", "zfile.txt"]
        assert [e.is_dir for e in b.entries] == [True, True, True, True, True, False]
        b.key("alt-h")
        assert ".secret" in self.names(b) and ".dotfile" in self.names(b)
        b.key(".")
        assert ".secret" not in self.names(b)

    def test_enter_opens_and_backspace_goes_up_to_where_we_were(self, tree):
        b = folder_dialog.FolderBrowser(tree)
        b.key("down")  # alpha
        b.key("enter")
        assert b.cwd == tree.resolve() / "alpha"
        assert self.names(b) == ["..", "inner"]
        b.key("backspace")
        assert b.cwd == tree.resolve()
        assert b.entries[b.index].name == "alpha", "the folder we came from stays selected"
        b.key("home")
        b.key("enter")  # ..
        assert b.cwd == tree.resolve().parent

    def test_enter_on_a_file_does_nothing(self, tree):
        b = folder_dialog.FolderBrowser(tree)
        b.key("end")
        assert b.entries[b.index].name == "zfile.txt"
        assert b.key("enter") is None and b.cwd == tree.resolve()

    def test_typeahead(self, tree):
        b = folder_dialog.FolderBrowser(tree)
        b.key("b")
        assert b.entries[b.index].name == "beta"
        b.key("b")  # the same letter again: the next match
        assert b.entries[b.index].name == "Bravo"
        b._typed = ("", 0.0)
        b.key("プ")  # what an IME sends
        assert b.entries[b.index].name == "プロジェクト"
        b._typed = ("", 0.0)
        b.key("a"); b.key("l")  # several letters: a prefix
        assert b.entries[b.index].name == "alpha"

    def test_choosing_the_folder_shown(self, tree):
        b = folder_dialog.FolderBrowser(tree)
        b.key("down")
        b.key("enter")
        assert b.key("ctrl-o") == ("done", str(tree.resolve() / "alpha"))
        b2 = folder_dialog.FolderBrowser(tree)
        for _ in range(3):
            b2.key("tab")
        assert b2.focus == "button"
        assert b2.key("enter") == ("done", str(tree.resolve()))
        assert folder_dialog.FolderBrowser(tree).key("esc") == ("cancel", None)

    def test_tab_cycles_and_backtab_reverses(self, tree):
        b = folder_dialog.FolderBrowser(tree)
        seen = [b.focus]
        for _ in range(4):
            b.key("tab")
            seen.append(b.focus)
        assert seen == ["list", "nav", "input", "button", "list"]
        b.key("backtab")
        assert b.focus == "button"

    def test_quick_jumps(self, tree, monkeypatch):
        home = tree / "alpha"
        (home / "Documents").mkdir()
        monkeypatch.setattr(folder_dialog.Path, "home", classmethod(lambda cls: home))
        b = folder_dialog.FolderBrowser(tree / "beta")
        b.key("tab")
        assert b.focus == "nav"
        b.key("right"); b.key("right")  # ~
        b.key("enter")
        assert b.cwd == home.resolve()
        b.key("right")  # Docs
        b.key("enter")
        assert b.cwd == (home / "Documents").resolve()
        b.key("right")  # Downloads: missing -> an error, stays put
        b.key("enter")
        assert b.cwd == (home / "Documents").resolve() and b.error
        b.key("left"); b.key("left"); b.key("left")  # /
        b.key("enter")
        assert b.cwd == Path(tree.anchor).resolve()

    def test_typed_relative_path_in_the_name_field(self, tree):
        b = folder_dialog.FolderBrowser(tree)
        b.key("tab"); b.key("tab")
        for c in "alpha/inner":
            b.key(c)
        assert b.key("enter") == ("done", str((tree / "alpha" / "inner").resolve()))

    def test_empty_name_field_chooses_the_folder_shown(self, tree):
        b = folder_dialog.FolderBrowser(tree)
        b.key("tab"); b.key("tab")
        assert b.key("enter") == ("done", str(tree.resolve()))

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX drag-and-drop escapes")
    def test_a_folder_dropped_on_the_list_goes_to_the_name_field(self, tree):
        b = folder_dialog.FolderBrowser(tree / "beta")
        dropped = str(tree / "プロジェクト").replace(" ", "\\ ") + " "
        for c in dropped:
            b.key(c)
        assert b.focus == "input"
        assert b.key("enter") == ("done", str((tree / "プロジェクト").resolve()))

    def test_unreadable_start_falls_back_home(self, tmp_path, monkeypatch):
        monkeypatch.setattr(folder_dialog.Path, "home", classmethod(lambda cls: tmp_path))
        b = folder_dialog.FolderBrowser(tmp_path / "missing")
        assert b.cwd == tmp_path.resolve()

    def test_drawn_dialog_fits_and_shows_its_parts(self, tree):
        ft = FakeTerm(["down", "esc"], size=(100, 28))
        assert folder_dialog.choose_folder(ft, widgets.blank, "ja", str(tree)) is None
        frame = ft.frames[-1]
        lines = [l for l in frame.splitlines() if "│" in l]
        assert len({term.width(l.rstrip()) for l in lines}) == 1, "every box row is the same width"
        path_row, rest = lines[0], "\n".join(lines[1:])
        assert "…" not in rest, "no column clipped"
        # a long path keeps its end (where you are), not its start
        assert path_row.split("│")[1].strip().endswith(str(tree.resolve())[-20:])
        for part in ("隠しファイルを表示", " 書類 ", "ダウンロード", "名前", "サイズ", "更新日時",
                     "alpha/", "zfile.txt", "2.0 KB", "フォルダ名:", "[ このフォルダを選択 ]", "Ctrl+O"):
            assert part in frame, part

    def test_human_size(self):
        assert folder_dialog.human_size(0) == "0 B"
        assert folder_dialog.human_size(2048) == "2.0 KB"
        assert folder_dialog.human_size(5 * 1024 ** 3) == "5.0 GB"


class TestTermKeys:
    """The POSIX reader (fed through its pending buffer) and the Windows one
    (a stand-in msvcrt), on any OS: read_key() picks one by platform."""

    def _posix(self, data):
        t = term.Terminal()
        t._pending = data
        t._read_byte_chunk = lambda timeout: b""  # nothing more from the "keyboard"
        return t._read_key_posix

    def test_alt_letter_is_not_esc(self):
        read = self._posix("\x1bhx")
        assert read(0) == "alt-h"
        assert read(0) == "x"

    def test_a_bare_esc_is_still_esc(self):
        assert self._posix("\x1b")(0) == "esc"

    def test_ctrl_o(self):
        assert self._posix("\x0f")(0) == "ctrl-o"

    def test_windows_ctrl_o_and_shift_tab(self, monkeypatch):
        class FakeMsvcrt:
            def __init__(self, chars):
                self.chars = list(chars)

            def kbhit(self):
                return bool(self.chars)

            def getwch(self):
                return self.chars.pop(0)

        fake = FakeMsvcrt(["\x0f", "\x00", "\x0f", "."])
        monkeypatch.setattr(term, "msvcrt", fake, raising=False)
        t = term.Terminal()
        assert t._read_key_windows(0) == "ctrl-o"
        assert t._read_key_windows(0) == "backtab"
        assert t._read_key_windows(0) == "."  # toggles hidden files there
