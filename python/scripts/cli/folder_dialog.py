"""A folder chooser for the CLI, modelled on zee's terminal "Open Folder"
dialog (github.com/kh813/zee, crates/zee-tui/src/widgets/dialog.rs:
FileBrowser + OpenFolderDialog):

    ┌ Choose a working folder ─────────────────────────────────────────┐
    │ /Users/me/projects                                               │  where you are
    │ [ ] Show hidden (Alt+H)                                          │
    │  ..   /   ~   Docs   Downloads                                   │  quick jumps
    │ Name ▲                                  Size   Modified          │
    │ ▸ ../                                                            │
    │   agent-deck/                                 2026-12-20 17:35   │
    │   notes.txt                           1.2 KB  2026-12-19 09:10   │  files: dimmed
    │                                                                  │  error line
    │ Folder name: ____________________  [ Choose This Folder ]        │
    │ ↑↓ move  Enter open  BS up  Tab switch  Ctrl+O choose  Esc cancel│
    └──────────────────────────────────────────────────────────────────┘

Enter goes into a folder; the button (or Ctrl+O) chooses the folder being
shown. Keyboard only (zee also takes mouse clicks): Tab moves between the
list, the quick jumps, the folder-name field and the button. Typing `/`,
`~` or a quote in the list moves to the folder-name field, so a path can be
typed -- or a folder dragged in from Finder / Explorer -- as in a GUI file
chooser. Alt+H (or `.`, since a Windows console doesn't pass Alt+letter
on) shows hidden files.
"""
import os
import shlex
import stat
import sys
import time
from pathlib import Path

from .term import fit, width
from .text import t
from .widgets import _box_width, make_box, overlay

IS_WINDOWS = sys.platform == "win32"
FOCUS = ("list", "nav", "input", "button")
NAV = ("..", "/", "~", "docs", "downloads")


def parse_folder_input(typed: str, base: str, is_windows: bool = IS_WINDOWS):
    """The folder a typed / pasted / dragged-in path names, resolved and
    absolute; None if there is no such folder. A relative path is taken
    from base.

    Dragging a folder from Finder into Terminal inserts its path with
    shell escapes (`/Users/me/My\\ Folder `), and other terminals quote it
    (`'/Users/me/My Folder'`): both are undone on macOS/Linux. On Windows a
    dropped path may be in double quotes; backslashes are separators there."""
    s = (typed or "").strip()
    if not s:
        return None
    candidates = [s]
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        candidates.append(s[1:-1])
    if not is_windows:
        try:
            parts = shlex.split(s)
        except ValueError:
            parts = []
        if len(parts) == 1:
            candidates.append(parts[0])
    for c in candidates:
        p = Path(os.path.expanduser(c))
        if not p.is_absolute():
            p = Path(base) / p
        if p.is_dir():
            return str(p.resolve())
    return None


def _is_hidden(entry) -> bool:
    if entry.name.startswith("."):
        return True
    if IS_WINDOWS:
        try:
            attrs = entry.stat(follow_symlinks=False).st_file_attributes
            return bool(attrs & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))
        except (OSError, AttributeError):
            return False
    return False


def human_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return ""


class Entry:
    __slots__ = ("name", "is_dir", "size", "mtime")

    def __init__(self, name, is_dir, size=0, mtime=None):
        self.name, self.is_dir, self.size, self.mtime = name, is_dir, size, mtime


