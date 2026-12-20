"""A tiny full-screen terminal layer for the CLI mode, standard library only.

Works the same on macOS/Linux (termios) and Windows 10+ (msvcrt + the
console's VT mode), so the CLI needs no pip packages and runs even before
the venv exists. Screens are drawn as lists of lines; a line is a list of
(text, style) segments, and widths are counted in terminal columns
(Japanese characters take two).
"""
import os
import shutil
import sys
import time
import unicodedata
from contextlib import contextmanager

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import msvcrt
else:
    import select
    import termios
    import tty

# ── Text width ─────────────────────────────────────────────────────────────

def char_width(c: str) -> int:
    if c == "\t":
        return 4
    o = ord(c)
    if o < 32 or 0x7F <= o < 0xA0:
        return 0
    if unicodedata.combining(c) or o in (0x200B, 0x200D, 0xFE0F):
        return 0
    if unicodedata.east_asian_width(c) in ("W", "F"):
        return 2
    return 1


def width(s: str) -> int:
    return sum(char_width(c) for c in s)


def clip(s: str, w: int, ellipsis: bool = True) -> str:
    """At most w columns (a cut-off wide char becomes a space)."""
    if width(s) <= w:
        return s
    out, used = [], 0
    limit = w - 1 if ellipsis and w > 1 else w
    for c in s:
        cw = char_width(c)
        if used + cw > limit:
            break
        out.append(c)
        used += cw
    if ellipsis and w > 1:
        out.append("…")
        used += 1
    return "".join(out) + " " * max(0, w - used)


def fit(s: str, w: int) -> str:
    """Exactly w columns: clipped or padded with spaces."""
    s = s.replace("\t", "    ")
    s = clip(s, w)
    return s + " " * max(0, w - width(s))


def wrap(text: str, w: int) -> list:
    """Hard-wrap at w columns, keeping the text's own line breaks.
    Breaks at a space when there is one in the line's last third."""
    w = max(1, w)
    out = []
    for para in (text or "").replace("\r\n", "\n").replace("\t", "    ").split("\n"):
        line, used = "", 0
        for c in para:
            cw = char_width(c)
            if used + cw > w:
                cut = line.rfind(" ")
                if cut > len(line) * 2 // 3:
                    out.append(line[:cut])
                    line = line[cut + 1:]
                    used = width(line)
                else:
                    out.append(line)
                    line, used = "", 0
            line += c
            used += cw
        out.append(line)
    return out


def slice_cols(s: str, start: int, end: int) -> str:
    """The columns [start, end) of plain text s, padded; a wide char cut in
    half at either edge becomes a space."""
    out, col = [], 0
    for c in s:
        cw = char_width(c)
        if col >= end:
            break
        if col >= start and col + cw <= end:
            out.append(c)
        elif col + cw > start and col < end:
            out.append(" " * (min(col + cw, end) - max(col, start)))
        col += cw
    res = "".join(out)
    return res + " " * max(0, (end - start) - width(res))

# ── Styles ─────────────────────────────────────────────────────────────────

STYLES = {
    "": "",
    "bold": "\x1b[1m",
    "dim": "\x1b[2m",
    "rev": "\x1b[7m",
    "title": "\x1b[1;7m",
    "sel": "\x1b[1;30;46m",
    "accent": "\x1b[1;36m",
    "ok": "\x1b[32m",
    "error": "\x1b[1;31m",
    "warn": "\x1b[33m",
    "info": "\x1b[36m",
    "tag": "\x1b[35m",
    "box": "\x1b[0m",
    "boxsel": "\x1b[1;30;46m",
    "danger": "\x1b[31m",
}
RESET = "\x1b[0m"


def seg_line(segments, w: int) -> str:
    """Render one line of (text, style) segments to exactly w columns."""
    out, used = [], 0
    for text, style in segments:
        if used >= w:
            break
        text = text.replace("\t", "    ")
        room = w - used
        if width(text) > room:
            text = clip(text, room)
        out.append(STYLES.get(style, style) + text + (RESET if style else ""))
        used += width(text)
    if used < w:
        out.append(" " * (w - used))
    return "".join(out)


def plain(segments) -> str:
    return "".join(t for t, _ in segments)

# ── Keys ───────────────────────────────────────────────────────────────────

_CSI = {
    "A": "up", "B": "down", "C": "right", "D": "left", "H": "home", "F": "end", "Z": "backtab",
    "1~": "home", "4~": "end", "7~": "home", "8~": "end", "3~": "delete", "5~": "pgup", "6~": "pgdn",
    "2~": "insert",
}
_WIN = {"H": "up", "P": "down", "K": "left", "M": "right", "G": "home", "O": "end",
        "I": "pgup", "Q": "pgdn", "S": "delete", "R": "insert", "\x0f": "backtab"}
_CTRL = {"\r": "enter", "\n": "enter", "\t": "tab", "\x7f": "backspace", "\x08": "backspace",
         "\x03": "ctrl-c", "\x04": "ctrl-d", "\x0f": "ctrl-o", "\x15": "ctrl-u", "\x1b": "esc"}


