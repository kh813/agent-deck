use portable_pty::{native_pty_system, CommandBuilder, PtySize};
use regex::Regex;
use serde::{Deserialize, Serialize};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, OnceLock};
use std::thread;
use std::time::{SystemTime, UNIX_EPOCH};
use tauri::{AppHandle, Emitter, State};
use tauri_plugin_opener::OpenerExt;
use tokio::sync::Mutex;

// Whether the app's current terminal theme has a dark background. The
// frontend reports it through menu::set_theme; start_pty_internal passes it
// on as COLORFGBG so CLIs that pick their palette from the terminal's
// light/dark-ness (Claude Code's `"theme": "auto"`) match what xterm.js
// actually renders. Without this Claude Code defaults to its dark palette,
// and on the default light theme xterm's minimumContrastRatio then darkens
// the selected and unselected slash-command suggestions to nearly the same
// color.
static TERMINAL_IS_DARK: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

pub fn set_terminal_is_dark(dark: bool) {
    TERMINAL_IS_DARK.store(dark, std::sync::atomic::Ordering::Relaxed);
}

/// COLORFGBG value ("<fg>;<bg>" as ANSI color indices) for the given
/// background: bg 0 = dark, bg 15 = light.
pub(crate) fn colorfgbg(dark: bool) -> &'static str {
    if dark { "15;0" } else { "0;15" }
}

/// One terminal session (one tab, app_specs.md 5.7.4).
#[derive(Clone)]
pub struct PtySession {
    pub session: Arc<Mutex<Option<Box<dyn portable_pty::MasterPty + Send>>>>,
    pub writer: Arc<Mutex<Option<Box<dyn Write + Send>>>>,
    pub child: Arc<Mutex<Option<Box<dyn portable_pty::Child + Send + Sync>>>>,
    /// Canonical working directory while this session is running (for backend
    /// overlap enforcement).
    pub cwd: Arc<std::sync::Mutex<Option<String>>>,
    /// Bumped on every start: lets a session's output task tell its own
    /// child from a newer one's (see child-exit watching below).
    pub generation: Arc<std::sync::atomic::AtomicU64>,
}

impl Default for PtySession {
    fn default() -> Self {
        Self {
            session: Arc::new(Mutex::new(None)),
            writer: Arc::new(Mutex::new(None)),
            child: Arc::new(Mutex::new(None)),
            cwd: Arc::new(std::sync::Mutex::new(None)),
            generation: Arc::new(std::sync::atomic::AtomicU64::new(0)),
        }
    }
}

/// Maximum concurrent sessions enforced by the backend (mirrors frontend MAX_TABS).
pub const MAX_SESSIONS: usize = 6;

/// The session a command without a session id means: the single-session UI
/// (and the Web UI) keep working unchanged while tabs are being added.
pub const DEFAULT_SESSION: &str = "main";

/// Session ids come from the frontend: short, no path/control characters.
pub(crate) fn valid_session_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 64 && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
}

pub(crate) fn normalize_folder_for_cmp(path: &str, case_insensitive: bool) -> String {
    let mut p = path.replace('\\', "/");
    while p.len() > 1 && p.ends_with('/') {
        let is_win_root = p.len() == 3 && p.as_bytes()[1] == b':' && p.as_bytes()[2] == b'/';
        if is_win_root {
            break;
        }
        p.pop();
    }
    if case_insensitive { p.to_ascii_lowercase() } else { p }
}

/// True if two folders are identical or one is nested inside the other.
pub(crate) fn folders_overlap(a: &str, b: &str, case_insensitive: bool) -> bool {
    let x = normalize_folder_for_cmp(a, case_insensitive);
    let y = normalize_folder_for_cmp(b, case_insensitive);
    if x.is_empty() || y.is_empty() {
        return false;
    }
    if x == y {
        return true;
    }
    let within = |inner: &str, outer: &str| {
        if outer.ends_with('/') {
            inner.starts_with(outer)
        } else {
            inner.starts_with(outer) && inner.as_bytes().get(outer.len()) == Some(&b'/')
        }
    };
    within(&x, &y) || within(&y, &x)
}

pub(crate) fn case_insensitive_fs() -> bool {
    cfg!(any(target_os = "windows", target_os = "macos"))
}

/// Every session by id (tabs), plus the Web UI broadcast channel.
#[derive(Clone)]
pub struct PtyState {
    pub sessions: Arc<std::sync::Mutex<std::collections::HashMap<String, PtySession>>>,
    pub broadcast_tx: Arc<tokio::sync::RwLock<Option<tokio::sync::broadcast::Sender<crate::web_server::WsServerEvent>>>>,
}

impl Default for PtyState {
    fn default() -> Self {
        Self {
            sessions: Arc::new(std::sync::Mutex::new(std::collections::HashMap::new())),
            broadcast_tx: Arc::new(tokio::sync::RwLock::new(None)),
        }
    }
}

impl PtyState {
    /// The session with this id, created (empty) on first use.
    pub fn session(&self, id: &str) -> PtySession {
        let mut map = self.sessions.lock().unwrap_or_else(|e| e.into_inner());
        map.entry(id.to_string()).or_default().clone()
    }

    /// Ids of every known session (started or not), sorted.
    pub fn session_ids(&self) -> Vec<String> {
        let map = self.sessions.lock().unwrap_or_else(|e| e.into_inner());
        let mut ids: Vec<String> = map.keys().cloned().collect();
        ids.sort();
        ids
    }

    /// Forget a session (its tab was closed). Stop it first.
    pub fn remove(&self, id: &str) {
        let mut map = self.sessions.lock().unwrap_or_else(|e| e.into_inner());
        map.remove(id);
    }

    /// Backend enforcement for multi-session invariants (5.7.4):
    ///   - at most MAX_SESSIONS concurrent sessions
    ///   - no two running sessions on the same or nested working folder
    pub fn check_can_start(&self, session_id: &str, cwd: Option<&str>) -> Result<(), String> {
        let map = self.sessions.lock().unwrap_or_else(|e| e.into_inner());
        if !map.contains_key(session_id) && map.len() >= MAX_SESSIONS {
            return Err(format!("Cannot start more than {MAX_SESSIONS} concurrent sessions."));
        }
        let target = canonical_folder(cwd.unwrap_or("")).unwrap_or_else(|_| cwd.unwrap_or("").to_string());
        let ci = case_insensitive_fs();
        for (other_id, other_sess) in map.iter() {
            if other_id == session_id {
                continue;
            }
            if let Some(ref other_cwd) = *other_sess.cwd.lock().unwrap_or_else(|e| e.into_inner()) {
                if folders_overlap(&target, other_cwd, ci) {
                    return Err(format!(
                        "Working folder '{target}' overlaps with another running session ('{other_id}': '{other_cwd}')."
                    ));
                }
            }
        }
        Ok(())
    }

    /// Synchronously kill every running PTY child process (called on app exit
    /// so no orphan agents or browser-holding subprocesses outlive the app).
    pub fn kill_all_sessions_blocking(&self) {
        let sessions: Vec<PtySession> = {
            let map = self.sessions.lock().unwrap_or_else(|e| e.into_inner());
            map.values().cloned().collect()
        };
        for sess in sessions {
            *sess.cwd.lock().unwrap_or_else(|e| e.into_inner()) = None;
            if let Ok(mut child_guard) = sess.child.try_lock() {
                if let Some(mut child) = child_guard.take() {
                    let _ = child.kill();
                }
            }
            if let Ok(mut writer_guard) = sess.writer.try_lock() {
                *writer_guard = None;
            }
            if let Ok(mut master_guard) = sess.session.try_lock() {
                *master_guard = None;
            }
        }
    }
}

fn resolve_session_id(session_id: Option<String>) -> Result<String, String> {
    let id = session_id.unwrap_or_else(|| DEFAULT_SESSION.to_string());
    if valid_session_id(&id) { Ok(id) } else { Err(format!("invalid session id: {id:?}")) }
}

#[derive(Clone, Serialize)]
pub struct SessionOutputPayload {
    pub session_id: String,
    pub data: Vec<u8>,
}

#[derive(Clone, Serialize)]
pub struct SessionStatusPayload {
    pub session_id: String,
    pub status: String,
}

#[derive(Clone, Serialize)]
pub struct SessionPromptPayload {
    pub session_id: String,
    pub prompt: PtyPromptPayload,
}

/// "terminated" / "error" for one session: the per-session event, plus the
/// legacy single-session `pty-status` for the default session.
fn emit_status<R: tauri::Runtime>(
    app: &tauri::AppHandle<R>,
    broadcast_tx: &Option<tokio::sync::broadcast::Sender<crate::web_server::WsServerEvent>>,
    session_id: &str,
    status: &str,
) {
    let _ = app.emit("session-status", SessionStatusPayload { session_id: session_id.to_string(), status: status.to_string() });
    if session_id == DEFAULT_SESSION {
        let _ = app.emit("pty-status", status);
        if let Some(ref tx) = broadcast_tx {
            let _ = tx.send(crate::web_server::WsServerEvent::Status(status.to_string()));
        }
    }
}

// Opt-in raw PTY byte log for diagnosing rendering bugs. Disabled by default
// so production sessions never write sensitive PTY output (tokens, prompts,
// file contents) to disk. Enable with `AGENT_DECK_PTY_DEBUG=1`.
fn debug_log_path(session_id: &str) -> Option<PathBuf> {
    if std::env::var("AGENT_DECK_PTY_DEBUG").ok().as_deref() != Some("1") {
        return None;
    }
    let id = if valid_session_id(session_id) { session_id } else { DEFAULT_SESSION };
    let base = std::env::var("HOME")
        .or_else(|_| std::env::var("USERPROFILE"))
        .map(PathBuf::from)
        .unwrap_or_else(|_| std::env::temp_dir());
    Some(base.join(format!("agent-deck-pty-debug-{id}.log")))
}

fn open_debug_log_append(path: &Path) -> Option<std::fs::File> {
    let mut opts = std::fs::OpenOptions::new();
    opts.create(true).append(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        opts.mode(0o600);
    }
    opts.open(path).ok()
}

fn debug_log_marker(session_id: &str, text: &str) {
    let Some(path) = debug_log_path(session_id) else {
        return;
    };
    let millis = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0);
    if let Some(mut f) = open_debug_log_append(&path) {
        use std::io::Write as _;
        let _ = writeln!(f, "\n[agent-ui @ {millis}ms] {text}");
    }
}

#[derive(Serialize, Clone)]
struct PtyOutputPayload {
    // Raw bytes, not a decoded String: a fixed-size PTY read can end in the
    // middle of a multi-byte UTF-8 character, and independently
    // lossy-decoding each chunk would replace both halves of that character
    // with U+FFFD. Sending raw bytes and letting xterm.js's own UTF-8
    // decoder (which correctly buffers a partial trailing sequence across
    // separate `write()` calls) handle it avoids that corruption entirely.
    data: Vec<u8>,
}

#[derive(Serialize, Deserialize, Clone, Debug, PartialEq)]
pub struct PtyPromptPayload {
    pub prompt_type: String, // "confirm" | "login"
    pub message: String,
    pub options: Option<Vec<String>>,
    pub url: Option<String>,
    // Literal bytes to write to the PTY for each entry of `options` (same
    // index). Set for arrow-key menus whose option order differs between
    // CLIs (e.g. the folder-trust dialog lists "Yes" first in agy but
    // "No, exit" first in Claude Code), so the response is chosen by
    // position rather than by matching the label text. When absent, the
    // frontend falls back to its label-based mapping (promptResponse.ts).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub inputs: Option<Vec<String>>,
}

/// PTY reader chunk size (bytes). Larger than 1 KiB to cut read() syscalls
/// and heap allocations during high-throughput output (app_specs.md 5.7.5).
pub(crate) const PTY_READ_BUF_SIZE: usize = 16 * 1024;
/// High-refresh batching window: 6 ms (~166 Hz) keeps up with 120 Hz (8.33 ms)
/// and 144 Hz (6.94 ms) displays without flooding IPC.
pub(crate) const PTY_FLUSH_INTERVAL: std::time::Duration = std::time::Duration::from_millis(6);
/// Short idle timeout so interactive key echoes flush with <= 2 ms backend delay.
pub(crate) const PTY_IDLE_TIMEOUT: std::time::Duration = std::time::Duration::from_millis(2);
/// Immediate flush size threshold (bytes) during sustained bursts.
pub(crate) const PTY_FLUSH_MAX_BYTES: usize = 32 * 1024;

