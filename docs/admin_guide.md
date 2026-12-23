# agent-deck 管理者ガイド / agent-deck Admin Guide

このドキュメントは、agent-deck の管理・開発・配布に携わる担当者向けの技術リファレンスです。
This document is a technical reference for administrators, developers, and anyone involved in managing, developing, or distributing agent-deck.

> Rewritten to describe the current architecture and kept in sync as it changes.

---

## 0. 全体アーキテクチャ / Overall Architecture

このディレクトリは**単一の作業ディレクトリ**で、二重の役割を持ちます：公開プロジェクト `kh813/agent-deck`（Tauri 製デスクトップアプリ）の Git 管理下の開発環境であり、同時に、組織固有の設定・秘匿情報・管理者向けドキュメントを保持するローカル環境でもあります。両者は同じファイルツリーに同居しますが、`.gitignore` によって完全に分離されています。

This directory serves a **dual role** in a single working tree: it's the Git-tracked development environment for the public `kh813/agent-deck` project (a Tauri desktop app), and at the same time the local home for an organization's own private config, secrets, and admin-facing documentation. Both live in the same file tree, kept fully separate via `.gitignore`.

| 区分 / Category | 公開範囲 / Visibility | 内容 / Contents |
|---|---|---|
| Git 管理下 / Git-tracked | 公開（GitHub） / Public | このリポジトリのソースコード一式。誰でも clone・fork でき、誰でも GitHub Releases から配布 ZIP を直接ダウンロードできる。**`docs/admin_guide.md`・`docs/user_guide.md` も、機密情報を含まない汎用的な技術リファレンス／利用ガイドとしてここに含まれる。** |
| `.gitignore` 対象 / Gitignored | 組織限定 / Org-private | `config.toml`・`client_secret_*.json` など、組織固有の値を含むファイル。個人の PC 上にのみ存在し、GitHub には一切アップロードされない。 |

**新規インストールの配布モデル / Distribution model for new installs:**

```
新規インストール（社員PC）/ New install (employee machine)
        ↓
1. kh813/agent-deck の GitHub Releases から ZIP を直接ダウンロード
   Download the ZIP directly from kh813/agent-deck's GitHub Releases
2. 組織向け config.toml を配置（このディレクトリの gitignore 対象ファイルが原本）
   Drop in an org-specific config.toml (this directory's gitignored copy is the source)
3. agent-deck.app / agent-deck.exe をダブルクリック
   Double-click agent-deck.app / agent-deck.exe
        ↓
agent-deck.sh / python\scripts\setup\preflight.ps1 が実行される
agent-deck.sh / python\scripts\setup\preflight.ps1 runs
        ↓
venv 構築 → skill-catalog sync（config.toml の catalog_folder_id から
組織固有スキルを Drive の _default/ フォルダから自動導入）→ スキルビルド
venv setup → skill-catalog sync (auto-pulls org-specific skills from Drive's
_default/ folder via config.toml's catalog_folder_id) → skills built
        ↓
以後の更新は self_update.py（GitHub Releases ベース）のみ
Ongoing updates are handled solely by self_update.py (GitHub Releases-based)
```

このモデルは、公開リポジトリのコードだけで完結します（実機で実証済み — 詳細は §7）。組織固有の作業（スキル著作、設定・秘匿情報の管理）は、以下の方法でこの単一ディレクトリの中に収まります：

This model is entirely self-contained using only the public repo's own code (verified end-to-end for real — see §7). Org-specific work (skill authoring, config/secret management) fits inside this same single directory via:

1. **組織固有スキルの著作** / **Org-specific skill authoring** — `python/skills-personal/<name>/` で直接著作し、`skill-catalog publish` で Drive の `_default/` に公開する（§2）。専用の別リポジトリは不要。
2. **設定・秘匿情報のバックアップ** / **Config/secret backup** — `config.toml`・`client_secret_*.json`・`docs/` は git 管理外だが、定期的に ZIP 化して組織の Google Drive にアップロードすることでバックアップする（§7c）。

---

## 1. ディレクトリ構成 / Directory Structure

Git 管理下のファイルと、`.gitignore` 対象の組織固有ファイルが同じツリーに同居します。

Git-tracked files and `.gitignore`d org-specific files share the same tree.

```
agent-deck/
├── AGENTS.md                     # 製品のガードレール（agy が直接読む。Claude Code は CLAUDE.md の @AGENTS.md 経由）。リポジトリでは release/AGENTS.release.md（下記）
├── CLAUDE.md                    # ★Claude Code 向け開発ルール（release へのタグ付けは要許可、等。git 除外・個人/組織ローカル）
├── README.md
├── config/
│   └── config.toml.template     # 設定テンプレート（実値は含まない、git 管理）
├── config.toml                  # ★実際の設定（git 除外）— 組織固有の値の原本
│                                 # The actual config (git-excluded) — source of org-specific values
├── client_secret_*.json         # OAuth クライアントシークレット（git 除外）
├── docs/
│   ├── admin_guide.md            # 本ドキュメント。機密情報を含まないため git 管理下（公開）
│   └── user_guide.md             # 利用者向けドキュメント。同じく git 管理下（公開）
│
├── agent-deck.app / agent-deck.exe   # ダブルクリックで起動。プロジェクトルート直下（自己更新で置き換わる）
├── agent-deck.sh                     # Mac: `./agent-deck.sh --cli` で CLI モード。引数なしは起動前処理だけ（アプリが毎回実行する pre_launch_macos）
├── agent-deck.bat                    # Windows: `agent-deck.bat --cli` で CLI モード、`--checks` で起動前処理だけ（PowerShell で python\scripts\setup\preflight.ps1 を実行するだけ）。引数なし（ダブルクリック）は agent-deck.exe を起動
├── agent_config.json                 # Tauri 設定（pre_launch_macos/windows 等）
├── messages/                         # preflight.ps1 が表示する日英メッセージ（§10 参照）
│
├── python/
│   ├── scripts/setup/
│   │   ├── preflight.py           # 起動前処理の本体（Mac/Windows 共通）＋ CLI モード（agent-deck.sh/.bat から呼ばれる）
│   │   ├── preflight.ps1          # Windows: コンソールの UTF-8 化と Python の用意のあと preflight.py へ（アプリの pre_launch_windows）
│   │   ├── setup.py               # 統合エントリポイント（init/config/skills/trust）
│   │   ├── self_update.py         # 自己更新（GitHub Releases ベース）
│   │   └── skills_catalog.py      # スキルカタログ（Drive）管理
│   ├── scripts/automation/        # 共通ユーティリティ（chrome_utils.py 等）
│   ├── scripts/tools/             # upload_release.py・drive_upload.py 等の管理者用ユーティリティ
│   ├── skills/                    # 標準スキルのソース（アプリに同梱・git 管理）
│   ├── skills-catalog/            # ★カタログからインストールしたスキル（sync / download、git 管理外、§2）
│   └── skills-personal/           # ★自作スキル・組織固有スキルの著作場所（git 管理外、§2）
│
├── venv/                        # Python 仮想環境（自動生成）
├── .gemini/skills/               # インストール済みスキル（agy が読み込む）
├── .claude/skills/               # 同じスキルの Claude Code 用コピー（自動生成・git 除外）
├── .claude/agent-deck-settings.json  # Claude Code 用許可ルール（python/config/claude/settings.json から自動生成・git 除外）
└── src-tauri/                    # Tauri（Rust）ソース
```

★印は組織固有・git 除外のファイルです。他は公開リポジトリの一部として GitHub 管理下にあります。

★-marked entries are org-specific and git-excluded. Everything else is part of the public repo, tracked on GitHub.

---

## 2. スキルの仕組み / Skill System

Antigravity CLI (`agy`) は `.gemini/skills/<name>/SKILL.md` からスキルを読み込みます。各スキルは、特定のコマンドをエージェントがどう処理するかを記述した Markdown ファイルで、`/skill-name` のスラッシュコマンドで呼び出せます。

Antigravity CLI (`agy`) loads skills from `.gemini/skills/<name>/SKILL.md`. Each skill is a Markdown file instructing the agent how to handle a specific command, invocable via `/skill-name`.

Claude Code は同じ SKILL.md 形式（`name`/`description` frontmatter）を `.claude/skills/<name>/SKILL.md` と `~/.claude/skills/<name>/SKILL.md` から読み込むため、`install_skills()` は同じ内容をそこにもコピーします。`~/.claude/skills/` はユーザーが自作したスキルと同居することが多いため、agent-deck が過去にインストールしていない（マニフェスト `.installed-skills-manifest` に無い）同名スキルは上書きしません。

Claude Code reads the same SKILL.md format (`name`/`description` frontmatter) from `.claude/skills/<name>/SKILL.md` and `~/.claude/skills/<name>/SKILL.md`, so `install_skills()` copies the same skills there too. Because `~/.claude/skills/` commonly also holds the user's own hand-made skills, a same-named skill that agent-deck never installed (i.e. not in its `.installed-skills-manifest`) is left untouched there.

### ビルドとインストールの流れ / Build & Install Flow

```
python/skills/**/<name>/SKILL.md          (公開 / public, 公開リポジトリ自身が同梱)
python/skills-catalog/**/<name>/SKILL.md  (カタログから / from the catalog: sync + download)
python/skills-personal/**/<name>/SKILL.md (自作 / the user's own)
        ↓  setup.py build_skills()   — 3 ルートをこの順でマージ（同名は先勝ち）/ merges the 3 roots in this order (first wins on a name clash)
        　 （v0.3.3〜 起動ごとの再ビルドは内容が変わったスキルだけを書き換える / since v0.3.3 the per-launch rebuild only rewrites skills whose content changed）
skills/<name>.skill   (ZIPアーカイブ / ZIP archive)
        ↓  setup.py install_skills()  — render_skill_md(): `python3 python/…` → 絶対パス、`{{PROJECT_ROOT}}` 展開
.gemini/skills/<name>/SKILL.md   ← agy はここから読み込む / agy reads from here
.claude/skills/<name>/SKILL.md   ← Claude Code はここから読み込む / Claude Code reads from here
  (+ ~/.gemini/skills/, ~/.claude/skills/ — 作業フォルダがプロジェクト外でも見つかるように / so they're found from any working folder)
```

スキルの置き場所は 3 つです。/ Skills live in three roots:

| ルート / Root | 中身 / Contents | 管理 / Managed by |
|---|---|---|
| `python/skills/` | 標準スキル（common）。アプリと同じ版で配布され、`python/scripts/` と常に整合する / Standard skills, shipped and versioned with the app | git・リリース |
| `python/skills-catalog/` | **skill-catalog の `_default/` から自動同期**したスキル（`.catalog-sync-manifest` で管理し、`_default/` から消えたら削除）と、`skill-catalog download` で手動取得したスキル（同期では消えない）/ Auto-synced from the catalog's `_default/` (manifest-tracked, removed when gone from `_default/`) plus manual `download`s (never removed by sync) | `skills_catalog.py` |
| `python/skills-personal/` | ユーザーが `my-skills create` で作ったスキル。`upload`/`publish` はここから共有する / The user's own, created via `my-skills create`; `upload`/`publish` share from here | ユーザー |

`skills-catalog/` と `skills-personal/` は git 管理外で、自己更新でも保持されます（`self_update.py` の `_PRESERVED_PYTHON_DIRS`）。v0.2.6 からは `python/scripts/automation/` の `ChromeUserData/`・`ChromeUserData-bundled/`（ブラウザ自動化スキルが使うログイン状態）・`scheduled/`（定期実行の設定）・`logs/` も保持します（それ以前は更新のたびに消え、再ログインが必要でした）。旧バージョンは同期分も `skills-personal/` に入れていたため、`skills_catalog.py sync` は起動のたびに `skills-personal/.catalog-sync-manifest` を確認し、そこに載っているスキルだけを `skills-catalog/` へ移します（手動 `download` 分は自作スキルと区別できないため `skills-personal/` に残り、そのまま動作します）。

