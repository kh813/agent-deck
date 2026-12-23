"""Engines (agy / Claude Code / ...) for the CLI mode: reading the install's
agent_config.json, finding each engine's binary, and starting a session in
the current terminal with the same arguments and environment the app's
terminal tabs use (src-tauri/src/pty.rs, agent.rs, config.rs).
"""
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

from . import sessions

IS_WINDOWS = sys.platform == "win32"
HERE = Path(__file__).resolve().parent
# python/scripts/cli/engines.py -> the install root
PROJECT_ROOT = HERE.parents[2]

GUARDRAILS_PLACEHOLDER = "${GUARDRAILS}"

DEFAULT_ENGINES = [{"id": "agy", "name": "Antigravity", "command": "agy", "args": []}]


def load_app_config(root: Path = PROJECT_ROOT) -> dict:
    """config/agent_config.json (an org's own) first, then the shipped one.
    Never from the working folder (config.rs: a folder must not be able to
    override the pre-launch command or drop the guardrail flags)."""
    for p in (root / "config" / "agent_config.json", root / "agent_config.json"):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("engines"), list):
            return data
    return {"engines": DEFAULT_ENGINES}


def load_install_commands() -> dict:
    """Detection paths / install commands per engine. A copy of
    src-tauri/resources/install_commands.json (a test keeps them equal)."""
    try:
        return json.loads((HERE / "install_commands.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _home() -> str:
    return os.environ.get("USERPROFILE" if IS_WINDOWS else "HOME", "") or str(Path.home())


def child_path_env(root: Path = PROJECT_ROOT, base: str = None) -> str:
    """PATH for engines: the install's bin folders, then the user-level
    installer folders (~/.local/bin, Homebrew), then the inherited PATH --
    the same order as pty.rs child_path_env."""
    base = os.environ.get("PATH", "") if base is None else base
    extra = [root / "bin", root / "app" / "bin"]
    if sys.platform == "darwin":
        extra += [Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    extra.append(Path(_home()) / ".local" / "bin")
    existing = [p for p in base.split(os.pathsep) if p]
    front = []
    for d in map(str, extra):
        if d not in existing and d not in front:
            front.append(d)
    return os.pathsep.join(front + existing)


def _expand_env(path: str) -> str:
    for var in ("HOME", "USERPROFILE"):
        val = os.environ.get(var)
        if val:
            path = path.replace("$" + var, val)
    return path


def detect(engine_id: str, binary: str = None, root: Path = PROJECT_ROOT, commands: dict = None):
    """The engine's executable path, or None (agent.rs detect_agent_with:
    the install's bin/ first, then known install folders, then PATH)."""
    commands = load_install_commands() if commands is None else commands
    cfg = commands.get(engine_id) or {}
    binary = cfg.get("binary") or binary or engine_id
    exe = binary + ".exe" if IS_WINDOWS else binary
    for d in (root / "app" / "bin", root / "bin"):
        if (d / exe).exists():
            return str(d / exe)
    paths = (cfg.get("detect_paths") or {}).get("windows" if IS_WINDOWS else "macos") or []
    for p in paths:
        p = _expand_env(p)
        if Path(p).exists():
            return p
    return shutil.which(binary, path=child_path_env(root))


def engines(root: Path = PROJECT_ROOT) -> list:
    return load_app_config(root).get("engines") or DEFAULT_ENGINES


def find_engine(engine_id: str, root: Path = PROJECT_ROOT):
    return next((e for e in engines(root) if e.get("id") == engine_id), None)


def install_command(engine_id: str, commands: dict = None):
    commands = load_install_commands() if commands is None else commands
    cmd = ((commands.get(engine_id) or {}).get("install") or {}).get("windows" if IS_WINDOWS else "macos")
    if not cmd:
        return None
    return [cmd["command"], *cmd.get("args", [])]


def pick_engine(wanted: str, installed: dict, all_ids: list) -> str:
    """The wanted engine if installed; otherwise the first installed one
    (the app does the same, so a Claude-only PC never stops at agy's
    install screen); the wanted one if none is installed."""
    if installed.get(wanted):
        return wanted
    for i in all_ids:
        if installed.get(i):
            return i
    return wanted

# ── Launch arguments ───────────────────────────────────────────────────────

def format_guardrails(root: Path, body: str) -> str:
    """Same wording as pty.rs format_guardrails."""
    r = str(root)
    return (
        "# agent-deck guardrails\n\n"
        f"The rules below come from {r}/AGENTS.md (the agent-deck install folder, {r}). "
        "\"This project\" and paths like files/, tmp/ and python/ in them mean that folder, not your working folder. "
        "Your working folder is the current directory: keep your file changes inside it (or in the locations the rules allow), "
        "and never touch folders other agent-deck tabs are working in."
        f"\n\n{body}"
    )


def guardrails_text(root: Path):
    for p in (root / "AGENTS.md", root / "release" / "AGENTS.release.md"):
        try:
            return format_guardrails(root, p.read_text(encoding="utf-8"))
        except OSError:
            continue
    return None


def resolve_launch_args(args: list, root: Path = PROJECT_ROOT):
    """(args, warnings): ${PROJECT_ROOT} and ${GUARDRAILS} filled in; a
    `--settings <file>` whose file is missing is dropped with a warning
    (pty.rs resolve_launch_args_checked)."""
    guard = guardrails_text(root) if GUARDRAILS_PLACEHOLDER in args else None
    expanded = []
    for a in args:
        if a == GUARDRAILS_PLACEHOLDER:
            if guard is not None:
                expanded.append(guard)
            elif expanded:
                expanded.pop()  # no AGENTS.md at all: drop the flag too
        else:
            expanded.append(a.replace("${PROJECT_ROOT}", str(root)))
    out, warnings, i = [], [], 0
    while i < len(expanded):
        a = expanded[i]
        if a == "--settings" and i + 1 < len(expanded):
            val = expanded[i + 1]
            if not val.lstrip().startswith("{") and not Path(val).exists():
                warnings.append(f"Guardrail settings file not found (skipped --settings): {val}")
                i += 2
                continue
        out.append(a)
        i += 1
    return out, warnings


def session_env(session_id: str, root: Path = PROJECT_ROOT, base: dict = None) -> dict:
    env = dict(os.environ if base is None else base)
    tmp = root / "tmp" / "sessions" / session_id
    tmp.mkdir(parents=True, exist_ok=True)
    env.update({
        "AGENT_DECK_SESSION_ID": session_id,
        "AGENT_DECK_ROOT": str(root),
        "AGENT_DECK_TMP": str(tmp),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "PATH": child_path_env(root, env.get("PATH", "")),
    })
    env.pop("AGENT_DECK_NONINTERACTIVE", None)  # a person is at this terminal
    return env


def run_session(engine: dict, exe: str, cwd: Path, extra_args=(), root: Path = PROJECT_ROOT):
    """Runs the engine in this terminal until it exits; (exit code, warnings).
    Raises sessions.FolderInUse if an app tab or another CLI session works in
    the same folder, or one inside or around it."""
    session_id = f"cli-{os.getpid()}"
    with sessions.claim(cwd, root, session_id):
        return _run_claimed(session_id, engine, exe, cwd, extra_args, root)


def _run_claimed(session_id, engine, exe, cwd, extra_args, root):
    args, warnings = resolve_launch_args(list(engine.get("args") or []), root)
    for w in warnings:
        print(f"[guardrails] {w}", file=sys.stderr)
    env = session_env(session_id, root)
    # Ctrl+C belongs to the engine while it runs, not to this menu. A
    # handler (unlike SIG_IGN) is reset to the default in the child.
    old = signal.signal(signal.SIGINT, lambda *_: None)
    try:
        code = subprocess.call([exe, *args, *extra_args], cwd=str(cwd), env=env)
    finally:
        signal.signal(signal.SIGINT, old)
        shutil.rmtree(root / "tmp" / "sessions" / session_id, ignore_errors=True)
    return code, warnings
