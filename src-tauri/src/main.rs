// Prevents additional console window on Windows in release, DO NOT REMOVE!!
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    // `agent-deck --cli`: the CLI mode (preflight.py --cli) instead of the window.
    if let Some(code) = agent_deck_lib::cli_alias::run_from_args() {
        std::process::exit(code);
    }
    agent_deck_lib::run()
}
