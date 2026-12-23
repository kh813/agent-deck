"""agent-deck CLI mode: the app's features in a terminal.

Started by `./agent-deck.sh --cli` / `agent-deck.bat --cli` (via
python/scripts/setup/preflight.py, after the usual pre-launch checks) or the
`agent-deck --cli` alias. With no command it opens a full-screen menu:

  * start a session (agy / Claude Code ...) in this terminal, with the same
    guardrails and environment as the app's tabs
  * choose the engine and the working folder (remembered)
  * the skill catalog: browse/import/share/unshare, your own skills
    (create/edit in your editor, enable/disable, export/import, delete),
    installed skills
  * check for and apply agent-deck updates
  * About agent-deck (the version)

Commands for scripts and quick use:
  start [--engine ID] [--cwd DIR] [-- ENGINE ARGS...]   start a session now
  skills                                                the skill catalog screen
  engines                                               list engines
  catalog OP [ARGS...]                                  skills_catalog.py api OP, JSON out
  update [--stable|--test]                              check for / apply updates
                                                        (--stable, the default: latest stable
                                                        release; --test: latest test release)
Options: --lang ja|en

Not in CLI mode (GUI only): several sessions in tabs, the Web UI, image
paste, themes and fonts.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from . import __version__, catalog, engines, folder_dialog, sessions, widgets
from .engines import PROJECT_ROOT
from .term import Terminal, fit, wrap
from .text import detect_lang, t

STATE_FILE = PROJECT_ROOT / "tmp" / "cli-state.json"
MAX_FOLDERS = 5
IS_WINDOWS = sys.platform == "win32"
parse_folder_input = folder_dialog.parse_folder_input


def code_stamp(folder: Path = Path(__file__).resolve().parent) -> str:
    """Identifies the CLI code on disk (its content, so rewriting the same
    files doesn't count)."""
    h = hashlib.sha256()
    for p in sorted(folder.glob("*.py")):
        h.update(p.name.encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


# What this process runs. An update replaces the files but not a menu that is
# already open: confirmed for real (2026-12-23), a menu opened before the
# update to 0.3.9-rc1 kept starting sessions without the folder check.
CODE_AT_START = code_stamp()


def caller_cwd() -> str:
    """The folder the CLI was started from. agent-deck.sh / preflight.ps1 /
    preflight.py all change into the install root before we run, so they
    pass it along in AGENT_DECK_CALLER_CWD (taken out of the environment
    here, so a session started from the CLI doesn't inherit a stale one)."""
    f = os.environ.pop("AGENT_DECK_CALLER_CWD", "")
    return f if f and Path(f).is_dir() else os.getcwd()


# ── Remembered choices ─────────────────────────────────────────────────────

def load_state(path: Path = STATE_FILE) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict, path: Path = STATE_FILE):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def remember_folder(state: dict, folder: str):
    hist = [f for f in state.get("folders", []) if f != folder]
    state["folders"] = ([folder] + hist)[:MAX_FOLDERS]
    state["cwd"] = folder

# ── Self-update (the app's Update menu) ────────────────────────────────────

def org_release_ids(root: Path = PROJECT_ROOT) -> dict:
    """config.toml [drive] org_release_prod_file_id / org_release_test_file_id."""
    try:
        text = (root / "config.toml").read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        import tomllib
        drive = tomllib.loads(text).get("drive") or {}
    except Exception:
        drive = {}
        section = re.search(r"^\[drive\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
        for k, v in re.findall(r'^\s*(\w+)\s*=\s*"([^"]*)"', section.group(1) if section else "", re.M):
            drive[k] = v
    out = {}
    for kind, key in (("org-prod", "org_release_prod_file_id"), ("org-test", "org_release_test_file_id")):
        v = str(drive.get(key) or "").strip()
        if v:
            out[kind] = v
    return out


def update_kind(ids: dict, channel: str = "stable") -> str:
    """Where to look for the stable or test release, as the app's
    "Update to Latest..." / "Update to Test Release..." items do (menu.rs):
    an org-managed install (any org release id set) uses only its own Drive
    channels, never raw GitHub; a plain install uses GitHub's latest release
    or, for test, its newest pre-release."""
    if ids:
        kind = "org-test" if channel == "test" else "org-prod"
        return kind if kind in ids else "none"
    return "github-test" if channel == "test" else "github"


def update_channels(ids: dict) -> list:
    """The channels this install can update from: [(channel, kind)]."""
    out = []
    for ch in ("stable", "test"):
        kind = update_kind(ids, ch)
        if kind != "none":
            out.append((ch, kind))
    return out


def update_args(kind: str, ids: dict, action: str) -> list:
    args = [action]
    if kind in ("org-prod", "org-test"):
        args += ["--drive-file-id", ids[kind]]
    elif kind == "github-test":
        args.append("--test")
    return args


def is_dev_checkout(root: Path = PROJECT_ROOT) -> bool:
    return (root / "src-tauri").is_dir()

# ── The app ────────────────────────────────────────────────────────────────

class App:
    def __init__(self, lang=None):
        self.state = load_state()
        self.lang = lang or self.state.get("lang") or detect_lang()
        self.term = Terminal()
        self.preflight_done = True  # preflight.py ran it before starting us
        self.here = caller_cwd()

    def T(self, key, **kw):
        return t(self.lang, key, **kw)

    # -- engines --
    def engine_status(self):
        """[(engine dict, exe path or None)] in agent_config.json order."""
        cmds = engines.load_install_commands()
        return [(e, engines.detect(e["id"], e.get("command"), commands=cmds)) for e in engines.engines()]

    def chosen_engine(self, status=None):
        status = status or self.engine_status()
        ids = [e["id"] for e, _ in status]
        wanted = self.state.get("engine") or (ids[0] if ids else "agy")
        picked = engines.pick_engine(wanted, {e["id"]: bool(p) for e, p in status}, ids)
        for e, p in status:
            if e["id"] == picked:
                return e, p
        return status[0] if status else (engines.DEFAULT_ENGINES[0], None)

    def folder(self):
        f = self.state.get("cwd") or ""
        return f if f and Path(f).is_dir() else ""

    def folder_label(self, f):
        return f if f else self.T("defaultFolder")

    # -- menu --
    def menu_items(self, status):
        e, p = self.chosen_engine(status)
        name = e.get("name", e["id"]) + ("" if p else f" ({self.T('notInstalled')})")
        return [
            ("start", self.T("menuStart")),
            ("engine", self.T("menuEngine", name=name)),
            ("folder", self.T("menuFolder", path=self.folder_label(self.folder()))),
            ("skills", self.T("menuSkills")),
            ("update", self.T("menuUpdate")),
            ("lang", self.T("menuLanguage")),
            ("about", self.T("menuAbout")),
            ("quit", self.T("menuQuit")),
        ]

    def draw_menu(self, items, index):
        def lines(cols, rows):
            w = cols - 1
            out = [[(fit(" " + self.T("menuTitle"), w), "title")], []]
            for i, (_, label) in enumerate(items):
                sel = i == index
                out.append([("  ", ""), (fit(("▸ " if sel else "  ") + label, min(w - 4, 70)), "sel" if sel else "")])
            out.append([])
            out += [[(" " + l, "dim")] for l in wrap(self.T("cliOnlyNote"), w - 2)]
            out.append([(f" {PROJECT_ROOT}", "dim")])
            while len(out) < rows - 1:
                out.append([])
            out = out[: rows - 1]
            out.append([(" " + self.T("menuHint"), "dim")])
            return out
        return lines

    def main_menu(self):
        index = 0
        status = self.engine_status()
        while True:
            items = self.menu_items(status)
            bg = self.draw_menu(items, index)
            cols, rows = self.term.size()
            self.term.draw(bg(cols, rows))
            k = self.term.read_key(0.5)
            if k in ("up", "k"):
                index = (index - 1) % len(items)
            elif k in ("down", "j"):
                index = (index + 1) % len(items)
            elif k in ("q", "esc", "ctrl-c"):
                return
            elif k == "enter" or (isinstance(k, str) and k.isdigit() and 0 < int(k) <= len(items)):
                if k != "enter":
                    index = int(k) - 1
                key = items[index][0]
                if key == "quit":
                    return
                if key == "start":
                    self.start_session()
                    status = self.engine_status()
                elif key == "engine":
                    self.pick_engine(bg, status)
                    status = self.engine_status()
                elif key == "folder":
                    self.pick_folder(bg)
                elif key == "skills":
                    catalog.run(self.term, self.lang, on_ask_agent=self.ask_agent)
                elif key == "update":
                    self.update(bg)
                elif key == "about":
                    self.about(bg)
                elif key == "lang":
                    self.lang = "en" if self.lang == "ja" else "ja"
                    self.state["lang"] = self.lang
                    save_state(self.state)

    def pick_engine(self, bg, status):
        labels = [f"{e.get('name', e['id'])}  ({self.T('installed') if p else self.T('notInstalled')})" for e, p in status]
        cur = self.chosen_engine(status)[0]["id"]
        ids = [e["id"] for e, _ in status]
        idx = widgets.select(self.term, bg, self.T("pickEngine"), labels, self.lang,
                             index=ids.index(cur) if cur in ids else 0)
        if idx is None:
            return
        e, p = status[idx]
        if not p and not self.offer_install(bg, e):
            return
        self.state["engine"] = e["id"]
        save_state(self.state)

    def pick_folder(self, bg):
        here = self.here
        options = [("", self.T("defaultFolder"))]
        if Path(here).resolve() != PROJECT_ROOT.resolve():
            options.append((here, self.T("folderCurrent", path=here)))
        for f in self.state.get("folders", []):
            if f not in (o for o, _ in options) and Path(f).is_dir():
                options.append((f, f))
        options.append((None, self.T("folderOther")))
        idx = widgets.select(self.term, bg, self.T("pickFolder"), [l for _, l in options], self.lang)
        if idx is None:
            return
        f = options[idx][0]
        if f is None:
            # A folder dialog (like zee's "Open Folder"); a path can also be
            # typed or dragged into its folder-name field.
            f = folder_dialog.choose_folder(self.term, bg, self.lang, self.folder() or here)
            if not f:
                return
        if f:
            remember_folder(self.state, f)
        else:
            self.state["cwd"] = ""
        save_state(self.state)

    def offer_install(self, bg, e):
        cmd = engines.install_command(e["id"])
        name = e.get("name", e["id"])
        if not cmd:
            widgets.message(self.term, bg, self.T("engineMissing", name=name), self.lang, style="error")
            return False
        shown = " ".join(cmd) if len(" ".join(cmd)) < 160 else " ".join(cmd)[:157] + "..."
        if not widgets.confirm(self.term, bg, self.T("askInstall", name=name, cmd=shown), self.lang, default=True):
            return False
        with self.term.suspended():
            code = run_install(cmd)
            if code != 0:
                print(self.T("installFailed", code=code))
                widgets.pause(self.lang)
        return code == 0 and bool(engines.detect(e["id"], e.get("command")))

    # -- sessions --
    def folder_in_use(self, cwd, err):
        c = err.conflict
        key = "folderInUseApp" if c.get("source") == "app" else "folderInUseCli"
        return self.T(key, tab=c.get("label") or c.get("id"), used=c.get("cwd"), folder=cwd)

    def start_session(self, extra_args=(), hint=None):
        if code_stamp() != CODE_AT_START:  # updated from another terminal
            widgets.message(self.term, widgets.blank, self.T("restartNeeded"), self.lang, style="warn")
            return
        status = self.engine_status()
        e, exe = self.chosen_engine(status)
        bg = widgets.blank
        if not exe:
            if not self.offer_install(bg, e):
                return
            exe = engines.detect(e["id"], e.get("command"))
            if not exe:
                return
        cwd = self.folder() or str(PROJECT_ROOT)
        with self.term.suspended():
            print(self.T("starting", engine=e.get("name", e["id"]), cwd=cwd))
            if hint:
                print(hint)
            print()
            try:
                code, _ = engines.run_session(e, exe, Path(cwd), extra_args)
                if code == 0:
                    return  # a normal quit: straight back to the menu
                print()
                print(self.T("sessionEnded", code=code))
            except sessions.FolderInUse as err:
                print(self.folder_in_use(cwd, err))
            except OSError as err:
                print(self.T("launchFailed", err=err))
            widgets.pause(self.lang)

    def ask_agent(self, prompt_text):
        """"Create/Improve with AI": a session that starts with that request.
        Claude Code takes it as its first message; other engines are told
        what to type."""
        e, _ = self.chosen_engine()
        if e["id"] == "claude":
            self.start_session(extra_args=[prompt_text])
        else:
            self.start_session(hint=self.T("aiPromptHint", prompt=prompt_text))

    # -- updates --
    def update(self, bg, channel=None):
        """channel: "stable" / "test", or None to ask when both are available."""
        if is_dev_checkout():
            widgets.message(self.term, bg, self.T("updateDev"), self.lang, style="warn")
            return
        ids = org_release_ids()
        if channel is None:
            channels = update_channels(ids)
            if len(channels) > 1:
                idx = widgets.select(self.term, bg, self.T("updatePickChannel"),
                                     [self.T("updateStable"), self.T("updateTest")], self.lang)
                if idx is None:
                    return
                channel = channels[idx][0]
            else:
                channel = channels[0][0] if channels else "stable"
        kind = update_kind(ids, channel)
        if kind == "none":
            key = "updateNoTest" if channel == "test" else "updateNone"
            widgets.message(self.term, bg, self.T(key), self.lang)
            return
        script = PROJECT_ROOT / "python" / "scripts" / "setup" / "self_update.py"
        r = widgets.busy(self.term, bg, self.T("updateChecking", kind=kind) + "\n" + self.T("driveHint"),
                         lambda: subprocess.run([sys.executable, str(script), *update_args(kind, ids, "check"), "--json"],
                                                capture_output=True, text=True, encoding="utf-8", errors="replace",
                                                cwd=str(PROJECT_ROOT), stdin=subprocess.DEVNULL))
        try:
            info = json.loads([l for l in r.stdout.splitlines() if l.strip().startswith("{")][-1])
        except (IndexError, ValueError):
            tail = "\n".join((r.stderr or r.stdout).strip().splitlines()[-3:])
            widgets.message(self.term, bg, self.T("updateFailed", err=tail or r.returncode), self.lang, style="error")
            return
        installed = info.get("installed_tag") or "?"
        if not info.get("update_available"):
            widgets.message(self.term, bg, self.T("updateLatest", installed=installed), self.lang, style="ok")
            return
        if not widgets.confirm(self.term, bg, self.T("updateAvailable", installed=installed, latest=info.get("latest_tag", "?")),
                               self.lang, default=True):
            return
        with self.term.suspended():
            code = subprocess.call([sys.executable, str(script), *update_args(kind, ids, "apply")], cwd=str(PROJECT_ROOT))
            if code == 0:
                print(self.T("updateDone"))
            widgets.pause(self.lang)
        if code == 0:
            raise SystemExit(0)  # this process still runs the old code

    def about(self, bg):
        widgets.message(self.term, bg, self.T("aboutText", version=__version__), self.lang, title=self.T("menuAbout"))

    # -- entry --
    def interactive(self, what="menu"):
        with self.term:
            if what == "skills":
                catalog.run(self.term, self.lang, on_ask_agent=self.ask_agent)
            else:
                self.main_menu()


def run_install(cmd: list) -> int:
    """An engine's official installer, in this terminal."""
    if sys.platform == "win32" and cmd and cmd[0].lower() == "powershell.exe" and "-Command" in cmd:
        # -File with the script on disk: security software flags long
        # inline -Command scripts (agent.rs materialize_windows_install_command).
        import tempfile
        script = cmd[cmd.index("-Command") + 1]
        fd, path = tempfile.mkstemp(suffix=".ps1", prefix="agent-deck-install-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(script)
        try:
            return subprocess.call(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path])
        finally:
            os.unlink(path)
    env = dict(os.environ, PATH=engines.child_path_env())
    return subprocess.call(cmd, env=env)

# ── Command line ───────────────────────────────────────────────────────────

USAGE = __doc__


def parse_args(argv):
    """(command, options, rest). Unknown options are an error (None command)."""
    opts = {"lang": None, "engine": None, "cwd": None, "channel": None}
    rest, cmd, i = [], None, 0
    while i < len(argv):
        a = argv[i]
        if a == "--":
            rest += argv[i + 1:]
            break
        if a in ("-h", "--help"):
            return "help", opts, []
        if a in ("--stable", "--test"):
            opts["channel"] = a[2:]
            i += 1
            continue
        if a in ("--lang", "--engine", "--cwd"):
            if i + 1 >= len(argv):
                return None, opts, [a]
            opts[a[2:]] = argv[i + 1]
            i += 2
            continue
        if cmd is None:
            cmd = a
        else:
            rest.append(a)
        i += 1
    return cmd or "menu", opts, rest


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cmd, opts, rest = parse_args(argv)
    if cmd in (None, "help") or cmd not in ("menu", "start", "skills", "engines", "catalog", "update"):
        print(USAGE)
        return 0 if cmd == "help" else 2
    lang = opts["lang"] if opts["lang"] in ("ja", "en") else None
    app = App(lang)

    if cmd == "catalog":
        if not rest:
            print(USAGE)
            return 2
        data = None
        if rest[0] in ("create", "save", "export", "import-file") and not sys.stdin.isatty():
            data = json.loads(sys.stdin.read() or "{}")
        r = catalog.call_api(rest[0], rest[1:], data)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1

    if cmd == "engines":
        chosen = app.chosen_engine()[0]["id"]
        for e, p in app.engine_status():
            mark = "*" if e["id"] == chosen else " "
            print(f"{mark} {e['id']:<8} {e.get('name', ''):<14} {p or '(' + app.T('notInstalled') + ')'}")
        return 0

    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("agent-deck CLI: this command needs an interactive terminal.", file=sys.stderr)
        return 2

    if cmd == "start":
        if opts["engine"]:
            ids = [e["id"] for e in engines.engines()]
            if opts["engine"] not in ids:
                print(app.T("unknownEngine", id=opts["engine"], ids=", ".join(ids)), file=sys.stderr)
                return 2
            app.state["engine"] = opts["engine"]
        if opts["cwd"]:
            f = parse_folder_input(opts["cwd"], app.here)
            if f is None:
                print(app.T("folderMissing", path=opts["cwd"]), file=sys.stderr)
                return 2
            remember_folder(app.state, f)
        save_state(app.state)
        e, exe = app.chosen_engine()
        if not exe:
            print(app.T("engineMissing", name=e.get("name", e["id"])), file=sys.stderr)
            cmd_line = engines.install_command(e["id"])
            if cmd_line:
                print("  " + " ".join(cmd_line)[:200], file=sys.stderr)
            return 1
        cwd = app.folder() or str(PROJECT_ROOT)
        print(app.T("starting", engine=e.get("name", e["id"]), cwd=cwd))
        try:
            code, _ = engines.run_session(e, exe, Path(cwd), rest)
        except sessions.FolderInUse as err:
            print(app.folder_in_use(cwd, err), file=sys.stderr)
            return 1
        return code

    if cmd == "update":
        with app.term:
            app.update(widgets.blank, opts["channel"] or "stable")
        return 0

    app.interactive("skills" if cmd == "skills" else "menu")
    return 0


if __name__ == "__main__":
    sys.exit(main())
