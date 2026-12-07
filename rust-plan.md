# Rust migration plan: codeforge engine rust version (Python)

1 package, 59 source files (23572 lines), 29 test files, 0 UI files, grouped into 5 units.

| Ready | Caution | Blocked | Keep in source language |
| ---: | ---: | ---: | ---: |
| 1 | 2 | 2 | 0 |

## Start here

Best first ports: safe to port (readiness) and worth porting (loops and string work, tests, size).

| # | Unit | Lines | Priority | Readiness | Tests | Bridge | Main risks |
| ---: | --- | ---: | ---: | ---: | ---: | --- | --- |
| 1 | `tools/` | 431 | 61 | 52 | 0 | PyO3 | String offsets and slicing (18); Hash iteration order (2); Regex features the `regex` crate lacks (1) |

### `tools/`

431 lines in 4 files, wave 1, priority 61, readiness 52, bridge **PyO3**.

- Imports `generators/`: port it first, or port them together.
- String offsets and slicing x18: `tools/ai_training_loop.py:67`, `tools/ai_training_loop.py:69`, `tools/ai_training_loop.py:72`
- Hash iteration order x2: `tools/prepare_release.py:17`, `tools/prepare_release.py:33`
- Regex features the `regex` crate lacks x1: `tools/prepare_release.py:29`
- Dynamic typing x4: `tools/ai_training_loop.py:71`, `tools/build_game_assets.py:36`, `tools/build_game_assets.py:94`
- Division and modulo x2: `tools/ai_training_loop.py:112`, `tools/ai_training_loop.py:113`
- Clock and random numbers x20: `tools/ai_training_loop.py:98`, `tools/ai_training_loop.py:101`, `tools/ai_training_loop.py:106`
- Exceptions x5: `tools/ai_training_loop.py:64`, `tools/ai_training_loop.py:104`, `tools/build_game_assets.py:40`

## Order by package

Packages come after the workspace packages they use. Inside a package, port by wave: a unit's imports are in earlier waves.

### 1. root (`.`, portable, 29 test files)

| Wave | Unit | Status | Lines | Readiness | Bridge | Main risks |
| ---: | --- | --- | ---: | ---: | --- | --- |
| 0 | `packaging/` | caution | 27 | 100 | PyO3 | - |
| 0 | `generators/` | blocked | 21265 | 0 | PyO3 | String offsets and slicing (501); Hash iteration order (76) |
| 1 | `cli.py` | caution | 51 | 100 | PyO3 | Exceptions (1) |
| 1 | `tools/` | ready | 431 | 52 | PyO3 | String offsets and slicing (18); Hash iteration order (2) |
| 1 | `server.py` | blocked | 1798 | 0 | PyO3 | String offsets and slicing (3); Regex features the `regex` crate lacks (1) |

## PyPI dependencies

| Package | Units | Rust | Fit | Note |
| --- | ---: | --- | --- | --- |
| `fastapi` | 1 | - | none | Web framework: keep the app in Python. |
| `uvicorn` | 1 | axum | none | a server is an application rewrite, not a port |
| `trimesh` | 1 | ? | unknown |  |
| `numpy` | 1 | ndarray | partial | Broadcasting and dtype rules differ; check numerics. |
| `pil` | 1 | image | partial |  |
| `pydantic` | 1 | serde, garde | partial | Validation errors will differ. |
| `scipy` | 1 | ndarray, statrs | partial |  |

## Blocked

- `generators/`: Uses dynamic code (eval, code built at runtime or computed imports).
- `server.py`: `fastapi` has no Rust equivalent.

## Risk guide