class Terminal:
    """Raw-mode, alternate-screen terminal. Use as a context manager; call
    suspended() around anything that needs the normal terminal (a session,
    an editor, a script's own output)."""

    def __init__(self):
        self.fd = None
        self._saved = None
        self._active = False
        self._pending = ""

    # -- mode switching --
    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    def start(self):
        if self._active:
            return
        if IS_WINDOWS:
            _enable_windows_vt()
        else:
            self.fd = sys.stdin.fileno()
            self._saved = termios.tcgetattr(self.fd)
            tty.setraw(self.fd)
        self._write("\x1b[?1049h\x1b[?25l\x1b[H\x1b[2J")
        self._active = True

    def stop(self):
        if not self._active:
            return
        self._write("\x1b[0m\x1b[?25h\x1b[?1049l")
        if not IS_WINDOWS and self._saved is not None:
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self._saved)
        self._active = False

    @contextmanager
    def suspended(self):
        was = self._active
        self.stop()
        try:
            yield
        finally:
            if was:
                self.start()

    # -- output --
    def _write(self, s: str):
        sys.stdout.write(s)
        sys.stdout.flush()

    def size(self):
        s = shutil.get_terminal_size((100, 30))
        return max(40, s.columns), max(12, s.lines)

    def draw(self, lines):
        """lines: list of segment lists (already laid out for size())."""
        cols, rows = self.size()
        # The last column is left empty: writing it makes some terminals
        # wrap (Windows conhost) and scroll the whole screen by a line.
        w = cols - 1
        buf = ["\x1b[H"]
        for i in range(rows):
            segs = lines[i] if i < len(lines) else []
            buf.append(seg_line(segs, w))
            buf.append("\x1b[K")
            if i < rows - 1:
                buf.append("\r\n")
        self._write("".join(buf))

    # -- input --
    def read_key(self, timeout=None):
        """A key name ('up', 'enter', 'esc', ...) or the typed character;
        None if nothing arrived within timeout seconds."""
        if IS_WINDOWS:
            return self._read_key_windows(timeout)
        return self._read_key_posix(timeout)

    def _read_key_windows(self, timeout):
        end = None if timeout is None else time.monotonic() + timeout
        while not msvcrt.kbhit():
            if end is not None and time.monotonic() >= end:
                return None
            time.sleep(0.01)
        c = msvcrt.getwch()
        if c in ("\x00", "\xe0"):
            return _WIN.get(msvcrt.getwch(), None) or self._read_key_windows(timeout)
        if c == "\x1b":
            # VT input sequences (Windows Terminal with VT input) or a bare Esc.
            time.sleep(0.02)
            if msvcrt.kbhit():
                seq = ""
                while msvcrt.kbhit() and len(seq) < 8:
                    seq += msvcrt.getwch()
                return _parse_esc(seq)
            return "esc"
        return _CTRL.get(c, c)

    def _read_byte_chunk(self, timeout):
        r, _, _ = select.select([self.fd], [], [], timeout)
        if not r:
            return b""
        return os.read(self.fd, 64)

    def _read_key_posix(self, timeout):
        if not self._pending:
            data = self._read_byte_chunk(timeout)
            if not data:
                return None
            # complete a multi-byte UTF-8 character split across reads
            while True:
                try:
                    self._pending += data.decode("utf-8")
                    break
                except UnicodeDecodeError as e:
                    if e.reason == "unexpected end of data":
                        more = self._read_byte_chunk(0.05)
                        if not more:
                            self._pending += data.decode("utf-8", "replace")
                            break
                        data += more
                    else:
                        self._pending += data.decode("utf-8", "replace")
                        break
        c, self._pending = self._pending[0], self._pending[1:]
        if c == "\x1b":
            if not self._pending:
                more = self._read_byte_chunk(0.03)
                self._pending += more.decode("utf-8", "replace") if more else ""
            if not self._pending:
                return "esc"
            # consume one escape sequence
            seq = self._pending
            if seq[0] in "[O":
                j = 1
                while j < len(seq) and not (seq[j].isalpha() or seq[j] == "~"):
                    j += 1
                self._pending = seq[j + 1:]
                return _parse_esc(seq[:j + 1])
            # Alt+key (Esc then the key): "alt-<key>". It used to come back
            # as "esc" (which closes most dialogs) followed by the key.
            if seq[0].isprintable():
                self._pending = seq[1:]
                return "alt-" + seq[0].lower()
            return "esc"
        return _CTRL.get(c, c)


def _parse_esc(seq: str):
    if seq[:1] in ("[", "O"):
        body = seq[1:]
        if body in _CSI:
            return _CSI[body]
        # modifiers like 1;5A -> A
        if body and body[-1] in "ABCDHF":
            return _CSI[body[-1]]
        if ";" in body and body.endswith("~"):
            return _CSI.get(body.split(";")[0] + "~")
    return "esc"


def _enable_windows_vt():
    """ANSI escape handling + UTF-8 in the Windows console."""
    try:
        import ctypes
        k = ctypes.windll.kernel32
        k.SetConsoleOutputCP(65001)
        k.SetConsoleCP(65001)
        h = k.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