// Precompiled regexes for ANSI stripping and prompt detection so hot-path
// flushes (up to ~166 Hz) never recompile patterns.
fn re_col_move() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"\x1b\[[0-9]*[GC]").unwrap())
}

fn re_ansi() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"[\x1b\x9b]\[[()#;?]*(?:[0-9]{1,4}(?:;[0-9]{0,4})*)?[0-9A-ORZcf-nqry=><]").unwrap()
    })
}

fn re_numbered_q() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"Do you want [^?\n]{0,300}\?").unwrap())
}

fn re_numbered_item() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"(?:^|\s)(?:❯\s*)?([1-9])\.\s").unwrap())
}

fn re_login_url() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"https://[a-zA-Z0-9./?=&_%:-]*(oauth|auth|device)[a-zA-Z0-9./?=&_%:-]*").unwrap())
}

fn re_permission_cmd() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"permission for:\s*\r?\n?\s*([^\r\n]+)").unwrap())
}

fn re_confirm() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    // Keyword and "[y/N]" on the SAME line, close together: the prompt window
    // (PromptWindow) joins up to 2 KB of consecutive output, and an unbounded
    // `[\s\S]*?` let unrelated lines combine into a false prompt (v0.3.5-rc1).
    RE.get_or_init(|| Regex::new(r"(?i)\b(confirm|proceed|are you sure|y/n|yes/no)\b[^\r\n]{0,80}?\[([yY]/[nN]|[yY]es/[nN]o)\]").unwrap())
}

// Strip ANSI helper on backend to parse clean prompt patterns
pub fn strip_ansi_rust(text: &str) -> String {
    // Claude Code (Ink) draws the gap between words as an absolute/relative
    // cursor column move (ESC[<n>G / ESC[<n>C) rather than a space
    // character, so plain stripping glues "Yes, I trust" into "Yes,Itrust".
    // Turn those moves into a space first so phrase matching still works.
    let text = re_col_move().replace_all(text, " ");
    let text = text.as_ref();
    re_ansi().replace_all(text, "").to_string()
}

const ARROW_DOWN: &str = "\x1b[B";

// Keys that pick entry `i` of an arrow-key menu whose cursor starts on the
// first entry: i down-arrows, then Enter.
fn menu_inputs(count: usize) -> Vec<String> {
    (0..count).map(|i| format!("{}\r", ARROW_DOWN.repeat(i))).collect()
}

fn collapse_ws(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn detect_numbered_menu(text: &str) -> Option<PtyPromptPayload> {
    let q = re_numbered_q().find_iter(text).last()?;
    let rest = &text[q.end()..];
    let footer = rest.find("Esc to cancel")?;
    let body = &rest[..footer];

    let marks: Vec<(usize, usize, u32)> = re_numbered_item()
        .captures_iter(body)
        .map(|c| {
            let m = c.get(0).unwrap();
            let n: u32 = c[1].parse().unwrap_or(0);
            (m.start(), m.end(), n)
        })
        .collect();
    // Must be a consecutive 1..N list with at least two entries.
    if marks.len() < 2 || marks.iter().enumerate().any(|(i, m)| m.2 != (i as u32) + 1) {
        return None;
    }

    let mut options = Vec::new();
    for (i, m) in marks.iter().enumerate() {
        let end = marks.get(i + 1).map(|n| n.0).unwrap_or(body.len());
        let label = collapse_ws(&body[m.1..end]);
        let label = label.trim_end_matches(|c: char| c == '·' || c.is_whitespace()).to_string();
        let label = if label.chars().count() > 90 {
            format!("{}…", label.chars().take(89).collect::<String>())
        } else {
            label
        };
        options.push(format!("{}. {}", m.2, label));
    }
    let inputs = menu_inputs(options.len());
    Some(PtyPromptPayload {
        prompt_type: "confirm".to_string(),
        message: collapse_ws(q.as_str()),
        options: Some(options),
        url: None,
        inputs: Some(inputs),
    })
}

/// Allowlist of authentication hosts that may be auto-opened in the OS browser
/// when detected in PTY output. Prevents arbitrary URLs containing "auth" /
/// "oauth" / "device" (e.g. from untrusted repo output or web search results
/// in a background tab) from launching phishing pages automatically.
pub(crate) fn is_allowed_login_url(url: &str) -> bool {
    let Some(rest) = url.strip_prefix("https://") else {
        return false;
    };
    let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
    // Reject userinfo (`https://accounts.google.com@evil.com/...`).
    if authority.contains('@') || authority.is_empty() {
        return false;
    }
    let host = authority.split(':').next().unwrap_or("").to_ascii_lowercase();
    const ALLOWED_HOSTS: &[&str] = &[
        "accounts.google.com",
        "oauth2.googleapis.com",
        "claude.ai",
        "console.anthropic.com",
        "auth.anthropic.com",
        "login.microsoftonline.com",
        "github.com",
    ];
    ALLOWED_HOSTS.iter().any(|allowed| host == *allowed)
}

// Detect prompts (y/n, folder path, login oauth url) from text
pub fn detect_prompts(text: &str) -> Option<PtyPromptPayload> {
    // 0. Generic "[y/N]"-style tool permission prompt
    if text.contains("Allow tool execution?") || text.contains("Allow file edit?") || text.contains("Allow web search?") || text.contains("Allow tool call?") {
        return Some(PtyPromptPayload {
            prompt_type: "confirm".to_string(),
            message: "The agent is requesting tool/file permission.".to_string(),
            options: Some(vec!["y".to_string(), "n".to_string()]),
            url: None,
            inputs: None,
        });
    }

    // 1. Login/Authentication URL (Google OAuth / Claude / GitHub / Microsoft device login)
    if let Some(mat) = re_login_url().find(text) {
        let candidate = mat.as_str();
        if is_allowed_login_url(candidate) {
            return Some(PtyPromptPayload {
                prompt_type: "login".to_string(),
                message: "Authentication login requested. The URL has been opened in your browser.".to_string(),
                options: None,
                url: Some(candidate.to_string()),
                inputs: None,
            });
        }
    }

    // 2. Folder Trust Check. agy: "Do you trust the contents of this
    // project?" with "Yes, I trust this folder" listed first. Claude Code:
    // "Quick safety check: Is this a project you created or one you trust?"
    // with "No, exit" listed first (and pre-selected). Both are arrow-key
    // menus starting on the first entry, so order the buttons -- and the
    // keys each one sends -- by where each option actually appears.
    if text.contains("Do you trust the contents of this project?") || text.contains("Yes, I trust this folder") {
        let yes = "Yes, I trust this folder";
        let no = "No, exit";
        let options: Vec<String> = match (text.find(yes), text.find(no)) {
            (Some(y), Some(n)) if n < y => vec![no.to_string(), yes.to_string()],
            _ => vec![yes.to_string(), no.to_string()],
        };
        let inputs = menu_inputs(options.len());
        return Some(PtyPromptPayload {
            prompt_type: "confirm".to_string(),
            message: "Do you trust the contents of this folder? The agent will be able to read, edit, and execute files here.".to_string(),
            options: Some(options),
            url: None,
            inputs: Some(inputs),
        });
    }

    // 2b. Numbered permission menu (Claude Code): "Do you want to proceed?",
    // "Do you want to make this edit to foo.txt?", "Do you want to create
    // foo.txt?" ... followed by "❯ 1. Yes  2. Yes, and ...  N. No" and an
    // "Esc to cancel" footer.
    if let Some(p) = detect_numbered_menu(text) {
        return Some(p);
    }

    // 3. Tool/Command Permission Request Prompt
    if text.contains("Requesting permission for:") || (text.contains("Do you want to proceed?") && !text.contains("[y/N]")) {
        let mut cmd_name = "command".to_string();
        if let Some(caps) = re_permission_cmd().captures(text) {
            cmd_name = caps.get(1).map_or("command".to_string(), |m| m.as_str().trim().to_string());
        }
        return Some(PtyPromptPayload {
            prompt_type: "confirm".to_string(),
            message: format!("Command permission requested for: `{}`. Do you want to proceed?", cmd_name),
            options: Some(vec![
                "Yes".to_string(),
                "Yes, and always allow in this conversation".to_string(),
                "Yes, and always allow (Persist to settings.json)".to_string(),
                "No".to_string(),
            ]),
            url: None,
            inputs: None,
        });
    }

    // 4. Y/N Confirmation
    // Proceed [y/N], Confirm [yes/no], procedd (y/n), Are you sure? [y/N]
    if re_confirm().is_match(text) {
        return Some(PtyPromptPayload {
            prompt_type: "confirm".to_string(),
            message: "Interactive confirmation requested.".to_string(),
            options: Some(vec!["Yes".to_string(), "No".to_string()]),
            url: None,
            inputs: None,
        });
    }

    // (A "Folder path input requested." detector used to live here. No engine
    // we run (agy, Claude Code) asks for a path that way, and its pattern --
    // "enter/select/input" followed anywhere later by "path/folder/directory/
    // destination" -- matched ordinary output once PromptWindow started joining
    // chunks, popping up an un-dismissable panel (v0.3.5-rc1). Removed.)

    None
}

// --- Internal Logic (Generic Runtime support for testing) ---

pub(crate) fn is_development_mode(path: &Path) -> bool {
    path.components().any(|c| c.as_os_str() == "target")
}

fn find_dev_project_root(mut path: PathBuf) -> Option<PathBuf> {
    while let Some(parent) = path.parent() {
        if parent.join("src-tauri").exists() {
            return Some(parent.to_path_buf());
        }
        path = parent.to_path_buf();
    }
    None
}

// Peels the OS-specific bundle/exe structure down to the immediate
// container directory, then reports whether that container is an `app/`
// wrapper folder (the old layout: a parent project's installer, e.g.
// agent-deck's install_agent_ui.py, placed agent-ui.app/agent-ui.exe
// directly inside app/, one level below the real project root) or the
// project root itself (the newer layout: the bundle/exe sits directly at
// the project root, with supporting binaries/scripts/venv as an `app/`
// sibling rather than a container). Both resolve_project_root and
// resolve_app_bundle_dir need this same peel, differing only in what they
// return once they know which layout they're looking at — see 2026-07-16's
// fix for agent-deck's root-declutter request (exe/.app moved out of app/
// to the project root; app/ kept as the sibling holding bin/, venv, etc.).
fn peel_to_container(mut path: PathBuf) -> (PathBuf, bool) {
    #[cfg(target_os = "macos")]
    {
        // Traverse up 4 times to get from the raw Mach-O binary out to the
        // folder containing the .app bundle itself:
        // 1. Contents/MacOS/agent-ui -> Contents/MacOS
        // 2. Contents/MacOS -> Contents
        // 3. Contents -> agent-ui.app
        // 4. agent-ui.app -> container (either an app/ wrapper, or the
        //    project root itself if the bundle sits directly there)
        for _ in 0..4 {
            if let Some(parent) = path.parent() {
                path = parent.to_path_buf();
            }
        }
    }

    #[cfg(not(target_os = "macos"))]
    {
        // exe's immediate parent is either an app/ wrapper, or the project
        // root itself if the exe sits directly there.
        if let Some(parent) = path.parent() {
            path = parent.to_path_buf();
        }
    }

    let is_app_wrapper = path
        .file_name()
        .map(|name| name == "app")
        .unwrap_or(false);
    (path, is_app_wrapper)
}

// Expand `${PROJECT_ROOT}` in engine launch args (agent_config.json) to the
// installation's project root, so an engine can be pointed at a file that
// lives in the install regardless of the session's working folder -- e.g.
// Claude Code's `--settings ${PROJECT_ROOT}/.claude/agent-deck-settings.json`
// (written by setup.py). If a `--settings <path>` file doesn't exist (setup
// hasn't run yet / failed), that flag pair is dropped: `claude` hard-fails
// with "Settings file not found" otherwise, and launching without the extra
// permission rules beats not launching at all.
/// `${GUARDRAILS}` in an engine's args: the product's guardrails (the
/// install's AGENTS.md) handed to the agent explicitly, so they apply even
/// when the tab's working folder is outside the install (agy/Claude only
/// auto-load AGENTS.md/CLAUDE.md from the working folder and its parents).
/// Confirmed 2026-11-26: Claude Code honours `--append-system-prompt`;
/// agy loads AGENTS.md from an `--add-dir` folder instead.
pub(crate) const GUARDRAILS_PLACEHOLDER: &str = "${GUARDRAILS}";
const EMBEDDED_GUARDRAILS: &str = include_str!("../../release/AGENTS.release.md");

fn format_guardrails(project_root: &Path, body: &str) -> String {
    let root = project_root.to_string_lossy();
    format!(
        "# agent-deck guardrails\n\nThe rules below come from {root}/AGENTS.md (the agent-deck install folder, {root}). \
\"This project\" and paths like files/, tmp/ and python/ in them mean that folder, not your working folder. \
Your working folder is the current directory: keep your file changes inside it (or in the locations the rules allow), \
and never touch folders other agent-deck tabs are working in.\n\n{body}"
    )
}

pub(crate) fn guardrails_text(project_root: &Path) -> Option<String> {
    let body = std::fs::read_to_string(project_root.join("AGENTS.md")).ok()?;
    Some(format_guardrails(project_root, &body))
}

/// Like `resolve_launch_args`, but used by live sessions:
/// - falls back to the embedded `AGENTS.release.md` if `<root>/AGENTS.md` is
///   missing so prompt guardrails are never silently dropped,
/// - returns warnings whenever a `--settings <file>` file had to be skipped so
///   the UI can alert the user instead of silently running without settings.
pub(crate) fn resolve_launch_args_checked(
    args: Vec<String>,
    project_root: &Path,
    use_embedded_guardrails_fallback: bool,
) -> (Vec<String>, Vec<String>) {
    let root = project_root.to_string_lossy();
    let mut warnings = Vec::new();
    let guardrails = if args.iter().any(|a| a == GUARDRAILS_PLACEHOLDER) {
        guardrails_text(project_root).or_else(|| {
            if use_embedded_guardrails_fallback {
                Some(format_guardrails(project_root, EMBEDDED_GUARDRAILS))
            } else {
                None
            }
        })
    } else {
        None
    };
    let mut expanded: Vec<String> = Vec::with_capacity(args.len());
    for a in args {
        if a == GUARDRAILS_PLACEHOLDER {
            match &guardrails {
                Some(text) => expanded.push(text.clone()),
                // No AGENTS.md (dev checkout, odd install): drop the flag too.
                None => { expanded.pop(); }
            }
        } else {
            expanded.push(a.replace("${PROJECT_ROOT}", &root));
        }
    }
    let mut out = Vec::with_capacity(expanded.len());
    let mut i = 0;
    while i < expanded.len() {
        if expanded[i] == "--settings" {
            if let Some(val) = expanded.get(i + 1) {
                let looks_like_json = val.trim_start().starts_with('{');
                if !looks_like_json && !Path::new(val).exists() {
                    warnings.push(format!("Guardrail settings file not found (skipped --settings): {val}"));
                    i += 2;
                    continue;
                }
            }
        }
        out.push(expanded[i].clone());
        i += 1;
    }
    (out, warnings)
}

pub(crate) fn resolve_launch_args(args: Vec<String>, project_root: &Path) -> Vec<String> {
    resolve_launch_args_checked(args, project_root, false).0
}

// Directories that CLI agents' official installers put binaries in but that a
// Finder/Explorer-launched GUI app does NOT inherit on PATH (a GUI app gets
// launchd's minimal PATH on macOS, not the user's shell profile). Claude Code's
// native installer in particular always installs to ~/.local/bin (both OSes),
// so without this `claude` resolves neither via `which` nor inside the PTY.
fn user_bin_dirs(home: Option<&str>) -> Vec<String> {
    let mut dirs: Vec<String> = Vec::new();
    #[cfg(target_os = "macos")]
    {
        dirs.push("/opt/homebrew/bin".to_string());
        dirs.push("/usr/local/bin".to_string());
    }
    if let Some(home) = home {
        if !home.is_empty() {
            dirs.push(Path::new(home).join(".local").join("bin").to_string_lossy().to_string());
        }
    }
    dirs
}

// Prepend `extra` dirs (in order, highest priority first) to `base` PATH,
// skipping any already present as an exact PATH entry.
pub(crate) fn prepend_path_entries(base: &str, extra: &[String]) -> String {
    let sep = if cfg!(target_os = "windows") { ';' } else { ':' };
    let existing: Vec<&str> = base.split(sep).filter(|p| !p.is_empty()).collect();
    let mut front: Vec<String> = Vec::new();
    for dir in extra {
        if !existing.iter().any(|e| e == dir) && !front.contains(dir) {
            front.push(dir.clone());
        }
    }
    if front.is_empty() {
        return base.to_string();
    }
    let joined = front.join(&sep.to_string());
    if base.is_empty() { joined } else { format!("{}{}{}", joined, sep, base) }
}

// PATH for every child process this app spawns (PTY session, pre-launch
// command, `which`/`where` agent detection): app-local bin dirs first, then
// the user-level installer dirs, then the inherited PATH.
pub(crate) fn child_path_env() -> String {
    let base = std::env::var("PATH").unwrap_or_default();
    let home = if cfg!(target_os = "windows") {
        std::env::var("USERPROFILE").ok()
    } else {
        std::env::var("HOME").ok()
    };
    let mut extra: Vec<String> = Vec::new();
    if let Ok(exe_path) = std::env::current_exe() {
        let exe_dir = resolve_app_bundle_dir(exe_path.clone());
        let proj_dir = resolve_project_root(exe_path);
        for p in [
            exe_dir.join("bin"),
            exe_dir.join("app").join("bin"),
            proj_dir.join("bin"),
            proj_dir.join("app").join("bin"),
        ] {
            extra.push(p.to_string_lossy().to_string());
        }
    }
    extra.extend(user_bin_dirs(home.as_deref()));
    prepend_path_entries(&base, &extra)
}

pub(crate) fn resolve_project_root(path: PathBuf) -> PathBuf {
    if is_development_mode(&path) {
        if let Some(dev_root) = find_dev_project_root(path.clone()) {
            return dev_root;
        }
    }

    let (container, is_app_wrapper) = peel_to_container(path);
    if is_app_wrapper {
        // Old layout: container IS app/, so the project root is one more
        // level up.
        container
            .parent()
            .map(|p| p.to_path_buf())
            .unwrap_or(container)
    } else {
        // New layout: the bundle/exe sits directly at the project root, so
        // the container we already peeled down to IS the project root.
        container
    }
}

// Resolve the directory holding supporting binaries/scripts (bin/, the
// bundled Python runtime, venv, etc.) — NOT the project root one level
// further up that resolve_project_root returns in the old layout, nor the
// same directory as the exe/bundle itself in the new layout. This is where
// a sibling `./bin/<agent>` portable install lives (agent.rs's
// detect_agent_internal step 0), which for a macOS .app bundle is NOT simply
// the raw binary's own parent directory (Contents/MacOS/) — that naive
// computation was the bug this function originally fixed.
pub(crate) fn resolve_app_bundle_dir(path: PathBuf) -> PathBuf {
    if is_development_mode(&path) {
        if let Some(dev_root) = find_dev_project_root(path.clone()) {
            return dev_root;
        }
    }

    let (container, is_app_wrapper) = peel_to_container(path);
    if is_app_wrapper {
        // Old layout: container already IS the app/ wrapper we want.
        container
    } else {
        // New layout: the bundle/exe sits at the project root, so the
        // supporting-files directory is the app/ sibling next to it.
        container.join("app")
    }
}

pub(crate) fn get_default_cwd() -> PathBuf {
    if let Ok(exe_path) = std::env::current_exe() {
        return resolve_project_root(exe_path);
    }
    
    // Fallback to home directory without external dirs dependency
    #[cfg(target_os = "windows")]
    {
        if let Ok(home) = std::env::var("USERPROFILE") {
            return PathBuf::from(home);
        }
    }
    if let Ok(home) = std::env::var("HOME") {
        return PathBuf::from(home);
    }
    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("/"))
}

