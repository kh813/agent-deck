#!/bin/bash
# Pre-launch bootstrap for agent-deck (macOS/Linux), run by the app via
# agent_config.json's pre_launch_command before a session starts.
#
# All the work (venv repair/creation, config, skill rebuild) and the CLI
# mode live in preflight.py, the same code on macOS and Windows; this file
# only hands over to it:
#   ./preflight.sh          the checks (as the app runs them)
#   ./preflight.sh --cli    the checks, then agent-deck's CLI mode
set -e
cd "$(dirname "$0")"
exec python3 preflight.py "$@"
