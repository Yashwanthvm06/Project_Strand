<!-- mcp-name: io.github.Yashwanthvm06/strand-dna -->

# 🧬 Strand DNA

**Keep AI coding models aligned on your stack, decisions, and progress when you switch sessions or hit rate limits.**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-3776AB.svg)](https://www.python.org/downloads/)
[![MCP Compatible](https://img.shields.io/badge/MCP-Compatible-63B950.svg)](https://modelcontextprotocol.io)
[![Tools](https://img.shields.io/badge/MCP%20Tools-7%20tools-blueviolet.svg)](#under-the-hood-7-tools-7-resources-2-prompts)
[![Onboarding](https://img.shields.io/badge/AI--Zip-~220%20tok%20baseline-orange.svg)](#ai-zip-onboarding-example)

> **7 tools · 7 resources · 2 prompts · 100% local & offline (zero API keys, zero vector DB)**

![Strand DNA Demo](assets/demo.gif)

---

## ✨ Key Advantages of Strand DNA

- **Cross-Model Continuity in One Call:** Compact `AI-Zip` onboarding (~220-token baseline; scales with locked rules and milestones) gives any incoming model your stack, locked decisions, progress, last completed session, and exact next task.
- **Explicit Protection Levels (Honest & Transparent):**
  - **Pre-edit checks** (`strand_check_drift`) warn on decision conflicts and flag competing stack changes, frozen paths, and locked spans.
  - **Post-edit detection** (`git_audit`) inspects uncommitted edits, dependency manifest diffs, and SHA-256 function/span hashes.
  - **Commit-time blocking** (`git_hook=True` / `python -m strand.hook install`) installs a local Git `pre-commit` hook that rejects commits touching frozen paths, tampered locked spans, or competing/removed approved dependencies.
- **Zero-Token Auto Session Capture:** Captures compact Git + task deltas (`files_modified`, `diff_stat`, newly completed tasks, drift-block counts) with zero raw chat transcripts and zero LLM calls — optional `post-commit` hook captures every commit automatically.
- **Clean, Zero-Bloat Local Storage:** Stores everything inside `.strand/` as compact JSON + `.json.bak` corruption backups + auto-synced `.strand/STRAND.md` using only Python stdlib + `mcp>=2.0.0`, atomic `os.replace()` writes, and cross-process `.strand.lock` file locking.
- **Dependency-Gated Task Planning:** Milestones and tasks support validated `depends_on` DAGs with cycle detection and prerequisite completion gating.
- **Function/Span Locking + Caller Blast-Radius Gate:** Python `ast` + JS/TS/Go/Rust/Java lexer span hashing, plus a `symbol_change` gate with automatic local caller scanning (or Serena LSP `referencing_paths`) and frozen-zone checks.
- **A2A-Compatible Handoff Envelopes:** Exports and validates structured `strand.a2a.handoff/v1` `AgentCard` + `Task`/`Artifact` bundles (`TextPart` + `DataPart` with SHA-256 integrity digest and optional `STRAND_HANDOFF_SECRET` HMAC-SHA256 signing).
- **Offline Synonym Search & Global Rules:** Weighted keyword/synonym search across decisions, tasks, stack, guidelines, and sessions, plus optional cross-project rules in `~/.strand/global_dna.json`.

---

## ⚡ Quick Start

### Option A: Local Development / Clone (Available Now)

```bash
git clone https://github.com/Yashwanthvm06/Project_Strand.git
cd Project_Strand
pip install -e .
python test_strand.py
```

Configure your MCP client (**Claude Desktop / Cursor / Windsurf / Antigravity `~/.gemini/config/mcp_config.json`**):

```json
{
  "mcpServers": {
    "strand-dna": {
      "command": "python",
      "args": ["-m", "strand", "--project-root", "/path/to/your/project"]
    }
  }
}
```

### Option B: `uvx` (Once Published to PyPI)

```json
{
  "mcpServers": {
    "strand-dna": {
      "command": "uvx",
      "args": ["--quiet", "strand-dna", "--project-root", "/path/to/your/project"]
    }
  }
}
```

**VS Code (`.vscode/mcp.json`):**
```json
{
  "servers": {
    "strand-dna": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--quiet", "strand-dna", "--project-root", "${workspaceFolder}"]
    }
  }
}
```

> **Path note:** Always pass `--project-root` (or `STRAND_PROJECT_ROOT`) in GUI apps so `.strand/` is created inside your repository, not the client's working directory.

### Option C: Docker (`ghcr.io`)
```bash
docker run -i --rm -v "${PWD}:/workspace" ghcr.io/yashwanthvm06/strand-dna:latest
```

### Optional: Install Git Enforcement, Auto-Capture & CI Guard
```bash
python -m strand.hook install --root /path/to/your/project --post-commit
python -m strand.hook ci --root /path/to/your/project --base origin/main --head HEAD
```
See [`examples/strand-guard.yml`](examples/strand-guard.yml) for a drop-in GitHub Actions workflow that catches `--no-verify` hook bypasses on pull requests. Or ask your AI to run `strand_setup(..., git_hook=True)`.

---

## 💬 Just Talk Normally

You don't need to memorize tool names. Speak in plain English and the AI drives Strand in the background:

| What You Say | What Strand Does |
|---|---|
| *"Start tracking this project and enable git hooks"* | Scans repo, creates `.strand/`, optionally writes `CLAUDE.md`/`.cursorrules`/`AGENTS.md`/`GEMINI.md`, and installs `pre-commit`/`post-commit` hooks |
| *"Lock PostgreSQL and freeze `auth.py:login`"* | Records locked decision + hashes `login()` for drift checks & commit auditing |
| *"I hit my limit, switching to Gemini"* | Auto-captures delta summary & produces a compact handoff |
| *"Continue the project"* (in a new session) | Loads `AI-Zip` state, locked rules, blockers, and next unblocked task |

---

## 🧬 `AI-Zip` Onboarding Example

On a small project, `strand_session(action="start")` returns a compact briefing (~840 chars / ~210–220 tokens baseline; grows linearly with rules and milestones):

```text
SESSION:sess_4fb31d81
STRAND ONBOARDING | Continue existing project; do NOT alter locked stack/arch without user approval.
PROJECT: PulseBoard | Approved: Yes | Phase: active | Sessions: 2
STACK[LOCKED]: Lang=python,ts | FW=FastAPI,React | DB=PostgreSQL
LOCKS[DO NOT CHANGE]:
- [database] Use PostgreSQL: Primary DB is PostgreSQL, NOT MongoDB or SQLite
LOCKED_SPANS: auth.py:login
PROGRESS: 50.0% [✅M1:DB(2/2) | 🔶M2:Auth(0/2)] | NEXT: "Build JWT middleware" (id:task_c3d4)
LAST: [claude 2026-12-30T22:50] Finished DB schema [files: db.py, auth.py]
RULES: Work from NEXT | Respect LOCKS | `strand_check_drift` before arch/dep/git edits
```

---

## 🔧 Under the Hood (7 Tools, 7 Resources, 2 Prompts)

| Tool | Purpose |
|---|---|
| `strand_setup` | Initialize (`auto_rules=True`, `git_hook=True`) or `rescan` |
| `strand_session` | `start`, `end` (auto-captures delta, `failed_attempts`, and `unresolved` work), `handoff` (`summary="a2a"` for A2A JSON), `ingest_handoff`, or `status` |
| `strand_dna` | `get` (`full=True` for full JSON), `approve`, `update`, `add_guideline`, `add_constraint`, `freeze`/`unfreeze` (paths & `file:symbol` spans; `unfreeze` requires `confirm_user_approved=True`), `global_rule`, `search` |
| `strand_decisions` | `lock`, `unlock` (`confirm_user_approved=True`), or `list` |
| `strand_progress` | `report`, `add_milestone`, `add_task` (`depends_on`), or `update_task` |
| `strand_check_drift` | `file_change`, `dependency`, `architecture`, `symbol_change`, `git_audit`, or `general` |
| `strand_drift_log` | View recent drift blocks and warnings |

- **7 MCP Resources:** `strand://project/dna`, `progress`, `decisions`, `sessions`, `onboarding`, `agent-card`, `handoff-a2a`
- **2 MCP Prompts:** `onboard`, `handoff`

---

## 📁 Data & Clean Architecture

```text
your-project/.strand/          strand/
├── project_dna.json           ├── __init__.py       # Package version & metadata
├── decisions.json             ├── __main__.py       # Entrypoint: python -m strand
├── progress.json              ├── ports.py          # StrandStorePort (Protocol)
├── sessions.json              ├── store.py          # Atomic os.replace + .strand.lock + STRAND.md sync
├── drift_log.json             ├── scanner.py        # Stack & key-file detector
├── .strand.lock               ├── span_extractor.py # Python AST + JS/TS/C-like lexer
└── STRAND.md                  ├── dna.py            # Compact DNA, spans, global rules, search
                               ├── decisions.py      # Decision locks & keyword checks
                               ├── progress.py       # Milestones, depends_on DAG, completion gate
                               ├── capture.py        # Zero-token Git + task delta capture
                               ├── onboarding.py     # AI-Zip briefing + blockers + Global DNA
                               ├── drift.py          # Pre/post-edit, symbol_change & git_audit checks
                               ├── hook.py           # Git pre-commit & post-commit CLI
                               ├── a2a.py            # A2A AgentCard & handoff artifact adapter
                               └── server.py         # Lazy DI container, 7 tools, 7 resources, 2 prompts
```

---

## 🛠️ Verification

```bash
python test_strand.py
python examples/cross_model_demo.py
npx @modelcontextprotocol/inspector python -m strand --project-root /path/to/your/project
```

## 📄 License

MIT License — see [LICENSE](LICENSE).
