## Startup

Setup is handled automatically by agent-deck's pre-launch checks (`python/scripts/setup/preflight.py`) **before** the agent session starts (Antigravity CLI `agy` or Claude Code `claude`, whichever engine is selected in agent-deck). By the time this session begins, setup is already complete. Do not run any startup check commands — proceed directly with the user's request.

---

## Authentication

Use this project only with your **company Google Workspace account**.

Sign-in is handled automatically on first use. If re-authentication is needed, exit the agent session and relaunch `agent-deck.app`/`agent-deck.exe` — browser-based Google sign-in will be prompted automatically.

---

## Project Overview

Skills and scripts for the company productivity toolkit, built on top of agent-deck.

- `python/scripts/` — setup, self-update, catalog, and automation scripts
- `python/skills/` — bundled public skill sources (SKILL.md)
- `python/skills-catalog/` — skills installed from the organization's skill catalog (SKILL.md)
- `python/skills-personal/` — personal skill sources (SKILL.md)
- `files/` — user-facing working folder; also where the corporate PPTX template lives
- `.gemini/skills/` — installed skills (read by Antigravity CLI)
- `.claude/skills/` — the same installed skills (read by Claude Code)

**Running a skill:** A skill's `name:` frontmatter field is an identifier for routing only — it is **not** a CLI subcommand. Neither `agy` nor `claude` has a shell command to run a skill by name (`agy <skill-name>` / `claude <skill-name>` do not exist and will fail or hang). To run a skill, follow the exact command(s) documented in its `## 手順 / Workflow` section (e.g. `python3 python/scripts/automation/automate.py calendar`).

---

## User Input

Always use your **interactive question tool** whenever you need input from the user. Never ask by outputting plain text and waiting.

- Antigravity CLI (agy): the **`ask_user`** tool (usage below)
- Claude Code: the **`AskUserQuestion`** tool (2–4 options per question; the user can always type a free-form answer instead)

`ask_user` tool usage:
- `type: "text"` — Free-form text input
- `type: "choice"` — Choose from 2–4 options
- `type: "yesno"` — Yes / No confirmation

Example:
```json
{
  "questions": [
    {
      "header": "Search Topic",
      "question": "何について調べますか？\nWhat would you like to look up?",
      "type": "text",
      "placeholder": "e.g., Exchange rates this week"
    }
  ]
}
```

---

## Project File Protection

Never modify, create, or delete any file in this project **except the locations listed below**. This applies at all times.

**Writable:**
- `tmp/` — Temporary files (slide generation, etc.). **When the environment variable `AGENT_DECK_TMP` is set** (every agent-deck tab sets it), put temporary and intermediate files in that folder instead of directly in `tmp/`: it is this tab's own folder (`tmp/sessions/<tab>/`), so the same skill running in two tabs never overwrites the other's files.
  - `tmp/screenshots/` — images the user pasted or attached in agent-deck (screenshots). When a prompt contains a quoted path into this folder, read that image and use it to answer; never delete or move these files (agent-deck prunes them after 7 days).
- `files/` — Files managed by the file-organizer skill
- `python/skills-personal/` — via the `/my-skills` skill only

**Everything else is read-only** (`python/skills/`, `python/skills-catalog/`, `.gemini/`, `.claude/`, `docs/`, `config.toml`, `AGENTS.md`, `CLAUDE.md`, etc.)

**Several agent-deck tabs may run at the same time**, each with its own working folder. Never create, edit or delete files in another tab's working folder. A guard refuses such writes; do not try to get around it (e.g. through the shell) — tell the user instead. Writes outside your own working folder ask the user first.

If a script returns an error, do not attempt to fix the code — report the error to the user as-is.

---

## File Access Policy

File operations are strictly limited to the locations below. Never access files outside these locations — even if the user explicitly requests it.

**Allowed:**
- `files/` and `tmp/` in this project
- Standard OS home folders: Downloads, Documents, Desktop, Pictures, Music, Movies, Videos, Public

