// `agent-deck --cli [ARGS...]`: an alias for `preflight.py --cli [ARGS...]`,
// agent-deck's CLI mode (see preflight.py and python/scripts/cli/). The app
// opens no window; it hands the terminal to the install's preflight script
// (preflight.sh / preflight.ps1, which find a Python and run preflight.py)
// and exits with its exit code.
//
// Windows: the exe is a GUI-subsystem program, so it has no console of its
// own, and cmd.exe doesn't wait for it -- sharing the parent's console would
// leave the prompt and the CLI fighting over the keyboard. It opens a new
// console window instead (AllocConsole); `preflight.bat --cli` runs in the
// current one. It runs preflight.ps1 under PowerShell (not cmd.exe, whose
// console stays CP932 on Japanese Windows), with `-ExecutionPolicy Bypass`
// since .ps1 files are blocked by default (for this process only).
use std::path::Path;
use std::process::Command;

use crate::pty::{child_path_env, is_development_mode, resolve_project_root};

/// The args after `--cli`, if `--cli` is the first argument.
pub(crate) fn cli_args(args: &[String]) -> Option<Vec<String>> {
    match args.first().map(String::as_str) {
        Some("--cli") => Some(args[1..].to_vec()),
        _ => None,
    }
}

/// (program, args) that start the CLI mode in `root`.
pub(crate) fn cli_command(root: &Path, is_windows: bool, rest: &[String]) -> (String, Vec<String>) {
    if is_windows {
        let ps1 = root.join("preflight.ps1").to_string_lossy().into_owned();
        let mut args: Vec<String> =
            ["-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"].iter().map(|s| s.to_string()).collect();
        args.push(ps1);
        args.push("--cli".to_string());
        args.extend(rest.iter().cloned());
        (windows_powershell(), args)
    } else {
        let sh = root.join("preflight.sh").to_string_lossy().into_owned();
        let mut args = vec![sh, "--cli".to_string()];
        args.extend(rest.iter().cloned());
        ("bash".to_string(), args)
    }
}

/// Windows PowerShell 5.1, present on every Windows 10/11 -- by full path
/// when SystemRoot is known, so an odd PATH can't hide it.
fn windows_powershell() -> String {
    std::env::var("SystemRoot")
        .ok()
        .map(|r| Path::new(&r).join("System32").join("WindowsPowerShell").join("v1.0").join("powershell.exe"))
        .filter(|p| p.is_file())
        .map(|p| p.to_string_lossy().into_owned())
        .unwrap_or_else(|| "powershell".to_string())
}

#[cfg(windows)]
fn ensure_console() {
    unsafe {
        windows_sys::Win32::System::Console::AllocConsole();
    }
}

#[cfg(not(windows))]
fn ensure_console() {}

/// Some(exit code) when started with `--cli`; None = start the app as usual.
pub fn run_from_args() -> Option<i32> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let rest = cli_args(&args)?;
    ensure_console();
    let exe = match std::env::current_exe() {
        Ok(p) => p,
        Err(e) => {
            eprintln!("agent-deck --cli: {e}");
            return Some(1);
        }
    };
    let root = resolve_project_root(exe.clone());
    // Same as the app's startup: bring preflight.py & co. up to this
    // build's versions first (an update replaces only the app itself).
    if !is_development_mode(&exe) {
        crate::root_files::sync_root_files(&root);
    }
    let (program, cmd_args) = cli_command(&root, cfg!(windows), &rest);
    let status = Command::new(&program)
        .args(&cmd_args)
        .current_dir(std::env::current_dir().unwrap_or_else(|_| root.clone()))
        .env("PATH", child_path_env())
        .status();
    let code = match status {
        Ok(s) => s.code().unwrap_or(1),
        Err(e) => {
            eprintln!("agent-deck --cli: cannot run {program}: {e}");
            1
        }
    };
    if cfg!(windows) && code != 0 {
        // Our own console window closes as soon as we exit: keep the
        // error readable.
        eprintln!("\nPress Enter to close...");
        let _ = std::io::stdin().read_line(&mut String::new());
    }
    Some(code)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn s(v: &[&str]) -> Vec<String> {
        v.iter().map(|x| x.to_string()).collect()
    }

    #[test]
    fn only_a_leading_cli_flag_switches_mode() {
        assert_eq!(cli_args(&s(&["--cli"])), Some(vec![]));
        assert_eq!(cli_args(&s(&["--cli", "start", "--engine", "claude"])), Some(s(&["start", "--engine", "claude"])));
        assert_eq!(cli_args(&s(&[])), None);
        assert_eq!(cli_args(&s(&["-psn_0_12345"])), None, "macOS Finder launch args");
        assert_eq!(cli_args(&s(&["foo", "--cli"])), None);
    }

    #[test]
    fn runs_the_preflight_script_with_cli() {
        let root = Path::new("/opt/agent-deck");
        let (p, a) = cli_command(root, false, &s(&["skills"]));
        assert_eq!(p, "bash");
        assert_eq!(a, vec![root.join("preflight.sh").to_string_lossy().into_owned(), "--cli".into(), "skills".into()]);
        let (p, a) = cli_command(root, true, &s(&["start", "--", "-x"]));
        assert!(p.to_lowercase().ends_with("powershell") || p.to_lowercase().ends_with("powershell.exe"), "{p}");
        assert_eq!(&a[..5], &s(&["-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"])[..]);
        assert!(a[5].ends_with("preflight.ps1"));
        assert_eq!(&a[6..], &s(&["--cli", "start", "--", "-x"])[..]);
    }

    #[test]
    fn the_scripts_hand_cli_args_to_preflight_py() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("..");
        let sh = std::fs::read_to_string(root.join("preflight.sh")).unwrap();
        assert!(sh.contains("preflight.py \"$@\""), "preflight.sh must pass its args on");
        let bat = std::fs::read_to_string(root.join("preflight.bat")).unwrap();
        assert!(bat.contains("-ExecutionPolicy Bypass -File \"%~dp0preflight.ps1\" %*"), "preflight.bat must run preflight.ps1 with its args");
        let ps1 = std::fs::read_to_string(root.join("preflight.ps1")).unwrap();
        assert!(ps1.contains("& $py (Join-Path $root 'preflight.py') @passArgs"), "preflight.ps1 must pass its args on");
        let py = std::fs::read_to_string(root.join("preflight.py")).unwrap();
        assert!(py.contains("\"--cli\""));
    }
}
