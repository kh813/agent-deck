"""Cross-platform launcher for automation scripts."""
import os
import sys
import subprocess
from datetime import datetime
from pathlib import Path
# Windows pipe (agy.exe's pty etc.) makes stdout fall back to CP932/CP1252,
# corrupting or crashing outright (UnicodeEncodeError) on this file's
# non-ASCII output. See python/tests/test_windows_utf8.py (or
# src/tests/test_windows_utf8.py) for the incident history.
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except AttributeError:
        pass

SCRIPT_DIR    = Path(__file__).resolve().parent
PROJECT_ROOT  = SCRIPT_DIR.parents[2]   # automation/ -> scripts/ -> python/ -> root
VENV_DIR      = PROJECT_ROOT / "venv"
REQUIREMENTS  = SCRIPT_DIR / "requirements.txt"
MARKER        = VENV_DIR / ".installed"
LOG_FILE      = SCRIPT_DIR / "logs" / "automator.log"

# Target scripts live under whichever root matches their distribution scope
# (this file itself is public, but some ACTIONS below dispatch to
# company-internal or personal scripts) — search all of these in order.
AUTOMATION_DIRS = [
    SCRIPT_DIR,
    PROJECT_ROOT / "src-internal" / "scripts" / "automation",
    PROJECT_ROOT / "src-personal" / "scripts" / "automation",
]

# Catalog-distributed skills bundle their scripts inside their own skill
# directory (python/skills-catalog/<name>/scripts/, or skills-personal/ for
# the user's own / pre-migration installs — see skills_catalog.py's module
# docstring), so an org's skills can dispatch through this launcher (and get
# its venv/playwright bootstrap) without the org forking this repo.
SKILL_SCRIPT_ROOTS = [
    PROJECT_ROOT / "python" / "skills-catalog",
    PROJECT_ROOT / "python" / "skills-personal",
]

# Actions of agent-deck's own (public) scripts.
ACTIONS = {
    "update-user-data": "chrome_login.py",  # ships with agent-deck (no longer needs the download-* skills)
    "calendar":         "gcalendar.py",
}

# Everything else is declared by the skills themselves: a skill that wants a
# launcher action ships scripts/automate.json, e.g.
#   {"actions": {"my-export": {"script": "export.py", "label": "...", "dry_run": true}}}
# ("script" is relative to that scripts/ folder; a bare string works too;
# "dry_run" = true or the args after the action for the `setup test` check,
# e.g. ["test", "--dry-run"]). This keeps org-specific action names (an
# org's internal services) out of this public launcher -- they arrive with
# the org's catalog skills. First declaration wins (catalog before personal,
# then by skill name); a skill can't override a built-in action.
MANIFEST_NAME = "automate.json"


def _skill_actions() -> dict:
    """{action: {"script": Path, "skill": str, "label": str, "dry_run": list|None}}"""
    import json
    found: dict = {}
    for root in SKILL_SCRIPT_ROOTS:
        if not root.is_dir():
            continue
        for manifest in sorted(root.glob(f"*/scripts/{MANIFEST_NAME}")):
            if "disabled" in manifest.relative_to(root).parts:
                continue
            scripts_dir = manifest.parent
            scripts_root = scripts_dir.resolve()
            try:
                declared = json.loads(manifest.read_text(encoding="utf-8")).get("actions", {})
                if not isinstance(declared, dict):
                    raise ValueError("'actions' must be an object")
            except (OSError, ValueError, AttributeError) as e:
                print(f"[WARN] {manifest}: {e}", file=sys.stderr)
                continue
            for action, spec in declared.items():
                if not isinstance(action, str) or not action.strip():
                    print(f"[WARN] {manifest}: empty action name skipped", file=sys.stderr)
                    continue
                if action in ACTIONS:
                    print(f"[WARN] {manifest}: '{action}' cannot override built-in action", file=sys.stderr)
                    continue
                if action in found:
                    print(f"[WARN] {manifest}: duplicate action '{action}' (already declared by '{found[action]['skill']}') -- skipped", file=sys.stderr)
                    continue
                if isinstance(spec, str):
                    spec = {"script": spec}
                if not isinstance(spec, dict) or not isinstance(spec.get("script"), str) or not spec["script"].strip():
                    print(f"[WARN] {manifest}: bad entry for '{action}'", file=sys.stderr)
                    continue
                script = (scripts_dir / spec["script"]).resolve()
                if script == scripts_root or not script.is_relative_to(scripts_root):
                    print(f"[WARN] {manifest}: '{action}' points outside scripts/", file=sys.stderr)
                    continue
                dry = spec.get("dry_run")
                if dry is None or dry is False:
                    dry_args = None
                elif dry is True:
                    dry_args = ["--dry-run"]
                elif isinstance(dry, list):
                    dry_args = [str(a) for a in dry]
                else:
                    print(f"[WARN] {manifest}: '{action}' dry_run must be true or a list of args", file=sys.stderr)
                    dry_args = None
                found[action] = {"script": script, "skill": scripts_dir.parent.name,
                                 "label": str(spec.get("label", "")), "dry_run": dry_args}
    return found