- **String offsets and slicing** (High): Rust slices strings at UTF-8 byte offsets that fall on character boundaries. Convert offsets from the source's indexing units as needed and test with non-ASCII text.
- **Regex features the `regex` crate lacks** (High): Lookaround, backreferences and the `y` flag are not in the `regex` crate. Use `fancy-regex` for those patterns, or rewrite them, and test them on non-ASCII text: `\w`, `\b` and case-insensitive matching differ between engines even where a pattern compiles. JS `/i` without `u` never matches a non-ASCII letter to an ASCII one, Rust `(?i)` does (`ſ` matches `s`, the Kelvin sign `K` matches `k`): write `(?i-u)` or compare with `eq_ignore_ascii_case`.
- **Regexes built at runtime** (High): Patterns come from data or config, in the original language's regex syntax. Rust regex syntax differs, so user-visible behavior can change. Pin it with tests on real patterns.
- **Dynamic code (eval, code built at runtime, computed import)** (High): eval, code built and run at runtime, and computed imports have no Rust equivalent. Keep this part in the original language or replace it with an explicit registry.
- **Dynamic typing** (Medium): Values whose shape is checked at runtime need an explicit Rust enum or `serde_json::Value`.
- **Exceptions** (Low): Represent source exceptions with `Result`. Preserve the original exception type and message when errors cross the bridge.
- **Async and promises** (Medium): Promises become futures. Bridge with napi-rs `async fn` or `wasm-bindgen-futures`, or keep the async shell in JS and port the sync core.
- **Generators** (Medium): Lazy generators become iterators, or return a collected Vec across the bridge.
- **Class inheritance** (Medium): Class hierarchies become traits plus composition; `instanceof` checks become enums.
- **Number semantics** (Low): Python ints have no width: `&`, `|`, `^` and `>>` work on any size and read a negative number as two's complement with endless sign bits (`(1 << 70) | 1` is exact). A Rust integer has a fixed width: pick `i64`, `i128` or a bignum crate deliberately, and test negative values and values past 64 bits.
- **Integer width and overflow** (Medium): Python ints never overflow; C, Go and Java ints wrap or are undefined on overflow. Pick i64, i128 or a bignum crate deliberately, and use wrapping_* where the source wraps.
- **Division and modulo** (Medium): Python integer `//` and `%` floor toward negative infinity and the remainder takes the sign of the divisor. Rust `/` and `%` truncate. `div_euclid` and `rem_euclid` equal the floor forms only for a positive divisor (`7.div_euclid(-2)` is -3, Python's `7 // -2` is -4): write `q = a / b; if a % b != 0 && (a < 0) != (b < 0) { q - 1 }` and `r = a % b; if r != 0 && (r < 0) != (b < 0) { r + b }`, and record negative divisors. Floats floor too, but the formulas are for ints: `1.0 // 0.1` is 9.0 where `(1.0 / 0.1).floor()` is 10. A zero divisor raises ZeroDivisionError for ints and floats, where Rust panics for ints and gives an infinity or NaN for floats. Ints never overflow in Python, but `i64::MIN / -1` and `i64::MIN % -1` panic in Rust: use `checked_div` for the first and `wrapping_rem` for the second, whose answer is 0.
- **Hash iteration order** (High): Set and map iteration order comes from the source language's hash function. A port cannot reproduce it: sort before output, or make the order part of the contract.
- **Concurrency** (Medium): Threads, goroutines and locks need a design in Rust (channels, Send/Sync), not a line-by-line translation; keep concurrency in the caller where possible.
- **Runtime changes to code** (High): Code that rewrites classes or modules at runtime has no Rust equivalent: keep it in the source language and port the stable parts.
- **numpy array parameters** (High): `record` passes JSON values, never numpy arrays, so a function that takes `np.ndarray` gets no valid cases on the unit path. Record the app instead (`app record`, `app replay`), or port the function together with a caller that takes and returns plain lists.
- **Clock and random numbers** (Low): Results that depend on the time or on random numbers differ on every run, so a plain recording cannot pin them down. Record with `record --pin-clock` (TS/JS with the napi bridge, Python): `Date.now()`, `new Date()` and `Math.random` (`time.time`, `datetime.now` and `random`) then return fixed values during record, diff and gate, and the port reads the same ones from `src/port/pinned.rs` (`now_ms()`, `random()`, a documented mulberry32). Or pass the time and the seed in as parameters.
- **State outside the arguments (globals, environment)** (Medium): A function that reads or changes a module, package or global variable, or reads the environment, does not depend on its arguments alone: a port owns a second copy of the variable (other code of the source module no longer sees its changes) and a recording holds this machine's value. `bridge` keeps such an export in the source language; port it together with the state, or pass the state in as a parameter.

## Whole app

Shape: **server**.

| Entry point | Kind | Found from |
| --- | --- | --- |
| `cli.py` | cli | `if __name__ == "__main__"` at cli.py:61 |
| `packaging/build_desktop.py` | cli | `if __name__ == "__main__"` at packaging/build_desktop.py:34 |
| `server.py` | server | `FastAPI(` at server.py:127 |
| `tools/ai_training_loop.py` | cli | `if __name__ == "__main__"` at tools/ai_training_loop.py:181 |
| `tools/build_game_assets.py` | cli | `if __name__ == "__main__"` at tools/build_game_assets.py:149 |
| `tools/copilot_cli.py` | cli | `if __name__ == "__main__"` at tools/copilot_cli.py:80 |
| `tools/prepare_release.py` | cli | `if __name__ == "__main__"` at tools/prepare_release.py:83 |

### Every dependency

| Dependency | Declared | Used by | Rust | Fit | Note |
| --- | --- | --- | --- | --- | --- |
| `fastapi` | yes | 1 | - | none | Web framework: keep the app in Python. |
| `uvicorn` | yes | 1 | axum | none | a server is an application rewrite, not a port |
| `trimesh` | no | 1 | ? | unknown |  |
| `python-multipart` | yes | 0 | ? | unknown |  |
| `numpy` | yes | 1 | ndarray | partial | Broadcasting and dtype rules differ; check numerics. |
| `pillow` (also `pil`) | yes | 1 | image | partial |  |
| `pydantic` | yes | 1 | serde, garde | partial | Validation errors will differ. |
| `scipy` | yes | 1 | ndarray, statrs | partial |  |

### Pieces, in port order

- wave 0: `generators/` (21265 lines)
- wave 0: `packaging/` (27 lines)
- wave 1: `cli.py` (51 lines)
- wave 1: `server.py` (1798 lines)
- wave 1: `tools/` (431 lines)

### Decisions for the user

**D1** (shape): The app is a server, entered through cli.py, packaging/build_desktop.py, server.py, tools/ai_training_loop.py, tools/build_game_assets.py, tools/copilot_cli.py, tools/prepare_release.py. Port every entry point, in that shape?

> Yes: an axum front door (`app front-door`) takes the server over first

**D2** (blocked generators/): generators/ is blocked: Uses dynamic code (eval, code built at runtime or computed imports). Rework that part in Rust, or keep the unit outside?

> Research the blocker first; then port it with the piece that uses it

**D3** (blocked server.py): server.py is blocked: `fastapi` has no Rust equivalent. Rework that part in Rust, or keep the unit outside?

> Research the blocker first; then port it with the piece that uses it

**D4** (dependency fastapi): No crate does what fastapi does (used by 1 unit; Web framework: keep the app in Python). Reimplement what the app uses, or drop the feature?

> Reimplement only the part the app uses, proved by its recorded cases

**D5** (dependency uvicorn): No crate does what uvicorn does (used by 1 unit; a server is an application rewrite, not a port). Reimplement what the app uses, or drop the feature?

> Reimplement only the part the app uses, proved by its recorded cases

**D6** (dependency trimesh): Which crate replaces trimesh (used by 1 unit)?

> Research it against primary sources into rust/research/trimesh.md before porting what uses it

**D7** (dependency python-multipart): Which crate replaces python-multipart (declared, no unit imports it)?

> Research it against primary sources into rust/research/python-multipart.md before porting what uses it

**D8** (dependency numpy): numpy maps to ndarray only in part (used by 1 unit; Broadcasting and dtype rules differ; check numerics). Use it?

> Use ndarray, and record cases for the behavior it does not cover

**D9** (dependency pillow): pillow maps to image only in part (used by 1 unit). Use it?

> Use image, and record cases for the behavior it does not cover

**D10** (dependency pydantic): pydantic maps to serde, garde only in part (used by 1 unit; Validation errors will differ). Use it?

> Use serde, garde, and record cases for the behavior it does not cover

**D11** (dependency scipy): scipy maps to ndarray, statrs only in part (used by 1 unit). Use it?

> Use ndarray, statrs, and record cases for the behavior it does not cover

