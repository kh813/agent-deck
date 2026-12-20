#!/bin/bash
# agent-deck from a terminal (macOS/Linux):
#   ./agent-deck.sh --cli    agent-deck's CLI mode (the pre-launch checks first)
#   ./agent-deck.sh          the pre-launch checks only: what the app runs
#                            before a session (agent_config.json's
#                            pre_launch_macos)
#
# All the work lives in python/scripts/setup/preflight.py, the same code on
# macOS and Windows; this file only hands over to it.
set -e
cd "$(dirname "$0")"
exec python3 python/scripts/setup/preflight.py "$@"