`skills-catalog/` and `skills-personal/` are gitignored and preserved across self-updates (`self_update.py`'s `_PRESERVED_PYTHON_DIRS`). From v0.2.6, `python/scripts/automation/`'s `ChromeUserData/` and `ChromeUserData-bundled/` (the saved browser login that browser-automation skills reuse), `scheduled/` (scheduled-prompt settings) and `logs/` are preserved too (earlier, every update wiped them and forced a re-login). Older versions also put synced skills in `skills-personal/`, so `skills_catalog.py sync` checks for `skills-personal/.catalog-sync-manifest` on every launch and moves exactly the skills listed there into `skills-catalog/` (older manual `download`s can't be told apart from the user's own skills, so they stay in `skills-personal/` and keep working).

起動時のカタログ同期は、`config.toml` が無いインストール（GitHub の公開版）と、agent-deck 自体の開発用 git チェックアウト（`tauri dev`）では行いません。開発中に同期を試すときは `AGENT_DECK_CATALOG_SYNC=1` を設定します。
The launch-time catalog sync is skipped on installs without `config.toml` (the public GitHub ZIP) and in a development git checkout of agent-deck itself (`tauri dev`); set `AGENT_DECK_CATALOG_SYNC=1` to exercise it from a checkout.

標準スキルをカタログに一元化しない理由 / Why the standard skills aren't moved into the catalog: (1) 標準スキルは同梱の `python/scripts/` を呼ぶため、アプリと同じ版で配る必要がある / they call the bundled `python/scripts/`, so they must ship with the matching app version; (2) カタログ未設定・未認証・オフラインの環境でもスキルが使える / they work without a configured catalog, Google auth or network; (3) リリースのテスト→本番昇格の流れに乗る（`publish` は即時に全端末へ配信される）/ they go through the release test-then-promote flow, whereas `publish` reaches every machine immediately.

#### スキルの書き方（agy / Claude Code 共通）/ Authoring Skills for Both Engines

> **AGENTS.md / CLAUDE.md の置き場所 (v0.2.8-rc11〜)**: 製品のガードレールである `AGENTS.md` と `CLAUDE.md`（中身は `@AGENTS.md`）は、リポジトリでは `release/AGENTS.release.md` / `release/CLAUDE.release.md` という名前で管理し、リリース ZIP の直下に本来の名前でコピーします（`release.yml`。アプリも起動時に書き戻します）。リポジトリ直下に本来の名前で置くと、agent-deck 自体の開発中に agy がそのガードレールに従ってしまい開発ができないためです。
> **Where AGENTS.md / CLAUDE.md live (v0.2.8-rc11+)**: the product's guardrails are kept as `release/AGENTS.release.md` / `release/CLAUDE.release.md` and copied to the release ZIP's root under their real names (release.yml; the app also writes them back at startup). Under their real names at the repo root, agy would apply them while developing agent-deck itself and block the work.

SKILL.md の原本は 1 つで、エンジンごとの別版は作りません。インストール時の変換（`setup.py render_skill_md()`）と `AGENTS.md` の読み替えで、両エンジンに同じスキルを配ります。

There is one SKILL.md source per skill — no per-engine variants. Deploy-time rendering (`setup.py render_skill_md()`) plus `AGENTS.md`'s tool mapping make the same skill work on both engines.

- **スキル同梱のスクリプト / Scripts bundled with the skill:** `python3 "{{SKILL_DIR}}/scripts/foo.py"` と書く（推奨）。`{{SKILL_DIR}}` はそのスキルの実際の置き場所（標準・カタログ・個人のいずれか）の絶対パスに展開されます。既存スキルの `python3 python/skills-personal/<name>/scripts/…` という書き方も、書かれた場所に無ければ他のルートで同じパスを探して置き換えるため、そのまま動きます（同期先が `skills-catalog/` に変わっても壊れません）。 / Write `python3 "{{SKILL_DIR}}/scripts/foo.py"` (recommended); `{{SKILL_DIR}}` expands to the absolute dir the skill actually lives in. Existing skills' `python3 python/skills-personal/<name>/scripts/…` still work: a path missing from its stated root is redirected to the root where it exists (so the move of synced skills to `skills-catalog/` doesn't break them).
- **スクリプトのパス / Script paths:** `python3 python/<path>`（プロジェクトルートからの相対）で書く。インストール時に `python3 "<プロジェクトの絶対パス>/python/<path>"` へ変換されるため、作業フォルダをプロジェクト外に変えても、`~/.gemini/skills/`・`~/.claude/skills/` のコピーからでも動きます。その他の箇所で絶対パスが必要なら `{{PROJECT_ROOT}}` と書く（同じく展開されます）。ソースと `.skill` パッケージは変換しません（カタログに配るのも未変換の原本です）。agy ポリシー・Claude 許可設定の自動許可ルールには、変換後の絶対パス形式も入れてあります。 / Write `python3 python/<path>` (project-root-relative); install rewrites it to `python3 "<absolute project root>/python/<path>"`, so it works from any working folder and from the `~/.gemini/skills/` / `~/.claude/skills/` copies. Use `{{PROJECT_ROOT}}` anywhere else an absolute path is needed. Sources and `.skill` packages are left unconverted (the catalog distributes the original). Both the agy policy and the Claude settings auto-allow the converted absolute form too.
- **ユーザーへの質問 / Asking the user:** 特定のツール名ではなく「質問ツールで聞く」と書く。`AGENTS.md` が agy では `ask_user`、Claude Code では `AskUserQuestion` に読み替えます（`ask_user` のパラメータ例を書く場合は agy 向けの補足として）。 / Say "ask with your question tool"; `AGENTS.md` maps it to `ask_user` (agy) / `AskUserQuestion` (Claude Code).
- **エンジン名 / Engine names:** `agy` 等の特定エンジンを前提にした手順を書かない。 / Don't write steps that assume a specific engine such as `agy`.
- **変換させたくない例示 / Examples that must stay literal:** 規約そのものを説明するスキル（`my-skills` 等）では、`\{{SKILL_DIR}}`・`\python3 python/…` のように先頭に `\` を付けると、配置時に `\` だけ取り除かれて文字どおり残ります。 / In skills that document these conventions (e.g. `my-skills`), prefix with `\` — `\{{SKILL_DIR}}`, `\python3 python/…` — and deployment just drops the backslash.
- **`files/` などのデータパス / Data paths like `files/`:** 変換対象外で、セッションの作業フォルダからの相対として解釈されます。 / Not rewritten; resolved relative to the session's working folder.

### 組織固有スキルの著作フロー / Org-Specific Skill Authoring Flow

```
python/skills-personal/<name>/SKILL.md（+ scripts/ 同梱、自己完結）で直接著作
Author directly in python/skills-personal/<name>/SKILL.md (+ bundled scripts/, self-contained)
  (同梱スクリプトは `python3 "{{SKILL_DIR}}/scripts/…"` と書く — 著作者の端末では skills-personal/、配布先では skills-catalog/ に展開される /
   reference bundled scripts as `python3 "{{SKILL_DIR}}/scripts/…"` — expands to skills-personal/ on the author's machine, skills-catalog/ elsewhere)
        ↓  このディレクトリの agent-deck.app/.exe で動作確認
           Test locally against this directory's own agent-deck.app/.exe
        ↓  問題なければ Drive カタログへ公開 / once verified, publish to the Drive catalog
python3 python/scripts/setup/skills_catalog.py publish <skill_name>
        ↓
Drive の <owner>/_default/ フォルダに配置される
        ↓  全社員が起動のたびに自動同期（skills_catalog.py sync → python/skills-catalog/）
Auto-synced to every employee's install on every launch (into python/skills-catalog/)
```

組織固有スキルは、依存スクリプト（共通ユーティリティ等）を**スキルディレクトリ自身に同梱**する自己完結型で著作してください。`python/scripts/automation/common.py`・`automate.py` は、新しいスキルを著作する際の参考実装として使えますが、公開後のスキル自体は実行時にこれらをインポートしない（自分のディレクトリ内のコピーを使う）のが望ましい設計です。

Author org-specific skills as self-contained, bundling their dependency scripts (shared utilities, etc.) **inside the skill directory itself**. `python/scripts/automation/common.py`/`automate.py` are useful as reference implementations when authoring a new skill, but a published skill ideally doesn't import them at runtime (it uses its own bundled copy instead).

### スキル名の競合に注意 / Watch for Skill Name Conflicts

`.gemini/skills/` 以下に同じ `name` を持つ SKILL.md が複数存在すると、agy が起動時に競合警告を出します。`setup.py skills rebuild` は、プロジェクトの `.gemini/skills/` にインストールした後、`~/.gemini/skills/` にある同名スキルを自動削除するため、ホームレベルとプロジェクトレベルの二重インストールによる競合は解消されます。

If multiple SKILL.md files under `.gemini/skills/` share the same `name`, agy warns of a conflict on startup. `setup.py skills rebuild` automatically removes any matching skill from `~/.gemini/skills/` after installing to the project's `.gemini/skills/`, eliminating home-vs-project duplicate conflicts.

名前衝突ポリシー / Name-conflict policy: **標準（`python/skills/`）> カタログ（`python/skills-catalog/`）> 個人（`python/skills-personal/`）** の順で先のものが使われ、後のものは `build_skills()` が警告してスキップします。標準スキルはアプリの版と整合している必要があるため上書きできず、組織が配るスキルは個人の同名スキルより優先されます。会社スキルは標準スキルと同名を付けない運用としています。なお、自分で著作して `publish` した管理者の端末では、同期で同じスキルが `skills-catalog/` にも入るため毎回警告が出ますが、内容は同一なので無害です。
**Common (`python/skills/`) > catalog (`python/skills-catalog/`) > personal (`python/skills-personal/`)** — the first one wins and `build_skills()` warns about and skips later copies. Standard skills can't be shadowed (they must match the app version), and org-distributed skills win over a user's same-named personal skill. Company skills avoid reusing a standard skill's name. On the machine of an admin who authored and `publish`ed a skill, sync also installs it into `skills-catalog/`, so the duplicate warning shows on every launch — harmless, the content is identical.

---

## 3. setup.py サブコマンドリファレンス / setup.py Subcommand Reference

**`python/scripts/setup/setup.py`**（公開リポジトリ側、以下すべてこれを指す）がメンテナンス操作の統合エントリポイントです。

**`python/scripts/setup/setup.py`** (in the public repo — every reference below is to this file) is the unified entry point for maintenance operations.

```bash
python3 python/scripts/setup/setup.py [init|config|gws|trust|skills [list|rebuild|enable <name>|disable <name>]]
# Windows では python3 を python に読み替え / On Windows, replace python3 with python
```

### 起動時のフロー（agent-deck.sh / preflight.ps1 → preflight.py）/ Launch Flow (agent-deck.sh / preflight.ps1 → preflight.py)

インストール先の直下に置くのは入口の `agent-deck.sh`（Mac）と `agent-deck.bat`（Windows）だけで、起動前処理の本体 `preflight.py`（Mac/Windows 共通の Python）と Windows 用の `preflight.ps1` は `python/scripts/setup/` にあります（2026-12-20〜。それまでは直下に `preflight.sh/.bat/.ps1/.py` の 4 つが並んでいました。古いファイルはアプリの起動時に削除され、`config/agent_config.json` に古い名前が書かれていても新しいファイルに読み替えます。`src-tauri/src/root_files.rs`・`config.rs`）。`agent-deck.sh` は `python3 python/scripts/setup/preflight.py` を呼ぶだけ、Windows の `preflight.ps1`（PowerShell）は「コンソールを UTF-8 に切り替える」「Python がまだ無い PC では setup.bat で Python を用意する」「壊れた venv を退避する」ところまでを受け持ち、あとは同じ `preflight.py` に渡します（Python が無い段階では Python で OS 差を吸収できないため、Windows のこの部分だけは PowerShell に残しています）。

Windows で cmd.exe（バッチ）ではなく PowerShell を使うのは、日本語版 Windows の cmd.exe のコンソールが CP932（Shift_JIS）のままで、表示できる文字が限られるためです（2026-12〜。以前は `preflight.bat` が処理していました）。アプリは `powershell -NoLogo -NoProfile -ExecutionPolicy Bypass -File python\scripts\setup\preflight.ps1` で実行します（`agent_config.json` の `pre_launch_windows`）。`agent-deck.bat` は引数をつけたときに同じコマンドを実行するだけの入口です（cmd からも PowerShell のプロンプトからも `.\agent-deck.bat --cli` で使えます）。引数なしで実行したとき（エクスプローラーで拡張子が非表示だと .exe と同じ「agent-deck」に見えるため、ダブルクリックされたとき）は `agent-deck.exe` を起動します。起動前処理だけを行うときは `agent-deck.bat --checks` です。`config/agent_config.json` に古い `cmd /c preflight.bat` が残っていても `agent-deck.bat --checks` に読み替えて動きます。

**PowerShell の実行ポリシー:** Windows は既定で .ps1 の実行を禁止しているため、常に `-ExecutionPolicy Bypass` 付きで起動します。これはその PowerShell プロセスだけに効く指定で、PC の設定は変えません（初回セットアップの `build-skills.ps1` も以前から同じ方法です）。ダウンロードした ZIP 由来のファイル（Mark of the Web）も Bypass なら実行できます。PowerShell のプロンプトで `preflight.ps1` を直接実行すると既定のポリシーで止められるので、`agent-deck.bat` を使ってください。**グループポリシー**（MachinePolicy / UserPolicy）で実行ポリシーが強制されている PC では `-ExecutionPolicy Bypass` も上書きされて動きません — その場合は IT 部門にこのフォルダのスクリプトの実行許可（または署名）を依頼してください（`Get-ExecutionPolicy -List` で確認できます）。

Only the entry points `agent-deck.sh` (Mac) and `agent-deck.bat` (Windows) sit at the install root; the pre-launch work lives in `preflight.py` (one Python file for Mac and Windows) and, for Windows, `preflight.ps1`, both in `python/scripts/setup/` (since 2026-12-20; before that four files, `preflight.sh/.bat/.ps1/.py`, sat at the root. The app deletes the old ones at startup and maps their names in an older `config/agent_config.json` to the new files: `src-tauri/src/root_files.rs`, `config.rs`). `agent-deck.sh` just runs `python3 python/scripts/setup/preflight.py`; on Windows `preflight.ps1` (PowerShell) switches the console to UTF-8, gets a Python in place (setup.bat downloads one on a PC that has none, and a broken venv is moved aside first) and then hands over to the same `preflight.py` — that Windows-only part stays outside Python because there's no Python yet to handle OS differences with.

Windows uses PowerShell rather than cmd.exe because cmd.exe's console stays at CP932 (Shift_JIS) on Japanese Windows, which limits the characters that can be shown (since 2026-12; `preflight.bat` did this work before). The app runs `powershell -NoLogo -NoProfile -ExecutionPolicy Bypass -File python\scripts\setup\preflight.ps1` (`pre_launch_windows` in `agent_config.json`). With arguments, `agent-deck.bat` is an entry point that runs that same command: `.\agent-deck.bat --cli` works from both a cmd and a PowerShell prompt. With no arguments (a double-click: with extensions hidden, Explorer shows it as "agent-deck" just like the .exe) it starts `agent-deck.exe`. The checks alone are `agent-deck.bat --checks`, and an old `cmd /c preflight.bat` left in `config/agent_config.json` is mapped to `agent-deck.bat --checks` and keeps working.

**PowerShell execution policy:** Windows blocks .ps1 files by default, so it's always started with `-ExecutionPolicy Bypass`, which applies to that one PowerShell process and changes no machine setting (first-run setup's `build-skills.ps1` has always been run the same way); it also runs files that came from a downloaded ZIP (Mark of the Web). Running `preflight.ps1` directly at a PowerShell prompt is blocked by the default policy: use `agent-deck.bat`. On a PC where **Group Policy** (MachinePolicy / UserPolicy) enforces an execution policy, that overrides `-ExecutionPolicy Bypass` and nothing runs: ask IT to allow (or sign) this folder's scripts (`Get-ExecutionPolicy -List` shows it).

```
agent-deck.app / agent-deck.exe をダブルクリック / Double-click
        ↓  Tauri の pre_launch_command として実行 / Run as Tauri's pre_launch_command
agent-deck.sh / python\scripts\setup\preflight.ps1  →  python/scripts/setup/preflight.py
        ↓
1. python3 setup.py config          — メール・OAuth 設定確認（非対話。未設定なら次回に持ち越し）
                                       Config check (non-interactive; unset fields are just deferred)
2. venv/ の Python が存在するのに起動できなければ venv.broken/ へ退避（v0.2.2-rc4〜）
                                       A venv whose interpreter exists but won't run is moved to venv.broken/ (v0.2.2-rc4+)
   venv/ が無ければ python3 setup.py init   — 初回（または退避後）のみ。venv 作成・スキルビルド・ポリシー導入
                                       First run (or after the move above) only: venv, skill build, policy install
3. python3 setup.py skills rebuild   — 常に実行。カタログ同期 → ビルド → 再インストール
                                       Always runs: catalog sync → build → reinstall
                                       skills/.build.lock（OS ファイルロック）で直列化。同時実行は先行分の完了を待つ（最大5分）
                                       Serialized by skills/.build.lock (OS file lock): a concurrent run waits for the first (up to 5 min)
4. 認証チェック（sentinel ファイル）  / Auth check (sentinel file)
        ↓
選択中のエンジン（agy / claude / codex）を起動 / Launch the selected engine (agy / claude / codex)
```

**`init`** は以下を順に実行します（`setup_config()` → `setup_gws()` → `setup_venv()` → `build_skills()` → `install_skills()` → `install_gemini_policies()` → `install_claude_settings()` → `trust_project_folder()` → `setup_files_folder()`）。`skills rebuild`（毎回の起動時）も `install_skills()` の後に `install_claude_settings()` を実行します。venv の有無で初回セットアップ済みかを判定するため、`venv/` は配布 ZIP に含まれません。

**`init`** runs, in order: `setup_config()` → `setup_gws()` → `setup_venv()` → `build_skills()` → `install_skills()` → `install_gemini_policies()` → `install_claude_settings()` → `trust_project_folder()` → `setup_files_folder()`. `skills rebuild` (every launch) also runs `install_claude_settings()` after `install_skills()`. The presence of `venv/` is how the launcher decides whether first-run setup is already done, so it's excluded from the distribution ZIP.

### CLI モード / CLI Mode

GUI を使わずにターミナルで動かす場合は、インストール先のフォルダで `./agent-deck.sh --cli`（Mac）または `agent-deck.bat --cli`（Windows。PowerShell で preflight.ps1 を実行）を実行します。起動前処理（上のフロー）を行ってから、全画面のメニュー（TUI）が開きます。`agent-deck --cli`（アプリ本体。Mac は `agent-deck.app/Contents/MacOS/agent-deck --cli`、Windows は新しいコンソールウィンドウで開く）と `python3 python/scripts/setup/preflight.py --cli` も同じものです。中身は `python/scripts/cli/`（標準ライブラリのみ・pip 不要）。

To use agent-deck in a terminal without the GUI, run `./agent-deck.sh --cli` (Mac) or `agent-deck.bat --cli` (Windows; runs preflight.ps1 in PowerShell) in the install folder: it does the pre-launch checks above, then opens a full-screen menu (TUI). `agent-deck --cli` (the app itself: on Mac `agent-deck.app/Contents/MacOS/agent-deck --cli`; on Windows it opens a new console window) and `python3 python/scripts/setup/preflight.py --cli` are the same thing. The code is `python/scripts/cli/` (standard library only, no pip packages).

- できること / Included: セッション開始（エンジン・作業フォルダの選択、GUI と同じガードレール引数と環境変数）、スキルカタログ（カタログ・マイスキル・インストール済みの 3 タブ、追加・共有・取り下げ・有効/無効・削除・アンインストール、`$EDITOR` での作成・編集、ZIP の書き出し・読み込み、AI と相談して作成/改善）、エンジンのインストール、agent-deck の更新確認・適用、バージョンの表示（「agent-deck について」） / sessions (engine and folder choice, the same guardrail args and environment as the GUI), the skill catalog (all three tabs and their actions, create/edit in `$EDITOR`, ZIP export/import, create/improve with AI), engine install, agent-deck update check/apply, the version ("About agent-deck").
- GUI 版のみ / GUI only: 複数タブ（同時に複数セッション）、Web UI、画像の貼り付け、テーマ・フォント、終了時の確認 / several sessions in tabs, the Web UI, image paste, themes/fonts, the quit confirmation.
- スクリプト用 / For scripts: `agent-deck.sh --cli start [--engine claude] [--cwd DIR] [-- エンジンの引数]`、`agent-deck.sh --cli skills`、`agent-deck.sh --cli engines`、`agent-deck.sh --cli catalog <op> [args]`、`agent-deck.sh --cli update [--stable|--test]`（`--stable`（既定）は最新の安定版、`--test` はテスト版。GUI の「Update to Latest...」「Update to Test Release...」と同じ配布先 / `--stable` (default): latest stable release, `--test`: test release — the same channels as the GUI's two Update items）（Windows は `agent-deck.bat`）（`skills_catalog.py api` の JSON をそのまま出力）、`--skip-preflight` で起動前処理を省略、`--lang ja|en`。
- 作業フォルダの選択ダイアログ（`python/scripts/cli/folder_dialog.py`）は zee（github.com/kh813/zee）の TUI 版「フォルダを開く」を手本にしています（パス表示・隠しファイル切替・`..` `/` `~` `書類` `ダウンロード` のクイックジャンプ・名前/サイズ/更新日時の一覧・フォルダ名欄と「このフォルダを選択」ボタン）。マウスは使わずキーボードだけで操作します。CLI は起動前処理でインストール先に移動するため、起動したフォルダは `AGENT_DECK_CALLER_CWD`（`agent-deck.sh`・`preflight.ps1`・`preflight.py` が設定）で受け取ります / The working-folder dialog (`python/scripts/cli/folder_dialog.py`) follows zee's TUI "Open Folder" (github.com/kh813/zee): path, hidden-files toggle, `..` `/` `~` `Docs` `Downloads` jumps, a Name/Size/Modified list, a folder-name field and a "Choose This Folder" button — keyboard only, no mouse. The CLI runs in the install root, so the folder it was started from arrives in `AGENT_DECK_CALLER_CWD` (set by `agent-deck.sh`, `preflight.ps1` and `preflight.py`).
- 作業フォルダの重複禁止 / One session per folder: アプリのタブやほかの CLI セッションと同じフォルダ、または親子関係にあるフォルダでは開始できません（アプリ側も CLI が使用中のフォルダを開けません）。フォルダ未選択時の既定はインストール先なので、CLI を 2 つ使うときは別々のフォルダを選んでください。仕組みは app_specs.md 5.7.4 / A session won't start in a folder that an app tab or another CLI session uses, or one inside or around it (and the app refuses folders a CLI session uses). With no folder chosen the CLI works in the install folder, so choose separate folders to run two. See app_specs.md 5.7.4.
- 選んだエンジン・作業フォルダ・言語は `tmp/cli-state.json` に保存されます / The chosen engine, folders and language are kept in `tmp/cli-state.json`.
- エンジンの検出には `python/scripts/cli/install_commands.json`（`src-tauri/resources/install_commands.json` の写し。`test_cli_mode.py` が一致を確認）を使います / Engine detection reads `python/scripts/cli/install_commands.json`, a copy of `src-tauri/resources/install_commands.json` kept identical by `test_cli_mode.py`.

#### 壊れた venv の自動再作成 / Auto-rebuilding a broken venv

venv は作成時の Python（Mac では多くの場合 Homebrew の `python@3.x`）を参照しているため、その Python が `brew upgrade` などで消えると、`venv/bin/python3` が存在するのに起動できない状態になります。以前の preflight はこれに気づかず、venv を使う機能（カタログ同期、Drive・カレンダー系スクリプト）が「venv not found」で黙って失敗し続けていました（実機で確認）。v0.2.2-rc4 から、preflight.sh/.bat（現在は preflight.ps1）は起動のたびにこれを検出して `venv.broken/` に退避し（前回の退避分は削除）、初回と同じセットアップで作り直します（数分かかります）。Windows で setup.bat が作成失敗時に残す「中身が空の venv/（目印）」は、毎回の再試行を避けるため対象外です。

The venv points at the Python it was built from (on Mac usually Homebrew's `python@3.x`); once a `brew upgrade` removes that Python, `venv/bin/python3` exists but won't run. Older preflights didn't notice, so every venv-backed feature (catalog sync, Drive/Calendar scripts) silently failed with "venv not found" (confirmed for real). From v0.2.2-rc4, preflight.sh/.bat (now preflight.ps1) detect this on every launch, move it to `venv.broken/` (replacing any previous one) and rebuild it via the first-run setup (takes a few minutes). On Windows, setup.bat's empty `venv/` "creation failed" marker (no python.exe) is deliberately left alone to avoid retrying setup on every launch.

#### agy (Antigravity CLI) のインストール先 / Where agy actually installs

初回起動時、`agy` がまだ検出されない場合はオンボーディング画面から手動インストール（ボタンクリック1つ）できます（自動・無操作でのインストールではありません）。実際のインストール先は **プロジェクトフォルダの外、ユーザーのホームディレクトリ配下** です — Mac: `~/.local/bin/agy`、Windows: `%LOCALAPPDATA%\agy\bin\agy.exe`（いずれも管理者権限は不要）。

On first launch, if `agy` isn't detected yet, it can be installed manually via a single button click on the onboarding screen (not a zero-click automatic install). It actually installs **outside the project folder, under the user's home directory** — macOS: `~/.local/bin/agy`; Windows: `%LOCALAPPDATA%\agy\bin\agy.exe` (neither requires admin/elevation).

**この場所を勝手に変えないこと。** `src-tauri/resources/install_commands.json` はこれら2つの実際のデフォルト設置場所を `detect_paths` に含めておく必要があります。過去に一度（2026-07-21）、`app/bin/` に誘導しようと `$BINDIR`（Mac）/ `$env:BINDIR`（Windows）環境変数を install コマンドに渡していましたが、Antigravity 公式インストーラー（`install.sh`/`install.ps1`）はどちらもこの環境変数を完全に無視し、`--dir`/`-d` フラグのみを読む仕様だったため、実際にはこの誘導は無効でした。結果として agy は上記のホームディレクトリにインストールされていたにもかかわらず、`detect_paths` にその場所が無かった（かつ GUI 起動アプリの `PATH` にも `~/.local/bin` が含まれない）ため、agent-deck 側は「未インストール」と誤検知し続けるというバグになっていました（`python/tests/test_install_commands.py::TestDetectPathsMatchWhereTheInstallerActuallyPutsIt` で再発防止テスト済み）。

**Do not silently move this location.** `src-tauri/resources/install_commands.json`'s `detect_paths` must keep listing both installers' real default locations. Once (2026-07-21), the install commands set a `$BINDIR`/`$env:BINDIR` env var trying to redirect installs into `app/bin/` — but the official Antigravity installers (`install.sh`/`install.ps1`) ignore that env var entirely (they only read a `--dir`/`-d` flag), so the redirect silently did nothing. agy kept landing at the home-directory default above, but since `detect_paths` didn't list it (and a GUI-launched app's inherited `PATH` doesn't include `~/.local/bin` either), agent-deck kept reporting it as not installed even after a successful install. Regression-guarded by `python/tests/test_install_commands.py::TestDetectPathsMatchWhereTheInstallerActuallyPutsIt`.

#### Claude Code (`claude`) の検出 / Detecting Claude Code

Claude Code が未インストールなら、オンボーディング画面から公式ネイティブインストーラ（`install_commands.json` の `install`、管理者権限不要）で導入できます。既定インストール先は **Mac/Windows とも `~/.local/bin`**（Windows: `%USERPROFILE%\.local\bin\claude.exe`）で、`install_commands.json` の `detect_paths` の先頭に入れてあります。GUI から起動したアプリは `~/.local/bin` を含む PATH を継承しないため、Rust 側の `child_path_env()`（`pty.rs`）が PTY セッション・pre-launch コマンド・`which`/`where` による検出のすべてで `~/.local/bin` を PATH に追加します。

If Claude Code isn't installed, it can be installed from the onboarding screen via the official native installer (`install_commands.json`'s `install`; no admin rights needed). Its default location is **`~/.local/bin` on both macOS and Windows** (Windows: `%USERPROFILE%\.local\bin\claude.exe`), listed first in `install_commands.json`'s `detect_paths`. A GUI-launched app doesn't inherit a PATH containing `~/.local/bin`, so the Rust side's `child_path_env()` (`pty.rs`) prepends it for the PTY session, the pre-launch command, and `which`/`where`-based detection alike.

- **エンジンの自動選択 / Engine auto-selection:** 選択中のエンジンが未インストールでも、他にインストール済みのエンジンがあれば `agent_config.json` の並び順で最初のものに切り替えます（`src/lib/engineSelection.ts`）。選択は `localStorage` に保存されます。 / If the selected engine isn't installed but another one is, the first installed engine in `agent_config.json` order is selected (`src/lib/engineSelection.ts`); the choice is remembered in `localStorage`.
- **更新チェック / Update check:** アプリ内の「更新あり」バナーは `install_commands.json` に `latest_version_url` を持つエンジン（現状 agy のみ）だけが対象です。Claude Code のネイティブインストーラはバックグラウンドで自動更新されるため、アプリ側では更新チェックしません。 / The in-app "update available" banner only applies to engines with a `latest_version_url` in `install_commands.json` (currently agy only). Claude Code's native installer auto-updates itself in the background, so the app doesn't check it.
- **起動引数 / Launch args:** `agent_config.json` の claude の `args` は `["--settings", "${PROJECT_ROOT}/.claude/agent-deck-settings.json"]`。`${PROJECT_ROOT}` は Rust 側（`resolve_launch_args`）でインストール先の絶対パスに展開され、ファイルがまだ無い場合（setup 失敗時など）は `--settings` ごと外して起動します（claude はファイルが無いとエラー終了するため）。 / The claude engine's `args` in `agent_config.json` are `["--settings", "${PROJECT_ROOT}/.claude/agent-deck-settings.json"]`. `${PROJECT_ROOT}` is expanded by the Rust side (`resolve_launch_args`), and if the file doesn't exist yet (e.g. setup failed) the `--settings` pair is dropped, since claude hard-fails on a missing settings file.

#### Windows の埋め込み Python (`app/python/` / `App\python\`) / Windows's embedded Python bootstrap

`agy` とは無関係の、**別の**組み込み Python です。Windows で `preflight.bat`（agent-deck 配布ラッパー側の起動前フック）が、システムに Python が全く無い場合に、自分自身が `install_agent_ui.py`/`sync_internal_skills.py`（純標準ライブラリのみのスクリプト）を実行するためだけに `app\python\python.exe` へ portable Python をダウンロードします。`python/scripts/setup/setup.bat`（本リポジトリ側）も、venv 構築用に**独立して**同名の場所（`App\python\`、大文字小文字はどちらでも Windows では同一パスを指す）をチェック・利用します。意図的に2つの別々の埋め込み Python 用意ロジックになっています（コメント参照: 一方を使い回すと、setup.bat の「システム Python かどうか」判定を誤らせるリスクがあるため）。

**既知の未解決事象（2026-07-22 報告）:** 初回セットアップを完了したはずのマシンで、2回目起動時に `app\python\python.exe` が見つからず、portable Python のダウンロードが再度走った事例が報告されています。両リポジトリのコードを調査した結果、`app/python` を削除・クリーンアップするコードはどこにも存在しません（`config/cleanup.txt`・`self_update.py`・`install_agent_ui.py`・`sync_internal_skills.py` を確認済み）。**PATH が通っていないことが原因ではありません** — このチェックは `if not exist "app\python\python.exe"` という相対パスの存在確認のみで、PATH は一切参照しません（意図的に PATH には追加しない設計 — setup.bat 側の「システム Python かどうか」の判定を混乱させないため。PATH を追加する対応は行わないこと）。最も可能性が高いのは**外部要因**（ウイルス対策ソフトが「展開直後にすぐ実行される未署名の exe」をリアルタイム保護で検疫・削除する、または会社の OneDrive 等クラウド同期フォルダがプレースホルダーとして退避する、など）です。再現した場合は、プロジェクトフォルダが OneDrive 等の同期対象になっていないか、`app\python\` 付近でウイルス対策ソフトの検疫ログが無いかを確認してください。

**This is unrelated to agy** — a separate embedded Python. On Windows, `preflight.bat` (the distribution wrapper's own pre-launch hook) downloads a portable Python to `app\python\python.exe` purely to run its own `install_agent_ui.py`/`sync_internal_skills.py` (pure-stdlib scripts) when no system Python exists at all. `python/scripts/setup/setup.bat` (this repo) **independently** checks/reuses the same location (`App\python\` — same path on Windows regardless of case) for building its own venv. This is deliberately two separate embedded-Python bootstraps (see code comments: sharing one risks confusing setup.bat's own system-vs-embedded Python detection).

**Known open issue (reported 2026-07-22):** on a machine that had already completed first-time setup once, the portable Python download ran again on a second launch — `app\python\python.exe` was apparently missing. A thorough code search across both repos found nothing that deletes or cleans up `app/python` (checked `config/cleanup.txt`, `self_update.py`, `install_agent_ui.py`, `sync_internal_skills.py`). **This is not a PATH problem** — the check is a plain relative-path existence check (`if not exist "app\python\python.exe"`), never PATH; it's deliberately kept off PATH (adding it would risk confusing setup.bat's own system-vs-embedded Python detection — do not add it to PATH). The most likely explanation is **external interference** — antivirus real-time protection quarantining a freshly-extracted, unsigned executable that's run immediately, or a cloud-sync folder (OneDrive etc.) evicting it as a placeholder. If this recurs, check whether the project folder is inside a synced cloud folder, and check for antivirus quarantine logs around `app\python\`.

### setup skills — スキル管理 / Skill Management

```bash
python3 python/scripts/setup/setup.py skills list
python3 python/scripts/setup/setup.py skills rebuild
python3 python/scripts/setup/setup.py skills enable  <skill_name>
python3 python/scripts/setup/setup.py skills disable <skill_name>
```

| サブコマンド / Subcommand | 動作 / Action |
|---|---|
| `skills list` | 有効（✓）・無効（✗）スキルを一覧表示 / List enabled/disabled skills |
| `skills rebuild` | `sync_catalog_skills()`（skill-catalog `_default/` を同期）→ `build_skills()` → `install_skills()` |
| `skills enable <name>` | `disabled/` から戻してリビルド / Move out of `disabled/` and rebuild |
| `skills disable <name>` | `disabled/` へ移動してリビルド / Move into `disabled/` and rebuild |

`sync_catalog_skills()` は `skills_catalog.py sync` を subprocess で呼びます。`config.toml` に `catalog_folder_id` が未設定・プレースホルダのままなら即 no-op で、OSS 利用者には一切影響しません。オフライン・認証拒否・タイムアウトいずれの場合も warn を出すだけで rebuild 自体は継続し、起動をブロックしません。

`sync_catalog_skills()` shells out to `skills_catalog.py sync`. It's an instant no-op if `config.toml`'s `catalog_folder_id` is unset/a placeholder — zero impact on OSS users. Offline, declined auth, or a timeout all just print a warning; the rebuild continues and never blocks launch.

### setup config — OAuth クレデンシャル確認 / OAuth Credential Check

```bash
# OAuth クレデンシャルが未設定の場合に入力を求める（起動のたびに実行）
python3 python/scripts/setup/setup.py config
```

起動前処理（`preflight.py`）はアプリから stdin なしで呼ばれるため、`setup_config()` の `input()` 呼び出しは EOF を空文字列として扱う `_prompt()` ヘルパー経由です（未設定のまま次回に持ち越されるだけで、クラッシュしません）。メールアドレスの入力プロンプトは以前ここにありましたが廃止しました — 実際の Google アカウント選択は agy 自身のサインインや Drive/Calendar OAuth 自体のアカウント選択画面で行われるため、非対話起動（`AGENT_DECK_NONINTERACTIVE=1`）では絶対に解決しないこの確認は無意味な繰り返し表示でしかなかったためです。`[user] email`（config.toml）は手動で設定すれば引き続き OAuth の `login_hint` として使われます。

The pre-launch checks (`preflight.py`) invoke this with no stdin attached, so `setup_config()`'s `input()` calls go through a `_prompt()` helper that treats EOF as an empty answer — the field just stays unset until the next run, no crash. The email prompt that used to live here has been removed — actual Google account selection happens at agy's own sign-in or the Drive/Calendar OAuth flow's own account picker regardless, so a prompt that could never resolve under non-interactive launches (`AGENT_DECK_NONINTERACTIVE=1`) was just pointless repeated noise. `[user] email` in config.toml is still honored as an OAuth `login_hint` pre-fill if set by hand.

### setup gws — Google Workspace CLI の登録 / Registering the Google Workspace CLI

```bash
python3 python/scripts/setup/setup.py gws
```

`config.toml` の `[gws] enabled` を見て、`gws` バイナリを `app/bin/` にダウンロードし、`[oauth]` のクライアントを `~/.config/gws/client_secret.json` として登録・削除します（`setup_config()` の直後、`init`/`config` 実行のたびに自動でも呼ばれます）。詳細は §15。

Reads `config.toml`'s `[gws] enabled`, downloads the `gws` binary into `app/bin/`, and registers/removes the `[oauth]` client as `~/.config/gws/client_secret.json` (also called automatically right after `setup_config()` on every `init`/`config` run). See §15 for details.

### スキルカタログ管理 / Skill Catalog Management

```bash
python3 python/scripts/setup/skills_catalog.py <command>
```

| コマンド / Command | 動作 / Action |
|---|---|
| `sync` | `_default/` フォルダを起動のたびに同期（manifest 方式、stale 削除あり）/ Auto-sync `_default/` on every launch |
| `publish <name>` | スキルを `_default/` に配置し、全端末へ自動配布対象にする / Publish a skill to `_default/` — auto-distributed to everyone |
| `list` / `list-local` | カタログ全体 / ローカル導入済みスキルの一覧 |
| `search <keyword> ...` | 名前・オーナー・説明のキーワード検索（AND、大小・全半角・かな種別を無視、一致なしは終了コード 3）/ Keyword search over name, owner, description |
| `info <name>` / `download <name>` / `upload <name>` / `delete <name>` / `change-owner <name> <email>` | 個人カタログ（`_default/` 以外）向けの手動操作 |
| `whoami` | 現在の認証ユーザーを確認 |
| `update-index`（管理者用） | Drive をフルスキャンしてキャッシュを再作成 |

`_default/` のみが自動同期対象です。個人が公開した他のスキルは、従来どおり手動 `download` が必要です。Drive の `_default/` フォルダ自体の書き込み権限を管理者のみに制限することで、「誰が全社自動配布に載せられるか」を Drive の権限管理に委ねています。

Only `_default/` is auto-synced. Other individually-shared skills still require manual `download`. Restricting write access to the Drive `_default/` folder to admins is how "who can push to everyone automatically" is governed.

認証トークン / Auth token: `~/.gemini/agent_ui_library_token.json`（初回のみブラウザ認証）。

### アンインストール / Uninstall

Node.js・Python 環境はプロジェクトフォルダ内に収まっているため、agent-deck 本体は**プロジェクトフォルダを削除するだけでアンインストールできます**。ただし `agy` 自体は前節のとおりホームディレクトリ配下（`~/.local/bin/agy` / `%LOCALAPPDATA%\agy\bin\agy.exe`）にインストールされるため、これはプロジェクトフォルダの削除では消えません。

Node.js and Python are self-contained inside the project folder, so agent-deck itself can be uninstalled by **just deleting the project folder**. `agy` itself, however, installs under the user's home directory (`~/.local/bin/agy` / `%LOCALAPPDATA%\agy\bin\agy.exe`, per the previous section) and is NOT removed by deleting the project folder.

1. agy / agent-deck を終了する
2. プロジェクトフォルダを削除する
3. ポリシーファイルを削除する（`~/.gemini/policies/agent-deck.toml` — 旧バージョン由来の別名ファイルが残っていないかも確認）
4. Claude Code を使っていた場合: `~/.claude/skills/` 内の agent-deck が入れたスキル（`~/.claude/skills/.installed-skills-manifest` に列挙）と、そのマニフェストを削除する / If Claude Code was used: delete the skills agent-deck installed under `~/.claude/skills/` (listed in `~/.claude/skills/.installed-skills-manifest`) and that manifest
5. （任意）`agy` 自体も削除する場合は `~/.local/bin/agy`（Mac）または `%LOCALAPPDATA%\agy\bin\agy.exe`（Windows）を削除する — 他の agent-deck インストールと共有される可能性があるため、通常はそのままで問題ありません

> `files/` フォルダはプロジェクト内にあるため、削除前に必要なデータをバックアップしてください。

---

## 4. 自己更新の流れ / Self-Update Flow

> **直下ファイルの同期（v0.2.2-rc5〜）/ Top-level file sync (v0.2.2-rc5+):** 自己更新が入れ替えるのはアプリ本体・`python/`・`config.toml` だけで、インストール先直下の `agent-deck.sh`/`.bat`（当時は `preflight.sh`/`.bat`/`.ps1`）・`agent_config.json`・`AGENTS.md`・`CLAUDE.md`・`messages/` は最初にインストールした版のまま残っていました（実機で確認。Claude Code 用の `--settings` 引数やエンジン共通の `AGENTS.md` が既存インストールに届かなかった原因）。v0.2.2-rc5 以降のアプリ本体はこれらの正しい中身を内蔵し（`src-tauri/src/root_files.rs`）、起動直後・preflight 実行前に、内容が違えば書き戻します（開発ビルドでは何もしません）。直下の `agent_config.json` を置き換えるときは元を `agent_config.json.prev` に残します。もう配布していない直下のファイル（2026-12-20〜: `preflight.sh`/`.bat`/`.ps1`/`.py`）は同じタイミングで削除します。**組織独自の設定は `config/agent_config.json` に置いてください**（直下より優先して読み込まれ、書き戻しの影響を受けません）。
> Self-update only replaces the app, `python/` and `config.toml`; the install root's `agent-deck.sh`/`.bat` (then `preflight.sh`/`.bat`/`.ps1`), `agent_config.json`, `AGENTS.md`, `CLAUDE.md` and `messages/` used to stay at the first-installed version (confirmed for real — why Claude Code's `--settings` args and the engine-neutral `AGENTS.md` never reached existing installs). From v0.2.2-rc5 the app embeds the canonical copies (`src-tauri/src/root_files.rs`) and writes back any that differ right at startup, before preflight runs (no-op in dev builds). A replaced root `agent_config.json` is kept as `agent_config.json.prev`. Root files no longer shipped (since 2026-12-20: `preflight.sh`/`.bat`/`.ps1`/`.py`) are deleted at the same moment. **Put org-specific settings in `config/agent_config.json`** — it's read before the root one and is never rewritten.

> **定期チェック（v0.2.7〜）/ Periodic check (v0.2.7+):** アプリは 1 日 1 回（v0.2.8〜。前回確認時刻を localStorage `agent-deck-last-update-check` に保存し、24 時間経過していれば起動 30 秒後・1 時間ごとの判定・フォーカス時に実行。v0.2.7 は起動ごと＋4 時間ごと）、**このビルドと同じチャネル**だけを `self_update.py check --json --background` で確認し、更新があればバナーを出すだけです（適用はボタン押下時のみ）。バージョンに prerelease 接尾辞（`-rc1` 等）があるビルドはテスト版とみなし、組織テストチャネル（`org_release_test_file_id`）または GitHub の最新 pre-release（`--test`）を、それ以外は組織本番チャネルまたは GitHub の最新正式版を確認します（v0.2.8〜。それ以前はテスト版でも本番チャネルを確認していた）。組織管理下でそのチャネルが未設定なら自動確認しません（`default_self_update_kind` が `none`）。`--background` は Drive のブラウザログインを**決して開かず**、未認証・オフライン等は静かに終了コード 3 で終わります（Drive を一度でも対話的に認証済みの端末だけが組織チャネルを自動確認できます）。Settings →「Check for Updates Automatically」（旧 "Check for Updates on Startup"）でオフ。実装: `src/lib/updatePolling.ts`、`self_update.rs` の `default_self_update_kind`。
> The app checks once a day (v0.2.8+: the last check time is kept in localStorage `agent-deck-last-update-check`; when 24 h have passed it runs 30 s after launch, on an hourly due-check, or on focus. v0.2.7 checked at every launch and every 4 h) — against **this build's own channel** only — via `self_update.py check --json --background` — and only shows the banner (applying still needs the button). A build whose version has a prerelease suffix (`-rc1`, ...) is a test build and checks the org test channel or GitHub's newest pre-release (`--test`); others check the org prod channel or GitHub latest (v0.2.8+; earlier versions checked prod even on test builds). An org install that doesn't publish that channel doesn't auto-check (`default_self_update_kind` returns `none`). `--background` **never opens a Drive browser login**; missing auth/offline is a quiet exit 3 (so only machines that have authorized Drive interactively at least once auto-check the org channel). Off via Settings → "Check for Updates Automatically" (formerly "Check for Updates on Startup").

> **新旧の比較（v0.2.8〜）/ Version ordering (v0.2.8+):** 更新の有無は「配布版が今のバージョンより**新しい**か」で判定し（`self_update.py` の `is_newer`、rc は同番号の正式版より古い）、古い版へのダウングレードは `apply` 側でも拒否します。アプリは自分のバージョンを `--current-version` で渡します。組織 Drive のファイルには `package_release.py` がアップロード時にリリースタグを `appProperties.agentDeckVersion`（と説明欄）として記録し、これで比較します（記録の無い古いファイルは従来の更新日時比較）。以前は「違えば更新」だったため、0.2.8-rc の端末に 0.2.7 が「更新」として入る問題がありました（2026-11-25 実機で発生）。
> Updates are offered only when the published build is **newer** (`is_newer`; an rc sorts before its release) and `apply` refuses downgrades; the app passes its own version via `--current-version`. `package_release.py` records the release tag on the org Drive file (`appProperties.agentDeckVersion` + description) for this comparison (files without it fall back to the timestamp rule). Previously "different" counted as "newer", which installed 0.2.7 over a 0.2.8-rc (seen for real, 2026-11-25).

メニューバーの「**Settings**」メニュー上部の更新項目（v0.2.8 から。それ以前は「Update」メニュー）は、`config.toml` の設定に応じて**どちらか一方**しか表示されません：

| `config.toml` の状態 | 表示される項目 | 取得元 |
|---|---|---|
| `[drive] org_release_prod_file_id` / `org_release_test_file_id` が**どちらも未設定**（プレーンなOSS導入。`config.toml` 自体が無くても可） | 「Update to Latest...」のみ（GitHub の最新正式版） | `kh813/agent-deck` の GitHub Releases（`/releases/latest`） |
| **どちらか一方でも設定済み**（組織管理下の導入） | 「Update to Latest...」「Update to Test Release...」（設定されている方だけ。テスト版は区切り線の下） | 組織のGoogle Drive上の設定済みファイル（`python/scripts/tools/package_release.py` がアップロードしたもの。§7c参照） |

組織側が設定済みの場合にGitHub直取得の項目を隠すのは、組織管理下の導入は自組織の管理されたDriveチャネルを経由すべきで、GitHubから直接取得してバイパスすべきではないという方針のためです。この判定はメニュー構築時（アプリ起動時）に一度だけ行われます（`src-tauri/src/menu.rs` の `build_menu` → `self_update::org_release_configured()` が `config.toml` を直接読みます — Rust側が `config.toml` に触れる唯一の箇所です）。

チャットスキルとして提供されていた `/update` は廃止され、メニューからの操作に置き換わりました（スキル自体は既に自動で毎回同期される仕組みだったため、実質的に必要だったのはagent-deck本体の更新トリガーだけでした — §2参照）。

Depending on `config.toml`, the update items at the top of the **Settings** menu (v0.2.8+; formerly the "Update" menu) show **exactly one** of two mutually exclusive sets:

| `config.toml` state | Items shown | Source |
|---|---|---|
| Neither `[drive] org_release_prod_file_id` nor `org_release_test_file_id` set (a plain OSS install — works even with no `config.toml` at all) | "Update to Latest..." only (the latest GitHub release) | `kh813/agent-deck`'s GitHub Releases (`/releases/latest`) |
| **Either** is set (an org-managed install) | "Update to Latest..."/"Update to Test Release..." (whichever is configured; the test edition below a separator) | This org's own Google Drive file (uploaded by `python/scripts/tools/package_release.py` — see §7c) |

The GitHub item is hidden once an org channel is configured because an org-managed install should go through its own controlled Drive channel rather than bypass it by hitting GitHub directly. This decision is made once, at menu-build time (on launch) — `src-tauri/src/menu.rs`'s `build_menu` calls `self_update::org_release_configured()`, which reads `config.toml` directly (the one place Rust ever touches it).

The `/update` chat skill has been retired in favor of this menu action (skills themselves were already auto-synced on every launch regardless — see §2 — so the only thing actually gated behind a skill was triggering agent-deck's own update).

### GitHub チャンネル / GitHub Channel

```
Update to Latest...（メニュー、GitHub チャネル）
        ↓
python3 python/scripts/setup/self_update.py check --json   — 更新の有無だけ確認（ダウンロードしない）
        ↓ 更新が見つかりバナーの Update Now がクリックされたら / if found and "Update Now" is clicked in the resulting banner
python3 python/scripts/setup/self_update.py apply
        ↓
1. GitHub Releases API で最新タグ・アセット URL を取得
   Fetch the latest tag + asset URL via the GitHub Releases API
2. アセット（agent-deck-mac.zip / agent-deck-win.zip）をダウンロードし一時ディレクトリに展開
   Download the asset and extract to a temp dir
3. Mac: xattr でquarantine除去、実行ビット付与、ad-hoc 再署名
   Mac: strip quarantine, chmod +x, ad-hoc re-sign
4. codesign --verify --deep --strict で署名を検証。失敗したら中断
   （2026-07-23 追加 — 破損した署名は「開発元を確認できず、許可ボタンも
   出ない」形でmacOSに拒否される。既存インストールは変更しない）
   Verify the signature with codesign --verify --deep --strict; abort if
   it fails (added 2026-07-23 — a broken signature makes macOS refuse to
   launch it at all, with no user override available; the existing
   install is left untouched)
5. 既存バンドル/exe を新しいものと差し替え
   Swap the existing bundle/exe for the new one
   — Windows: 実行中の exe を直接 unlink するとロックで失敗するため、
     まず <name>.exe.old へリネームしてパスを空けてから新 exe を配置
     Windows: unlinking the running exe directly fails (locked); rename
     it aside to <name>.exe.old first, then move the new exe into the
     now-free path
6. python/ 一式を同じ zip から再展開（skills-personal/・skills-catalog/ は保持）
   Refresh python/ from the same zip (skills-personal/ and skills-catalog/ preserved)
7. .sh ファイルを LF に正規化
   Normalize .sh files to LF
8. マーカーファイル（<root>/<name>.version）に新タグを記録
   Write the new tag to the marker file (<root>/<name>.version)
```

### 組織Driveチャネル / Org Drive Channel

```
Update to Latest... / Update to Test Release...（メニュー、組織 Drive チャネル）
        ↓
Rust側が config.toml から org_release_prod_file_id / org_release_test_file_id を読み取り、
self_update.py check/apply --drive-file-id <ID> として渡す
Rust reads org_release_prod_file_id/org_release_test_file_id from config.toml
and passes it as self_update.py check/apply --drive-file-id <ID>
        ↓
1. 既存の Google OAuth トークン（skill-catalog 等と共有）で Drive API 経由ダウンロード
   Downloads via the Drive API using the existing Google OAuth token
   (shared with skill-catalog etc.)
2. 「更新あり」判定は Drive ファイルの modifiedTime を使用
   （単一ファイルを上書きし続けるだけなので、リリースタグの概念がない）
   "Update available" is decided from the Drive file's modifiedTime
   (there's no release tag — it's a single file overwritten in place)
3. GitHubチャネルと同じ atomic swap・codesign --verify ゲートを再利用
   Reuses the same atomic swap and codesign --verify gate as the GitHub channel
4. ダウンロードしたZIPに同梱されている config.toml でローカルの config.toml も上書き
   （組織全体の設定変更を、アプリ・スキルと同じ経路で配布するため）
   Also overwrites the local config.toml with the one bundled in the
   downloaded ZIP (so org-wide config changes propagate the same way the
   app/skills do)
```

実行中のプロセス自体を書き換えるわけではないため、**適用後はウィンドウの再起動が必要**です（両チャネル共通）。

This doesn't hot-swap the running process, so **a restart is required** to use the new version after applying an update (both channels).

**組織リブランド対応 / Organization rebrand support:** `self_update.py` はインストール済みバンドル/exe の実際の名前を検出して維持します（`agent-deck.*` 以外の名前、例えば `acme-console.app` でも動作）。リブランダー独自のマーカー（`app/<name>.version`）には一切書き込みません — 上書きすると、リブランダー側の固定ピンインストーラが「新しいタグが来た」と誤認して再インストール（ダウングレード）してしまうためです。

`self_update.py` detects and preserves whatever name the installed bundle/exe actually has (works even under a rebranded name like `acme-console.app`). It never writes to a rebrander's own marker (`app/<name>.version`) — doing so would make that rebrander's pinned installer think a new tag arrived and reinstall (downgrade) to its pin.

### v0.2.2-rc1 以前からの移行 / Migrating Installs at v0.2.2-rc1 or Earlier

v0.2.2-rc1 以前の `self_update.py` は `PROJECT_ROOT` を `<root>/python` と取り違えていたため（v0.2.2-rc2 で修正）、それらのインストールでは Update メニューからの更新が必ず失敗します（組織チャネル: `venv not found`）。更新を実行するのはインストール済みの古いスクリプトなので、新しい版を出すだけでは直りません。リポジトリの `migration/` フォルダ（`Update_agent-deck_for_Mac.command` / `Update_agent-deck_for_Windows.bat` / `migrate_to_latest.py` / `README.md`）を ZIP で配り、一度だけ実行してもらってください。インストール済みの更新処理に正しいインストール先を渡して実行するだけで、以降は通常の Update メニューで更新できます。手動で ZIP を上書き展開する方法（次節）でも同じ結果になります。`migration/` はリリース ZIP には含まれません。

Before v0.2.2-rc2, `self_update.py` resolved `PROJECT_ROOT` to `<root>/python`, so the Update menu always fails on installs at v0.2.2-rc1 or earlier (org channel: `venv not found`). The installed (old) script runs the update, so a new build alone can't fix it. Distribute the repo's `migration/` folder (`Update_agent-deck_for_Mac.command` / `Update_agent-deck_for_Windows.bat` / `migrate_to_latest.py` / `README.md`) as a ZIP and have users run it once: it runs the installed updater with the correct install root, after which the normal Update menu works. Manually extracting the ZIP over the install (next section) gives the same result. `migration/` is not part of the release ZIP.

### 修復 / Repair

**毎回の起動そのものが自己修復的**です：

**Every normal launch is itself self-healing**:

- 起動前処理（`preflight.py`）が毎回 `setup.py skills rebuild` を実行し、スキル欠損・破損を修復します。

手動での完全修復が必要な場合は、GitHub Releases の ZIP を既存フォルダの上に再展開し、一度起動すれば `preflight` が残りを自動修復します（`venv/`・`config.toml`・`files/` は ZIP に含まれないため保持されます）。

For a full manual repair, re-extract the GitHub Releases ZIP over the existing folder and launch once — preflight repairs the rest automatically (`venv/`, `config.toml`, `files/` aren't in the ZIP, so they're preserved).

### リリース手順 / Cutting a Release

このディレクトリ自身が `kh813/agent-deck` の開発環境なので、別リポジトリへの追従・ピン留めという概念はありません。通常の開発は `main` ブランチへのコミット・プッシュで進め、リリースは `vX.Y.Z` タグを打つことで `.github/workflows/release.yml` が自動的にビルド・署名・公開します（詳細は CLAUDE.md）。バージョン番号は `package.json`・`src-tauri/Cargo.toml`・`src-tauri/tauri.conf.json`・`python/scripts/cli/__init__.py`（CLI 版の「agent-deck について」に表示。`test_cli_mode.py` が `package.json` との一致を確認）の4箇所を揃えて更新してください。

Since this directory is itself the `kh813/agent-deck` development environment, there's no separate "track/pin to upstream" concept. Regular development proceeds via commits/pushes to `main`; a release is cut by pushing a `vX.Y.Z` tag, which `.github/workflows/release.yml` builds, signs, and publishes automatically (see CLAUDE.md). Keep version numbers in sync across `package.json`, `src-tauri/Cargo.toml`, `src-tauri/tauri.conf.json`, and `python/scripts/cli/__init__.py` (shown by the CLI's "About agent-deck"; `test_cli_mode.py` checks it matches `package.json`).

> **タグを打つだけでは終わりません（実際に見落とされたことあり、2026-08-14）/ Tagging alone is not the whole job (confirmed missed for real, 2026-08-14):** タグのpushが動かすのは**公開GitHubリリースのみ**です。組織Driveチャネル（`config.toml` の `[drive] org_release_test_file_id`/`org_release_prod_file_id`）を使っている場合、そのDrive上のZIPは**別途** `python3 python/scripts/tools/package_release.py --test`（または `--prod`）を実行するまで更新されません — アプリの「Update to Test Release... / Update to Latest...」メニューや同僚が実際に取得するのはこちらのZIPです。手順は必ず次の2段階セットで行ってください：
>
> 1. `git tag vX.Y.Z[-rcN] && git push origin vX.Y.Z[-rcN]` — 公開GitHubリリースを作成
> 2. `python3 python/scripts/tools/package_release.py --test`（または `--prod`）— 同じリリースを組織のDriveファイルへ反映
>
> Pushing the tag only triggers the **public** GitHub release. If an org Drive channel is configured, that Drive-hosted ZIP is **not** updated until you separately run `python3 python/scripts/tools/package_release.py --test` (or `--prod`) — that's what the app's "Update to Test Release..." / "Update to Latest..." menu items and colleagues actually pull from. Always do both steps together:
>
> 1. `git tag vX.Y.Z[-rcN] && git push origin vX.Y.Z[-rcN]` — publishes the public GitHub release
> 2. `python3 python/scripts/tools/package_release.py --test` (or `--prod`) — syncs that same release to the org's Drive file

#### テスト→本番の昇格フロー / Test-Then-Promote Flow

先にテスト版を配って動作確認し、問題なければ本番へ、という流れが必要な場合は、タグ名にsemverのプレリリース識別子（ハイフン付き）を使ってください：

```bash
git tag -a v0.0.22-rc1 -m "Release candidate for v0.0.22"
git push origin v0.0.22-rc1
```

`release.yml` はタグが `vX.Y.Z-なにか` の形（例: `-rc1`・`-test1`・`-beta.2`）にマッチする場合、そのリリースを GitHub 上で **pre-release** としてマークします。`self_update.py` のGitHubプロダクションチャネルは `/releases/latest` API だけを見ますが、これは仕様上「pre-releaseでもdraftでもない最新リリース」しか返しません。つまり pre-release は「Update to Latest...」メニューにも既存インストールの自動チェックにも一切現れず、通常ユーザーへは配信されません。

**テストする側 / For testers:** 組織Driveチャネルを設定済みなら、`package_release.py --test`（§7c）でこの pre-release を組織の `config.toml` と一緒にパッケージし、メニューの「Update to Test Release...」から取得させるのが簡単です。組織Driveを使わない場合は、GitHub の Releases ページから該当バージョンの ZIP を手動でダウンロードし、既存インストールの上に展開してください（§7a・修復手順と同じ要領）。

**本番への昇格 / Promoting to production:** 検証OKになったら、GitHub の当該リリースを編集し、「Set as a pre-release」のチェックを外して保存するだけです。**再ビルド・再タグは不要** — 検証したのと全く同じバイナリがそのまま本番配信されます。以降 `/releases/latest` はこのタグを返すようになるので、「Update to Latest...」で確認したユーザー・`package_release.py --prod` を実行した組織へ、そのまま配信されます。

> タグ名がそのまま（例: `v0.0.22-rc1`）本番リリースとして残ることに違和感がある場合は、代わりに検証後もう一度クリーンな `vX.Y.Z` タグを打って再ビルドする運用でも構いません。ただしその場合は「テストしたバイナリ」と「実際に配信するバイナリ」が別物（同じソースからの再ビルド）になる点に注意してください。

```bash
# リリース一覧 / Release list
open https://github.com/kh813/agent-deck/releases
```

#### Windows コード署名（SignPath Foundation）/ Windows Code Signing (SignPath Foundation)

`.github/workflows/release.yml` は、OSS 向け無料コード署名サービス **SignPath Foundation** による `agent-deck.exe` の Authenticode 署名に対応しています。**安定版タグ（`vX.Y.Z`）のみ署名対象**とし、`vX.Y.Z-rc1` 等の pre-release タグではスキップします（SignPath Foundation には手動承認の手間と年間署名回数・容量のクォータがあるため）。また、GitHub Secrets が未設定の間も自動的にスキップされるため、申請完了前でもリリースビルド自体は従来どおり動作します。

`.github/workflows/release.yml` supports Authenticode signing of `agent-deck.exe` via **SignPath Foundation** (free for open-source projects). Signing runs on **stable tags (`vX.Y.Z`) only** and is skipped on pre-release tags like `vX.Y.Z-rc1` (to avoid manual approval overhead and preserve yearly SignPath quotas during RC iterations). Until the GitHub Secrets below are configured, signing is also skipped cleanly so release builds keep working during onboarding.

> **本番リリース時の注意 / Note when shipping production:** SignPath 導入後は、pre-release（`-rcN`）の「Set as a pre-release」チェックを外すだけの昇格だと未署名のバイナリが本番配信されてしまいます。RC で動作確認が終わったら、本番用にクリーンな安定版タグ（例: `v0.3.7`）を切って push し、署名付きバイナリで公開してください。

**有効化手順 / Onboarding Steps:**

1. `README.md` の Code Signing Policy を `main` にプッシュした状態で、[SignPath Foundation](https://signpath.org/) から OSS プランを申請する（対象リポジトリ: `https://github.com/kh813/agent-deck`）。
2. 審査通過後、SignPath 管理画面で以下を設定する：
   - **Trusted Build System:** GitHub Actions（`kh813/agent-deck`、ワークフロー `.github/workflows/release.yml`）
   - **Project:** slug `agent-deck`
   - **Signing Policy:** `release-signing`（Approver にメンテナを指定）
   - **Artifact Configuration:** `actions/upload-artifact` が作る ZIP 内の `agent-deck.exe` に Authenticode 署名する設定（例）：
     ```xml
     <?xml version="1.0" encoding="utf-8" ?>
     <artifact-configuration xmlns="http://signpath.io/artifact-configuration/v1">
       <zip-file>
         <pe-file-set>
           <include path="agent-deck.exe" />
           <for-each>
             <authenticode-sign />
           </for-each>
         </pe-file-set>
       </zip-file>
     </artifact-configuration>
     ```
   - **API Token:** CI Submit 用ユーザーを作成してトークンを発行
3. GitHub リポジトリの **Settings → Secrets and variables → Actions** に以下を登録する：
   - **Secrets（必須 / Required）:**
     - `SIGNPATH_API_TOKEN` — SignPath の API トークン
     - `SIGNPATH_ORGANIZATION_ID` — SignPath の Organization ID（Variables 側でも可）
   - **Variables（任意 / Optional — 既定値から変える場合のみ）:**
     - `SIGNPATH_PROJECT_SLUG`（既定: `agent-deck`）
     - `SIGNPATH_SIGNING_POLICY_SLUG`（既定: `release-signing`）
     - `SIGNPATH_ARTIFACT_CONFIGURATION_SLUG`（既定: 空＝ポリシー既定を使用）
4. 次回の安定版タグ（`vX.Y.Z`）push 時から、署名リクエスト送信 → 承認待ち（最大 10 分）→ `Get-AuthenticodeSignature` 検証 → 署名済み `agent-deck.exe` の ZIP 梱包が自動で実行されます。

---

## 5. 設定ファイル / Configuration File

```bash
cp config/config.toml.template config.toml
# エディタで開いて組織固有の値を埋める
# Open in an editor and fill in your org-specific values
```

| セクション / Section | キー / Key | 説明 / Description |
|---|---|---|
| `[oauth]` | `client_id` / `client_secret` | GCP OAuth2 クレデンシャル |
| `[drive]` | `catalog_folder_id` / `catalog_url` / `catalog_file_id` | スキルカタログ（Drive）関連 |
| `[drive]` | `org_release_test_file_id` / `org_release_prod_file_id` | 組織内配布ZIP（`package_release.py` がアップロード。§7c）。設定するとメニューの「Update」に組織内チャネルが出現し、GitHub直取得は隠れる（§4） |
| `[oauth]` | `project_id`（任意） | `gws`（§15）の `client_secret.json` に必要な `project_id` を埋めるためだけの値。Google 側の検証は無いのでプレースホルダで可 |
| `[gws]` | `enabled` | Google Workspace CLI `gws`（Gmail/Drive/Calendar/Docs/Sheets、§15）の有効化。`[oauth]` のクライアントを流用するため追加クレデンシャル不要。デフォルト `false` |
| `[company]`（任意 / optional） | `domain` / `portal_url` / その他組織スキルが読むキー（`config.COMPANY`）/ other keys org skills read (`config.COMPANY`) | 公開版のテンプレートには**宣言されていない**。組織向け `config.toml` がこのセクションを上乗せするオーバーレイという位置づけ |
| `[template]` | `name` / `url` | 組織配布スキルが使うテンプレート（§8）/ template used by org-distributed skills (§8) |
| `[user]` | `email` | 手動設定のみ。OAuth（Drive/Calendar 等）の `login_hint` として使われる。省略可 — 未設定でも各 OAuth フロー自体のアカウント選択画面で認証できる。ブラウザ自動化系スキルだけは別ロジック（`common.py` の `get_email_account()`）で OS ログイン名 + `[company].domain` から自動判定するフォールバックを持つ |
| `[notifications]` | `chat_webhook_url` | Google Chat 通知（`notify-chat` スキルが設定を案内） |

`config/__init__.py` が `tomllib`（Python 3.11+ 標準）または `tomli`（バックポート）で `config.toml` を読み込みます。

---

## 6. Google Cloud API の設定 / Google Cloud API Setup

| API | 用途 / Purpose |
|-----|----------------|
| Google Drive API | スキルカタログの同期・公開（`skills_catalog.py`）/ Skill catalog sync & publish |
| Google Calendar API / Tasks API | `/daily-schedule` |
| Gmail API / Docs API / Sheets API | Google Workspace CLI `gws`（§15、`[gws] enabled`）を有効化する場合のみ必要。同じ GCP プロジェクト・同じ `[oauth]` クライアントで有効化する |

| スコープ / Scope | 用途 / Purpose | トークンファイル / Token file |
|-----------------|----------------|-------------------------------|
| `drive` (読み書き / read-write) | カタログ同期・公開・PPTXテンプレート取得・config/secretのバックアップ復元・組織内配布ZIPの作成/アップロード・組織内Driveチャネルからの自己更新（`skills_catalog.py` / `drive_upload.py` / `drive_migrator.py` / `backup_config.py` / `restore_config.py` / `package_release.py` / `self_update.py` の `--drive-file-id` 経路） | `~/.gemini/agent_ui_library_token.json` |
| `calendar.readonly` / `tasks.readonly` | カレンダー・タスク読み取り（`gcalendar.py`） | `~/.gemini/agent_ui_calendar_token.json` |
| Gmail / Drive / Calendar / Docs / Sheets の各スコープ | `gws`（§15）が `gws auth login` 時にユーザーが選んだサービス分だけ要求する | `gws` 自身が `~/.config/gws/` で管理（このリポジトリの `~/.gemini/agent_ui_*_token.json` とは別） |

> 全ての `drive` フルスコープ利用箇所が同一のトークンファイルを共有するよう統一済みです（旧: `backup_config.py`/`restore_config.py` のみ `agent_deck_library_token.json` という別名を使っており、`skill-catalog` 等で認可済みでも別途ブラウザ認可が要求される不整合があったが解消済み）。

新しい Google API を追加する場合: (1) GCP コンソールで有効化 (2) 対応スクリプトの `SCOPES` に追加 (3) 既存トークンにスコープが無ければ次回実行時に自動で再認証されます。

> **OAuth 同意画面の公開ステータスに注意 / Watch the OAuth consent screen publishing status:** `drive`（フル読み書き）は Google 側で「制限付き（restricted）」スコープに分類されます。同意画面を「テスト」ステータスのまま運用する場合、テストユーザーとして個別登録したアカウントしか認可できず（上限100人）、かつ未検証アプリが発行するリフレッシュトークンは7日で失効し、期限が切れると全員が再認可を求められます。全社展開する場合は同意画面を「本番」に公開する（Google のアプリ検証が必要になることがある）か、少なくとも対象ユーザー全員をテストユーザーとして登録してください。**Gmail のスコープ（特に送信・下書き作成系）も同様に「制限付き」に分類されるため、`gws`（§15）を有効化する場合はこの制約がさらに強く効きます** — 全社展開前に同意画面のステータスと対象スコープを確認してください。

---

## 7. 配布・バックアップ手順 / Distribution & Backup

### 7a. 新規インストール / New Installs

新規に agent-deck を導入するメンバーの手順は、以下の3ステップのみです：

The procedure for a new team member is just three steps:

1. `kh813/agent-deck` の GitHub Releases から `agent-deck-mac.zip` / `agent-deck-win.zip` を直接ダウンロード
2. 組織向け `config.toml`（§5 の手順で作成したもの）をプロジェクトルートに配置
3. `agent-deck.app` / `agent-deck.exe` をダブルクリック

これで起動前処理（`agent-deck.sh` / `preflight.ps1` → `preflight.py`）→ venv 構築 → skill-catalog sync（組織固有スキル自動導入）→ スキルビルドまで、公開リポジトリのコードだけで完了します。ZIP は実行時生成ディレクトリ（`venv/`、`.gemini/skills/` 等）を含まないため、初回起動時に自動生成されます。

This completes venv setup → skill-catalog sync (auto-pulling org-specific skills) → skills built, using only the public repo's own code. The ZIP doesn't include runtime-generated directories (`venv/`, `.gemini/skills/`, etc.) — those are created automatically on first launch.

> ステップ1・2をまとめたい場合は、`config.toml` 同梱済みの組織内配布ZIP（§7c）をGoogle Driveから配ってもよい — その場合ステップ2（`config.toml` を別途配置）は不要になります。
> To collapse steps 1–2 into one, distribute the config-bundled internal ZIP (§7c) from Google Drive instead — step 2 (placing `config.toml` separately) becomes unnecessary.

### 7b. 設定・秘匿情報のバックアップ / Config & Secret Backup

`config.toml`・`client_secret_*.json`・`docs/` は git 管理外のため、このディレクトリが失われると復元できません。`python/scripts/tools/backup_config.py` が、これらを ZIP 化して組織の Google Drive にアップロードします（既存ファイルを上書き更新）。

`config.toml`, `client_secret_*.json`, and `docs/` are all git-excluded — if this directory is ever lost, they can't be recovered from git. `python/scripts/tools/backup_config.py` zips these up and uploads them to the org's Google Drive (updating the existing file in place).

```bash
python3 python/scripts/tools/backup_config.py
```

アップロード先は `config.toml` の `[drive].config_backup_file_id` で指定します（§5・`config/config.toml.template` 参照）。設定・秘匿情報を変更したときは、このスクリプトを再実行してバックアップを最新化してください。

The upload target is set via `[drive].config_backup_file_id` in `config.toml` (see §5 and `config/config.toml.template`). Re-run this script whenever config/secrets change, to keep the backup current.

#### 復元 / Restore

`python/scripts/tools/restore_config.py` が対の復元スクリプトです。上書きされる既存ファイルは黙って消さず、`<ファイル名>.bak-<タイムスタンプ>` にリネームしてから展開します。

`python/scripts/tools/restore_config.py` is the counterpart restore script. Any existing file it would overwrite is renamed aside to `<name>.bak-<timestamp>` first, never silently clobbered.

**既に動く `config.toml` があるマシン（バックアップの再同期など）/ On a machine that already has a working config.toml (e.g. re-syncing the latest backup):**

```bash
python3 python/scripts/tools/restore_config.py
```

**まっさらな新規マシン（`config.toml` が無い）/ On a genuinely fresh machine (no config.toml yet):**

`config.toml` 自体が無いと、そこに書かれた OAuth クレデンシャルを使う Drive API 呼び出しができません（鶏と卵の関係）。まずブラウザで（既存の組織アカウントの Drive アクセス権のみで、OAuth 設定不要）ZIP を手動ダウンロードし、このスクリプトにパスを渡してください：

Without `config.toml` itself, there's no OAuth credential to call the Drive API with (a chicken-and-egg problem). Instead, download the ZIP manually via a browser first (using just the org account's existing Drive access — no OAuth setup needed), then point this script at it:

