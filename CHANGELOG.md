# Changelog

All notable changes to Strand DNA are documented in this file.

## [1.0.0] - 2026-12-31

### Added
- 7-tool consolidated MCP server (`strand_setup`, `strand_session`, `strand_dna`, `strand_decisions`, `strand_progress`, `strand_check_drift`, `strand_drift_log`), 7 MCP resources, and 2 MCP prompts (`onboard`, `handoff`).
- Compact `AI-Zip` onboarding briefing (`~220`-token baseline) with global personal rules (`~/.strand/global_dna.json`), active blockers, `FAILED[DO NOT REPEAT]:`, and `UNRESOLVED:` surfacing.
- Atomic `os.replace()` + `.strand.lock` storage with automatic `.json.bak` corruption recovery and schema backfill.
- AST (`ast.parse`) and lexer-aware span extraction (Python, JS/TS, Go, Rust, Java/C-like) with SHA-256 and whitespace-canonical hashes.
- Intent-aware decision lock verification (`conflict` vs harmless `related` mentions, explicit `"NOT X / avoid X"` prohibition extraction, and 15 bidirectional competing-tech clusters).
- Strict task `depends_on` DAG validation with iterative 3-color cycle detection and prerequisite completion gating.
- Pure-stdlib cross-file caller blast-radius scanning fallback (and Serena LSP `referencing_paths` integration) in `symbol_change`, plus Git `pre-commit` tamper protection and zero-token `post-commit` capture.
- Claim-vs-Git truth verification (`unreported_files`) on `end_session`.
- Multi-client rule generation (`CLAUDE.md`, `.cursorrules`, `AGENTS.md`, `GEMINI.md`) and A2A handoff envelopes (`strand.a2a.handoff/v1`) with optional `STRAND_HANDOFF_SECRET` HMAC-SHA256 signing.
