"""Which working folders are in use, across the app and every CLI session.

The app refuses the same (or a nested) folder in two tabs so two agents never
edit the same files (app_specs.md 5.7.4). CLI sessions are separate
processes, so each one keeps, while it runs,

  <root>/tmp/agent-deck-cli-sessions/<id>.json   {id, label, cwd, pid}
  <root>/tmp/agent-deck-cli-sessions/<id>.lock   held with an OS file lock

and the app keeps its tabs in tmp/agent-deck-sessions.json while holding
tmp/agent-deck-app.lock. The OS drops a lock when its holder exits, however
it exits: a record whose lock is free is left over from a crash and ignored.
Read by the app too (src-tauri/src/cli_sessions.rs) and by the guard hook.

Standard library only, no imports from this package: the hook loads it.
"""
import errno
import json
import os
import sys
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path

CLI_DIR = "agent-deck-cli-sessions"
APP_REGISTRY = "agent-deck-sessions.json"
APP_LOCK = "agent-deck-app.lock"
MUTEX = ".mutex"
MUTEX_TIMEOUT_S = 10
CASE_INSENSITIVE = sys.platform in ("win32", "darwin")


class FolderInUse(Exception):
    def __init__(self, conflict: dict):
        super().__init__(conflict.get("cwd", ""))
        self.conflict = conflict


# ── OS file locks ──────────────────────────────────────────────────────────

def _try_lock(fh, shared=False):
    """True: locked. False: someone else holds it. None: locks don't work
    here (some network drives)."""
    try:
        if sys.platform == "win32":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        return True
    except OSError as e:
        held = (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES, errno.EDEADLK)
        return False if e.errno in held else None


def _unlock(fh):
    try:
        if sys.platform == "win32":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def _is_held(path: Path, shared=True) -> bool:
    """Does a live process hold this lock? (The app holds its lock shared --
    two app windows may run -- so that one is probed with shared=False.)"""
    try:
        with open(path, "r+b") as fh:
            got = _try_lock(fh, shared)
            if got:
                _unlock(fh)
            return got is False
    except OSError:
        return False


def _lock_waiting(fh, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        got = _try_lock(fh)
        if got is not False:
            return bool(got)
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)


@contextmanager
def _mutex(folder: Path):
    """One CLI start at a time checks and records its folder."""
    with open(folder / MUTEX, "a+b") as fh:
        got = _lock_waiting(fh, MUTEX_TIMEOUT_S)
        try:
            yield
        finally:
            if got:
                _unlock(fh)


# ── Folder comparison ──────────────────────────────────────────────────────

def canonical_folder(path) -> str:
    p = os.path.realpath(os.path.expanduser(str(path)))
    return p[4:] if p.startswith("\\\\?\\") and not p.startswith("\\\\?\\UNC\\") else p


def folders_overlap(a, b, case_insensitive: bool = CASE_INSENSITIVE) -> bool:
    """Same folder, or one inside the other (sessions.ts foldersOverlap)."""
    def norm(p):
        p = unicodedata.normalize("NFC", canonical_folder(p)).replace("\\", "/").rstrip("/") + "/"
        return p.lower() if case_insensitive else p
    if not a or not b:
        return False
    x, y = norm(a), norm(b)
    return x.startswith(y) or y.startswith(x)


# ── Who is running ─────────────────────────────────────────────────────────

def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def live_cli_sessions(root: Path) -> list:
    out = []
    for p in sorted((Path(root) / "tmp" / CLI_DIR).glob("*.json")):
        rec = _read_json(p)
        if isinstance(rec, dict) and rec.get("cwd") and _is_held(p.with_suffix(".lock")):
            out.append({**rec, "source": "cli"})
    return out


def app_tabs(root: Path, need_lock: bool = True) -> list:
    """The running app's tabs. need_lock=False also trusts a tab list from an
    app version that doesn't take the lock yet (the guard hook)."""
    tmp = Path(root) / "tmp"
    lock = tmp / APP_LOCK
    if (need_lock or lock.exists()) and not _is_held(lock, shared=False):
        return []
    data = _read_json(tmp / APP_REGISTRY)
    tabs = data.get("sessions") if isinstance(data, dict) else None
    return [{**s, "source": "app"} for s in tabs or [] if isinstance(s, dict)]


def find_conflict(cwd, root: Path, ignore_id: str = ""):
    """The app tab or CLI session using this folder (or a nested one)."""
    for s in app_tabs(root) + live_cli_sessions(root):
        if s.get("id") != ignore_id and folders_overlap(s.get("cwd"), cwd):
            return s
    return None


def _remove(*paths):
    for p in paths:
        try:
            p.unlink()
        except OSError:
            pass  # already gone, or open for a moment in a reader (Windows)


def _prune(folder: Path):
    """Drop what crashed sessions left behind (call with the mutex held)."""
    for p in [*folder.glob("*.json"), *folder.glob("*.lock")]:
        if not _is_held(p.with_suffix(".lock")):
            _remove(p.with_suffix(".json"), p.with_suffix(".lock"))


@contextmanager
def claim(cwd, root: Path, session_id: str):
    """Holds this folder for a CLI session; FolderInUse if it's taken.

    The record is written BEFORE looking at the app's tabs, and the app
    writes its tab list before looking at CLI records, so when both start at
    the same moment at least one of them sees the other."""
    folder = Path(root) / "tmp" / CLI_DIR
    folder.mkdir(parents=True, exist_ok=True)
    record, lock = folder / f"{session_id}.json", folder / f"{session_id}.lock"
    cwd = canonical_folder(cwd)
    fh = None
    try:
        with _mutex(folder):
            _prune(folder)
            fh = open(lock, "a+b")
            _lock_waiting(fh, 2)
            text = json.dumps({"id": session_id, "label": f"CLI: {os.path.basename(cwd) or cwd}",
                               "cwd": cwd, "pid": os.getpid()}, ensure_ascii=False)
            part = folder / f"{session_id}.tmp"
            part.write_text(text, encoding="utf-8")
            os.replace(part, record)
            conflict = find_conflict(cwd, root, ignore_id=session_id)
            if conflict:
                raise FolderInUse(conflict)
        yield
    finally:
        _remove(record)
        if fh:
            _unlock(fh)
            fh.close()
        _remove(lock)