```bash
python3 python/scripts/tools/restore_config.py --zip ~/Downloads/agent-deck-config.zip
```

### 7c. 組織内配布ZIPの作成・アップデート配信 / Building the Internal Distribution ZIP & Serving Updates

`python/scripts/tools/package_release.py` が、`kh813/agent-deck` の公開GitHubビルド（mac/win両方）に、この作業ディレクトリ自身の `config.toml` をマージして再ZIP化し、組織のGoogle Driveにアップロードします。§4の「組織Driveチャネル」（メニューの「Update to Latest/Test」）が実際に取得しにいくのはこのZIPです。

`AGENTS.md`（agy用プロジェクト指示、§15）と、中身が `@AGENTS.md` だけの `CLAUDE.md` スタブは、この段階では一切マージされません — どちらも機密情報を含まない公開・git管理下のファイルとして `release.yml` が公開GitHub ZIP自体に既に焼き込んでいるため、`package_release.py` がダウンロード・マージするその公開ZIPにそのまま乗ってきます（実機で動作確認済み — agy は `AGENTS.md` を単体でも自動検出、`@`-import も両対応。展開後のフォルダを Claude Code で開くと、その `CLAUDE.md` スタブ経由で同じ指示が読み込まれます）。

`AGENTS.md`/`CLAUDE.md` are not merged at this stage at all — as public, secret-free, git-tracked files, `release.yml` already bakes both directly into the public GitHub ZIP, so they simply ride along through the download-and-merge `package_release.py` does for `config.toml` (confirmed working for real — agy both auto-discovers a bare `AGENTS.md` and resolves `@`-imports; opening the extracted folder with Claude Code picks up the same instructions via that `CLAUDE.md` stub).

