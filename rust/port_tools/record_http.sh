#!/usr/bin/env bash
# Re-record the Python server's HTTP answers for every input in rust/port_tools/inputs/*.jsonl.
# Run from the repository root in Git Bash: bash rust/port_tools/record_http.sh
set -e
source rust/port_tools/env.sh
cat rust/port_tools/inputs/*.jsonl > rust/port_tools/all_inputs.jsonl
rust-anything app record . --http --no-traps --inputs rust/port_tools/all_inputs.jsonl --effects http \
  --db-reset "python rust/port_tools/reset_state.py" --ready "GET /api/health" --ready-timeout 120 \
  --normalize timestamps --normalize 'vram="(used_mb|free_mb|usage_pct)":\s*[0-9.]+' \
  -- python rust/port_tools/run_original.py --port {port}
python rust/port_tools/reset_state.py
