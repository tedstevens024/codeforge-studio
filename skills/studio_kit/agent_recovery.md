# Staying on track (small context)
- The FILE is the memory, not the chat. Before a long task, write the plan with design_write {template: "session-state"};
  update it after each milestone. The Studio adds the last checkpoint to your prompt.
- Check the result, not your words: a step is done only when its STUDIO RESULT says OK (file written, smoke passed).
  If an action returned nothing or failed, it did NOT happen; say so and send it again, smaller.
- On a failure: read the exact error, change ONE thing, test again. After two failures on the same error, read the
  file again (engine_read_lua) before editing; your memory of it is out of date.
- Big work in small pieces: one module, one fix, one test per round. Long code goes in its own module.
- Never fill a gap with guesses: when a needed file, asset or fact is missing, say what is missing and where.
- When stuck, report what is done, what is blocked and why; partial honest results beat a confident wrong one.
