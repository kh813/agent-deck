//! CLI-mode sessions' working folders (app_specs.md 5.7.4): the app and the
//! CLI must not work in the same or a nested folder. The file layout and the
//! reasoning are in python/scripts/cli/sessions.py, which writes the records.
use crate::pty::{canonical_folder, case_insensitive_fs, folders_overlap, resolve_project_root};
use std::fs::{File, OpenOptions, TryLockError};
use std::path::Path;
use std::sync::OnceLock;

pub(crate) const CLI_SESSIONS_DIR: &str = "agent-deck-cli-sessions";
pub(crate) const APP_LOCK_FILE: &str = "agent-deck-app.lock";

fn open_lock(path: &Path, create: bool) -> std::io::Result<File> {
    OpenOptions::new().read(true).write(true).create(create).truncate(false).open(path)
}

/// Held (shared: two app windows may run) for the app's lifetime, so the CLI
/// can tell a running app's tab list from one a crash left behind.
fn lock_app(root: &Path) -> std::io::Result<File> {
    let dir = root.join("tmp");
    std::fs::create_dir_all(&dir)?;
    let f = open_lock(&dir.join(APP_LOCK_FILE), true)?;
    f.lock_shared()?;
    Ok(f)
}

pub(crate) fn hold_app_lock(root: &Path) {
    static LOCK: OnceLock<Option<File>> = OnceLock::new();
    LOCK.get_or_init(|| lock_app(root).map_err(|e| eprintln!("app lock: {e}")).ok());
}

/// The folder of a running CLI session that is the same as, inside, or around
/// `folder`. Records whose lock is free are leftovers and ignored.
pub(crate) fn find_cli_conflict(root: &Path, folder: &str) -> Option<String> {
    let target = canonical_folder(folder).unwrap_or_else(|_| folder.to_string());
    for entry in std::fs::read_dir(root.join("tmp").join(CLI_SESSIONS_DIR)).ok()?.flatten() {
        let path = entry.path();
        if path.extension().and_then(|e| e.to_str()) != Some("json") {
            continue;
        }
        let Some(cwd) = std::fs::read_to_string(&path)
            .ok()
            .and_then(|s| serde_json::from_str::<serde_json::Value>(&s).ok())
            .and_then(|v| v["cwd"].as_str().map(str::to_string))
        else {
            continue;
        };
        let held = open_lock(&path.with_extension("lock"), false)
            .map(|f| matches!(f.try_lock_shared(), Err(TryLockError::WouldBlock)))
            .unwrap_or(false);
        let cwd = canonical_folder(&cwd).unwrap_or(cwd);
        if held && folders_overlap(&target, &cwd, case_insensitive_fs()) {
            return Some(cwd);
        }
    }
    None
}

/// For the frontend: checked when a tab's folder is chosen and again right
/// before its session starts. "" = the app's own location.
#[tauri::command]
pub fn cli_session_using_folder(path: String) -> Option<String> {
    let root = resolve_project_root(std::env::current_exe().ok()?);
    find_cli_conflict(&root, &path)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_live_cli_sessions_on_the_same_or_nested_folder_conflict() {
        let base = std::env::temp_dir().join(format!("agentdeck-clisess-{}", std::process::id()));
        let dir = base.join("tmp").join(CLI_SESSIONS_DIR);
        let (proj, sub, sibling) = (base.join("proj"), base.join("proj").join("sub"), base.join("proj2"));
        for d in [&dir, &sub, &sibling] {
            std::fs::create_dir_all(d).unwrap();
        }
        let find = |p: &Path| find_cli_conflict(&base, p.to_str().unwrap());
        assert!(find(&proj).is_none(), "no records");

        std::fs::write(dir.join("cli-1.json"), serde_json::json!({ "id": "cli-1", "cwd": proj }).to_string()).unwrap();
        assert!(find(&proj).is_none(), "no lock file: a leftover");
        let lock = open_lock(&dir.join("cli-1.lock"), true).unwrap();
        assert!(find(&proj).is_none(), "lock free: a leftover");

        lock.lock().unwrap();
        assert!(find(&proj).is_some());
        assert!(find(&sub).is_some(), "nested");
        assert!(find(&base).is_some(), "around");
        assert!(find(&sibling).is_none(), "a sibling with the same prefix");

        lock.unlock().unwrap();
        assert!(find(&proj).is_none());
        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn the_app_lock_is_shared_between_app_windows_but_visible_to_the_cli() {
        let base = std::env::temp_dir().join(format!("agentdeck-applock-{}", std::process::id()));
        let _a = lock_app(&base).unwrap();
        let _b = lock_app(&base).unwrap();
        let probe = open_lock(&base.join("tmp").join(APP_LOCK_FILE), false).unwrap();
        assert!(matches!(probe.try_lock(), Err(TryLockError::WouldBlock)));
        drop((_a, _b, probe));
        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn file_names_match_the_cli() {
        let py = include_str!("../../python/scripts/cli/sessions.py");
        for name in [CLI_SESSIONS_DIR, APP_LOCK_FILE, crate::pty::SESSION_REGISTRY_FILE] {
            assert!(py.contains(&format!("\"{name}\"")), "{name}");
        }
    }
}
