// Keeps the install's top-level shipped files in sync with this app build.
//
// Self-update (python/scripts/setup/self_update.py) only swaps the app
// bundle/exe, refreshes python/ and copies config.toml -- the files at the
// install root (agent-deck.sh/.bat -- preflight.sh/.bat until 2026-12-20 --,
// agent_config.json, AGENTS.md, CLAUDE.md, messages/) stayed at whatever
// version was FIRST installed. Confirmed for real: an install updated rc2 ->
// rc4 via the Update menu still ran the old preflight.sh, and installs
// coming from 0.1.x never received the Claude Code `--settings` args in
// agent_config.json or the engine-neutral AGENTS.md.
//
// The app binary itself IS replaced by every update, so it carries the
// canonical copies (embedded at compile time) and writes them back at
// startup -- before the pre-launch command (preflight) ever runs, so a
// running script is never rewritten under itself (cmd.exe in particular
// re-reads a .bat by offset while executing it).
use std::fs;
use std::path::Path;

struct Shipped {
    rel: &'static str,
    bytes: &'static [u8],
    /// None = every platform; Some(true) = Windows only; Some(false) = non-Windows only.
    windows_only: Option<bool>,
}

const SHIPPED: &[Shipped] = &[
    Shipped { rel: "agent_config.json", bytes: include_bytes!("../../agent_config.json"), windows_only: None },
    // The product's guardrails. Kept under release/ with non-standard names
    // so they don't apply while developing agent-deck itself (release/README.md).
    Shipped { rel: "AGENTS.md", bytes: include_bytes!("../../release/AGENTS.release.md"), windows_only: None },
    Shipped { rel: "CLAUDE.md", bytes: include_bytes!("../../release/CLAUDE.release.md"), windows_only: None },
    Shipped { rel: "messages/no_python.txt", bytes: include_bytes!("../../messages/no_python.txt"), windows_only: None },
    Shipped { rel: "messages/setup_failed.txt", bytes: include_bytes!("../../messages/setup_failed.txt"), windows_only: None },
    // The pre-launch checks (what the app runs) and `--cli`, the CLI mode.
    // They hand over to python/scripts/setup/preflight.py (Windows: via
    // preflight.ps1 there), which every update refreshes along with python/.
    Shipped { rel: "agent-deck.sh", bytes: include_bytes!("../../agent-deck.sh"), windows_only: Some(false) },
    Shipped { rel: "agent-deck.bat", bytes: include_bytes!("../../agent-deck.bat"), windows_only: Some(true) },
];

/// Files this app no longer ships at the install root, deleted at startup.
/// 2026-12-20: preflight.sh/.bat became agent-deck.sh/.bat, and
/// preflight.py/.ps1 moved into python/scripts/setup/ (four files named
/// preflight.* at the root said nothing about what to run). A
/// config/agent_config.json that still names the old files is mapped to
/// the new ones by config.rs.
const RETIRED: &[&str] = &["preflight.sh", "preflight.bat", "preflight.ps1", "preflight.py"];

/// Only touch something that looks like an agent-deck install. Judged by
/// python/ only -- NOT by agent_config.json, one of the very files this
/// restores: 2026-11-26, a Mac install whose agent_config.json had gone
/// missing never got it (or anything else here) back, and offered only
/// Antigravity.
fn is_install_root(root: &Path) -> bool {
    let setup = root.join("python").join("scripts").join("setup");
    setup.join("self_update.py").is_file() && setup.join("setup.py").is_file()
}

fn applies_here(f: &Shipped, is_windows: bool) -> bool {
    match f.windows_only {
        None => true,
        Some(w) => w == is_windows,
    }
}

fn write_atomically(dest: &Path, bytes: &[u8]) -> std::io::Result<()> {
    if let Some(parent) = dest.parent() {
        fs::create_dir_all(parent)?;
    }
    let tmp = dest.with_extension("sync-tmp");
    fs::write(&tmp, bytes)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = fs::metadata(dest)
            .map(|m| m.permissions().mode())
            .unwrap_or(if dest.extension().map_or(false, |e| e == "sh") { 0o755 } else { 0o644 });
        let _ = fs::set_permissions(&tmp, fs::Permissions::from_mode(mode));
    }
    fs::rename(&tmp, dest)
}

/// Write every shipped file that is missing or differs, and remove the
/// RETIRED ones. Returns the relative paths that were (re)written, and
/// "-<path>" for each one removed. A replaced agent_config.json is
/// kept as agent_config.json.prev (org-specific settings belong in
/// config/agent_config.json, which config.rs reads first).
pub(crate) fn sync_root_files_for(root: &Path, is_windows: bool) -> Vec<String> {
    let mut written = Vec::new();
    if !is_install_root(root) {
        return written;
    }
    for f in SHIPPED.iter().filter(|f| applies_here(f, is_windows)) {
        let dest = root.join(f.rel);
        if fs::read(&dest).map(|cur| cur == f.bytes).unwrap_or(false) {
            continue;
        }
        if f.rel == "agent_config.json" && dest.exists() {
            let _ = fs::copy(&dest, root.join("agent_config.json.prev"));
        }
        match write_atomically(&dest, f.bytes) {
            Ok(()) => written.push(f.rel.to_string()),
            Err(e) => eprintln!("[root_files] failed to update {}: {}", f.rel, e),
        }
    }
    for rel in RETIRED {
        let old = root.join(rel);
        if old.is_file() {
            match fs::remove_file(&old) {
                Ok(()) => written.push(format!("-{rel}")),
                Err(e) => eprintln!("[root_files] failed to remove {}: {}", rel, e),
            }
        }
    }
    written
}