class FolderBrowser:
    """The dialog's state and keys, without any drawing (zee's FileBrowser)."""

    def __init__(self, start, lang="en", show_hidden=False):
        self.lang = lang
        self.show_hidden = show_hidden
        self.cwd = None
        self.entries = []
        self.index = 0
        self.focus = "list"
        self.nav_index = 0
        self.text = ""
        self.error = ""
        self._typed = ("", 0.0)  # typeahead: (prefix, time)
        start = Path(start or os.getcwd()).expanduser()
        for candidate in (start, Path.home(), Path(start.anchor or "/")):
            if self.go(candidate):
                break

    # -- listing --
    def list_dir(self, folder: Path):
        out = []
        with os.scandir(folder) as it:
            for e in it:
                if not self.show_hidden and _is_hidden(e):
                    continue
                try:
                    is_dir = e.is_dir()
                    st = e.stat()
                    size, mtime = (0 if is_dir else st.st_size), st.st_mtime
                except OSError:
                    is_dir, size, mtime = False, 0, None
                out.append(Entry(e.name, is_dir, size, mtime))
        out.sort(key=lambda x: (not x.is_dir, x.name.lower()))
        if folder.parent != folder:
            out.insert(0, Entry("..", True))
        return out

    def go(self, folder, select=None) -> bool:
        """Show folder; False (and an error) if it can't be read."""
        try:
            folder = Path(folder).resolve()
            entries = self.list_dir(folder)
        except OSError as e:
            self.error = t(self.lang, "folderCantOpen", path=str(folder), err=e.strerror or str(e))
            return False
        self.cwd, self.entries, self.error = folder, entries, ""
        self.index = 0
        if select:
            for i, e in enumerate(entries):
                if e.name == select:
                    self.index = i
                    break
        return True

    def up(self):
        if self.cwd.parent != self.cwd:
            self.go(self.cwd.parent, select=self.cwd.name)

    def open_selected(self):
        if not self.entries:
            return
        e = self.entries[self.index]
        if e.name == "..":
            self.up()
        elif e.is_dir:
            self.go(self.cwd / e.name)

    def toggle_hidden(self):
        self.show_hidden = not self.show_hidden
        keep = self.entries[self.index].name if self.entries else None
        self.go(self.cwd, select=keep)

    def jump(self, nav):
        home = Path.home()
        target = {
            "..": self.cwd.parent,
            "/": Path(self.cwd.anchor or "/"),
            "~": home,
            "docs": home / "Documents",
            "downloads": home / "Downloads",
        }[nav]
        if nav == "..":
            self.up()
        else:
            self.go(target)

    def typeahead(self, ch):
        now = time.monotonic()
        prefix, at = self._typed
        prefix = (prefix + ch if now - at < 1.0 else ch).lower()
        self._typed = (prefix, now)
        names = [e.name.lower() for e in self.entries]
        # One letter, or the same letter again and again: step to the next
        # match (as Finder / Explorer do). Several letters: the first match
        # from here on.
        if len(set(prefix)) == 1:
            prefix, start = prefix[0], self.index + 1
        else:
            start = self.index
        order = list(range(start, len(names))) + list(range(0, start))
        for i in order:
            if names[i] != ".." and names[i].startswith(prefix):
                self.index = i
                return

    # -- keys --
    def key(self, k, page=10):
        """Handle one key: ('done', folder) / ('cancel', None) / None."""
        if k in ("esc", "ctrl-c"):
            return ("cancel", None)
        if k == "ctrl-o":
            return ("done", str(self.cwd))
        if k in ("tab", "backtab"):
            step = 1 if k == "tab" else -1
            self.focus = FOCUS[(FOCUS.index(self.focus) + step) % len(FOCUS)]
            return None
        if k == "alt-h":
            self.toggle_hidden()
            return None
        handler = getattr(self, "_key_" + self.focus)
        return handler(k, page)

    def _key_list(self, k, page):
        n = len(self.entries)
        if k == "up":
            self.index = max(0, self.index - 1)
        elif k == "down":
            self.index = min(max(0, n - 1), self.index + 1)
        elif k == "pgup":
            self.index = max(0, self.index - page)
        elif k == "pgdn":
            self.index = min(max(0, n - 1), self.index + page)
        elif k == "home":
            self.index = 0
        elif k == "end":
            self.index = max(0, n - 1)
        elif k in ("enter", "right"):
            self.open_selected()
        elif k in ("backspace", "left"):
            self.up()
        elif k == ".":
            self.toggle_hidden()
        elif isinstance(k, str) and len(k) == 1 and k in "/~'\"\\":
            # a path being typed or dropped in: over to the folder-name field
            self.focus, self.text = "input", k
        elif isinstance(k, str) and len(k) == 1 and k.isprintable() and k != " ":
            self.typeahead(k)
        return None

    def _key_nav(self, k, page):
        if k in ("left", "up"):
            self.nav_index = (self.nav_index - 1) % len(NAV)
        elif k in ("right", "down"):
            self.nav_index = (self.nav_index + 1) % len(NAV)
        elif k == "enter":
            self.jump(NAV[self.nav_index])
        return None

    def _key_input(self, k, page):
        if k == "enter":
            if not self.text.strip():
                return ("done", str(self.cwd))
            f = parse_folder_input(self.text, str(self.cwd))
            if f is None:
                self.error = t(self.lang, "folderMissing", path=self.text.strip())
                return None
            return ("done", f)
        if k == "backspace":
            self.text = self.text[:-1]
        elif k == "ctrl-u":
            self.text = ""
        elif isinstance(k, str) and len(k) == 1 and k.isprintable():
            self.text += k
            self.error = ""
        return None

    def _key_button(self, k, page):
        if k in ("enter", " "):
            return ("done", str(self.cwd))
        return None