enum PtyMessage {
    Output(Vec<u8>),
    Terminated,
    Error,
}

/// Rolling clean-text window kept across short (2-6 ms) flushes so multi-write
/// prompts (e.g. Ink numbered menus) are still detected when split across chunks.
const PROMPT_TAIL_MAX_BYTES: usize = 2048;
/// Drop stale tail text after an idle pause so unrelated old lines cannot combine
/// with fresh output into a false prompt match.
const PROMPT_TAIL_IDLE_RESET: std::time::Duration = std::time::Duration::from_millis(500);

#[derive(Default)]
pub(crate) struct PromptWindow {
    tail: String,
    last_updated: Option<std::time::Instant>,
}

impl PromptWindow {
    pub(crate) fn push_clean(
        &mut self,
        clean_text: &str,
        now: std::time::Instant,
    ) -> Option<PtyPromptPayload> {
        if let Some(prev) = self.last_updated {
            if now.saturating_duration_since(prev) > PROMPT_TAIL_IDLE_RESET {
                self.tail.clear();
            }
        }
        self.last_updated = Some(now);
        self.tail.push_str(clean_text);

        if let Some(prompt) = detect_prompts(&self.tail) {
            self.tail.clear();
            return Some(prompt);
        }

        if self.tail.len() > PROMPT_TAIL_MAX_BYTES {
            let mut cut = self.tail.len() - PROMPT_TAIL_MAX_BYTES;
            while cut < self.tail.len() && !self.tail.is_char_boundary(cut) {
                cut += 1;
            }
            self.tail.drain(..cut);
        }
        None
    }
}

fn emit_output<R: tauri::Runtime>(
    app: &tauri::AppHandle<R>,
    broadcast_tx: &Option<tokio::sync::broadcast::Sender<crate::web_server::WsServerEvent>>,
    output_channel: Option<&tauri::ipc::Channel<tauri::ipc::InvokeResponseBody>>,
    prompt_window: &mut PromptWindow,
    session_id: &str,
    data: &[u8],
) {
    crate::quit_guard::note_output_for(session_id);
    let main = session_id == DEFAULT_SESSION;
    if let Some(ch) = output_channel {
        // High-refresh binary IPC path (app_specs.md 5.7.5): send raw bytes
        // straight to this session's channel, skipping JSON array serialization
        // and the legacy duplicate `pty-output` event.
        let _ = ch.send(tauri::ipc::InvokeResponseBody::Raw(data.to_vec()));
        if main {
            if let Some(ref tx) = broadcast_tx {
                let _ = tx.send(crate::web_server::WsServerEvent::Output(data.to_vec()));
            }
        }
    } else {
        let _ = app.emit("session-output", SessionOutputPayload { session_id: session_id.to_string(), data: data.to_vec() });
        if main {
            let _ = app.emit("pty-output", PtyOutputPayload { data: data.to_vec() });
            if let Some(ref tx) = broadcast_tx {
                let _ = tx.send(crate::web_server::WsServerEvent::Output(data.to_vec()));
            }
        }
    }

    // Prompt detection runs after the bytes have already been dispatched to the
    // frontend so ANSI stripping / regex matching stays off the render critical path.
    // Lossy-decoding here is fine even if it mangles a boundary-spanning character:
    // this text is only used for prompt-pattern matching, not display.
    let raw_data = String::from_utf8_lossy(data);
    let clean_text = strip_ansi_rust(&raw_data);
    if let Some(prompt) = prompt_window.push_clean(&clean_text, std::time::Instant::now()) {
        // If it's a login link from an allowlisted auth host, open default OS browser
        if prompt.prompt_type == "login" {
            if let Some(ref url) = prompt.url {
                if is_allowed_login_url(url) {
                    let _ = app.opener().open_path(url, None::<String>);
                }
            }
        }
        
        let _ = app.emit("session-prompt", SessionPromptPayload { session_id: session_id.to_string(), prompt: prompt.clone() });
        if main {
            let _ = app.emit("pty-prompt", prompt.clone());
            if let Some(ref tx) = broadcast_tx {
                let _ = tx.send(crate::web_server::WsServerEvent::Prompt(prompt));
            }
        }
    }
}