pub fn sync_root_files(root: &Path) -> Vec<String> {
    let written = sync_root_files_for(root, cfg!(target_os = "windows"));
    if !written.is_empty() {
        eprintln!("[root_files] updated: {}", written.join(", "));
    }
    written
}

#[cfg(test)]
mod tests {
    use super::*;

    fn install(tag: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("agentdeck-rootfiles-{}-{}", tag, std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(dir.join("python/scripts/setup")).unwrap();
        fs::write(dir.join("python/scripts/setup/self_update.py"), "").unwrap();
        fs::write(dir.join("python/scripts/setup/setup.py"), "").unwrap();
        fs::write(dir.join("agent_config.json"), "{\"old\": true}").unwrap();
        fs::write(dir.join("agent-deck.sh"), "old").unwrap();
        dir
    }

    #[test]
    fn restores_a_missing_agent_config_json() {
        // The 2026-11-26 Mac install: agent_config.json gone -> only agy offered.
        let root = install("missing-config");
        fs::remove_file(root.join("agent_config.json")).unwrap();
        let written = sync_root_files_for(&root, false);
        assert!(written.contains(&"agent_config.json".to_string()), "{written:?}");
        assert_eq!(fs::read(root.join("agent_config.json")).unwrap(), include_bytes!("../../agent_config.json"));
        assert!(!root.join("agent_config.json.prev").exists(), "nothing to back up");
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn writes_missing_and_outdated_files_and_backs_up_config() {
        let root = install("update");
        let written = sync_root_files_for(&root, false);
        assert!(written.contains(&"agent-deck.sh".to_string()));
        assert!(written.contains(&"agent_config.json".to_string()));
        assert!(written.contains(&"AGENTS.md".to_string()));
        assert!(written.contains(&"messages/no_python.txt".to_string()));
        assert!(!written.contains(&"agent-deck.bat".to_string()), "no .bat on macOS");
        assert!(!root.join("agent-deck.bat").exists());
        assert_eq!(fs::read(root.join("agent-deck.sh")).unwrap(), include_bytes!("../../agent-deck.sh"));
        assert_eq!(fs::read(root.join("CLAUDE.md")).unwrap(), b"@AGENTS.md\n");
        assert_eq!(fs::read_to_string(root.join("agent_config.json.prev")).unwrap(), "{\"old\": true}");
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn second_run_is_a_no_op() {
        let root = install("noop");
        sync_root_files_for(&root, false);
        assert!(sync_root_files_for(&root, false).is_empty());
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn windows_gets_bat_not_sh() {
        let root = install("win");
        let written = sync_root_files_for(&root, true);
        assert!(written.contains(&"agent-deck.bat".to_string()));
        assert!(!written.contains(&"agent-deck.sh".to_string()));
        assert_eq!(fs::read(root.join("agent-deck.sh")).unwrap(), b"old");
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn leaves_non_install_dirs_alone() {
        let dir = std::env::temp_dir().join(format!("agentdeck-rootfiles-none-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("agent_config.json"), "{}").unwrap(); // no python/ tree
        assert!(sync_root_files_for(&dir, false).is_empty());
        assert!(!dir.join("AGENTS.md").exists());
        let _ = fs::remove_dir_all(&dir);
    }

    #[cfg(unix)]
    #[test]
    fn keeps_existing_permissions() {
        use std::os::unix::fs::PermissionsExt;
        let root = install("perm");
        fs::set_permissions(root.join("agent-deck.sh"), fs::Permissions::from_mode(0o755)).unwrap();
        sync_root_files_for(&root, false);
        let mode = fs::metadata(root.join("agent-deck.sh")).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o755);
        let _ = fs::remove_dir_all(&root);
    }

    #[cfg(unix)]
    #[test]
    fn a_new_agent_deck_sh_is_executable() {
        // `./agent-deck.sh --cli` has to work right after an update.
        use std::os::unix::fs::PermissionsExt;
        let root = install("perm-new");
        fs::remove_file(root.join("agent-deck.sh")).unwrap();
        sync_root_files_for(&root, false);
        let mode = fs::metadata(root.join("agent-deck.sh")).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o755);
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn removes_the_retired_preflight_files_on_both_oses() {
        for is_windows in [false, true] {
            let root = install(if is_windows { "retired-win" } else { "retired-mac" });
            for rel in RETIRED {
                fs::write(root.join(rel), "old").unwrap();
            }
            let written = sync_root_files_for(&root, is_windows);
            for rel in RETIRED {
                assert!(!root.join(rel).exists(), "{rel} left behind");
                assert!(written.contains(&format!("-{rel}")), "{written:?}");
            }
            assert!(sync_root_files_for(&root, is_windows).is_empty(), "second run is a no-op");
            let _ = fs::remove_dir_all(&root);
        }
    }

    #[test]
    fn retired_files_stay_when_this_is_not_an_install() {
        let dir = std::env::temp_dir().join(format!("agentdeck-rootfiles-retired-none-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("preflight.py"), "someone else's").unwrap();
        assert!(sync_root_files_for(&dir, false).is_empty());
        assert!(dir.join("preflight.py").exists());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn embedded_sh_is_lf() {
        // pinned in .gitattributes (*.sh): the same bytes from a Windows checkout
        let sh = SHIPPED.iter().find(|f| f.rel == "agent-deck.sh").unwrap().bytes;
        assert!(!sh.windows(2).any(|w| w == b"\r\n"));
    }

    #[test]
    fn embedded_bat_is_crlf() {
        let bat = SHIPPED.iter().find(|f| f.rel == "agent-deck.bat").unwrap().bytes;
        assert!(bat.windows(2).any(|w| w == b"\r\n"));
        assert!(!bat.iter().enumerate().any(|(i, &b)| b == b'\n' && (i == 0 || bat[i - 1] != b'\r')));
    }
}