# ── Drawing ────────────────────────────────────────────────────────────────

def _rjust(text, w):
    """Right-align by display width (CJK characters take two columns)."""
    return " " * max(0, w - width(text)) + text


def _fmt_time(mtime):
    if mtime is None:
        return ""
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime))


def render(b: FolderBrowser, lang, cols, rows):
    """(body lines, hint, inner width) for the box."""
    inner = _box_width(cols, 96)
    T = lambda key, **kw: t(lang, key, **kw)  # noqa: E731
    size_w, time_w = 9, 16
    name_w = max(10, inner - size_w - time_w - 3)  # row: mark+name | " " | size | "  " | time
    visible = max(3, min(18, rows - 13))

    path = str(b.cwd)
    if width(path) > inner:  # keep the end of a long path, where you are
        while width("…" + path) > inner:
            path = path[1:]
        path = "…" + path
    body = [[(fit(path, inner), "bold")]]
    body.append([(fit(f"[{'x' if b.show_hidden else ' '}] {T('folderShowHidden')}", inner), "")])
    nav = []
    for i, key in enumerate(NAV):
        label = {"docs": T("folderNavDocs"), "downloads": T("folderNavDownloads")}.get(key, key)
        on = b.focus == "nav" and i == b.nav_index
        nav += [(f" {label} ", "sel" if on else "rev"), (" ", "")]
    body.append(nav)
    head = fit(T("folderColName") + " ▲", name_w) + " " + \
        _rjust(T("folderColSize"), size_w) + "  " + fit(T("folderColModified"), time_w)
    body.append([(fit(head, inner), "bold")])

    top = 0
    if b.index >= visible:
        top = b.index - visible + 1
    for i in range(top, min(len(b.entries), top + visible)):
        e = b.entries[i]
        mark = "▸ " if i == b.index else "  "
        name = e.name + ("/" if e.is_dir else "")
        size = "" if e.is_dir else human_size(e.size)
        line = fit(mark + name, name_w) + " " + size.rjust(size_w) + "  " + fit(_fmt_time(e.mtime), time_w)
        if i == b.index:
            style = "boxsel" if b.focus == "list" else "rev"
        else:
            style = "" if e.is_dir else "dim"
        body.append([(fit(line, inner), style)])
    for _ in range(visible - (min(len(b.entries), top + visible) - top)):
        body.append([("", "")])
    if not b.entries:
        body[-visible] = [(fit("  " + T("folderEmpty"), inner), "dim")]

    body.append([(fit(b.error, inner), "error")] if b.error else [("", "")])

    label = T("folderNameLabel") + ": "
    button = f"[ {T('folderChooseThis')} ]"
    field_w = max(8, inner - width(label) - width(button) - 2)
    shown = b.text[-(field_w - 1):] if width(b.text) >= field_w else b.text
    field_style = "sel" if b.focus == "input" else "rev"
    body.append([(label, ""), (fit(shown + ("▏" if b.focus == "input" else ""), field_w), field_style), ("  ", ""),
                 (button, "sel" if b.focus == "button" else "accent")])
    hint = T({"list": "folderHintList", "nav": "folderHintNav", "input": "folderHintInput",
              "button": "folderHintButton"}[b.focus])
    return body, hint, inner, visible


def choose_folder(term, bg, lang, start, title=None):
    """Show the dialog; the chosen folder (absolute path) or None."""
    b = FolderBrowser(start, lang)
    while True:
        cols, rows = term.size()
        body, hint, inner, visible = render(b, lang, cols, rows)
        term.draw(overlay(bg(cols, rows), make_box(title or t(lang, "pickFolder"), body, hint, inner), cols, rows))
        k = term.read_key(0.5)
        if k is None:
            continue
        res = b.key(k, page=visible)
        if res:
            return res[1] if res[0] == "done" else None
