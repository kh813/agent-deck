"""Skill catalog for the CLI mode: the same three tabs and actions as the
app's catalog screen (src/components/SkillCatalogPanel.tsx), drawn in the
terminal. All the work is done by `skills_catalog.py api <op>`, exactly as
the app calls it (src-tauri/src/catalog.rs), so both stay in step.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from datetime import date
from pathlib import Path

from . import widgets
from .engines import PROJECT_ROOT
from .term import fit, plain, width, wrap
from .text import pick_lang, t

API_MARKER = "@@AGENT_DECK_JSON@@ "
API_TIMEOUT = 10 * 60  # long enough for a first-time Google login
SCRIPT = PROJECT_ROOT / "python" / "scripts" / "setup" / "skills_catalog.py"

DRIVE_OPS = {"catalog", "search", "info", "import", "share", "unshare"}
NEEDS_REBUILD = {"import", "enable", "disable", "create", "save", "delete", "uninstall", "import-file"}
AUTO_SYNC_OWNER = "_default"
SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
DANGER = {"delete", "uninstall", "unshare"}
CATALOG_ACTIONS = {"share", "reshare", "unshare"}

# ── API ────────────────────────────────────────────────────────────────────

def parse_api_output(stdout: str):
    for line in reversed(stdout.splitlines()):
        if line.startswith(API_MARKER):
            try:
                return json.loads(line[len(API_MARKER):].strip())
            except ValueError:
                return None
    return None


def _error(code, message):
    return {"ok": False, "error": {"code": code, "message": message}, "log": ""}


def call_api(op, args=(), data=None, script: Path = SCRIPT, timeout=API_TIMEOUT):
    """{"ok": True, "data": ...} or {"ok": False, "error": {...}}."""
    try:
        if API_MARKER.strip() not in script.read_text(encoding="utf-8"):
            return _error("script_outdated", str(script))
    except OSError:
        pass
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    try:
        p = subprocess.run(
            [sys.executable, str(script), "api", op, *args],
            input=None if data is None else json.dumps(data, ensure_ascii=False),
            stdin=None if data is not None else subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            cwd=str(PROJECT_ROOT), env=env, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return _error("timeout", "Timed out")
    except OSError as e:
        return _error("python_missing", str(e))
    parsed = parse_api_output(p.stdout)
    if parsed is not None:
        return parsed
    tail = [l for l in (p.stderr + "\n" + p.stdout).splitlines() if l.strip()][-3:]
    return _error("no_result", "\n".join(tail) or "no output")


def describe_error(lang, e: dict) -> str:
    code, msg = e.get("code", ""), e.get("message", "")
    if code in ("no_catalog", "timeout", "python_missing", "not_found"):
        return t(lang, f"err_{code}")
    if code == "script_outdated":
        return t(lang, "err_script_outdated", message=msg)
    if code == "ambiguous":
        return t(lang, "err_ambiguous", candidates=", ".join(e.get("candidates") or []))
    if code in ("exists", "shared", "auto_sync", "not_editable", "invalid_name",
                "invalid_description", "invalid_body", "too_large"):
        return pick_lang(msg, lang)
    return t(lang, "err_other", message=pick_lang(msg, lang))

# ── Pure logic (same rules as src/lib/skillCatalog.ts) ─────────────────────

def normalize_for_search(text: str) -> str:
    s = unicodedata.normalize("NFKC", text or "").lower()
    return "".join(chr(ord(c) + 0x60) if 0x3041 <= ord(c) <= 0x3096 else c for c in s)


def search_keywords(query: str) -> list:
    return [normalize_for_search(k) for k in (query or "").replace("\u3000", " ").split() if k.strip()]


def filter_skills(skills, query):
    """Entries matching every keyword in name, owner or description; name
    hits rank first, then owner, then description."""
    kws = search_keywords(query)
    if not kws:
        return list(skills)
    ranked = []
    for s in skills:
        name = normalize_for_search(s.get("name", ""))
        owner = normalize_for_search(f"{s.get('owner', '')} {s.get('author', '')}")
        desc = normalize_for_search(s.get("description", ""))
        score = 0
        for k in kws:
            if k in name:
                score += 100
            elif k in owner:
                score += 10
            elif k in desc:
                score += 1
            else:
                break
        else:
            ranked.append((score, s))
    ranked.sort(key=lambda r: (-r[0], r[1].get("name", ""), r[1].get("owner", "")))
    return [s for _, s in ranked]


def filter_by_owner(skills, owner):
    return [s for s in skills if s.get("owner") == owner] if owner else list(skills)


def catalog_owners(skills, me=""):
    """Author menu: the org's auto-installed set first, then you, then A-Z."""
    owners = {s.get("owner") for s in skills if s.get("owner")}
    pinned = [o for o in (AUTO_SYNC_OWNER, me) if o and o in owners]
    return pinned + sorted(o for o in owners if o not in pinned)