**共通スキルの同梱（2026-11-25〜）/ Bundled common skills:** 実行時点で Drive カタログの `_default/` にある共通スキルを `python/skills-catalog/<name>/` に、同期の管理表 `.catalog-sync-manifest`（Drive の更新日時つき）と一緒に同梱します。新規インストールはオフライン・Google 未ログインでも最初から共通スキルを使え、起動時の `skills_catalog.py sync` はこれを「同期で入れたもの」として扱うため再ダウンロードせず、`_default/` 側の更新・削除も従来どおり各端末に反映されます。`_default/` からスキルを外したら、次の配布 ZIP からも自動で消えます（ZIP を作り直すだけでよい）。同梱しない場合は `--no-catalog-skills`。0.1.x の旧配置（同期済みスキルが `skills-personal/` にある）から乗り換える端末では、強制アップデートスクリプトとアプリの移行処理が、同梱分と重複する旧コピーを削除します。

At packaging time, the catalog's current `_default/` skills are written to `python/skills-catalog/<name>/` along with the sync manifest (`.catalog-sync-manifest`, with Drive modifiedTimes). Fresh installs get them immediately — offline, before any Google sign-in — and the runtime `skills_catalog.py sync` treats them as its own installs (no re-download; later updates/removals in `_default/` still propagate). Removing a skill from `_default/` drops it from the next ZIP automatically. Skip with `--no-catalog-skills`. For installs migrating from the 0.1.x layout (synced skills under `skills-personal/`), the migration script and the app's own migration step delete the legacy copies duplicated by the bundle.