#[cfg(test)]
pub async fn start_pty_internal<R: tauri::Runtime>(
    command: String,
    args: Vec<String>,
    cwd: Option<String>,
    rows: Option<u16>,
    cols: Option<u16>,
    app: tauri::AppHandle<R>,
    state: &PtyState,
) -> Result<(), String> {
    start_session_internal(DEFAULT_SESSION, command, args, cwd, rows, cols, app, state).await
}

#[cfg(test)]
#[allow(clippy::too_many_arguments)]
pub async fn start_session_internal<R: tauri::Runtime>(
    session_id: &str,
    command: String,
    args: Vec<String>,
    cwd: Option<String>,
    rows: Option<u16>,
    cols: Option<u16>,
    app: tauri::AppHandle<R>,
    state: &PtyState,
) -> Result<(), String> {
    start_session_with_channel(session_id, command, args, cwd, rows, cols, None, app, state).await
}

#[allow(clippy::too_many_arguments)]
pub async fn start_session_with_channel<R: tauri::Runtime>(
    session_id: &str,
    command: String,
    args: Vec<String>,
    cwd: Option<String>,
    rows: Option<u16>,
    cols: Option<u16>,
    output_channel: Option<tauri::ipc::Channel<tauri::ipc::InvokeResponseBody>>,
    app: tauri::AppHandle<R>,
    state: &PtyState,
) -> Result<(), String> {
    let sess = state.session(session_id);
    let session_id = session_id.to_string();
    let _ = stop_session(&sess).await;

    // Default to a reasonable size if the frontend didn't report the
    // xterm.js viewport's actual fitted size yet. Whenever this doesn't
    // match what's really being rendered, interactive CLIs that redraw via
    // relative cursor movement (e.g. "up N rows, clear, redraw") can target
    // the wrong row and leave stale content behind instead of overwriting it.
    let rows = rows.unwrap_or(40);
    let cols = cols.unwrap_or(300);

    let pty_system = native_pty_system();

    let pair = pty_system
        .openpty(PtySize {
            rows,
            cols,
            pixel_width: 0,
            pixel_height: 0,
        })
        .map_err(|e| e.to_string())?;

    let project_root = std::env::current_exe()
        .map(resolve_project_root)
        .unwrap_or_else(|_| get_default_cwd());
    let (args, guardrail_warnings) = resolve_launch_args_checked(args, &project_root, true);
    for w in &guardrail_warnings {
        eprintln!("[guardrails] {w}");
        let _ = app.emit("guardrail-warning", serde_json::json!({
            "session_id": &session_id,
            "message": w,
        }));
    }

    let mut cmd = CommandBuilder::new(&command);
    cmd.args(args);
    // Who this session is, for the guard hook and skills (5.7.4): the hook
    // only acts inside agent-deck sessions; AGENT_DECK_TMP is this tab's own
    // temp folder, so the same skill in two tabs doesn't share files.
    let session_tmp = project_root.join("tmp").join("sessions").join(&session_id);
    let _ = std::fs::create_dir_all(&session_tmp);
    cmd.env("AGENT_DECK_SESSION_ID", &session_id);
    cmd.env("AGENT_DECK_ROOT", project_root.to_string_lossy().as_ref());
    cmd.env("AGENT_DECK_TMP", session_tmp.to_string_lossy().as_ref());
    cmd.env("LANG", "en_US.UTF-8");
    cmd.env("LC_ALL", "en_US.UTF-8");
    cmd.env("COLUMNS", cols.to_string());
    cmd.env("LINES", rows.to_string());
    // Ensure the terminal is recognized as a modern UTF-8 capable terminal
    // with 256color/truecolor support. This prevents CLI tools (like agy) from
    // falling back to dumb terminal mode and outputting Unicode characters
    // (like progress spinners) as raw escape sequences like \xxxx.
    cmd.env("TERM", "xterm-256color");
    cmd.env("COLORTERM", "truecolor");
    cmd.env("COLORFGBG", colorfgbg(TERMINAL_IS_DARK.load(std::sync::atomic::Ordering::Relaxed)));
    cmd.env("PYTHONIOENCODING", "utf-8");
    cmd.env("PYTHONUTF8", "1");

    // Add local bin directories to PATH so that command-line tools like marp,
    // agy or claude are directly accessible inside the PTY shell.
    cmd.env("PATH", child_path_env());

    let effective_cwd = match cwd {
        Some(ref cwd_path) if !cwd_path.is_empty() => PathBuf::from(cwd_path),
        _ => get_default_cwd(),
    };
    let canonical_cwd = canonical_folder(&effective_cwd.to_string_lossy())
        .unwrap_or_else(|_| effective_cwd.to_string_lossy().into_owned());
    cmd.cwd(effective_cwd);

    let child = pair.slave.spawn_command(cmd).map_err(|e| e.to_string())?;

    let reader = pair.master.try_clone_reader().map_err(|e| e.to_string())?;
    let writer = pair.master.take_writer().map_err(|e| e.to_string())?;

    *sess.session.lock().await = Some(pair.master);
    *sess.writer.lock().await = Some(writer);
    *sess.child.lock().await = Some(child);
    *sess.cwd.lock().unwrap_or_else(|e| e.into_inner()) = Some(canonical_cwd);
    let my_generation = sess.generation.fetch_add(1, std::sync::atomic::Ordering::SeqCst) + 1;
    let child_handle = sess.child.clone();
    let cwd_handle = sess.cwd.clone();
    let generation_handle = sess.generation.clone();

    // Opt-in raw PTY byte log (only written when AGENT_DECK_PTY_DEBUG=1).
    let debug_log_path = debug_log_path(&session_id);
    if let Some(ref p) = debug_log_path {
        if let Some(f) = open_debug_log_append(p) {
            let _ = f.set_len(0);
        }
        debug_log_marker(&session_id, &format!("start_pty rows={rows} cols={cols}"));
    }

    let app_clone = app.clone();
    let broadcast_tx = state.broadcast_tx.read().await.clone();
    let (tx, mut rx) = tokio::sync::mpsc::channel::<PtyMessage>(1024);

    // Spawn PTY reader thread that pushes read chunks to the channel
    let debug_log_path_clone = debug_log_path.clone();
    thread::spawn(move || {
        let mut reader = reader;
        let mut buffer = vec![0u8; PTY_READ_BUF_SIZE];
        loop {
            match reader.read(&mut buffer) {
                Ok(0) => {
                    let _ = tx.blocking_send(PtyMessage::Terminated);
                    break;
                }
                Ok(n) => {
                    if let Some(ref p) = debug_log_path_clone {
                        if let Some(mut f) = open_debug_log_append(p) {
                            use std::io::Write as _;
                            let _ = f.write_all(&buffer[..n]);
                        }
                    }

                    if tx.blocking_send(PtyMessage::Output(buffer[..n].to_vec())).is_err() {
                        break;
                    }
                }
                Err(_) => {
                    let _ = tx.blocking_send(PtyMessage::Error);
                    break;
                }
            }
        }
    });

    // Spawn tokio task that flushes accumulated output to the frontend with
    // high-refresh batching (app_specs.md 5.7.5).
    tokio::spawn(async move {
        let mut accumulated = Vec::with_capacity(PTY_FLUSH_MAX_BYTES);
        let mut prompt_window = PromptWindow::default();
        let mut last_flush = std::time::Instant::now()
            .checked_sub(PTY_FLUSH_INTERVAL)
            .unwrap_or_else(std::time::Instant::now);
        // The session also ends when its process exits, even if the output
        // pipe never reports EOF. Confirmed on Windows (2026-11-26): ConPTY
        // kept the pipe open after `self_update.py apply` exited, so
        // "terminated" never fired and the app never restarted into the
        // update (the same root cause as installers that "never finish").
        let mut last_exit_check = std::time::Instant::now();
        let mut exited_at: Option<std::time::Instant> = None;

        loop {
            // Only arm the short 2 ms idle flush timer when bytes are actually
            // buffered; when completely idle, sleep up to CHILD_EXIT_POLL so
            // background tabs do not wake tokio hundreds of times per second.
            let wait = if accumulated.is_empty() {
                CHILD_EXIT_POLL
            } else {
                PTY_IDLE_TIMEOUT
            };
            match tokio::time::timeout(wait, rx.recv()).await {
                Ok(Some(PtyMessage::Output(chunk))) => {
                    accumulated.extend_from_slice(&chunk);

                    // Flush immediately if buffer size is large (>= 32 KB)
                    // or if the high-refresh flush interval (6 ms) has elapsed.
                    if accumulated.len() >= PTY_FLUSH_MAX_BYTES || last_flush.elapsed() >= PTY_FLUSH_INTERVAL {
                        emit_output(&app_clone, &broadcast_tx, output_channel.as_ref(), &mut prompt_window, &session_id, &accumulated);
                        accumulated.clear();
                        last_flush = std::time::Instant::now();
                    }
                }
                Ok(Some(PtyMessage::Terminated)) => {
                    if !accumulated.is_empty() {
                        emit_output(&app_clone, &broadcast_tx, output_channel.as_ref(), &mut prompt_window, &session_id, &accumulated);
                    }
                    if generation_handle.load(std::sync::atomic::Ordering::SeqCst) == my_generation {
                        *cwd_handle.lock().unwrap_or_else(|e| e.into_inner()) = None;
                    }
                    emit_status(&app_clone, &broadcast_tx, &session_id, "terminated");
                    break;
                }
                Ok(Some(PtyMessage::Error)) => {
                    if !accumulated.is_empty() {
                        emit_output(&app_clone, &broadcast_tx, output_channel.as_ref(), &mut prompt_window, &session_id, &accumulated);
                    }
                    if generation_handle.load(std::sync::atomic::Ordering::SeqCst) == my_generation {
                        *cwd_handle.lock().unwrap_or_else(|e| e.into_inner()) = None;
                    }
                    emit_status(&app_clone, &broadcast_tx, &session_id, "error");
                    break;
                }
                Ok(None) => {
                    break;
                }
                Err(_) => {
                    // Short idle timeout with buffered bytes -> flush immediately
                    // to keep interactive inputs responsive.
                    if !accumulated.is_empty() {
                        emit_output(&app_clone, &broadcast_tx, output_channel.as_ref(), &mut prompt_window, &session_id, &accumulated);
                        accumulated.clear();
                        last_flush = std::time::Instant::now();
                    }
                    if last_exit_check.elapsed() >= CHILD_EXIT_POLL {
                        last_exit_check = std::time::Instant::now();
                        match exited_at {
                            None => match child_exit_state(&child_handle, &generation_handle, my_generation) {
                                ChildState::Exited => exited_at = Some(std::time::Instant::now()),
                                ChildState::Superseded => break, // stopped/replaced: not ours to report
                                ChildState::Running => {}
                            },
                            // A moment for the last output to arrive, then end
                            // the session as if the pipe had closed.
                            Some(t) if t.elapsed() >= CHILD_EXIT_GRACE => {
                                if generation_handle.load(std::sync::atomic::Ordering::SeqCst) == my_generation {
                                    *cwd_handle.lock().unwrap_or_else(|e| e.into_inner()) = None;
                                    emit_status(&app_clone, &broadcast_tx, &session_id, "terminated");
                                }
                                break;
                            }
                            Some(_) => {}
                        }
                    }
                }
            }
        }
    });

    Ok(())
}

/// How often a session checks whether its process has exited, and how long
/// it then waits for trailing output before reporting "terminated".
const CHILD_EXIT_POLL: std::time::Duration = std::time::Duration::from_millis(250);
const CHILD_EXIT_GRACE: std::time::Duration = std::time::Duration::from_millis(500);

#[derive(Debug, PartialEq)]
pub(crate) enum ChildState {
    Running,
    Exited,
    /// This session was stopped or replaced by a newer one.
    Superseded,
}

pub(crate) fn child_exit_state(
    child: &Arc<Mutex<Option<Box<dyn portable_pty::Child + Send + Sync>>>>,
    generation: &std::sync::atomic::AtomicU64,
    mine: u64,
) -> ChildState {
    if generation.load(std::sync::atomic::Ordering::SeqCst) != mine {
        return ChildState::Superseded;
    }
    let Ok(mut guard) = child.try_lock() else { return ChildState::Running };
    match guard.as_mut() {
        None => ChildState::Superseded, // stop_pty took it (and reports itself)
        Some(c) => match c.try_wait() {
            Ok(Some(_)) => ChildState::Exited,
            _ => ChildState::Running,
        },
    }
}

