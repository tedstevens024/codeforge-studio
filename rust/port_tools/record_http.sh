#!/usr/bin/env bash
# Re-record the Python server's HTTP answers for every input in rust/port_tools/inputs/*.jsonl.
# Run from the repository root in Git Bash: bash rust/port_tools/record_http.sh
set -e
source rust/port_tools/env.sh
cat rust/port_tools/inputs/*.jsonl > rust/port_tools/all_inputs.jsonl
rust-anything app record . --http --no-traps --inputs rust/port_tools/all_inputs.jsonl --effects http \
  --db-reset "python rust/port_tools/reset_state.py" --ready "GET /api/health" --ready-timeout 120 \
  --normalize timestamps \
  --normalize 'vram="(used_mb|free_mb|usage_pct|co_op_cpu_bake)":\s*[0-9a-z.]+' \
  --normalize 'delts=_[0-9]{8}_[0-9]{6}\.level\.json' \
  --normalize 'uid=o[0-9a-f]{5,14}' \
  -- python rust/port_tools/run_original.py --port {port}
python rust/port_tools/reset_state.py
