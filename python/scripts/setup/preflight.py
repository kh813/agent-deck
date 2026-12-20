#!/usr/bin/env python3
"""agent-deck pre-launch checks, shared by macOS and Windows -- and the way
into the CLI mode.

    ./agent-deck.sh --cli [ARGS...]       (macOS) checks, then the CLI mode
    agent-deck.bat --cli [ARGS...]        (Windows) the same
    ./agent-deck.sh                       checks only (what the app runs before a session)
    agent-deck.bat --checks               (Windows) checks only; with no arguments
                                          agent-deck.bat starts agent-deck.exe instead
    ... --cli --skip-preflight [ARGS...]  the CLI mode without the checks

`agent-deck --cli` (the app itself) is an alias. This file can also be run
directly (`python3 python/scripts/setup/preflight.py --cli`, also `cli`).
For the CLI's own commands and options: `agent-deck.sh --cli --help`.

The checks: creates the venv and builds skills on first run, repairs a
broken venv, refreshes config and keeps skills up to date on every run.

agent-deck.sh (install root) / preflight.ps1 (next to this file) are thin bootstraps that
only find a Python (Windows: setup.bat downloads one if the PC has none;
preflight.ps1 also switches the console to UTF-8, and agent-deck.bat just
runs preflight.ps1) and hand over to this file -- everything from here on is
the same code on both OSes.

Lives in python/scripts/setup/ (2026-12-20; it was preflight.py at the
install root), so the install root is three folders up.

Run by the app non-interactively (its output is captured, no terminal), so
the checks must never wait for input: AGENT_DECK_NONINTERACTIVE=1 makes
setup.py's _prompt() answer empty instead of hanging (confirmed for real on
Windows: isatty() alone was not a reliable enough signal). In the CLI mode a
person is at the terminal, so setup may ask its questions.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
IS_WINDOWS = sys.platform == "win32"


def venv_python(root: Path = ROOT) -> Path:
    return root / "venv" / ("Scripts/python.exe" if IS_WINDOWS else "bin/python3")


def _runs(python: Path) -> bool:
    try:
        return subprocess.run([str(python), "-c", "import sys"], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def say(msg: str):
    print(msg, flush=True)


def repair_broken_venv(root: Path = ROOT) -> bool:
    """A venv whose interpreter exists but no longer runs is broken --
    typically built from a Homebrew Python that a later `brew upgrade`
    removed, or a Windows Python that was uninstalled (confirmed for real).
    Left as is, every venv-backed feature silently fails, so it's moved to
    venv.broken and first-time setup rebuilds it. A venv with no
    interpreter at all is left alone (on Windows an empty venv\\ is
    setup.bat's "couldn't build one" marker, so it isn't retried on every
    launch). True if it was moved."""
    py = venv_python(root)
    if not (py.is_symlink() or py.exists()) or _runs(py):
        return False
    say("Python environment is broken (its base Python was removed or upgraded); rebuilding it...")
    broken = root / "venv.broken"
    if broken.exists() or broken.is_symlink():
        shutil.rmtree(broken, ignore_errors=True)
    (root / "venv").rename(broken)
    return True


def first_time_setup(root: Path = ROOT) -> int:
    say("First-time setup (this can take a few minutes)...")
    if IS_WINDOWS:
        # setup.bat also installs Python itself when the PC has none
        # (preflight.ps1 normally ran it already, before Python existed).
        return subprocess.call(["cmd", "/c", str(root / "python" / "scripts" / "setup" / "setup.bat")], cwd=str(root))
    return subprocess.call([sys.executable, str(root / "python" / "scripts" / "setup" / "setup.py"), "init"], cwd=str(root))


def _print_message_file(root: Path, name: str):
    try:
        say("\n" + (root / "messages" / name).read_text(encoding="utf-8").strip() + "\n")
    except OSError:
        pass


def run_checks(root: Path = ROOT, interactive: bool = False) -> int:
    os.chdir(root)
    if interactive:
        os.environ.pop("AGENT_DECK_NONINTERACTIVE", None)
    else:
        os.environ["AGENT_DECK_NONINTERACTIVE"] = "1"

    if IS_WINDOWS:
        # macOS-only launcher: the org's Drive distribution merges both
        # platforms' ZIPs, so it can land in a Windows install too.
        try:
            (root / "Initial_setup_for_Mac.command").unlink()
        except OSError:
            pass

    repair_broken_venv(root)
    if not (root / "venv").is_dir():
        if first_time_setup(root) != 0:
            _print_message_file(root, "setup_failed.txt")
            return 1

    py = venv_python(root)
    python = str(py) if py.exists() and _runs(py) else sys.executable
    setup = str(root / "python" / "scripts" / "setup" / "setup.py")

    say("Checking configuration...")
    code = subprocess.call([python, setup, "config"], cwd=str(root))
    if code != 0:
        return code

    say("Updating skills...")
    code = subprocess.call([python, setup, "skills", "rebuild"], cwd=str(root))
    if code != 0:
        return code
    say("Ready.")
    return 0


def run_cli(args, root: Path = ROOT) -> int:
    cli_dir = root / "python" / "scripts" / "cli"
    if not (cli_dir / "app.py").is_file():
        say("[ERROR] python/scripts/cli/ is missing: extract the latest agent-deck ZIP over this folder. / "
            "python/scripts/cli/ が見つかりません。最新の agent-deck の ZIP をこのフォルダに上書き展開してください。")
        return 1
    sys.path.insert(0, str(root / "python" / "scripts"))
    from cli.app import main as cli_main  # noqa: E402

    return cli_main(args)


def split_args(argv):
    """(cli?, skip_checks?, the CLI's own args)."""
    argv = list(argv)
    cli = False
    if argv and argv[0] in ("--cli", "cli"):
        cli, argv = True, argv[1:]
    elif "--cli" in argv:
        cli = True
        argv.remove("--cli")
    skip = "--skip-preflight" in argv
    # --checks: "the checks only", the default anyway; it exists because
    # agent-deck.bat with no arguments starts the app instead.
    argv = [a for a in argv if a not in ("--skip-preflight", "--checks")]
    return cli, skip, argv


def main(argv=None) -> int:
    # Before run_checks() changes into the install root (agent-deck.sh /
    # preflight.ps1 already set it when they started us).
    os.environ.setdefault("AGENT_DECK_CALLER_CWD", os.getcwd())
    cli, skip, rest = split_args(sys.argv[1:] if argv is None else argv)
    if not cli:
        if rest and rest[0] in ("-h", "--help"):
            print(__doc__)
            return 0
        return run_checks(interactive=False)
    if not skip and not (rest and rest[0] in ("-h", "--help", "catalog", "engines")):
        code = run_checks(interactive=sys.stdin.isatty())
        if code != 0:
            say(f"\nPre-launch check failed (exit {code}). / 起動前処理に失敗しました（終了コード {code}）。"
                "\n  --skip-preflight で起動前処理を省いて CLI を開けます / --skip-preflight opens the CLI without it.")
            return code
    return run_cli(rest)


if __name__ == "__main__":
    sys.exit(main())