```bash
python3 python/scripts/tools/package_release.py --test   # 最新のGitHub pre-release + config.toml を org_release_test_file_id へ
python3 python/scripts/tools/package_release.py --prod   # 最新のGitHub安定版      + config.toml を org_release_prod_file_id へ
```

- チャンネル解決は `self_update.py` と共通（`--test` = 最新pre-release、`--prod` = `/releases/latest`）
- マージ後のmacバンドルは `codesign --force --deep --sign -` で再署名し、直後に `codesign --verify --deep --strict` で検証（失敗時はZIP化・アップロードの前に中断 — §4のGitHubチャネルと同じゲート）
- アップロード先のDriveファイルIDは `config.toml` の `[drive] org_release_test_file_id` / `org_release_prod_file_id`
- 出力ZIPは公開ZIPと同じフラットな構造（ラップフォルダなし）なので、README/user_guide.md の展開手順がそのまま使えます

Channel resolution is shared with `self_update.py` (`--test` = newest pre-release, `--prod` = `/releases/latest`). The merged mac bundle is re-signed (`codesign --force --deep --sign -`) and immediately verified (`codesign --verify --deep --strict`) — aborting before packaging/upload on failure, the same gate as the GitHub channel in §4. Upload targets come from `config.toml`'s `[drive] org_release_test_file_id`/`org_release_prod_file_id`. The output ZIP matches the public ZIP's own flat layout (no wrapper folder), so README/user_guide.md's extraction steps apply unchanged.

