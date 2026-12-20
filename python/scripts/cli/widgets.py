"""Dialogs for the CLI's pseudo-GUI: a centered box drawn over the current
screen (which is dimmed behind it), plus a full-screen pager and a
"working…" spinner for slow operations.

Every function takes `bg`, a callable (cols, rows) -> lines that redraws
the screen underneath, so the dialog can be repainted after a resize.
"""
import threading

from .term import clip, fit, plain, slice_cols, width, wrap
from .text import t

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def blank(cols, rows):
    """An empty background (for dialogs shown before any screen)."""
    return []


def overlay(bg_lines, box_lines, cols, rows):
    """Box lines (segment lists) centered over a dimmed, plain-text copy of
    the background."""
    w = cols - 1
    bw = max((width(plain(b)) for b in box_lines), default=0)
    bh = len(box_lines)
    x = max(0, (w - bw) // 2)
    y = max(0, (rows - bh) // 2)
    out = []
    for i in range(rows):
        under = plain(bg_lines[i]) if i < len(bg_lines) else ""
        if y <= i < y + bh:
            seg = box_lines[i - y]
            out.append([(slice_cols(under, 0, x), "dim")] + seg + [(slice_cols(under, x + bw, w), "dim")])
        else:
            out.append([(fit(under, w), "dim")])
    return out


def make_box(title, body, hint, inner_w):
    """A bordered box: body is a list of segment lists, each padded to inner_w."""
    top_title = f" {title} " if title else ""
    top = "┌" + top_title + "─" * max(0, inner_w + 2 - width(top_title)) + "┐"
    lines = [[(clip(top, inner_w + 4, ellipsis=False), "accent")]]
    for segs in body:
        used = width(plain(segs))
        lines.append([("│ ", "accent")] + segs + [(" " * max(0, inner_w - used), ""), (" │", "accent")])
    if hint:
        lines.append([("│ ", "accent"), (fit(hint, inner_w), "dim"), (" │", "accent")])
    lines.append([("└" + "─" * (inner_w + 2) + "┘", "accent")])
    return lines


def _box_width(cols, wanted):
    return max(20, min(wanted, cols - 7))


def _text_rows(text, inner_w, style=""):
    return [[(fit(l, inner_w), style)] for l in wrap(text, inner_w)]


def message(term, bg, text, lang, title="", style=""):
    """Shows text until Enter/Esc/q."""
    while True:
        cols, rows = term.size()
        inner = _box_width(cols, max(30, min(90, max(width(l) for l in (text or " ").split("\n")) + 2)))
        body = _text_rows(text, inner, style)[: rows - 5]
        term.draw(overlay(bg(cols, rows), make_box(title, body, t(lang, "messageHint"), inner), cols, rows))
        k = term.read_key(0.5)
        if k in ("enter", "esc", "q", " ", "ctrl-c"):
            return


def confirm(term, bg, text, lang, default=False, title="agent-deck"):
    """Yes/No question; Esc counts as No."""
    yes = default
    while True:
        cols, rows = term.size()
        inner = _box_width(cols, 70)
        body = _text_rows(text, inner)[: rows - 7]
        y_label, n_label = f"  {t(lang, 'yes')}  ", f"  {t(lang, 'no')}  "
        buttons = [(y_label, "sel" if yes else "rev"), ("   ", ""), (n_label, "sel" if not yes else "rev")]
        pad = max(0, (inner - width(plain(buttons))) // 2)
        body += [[("", "")], [(" " * pad, "")] + buttons]
        term.draw(overlay(bg(cols, rows), make_box(title, body, t(lang, "confirmHint"), inner), cols, rows))
        k = term.read_key(0.5)
        if k in ("left", "right", "tab", "backtab", "h", "l"):
            yes = not yes
        elif k in ("y", "Y"):
            return True
        elif k in ("n", "N", "esc", "ctrl-c", "q"):
            return False
        elif k == "enter":
            return yes


def select(term, bg, title, items, lang, index=0, hint=None):
    """Pick one of items (str, or (label, style)); its index, or None on Esc."""
    if not items:
        return None
    items = [(i, "") if isinstance(i, str) else i for i in items]
    index = max(0, min(index, len(items) - 1))
    top = 0
    while True:
        cols, rows = term.size()
        inner = _box_width(cols, max(30, max(width(l) for l, _ in items) + 4))
        visible = max(3, min(len(items), rows - 6))
        if index < top:
            top = index
        elif index >= top + visible:
            top = index - visible + 1
        body = []
        for i in range(top, min(len(items), top + visible)):
            label, style = items[i]
            mark = "▸ " if i == index else "  "
            body.append([(fit(mark + label, inner), "boxsel" if i == index else style)])
        term.draw(overlay(bg(cols, rows), make_box(title, body, hint or t(lang, "selectHint"), inner), cols, rows))
        k = term.read_key(0.5)
        if k in ("up", "k"):
            index = (index - 1) % len(items)
        elif k in ("down", "j"):
            index = (index + 1) % len(items)
        elif k == "pgup":
            index = max(0, index - visible)
        elif k == "pgdn":
            index = min(len(items) - 1, index + visible)
        elif k == "home":
            index = 0
        elif k == "end":
            index = len(items) - 1
        elif k == "enter":
            return index
        elif k in ("esc", "q", "ctrl-c"):
            return None
        elif isinstance(k, str) and len(k) == 1 and k.isdigit() and k != "0" and int(k) <= len(items):
            return int(k) - 1


def prompt(term, bg, title, lang, initial="", note="", replace_initial=False):
    """A one-line text field; the text, or None on Esc.

    replace_initial: the initial text is shown selected, and the first
    character typed (or pasted / dropped in) replaces it, as in a GUI text
    box; any editing key (arrows, Backspace, ...) keeps it to edit instead."""
    text = list(initial)
    pos = len(text)
    selected = replace_initial and bool(text)
    while True:
        cols, rows = term.size()
        inner = _box_width(cols, 80)
        body = _text_rows(note, inner, "dim") if note else []
        s = "".join(text)
        # keep the cursor in view
        before = "".join(text[:pos])
        shift = max(0, width(before) - (inner - 2))
        shown = slice_cols(s + " ", shift, shift + inner)
        cur = width(before) - shift
        if selected:
            field = [(slice_cols(shown, 0, inner), "sel")]
        else:
            field = [(slice_cols(shown, 0, cur), "rev"), (slice_cols(shown, cur, cur + 1) or " ", "sel"),
                     (slice_cols(shown, cur + 1, inner), "rev")]
        body.append(field)
        term.draw(overlay(bg(cols, rows), make_box(title, body, t(lang, "inputHint"), inner), cols, rows))
        k = term.read_key(0.5)
        if k is None:
            continue
        if k == "enter":
            return "".join(text)
        if k in ("esc", "ctrl-c"):
            return None
        if selected:
            selected = False
            if len(k) == 1 and k.isprintable():
                text, pos = [], 0
        if k == "backspace":
            if pos > 0:
                del text[pos - 1]
                pos -= 1
        elif k == "delete":
            if pos < len(text):
                del text[pos]
        elif k == "left":
            pos = max(0, pos - 1)
        elif k == "right":
            pos = min(len(text), pos + 1)
        elif k in ("home", "ctrl-a"):
            pos = 0
        elif k == "end":
            pos = len(text)
        elif k == "ctrl-u":
            text, pos = [], 0
        elif len(k) == 1 and k.isprintable():
            text.insert(pos, k)
            pos += 1


def pager(term, title, text, lang):
    """Full-screen, scrollable text (e.g. a SKILL.md)."""
    top = 0
    while True:
        cols, rows = term.size()
        w = cols - 1
        body = wrap(text, w - 2)
        h = rows - 2
        top = max(0, min(top, max(0, len(body) - h)))
        lines = [[(fit(f" {title}", w), "title")]]
        lines += [[(" " + l, "")] for l in body[top: top + h]]
        while len(lines) < rows - 1:
            lines.append([])
        pos = f" {min(len(body), top + h)}/{len(body)} "
        lines.append([(fit(" " + t(lang, "pagerHint"), w - width(pos)), "dim"), (pos, "dim")])
        term.draw(lines)
        k = term.read_key(0.5)
        if k in ("up", "k"):
            top -= 1
        elif k in ("down", "j", "enter"):
            top += 1
        elif k in ("pgup", "b"):
            top -= h
        elif k in ("pgdn", " "):
            top += h
        elif k in ("home", "g"):
            top = 0
        elif k in ("end", "G"):
            top = len(body)
        elif k in ("q", "esc", "ctrl-c"):
            return


def busy(term, bg, text, fn):
    """Runs fn() in a thread while showing a spinner; returns its result
    (or re-raises its exception). Keys pressed meanwhile are dropped."""
    result = {}

    def run():
        try:
            result["value"] = fn()
        except BaseException as e:  # noqa: BLE001 -- re-raised below
            result["error"] = e

    th = threading.Thread(target=run, daemon=True)
    th.start()
    i = 0
    while th.is_alive():
        cols, rows = term.size()
        inner = _box_width(cols, max(30, min(80, max(width(l) for l in text.split("\n")) + 4)))
        body = [[(SPINNER[i % len(SPINNER)] + " ", "accent")] + [(fit(text.split("\n")[0], inner - 2), "")]]
        body += _text_rows("\n".join(text.split("\n")[1:]), inner, "dim") if "\n" in text else []
        term.draw(overlay(bg(cols, rows), make_box("", body, "", inner), cols, rows))
        th.join(0.1)
        while term.read_key(0) is not None:
            pass
        i += 1
    if "error" in result:
        raise result["error"]
    return result.get("value")


def pause(lang):
    """After a suspended() run: wait for Enter on the normal terminal."""
    try:
        input(t(lang, "pressEnter"))
    except (EOFError, KeyboardInterrupt):
        pass

