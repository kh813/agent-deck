"""preflight.ps1: the Windows pre-launch bootstrap (2026-12-20, replacing the
work preflight.bat did in cmd.exe, whose console stays CP932 / Shift_JIS on
Japanese Windows and limits what can be shown).

The static checks run everywhere; the real runs need Windows PowerShell and
run on the windows-latest CI job, in a temp tree whose setup.bat / setup.py /
CLI are stubs that record how they were called."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PS1 = ROOT / "python" / "scripts" / "setup" / "preflight.ps1"
BAT = ROOT / "agent-deck.bat"
PS1_REL = "python\\scripts\\setup\\preflight.ps1"  # as agent_config.json names it

BYPASS = ["-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]


# ── static ──────────────────────────────────────────────────────────────────

def test_ps1_is_ascii_crlf_and_pinned():
    data = PS1.read_bytes()
    assert data.isascii(), "Windows PowerShell 5.1 reads a BOM-less .ps1 as the ANSI code page"
    assert b"\r\n" in data
    assert not any(b == 0x0A and (i == 0 or data[i - 1] != 0x0D) for i, b in enumerate(data)), "bare LF"
    attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "python/scripts/setup/preflight.ps1 text eol=crlf" in attrs


def test_ps1_switches_the_console_to_utf8_and_back():
    src = PS1.read_text(encoding="ascii")
    assert "New-Object System.Text.UTF8Encoding $false" in src, "UTF-8 without a BOM"
    assert "[Console]::OutputEncoding = $utf8" in src
    assert "[Console]::InputEncoding = $utf8" in src
    assert "$env:PYTHONUTF8 = '1'" in src
    assert "function Restore-Console" in src
    # every way out restores the console first
    exits = [ln.strip() for ln in src.splitlines() if ln.strip().startswith("exit ")]
    assert len(exits) == src.count("Restore-Console") - 1 == 3, exits


def test_ps1_runs_python_at_top_level():
    # Inside a function PowerShell would capture python's output, and the
    # CLI mode needs the real console.
    line = next(ln for ln in PS1.read_text(encoding="ascii").splitlines() if "'preflight.py')" in ln)
    assert line.startswith("& $py "), line


def test_the_app_runs_ps1_with_execution_policy_bypass():
    cfg = json.loads((ROOT / "agent_config.json").read_text(encoding="utf-8"))
    win = cfg["pre_launch_windows"]
    assert win["command"] == "powershell"
    assert win["args"] == BYPASS + [PS1_REL]


def test_bat_is_a_shim_for_ps1():
    src = BAT.read_bytes().decode("ascii")
    assert '-NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0' + PS1_REL + '" %*' in src
    assert "exit /b %errorlevel%" in src
    assert "venv" not in src, "the work is in preflight.ps1 now"


def test_bat_with_no_arguments_starts_the_app_instead():
    # Explorer hides extensions by default, so agent-deck.bat also shows up as
    # "agent-deck": a double-click on it should do what the .exe does.
    lines = [ln.strip() for ln in BAT.read_bytes().decode("ascii").splitlines()]
    code = [ln for ln in lines if ln and not ln.lower().startswith("rem")]
    assert code[1] == 'if "%~1"=="" goto :app', "the no-argument check must come before PowerShell"
    app = code[code.index(":app"):]
    assert 'start "" "%~dp0agent-deck.exe"' in app
    assert app[app.index('start "" "%~dp0agent-deck.exe"') + 1] == "exit /b 0"


def test_the_app_never_runs_the_bat():
    # With no arguments it would start a second app, not the checks.
    cfg = json.loads((ROOT / "agent_config.json").read_text(encoding="utf-8"))
    assert "agent-deck.bat" not in json.dumps(cfg)


def test_release_zips_ship_only_agent_deck_scripts_at_the_root():
    # 2026-12-20: agent-deck.sh/.bat at the root; preflight.py/.ps1 ride
    # along inside python/ (python/scripts/setup/).
    wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    win_zip = next(ln for ln in wf.splitlines() if "Compress-Archive" in ln)
    mac_zip = next(ln for ln in wf.splitlines() if ln.strip().startswith("zip -r agent-deck-mac.zip"))
    assert ",agent-deck.bat," in win_zip and ",python," in win_zip
    assert " agent-deck.sh " in mac_zip and " python " in mac_zip
    assert "preflight" not in win_zip and "preflight" not in mac_zip


def test_guards_protect_the_scripts():
    settings = (ROOT / "python" / "config" / "claude" / "settings.json").read_text(encoding="utf-8")
    assert "Edit(${PROJECT_ROOT_RULE}/agent-deck.bat)" in settings
    assert "Edit(${PROJECT_ROOT_RULE}/agent-deck.sh)" in settings
    assert "Edit(${PROJECT_ROOT_RULE}/python/**)" in settings  # preflight.py/.ps1
    guard = (ROOT / "python" / "scripts" / "hooks" / "agent_deck_guard.py").read_text(encoding="utf-8")
    assert r"agent-deck\.(?:sh|bat)" in guard


# ── real runs (Windows) ─────────────────────────────────────────────────────

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows PowerShell")

STUB_SETUP_PY = """import sys, pathlib
root = pathlib.Path(__file__).resolve().parents[3]
with open(root / "calls.log", "a", encoding="utf-8") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
print("\\u65e5\\u672c\\u8a9e \\u2713 \\U0001f600")  # Japanese plus two chars CP932 has no code for
"""

STUB_CLI_APP = """import json, os, pathlib
def main(args):
    root = pathlib.Path(__file__).resolve().parents[3]
    (root / "cli_args.json").write_text(json.dumps(
        {"args": args, "noninteractive": os.environ.get("AGENT_DECK_NONINTERACTIVE"),
         "caller_cwd": os.environ.get("AGENT_DECK_CALLER_CWD"), "cwd": os.getcwd()}), encoding="utf-8")
    return 7
