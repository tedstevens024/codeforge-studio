# Studio kit
Design templates, genre sheets ("chipsets"), coding rules, personas, review gates, workflows and recovery notes for
CodeForge's local AI and the Design tab.

- genres/*.md and templates/*.md (except playtest-report, session-state) come from claude-code-game-studios
  (https://github.com/donchitos/claude-code-game-studios, commit abc0de7), MIT licence: see
  LICENSE-claude-code-game-studios.txt. Notes in the genre sheets about what a "one-shot" can build refer to that
  project's own tool; read them as design guidance.
- rules/, roles/, gates/, workflows/, agent_recovery.md are CodeForge's own, written from that project's ideas.
- Loaded by generators/studio_kit.py; the `<!-- words: ... -->` line lists the words that pull a file into the prompt.