pub async fn stop_pty_internal(state: &PtyState) -> Result<(), String> {
    stop_session(&state.session(DEFAULT_SESSION)).await
}

pub async fn stop_session(sess: &PtySession) -> Result<(), String> {
    *sess.cwd.lock().unwrap_or_else(|e| e.into_inner()) = None;

    let mut child_guard = sess.child.lock().await;
    if let Some(mut child) = child_guard.take() {
        let _ = child.kill();
    }

    let mut writer_guard = sess.writer.lock().await;
    *writer_guard = None;

    let mut session_guard = sess.session.lock().await;
    *session_guard = None;

    Ok(())
}

pub async fn write_to_pty_internal(input: String, state: &PtyState) -> Result<(), String> {
    write_to_session(input, &state.session(DEFAULT_SESSION)).await
}

pub async fn write_to_session(input: String, sess: &PtySession) -> Result<(), String> {
    let mut writer_guard = sess.writer.lock().await;
    if let Some(ref mut writer) = *writer_guard {
        writer
            .write_all(input.as_bytes())
            .map_err(|e| e.to_string())?;
        writer.flush().map_err(|e| e.to_string())?;
        Ok(())
    } else {
        Err("PTY session not started or writer not available".to_string())
    }
}

pub async fn resize_pty_internal(rows: u16, cols: u16, state: &PtyState) -> Result<(), String> {
    resize_session(DEFAULT_SESSION, rows, cols, &state.session(DEFAULT_SESSION)).await
}

pub async fn resize_session(session_id: &str, rows: u16, cols: u16, sess: &PtySession) -> Result<(), String> {
    let session_guard = sess.session.lock().await;
    if let Some(ref master) = *session_guard {
        debug_log_marker(session_id, &format!("resize_pty rows={rows} cols={cols}"));
        master
            .resize(PtySize {
                rows,
                cols,
                pixel_width: 0,
                pixel_height: 0,
            })
            .map_err(|e| e.to_string())?;
    }
    Ok(())
}

// --- Tauri Command Wrapper ---

#[tauri::command]
#[allow(clippy::too_many_arguments)]
pub async fn start_pty(
    command: String,
    args: Vec<String>,
    cwd: Option<String>,
    rows: Option<u16>,
    cols: Option<u16>,
    session_id: Option<String>,
    on_output: Option<tauri::ipc::JavaScriptChannelId>,
    webview: tauri::Webview,
    app: AppHandle,
    state: State<'_, PtyState>,
) -> Result<(), String> {
    let id = resolve_session_id(session_id)?;
    state.check_can_start(&id, cwd.as_deref())?;
    let output_channel = on_output
        .map(|chan_id| chan_id.channel_on::<tauri::Wry, tauri::ipc::InvokeResponseBody>(webview));
    start_session_with_channel(&id, command, args, cwd, rows, cols, output_channel, app, &state).await
}

#[tauri::command]
pub async fn resize_pty(
    rows: u16,
    cols: u16,
    session_id: Option<String>,
    state: State<'_, PtyState>,
) -> Result<(), String> {
    let id = resolve_session_id(session_id)?;
    resize_session(&id, rows, cols, &state.session(&id)).await
}

#[tauri::command]
pub async fn write_to_pty(
    input: String,
    session_id: Option<String>,
    state: State<'_, PtyState>,
) -> Result<(), String> {
    let id = resolve_session_id(session_id)?;
    write_to_session(input, &state.session(&id)).await
}

#[tauri::command]
pub async fn stop_pty(session_id: Option<String>, state: State<'_, PtyState>) -> Result<(), String> {
    let id = resolve_session_id(session_id)?;
    stop_session(&state.session(&id)).await
}

/// Remove a closed session's per-tab temp directory (`<root>/tmp/sessions/<id>`).
pub(crate) fn remove_session_tmp(project_root: &Path, session_id: &str) {
    if !valid_session_id(session_id) {
        return;
    }
    let dir = project_root.join("tmp").join("sessions").join(session_id);
    if dir.exists() {
        let _ = std::fs::remove_dir_all(&dir);
    }
}

/// Stop a session and forget it (its tab was closed).
#[tauri::command]
pub async fn close_pty_session(session_id: String, state: State<'_, PtyState>) -> Result<(), String> {
    let id = resolve_session_id(Some(session_id))?;
    stop_session(&state.session(&id)).await?;
    state.remove(&id);
    crate::quit_guard::forget_session(&id);
    if let Ok(exe) = std::env::current_exe() {
        remove_session_tmp(&resolve_project_root(exe), &id);
    }
    Ok(())
}

/// Stop every running session except `keep_session_id` (used before self-update
/// so other tabs don't race with file replacement or keep files locked).
#[tauri::command]
pub async fn stop_other_sessions(keep_session_id: String, state: State<'_, PtyState>) -> Result<(), String> {
    let keep = resolve_session_id(Some(keep_session_id))?;
    for id in state.session_ids() {
        if id != keep {
            let _ = stop_session(&state.session(&id)).await;
        }
    }
    Ok(())
}

#[tauri::command]
pub async fn force_kill_pty(session_id: Option<String>, app: AppHandle, state: State<'_, PtyState>) -> Result<(), String> {
    let id = resolve_session_id(session_id)?;
    let sess = state.session(&id);
    let mut child_guard = sess.child.lock().await;
    if let Some(mut child) = child_guard.take() {
        #[cfg(target_os = "windows")]
        {
            if let Some(pid) = child.process_id() {
                let _ = std::process::Command::new("taskkill")
                    .args(&["/F", "/T", "/PID", &pid.to_string()])
                    .output();
            } else {
                let _ = child.kill();
            }
        }
        #[cfg(not(target_os = "windows"))]
        {
            if let Some(pid) = child.process_id() {
                let _ = std::process::Command::new("kill")
                    .args(&["-9", &format!("-{}", pid)])
                    .output();
            } else {
                let _ = child.kill();
            }
        }
    }
    drop(child_guard);

    *sess.cwd.lock().unwrap_or_else(|e| e.into_inner()) = None;
    let mut writer_guard = sess.writer.lock().await;
    *writer_guard = None;
    drop(writer_guard);

    let mut session_guard = sess.session.lock().await;
    *session_guard = None;
    drop(session_guard);

    let broadcast_tx = state.broadcast_tx.read().await.clone();
    emit_status(&app, &broadcast_tx, &id, "terminated");

    Ok(())
}

#[derive(Clone, Debug, Serialize, serde::Deserialize, PartialEq)]
pub struct SessionEntry {
    pub id: String,
    pub label: String,
    pub cwd: String,
}

pub(crate) const SESSION_REGISTRY_FILE: &str = "agent-deck-sessions.json";

/// Every tab's id, label and working folder, written to
/// <root>/tmp/agent-deck-sessions.json for the guard hook (it refuses writes
/// into another tab's folder) and kept for the quit dialog's tab names.
pub(crate) fn write_session_registry(root: &Path, entries: &[SessionEntry]) -> std::io::Result<()> {
    let dir = root.join("tmp");
    std::fs::create_dir_all(&dir)?;
    let json = serde_json::to_string_pretty(&serde_json::json!({ "sessions": entries })).unwrap_or_default();
    let tmp = dir.join(format!("{SESSION_REGISTRY_FILE}.tmp"));
    let dest = dir.join(SESSION_REGISTRY_FILE);
    std::fs::write(&tmp, &json)?;
    // On Windows, a guard hook reading the registry at the exact instant we
    // rename can transiently cause a sharing violation; retry briefly.
    let mut last_err = None;
    for attempt in 0..5 {
        match std::fs::rename(&tmp, &dest) {
            Ok(()) => return Ok(()),
            Err(e) => {
                last_err = Some(e);
                std::thread::sleep(std::time::Duration::from_millis(20 * (attempt + 1)));
            }
        }
    }
    Err(last_err.unwrap())
}

/// Clear the session registry on app exit so stale tab entries never linger.
pub fn clear_session_registry_on_exit() {
    if let Ok(exe) = std::env::current_exe() {
        let root = resolve_project_root(exe);
        let _ = write_session_registry(&root, &[]);
    }
}

#[tauri::command]
pub fn set_session_registry(entries: Vec<SessionEntry>) -> Result<(), String> {
    // Folders as the hook will compare them: absolute, symlinks resolved,
    // "" (the app's location) made explicit.
    let entries: Vec<SessionEntry> = entries
        .into_iter()
        .filter(|e| valid_session_id(&e.id))
        .map(|e| SessionEntry { cwd: canonical_folder(&e.cwd).unwrap_or(e.cwd.clone()), ..e })
        .collect();
    crate::quit_guard::set_session_labels(entries.iter().map(|e| (e.id.clone(), e.label.clone())).collect());
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let root = resolve_project_root(exe);
    crate::cli_sessions::hold_app_lock(&root);
    write_session_registry(&root, &entries).map_err(|e| e.to_string())
}

