"""
Regression test for setup.py's _prompt() non-interactive handling.

The bug: _prompt() relied on input() raising EOFError when stdin has no
more data to degrade to an empty answer for setup_config()'s email/OAuth
prompts during preflight's non-interactive invocation. This works when
stdin is closed (immediate EOF) -- confirmed fine on Mac -- but confirmed
for real on Windows: a genuinely fresh install's first-time setup hung
indefinitely at the email prompt. A first attempt added a sys.stdin.isatty()
guard, reasoning it would be False for both a closed and an "open but
inert" stdin -- but confirmed for real that this ALSO still hung: isatty()
is apparently not a reliable signal in whatever way Tauri's
pre_launch_command wires up a spawned child's stdin on Windows.

Fix: stop trying to infer non-interactivity from stdin's own properties
at all. preflight.sh/.bat now export AGENT_DECK_NONINTERACTIVE=1 before
calling `setup.py config`/`init` -- an explicit, deterministic signal from
the caller that doesn't depend on guessing platform-specific stdio
plumbing. isatty()/EOFError remain as a fallback for other invocation
contexts (e.g. running this file directly without that env var set).

Run:
  pytest python/tests/test_setup_prompt.py -v
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "scripts" / "setup"))

import setup as agent_setup  # noqa: E402


class TestPromptNonInteractive:
    def test_returns_empty_without_calling_input_when_env_var_set(self, monkeypatch):
        """The deterministic path: preflight.sh/.bat set this before calling
        setup.py, regardless of what stdin looks like."""
        monkeypatch.setenv("AGENT_DECK_NONINTERACTIVE", "1")
        # Even if stdin looks interactive, the env var must win outright --
        # this is exactly the scenario that made the isatty()-only guard
        # insufficient on a real Windows machine.
        monkeypatch.setattr(agent_setup.sys.stdin, "isatty", lambda: True)

        def _fail_if_called(msg):
            raise AssertionError(
                "_prompt() called input() despite AGENT_DECK_NONINTERACTIVE "
                "being set -- this is exactly what hung forever on a "
                "genuinely fresh Windows install."
            )

        monkeypatch.setattr("builtins.input", _fail_if_called)

        assert agent_setup._prompt("  Email: ") == ""

    def test_returns_empty_without_calling_input_when_stdin_is_not_a_tty(self, monkeypatch):
        monkeypatch.delenv("AGENT_DECK_NONINTERACTIVE", raising=False)
        monkeypatch.setattr(agent_setup.sys.stdin, "isatty", lambda: False)

        def _fail_if_called(msg):
            raise AssertionError(
                "_prompt() called input() despite a non-interactive stdin."
            )

        monkeypatch.setattr("builtins.input", _fail_if_called)

        assert agent_setup._prompt("  Email: ") == ""

    def test_still_returns_empty_on_eof_when_stdin_looks_interactive(self, monkeypatch):
        """Belt-and-suspenders: even if isatty() somehow reports True but the
        read still hits EOF (e.g. a redirected-but-tty-like stream in some
        test harness), _prompt() must not crash."""
        monkeypatch.delenv("AGENT_DECK_NONINTERACTIVE", raising=False)
        monkeypatch.setattr(agent_setup.sys.stdin, "isatty", lambda: True)

        def _raise_eof(msg):
            raise EOFError

        monkeypatch.setattr("builtins.input", _raise_eof)

        assert agent_setup._prompt("  Email: ") == ""


class TestPreflightSetsNonInteractiveEnvVar:
    def test_preflight_py_sets_it(self):
        """agent-deck.sh/.bat hand over to preflight.py (shared by both OSes),
        which sets it for every setup.py it runs -- except in the CLI mode
        with a person at the terminal."""
        src = (ROOT / "python" / "scripts" / "setup" / "preflight.py").read_text(encoding="utf-8")
        assert 'os.environ["AGENT_DECK_NONINTERACTIVE"] = "1"' in src, (
            "preflight.py no longer sets AGENT_DECK_NONINTERACTIVE -- "
            "setup.py's _prompt() would fall back to isatty(), which was "
            "confirmed insufficient on Windows."
        )

    def test_preflight_py_checks_are_noninteractive_for_the_app(self, monkeypatch, tmp_path):
        import importlib.util
        spec = importlib.util.spec_from_file_location("preflight_mod", ROOT / "python" / "scripts" / "setup" / "preflight.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        seen = {}
        monkeypatch.setattr(mod, "repair_broken_venv", lambda root: False)
        (tmp_path / "venv").mkdir()

        def fake_call(cmd, **kw):
            seen.setdefault("env", os.environ.get("AGENT_DECK_NONINTERACTIVE"))
            return 0
        monkeypatch.setattr(mod.subprocess, "call", fake_call)
        monkeypatch.delenv("AGENT_DECK_NONINTERACTIVE", raising=False)
        cwd = os.getcwd()
        try:
            assert mod.run_checks(tmp_path, interactive=False) == 0
        finally:
            os.chdir(cwd)
        assert seen["env"] == "1"

    def test_preflight_ps1_sets_it(self):
        # setup.bat (first run) is started by preflight.ps1, before Python exists.
        src = (ROOT / "python" / "scripts" / "setup" / "preflight.ps1").read_bytes().decode("ascii")
        assert "$env:AGENT_DECK_NONINTERACTIVE = '1'" in src, (
            "preflight.ps1 no longer sets AGENT_DECK_NONINTERACTIVE -- "
            "setup.py's _prompt() would fall back to isatty(), which was "
            "confirmed insufficient on Windows."
        )