def resolve_action(action: str) -> Path:
    """Script for an action; FileNotFoundError if unknown or missing."""
    if action in ACTIONS:
        return _find_script(ACTIONS[action])
    spec = _skill_actions().get(action)
    if spec is None:
        raise FileNotFoundError(f"不明なアクションです / unknown action: {action} (see --list)")
    if not spec["script"].is_file():
        raise FileNotFoundError(f"{spec['script']} not found (declared by skill '{spec['skill']}')")
    return spec["script"]


def print_actions() -> None:
    print("\nUsage: automate.py <action> [args...]   (Windows: automate.bat)")
    print("\nBuilt-in actions:")
    print("  update-user-data   ブラウザのログイン状態を保存 / save the browser login")
    print("  calendar [--days N] 予定の取得 / calendar events")
    skill = _skill_actions()
    if skill:
        print("\nSkill actions:")
        for action, spec in skill.items():
            print(f"  {action:<18} {spec['label'] or ''} ({spec['skill']})".rstrip())
        checks = [(a, s["dry_run"]) for a, s in skill.items() if s["dry_run"]]
        if checks:
            import shlex
            print("\nDry-run checks (setup test):")
            for action, dry_args in checks:
                print(f"  automate.py {action} {' '.join(shlex.quote(a) for a in dry_args)}")
    print()


def _find_script(filename: str) -> Path:
    for automation_dir in AUTOMATION_DIRS:
        candidate = automation_dir / filename
        if candidate.exists():
            return candidate
    for root in SKILL_SCRIPT_ROOTS:
        if root.is_dir():
            for candidate in sorted(root.glob(f"*/scripts/{filename}")):
                return candidate
    raise FileNotFoundError(
        f"{filename} not found in any of: {[str(d) for d in AUTOMATION_DIRS]} "
        f"or {[str(r) + '/*/scripts/' for r in SKILL_SCRIPT_ROOTS]}"
    )


def log(msg: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    LOG_FILE.parent.mkdir(exist_ok=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    # Rotate at 10,000 lines
    text = LOG_FILE.read_text(encoding="utf-8")
    lines = text.splitlines()
    if len(lines) > 10_000:
        LOG_FILE.write_text("\n".join(lines[-10_000:]) + "\n", encoding="utf-8")


def venv_python() -> Path:
    if sys.platform == "win32":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python3"


def setup_venv() -> None:
    python = venv_python()

    if not VENV_DIR.is_dir():
        log("venv を作成しています...")
        subprocess.run([sys.executable, "-m", "venv", str(VENV_DIR)], check=True,
                        stdin=subprocess.DEVNULL)

    if not MARKER.exists() or REQUIREMENTS.stat().st_mtime > MARKER.stat().st_mtime:
        log("依存ライブラリをインストールしています...")
        subprocess.run(
            [str(python), "-m", "pip", "install", "-q", "--no-cache-dir", "-r", str(REQUIREMENTS)],
            check=True, stdin=subprocess.DEVNULL,
        )
        subprocess.run(
            [str(python), "-m", "playwright", "install", "chromium"],
            capture_output=True, stdin=subprocess.DEVNULL,
        )
        MARKER.touch()
        log("インストール完了")


def main() -> None:
    args = sys.argv[1:]

    if not args or args[0] in ("-h", "--help", "--list"):
        print_actions()
        sys.exit(0 if args else 1)

    action = args[0]
    try:
        target = resolve_action(action)
    except FileNotFoundError as e:
        log(f"エラー: {e}")
        sys.exit(1)

    try:
        setup_venv()
    except subprocess.CalledProcessError as e:
        log(f"エラー: venv のセットアップに失敗しました: {e}")
        sys.exit(1)

    log(f"実行: {target.name} {' '.join(args)}")
    env = {**os.environ, "PYTHONWARNINGS": "ignore", "PYTHONIOENCODING": "utf-8"}

    result = subprocess.run(
        [str(venv_python()), str(target)] + args,
        cwd=str(SCRIPT_DIR),
        env=env,
        stdin=subprocess.DEVNULL,
    )

    if result.returncode == 0:
        log(f"完了: {action}")
    else:
        log(f"異常終了: exit={result.returncode}")

    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