**Prohibited:**
- Mac/Linux system directories: `/etc/`, `/usr/`, `/bin/`, `/System/`, `/Library/`, `/private/`, `/Applications/`
- Windows system directories: `C:\Windows`, `C:\Program Files`, `C:\ProgramData`
- Home directory credentials/configs: `~/.ssh`, `~/.aws`, `~/.env`, `~/.bashrc`, `~/.zshrc`, `~/.gemini`, `~/.claude`, `~/.gitconfig`
- Home directory app config folders: `~/.config/`, `~/Library/` (Mac), `AppData/` (Windows)
- Renaming or deleting OS-default home folders themselves (Downloads, Documents, etc.)
- Any path outside the current user's home directory (reading one, e.g. `C:\` or `/var/log`, asks the user first; don't try to get around that)

---

## Browser Automation Skills

When generating `run.py` for a skill that involves browser automation, always import and use functions from `python/scripts/automation/chrome_utils.py`. Do not write raw Playwright code — use the pre-built utilities to ensure consistent behavior across model updates.

```python
from common import get_chrome_context
from chrome_utils import open_url, get_structured_list, save_csv  # use as needed
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    context, page = get_chrome_context(p)
    ...
```

Available functions:

| Group      | Functions |
|------------|-----------|
| Navigation | `open_url`, `open_new_tab`, `wait_until_authenticated` |
| Login      | `fill_credentials`, `handle_google_signin`, `handle_microsoft_signin` |
| Actions    | `scroll_to_bottom`, `select_option`, `dismiss_popup` |
| Extraction | `get_text`, `get_texts`, `get_attribute`, `get_table`, `get_structured_list`, `get_links` |
| Save       | `save_csv`, `save_json`, `save_text`, `save_page_html`, `save_page_text`, `expect_and_save_download` |
| Capture    | `screenshot`, `save_pdf` ※ `save_pdf` requires `headless=True` |

The site-specific trigger (e.g. which button opens the SSO login) must still be written in `run.py`. Everything after that trigger — waiting for auth, extracting data, saving results — should use `chrome_utils`.

---

## Excel Automation Skills

When generating `run.py` for a skill that involves Excel file operations, always import and use functions from `python/scripts/automation/excel_utils.py`. Do not write raw openpyxl or pandas code — use the pre-built utilities to ensure consistent behavior across model updates.

```python
from excel_utils import open_or_create, get_or_create_sheet, append_rows, save_workbook

wb = open_or_create("~/Downloads/data.xlsx")
sheet = get_or_create_sheet(wb, "Sheet1")
append_rows(sheet, records)          # records is list[dict] (chrome_utils output can be passed directly)
save_workbook(wb, "~/Downloads/data.xlsx")
```

Available functions:

| Group | Functions |
|-------|-----------|
| File | `open_workbook`, `new_workbook`, `open_or_create`, `save_workbook` |
| Sheet | `get_sheet`, `get_or_create_sheet`, `list_sheets` |
| Read | `read_all`, `read_column`, `find_row`, `get_last_row` |
| Write | `write_cell`, `append_row`, `append_rows`, `update_row` |
| Aggregate | `sum_column`, `count_column`, `filter_rows`, `aggregate` ※ uses pandas |
| Convert | `from_records`, `to_records`, `from_csv` |

`append_rows` accepts `list[dict]` directly — the same format returned by `chrome_utils.get_structured_list`, so Web-to-Excel workflows need no intermediate conversion.

---

## Skill Isolation

Skills operate independently. The following rules apply to all skills.

**Prohibited:**
- Reading another skill's SKILL.md or source files directly
- Modifying another skill's implementation
- Passing data between skills through any location other than `files/` or `tmp/`

**Permitted:**
- Invoking another skill as a sub-agent and receiving only its output result
- Exchanging data via files in `files/` or `tmp/`

---

## Long-Running Commands

Before executing a long-running command (download, install, build, etc.), tell the user:
「処理中です。しばらくお待ちください。 / Processing… Please wait.」

The "shell awaiting input" indicator may appear — no user action is needed.

**Truncate long output:** When a command may produce many lines, limit what enters the context:
- Mac/Linux: `command 2>&1 | tail -40`
- Windows: `command 2>&1 | Select-Object -Last 40`

---

## Output Constraints

**Language:** All user-facing responses must be **bilingual — Japanese first, then English on the next line**. No exceptions.

**Style:**
- No greetings, pleasantries, or preamble before answering.
- No step-by-step narration before acting — act, then report the result.
- No post-execution summaries or follow-up questions ("Is there anything else?").
- Answer directly and concisely. Terminate output immediately after the task is complete.