/// A tab's working folder as an absolute, symlink-resolved path, so two tabs
/// can be compared (app_specs.md 5.7.4: the same or a nested folder may not
/// be open in two tabs). "" = the app's own location (the default folder).
/// Windows' verbatim prefix (\\?\) from canonicalize is dropped so paths
/// read like the ones the folder picker returns.
pub(crate) fn canonical_folder(path: &str) -> Result<String, String> {
    let p = if path.trim().is_empty() { get_default_cwd() } else { PathBuf::from(path) };
    let c = std::fs::canonicalize(&p).map_err(|e| format!("{}: {e}", p.display()))?;
    let s = c.to_string_lossy().into_owned();
    Ok(s.strip_prefix(r"\\?\").map(str::to_string).unwrap_or(s))
}

#[tauri::command]
pub fn resolve_session_folder(path: String) -> Result<String, String> {
    canonical_folder(&path)
}

#[tauri::command]
pub fn get_app_bundle_dir() -> Result<String, String> {
    if let Ok(exe_path) = std::env::current_exe() {
        Ok(resolve_app_bundle_dir(exe_path).to_string_lossy().to_string())
    } else {
        Err("Failed to get current executable path".to_string())
    }
}

// --- Test Code ---

#[cfg(test)]
mod tests {
    use super::*;

    fn spawn_short_lived() -> Box<dyn portable_pty::Child + Send + Sync> {
        let pair = native_pty_system()
            .openpty(PtySize { rows: 10, cols: 40, pixel_width: 0, pixel_height: 0 })
            .unwrap();
        let mut cmd = if cfg!(windows) {
            let mut c = CommandBuilder::new("cmd");
            c.args(["/C", "exit 0"]);
            c
        } else {
            CommandBuilder::new("true")
        };
        cmd.cwd(std::env::temp_dir());
        let child = pair.slave.spawn_command(cmd).unwrap();
        // keep the master alive like a real session (pipe stays open)
        std::mem::forget(pair.master);
        child
    }

    #[tokio::test]
    async fn detects_a_finished_process_even_with_the_pipe_open() {
        // Windows 2026-11-26: ConPTY kept the pipe open after the update
        // script exited -> "terminated" never fired -> no restart.
        let child = Arc::new(Mutex::new(Some(spawn_short_lived())));
        let generation = std::sync::atomic::AtomicU64::new(7);
        let mut state = ChildState::Running;
        for _ in 0..100 {
            state = child_exit_state(&child, &generation, 7);
            if state == ChildState::Exited {
                break;
            }
            tokio::time::sleep(std::time::Duration::from_millis(100)).await;
        }
        assert_eq!(state, ChildState::Exited);
    }

    #[tokio::test]
    async fn a_stopped_or_newer_session_is_not_reported_as_ours() {
        let child: Arc<Mutex<Option<Box<dyn portable_pty::Child + Send + Sync>>>> = Arc::new(Mutex::new(None));
        let generation = std::sync::atomic::AtomicU64::new(3);
        assert_eq!(child_exit_state(&child, &generation, 3), ChildState::Superseded, "stop_pty took it");
        let child = Arc::new(Mutex::new(Some(spawn_short_lived())));
        assert_eq!(child_exit_state(&child, &generation, 2), ChildState::Superseded, "a newer session started");
    }

    #[test]
    fn session_ids_are_validated() {
        for ok in ["main", "tab-1", "a_b", "x".repeat(64).as_str()] {
            assert!(valid_session_id(ok), "{ok}");
        }
        for bad in ["", "../x", "a b", "tab/1", "x\n", &"x".repeat(65)] {
            assert!(!valid_session_id(bad), "{bad:?}");
        }
        assert_eq!(resolve_session_id(None).unwrap(), DEFAULT_SESSION);
        assert!(resolve_session_id(Some("../etc".into())).is_err());
    }

    #[test]
    fn each_id_has_its_own_session() {
        let state = PtyState::default();
        let a = state.session("tab-a");
        let a2 = state.session("tab-a");
        let b = state.session("tab-b");
        assert!(Arc::ptr_eq(&a.child, &a2.child), "same id -> same session");
        assert!(!Arc::ptr_eq(&a.child, &b.child), "different ids -> separate sessions");
        assert_eq!(state.session_ids(), vec!["tab-a", "tab-b"]);
        state.remove("tab-a");
        assert_eq!(state.session_ids(), vec!["tab-b"]);
    }

    #[tokio::test]
    async fn two_sessions_run_side_by_side_with_separate_output_and_status() {
        use std::sync::Mutex as StdMutex;
        use tauri::Listener;
        let app = tauri::test::mock_app();
        let state = PtyState::default();
        let outputs: Arc<StdMutex<Vec<(String, String)>>> = Arc::default();
        let statuses: Arc<StdMutex<Vec<(String, String)>>> = Arc::default();
        let legacy_outputs: Arc<StdMutex<usize>> = Arc::default();
        {
            let o = outputs.clone();
            app.listen_any("session-output", move |e| {
                let v: serde_json::Value = serde_json::from_str(e.payload()).unwrap();
                let data: Vec<u8> = serde_json::from_value(v["data"].clone()).unwrap();
                o.lock().unwrap().push((v["session_id"].as_str().unwrap().to_string(), String::from_utf8_lossy(&data).into_owned()));
            });
            let st = statuses.clone();
            app.listen_any("session-status", move |e| {
                let v: serde_json::Value = serde_json::from_str(e.payload()).unwrap();
                st.lock().unwrap().push((v["session_id"].as_str().unwrap().to_string(), v["status"].as_str().unwrap().to_string()));
            });
            let l = legacy_outputs.clone();
            app.listen_any("pty-output", move |_| *l.lock().unwrap() += 1);
        }
        let (cmd, args_a, args_b): (&str, Vec<String>, Vec<String>) = if cfg!(windows) {
            ("cmd", vec!["/C".into(), "echo ALPHA-OUT".into()], vec!["/C".into(), "echo BRAVO-OUT".into()])
        } else {
            ("/bin/sh", vec!["-c".into(), "echo ALPHA-OUT".into()], vec!["-c".into(), "echo BRAVO-OUT".into()])
        };
        let tmp = std::env::temp_dir().to_string_lossy().into_owned();
        start_session_internal("tab-a", cmd.into(), args_a, Some(tmp.clone()), Some(10), Some(80), app.handle().clone(), &state).await.unwrap();
        start_session_internal("tab-b", cmd.into(), args_b, Some(tmp), Some(10), Some(80), app.handle().clone(), &state).await.unwrap();

        for _ in 0..100 {
            let done = statuses.lock().unwrap().len() >= 2;
            if done { break; }
            tokio::time::sleep(std::time::Duration::from_millis(100)).await;
        }
        let text = |id: &str| outputs.lock().unwrap().iter().filter(|(s, _)| s == id).map(|(_, t)| t.clone()).collect::<String>();
        assert!(text("tab-a").contains("ALPHA-OUT") && !text("tab-a").contains("BRAVO-OUT"), "{:?}", text("tab-a"));
        assert!(text("tab-b").contains("BRAVO-OUT") && !text("tab-b").contains("ALPHA-OUT"), "{:?}", text("tab-b"));
        let st = statuses.lock().unwrap().clone();
        assert!(st.contains(&("tab-a".into(), "terminated".into())), "{st:?}");
        assert!(st.contains(&("tab-b".into(), "terminated".into())), "{st:?}");
        assert_eq!(*legacy_outputs.lock().unwrap(), 0, "legacy single-session events are for the default session only");
    }

    #[test]
    fn canonical_folder_resolves_symlinks_and_the_default() {
        let base = std::env::temp_dir().join(format!("agentdeck-canon-{}", std::process::id()));
        let real = base.join("real");
        std::fs::create_dir_all(&real).unwrap();
        let canon_real = canonical_folder(real.to_str().unwrap()).unwrap();
        assert!(!canon_real.starts_with(r"\\?\"), "{canon_real}");
        #[cfg(unix)]
        {
            let link = base.join("link");
            let _ = std::fs::remove_file(&link);
            std::os::unix::fs::symlink(&real, &link).unwrap();
            assert_eq!(canonical_folder(link.to_str().unwrap()).unwrap(), canon_real, "symlink -> same folder");
        }
        assert!(!canonical_folder("").unwrap().is_empty(), "default folder");
        assert!(canonical_folder(base.join("missing").to_str().unwrap()).is_err());
        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn guardrails_placeholder_expands_or_disappears_with_its_flag() {
        let base = std::env::temp_dir().join(format!("agentdeck-guard-{}", std::process::id()));
        std::fs::create_dir_all(&base).unwrap();
        let args = vec!["--settings".into(), "{}".into(), "--append-system-prompt".into(), GUARDRAILS_PLACEHOLDER.into()];
        // no AGENTS.md -> flag dropped
        let out = resolve_launch_args(args.clone(), &base);
        assert_eq!(out, vec!["--settings", "{}"]);
        std::fs::write(base.join("AGENTS.md"), "## File Access Policy\nOnly files/ and tmp/.").unwrap();
        let out = resolve_launch_args(args, &base);
        assert_eq!(out[2], "--append-system-prompt");
        assert!(out[3].contains("File Access Policy") && out[3].contains(&*base.to_string_lossy()), "{}", out[3]);
        assert!(out[3].contains("other agent-deck tabs"));
        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn session_registry_is_written_atomically() {
        let base = std::env::temp_dir().join(format!("agentdeck-reg-{}", std::process::id()));
        let entries = vec![SessionEntry { id: "main".into(), label: "アプリの場所".into(), cwd: "/x".into() },
                           SessionEntry { id: "tab-1".into(), label: "proj".into(), cwd: "/p/proj".into() }];
        write_session_registry(&base, &entries).unwrap();
        let v: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(base.join("tmp").join(SESSION_REGISTRY_FILE)).unwrap()).unwrap();
        assert_eq!(v["sessions"][1]["cwd"], "/p/proj");
        assert!(!base.join("tmp").join(format!("{SESSION_REGISTRY_FILE}.tmp")).exists());
        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn exit_timing_is_short() {
        assert!(CHILD_EXIT_POLL <= std::time::Duration::from_millis(500));
        assert!(CHILD_EXIT_GRACE <= std::time::Duration::from_secs(2));
    }

    #[test]
    fn test_resolve_launch_args_expands_project_root() {
        let dir = std::env::temp_dir().join(format!("agentdeck-args-{}", std::process::id()));
        std::fs::create_dir_all(dir.join(".claude")).unwrap();
        std::fs::write(dir.join(".claude").join("agent-deck-settings.json"), "{}").unwrap();
        let out = resolve_launch_args(
            vec!["--settings".into(), "${PROJECT_ROOT}/.claude/agent-deck-settings.json".into(), "--x".into()],
            &dir,
        );
        assert_eq!(out[0], "--settings");
        assert_eq!(out[1], format!("{}/.claude/agent-deck-settings.json", dir.to_string_lossy()));
        assert_eq!(out[2], "--x");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_resolve_launch_args_drops_missing_settings_file() {
        let out = resolve_launch_args(
            vec!["--settings".into(), "${PROJECT_ROOT}/nope.json".into(), "--verbose".into()],
            Path::new("/definitely/not/here"),
        );
        assert_eq!(out, vec!["--verbose".to_string()]);
        // inline JSON settings are kept as-is
        let out = resolve_launch_args(vec!["--settings".into(), "{\"a\":1}".into()], Path::new("/x"));
        assert_eq!(out.len(), 2);
    }

    #[test]
    fn test_prepend_path_entries_adds_missing_in_order_and_skips_existing() {
        let sep = if cfg!(target_os = "windows") { ";" } else { ":" };
        let base = format!("/usr/bin{}/home/u/.local/bin", sep);
        let out = prepend_path_entries(&base, &["/a".to_string(), "/home/u/.local/bin".to_string(), "/a".to_string()]);
        assert_eq!(out, format!("/a{}{}", sep, base));
        // exact-entry match, not substring: /usr/bin present must not hide /usr
        let out2 = prepend_path_entries("/usr/bin", &["/usr".to_string()]);
        assert_eq!(out2, format!("/usr{}/usr/bin", sep));
        assert_eq!(prepend_path_entries("", &["/x".to_string()]), "/x");
    }

    #[test]
    fn test_user_bin_dirs_includes_local_bin_for_claude_native_installer() {
        let dirs = user_bin_dirs(Some("/Users/someone"));
        let expected = Path::new("/Users/someone").join(".local").join("bin").to_string_lossy().to_string();
        assert!(dirs.contains(&expected));
        assert!(!user_bin_dirs(None).iter().any(|d| d.contains(".local")));
    }

    #[test]
    fn test_child_path_env_contains_inherited_path() {
        let inherited = std::env::var("PATH").unwrap_or_default();
        let first = inherited.split(if cfg!(target_os = "windows") { ';' } else { ':' }).next().unwrap_or("").to_string();
        assert!(child_path_env().contains(&first));
    }

    // Real Claude Code 2.1.x folder-trust frame (captured from a PTY):
    // words separated by ESC[<n>G column moves, "No, exit" listed first.
    const CLAUDE_TRUST_RAW: &str = "\x1b[2GQuick\x1b[8Gsafety\x1b[15Gcheck:\x1b[22GIs\x1b[25Gthis\x1b[30Ga\x1b[32Gproject\x1b[40Gyou\x1b[44Gcreated\x1b[52Gor\x1b[55Gone\x1b[59Gyou\x1b[63Gtrust?\r\r\n\x1b[2G\x1b[94m\u{276f}\x1b[4GNo,\x1b[8Gexit\x1b[39m\r\r\n\x1b[4GYes,\x1b[9GI\x1b[11Gtrust\x1b[17Gthis\x1b[22Gfolder\r\r\n\r\r\n\x1b[2G\x1b[37m\x1b[2mEnter\x1b[8Gto\x1b[11Gconfirm\x1b[19G\u{b7}\x1b[21GEsc\x1b[25Gto\x1b[28Gcancel\x1b[22m\x1b[39m\r\r\n";

    #[test]
    fn test_strip_ansi_keeps_word_gaps_drawn_as_column_moves() {
        let clean = strip_ansi_rust(CLAUDE_TRUST_RAW);
        assert!(clean.contains("Yes, I trust this folder"), "{clean}");
        assert!(clean.contains("No, exit"));
    }

    #[test]
    fn test_detect_claude_trust_dialog_orders_no_first() {
        let p = detect_prompts(&strip_ansi_rust(CLAUDE_TRUST_RAW)).unwrap();
        assert_eq!(p.prompt_type, "confirm");
        assert_eq!(p.options.unwrap(), vec!["No, exit", "Yes, I trust this folder"]);
        assert_eq!(p.inputs.unwrap(), vec!["\r".to_string(), "\x1b[B\r".to_string()]);
    }

    #[test]
    fn test_detect_agy_trust_dialog_orders_yes_first() {
        let text = "Do you trust the contents of this project?\n> Yes, I trust this folder\n  No, exit\n";
        let p = detect_prompts(text).unwrap();
        assert_eq!(p.options.unwrap(), vec!["Yes, I trust this folder", "No, exit"]);
        assert_eq!(p.inputs.unwrap(), vec!["\r".to_string(), "\x1b[B\r".to_string()]);
    }

    #[test]
    fn test_detect_claude_numbered_permission_menu() {
        // Real Claude Code 2.1.x Bash permission frame, after strip_ansi_rust.
        let text = " Bash command Create empty hello.txt file touch hello.txt Do you want to proceed? \u{276f} 1. Yes 2. Yes, and always allow access to      /private/tmp/x/permprobe from this project   3. Yes, and switch to auto mode \u{b7} auto mode handles these prompts for you   4. No Esc to cancel \u{b7} Tab to amend";
        let p = detect_prompts(text).unwrap();
        assert_eq!(p.prompt_type, "confirm");
        assert_eq!(p.message, "Do you want to proceed?");
        let opts = p.options.unwrap();
        assert_eq!(opts.len(), 4);
        assert_eq!(opts[0], "1. Yes");
        assert_eq!(opts[1], "2. Yes, and always allow access to /private/tmp/x/permprobe from this project");
        assert!(opts[2].starts_with("3. Yes, and switch to auto mode"));
        assert_eq!(opts[3], "4. No");
        let inputs = p.inputs.unwrap();
        assert_eq!(inputs[0], "\r");
        assert_eq!(inputs[3], "\x1b[B\x1b[B\x1b[B\r");
    }

    #[test]
    fn test_detect_claude_edit_menu() {
        let text = "Do you want to make this edit to notes.md?\n\u{276f} 1. Yes\n  2. Yes, allow all edits during this session (shift+tab)\n  3. No\n\nEsc to cancel";
        let p = detect_prompts(text).unwrap();
        assert_eq!(p.message, "Do you want to make this edit to notes.md?");
        assert_eq!(p.options.unwrap().len(), 3);
    }

    #[test]
    fn test_numbered_menu_requires_footer_and_sequence() {
        assert!(detect_numbered_menu("Do you want to proceed? 1. Yes 2. No").is_none());
        assert!(detect_numbered_menu("Do you want to proceed? 1. Yes 3. No Esc to cancel").is_none());
    }

    #[test]
    fn test_detect_prompts_generic_yn_permission() {
        let text = "Allow tool execution? [y/N]";
        let payload = detect_prompts(text).unwrap();
        assert_eq!(payload.prompt_type, "confirm");
        assert_eq!(payload.message, "The agent is requesting tool/file permission.");
        assert_eq!(payload.options.unwrap(), vec!["y".to_string(), "n".to_string()]);

        let text = "Allow file edit? [y/N]";
        let payload = detect_prompts(text).unwrap();
        assert_eq!(payload.prompt_type, "confirm");

        let text = "Allow web search? [y/N]";
        let payload = detect_prompts(text).unwrap();
        assert_eq!(payload.prompt_type, "confirm");
    }

    #[test]
    fn test_pty_spawn_and_cwd() {
        let pty_system = native_pty_system();
        let pair = pty_system
            .openpty(PtySize {
                rows: 24,
                cols: 80,
                pixel_width: 0,
                pixel_height: 0,
            })
            .unwrap();

        let target_cwd = std::env::temp_dir();
        
        #[cfg(target_os = "windows")]
        let mut cmd = CommandBuilder::new("cmd.exe");
        #[cfg(target_os = "windows")]
        cmd.args(&["/c", "cd"]);

        #[cfg(not(target_os = "windows"))]
        let mut cmd = CommandBuilder::new("pwd");

        cmd.cwd(target_cwd.clone());

        let mut child = pair.slave.spawn_command(cmd).unwrap();
        let mut reader = pair.master.try_clone_reader().unwrap();

        let mut buffer = [0u8; 1024];
        let n = reader.read(&mut buffer).unwrap();
        let output = String::from_utf8_lossy(&buffer[..n]);
        let _ = child.wait().unwrap();

        println!("PTY Output: {}", output);
        println!("Target CWD: {}", target_cwd.to_string_lossy());
        
        assert!(n > 0);
    }

    #[test]
    fn test_strip_ansi_rust() {
        let text_with_colors = "\x1b[31mRed Text\x1b[0m and \x1b[1;34mBold Blue\x1b[0m";
        let clean = strip_ansi_rust(text_with_colors);
        assert_eq!(clean, "Red Text and Bold Blue");
    }

    #[test]
    fn test_detect_login_url() {
        let raw_output = "To sign in, please open the following URL in your browser:\nhttps://accounts.google.com/o/oauth2/device/auth?user_code=ABCD-EFGH\nWaiting for authentication...";
        let prompt = detect_prompts(raw_output);
        assert!(prompt.is_some());
        let p = prompt.unwrap();
        assert_eq!(p.prompt_type, "login");
        assert_eq!(p.url.unwrap(), "https://accounts.google.com/o/oauth2/device/auth?user_code=ABCD-EFGH");
    }

    #[test]
    fn test_login_url_rejects_untrusted_hosts() {
        assert!(is_allowed_login_url("https://accounts.google.com/o/oauth2/auth"));
        assert!(is_allowed_login_url("https://claude.ai/oauth/authorize"));
        assert!(!is_allowed_login_url("https://evil.example.com/oauth/steal"));
        assert!(!is_allowed_login_url("https://accounts.google.com@evil.example.com/oauth"));
        assert!(!is_allowed_login_url("http://accounts.google.com/oauth"));
        // Untrusted URLs in PTY output (e.g. repo docs or web results) must not trigger login open
        assert!(detect_prompts("See https://evil.example.com/oauth/login for details").is_none());
        assert!(detect_prompts("Bio at https://blog.example.com/author/alice").is_none());
    }

    #[test]
    fn test_backend_enforces_session_limit_and_folder_overlap() {
        let state = PtyState::default();
        let base = std::env::temp_dir().join(format!("agentdeck-overlap-{}", std::process::id()));
        let sub = base.join("child");
        let other = std::env::temp_dir().join(format!("agentdeck-other-{}", std::process::id()));
        std::fs::create_dir_all(&sub).unwrap();
        std::fs::create_dir_all(&other).unwrap();

        let s1 = state.session("tab-1");
        *s1.cwd.lock().unwrap() = Some(canonical_folder(base.to_str().unwrap()).unwrap());
        // Same or nested folder must be rejected for another session
        assert!(state.check_can_start("tab-2", Some(base.to_str().unwrap())).is_err());
        assert!(state.check_can_start("tab-2", Some(sub.to_str().unwrap())).is_err());
        // Unrelated folder is fine, and restarting the same session is fine
        assert!(state.check_can_start("tab-2", Some(other.to_str().unwrap())).is_ok());
        assert!(state.check_can_start("tab-1", Some(base.to_str().unwrap())).is_ok());

        // Reaching MAX_SESSIONS rejects a 7th distinct session
        for i in 2..=MAX_SESSIONS {
            let _ = state.session(&format!("tab-{i}"));
        }
        assert!(state.check_can_start("tab-7", Some(other.to_str().unwrap())).is_err());

        let _ = std::fs::remove_dir_all(&base);
        let _ = std::fs::remove_dir_all(&other);
    }

    #[test]
    fn test_resolve_launch_args_checked_fallbacks_and_warns() {
        let dir = std::env::temp_dir().join(format!("agentdeck-checked-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let args = vec![
            "--settings".into(),
            "${PROJECT_ROOT}/.claude/missing.json".into(),
            "--append-system-prompt".into(),
            GUARDRAILS_PLACEHOLDER.into(),
        ];
        let (out, warnings) = resolve_launch_args_checked(args, &dir, true);
        assert_eq!(warnings.len(), 1, "missing --settings must emit a warning");
        assert_eq!(out[0], "--append-system-prompt");
        assert!(out[1].contains("File Access Policy"), "embedded AGENTS.release.md fallback must apply");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_debug_log_is_disabled_by_default_and_tmp_is_cleaned() {
        if std::env::var("AGENT_DECK_PTY_DEBUG").is_err() {
            assert!(debug_log_path("main").is_none());
        }
        let dir = std::env::temp_dir().join(format!("agentdeck-tmpclean-{}", std::process::id()));
        let sess_tmp = dir.join("tmp").join("sessions").join("tab-1");
        std::fs::create_dir_all(&sess_tmp).unwrap();
        std::fs::write(sess_tmp.join("scratch.txt"), "secret").unwrap();
        remove_session_tmp(&dir, "tab-1");
        assert!(!sess_tmp.exists());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_detect_confirm_prompt() {
        let raw_confirm = "Do you want to proceed? [y/N]: ";
        let prompt = detect_prompts(raw_confirm);
        assert!(prompt.is_some());
        let p = prompt.unwrap();
        assert_eq!(p.prompt_type, "confirm");
        assert_eq!(p.options.unwrap(), vec!["Yes".to_string(), "No".to_string()]);
    }

    #[test]
    fn ordinary_output_mentioning_enter_and_folder_is_not_a_prompt() {
        // Regression (v0.3.5-rc1): these used to raise "Folder path input
        // requested." -- a panel with no way to dismiss it.
        for text in [
            "Enter installation directory path: ",
            "To activate the skill, press Enter to\n  continue. Saved to: python/skills-catalog/x/ (catalog folder)\n",
            "Select a skill below.\n... lots of output ...\nSaved to the destination folder\n",
        ] {
            assert!(detect_prompts(text).is_none(), "false prompt for: {text:?}");
        }
    }

    #[test]
    fn prompt_window_does_not_join_unrelated_lines_into_a_prompt() {
        let mut win = PromptWindow::default();
        let t0 = std::time::Instant::now();
        assert!(win.push_clean("Please confirm the settings below.\n", t0).is_none());
        assert!(win
            .push_clean("Options are shown as [y/N] in the docs.\n", t0 + std::time::Duration::from_millis(4))
            .is_none(), "keyword and [y/N] on different lines must not match");
        assert!(win.push_clean("press Enter to\n", t0 + std::time::Duration::from_millis(8)).is_none());
        assert!(win.push_clean("open the catalog folder\n", t0 + std::time::Duration::from_millis(12)).is_none());
    }

    #[test]
    fn confirm_prompt_still_detected_on_one_line() {
        for text in ["Proceed? [y/N] ", "Are you sure you want to delete it? [yes/no]", "Confirm [Y/n]: "] {
            let p = detect_prompts(text).unwrap_or_else(|| panic!("missed: {text:?}"));
            assert_eq!(p.prompt_type, "confirm");
        }
    }

    #[tokio::test]
    async fn test_start_pty_and_emission() {
        use tauri::test::mock_app;
        use tauri::Listener;

        let app = mock_app();
        let handle = app.handle().clone();
        
        let state = PtyState::default();

        #[cfg(target_os = "windows")]
        let cmd = "cmd.exe".to_string();
        #[cfg(target_os = "windows")]
        let args = vec!["/c".to_string(), "echo integration-test".to_string()];

        #[cfg(not(target_os = "windows"))]
        let cmd = "echo".to_string();
        #[cfg(not(target_os = "windows"))]
        let args = vec!["integration-test".to_string()];

        let (tx, mut rx) = tokio::sync::mpsc::channel(10);
        let tx_clone = tx.clone();
        
        handle.listen("pty-output", move |event| {
            if let Ok(payload) = serde_json::from_str::<serde_json::Value>(event.payload()) {
                if let Some(bytes) = payload.get("data").and_then(|v| v.as_array()) {
                    let data: Vec<u8> = bytes
                        .iter()
                        .filter_map(|b| b.as_u64())
                        .map(|b| b as u8)
                        .collect();
                    let text = String::from_utf8_lossy(&data).into_owned();
                    let _ = tx_clone.try_send(text);
                }
            }
        });

        let start_res = start_pty_internal(cmd, args, None, None, None, handle.clone(), &state).await;
        assert!(start_res.is_ok());

        let mut received = String::new();
        let timeout = tokio::time::sleep(tokio::time::Duration::from_secs(3));
        tokio::pin!(timeout);

        loop {
            tokio::select! {
                Some(data) = rx.recv() => {
                    received.push_str(&data);
                    if received.contains("integration-test") {
                        break;
                    }
                }
                _ = &mut timeout => {
                    panic!("Timeout waiting for PTY event. Received: '{}'", received);
                }
            }
        }

        assert!(received.contains("integration-test"));
        
        let stop_res = stop_pty_internal(&state).await;
        assert!(stop_res.is_ok());
    }

    #[test]
    fn test_get_default_cwd() {
        let cwd = get_default_cwd();
        assert!(!cwd.to_string_lossy().is_empty());
        assert!(cwd.exists());
        assert!(cwd.is_dir());
    }

    #[test]
    fn test_resolve_project_root_hierarchy() {
        // Old layout: a parent project's installer (e.g. agent-deck's
        // install_agent_ui.py) placed the bundle/exe inside an app/ wrapper.
        #[cfg(target_os = "macos")]
        {
            let mock_exe = PathBuf::from("/Users/test/agent-deck/app/agent-ui.app/Contents/MacOS/agent-ui");
            let resolved = resolve_project_root(mock_exe);
            assert_eq!(resolved, PathBuf::from("/Users/test/agent-deck"));
        }

        #[cfg(not(target_os = "macos"))]
        {
            // Windows mock path (testing with backslashes on windows, forward slashes on linux)
            let mock_exe = if cfg!(target_os = "windows") {
                PathBuf::from("C:\\Users\\test\\agent-deck\\app\\agent-ui.exe")
            } else {
                PathBuf::from("/home/test/agent-deck/app/agent-ui.exe")
            };
            let resolved = resolve_project_root(mock_exe.clone());

            let expected = if cfg!(target_os = "windows") {
                PathBuf::from("C:\\Users\\test\\agent-deck")
            } else {
                PathBuf::from("/home/test/agent-deck")
            };
            assert_eq!(resolved, expected);
        }
    }

    #[test]
    fn test_resolve_project_root_direct_at_root() {
        // New layout (2026-07-16): the bundle/exe sits directly at the
        // project root, with supporting binaries/scripts/venv under an app/
        // sibling instead of app/ being the bundle's own container.
        #[cfg(target_os = "macos")]
        {
            let mock_exe = PathBuf::from("/Users/test/agent-deck/agent-deck.app/Contents/MacOS/agent-ui");
            let resolved = resolve_project_root(mock_exe);
            assert_eq!(resolved, PathBuf::from("/Users/test/agent-deck"));
        }

        #[cfg(not(target_os = "macos"))]
        {
            let mock_exe = if cfg!(target_os = "windows") {
                PathBuf::from("C:\\Users\\test\\agent-deck\\agent-deck.exe")
            } else {
                PathBuf::from("/home/test/agent-deck/agent-deck.exe")
            };
            let resolved = resolve_project_root(mock_exe);

            let expected = if cfg!(target_os = "windows") {
                PathBuf::from("C:\\Users\\test\\agent-deck")
            } else {
                PathBuf::from("/home/test/agent-deck")
            };
            assert_eq!(resolved, expected);
        }
    }

    #[test]
    fn test_resolve_app_bundle_dir_hierarchy() {
        // Old layout: app/ is the bundle's own container.
        #[cfg(target_os = "macos")]
        {
            let mock_exe = PathBuf::from("/Users/test/agent-deck/app/agent-ui.app/Contents/MacOS/agent-ui");
            let resolved = resolve_app_bundle_dir(mock_exe);
            // One level shallower than resolve_project_root: the wrapper
            // folder containing the .app bundle, not the project root above it.
            assert_eq!(resolved, PathBuf::from("/Users/test/agent-deck/app"));
        }

        #[cfg(not(target_os = "macos"))]
        {
            let mock_exe = if cfg!(target_os = "windows") {
                PathBuf::from("C:\\Users\\test\\agent-deck\\app\\agent-ui.exe")
            } else {
                PathBuf::from("/home/test/agent-deck/app/agent-ui.exe")
            };
            let resolved = resolve_app_bundle_dir(mock_exe);

            let expected = if cfg!(target_os = "windows") {
                PathBuf::from("C:\\Users\\test\\agent-deck\\app")
            } else {
                PathBuf::from("/home/test/agent-deck/app")
            };
            assert_eq!(resolved, expected);
        }
    }

    #[test]
    fn test_resolve_app_bundle_dir_direct_at_root() {
        // New layout (2026-07-16): app/ is a SIBLING of the bundle/exe, not
        // its container — resolve_app_bundle_dir must still point at app/,
        // now by appending it rather than stopping one level short.
        #[cfg(target_os = "macos")]
        {
            let mock_exe = PathBuf::from("/Users/test/agent-deck/agent-deck.app/Contents/MacOS/agent-ui");
            let resolved = resolve_app_bundle_dir(mock_exe);
            assert_eq!(resolved, PathBuf::from("/Users/test/agent-deck/app"));
        }

        #[cfg(not(target_os = "macos"))]
        {
            let mock_exe = if cfg!(target_os = "windows") {
                PathBuf::from("C:\\Users\\test\\agent-deck\\agent-deck.exe")
            } else {
                PathBuf::from("/home/test/agent-deck/agent-deck.exe")
            };
            let resolved = resolve_app_bundle_dir(mock_exe);

            let expected = if cfg!(target_os = "windows") {
                PathBuf::from("C:\\Users\\test\\agent-deck\\app")
            } else {
                PathBuf::from("/home/test/agent-deck/app")
            };
            assert_eq!(resolved, expected);
        }
    }

    #[tokio::test]
    async fn test_pty_env_propagation() {
        use tauri::test::mock_app;
        use tauri::Listener;

        let app = mock_app();
        let handle = app.handle().clone();
        let state = PtyState::default();

        // Print target environment variables to verify they propagate properly
        #[cfg(not(target_os = "windows"))]
        let cmd = "sh".to_string();
        #[cfg(not(target_os = "windows"))]
        let args = vec![
            "-c".to_string(),
            "echo TERM=$TERM; echo COLORTERM=$COLORTERM; echo PYTHONIOENCODING=$PYTHONIOENCODING; echo PATH=$PATH".to_string(),
        ];

        #[cfg(target_os = "windows")]
        let cmd = "powershell.exe".to_string();
        #[cfg(target_os = "windows")]
        let args = vec![
            "-Command".to_string(),
            "Write-Output \"TERM=$env:TERM\"; Write-Output \"COLORTERM=$env:COLORTERM\"; Write-Output \"PYTHONIOENCODING=$env:PYTHONIOENCODING\"; Write-Output \"PATH=$env:PATH\"".to_string(),
        ];

        let (tx, mut rx) = tokio::sync::mpsc::channel(10);
        let tx_clone = tx.clone();
        
        handle.listen("pty-output", move |event| {
            if let Ok(payload) = serde_json::from_str::<serde_json::Value>(event.payload()) {
                if let Some(bytes) = payload.get("data").and_then(|v| v.as_array()) {
                    let data: Vec<u8> = bytes
                        .iter()
                        .filter_map(|b| b.as_u64())
                        .map(|b| b as u8)
                        .collect();
                    let text = String::from_utf8_lossy(&data).into_owned();
                    let _ = tx_clone.try_send(text);
                }
            }
        });

        let start_res = start_pty_internal(cmd, args, None, None, None, handle.clone(), &state).await;
        assert!(start_res.is_ok());

        let mut received = String::new();
        let timeout = tokio::time::sleep(tokio::time::Duration::from_secs(5));
        tokio::pin!(timeout);

        loop {
            tokio::select! {
                Some(data) = rx.recv() => {
                    received.push_str(&data);
                    if received.contains("TERM=xterm-256color") 
                        && received.contains("COLORTERM=truecolor") 
                        && received.contains("PYTHONIOENCODING=utf-8")
                        && received.contains("PATH=") {
                        break;
                    }
                }
                _ = &mut timeout => {
                    panic!("Timeout waiting for PTY env. Received: '{}'", received);
                }
            }
        }

        assert!(received.contains("TERM=xterm-256color"));
        assert!(received.contains("COLORTERM=truecolor"));
        assert!(received.contains("PYTHONIOENCODING=utf-8"));
        assert!(received.contains("PATH="));
        
        let stop_res = stop_pty_internal(&state).await;
        assert!(stop_res.is_ok());
    }

    #[test]
    fn colorfgbg_reports_background_brightness() {
        // Claude Code's "auto" theme: last field <= 6 or == 8 means dark.
        assert_eq!(colorfgbg(true), "15;0");
        assert_eq!(colorfgbg(false), "0;15");
    }

    #[test]
    fn high_refresh_constants_support_120hz_and_above() {
        // 120 Hz = 8.33 ms, 144 Hz = 6.94 ms -> flush window must stay <= 6 ms.
        assert!(PTY_FLUSH_INTERVAL <= std::time::Duration::from_millis(6));
        assert!(PTY_IDLE_TIMEOUT <= std::time::Duration::from_millis(4));
        assert!(PTY_READ_BUF_SIZE >= 8 * 1024);
        assert!(PTY_FLUSH_MAX_BYTES >= PTY_READ_BUF_SIZE);
    }

    #[tokio::test]
    async fn channel_streams_raw_bytes_without_json_output_events() {
        use std::sync::Mutex as StdMutex;
        use tauri::Listener;

        let app = tauri::test::mock_app();
        let state = PtyState::default();
        let raw_chunks: Arc<StdMutex<Vec<u8>>> = Arc::default();
        let json_events: Arc<StdMutex<usize>> = Arc::default();
        let legacy_events: Arc<StdMutex<usize>> = Arc::default();

        {
            let j = json_events.clone();
            app.listen_any("session-output", move |_| *j.lock().unwrap() += 1);
            let l = legacy_events.clone();
            app.listen_any("pty-output", move |_| *l.lock().unwrap() += 1);
        }

        let chunks_cb = raw_chunks.clone();
        let channel = tauri::ipc::Channel::new(move |body: tauri::ipc::InvokeResponseBody| {
            if let tauri::ipc::InvokeResponseBody::Raw(bytes) = body {
                chunks_cb.lock().unwrap().extend_from_slice(&bytes);
            }
            Ok(())
        });

        let (cmd, args): (&str, Vec<String>) = if cfg!(windows) {
            ("cmd", vec!["/C".into(), "echo CHANNEL-RAW-OK".into()])
        } else {
            ("/bin/sh", vec!["-c".into(), "echo CHANNEL-RAW-OK".into()])
        };
        let tmp = std::env::temp_dir().to_string_lossy().into_owned();
        start_session_with_channel(
            DEFAULT_SESSION,
            cmd.into(),
            args,
            Some(tmp),
            Some(10),
            Some(80),
            Some(channel),
            app.handle().clone(),
            &state,
        )
        .await
        .unwrap();

        for _ in 0..100 {
            let text = String::from_utf8_lossy(&raw_chunks.lock().unwrap()).into_owned();
            if text.contains("CHANNEL-RAW-OK") {
                break;
            }
            tokio::time::sleep(std::time::Duration::from_millis(20)).await;
        }
        let text = String::from_utf8_lossy(&raw_chunks.lock().unwrap()).into_owned();
        assert!(text.contains("CHANNEL-RAW-OK"), "got: {text:?}");
        assert_eq!(*json_events.lock().unwrap(), 0, "channel path skips JSON session-output emit");
        assert_eq!(*legacy_events.lock().unwrap(), 0, "channel path skips legacy pty-output emit");
        let _ = stop_pty_internal(&state).await;
    }

    #[test]
    fn prompt_window_detects_prompt_split_across_short_flushes_without_retrigger() {
        let mut win = PromptWindow::default();
        let t0 = std::time::Instant::now();
        assert!(win.push_clean("Do you want to run ls?\n1. Yes\n", t0).is_none());
        let hit = win.push_clean(
            "2. No\nEsc to cancel\n",
            t0 + std::time::Duration::from_millis(4),
        );
        assert!(hit.is_some(), "split numbered menu should be detected");
        // Subsequent unrelated chunk must not re-fire the cleared prompt.
        assert!(win
            .push_clean("plain output", t0 + std::time::Duration::from_millis(8))
            .is_none());
    }

    #[test]
    fn prompt_window_resets_after_idle_and_trims_on_utf8_boundary() {
        let mut win = PromptWindow::default();
        let t0 = std::time::Instant::now();
        assert!(win.push_clean("Do you want to run ls?\n1. Yes\n", t0).is_none());
        // After an idle gap > PROMPT_TAIL_IDLE_RESET, old half is dropped.
        assert!(win
            .push_clean("2. No\nEsc to cancel\n", t0 + std::time::Duration::from_secs(1))
            .is_none());
        // Multi-byte UTF-8 overflow must trim cleanly without panicking.
        let big = "あ".repeat(1200);
        assert!(win.push_clean(&big, t0 + std::time::Duration::from_secs(2)).is_none());
        assert!(win.tail.len() <= PROMPT_TAIL_MAX_BYTES);
    }
}
