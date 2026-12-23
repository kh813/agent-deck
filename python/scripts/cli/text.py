"""Japanese / English strings for the CLI mode.

Catalog wording mirrors src/lib/skillCatalog.ts so the CLI and the app say
the same things.
"""
import locale
import os
import sys

TEXT = {
    # ── Main menu ──
    "menuTitle": ("agent-deck（CLI モード）", "agent-deck (CLI mode)"),
    "menuStart": ("▶ セッションを開始", "▶ Start a session"),
    "menuEngine": ("動作エンジン: {name}", "Engine: {name}"),
    "menuFolder": ("作業フォルダ: {path}", "Working folder: {path}"),
    "menuSkills": ("📚 スキルカタログ", "📚 Skill catalog"),
    "menuUpdate": ("agent-deck の更新を確認", "Check for agent-deck updates"),
    "menuLanguage": ("表示言語: 日本語（切り替え）", "Language: English (switch)"),
    "menuAbout": ("agent-deck について", "About agent-deck"),
    "aboutText": ("agent-deck（CLI モード）\nバージョン {version}\n\nCopyright (c) 2026 kh813\nhttps://github.com/kh813/agent-deck",
                  "agent-deck (CLI mode)\nVersion {version}\n\nCopyright (c) 2026 kh813\nhttps://github.com/kh813/agent-deck"),
    "menuQuit": ("終了", "Quit"),
    "menuHint": ("↑↓ 選択   Enter 決定   q 終了", "↑↓ select   Enter choose   q quit"),
    "cliOnlyNote": (
        "CLI モードではセッションを 1 つずつ実行します（タブ・Web UI・画像の貼り付け・テーマ/フォントは GUI 版のみ）。",
        "CLI mode runs one session at a time (tabs, the Web UI, image paste and themes/fonts are GUI-only).",
    ),
    "notInstalled": ("未インストール", "not installed"),
    "installed": ("インストール済み", "installed"),
    "defaultFolder": ("（agent-deck のフォルダ）", "(the agent-deck folder)"),
    "pickEngine": ("動作エンジンを選択", "Choose an engine"),
    "pickFolder": ("作業フォルダを選択", "Choose a working folder"),
    "folderCurrent": ("現在のディレクトリ: {path}", "Current directory: {path}"),
    "folderOther": ("フォルダを参照…", "Browse for a folder…"),
    "folderShowHidden": ("隠しファイルを表示 (Alt+H / .)", "Show hidden (Alt+H / .)"),
    "folderNavDocs": ("書類", "Docs"),
    "folderNavDownloads": ("ダウンロード", "Downloads"),
    "folderColName": ("名前", "Name"),
    "folderColSize": ("サイズ", "Size"),
    "folderColModified": ("更新日時", "Modified"),
    "folderEmpty": ("（空のフォルダ）", "(empty folder)"),
    "folderNameLabel": ("フォルダ名", "Folder name"),
    "folderChooseThis": ("このフォルダを選択", "Choose This Folder"),
    "folderCantOpen": ("開けません: {path}（{err}）", "Can't open {path} ({err})"),
    "folderHintList": ("↑↓ 移動  Enter 開く  BS 上へ  Tab 切替  Ctrl+O このフォルダを選択  Esc キャンセル",
                       "↑↓ move  Enter open  BS up  Tab switch  Ctrl+O choose this folder  Esc cancel"),
    "folderHintNav": ("←→ 選択  Enter 移動  Tab 切替  Ctrl+O このフォルダを選択  Esc キャンセル",
                      "←→ select  Enter go  Tab switch  Ctrl+O choose this folder  Esc cancel"),
    "folderHintInput": ("パスを入力（フォルダのドラッグ＆ドロップも可）  Enter 決定  Tab 切替  Esc キャンセル",
                        "Type a path (or drag a folder in)  Enter choose  Tab switch  Esc cancel"),
    "folderHintButton": ("Enter このフォルダを選択  Tab 切替  Esc キャンセル",
                         "Enter choose this folder  Tab switch  Esc cancel"),
    "folderPrompt": ("作業フォルダのパスを入力してください。フォルダをこのウィンドウにドラッグ＆ドロップしても入力できます。",
                     "Type the working folder's path, or drag the folder into this window."),
    "folderMissing": ("フォルダが見つかりません: {path}", "Folder not found: {path}"),

    # ── Session ──
    "folderInUseApp": (
        "⚠️ このフォルダは、アプリのタブ「{tab}」が使っているフォルダと同じか、その中（または外側）にあるため、開始しませんでした。\n"
        "2 つの AI が同じファイルを同時に編集しないよう、別のフォルダを選んでください。\n"
        "  選んだフォルダ: {folder}\n  使用中のフォルダ: {used}",
        "⚠️ Not started: this folder is the same as, inside, or around the folder the app's tab \"{tab}\" uses.\n"
        "Choose another folder so two AIs don't edit the same files at once.\n"
        "  Chosen: {folder}\n  In use: {used}"),
    "folderInUseCli": (
        "⚠️ このフォルダは、別のターミナルの CLI セッションが使っているフォルダと同じか、その中（または外側）にあるため、開始しませんでした。\n"
        "2 つの AI が同じファイルを同時に編集しないよう、別のフォルダを選んでください。\n"
        "  選んだフォルダ: {folder}\n  使用中のフォルダ: {used}",
        "⚠️ Not started: this folder is the same as, inside, or around the folder a CLI session in another terminal uses.\n"
        "Choose another folder so two AIs don't edit the same files at once.\n"
        "  Chosen: {folder}\n  In use: {used}"),
    "starting": (
        "{engine} を起動します（作業フォルダ: {cwd}）。終了するとメニューに戻ります。",
        "Starting {engine} in {cwd}. You'll come back to the menu when it exits.",
    ),
    "sessionEnded": ("セッションが終了しました（終了コード {code}）。", "Session ended (exit code {code})."),
    "pressEnter": ("Enter キーで戻ります...", "Press Enter to go back..."),
    "engineMissing": ("{name} がインストールされていません。", "{name} is not installed."),
    "engineFallback": ("{frm} が見つからないため {to} を使います。", "{frm} isn't installed; using {to} instead."),
    "askInstall": ("{name} をインストールしますか？\n実行するコマンド: {cmd}", "Install {name} now?\nCommand: {cmd}"),
    "installFailed": ("インストールに失敗しました（終了コード {code}）。", "Installation failed (exit code {code})."),
    "unknownEngine": ("不明なエンジンです: {id}（使えるもの: {ids}）", "Unknown engine: {id} (available: {ids})"),
    "launchFailed": ("セッションの開始に失敗しました: {err}", "Failed to start session: {err}"),
    "guardrailWarning": ("⚠️ {msg}", "⚠️ {msg}"),
    "aiPromptHint": (
        "セッションが始まったら「{prompt}」と入力してください。",
        "Once the session starts, type \"{prompt}\".",
    ),

    # ── Self-update ──
    "updateDev": (
        "開発環境（src-tauri/ があるフォルダ）では更新を適用しません。リリース ZIP から展開した環境で実行してください。",
        "Updates aren't applied in a development checkout (a folder with src-tauri/). Use an install extracted from a release ZIP.",
    ),
    "updateNone": ("この環境では更新の確認先が設定されていません。", "No update channel is configured for this install."),
    "updateNoTest": ("この環境ではテスト版の配布先が設定されていません。", "No test release channel is configured for this install."),
    "updatePickChannel": ("どの版に更新しますか？", "Update to which release?"),
    "updateStable": ("最新版（安定版）", "Latest (stable)"),
    "updateTest": ("テスト版", "Test release"),
    "updateChecking": ("更新を確認しています（{kind}）...", "Checking for updates ({kind})..."),
    "updateAvailable": ("新しいバージョンがあります: {installed} → {latest}\n今すぐ更新しますか？",
                        "An update is available: {installed} → {latest}\nUpdate now?"),
    "updateLatest": ("最新の状態です（{installed}）。", "You're up to date ({installed})."),
    "updateFailed": ("更新を確認できませんでした: {err}", "Couldn't check for updates: {err}"),
    "updateDone": (
        "更新しました。この CLI は終了します。新しい版を使うため、もう一度起動してください。",
        "Updated. This CLI will now quit; start it again to use the new version."),
    "restartNeeded": (
        "agent-deck が更新されました。この画面は古い版のままなので、セッションを開始できません。CLI を終了して、もう一度起動してください。",
        "agent-deck was updated, and this screen still runs the old version, so it can't start a session. Quit the CLI and start it again."),

    # ── Generic dialogs ──
    "yes": ("はい", "Yes"),
    "no": ("いいえ", "No"),
    "ok": ("OK", "OK"),
    "working": ("処理中です…", "Working…"),
    "driveHint": (
        "初回は Google のログイン画面がブラウザで開きます。ログインすると続行します。",
        "The first time, Google's login page opens in your browser; it continues once you log in.",
    ),
    "inputHint": ("Enter 決定   Esc キャンセル", "Enter OK   Esc cancel"),
    "confirmHint": ("←→ / y n で選択   Enter 決定   Esc キャンセル", "←→ / y n choose   Enter OK   Esc cancel"),
    "pagerHint": ("↑↓ PgUp PgDn スクロール   q / Esc 閉じる", "↑↓ PgUp PgDn scroll   q / Esc close"),
    "selectHint": ("↑↓ 選択   Enter 決定   Esc キャンセル", "↑↓ select   Enter choose   Esc cancel"),
    "messageHint": ("Enter / Esc 閉じる", "Enter / Esc close"),

    # ── Catalog screen (same wording as the app) ──
    "title": ("スキルカタログ", "Skill Catalog"),
    "tabCatalog": ("カタログ", "Catalog"),
    "tabMine": ("マイスキル", "My Skills"),
    "tabInstalled": ("インストール済み", "Installed"),
    "catalogHint": (
        "Tab 切替  ↑↓ 選択  Enter 操作  / 絞り込み  o 作成者  i 追加  r 更新  q 戻る",
        "Tab switch  ↑↓ select  Enter actions  / filter  o author  i import  r refresh  q back",
    ),
    "mineHint": (
        "Tab 切替  ↑↓ 選択  Enter 操作  / 絞り込み  n 新規  a AIと作る  f 読込  x 全出力  r 更新  q 戻る",
        "Tab switch  ↑↓ select  Enter actions  / filter  n new  a with AI  f import  x export all  r refresh  q back",
    ),
    "installedHint": (
        "Tab 切替  ↑↓ 選択  Enter 操作  / 絞り込み  v 中身  r 更新  q 戻る",
        "Tab switch  ↑↓ select  Enter actions  / filter  v view  r refresh  q back",
    ),
    "filterLabel": ("絞り込み", "Filter"),
    "filterEditing": ("入力して絞り込み（Enter / Esc で終了）", "Type to filter (Enter / Esc to finish)"),
    "filterPlaceholder": ("/ キーで名前・作成者・説明を絞り込み", "press / to filter by name, author or description"),
    "ownerLabel": ("作成者", "Author"),
    "ownerAll": ("すべての作成者", "All authors"),
    "ownerDefault": ("全員に配布", "Everyone (org)"),
    "ownerMe": ("自分（{name}）", "Me ({name})"),
    "count": ("{n} 件", "{n} skills"),
    "actionsFor": ("「{name}」の操作", "Actions for \"{name}\""),
    "view": ("中身を見る", "View"),
    "edit": ("編集", "Edit"),
    "reshare": ("カタログの版を更新", "Update shared copy"),
    "delete": ("削除", "Delete"),
    "uninstall": ("アンインストール", "Uninstall"),
    "export": ("エクスポート", "Export"),
    "share": ("カタログに共有", "Share to catalog"),
    "unshare": ("共有を取り下げ", "Unshare"),
    "enable": ("有効にする", "Enable"),
    "disable": ("無効にする", "Disable"),
    "import": ("追加", "Import"),
    "reimport": ("最新版に更新", "Update to latest"),
    "improveWithAi": ("🤖 AI と相談して改善", "🤖 Improve with AI"),
    "builtin": ("標準搭載", "Built-in"),
    "yours": ("マイスキルにあり", "In My Skills"),
    "newSkill": ("＋ 新しいスキル", "+ New skill"),
    "createWithAi": ("🤖 AI と相談して作る", "🤖 Create with AI"),
    "importFile": ("📥 ファイルから読み込む", "📥 Import from file"),
    "exportAll": ("📤 マイスキルをすべてエクスポート", "📤 Export all my skills"),
    "imported": ("追加済み", "Imported"),
    "autoSyncTag": ("全員に配布", "Everyone"),
    "sharedTag": ("共有中", "Shared"),
    "disabledTag": ("無効", "Disabled"),
    "authorBy": ("作成: {owner}", "By {owner}"),
    "updated": ("更新", "Updated"),
    "sectionAdded": ("カタログから追加したスキル", "Added from the catalog"),
    "sectionBuiltin": ("標準スキル", "Built-in skills"),
    "empty": ("該当するスキルはありません。", "No matching skills."),
    "mineEmpty": (
        "まだ自分のスキルはありません。n キーで新しいスキルを作れます。",
        "You have no skills of your own yet. Press n to create one.",
    ),
    "loading": ("読み込み中…", "Loading…"),
    "refreshing": ("最新の一覧を確認中…", "Checking for the latest list…"),
    "offline": (
        "Drive に接続できないため、前回取得した一覧を表示しています。",
        "Can't reach Drive; showing the list as last downloaded.",
    ),
    "noCatalogNote": (
        "この環境には共有スキルカタログがありません。自分のスキルの作成・編集と、インストール済みスキルの管理ができます。",
        "No shared skill catalog here. You can still create and edit your own skills and manage installed ones.",
    ),
    "rebuilding": ("スキルを反映しています…", "Applying skill changes…"),
    "done": ("完了しました。新しいセッションから使えます。", "Done. New sessions will pick this up."),
    "confirmUnshare": (
        "「{name}」をカタログから取り下げますか？（自分の PC のスキルは残ります）",
        "Remove \"{name}\" from the catalog? (Your copy on this PC stays.)",
    ),
    "confirmShare": (
        "「{name}」をカタログに共有しますか？組織のメンバーが閲覧・インポートできるようになります。",
        "Share \"{name}\" to the catalog? Members of your organization will be able to see and import it.",
    ),
    "confirmReshare": (
        "「{name}」のカタログの版を、この PC の内容で更新しますか？",
        "Update the catalog's copy of \"{name}\" with the one on this PC?",
    ),
    "confirmDelete": ("「{name}」をこの PC から削除しますか？元に戻せません。", "Delete \"{name}\" from this PC? This can't be undone."),
    "confirmDeleteShared": (
        "「{name}」はカタログに共有中です。共有を取り下げてから削除しますか？元に戻せません。",
        "\"{name}\" is shared to the catalog. Unshare it and then delete it? This can't be undone.",
    ),
    "confirmUninstall": (
        "カタログから追加した「{name}」をアンインストールしますか？（カタログからもう一度追加できます）",
        "Uninstall \"{name}\" (added from the catalog)? You can add it again from the catalog.",
    ),
    "askUnshareOnDisable": (
        "「{name}」はカタログに共有中です。カタログからも取り下げますか？\n（「いいえ」なら共有はそのままで、この PC でだけ無効になります）",
        "\"{name}\" is shared to the catalog. Remove it from the catalog too?\n(\"No\" keeps it shared and only disables it on this PC.)",
    ),
    "askReshareAfterSave": (
        "保存しました。「{name}」はカタログに共有中です。カタログの版も更新しますか？",
        "Saved. \"{name}\" is shared to the catalog. Update the catalog's copy too?",
    ),
    "confirmImportOverwrite": (
        "マイスキルに同じ名前のスキルがあります: {names}。上書きしますか？",
        "You already have skills with these names: {names}. Overwrite them?",
    ),
    "exportPath": ("保存先のファイル（.zip）", "Save to file (.zip)"),
    "importPath": ("読み込むファイル（.zip / SKILL.md）", "File to import (.zip / SKILL.md)"),
    "exported": ("{path} に保存しました。", "Saved to {path}."),
    "importedFiles": ("読み込みました: {names}。新しいセッションから使えます。", "Imported: {names}. New sessions will pick them up."),
    "importShadowed": (
        "（{names} は同名の標準/インポート済みスキルが優先されます）",
        " ({names}: a built-in/imported skill with the same name takes precedence)",
    ),
    "nothingToExport": ("エクスポートできるマイスキルがありません。", "You have no skills of your own to export."),
    "newSkillName": (
        "新しいスキルの名前（半角英小文字・数字・ハイフン。例: weekly-report）",
        "New skill's name (lower-case letters, digits, hyphens; e.g. weekly-report)",
    ),
    "editorIntro": (
        "エディタで SKILL.md を開いています。保存してエディタを閉じると反映されます。",
        "SKILL.md is open in your editor. Save and close the editor to apply.",
    ),
    "editorFailed": ("エディタを起動できませんでした: {err}", "Couldn't start the editor: {err}"),
    "editorUnchanged": ("変更がないためキャンセルしました。", "No changes; cancelled."),
    "editorRetry": ("内容に問題があります: {problem}\nもう一度編集しますか？", "There's a problem: {problem}\nEdit again?"),
    "readOnlyNote": ("このスキルは編集できません（標準スキル・インポートしたスキル）。", "This skill can't be edited (built-in or imported)."),
    "extraFiles": ("同梱ファイル", "Bundled files"),
    "problem_name": (
        "スキル名は半角英小文字・数字・ハイフンで 2〜64 文字にしてください。",
        "The name must be 2-64 characters: lower-case letters, digits and hyphens.",
    ),
    "problem_description": ("説明を入力してください。", "Please enter a description."),
    "problem_body": ("手順を入力してください。", "Please write the instructions."),
    "problem_frontmatter": (
        "先頭の --- で囲まれた name: / description: の部分が読み取れません。",
        "Couldn't read the name:/description: header between the --- lines at the top.",
    ),
    "problem_rename": ("スキル名は変更できません（name: は元のままにしてください）。", "A skill's name can't be changed (keep name: as it was)."),
    "err_script_outdated": (
        "CLI とスキル管理用のスクリプトのバージョンが合っていません。最新の ZIP をこのフォルダに上書き展開してください。\n古いスクリプト: {message}",
        "The CLI and its skill scripts are from different versions. Extract the latest ZIP over this folder.\nOld script: {message}",
    ),
    "err_no_catalog": (
        "この環境では共有スキルカタログを使えません（組織向けの config.toml がありません）。",
        "No shared skill catalog here (no org config.toml).",
    ),
    "err_timeout": (
        "時間内に完了しませんでした。ネットワークや Google のログインを確認してください。",
        "Timed out. Check your network and Google login.",
    ),
    "err_python_missing": ("Python を起動できませんでした。セットアップを確認してください。", "Couldn't run Python. Please check the setup."),
    "err_ambiguous": ("同じ名前のスキルが複数あります: {candidates}", "Several skills have that name: {candidates}"),
    "err_not_found": ("スキルが見つかりません。", "Skill not found."),
    "err_other": ("失敗しました: {message}", "Failed: {message}"),
}


