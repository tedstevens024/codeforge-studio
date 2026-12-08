<!-- words: balance overpowered underpowered too hard too easy tuning -->
# Workflow: balance check
1. Read the CONFIG tables (engine_read_lua) for the systems in question.
2. Make a small table: each weapon/enemy with damage, rate, health, speed; compute time-to-kill and shots-to-kill.
3. Compare with the difficulty curve doc (design_read difficulty-curve) and the genre sheet's feel.
4. Flag outliers (one gun twice as good as the rest, an enemy that can't be escaped), propose new numbers.
5. Change numbers only with engine_edit_lua, then engine_lua_smoke and playtest_check.
