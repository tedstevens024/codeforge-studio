# Port rules

Behavior the port must keep exactly, learned from corrections. Every agent prompt rust-anything writes includes these rules. Edit them by hand, or add one with `rust-anything rules --add`.

- Stateful workspace functions (generators/workspaces.py) write workspaces.json and folders: the held-out gate check runs the original and the port one after another on the same files, so it is turned off for workspaces-rs (--held-out-cases 0); the ordered 1152-case recording and the HTTP replay with a state reset before each start cover that behaviour.
- Functions that take a folder and copy/write inside it (projects.py: snapshot_asset_version, restore_asset_version, export_with_engine_preset, create_batch_zip) must NOT be recorded with generated inputs: on 2026-12-07 the fuzzer passed "/" and the original wrote C:\history. Record them only with `--inputs` whose paths are under rust/state/ (seeded asset folders), and never "/", "." or a drive root.