**`--prod` を実行する前に**、その時点で `/releases/latest` が指す版を実際に配布したいか確認してください — 未検証のpre-releaseを本番導線に乗せてしまわないよう、`--prod` は常に安定版タグだけを取得します。

**Before running `--prod`**, confirm you actually want to ship whatever `/releases/latest` currently points at — `--prod` only ever fetches a stable tag, so it can't accidentally push out an unverified pre-release.

---

## 8. 組織配布スキルが使うファイル・設定 / Files and Settings Used by Org-Distributed Skills

組織固有のスキル（社内システムの操作、組織テンプレートを使ったスライド生成など）は、この公開リポジトリには含めず、スキルカタログ（`_default/`）から配布します（§2）。こうしたスキルが使う設定は組織の `config.toml` に置き、スキル自身が読みます。
Org-specific skills (driving internal systems, generating slides from an org template, etc.) are not in this public repository; they're distributed from the skill catalog's `_default/` (§2). Settings they need live in the org's own `config.toml`, read by the skills themselves.

- **`[company]`**: 公開版のテンプレートには宣言しない、組織向けの上乗せセクション（§5）。スキルからは `config.COMPANY`（dict）で任意のキーを読めます。 / An org-only overlay section (§5), not declared in the public template; skills read any key via `config.COMPANY` (a dict).
- **`[template]`**: テンプレートファイル（PPTX 等）をスキルが初回実行時に Drive から取得する場合の `name` / `url`。 / `name` / `url` of a template file (e.g. PPTX) a skill downloads from Drive on first run.
- **自動化アクション / Automation actions**: スキルの `scripts/automate.json` で `automate.py <action>` を登録します（§16 参照、`setup test` の dry-run 対象にもなる）。 / A skill's `scripts/automate.json` registers `automate.py <action>` entries (see §16; they also become `setup test` dry-run targets).

**テンプレート URL を変更したとき / When a template URL changes:**

1. 組織の `config.toml` の `[template]` を更新（§5・§7a）— 新規インストールはこのファイルから直接読みます / Update `[template]` in the org's `config.toml` (§5, §7a); new installs read it directly.
2. ファイル名が変わらない場合、既存ユーザーの `files/` にある旧テンプレートは自動では置き換わりません。旧ファイルを削除してからスキルを実行するよう案内してください。 / If the file name stays the same, the old copy in existing users' `files/` isn't replaced automatically; ask them to delete it, then run the skill.

**Drive でのテンプレート保存形式と容量制限 / Template format and size on Drive:** ネイティブ PPTX ファイルなら容量制限なし。Google スライド形式のまま保存すると `exportSizeLimitExceeded`（約10MB）で失敗するため、10MB を超えるテンプレートは **ファイル → ダウンロード → Microsoft PowerPoint (.pptx)** で書き出し、Drive に通常ファイルとしてアップロードしてください。 / Native PPTX files have no limit; a Google Slides file over ~10MB fails with `exportSizeLimitExceeded`, so export it as .pptx and upload that as a regular file.

---

## 9. 主要技術 / Key Technologies

| コンポーネント / Component | 技術 / Technology |
|---------------------------|-------------------|
| AIエージェント / AI Agent | Antigravity CLI (`agy`)（設定ディレクトリ名は歴史的経緯で `.gemini/` のまま） |
| デスクトップランチャー / Desktop launcher | Tauri（Rust）— `kh813/agent-deck` |
| スキル形式 / Skill format | Markdown (`SKILL.md`) を ZIP に格納（`.skill`） |
| スキルカタログ / Skill catalog | Google Drive（`_default/` フォルダの自動同期 + 個人カタログの手動 download/upload） |
| 自己更新 / Self-update | GitHub Releases API（`self_update.py`） |
| スライド生成 / Slide generation | Marp CLI + python-pptx |
| 図表生成 / Diagram generation | Mermaid（`diagram-generator` スキル）— Playwright + Chromium でオフラインレンダリング、Node.js/mermaid-cli 不要 |
| ブラウザ自動化 / Browser automation | Playwright（スクリプト）+ Playwright MCP（自然言語） |
| Google Workspace CLI | `gws`（非公式 OSS、§15）— Gmail/Drive/Calendar/Docs/Sheets をコマンドラインで操作。オプトイン |
| セットアップスクリプト / Setup scripting | Python 3（クロスプラットフォーム）、Windows は追加で Batch/PowerShell |

---

## 10. ファイルエンコーディングの制約 / File Encoding Constraints

### すべての .bat ファイル — Shift-JIS / CR+LF 必須

プロジェクト内の **すべての `.bat` ファイル** は **Shift-JIS（CP932）エンコーディング・CR+LF 改行** で保存しなければなりません。日本語版 Windows は BAT ファイルをシステムコードページ（CP932）で読み込むため、UTF-8 や LF のみの改行で保存すると文字化けや `set` コマンドの誤認識が発生します。

対象ファイル（現在存在するもの）/ Affected files (currently existing):
- `agent-deck.bat`（プロジェクトルート）
- `python/scripts/setup/build-skills.bat`
- `python/scripts/setup/setup.bat`
- `python/scripts/automation/automate.bat`

> ⚠️ macOS/Linux 上での編集・コミット・チェックアウトで、git の `core.autocrlf` により改行が LF に変換される場合があります。`.gitattributes` に `*.bat eol=crlf` を設定し、git が自動で維持するようにしています。

```bash
# 改行コードの確認（CRLF であること）
file agent-deck.bat python/scripts/setup/preflight.ps1
```

> **`preflight.ps1` は ASCII のみ・CR+LF（2026-12〜）** — Windows PowerShell 5.1 は BOM の無い .ps1 を ANSI コードページ（日本語版では CP932）で読むため、日本語などの非 ASCII 文字を書かないこと（日英メッセージは `messages/*.txt` に置き、UTF-8 として読んで表示）。スクリプト自身がコンソールを UTF-8 に切り替え、終了時に元に戻します。`python/tests/test_preflight_ps1.py` がガードし、Windows CI では実際に実行して、UTF-8 の出力・壊れた venv の退避・`--` を含む引数の受け渡しを確認しています。

> **`.bat` への `chcp` 追加は禁止（実インシデント。当時の `preflight.bat`。いまは UTF-8 化を preflight.ps1 が担当）** — 文字化け対策として `chcp 65001` を追加したところ、Windows 実機で "... was unexpected at this time." という cmd.exe パーサエラーが発生し、スクリプトそのものが動かなくなった。原因はスクリプト内の生 UTF-8 バイト（日本語 echo）と、コードページ切り替えのタイミングが cmd.exe のパーサを混乱させたためと推定。**確定済みの安全な修正は Python 側（`setup.py`/`auth.py`/`skills_catalog.py` の `sys.stdout.reconfigure`）のみ** — `.bat` 側の `chcp` は再度追加しないこと（`python/tests/test_windows_utf8.py::TestPreflightBatDoesNotSetCodepage` がリグレッションガード）。同様に、`preflight.bat` の複数行括弧ブロック（`if (...) else (...)`）に `goto`/パイプを混在させるのも避けること — cmd.exe の解析を混乱させ、非ASCIIとは無関係の構文エラーを引き起こしたことがある（`TestPreflightBatHasNoMultilineParenBlocks` がガード）。

---

## 11. テストスイート / Test Suite

`python/tests/` にユニット・リグレッションテストを収録。配布物には含まれません。

```bash
pytest python/tests/ -v
cd src-tauri && cargo test --lib
```

| ファイル / File | 対象 / Target |
|---|---|
| `test_self_update.py` | `self_update.py`（atomic swap、マーカー検証、Windows ロック済み exe のリネーム退避、組織リブランド対応、等） |
| `test_preflight_ps1.py` | Windows の起動前処理 `preflight.ps1`: ASCII+CRLF、コンソールの UTF-8 化と復元、`-ExecutionPolicy Bypass` での起動、`agent-deck.bat` が転送するだけであること、リリース ZIP の直下に `preflight.*` が無いこと。Windows CI では実際に実行（初回セットアップ・UTF-8 出力・壊れた venv の退避・失敗メッセージ・`--` を含む引数） |
| `test_cli_mode.py` | CLI モード（`agent-deck.sh --cli` → `preflight.py`）: 引数の扱い、GUI と同じ起動引数・環境変数、`install_commands.json` の写しの一致、カタログのロジック（`skillCatalog.ts` と同じ規則）、キー操作を流し込んだカタログ画面の動作 |
| `test_windows_utf8.py` | Windows での UTF-8 stdout/stderr 再設定（CP932/CP1252 文字化け・クラッシュ対策）、全 `.bat` ファイルの ASCII+CRLF チェック、`agent-deck.bat` に `chcp`/複数行括弧ブロックが無いことのリグレッションガード、`release.yml` の zip 化ステップが `messages/` を含むことの検証 |
| `test_file_encoding_policy.py` | `python/scripts/**/*.py` を AST スキャンし、非ASCII文字列を `print()` しているファイルに Windows 用ガードが入っていることを検証 |
| `test_skill_build.py` | スキルのビルド・インストールフロー |
| `test_skills_catalog_sync.py` | `skills_catalog.py` のカタログ同期 |
| `test_config_notifications.py` | 設定・通知系 |
| `test_drive_download.py` / `test_drive_migrator.py` | Drive 連携 |
| `test_markitdown_convert.py` / `test_rename_files.py` | 各スキルのロジック |
| `test_agy_scheduler.py` / `test_agy_scheduled_prompt.py` / `test_automate_dispatch.py` / `test_gcalendar.py` / `test_notify_chat.py` | 自動化・通知系（定期実行の `--engine agy\|claude` を含む） |
| `test_install_skills_claude.py` / `test_claude_settings.py` / `test_agents_md_engines.py` | Claude Code 対応（`.claude/skills/` へのインストール、許可設定の生成、`AGENTS.md` のエンジン共通化） |
| `test_skills_lock.py` / `test_build_skills_ps1.py` | スキル再ビルドの排他（実プロセスでの同時実行・タイムアウト・強制終了時の解放、3並列 `skills rebuild` の E2E）と、`build-skills.ps1` の実行（PowerShell がある環境のみ） |
| `test_skill_path_render.py` | インストール時のスクリプトパス絶対化（`render_skill_md()`）と、それに合わせた agy ポリシー・Claude 許可ルール |

Rust 側（`src-tauri/`）のテストは PTY・pre-launch コマンドなど、ランチャー本体の挙動をカバーします（Claude Code の実出力を使ったプロンプト検出、PATH への `~/.local/bin` 追加、`${PROJECT_ROOT}` 展開、エンジン別の更新チェック等を含む）。フロントエンドは `npx vitest run`（`src/lib/*.test.ts`、エンジン自動選択を含む）。

`.github/workflows/test.yml` が main への push ごとに **macOS と Windows の両方**で vitest・tsc・pytest・cargo test を実行します。OS 依存の挙動（ファイルロック、PowerShell、文字コード等）は手動確認ではなくここで検証し、タグはテストが緑のコミットからのみ切ってください。
`.github/workflows/test.yml` runs vitest, tsc, pytest and cargo test on **both macOS and Windows** for every push to main. OS-specific behavior is verified there rather than by hand; only tag a commit whose test run is green.

---

## 12. トラブルシューティング / Troubleshooting

### エラーログ / Error Log

**場所 / Location:** `tmp/logs/agent-deck.log`

10 MB を超えると `agent-deck.log.1` にバックアップしてから新しいファイルを作成します。問題発生時はこのファイルの提供を依頼してください（メールアドレスやファイルパスを含む場合があります）。

### スキルカタログインデックスの修復 / Repairing the Skill Catalog Index

```bash
python3 python/scripts/setup/skills_catalog.py update-index
```

Drive をフルスキャンしてインデックスを一から再作成します。

### カタログ共有ファイルの自動修復 / Self-Healing Catalog File

Drive 上の共有カタログファイル（`skill-catalog.md`）が誤って削除された場合、次回の `upload`/`delete`/`change-owner` 実行時に自動で再作成され、新しいファイル ID が `config.toml` の `catalog_file_id` に自動書き込みされます。表示されたメッセージに従い、`config/config.toml.template`（および §5b・§7a の社内配布用 `config.toml`）を新しい ID に手動更新してください。