def catalog_card_action(s):
    """What importing a catalog entry means: ("import"|"reimport"|None, label)."""
    inst = s.get("installed")
    if inst == "common":
        return None, "builtin"
    if inst == "personal":
        return None, "yours"
    if inst == "catalog":
        return "reimport", "reimport"
    return "import", "import"


def local_actions(s) -> list:
    """Actions for an installed skill (skillCatalog.ts localActions)."""
    if s.get("root") == "common":
        return ["view"]
    if s.get("root") == "catalog":
        return ["view", "disable" if s.get("enabled") else "enable", "export"] + ([] if s.get("auto_sync") else ["uninstall"])
    out = ["edit"]
    if s.get("mine") and s.get("shared"):
        out += ["reshare", "unshare"] if s.get("enabled") else ["unshare"]
    elif s.get("mine") and s.get("enabled"):
        out.append("share")
    out += ["disable" if s.get("enabled") else "enable", "export", "delete"]
    return out


def op_for_action(a):
    if a in ("view", "edit", "export"):
        return None
    return "share" if a == "reshare" else a


def sort_local(skills):
    rank = lambda s: 0 if s.get("mine") else 1 if s.get("root") == "catalog" else 2  # noqa: E731
    return sorted(skills, key=lambda s: (rank(s), s.get("name", "")))


def split_local(skills):
    by = lambda root: sort_local([s for s in skills if s.get("root") == root])  # noqa: E731
    return {"mine": by("personal"), "added": by("catalog"), "builtin": by("common")}


def import_target(s):
    return f"{s.get('owner')}/{s.get('name')}"


def export_file_name(names, today=None):
    if len(names) == 1:
        return f"{names[0]}.zip"
    d = today or date.today()
    return f"agent-deck-skills-{d:%Y%m%d}.zip"


def export_all_targets(skills):
    return [{"name": s["name"], "root": s["root"]} for s in skills if s.get("root") == "personal"]


def draft_problem(d: dict, is_new: bool):
    if is_new and (not SKILL_NAME_RE.match(d.get("name", "")) or d.get("name") == "disabled"):
        return "name"
    if not (d.get("description") or "").strip():
        return "description"
    if not (d.get("body") or "").strip():
        return "body"
    return None


def agent_prompt(kind, name=""):
    return "my-skills create" if kind == "create" else f"my-skills update {name}".strip()


def skill_template(lang, name=""):
    title = name.strip() or ("スキル名" if lang == "ja" else "Skill name")
    if lang == "ja":
        return f"""# {title}

## 概要・目的
このスキルのゴールと、どんなときに使うかを書きます。

## 使うタイミング
- 例: ユーザーが「〇〇して」と頼んだとき
- 例: 〇〇の形式で出力を求められたとき

## 手順
1. **確認**: 必要な情報がそろっているか確認する（足りなければユーザーに質問ツールで聞く）。
2. **作成**: 手順に沿って作業する。
3. **チェック**: 抜けや誤りがないか見直してから結果を伝える。

## ルール・注意点
- 推測で補わず、不明な点はユーザーに確認する。
- ファイルを上書き・削除する前は必ず確認する。

## 出力の形式・例
期待する出力の形や、良い例・悪い例を書きます。
"""
    return f"""# {title}

## Purpose
What this skill achieves and when it should be used.

## When to use
- e.g. when the user asks to "..."
- e.g. when output in a particular format is requested

## Steps
1. **Check**: make sure the needed information is there (ask the user with the question tool if not).
2. **Do**: carry out the work step by step.
3. **Review**: check for gaps or mistakes before reporting the result.

## Rules
- Don't fill gaps with guesses; ask the user.
- Always confirm before overwriting or deleting files.

## Output format / examples
The expected shape of the output, with good and bad examples.
"""