def t(lang: str, key: str, **vars) -> str:
    ja, en = TEXT[key]
    s = ja if lang == "ja" else en
    for k, v in vars.items():
        s = s.replace("{" + k + "}", str(v))
    return s


def pick_lang(message: str, lang: str) -> str:
    """The script's messages read "日本語 / English": show the reader's half."""
    i = message.find(" / ")
    if i < 0:
        return message
    return message[:i] if lang == "ja" else message[i + 3:]


def os_locales() -> list:
    """LC_ALL / LC_MESSAGES / LANG (POSIX order), then the OS's own setting.
    Same rule as the app's locale.rs: "C"/"POSIX" mean nothing."""
    out = []
    for k in ("LC_ALL", "LC_MESSAGES", "LANG"):
        v = (os.environ.get(k) or "").strip()
        if v and v != "C" and v != "POSIX" and not v.startswith("C."):
            out.append(v)
    if sys.platform == "win32":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(85)
            lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            if ctypes.windll.kernel32.LCIDToLocaleName(lcid, buf, 85, 0) > 1:
                out.append(buf.value)
        except Exception:
            pass
    if not out:
        try:
            loc = locale.getlocale()[0]
            if loc:
                out.append(loc)
        except Exception:
            pass
    return out


def detect_lang(locales=None) -> str:
    locales = os_locales() if locales is None else locales
    if locales and locales[0].lower().startswith("ja"):
        return "ja"
    # Windows' getlocale() can say "Japanese_Japan"
    if locales and locales[0].lower().startswith("japanese"):
        return "ja"
    return "en"