### Windows で .exe が起動後すぐ消える / .exe disappears right after launch on Windows

2026-07-19 以前の既知バグ: `install_agent_ui.py`／`self_update.py` の双方が、実行中の exe を `unlink()` してから同じパスに新しい exe を作成しようとしていました。Windows は実行中の exe の delete/rename は許可しますが（OS ローダーが `FILE_SHARE_DELETE` で開くため）、同じパスへの再作成は最後のハンドルが閉じる（＝再起動する）までできません。両方とも「削除ではなくリネーム退避」方式に修正済みです。もし同様の症状（更新後にプロジェクトルートに exe が存在しない）を見つけたら、まずこのパターンを疑ってください。

Known bug (fixed 2026-07-19): both `install_agent_ui.py` and `self_update.py` used to `unlink()` the running exe, then try to create a new file at the same path. Windows allows deleting/renaming a running exe but won't let you recreate one at that exact path until the last handle closes (i.e. until restart). Both are now fixed to rename the old exe aside instead of deleting it. If you see the exe missing from the project root right after an update, suspect this pattern first.

### 「このフォルダを信頼する」確認が毎回出る（macOS）/ Repeated "trust this folder" prompt (macOS)

**原因（実機で確認済み）:** `agent-deck.app` に quarantine 属性が付いたまま直接ダブルクリックすると、macOS の App Translocation により `/private/var/folders/.../AppTranslocation/<ランダムID>/d/` という**毎回変わるパス**からアプリが実行されます。agy の「このフォルダを信頼する」記憶はパス単位（`~/.gemini/trustedFolders.json`）なので、パスが毎回変わると確認ダイアログが何度でも再表示されます。過去にこの問題を自動で回避するコードは存在したことがなく、README.md には以前から手動での `xattr -cr` 回避策のみが記載されていました。

**修正（2026-08-14）:** ZIP に `Initial_setup_for_Mac.command`（`agent-deck.app` と同階層）を同梱し、初回だけこれをダブルクリックして起動する運用に変更しました（`.github/workflows/release.yml` の macOS zip ステップ参照）。中身は `xattr -cr ./agent-deck.app && open ./agent-deck.app` のみ — 起動前に quarantine を解除するため、App Translocation が発生せず、作業ディレクトリも安定します。一度実行すれば `agent-deck.app` 自体の quarantine が解除済みになるため、2回目以降は `agent-deck.app` を直接ダブルクリックするだけで良く、実行後は自身を `tmp/` フォルダへ移動してメインフォルダに残り続けないようにしています。Windows 版ZIP には最初から同梱していませんが、`package_release.py` が mac/win 両ZIPをマージする社内配布ZIPでは（§7c）Windows 環境にもこのファイルが紛れ込むため、起動前処理（現在は `preflight.py`）が起動のたびに削除するようにしています。

**Root cause (confirmed for real):** double-clicking `agent-deck.app` directly while it still carries the quarantine attribute triggers macOS App Translocation, which runs it from `/private/var/folders/.../AppTranslocation/<random-ID>/d/` — a path that changes on every launch. agy's "trust this folder" memory (`~/.gemini/trustedFolders.json`) is keyed by path, so a different path every time means the prompt never stops reappearing. No code ever automated a workaround for this; README.md only ever documented a manual `xattr -cr` step.

**Fix (2026-08-14):** the ZIP now bundles `Initial_setup_for_Mac.command` (sibling to `agent-deck.app`) to double-click once on first launch — see the macOS zip step in `.github/workflows/release.yml`. It's just `xattr -cr ./agent-deck.app && open ./agent-deck.app`, clearing quarantine before the app ever runs, so App Translocation never triggers and the working directory stays stable. Once run, `agent-deck.app` itself is no longer quarantined, so subsequent launches can just double-click it directly — the script moves itself into `tmp/` afterward so it doesn't linger in the main folder. It's never added to the Windows-only GitHub zip, but `package_release.py`'s org-Drive distribution (§7c) merges both platform zips together, so it can still end up in a Windows install that way -- the pre-launch checks (now `preflight.py`) delete it on every launch to clean that up.

---

## 13. ユーザー入力の設計 / Designing User Input in Skills

### `ask_user` ツールとは / What is the `ask_user` tool

Antigravity CLI に組み込まれた `ask_user` ツールを使うと、テキスト出力で質問するかわりに、スタイルされたダイアログでユーザーへの入力要求を表示できます。「Answer Questions」ヘッダー付きの明るいボックスが表示され、視認性が高く、Esc でキャンセルもできます。

The `ask_user` tool is built into Antigravity CLI. Instead of asking questions via plain text output, it displays a styled dialog box with an "Answer Questions" header, and allows canceling with Esc.

**AGENTS.md のグローバルルール:** 「ユーザーへの入力要求は必ず `ask_user` ツールを使用すること」を記載。SKILL.md 側でも呼び出し例を明示することで、モデルが確実に従います。

### `ask_user` パラメーター詳細 / Parameter Reference

ツール名 / Tool name: **`ask_user`** ／ パラメーター: `questions`（配列、必須）— 1〜4件

| フィールド / Field | 型 / Type | 必須 / Required | 説明 / Description |
|---|---|---|---|
| `question` | string | ✓ | 質問本文（複数行可） |
| `header` | string | ✓ | タグとして表示される短いラベル（最大16文字） |
| `type` | string | — | 質問種別（省略時: `"choice"`） |
| `options` | array | `"choice"` のとき必須 | 2〜4択の選択肢 |
| `multiSelect` | boolean | — | `"choice"` で複数選択を許可 |
| `placeholder` | string | — | テキスト入力のヒント |

| `type` | 用途 / Use case |
|---|---|
| `"text"` | 自由記述 |
| `"choice"` | 2〜4択の選択 |
| `"yesno"` | Yes / No 確認 |

`options` の各オブジェクトは `label`（表示テキスト）と `description`（補足説明）を必須で持ちます。戻り値はモデルに JSON 文字列として返されます（`{"answers": {"0": "回答"}}`）。

#### 使用例 / Usage examples

**テキスト入力:**
```json
{"questions": [{"header": "Search Topic", "question": "検索キーワードを入力してください。\nEnter a search keyword.", "type": "text", "placeholder": "e.g., Expense reimbursement"}]}
```

**選択肢:**
```json
{"questions": [{"header": "Conflict", "question": "同名ファイルが存在します。どうしますか？", "type": "choice", "options": [{"label": "上書き", "description": "既存ファイルを上書きする"}, {"label": "スキップ", "description": "既存ファイルを保持する"}]}]}
```

**Yes/No 確認:**
```json
{"questions": [{"header": "Confirm", "question": "このまま実行しますか？", "type": "yesno"}]}
```

### 他の Agent AI で SKILL.md を実行する場合 / Running SKILL.md on Other Agent AIs

`SKILL.md` は Markdown 形式の指示書であるため、Antigravity CLI 以外のエージェント（Claude Code や OpenAI Codex 等）でも原則として読み込んで実行できます。
`agent-deck` ではマルチエンジン対応を導入しており、システムパスにインストールされているこれら他エージェントを自動検出し、動作エンジンとして直接切り替えて使用することができます。

#### ⚙️ 他エンジン使用時の仕組み / How Non-Agy Engines Work
* **自動メタプロンプト注入 (Metaprompt Injection)**: `agy` 以外のエンジン（`claude` や `codex`）でセッションを開始した際、フロントエンドは選択された作業ディレクトリ内の `SKILL.md` を読み込み、セッション開始時に**最初のシステムメッセージ（メタプロンプト）として自動的に注入**します。これにより、汎用自律エージェントに対して一連のタスク指示を漏れなく伝えることができます。
* **プロンプト検出 (Prompt Detection)**: `pty.rs` の `detect_prompts` が各エンジンの出力を監視し、確認プロンプトをアプリ上のボタンに変換します。Claude Code（2.1 系で実機確認）について:
  * Claude Code は単語間の空白を空白文字ではなくカーソル列移動（`ESC[<n>G`）で描画するため、`strip_ansi_rust` はこれを空白に置き換えてから照合します。
  * フォルダ信頼確認は agy では「Yes, I trust this folder」が先頭、Claude Code では「No, exit」が先頭（既定選択）と並びが逆です。そのため選択肢は画面上の出現順に並べ、各ボタンが送るキー（↓ × 位置 + Enter）を `PtyPromptPayload.inputs` として位置ベースで返します（ラベル文字列での推測はしません）。
  * 実行・編集・作成の許可確認（`Do you want to proceed?` / `Do you want to make this edit to …?` + `1. Yes  2. …  N. No` + `Esc to cancel`）は番号付きメニューとして汎用的に解析します。
* **Prompt detection:** `pty.rs`'s `detect_prompts` watches each engine's output and turns confirmation prompts into in-app buttons. For Claude Code (verified against 2.1.x): it draws word gaps as cursor-column moves (`ESC[<n>G`), which `strip_ansi_rust` now turns into spaces before matching; its folder-trust dialog lists "No, exit" first (agy lists "Yes" first), so options are ordered by on-screen position and each button's keys (↓ × index + Enter) are sent via `PtyPromptPayload.inputs` rather than guessed from the label; and its numbered permission menus (`Do you want …?` + `1. Yes … N. No` + `Esc to cancel`) are parsed generically.

#### ⚠️ クロスエージェント用スキルの設計（ポータビリティ） / Portable Skill Design
他エンジンを利用する場合、`agy` 特有の組み込みツール（`ask_user` など）は動作しません（Claude Code では `AskUserQuestion` が相当し、`AGENTS.md` は両方を案内しています。リリース ZIP の `CLAUDE.md` は `@AGENTS.md` だけを含むスタブなので、Claude Code も同じ指示を読みます）。他の自律エージェントでも全く同一にポータブルに動作する `SKILL.md` を作成する際の具体的な注意点や設計原則については、[スキル・ポータビリティ・ガイド](skill_portability_guide.md) を参照してください。

---

## 14. セキュリティ設定 / Security Settings

agent-deck は **三つの層** でエージェントの動作範囲を制限しています（v0.3.0〜）。
agent-deck limits what agents can do in **three layers** (v0.3.0+).

| 層 / Layer | 仕組み / Mechanism | 役割 / Role |
|---|---|---|
| 1. 行動制約 / Instructions | `AGENTS.md`（製品のガードレール） | モデルへのルール。作業フォルダに関係なく必ず渡す: agy は `--add-dir <インストール先>`、Claude Code は `--append-system-prompt`（`agent_config.json`）。/ Rules for the model, always handed over whatever the working folder is. |
| 2. 技術的強制（両エンジン共通）/ Enforcement (both engines) | **ガードフック** `python/scripts/hooks/agent_deck_guard.py`（PreToolUse） | ツール実行の直前に判定し、拒否または確認を求める（下表）。agent-deck が起動したセッション（環境変数 `AGENT_DECK_SESSION_ID`）にだけ作用。/ Decides right before a tool runs; only in sessions agent-deck started. |
| 3. Claude Code の許可設定 / Claude permissions | `.claude/agent-deck-settings.json`（`permissions.allow/deny`、`claude --settings`） | deny は許可モードに関係なく優先。/ Deny rules win in every permission mode. |

### ガードフック / Guard hook

**登録先 / Installed into:** agy は `~/.gemini/config/hooks.json`（`"agent-deck-guard"` を追記。ほかの名前のフックはそのまま残す。壊れた JSON のときは何もしない）、Claude Code は `.claude/agent-deck-settings.json` の `hooks.PreToolUse`。どちらも `setup.py init` / `skills rebuild`（起動時）が行う。agy: merged into the shared hooks file (other hooks kept); Claude: the settings file's `hooks`.