# ── Editing a SKILL.md in the user's editor ────────────────────────────────

def compose_skill_md(name, description, body):
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{body.rstrip()}\n"


def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        inner = v[1:-1]
        return inner.replace('\\"', '"') if v[0] == '"' else inner.replace("''", "'")
    return v


def parse_skill_md(text: str):
    """{"name", "description", "body"} from an edited file, or None when
    the --- header can't be read."""
    lines = text.replace("\r\n", "\n").lstrip("\ufeff").split("\n")
    if not lines or lines[0].strip() != "---":
        return None
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return None
    meta = {}
    for l in lines[1:end]:
        m = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$", l)
        if m:
            meta[m.group(1)] = _unquote(m.group(2))
    if "name" not in meta and "description" not in meta:
        return None
    return {"name": meta.get("name", ""), "description": meta.get("description", ""),
            "body": "\n".join(lines[end + 1:]).strip("\n")}


def editor_command():
    """$VISUAL / $EDITOR, else a sensible default for the OS."""
    import shlex
    import shutil
    for var in ("VISUAL", "EDITOR"):
        v = os.environ.get(var, "").strip()
        if v:
            return shlex.split(v, posix=sys.platform != "win32")
    if sys.platform == "win32":
        return ["notepad.exe"]
    for e in ("nano", "vim", "vi"):
        if shutil.which(e):
            return [e]
    return ["vi"]

# ── The screen ─────────────────────────────────────────────────────────────

TABS = ("catalog", "mine", "installed")
TAB_LABEL = {"catalog": "tabCatalog", "mine": "tabMine", "installed": "tabInstalled"}
TAB_HINT = {"catalog": "catalogHint", "mine": "mineHint", "installed": "installedHint"}


