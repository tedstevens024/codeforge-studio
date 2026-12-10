#!/usr/bin/env bash
# Replay the recorded HTTP cases against the Rust build, with the same test-state folders run_original.py gives Python.
# Run from the repository root in Git Bash: bash rust/port_tools/replay_rust.sh [extra replay args]
set -e
source rust/port_tools/env.sh
STATE="$(pwd -W 2>/dev/null || pwd)/rust/state"
export CODEFORGE_OUTPUT_DIR="$STATE/output" CODEFORGE_LEVELS_DIR="$STATE/levels" CODEFORGE_AI_SETTINGS="$STATE/ai_settings.json"
python rust/port_tools/reset_state.py
status=0
rust-anything app replay . --build "rust/app/target/debug/run_original.exe" "$@" || status=$?
python rust/port_tools/reset_state.py
exit $status
