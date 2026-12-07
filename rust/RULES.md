# Port rules

Behavior the port must keep exactly, learned from corrections. Every agent prompt rust-anything writes includes these rules. Edit them by hand, or add one with `rust-anything rules --add`.

- Stateful workspace functions (generators/workspaces.py) write workspaces.json and folders: the held-out gate check runs the original and the port one after another on the same files, so it is turned off for workspaces-rs (--held-out-cases 0); the ordered 1152-case recording and the HTTP replay with a state reset before each start cover that behaviour.