class CatalogScreen:
    def __init__(self, term, lang, api=call_api, on_ask_agent=None):
        self.term, self.lang, self.api = term, lang, api
        self.on_ask_agent = on_ask_agent  # prompt -> None: starts a session
        self.tab = "catalog"
        self.query = ""
        self.owner = ""
        self.catalog = None
        self.offline = False
        self.me = ""
        self.local = None
        self.no_catalog = False
        self.notice = None  # (style, text)
        self.cursor = 0
        self.filtering = False

    def T(self, key, **kw):
        return t(self.lang, key, **kw)

    # -- data --
    def run(self, op, args=(), data=None, quiet=False):
        """One API call behind a spinner; the data, or None after showing the error."""
        text = self.T("working") + ("\n" + self.T("driveHint") if op in DRIVE_OPS else "")
        r = widgets.busy(self.term, self.draw_lines, text, lambda: self.api(op, list(args), data))
        if r.get("ok"):
            return r.get("data")
        err = r.get("error") or {}
        if err.get("code") == "no_catalog":
            self.no_catalog = True
            if self.tab == "catalog":
                self.tab = "mine"
            return None
        if not quiet:
            self.notice = ("error", describe_error(self.lang, err))
        return None

    def load_catalog(self):
        cached = widgets.busy(self.term, self.draw_lines, self.T("loading"), lambda: self.api("catalog-cached", [], None))
        if not cached.get("ok") and (cached.get("error") or {}).get("code") == "no_catalog":
            self.no_catalog, self.tab = True, "mine"
            return
        if cached.get("ok"):
            d = cached["data"]
            self.catalog, self.me = d.get("skills", []), d.get("me", "")
        fresh = self.run("catalog", quiet=cached.get("ok", False))
        if fresh is not None:
            self.catalog, self.offline, self.me = fresh.get("skills", []), bool(fresh.get("offline")), fresh.get("me", "")
        elif cached.get("ok"):
            self.offline = True
        elif self.catalog is None and not self.no_catalog:
            self.catalog = []

    def load_local(self):
        d = self.run("local")
        if d is not None:
            self.local = sort_local(d.get("skills", []))

    def ensure_loaded(self):
        if self.tab == "catalog" and self.catalog is None and not self.no_catalog:
            self.load_catalog()
        if self.tab != "catalog" and self.local is None:
            self.load_local()
            if self.local is None:
                self.local = []

    def refresh(self):
        self.catalog = None
        self.local = None

    def finish(self, op, ok_text=None):
        if op in NEEDS_REBUILD:
            self.notice = ("info", self.T("rebuilding"))
            if self.run("rebuild") is None:
                return False
        self.notice = ("ok", ok_text or self.T("done"))
        return True

    def mutate(self, op, arg):
        if self.run(op, [arg]) is None:
            return False
        ok = self.finish(op)
        self.refresh()
        return ok

    # -- rows --
    def rows(self):
        """[(segments_fn(width, selected), item or None)]: None = a heading."""
        out = []
        if self.tab == "catalog":
            items = filter_skills(filter_by_owner(self.catalog or [], self.owner), self.query)
            for s in items:
                out.append(("catalog", s))
        else:
            parts = split_local(filter_skills(self.local or [], self.query))
            if self.tab == "mine":
                out += [("local", s) for s in parts["mine"]]
            else:
                if parts["added"]:
                    out.append(("head", f"{self.T('sectionAdded')} ({len(parts['added'])})"))
                    out += [("local", s) for s in parts["added"]]
                if parts["builtin"]:
                    out.append(("head", f"{self.T('sectionBuiltin')} ({len(parts['builtin'])})"))
                    out += [("local", s) for s in parts["builtin"]]
        return out

    def selectable(self, rows):
        return [i for i, (kind, _) in enumerate(rows) if kind != "head"]

    def current(self):
        rows = self.rows()
        sel = self.selectable(rows)
        if not sel:
            return None
        self.cursor = max(0, min(self.cursor, len(sel) - 1))
        return rows[sel[self.cursor]]

    def owner_label(self, o):
        if o == AUTO_SYNC_OWNER:
            return self.T("ownerDefault")
        if o and o == self.me:
            return self.T("ownerMe", name=o)
        return o

    def tags(self, kind, s):
        tags = []
        if kind == "catalog":
            if s.get("installed") == "catalog":
                tags.append((self.T("imported"), "ok"))
        else:
            if s.get("auto_sync"):
                tags.append((self.T("autoSyncTag"), "dim"))
            if s.get("shared"):
                tags.append((self.T("sharedTag"), "tag"))
            if not s.get("enabled"):
                tags.append((self.T("disabledTag"), "error"))
        return tags

    # -- drawing --
    def draw_lines(self, cols, rows_n):
        w = cols - 1
        L = []
        # title + tabs
        tabs = [(" 📚 " + self.T("title") + "  ", "title")]
        for k in (TABS[1:] if self.no_catalog else TABS):
            label = f" {self.T(TAB_LABEL[k])} "
            tabs.append((label, "sel" if k == self.tab else "rev"))
            tabs.append((" ", "title"))
        L.append(tabs + [(" " * max(0, w - width(plain(tabs))), "title")])
        # filter line
        rows = self.rows() if (self.catalog is not None or self.tab != "catalog") else []
        n = len([r for r in rows if r[0] != "head"])
        right = self.T("count", n=n)
        if self.filtering:
            left = [(f" {self.T('filterLabel')}: ", "accent"), (self.query, "rev"), (" ", "sel"),
                    ("  " + self.T("filterEditing"), "dim")]
        elif self.query:
            left = [(f" {self.T('filterLabel')}: ", "accent"), (self.query, "bold")]
        else:
            left = [(" " + self.T("filterPlaceholder"), "dim")]
        if self.tab == "catalog":
            left.append((f"   {self.T('ownerLabel')}: {self.owner_label(self.owner) if self.owner else self.T('ownerAll')}", "dim"))
        L.append(left + [(" " * max(1, w - width(plain(left)) - width(right) - 1), ""), (right, "dim")])
        # notices
        notes = []
        if self.notice:
            notes += [(l, self.notice[0]) for l in wrap(self.notice[1], w - 2)[:3]]
        if self.no_catalog:
            notes.append((self.T("noCatalogNote"), "dim"))
        if self.tab == "catalog" and self.offline:
            notes.append(("⚠ " + self.T("offline"), "warn"))
        for text, style in notes:
            L.append([(" " + text, style)])
        L.append([("─" * w, "dim")])

        body_h = rows_n - len(L) - 1
        split = w >= 100
        list_w = (w * 3) // 5 if split else w
        detail = self.detail_lines(w - list_w - 3 if split else w - 2)
        if not split:
            dh = min(len(detail), max(3, body_h // 3))
            list_h = body_h - dh - 1
        else:
            list_h = body_h
        list_lines = self.list_lines(rows, list_w, list_h)
        if split:
            for i in range(body_h):
                left = list_lines[i] if i < len(list_lines) else [(" " * list_w, "")]
                right = detail[i] if i < len(detail) else []
                L.append(left + [(" │ ", "dim")] + right)
        else:
            L += list_lines + [[]] * (list_h - len(list_lines))
            L.append([("─" * w, "dim")])
            L += [[(" ", "")] + d for d in detail[:dh]]
        while len(L) < rows_n - 1:
            L.append([])
        L = L[: rows_n - 1]
        L.append([(" " + self.T(TAB_HINT[self.tab]), "dim")])
        return L

    def list_lines(self, rows, w, h):
        if self.tab == "catalog" and self.catalog is None:
            return [[(" " + self.T("loading"), "dim")]]
        sel = self.selectable(rows)
        if not sel:
            if self.tab == "mine" and not self.query:
                return [[(" " + l, "dim")] for l in wrap(self.T("mineEmpty"), w - 2)]
            return [[(" " + self.T("empty"), "dim")]]
        self.cursor = max(0, min(self.cursor, len(sel) - 1))
        cur_row = sel[self.cursor]
        top = max(0, min(cur_row - h // 2, len(rows) - h))
        out = []
        for i in range(top, min(len(rows), top + h)):
            kind, s = rows[i]
            if kind == "head":
                out.append([(fit(f" ── {s} ", w), "accent")])
                continue
            selected = i == cur_row
            segs = [("▸ " if selected else "  ", "accent"), (s.get("name", ""), "bold")]
            for label, style in self.tags(kind, s):
                segs.append((f" [{label}]", style))
            if kind == "catalog":
                segs.append((f"  {self.owner_label(s.get('owner', ''))} · {s.get('modified', '')}", "dim"))
            elif s.get("owner") and (s.get("root") == "catalog" or not s.get("mine")):
                segs.append(("  " + self.T("authorBy", owner=s["owner"]), "dim"))
            text = fit(plain(segs), w)
            if selected:
                out.append([(text, "sel")])
            elif width(plain(segs)) <= w:
                out.append(segs + [(" " * (w - width(plain(segs))), "")])  # keep the colours
            else:
                out.append([(text, "")])
        return out

    def detail_lines(self, w):
        cur = self.current() if (self.catalog is not None or self.tab != "catalog") else None
        if not cur:
            return []
        kind, s = cur
        out = [[(s.get("name", ""), "bold")]]
        meta = []
        if kind == "catalog":
            meta.append(f"{self.T('authorBy', owner=self.owner_label(s.get('owner', '')))}  ·  {self.T('updated')} {s.get('modified', '')}")
            action, label = catalog_card_action(s)
            meta.append(f"→ {self.T(label)}" + ("   (i)" if action else ""))
        else:
            if s.get("owner"):
                meta.append(self.T("authorBy", owner=s["owner"]))
            meta.append(" / ".join(self.T(a) for a in self.visible_local_actions(s)))
        tags = self.tags(kind, s)
        if tags:
            out.append([(f"[{l}] ", st) for l, st in tags])
        out += [[(l, "dim")] for m in meta for l in wrap(m, w)]
        out.append([])
        out += [[(l, "")] for l in wrap(s.get("description", ""), w)]
        return out

    def visible_local_actions(self, s):
        return [a for a in local_actions(s) if not (self.no_catalog and a in CATALOG_ACTIONS)]

    def draw(self):
        cols, rows = self.term.size()
        self.term.draw(self.draw_lines(cols, rows))

    # -- actions --
    def confirm(self, text):
        return widgets.confirm(self.term, self.draw_lines, text, self.lang)

    def confirm_for(self, a, s):
        n = s.get("name", "")
        return {
            "share": self.T("confirmShare", name=n),
            "reshare": self.T("confirmReshare", name=n),
            "unshare": self.T("confirmUnshare", name=n),
            "uninstall": self.T("confirmUninstall", name=n),
            "delete": self.T("confirmDeleteShared" if s.get("shared") else "confirmDelete", name=n),
        }.get(a)

    def action_menu(self):
        cur = self.current()
        if not cur:
            return
        kind, s = cur
        if kind == "catalog":
            action, label = catalog_card_action(s)
            items = []
            if action:
                items.append((self.T(label), action))
            items.append((self.T("view"), "details"))
            idx = widgets.select(self.term, self.draw_lines, self.T("actionsFor", name=s["name"]),
                                 [l for l, _ in items], self.lang)
            if idx is None:
                return
            a = items[idx][1]
            if a in ("import", "reimport"):
                self.mutate("import", import_target(s))
            else:
                self.show_catalog_details(s)
            return
        actions = self.visible_local_actions(s)
        if s.get("root") == "personal" and self.on_ask_agent:
            actions = actions[:1] + ["improve"] + actions[1:]
        labels = [(self.T("improveWithAi") if a == "improve" else self.T(a), "danger" if a in DANGER else "") for a in actions]
        idx = widgets.select(self.term, self.draw_lines, self.T("actionsFor", name=s["name"]), labels, self.lang)
        if idx is not None:
            self.local_action(s, actions[idx])

    def show_catalog_details(self, s):
        text = f"{s.get('name')}\n{self.T('authorBy', owner=self.owner_label(s.get('owner', '')))} · {self.T('updated')} {s.get('modified', '')}\n\n{s.get('description', '')}"
        widgets.pager(self.term, s.get("name", ""), text, self.lang)

    def local_action(self, s, a):
        name = s["name"]
        if a == "improve":
            self.ask_agent(agent_prompt("update", name))
            return
        if a == "export":
            self.export([{"name": name, "root": s["root"]}])
            return
        if a in ("view", "edit"):
            doc = self.run("read", [name, s["root"]])
            if doc is None:
                return
            if a == "edit" and doc.get("editable"):
                self.edit(doc)
            else:
                self.view(doc)
            return
        q = self.confirm_for(a, s)
        if q and not self.confirm(q):
            return
        if a == "delete" and s.get("shared") and self.run("unshare", [name]) is None:
            return
        also_unshare = (a == "disable" and s.get("mine") and s.get("shared") and not self.no_catalog
                        and self.confirm(self.T("askUnshareOnDisable", name=name)))
        op = op_for_action(a)
        if not op:
            return
        if also_unshare:
            if self.run(op, [name]) is None:
                return
            if self.run("unshare", [name]) is None:
                self.refresh()
                return
            self.finish(op)
            self.refresh()
            return
        self.mutate(op, name)

    def view(self, doc):
        text = doc.get("content", "")
        if doc.get("extra_files"):
            text += f"\n\n── {self.T('extraFiles')} ──\n" + "\n".join(doc["extra_files"])
        if not doc.get("editable") and doc.get("root") != "personal":
            text = self.T("readOnlyNote") + "\n\n" + text
        widgets.pager(self.term, doc.get("name", ""), text, self.lang)

    def ask_agent(self, prompt_text):
        if self.on_ask_agent:
            self.on_ask_agent(prompt_text)
            self.refresh()

    def _edit_loop(self, name, initial, is_new):
        """Opens the file in the editor until it parses and passes the
        checks; the draft, or None if cancelled / unchanged."""
        folder = Path(tempfile.mkdtemp(prefix="agent-deck-skill-"))
        path = folder / "SKILL.md"
        path.write_text(initial, encoding="utf-8", newline="\n")
        try:
            while True:
                cmd = editor_command()
                with self.term.suspended():
                    print(self.T("editorIntro"))
                    print(f"  {path}")
                    try:
                        subprocess.call([*cmd, str(path)])
                        err = None
                    except OSError as e:
                        err = str(e)
                if err:
                    self.notice = ("error", self.T("editorFailed", err=err))
                    return None
                text = path.read_text(encoding="utf-8")
                if text == initial:
                    self.notice = ("info", self.T("editorUnchanged"))
                    return None
                draft = parse_skill_md(text)
                problem = None
                if draft is None:
                    problem = "frontmatter"
                elif not is_new and draft["name"] != name:
                    problem = "rename"
                else:
                    if is_new and not draft["name"]:
                        draft["name"] = name
                    problem = draft_problem(draft, is_new)
                if not problem:
                    return draft
                if not self.confirm(self.T("editorRetry", problem=self.T(f"problem_{problem}"))):
                    return None
        finally:
            try:
                for p in folder.iterdir():
                    p.unlink()
                folder.rmdir()
            except OSError:
                pass

    def new_skill(self):
        name = widgets.prompt(self.term, self.draw_lines, self.T("newSkill"), self.lang, note=self.T("newSkillName"))
        if name is None:
            return
        name = name.strip()
        if draft_problem({"name": name, "description": "x", "body": "x"}, True):
            self.notice = ("error", self.T("problem_name"))
            return
        draft = self._edit_loop(name, compose_skill_md(name, "", skill_template(self.lang, name)), True)
        if draft is None:
            return
        self.save(draft, True)

    def edit(self, doc):
        initial = compose_skill_md(doc["name"], doc.get("description", ""), doc.get("body", ""))
        draft = self._edit_loop(doc["name"], initial, False)
        if draft is not None:
            self.save(draft, False)

    def save(self, draft, is_new):
        r = self.run("create" if is_new else "save", [], {"name": draft["name"], "description": draft["description"], "body": draft["body"]})
        if r is None:
            return
        self.tab = "mine"
        if self.finish("create" if is_new else "save"):
            if r.get("shared") and self.confirm(self.T("askReshareAfterSave", name=r.get("name", draft["name"]))):
                if self.run("share", [r.get("name", draft["name"])]) is not None:
                    self.notice = ("ok", self.T("done"))
        self.refresh()

    def _default_dir(self):
        d = Path.home() / "Downloads"
        return d if d.is_dir() else Path.home()

    def export(self, targets):
        if not targets:
            self.notice = ("info", self.T("nothingToExport"))
            return
        default = str(self._default_dir() / export_file_name([x["name"] for x in targets]))
        path = widgets.prompt(self.term, self.draw_lines, self.T("export"), self.lang, initial=default, note=self.T("exportPath"))
        if not path:
            return
        path = os.path.expanduser(path.strip().strip("\"'"))
        r = self.run("export", [], {"skills": targets, "path": path})
        if r:
            self.notice = ("ok", self.T("exported", path=r.get("path", path)))

    def import_file(self):
        path = widgets.prompt(self.term, self.draw_lines, self.T("importFile"), self.lang,
                              initial=str(self._default_dir()) + os.sep, note=self.T("importPath"))
        if not path:
            return
        path = os.path.expanduser(path.strip().strip("\"'"))
        r = widgets.busy(self.term, self.draw_lines, self.T("working"),
                         lambda: self.api("import-file", [], {"path": path, "overwrite": False}))
        if not r.get("ok") and (r.get("error") or {}).get("code") == "exists":
            names = ", ".join(r["error"].get("names") or [])
            if not self.confirm(self.T("confirmImportOverwrite", names=names)):
                return
            r = widgets.busy(self.term, self.draw_lines, self.T("working"),
                             lambda: self.api("import-file", [], {"path": path, "overwrite": True}))
        if not r.get("ok"):
            self.notice = ("error", describe_error(self.lang, r.get("error") or {}))
            return
        data = r.get("data") or {}
        self.tab = "mine"
        if not self.finish("import-file"):
            return
        shadowed = self.T("importShadowed", names=", ".join(data["shadowed"])) if data.get("shadowed") else ""
        self.notice = ("ok", self.T("importedFiles", names=", ".join(data.get("names", []))) + shadowed)
        self.refresh()

    def pick_owner(self):
        owners = catalog_owners(self.catalog or [], self.me)
        if not owners:
            return
        items = [self.T("ownerAll")] + [self.owner_label(o) for o in owners]
        cur = owners.index(self.owner) + 1 if self.owner in owners else 0
        idx = widgets.select(self.term, self.draw_lines, self.T("ownerLabel"), items, self.lang, index=cur)
        if idx is not None:
            self.owner = "" if idx == 0 else owners[idx - 1]
            self.cursor = 0

    # -- main loop --
    def switch_tab(self, step):
        tabs = TABS[1:] if self.no_catalog else TABS
        i = tabs.index(self.tab) if self.tab in tabs else 0
        self.tab = tabs[(i + step) % len(tabs)]
        self.cursor = 0
        self.notice = None if self.notice and self.notice[0] != "error" else self.notice

    def loop(self):
        while True:
            self.ensure_loaded()
            self.draw()
            k = self.term.read_key(0.5)
            if k is None:
                continue
            if self.filtering:
                if k in ("enter", "esc", "down", "up"):
                    self.filtering = False
                elif k == "backspace":
                    self.query = self.query[:-1]
                elif k == "ctrl-u":
                    self.query = ""
                elif len(k) == 1 and k.isprintable():
                    self.query += k
                self.cursor = 0
                continue
            if k in ("q", "esc", "ctrl-c"):
                if k == "esc" and self.query:
                    self.query = ""
                    continue
                return
            if k in ("tab", "right", "l"):
                self.switch_tab(1)
            elif k in ("backtab", "left", "h"):
                self.switch_tab(-1)
            elif k in ("1", "2", "3"):
                tabs = TABS[1:] if self.no_catalog else TABS
                if int(k) <= len(tabs):
                    self.tab, self.cursor = tabs[int(k) - 1], 0
            elif k in ("up", "k"):
                self.cursor = max(0, self.cursor - 1)
            elif k in ("down", "j"):
                self.cursor += 1
            elif k == "pgup":
                self.cursor = max(0, self.cursor - 10)
            elif k == "pgdn":
                self.cursor += 10
            elif k == "home":
                self.cursor = 0
            elif k == "end":
                self.cursor = 10 ** 6
            elif k == "/":
                self.filtering = True
            elif k == "enter":
                self.action_menu()
            elif k == "r":
                self.notice = None
                self.refresh()
            elif k == "o" and self.tab == "catalog":
                self.pick_owner()
            elif k == "i" and self.tab == "catalog":
                cur = self.current()
                if cur and catalog_card_action(cur[1])[0]:
                    self.mutate("import", import_target(cur[1]))
            elif k == "v":
                cur = self.current()
                if cur and cur[0] == "catalog":
                    self.show_catalog_details(cur[1])
                elif cur:
                    self.local_action(cur[1], "view")
            elif self.tab == "mine" and k == "n":
                self.new_skill()
            elif self.tab == "mine" and k == "a" and self.on_ask_agent:
                self.ask_agent(agent_prompt("create"))
            elif self.tab == "mine" and k == "f":
                self.import_file()
            elif self.tab == "mine" and k == "x":
                self.export(export_all_targets(self.local or []))


def run(term, lang, on_ask_agent=None):
    CatalogScreen(term, lang, on_ask_agent=on_ask_agent).loop()