| 操作 / Operation | 判定 / Decision |
|---|---|
| 認証情報・設定（`~/.ssh`、`~/.aws`、`~/.gemini`、`~/.claude`、`~/.config`、`~/Library`、`AppData` 等）の読み書き | **拒否** / deny |
| システムフォルダ（`/etc`、`/System`、`C:\Windows`、`C:\Program Files` 等）への書き込み | **拒否** / deny（`/dev/null`・`NUL` への出力の破棄は除く） |
| agent-deck の保護ファイル（`python/scripts`、`python/skills`、`AGENTS.md`、`config/`、タブ一覧 等）への書き込み | **拒否** / deny |
| **別のタブの作業フォルダ**・別のタブの一時フォルダへの書き込みやシェル操作 | **拒否** / deny |
| 自分の作業フォルダ・インストール先の `files/`・`tmp/`・`python/skills-personal/`・agy のワークスペース以外への書き込み | **確認** / ask（agy は毎回確認の `force_ask`） |
| **ホームフォルダの外の読み取り**（`C:\`、`/var/log`、別ドライブ等。作業フォルダ・インストール先・OS の一時フォルダを除く）— ファイル読み取りツール、およびシェルの読み取り・一覧コマンド（`ls`、`dir`、`cat`、`type`、`Get-ChildItem` 等） | **確認** / ask（v0.3.0〜） |
| ホームフォルダ内（`Downloads`、`Documents` 等）の読み取り | 許可 / allowed（AGENTS.md のとおり） |

フック自身の不具合で作業が止まらないよう、エラー時は判定しません（通常のルールに任せる）。タブ一覧はアプリが `tmp/agent-deck-sessions.json` に書きます。
On its own errors the hook gives no opinion, so a broken hook can't stop every session. The app writes the tab list to `tmp/agent-deck-sessions.json`.

**なぜフックか / Why a hook:** 実機で確認したところ（2026-11-26）、agy は Gemini CLI 形式の `~/.gemini/policies/*.toml` を読まず（`/private/` への書き込みが通った）、Auto モードは一部の作業フォルダ外への書き込みを確認なしで行い、agy 自身の許可ルールでは「このフォルダの中だけ」を表せない（deny が allow より優先される）。agy の `hooks.json` の PreToolUse は拒否・確認とも実機で動作を確認済み。
Verified against the real CLIs: agy ignores the Gemini-style policy TOML files, its Auto mode writes outside the workspace without asking in some cases, and its own rules can't express "only inside this folder" (deny beats allow). agy's hooks.json PreToolUse was confirmed to deny and ask.

### Google Workspace アカウントでの利用 / Using a Google Workspace Account

**現状（技術的な強制チェックはない）/ Current state (no technical enforcement):** agent-deck 自体は、サインインしたアカウントが会社ドメインかどうかを検証するコード（sentinel ファイル・`google_accounts.json` の確認など）を持ちません。起動前処理（`agent-deck.sh`/`.bat`・`preflight.py`）・`setup.py`・Rust 側のいずれにもそのようなチェックは実装されていません。

「会社の Google Workspace アカウントを使うこと」は `AGENTS.md` の **Authentication** セクションにモデルへの指示として記載されているのみです（プロンプトレベルの指示であり、技術的なブロックではありません）。サインイン自体は agy 自身の標準的な Google OAuth フローで、初回起動時にブラウザが自動で開きます。

個人アカウントでの利用を技術的に防ぎたい場合は、Google Workspace 管理コンソール側で当該 OAuth クライアントの利用をドメイン内ユーザーに制限するなど、agent-deck の外側で対応する必要があります。

**再認証を強制したい場合 / To force re-authentication:** agy 自身のトークンファイル（`~/.gemini/antigravity-cli/antigravity-oauth-token` 等、バージョンにより異なる場合があります）を削除してください。

### AGENTS.md の行動制約 / AGENTS.md Behavioral Constraints

`AGENTS.md` の **File Access Policy** セクションで、`files/`・`tmp/`・OS標準フォルダ以外の操作、システムディレクトリ、認証情報・設定ドットファイル、アプリケーション設定フォルダへの書き込みを禁止しています。

### ポリシーファイル（参考）/ Policy File (reference)

`~/.gemini/policies/agent-deck.toml`（`setup.py init` がコピー）は Gemini CLI 形式のポリシーです。**agy（Antigravity CLI）はこのファイルを読まないことを実機で確認したため（2026-11-26）、agy に対する技術的な強制は上のガードフックが担います。** ファイルは Gemini CLI を併用する環境向けに残しています。
Gemini CLI-format policies. **agy doesn't read them (verified 2026-11-26); the guard hook above is what enforces rules for agy.** Kept for setups that also use Gemini CLI.

### Claude Code の許可設定 / Claude Code Permission Settings

**原本:** `python/config/claude/settings.json`（git 管理）。`setup.py` の `install_claude_settings()` が `${PROJECT_ROOT_RULE}` をインストール先の絶対パス（Claude のルール形式 `//Users/…`、Windows は `//c/Users/…`）に置き換えて `<project>/.claude/agent-deck-settings.json` に書き出し、`agent_config.json` が `claude --settings` で渡します。ファイル名を `settings.json` にしていないのは、Claude Code が自動で読む名前にすると、このリポジトリを Claude Code で開発する人にまで「`python/` 編集禁止」が効いてしまうためです。

**Source:** `python/config/claude/settings.json` (git-tracked). `setup.py`'s `install_claude_settings()` replaces `${PROJECT_ROOT_RULE}` with the install's absolute path in Claude's rule form (`//Users/…`, or `//c/Users/…` on Windows), writes `<project>/.claude/agent-deck-settings.json`, and `agent_config.json` passes it via `claude --settings`. It's deliberately not named `settings.json`, which Claude Code auto-loads — that would impose the "no edits to `python/`" rule on anyone developing this repo with Claude Code.

| 種別 / Kind | 内容 / Rules |
|---|---|
| deny | `Edit` プロジェクトの `python/**`、システムディレクトリ（`//etc/**`、`//usr/**`、`//private/**`、`//c/Windows/**` 等）、`~/.claude/**` |
| deny | `Read`/`Edit` 認証情報・設定ドットファイル（`~/.ssh`、`~/.aws`、`~/.gemini`、`~/.config`、`~/.zshrc` 等）、`~/Library/**`、`~/AppData/**` |
| allow | `Skill`、`Bash(python3 python/*)`、`Bash(python3 -m *)`、`Bash(venv/bin/python3 *)`、`Bash(marp *)` 等（agy ポリシーの自動許可コマンドと同じ） |

実機（Claude Code 2.1 系）で、`python/` への Write が拒否され `files/` への Write は通ることを確認済みです。`Bash` の deny はコマンド前方一致しか書けないため、agy ポリシーにある「シェル経由のシステムディレクトリ操作の禁止」は Claude 側では `AGENTS.md` の行動制約のみに依存します。Claude Code のフォルダ信頼（`~/.claude.json`）は Claude 本体が同時に書き換えるファイルのため setup では変更せず、初回はアプリ上のボタンで信頼します。

Verified against Claude Code 2.1.x: Write to `python/` is denied, Write to `files/` succeeds. `Bash` deny rules can only match by command prefix, so the agy policy's "no shell access to system directories" relies solely on `AGENTS.md` on the Claude side. Claude Code's folder trust (`~/.claude.json`) is not pre-seeded by setup, since Claude itself rewrites that file concurrently; users trust the folder once via the in-app buttons instead.

### 既知の制限 / Known Limitations

- シェルコマンドの判定はコマンド文字列の解析によるため、スクリプトの中で動的に組み立てたパスまでは見えません（例: Python スクリプトが内部で別フォルダに書き込む）。AGENTS.md の行動制約と、agent-deck が用意したスクリプトだけを許可している Claude の allow 設定で補っています。
  Shell checks parse the command text, so paths built inside a script aren't seen; AGENTS.md and Claude's allow list (only agent-deck's own scripts) cover that.
- ホームフォルダ内の読み取りは制限していません（Downloads 等でのファイルの受け渡しのため）。認証情報・設定フォルダは拒否します。
  Reads inside the home folder aren't restricted (Downloads etc. are how files are handed over); credentials and config folders are denied.
- 「確認」は対話中のセッションで表示されます。agy の非対話モード（`agy -p`、定期実行など）では確認できないため通ることがあります。agent-deck の定期実行は `AGENT_DECK_SESSION_ID` を設定しないため、フックの対象外です。
  "Ask" shows in interactive sessions; in non-interactive agy runs it may pass. agent-deck's scheduled runs aren't agent-deck tab sessions and aren't covered by the hook.

---

## 15. 外部ツール連携（MCP / CLI）/ External Tool Integrations (MCP / CLI)

> **既存の Drive/Calendar 直接 API 連携（§6）とは完全に独立・別経路です。** `skills_catalog.py` / `drive_download.py` / `drive_upload.py` / `drive_migrator.py` / `gcalendar.py` などは本セクションのツールを一切経由しない直接 API 呼び出しで、本セクションの設定（有効・無効いずれも）の影響を受けず、デフォルトのまま動作し続けます。以下の `gws` はこれらを置き換えるものではなく、`[gws] enabled`（デフォルト `false`）で明示的に有効化しない限り何も変更されないオプション機能です。
>
> **Completely independent of the existing direct-API Drive/Calendar integrations (§6).** `skills_catalog.py` / `drive_download.py` / `drive_upload.py` / `drive_migrator.py` / `gcalendar.py`, etc. call the Google APIs directly and never go through the tools below — they're unaffected either way and keep working by default. `gws` does not replace them; it's an opt-in feature that changes nothing unless `[gws] enabled` (default `false`) is explicitly turned on.

### MCP サーバー / MCP Servers

agy（Gemini CLI）は `~/.gemini/settings.json`（ホームディレクトリ側。プロジェクト側の `.gemini/` は現状 `skills/` のみ）の `mcpServers` を読んで追加ツールを提供します。現在は Playwright MCP（ブラウザ自然言語操作）を手動設定できます:

```json
"mcpServers": {
  "playwright": {
    "command": "npx",
    "args": ["@playwright/mcp@latest", "--browser", "chrome"]
  }
}
```

`--browser chrome` はシステムインストール済みの Google Chrome を使用（Playwright 内蔵 Chromium ではない）。これは完全に手動設定です — `setup.py` はこのエントリを一切管理しません。

### Google Workspace CLI（`gws`）— `setup.py` が自動管理

Gmail・Drive・Calendar・Docs・Sheets をコマンドラインから操作できる [`gws`](https://github.com/googleworkspace/cli) を使います。**Google の公式プロダクトではありません**（README に "This is not an officially supported Google product." と明記されている、`googleworkspace` という GitHub org 名だけの非公式 OSS）。MCP ではなく素の CLI で、構造化 JSON 出力・終了コード設計により agy（シェルコマンドで結果を解釈するタイプのエージェント）とそのまま相性が良く、100以上の同梱 `SKILL.md`（Gemini CLI extension 対応）を持ちます。

`[gws] enabled` トグル一つで `setup.py`（`init`/`config`/`gws` のいずれでも）が以下を自動で行います — 手作業は不要です:

1. `gws` バイナリを [GitHub Releases](https://github.com/googleworkspace/cli/releases) から `app/bin/gws`（Windows は `gws.exe`）にダウンロード（バイナリを直接取得する方式 — Node.js/npm 不要）。`app/bin/` は agy の PTY シェルで PATH に追加済みなので、素の `gws` コマンドとして呼び出せます（`src-tauri/src/pty.rs`）。
2. `[oauth]` のクライアントを、`gws` が要求する標準スキーマで `~/.config/gws/client_secret.json` として登録（`project_id` フィールドは Google 側の検証は無いため `[oauth] project_id` が空ならプレースホルダを使用）。

**前提条件 / Prerequisites**

- §6 の Gmail API / Docs API / Sheets API を、既存の `[oauth]` クライアントと同じ GCP プロジェクトで有効化しておくこと
- OAuth 同意画面のスコープ・公開ステータス（§6 末尾の注意）を確認しておくこと — 特に Gmail の送信・下書き系スコープは「制限付き」扱いになる
- OAuth 同意画面の「テストユーザー」に自分のアカウントを追加しておくこと（無いと `gws auth login` が "Access blocked" で失敗する）

**有効化手順 / How to enable**

```toml
# config.toml
[gws]
enabled = true
```

次回 `setup.py init`（初回起動時のみ実行）または `setup.py config`（毎起動時に実行）で `gws` バイナリと `client_secret.json` が用意されます。**その後、一度だけ手動で**下記を実行してブラウザ認可を完了させてください（既存の Drive/Calendar OAuth フローと同じく、初回同意は自動化できません）:

```bash
gws auth login -s gmail,drive,calendar,sheets,docs
```

`-s` で対象サービスを絞らないと、`recommended` プリセット（85以上のスコープ）は未検証アプリの上限（約25スコープ）を超えて失敗します。

`enabled = false` に戻すと、次回起動時に `setup.py` が自動生成した `client_secret.json`（`.agent_deck_managed` マーカー付きのもののみ — `gws auth setup` 等でユーザー自身が用意したものは触りません）を削除します。手動で `python3 python/scripts/setup/setup.py gws` を実行すれば、起動を待たずにその場で反映されます。

**agy からの呼び出し例 / Example calls from agy**

```bash
gws gmail +triage
gws calendar +agenda
gws drive files list --params '{"pageSize": 10}'
gws sheets +read --spreadsheet SPREADSHEET_ID --range 'Sheet1!A1:C10'
```

各サービスの `gws <service> --help` は認証なしでもオフラインで確認できます（Discovery ドキュメントはバイナリに同梱）。よく使う操作は `python/skills/google-workspace/SKILL.md`（§2 のスキル形式）にまとめてあります。上流の `skills/gws-*`（100以上）を丸ごと使いたい場合は、admin が個別に `~/.gemini/skills/` へコピーするか `gemini extensions install https://github.com/googleworkspace/cli` を試してください（agy がこのサブコマンドを持つかは未検証 — 本プロジェクトの自動化対象には含めていません）。

---

## 16. ブラウザ自動化スキルの開発 / Browser Automation Skill Development

### 設計方針 / Design Philosophy

ブラウザ自動化スキルは `SKILL.md`（AI への指示）と `run.py`（実行スクリプト、ユーザーが自然言語で呼び出したときに AI が生成・実行）で構成します。AI が `run.py` を生成する際の一貫性を確保するため、ブラウザ操作は共通ユーティリティ（`chrome_utils.py` 相当の関数群）を使います。

> **配置場所の注意 / Where these live now:** 組織固有スキルは依存関数を**スキルディレクトリ自身に同梱**する自己完結型です。`python/scripts/automation/common.py`/`chrome_utils.py`/`excel_utils.py` は、新しいスキルを著作する際の参考実装として使えますが、新規スキルは自分のディレクトリ内にこれらの必要な関数を同梱するのが標準です（§2）。

> **`automate.py` のアクション登録 / Registering `automate.py` actions (v0.3.4):** 公開版の `automate.py` が知っているのは自身のアクション（`update-user-data`・`calendar`）だけです。スキルの実行スクリプトを `automate.py <action>`（venv と Playwright の準備込み）で呼びたいときは、スキルの `scripts/automate.json` で登録します。組織のサービス名を公開リポジトリに書かずに済み、カタログでスキルと一緒に配布されます。
> The public `automate.py` only knows its own actions (`update-user-data`, `calendar`). To run a skill's script as `automate.py <action>` (with the venv/Playwright bootstrap), register it in the skill's `scripts/automate.json` — no org service names in the public repo, and it travels with the skill through the catalog.
> ```json
> {"actions": {
>   "my-export": {"script": "export.py", "label": "〇〇の一覧 / list of X", "dry_run": true},
>   "my-search": {"script": "search.py", "label": "〇〇検索 / search X", "dry_run": ["test", "--dry-run"]}
> }}
> ```
> `script` は `scripts/` からの相対パス（外は不可）。`dry_run` は `true`（= `--dry-run`）か、アクション名の後に付ける引数のリストで、`automate.py --list` の「Dry-run checks」と `setup test` の対象になります。同じアクション名はカタログ → 個人の順・スキル名順で先勝ちで、組み込みアクションは上書きできません。 / `script` is relative to `scripts/` (can't point outside). `dry_run` is `true` (= `--dry-run`) or the args after the action name; such actions are listed under "Dry-run checks" by `automate.py --list` and run by `setup test`. First declaration wins (catalog, then personal, by skill name); built-in actions can't be overridden.

> **Chrome が起動できない Mac への対応 / Macs where Chrome won't launch (v0.2.6):** `common.get_chrome_executable()` は、macOS で普段の Google Chrome を実際に起動できるか（`--version`）を一度だけ確かめ、起動できない（macOS が起動直後に強制終了する事例を確認済み）か Chrome が無い場合は `None` を返します。Playwright はこのとき**内蔵の Chromium** を使い、`get_user_data_dir()` もログイン状態の保存先を `ChromeUserData-bundled/` に切り替えます（Chrome とはバージョンが違うため別フォルダ）。ブラウザ自動化スキルは本体の `common.py` を使うので、スキル側の変更は不要です。ログインし直すときは `automate.py update-user-data`（v0.2.6 から本体に同梱の `chrome_login.py`）を使います。
> `common.get_chrome_executable()` probes once whether the system Chrome can actually be launched on macOS; if not (macOS SIGKILLing every new launch has been seen for real) or if Chrome is missing, it returns `None`, so Playwright uses its **bundled Chromium**, and `get_user_data_dir()` switches the saved login to `ChromeUserData-bundled/` (a different browser version needs its own profile). Browser-automation skills use this `common.py`, so they need no change. To log in again use `automate.py update-user-data` (now `chrome_login.py`, shipped with agent-deck from v0.2.6).

### 層の役割分担 / Layer Responsibilities

| ファイル / File | 役割 / Role | 変化頻度 / Change frequency |
|---|---|---|
| `chrome_utils.py` | ブラウザ操作の共通実装（ログイン待機・データ取得・保存） | 低 |
| `run.py` | サイト固有のトリガー操作（どのボタンを押すか） | 高 |
| `SKILL.md` | AI へのワークフロー指示 | 中 |

### `chrome_utils.py` 関数リファレンス / Function Reference

| グループ / Group | 関数 / Function | 説明 / Description |
|---|---|---|
| **ナビゲーション** | `open_url` / `open_new_tab` / `wait_until_authenticated` | URL 遷移・認証待機 |
| **ログイン** | `fill_credentials` / `handle_google_signin` / `handle_microsoft_signin` | 各種サインインの自動操作 |
| **操作** | `scroll_to_bottom` / `select_option` / `dismiss_popup` | スクロール・選択・ポップアップ処理 |
| **データ取得** | `get_text` / `get_texts` / `get_attribute` / `get_table` / `get_structured_list` / `get_links` | テキスト・属性・テーブル・構造化リストの抽出 |
| **保存** | `save_csv` / `save_json` / `save_text` / `save_page_html` / `save_page_text` / `expect_and_save_download` | Downloads への保存 |
| **キャプチャ** | `screenshot` / `save_pdf` | スクリーンショット・PDF 保存 |

`get_structured_list(page, item_selector, fields, limit)` が「繰り返し要素から構造化データを抽出する」ユースケースの主力関数です。フィールド指定は `"h2"`（テキスト）、`"a@href"`（属性）、`"@data-id"`（アイテム自身の属性）の3パターン。

### `run.py` の基本パターン / Basic run.py Pattern

```python
from common import get_chrome_context
from chrome_utils import open_url, get_structured_list, save_csv
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    context, page = get_chrome_context(p)
    open_url(page, "https://example.com/login")
    page.click("#google-signin-btn")  # サイト固有のトリガーのみ run.py に残す

    from chrome_utils import wait_until_authenticated
    wait_until_authenticated(page, ["example.com/dashboard"])
    data = get_structured_list(page, ".item", {"title": "h2", "url": "a@href"})
    save_csv(data, "result.csv")
```

`AGENTS.md` の **Browser Automation Skills** セクションで、`run.py` 生成時は共通関数を使うよう明記しています。新しい関数を追加したら `AGENTS.md` の関数テーブルも更新してください。

---

## 17. Excel 自動化スキルの開発 / Excel Automation Skill Development

### 設計思想 / Design Philosophy

AI が `run.py` を生成する際の一貫性を確保するため、Excel 操作はすべて `excel_utils.py` の関数を使います。

### `excel_utils.py` 関数リファレンス / Function Reference

| グループ | 関数 | 概要 |
|------|------|------|
| ファイル | `open_workbook` / `new_workbook` / `open_or_create` / `save_workbook` | ワークブックの開閉・保存 |
| シート | `get_sheet` / `get_or_create_sheet` / `list_sheets` | シート操作 |
| 読み取り | `read_all` / `read_column` / `find_row` / `get_last_row` | データ読み取り |
| 書き込み | `write_cell` / `append_row` / `append_rows` / `update_row` | データ書き込み |
| 集計 | `sum_column` / `count_column` / `filter_rows` / `aggregate` | 集計処理（`aggregate` は pandas ベース） |
| 変換 | `from_records` / `to_records` / `from_csv` | 辞書リスト・CSV との相互変換 |

### `aggregate` の使用例 / Usage Example

```python
from excel_utils import open_workbook, get_sheet, aggregate

wb = open_workbook("~/Downloads/sales.xlsx")
sheet = get_sheet(wb, "売上データ")
result = aggregate(sheet, "部署", {"売上": "sum", "案件数": "count"})
```

### chrome_utils との連携パターン / Integration with chrome_utils

```python
from common import get_chrome_context
from chrome_utils import open_url, get_structured_list
from excel_utils import open_or_create, get_or_create_sheet, append_rows, save_workbook
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    context, page = get_chrome_context(p)
    open_url(page, "https://example.com/data")
    records = get_structured_list(page, "tr.data-row", {"date": "td.date", "item": "td.item", "value": "td.value"})

wb = open_or_create("~/Downloads/data.xlsx")
sheet = get_or_create_sheet(wb, "取得データ")
append_rows(sheet, records)
save_workbook(wb, "~/Downloads/data.xlsx")
```

`AGENTS.md` の **Excel Automation Skills** セクションに使用ルールを明記。新しい関数を追加したら関数テーブルも更新してください。
