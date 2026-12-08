<!-- words: test smoke check verify regression bug fix -->
# Rules: testing
- Every write of a script is followed by engine_lua_smoke; never say "done" without a passing smoke test.
- A bug fix gets a check that fails on the old code: a smoke run with --press keys that reproduces the bug, or a
  cf.log line the smoke report shows. Watch it fail first, then fix, then watch it pass.
- Visual changes are checked with engine_screenshot (and playtest_check for movement and input).
- Report failures plainly with the error text; never claim a test passed that did not run.