"""


def _tree(tmp_path: Path, setup_exit: int = 0) -> Path:
    setup = tmp_path / "python" / "scripts" / "setup"
    setup.mkdir(parents=True)
    for name in ("preflight.ps1", "preflight.py"):
        shutil.copy(PS1.parent / name, setup / name)
    shutil.copy(BAT, tmp_path / "agent-deck.bat")
    shutil.copytree(ROOT / "messages", tmp_path / "messages")
    (setup / "setup.py").write_text(STUB_SETUP_PY, encoding="utf-8")
    venv_cmd = f'"{sys.executable}" -m venv --without-pip "%~dp0..\\..\\..\\venv"' if setup_exit == 0 else "rem"
    (setup / "setup.bat").write_bytes(
        f"@echo off\r\necho setup.bat ran>> \"%~dp0..\\..\\..\\calls.log\"\r\n{venv_cmd}\r\nexit /b {setup_exit}\r\n"
        .encode("ascii"))
    cli = tmp_path / "python" / "scripts" / "cli"
    cli.mkdir(parents=True)
    (cli / "__init__.py").write_text("", encoding="utf-8")
    (cli / "app.py").write_text(STUB_CLI_APP, encoding="utf-8")
    return tmp_path


def _env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENT_DECK_", "PYTHON"))}
    return env


def _ps1(tree: Path, *args):
    return subprocess.run(["powershell", *BYPASS, PS1_REL, *args], cwd=tree,
                          env=_env(), capture_output=True, stdin=subprocess.DEVNULL, timeout=600)


def _calls(tree: Path) -> list:
    log = tree / "calls.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


@windows_only
def test_first_run_sets_up_then_runs_the_checks_in_utf8(tmp_path):
    tree = _tree(tmp_path)
    r = _ps1(tree)
    out = r.stdout.decode("utf-8")  # raises if anything was re-encoded as CP932
    assert r.returncode == 0, (out, r.stderr.decode("utf-8", "replace"))
    assert _calls(tree)[:3] == ["setup.bat ran", "config", "skills rebuild"], _calls(tree)
    assert "\u65e5\u672c\u8a9e \u2713 \U0001f600" in out
    assert "Ready." in out


@windows_only
def test_broken_venv_is_moved_aside_and_rebuilt(tmp_path):
    tree = _tree(tmp_path)
    (tree / "venv" / "Scripts").mkdir(parents=True)
    (tree / "venv" / "Scripts" / "python.exe").write_bytes(b"not a program")
    r = _ps1(tree)
    assert r.returncode == 0, r.stdout.decode("utf-8", "replace")
    assert (tree / "venv.broken" / "Scripts" / "python.exe").read_bytes() == b"not a program"
    assert "setup.bat ran" in _calls(tree)


@windows_only
def test_setup_failure_prints_the_message_in_utf8(tmp_path):
    tree = _tree(tmp_path, setup_exit=1)
    r = _ps1(tree)
    assert r.returncode == 1
    expected = (ROOT / "messages" / "setup_failed.txt").read_text(encoding="utf-8").splitlines()[0].strip()
    assert expected in r.stdout.decode("utf-8")


@windows_only
def test_bat_checks_runs_the_checks_only(tmp_path):
    tree = _tree(tmp_path)
    r = subprocess.run(["cmd", "/d", "/c", str(tree / "agent-deck.bat"), "--checks"], cwd=tree, env=_env(),
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=600)
    assert r.returncode == 0, (r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace"))
    assert _calls(tree)[:3] == ["setup.bat ran", "config", "skills rebuild"], _calls(tree)
    assert not (tree / "cli_args.json").exists()


@windows_only
def test_bat_without_arguments_starts_the_exe_and_not_the_checks(tmp_path):
    tree = _tree(tmp_path)
    # Any program will do as the stand-in app; it must just be started.
    shutil.copy(Path(os.environ["SystemRoot"]) / "System32" / "hostname.exe", tree / "agent-deck.exe")
    r = subprocess.run(["cmd", "/d", "/c", str(tree / "agent-deck.bat")], cwd=tree, env=_env(),
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    assert r.returncode == 0, r.stdout.decode("utf-8", "replace")
    assert _calls(tree) == [], "no pre-launch checks without arguments"


@windows_only
def test_bat_without_arguments_or_exe_explains_and_fails(tmp_path):
    tree = _tree(tmp_path)
    r = subprocess.run(["cmd", "/d", "/c", str(tree / "agent-deck.bat")], cwd=tree, env=_env(),
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    assert r.returncode == 1
    assert "agent-deck.bat --cli" in r.stdout.decode("utf-8", "replace")
    assert _calls(tree) == []


@windows_only
def test_bat_passes_the_folder_it_was_started_from(tmp_path):
    # The CLI changes into the install root; it must still know (and offer)
    # the folder the user started it from.
    tree = _tree(tmp_path / "install")
    elsewhere = tmp_path / "work dir"
    elsewhere.mkdir()
    r = subprocess.run(["cmd", "/d", "/c", str(tree / "agent-deck.bat"), "--cli", "--skip-preflight"], cwd=elsewhere,
                       env=_env(), capture_output=True, stdin=subprocess.DEVNULL, timeout=600)
    assert r.returncode == 7, (r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace"))
    got = json.loads((tree / "cli_args.json").read_text(encoding="utf-8"))
    assert Path(got["caller_cwd"]).resolve() == elsewhere.resolve()
    assert Path(got["cwd"]).resolve() == tree.resolve()


@windows_only
@pytest.mark.parametrize("via_bat", [False, True])
def test_cli_args_reach_preflight_py_unchanged(tmp_path, via_bat):
    tree = _tree(tmp_path)
    args = ["--cli", "--skip-preflight", "start", "--engine", "claude", "--", "-x", "a b"]
    if via_bat:
        r = subprocess.run(["cmd", "/d", "/c", str(tree / "agent-deck.bat"), *args], cwd=tree, env=_env(),
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=600)
    else:
        r = _ps1(tree, *args)
    assert r.returncode == 7, (r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace"))
    got = json.loads((tree / "cli_args.json").read_text(encoding="utf-8"))
    # `--` included: PowerShell would drop it from $args
    assert got["args"] == ["start", "--engine", "claude", "--", "-x", "a b"]
    # --skip-preflight: preflight.py never ran the checks, so the bootstrap's
    # non-interactive flag is still set (the stub CLI doesn't lift it).
    assert got["noninteractive"] == "1"
