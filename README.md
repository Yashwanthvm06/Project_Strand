<!-- mcp-name: io.github.Yashwanthvm06/strand-dna -->

# 🧬 Strand DNA

**Infrastructure that makes AI project decisions persistent, violations detectable, and protected changes enforceable across model switches.**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![CI Tests & 100-Scenario Benchmark](https://github.com/Yashwanthvm06/Project_Strand/actions/workflows/test.yml/badge.svg)](https://github.com/Yashwanthvm06/Project_Strand/actions/workflows/test.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-3776AB.svg)](https://www.python.org/downloads/)
[![MCP Compatible](https://img.shields.io/badge/MCP-Compatible-63B950.svg)](https://modelcontextprotocol.io)
[![Tools](https://img.shields.io/badge/MCP%20Tools-7%20tools-blueviolet.svg)](#under-the-hood-7-tools-7-resources-2-prompts)
[![Onboarding](https://img.shields.io/badge/AI--Zip-~176%20to%20348%20est.%20tok-orange.svg)](#ai-zip-onboarding-example)

> **7 tools · 7 resources · 2 prompts · 100% local & offline (zero API keys, zero vector DB)**

![Strand DNA Demo](assets/demo.gif)

---

## ✨ Key Advantages of Strand DNA

- **Cross-Model Continuity & Universal Free-Tier Resume:** Compact `AI-Zip` onboarding (`706–952 chars / ~176–238 est. tokens` on minimal 1-lock baselines; `1,394 chars / ~348 est. tokens` on our 5-decision / 6-span polyglot fixture; bounded `<= 2,200 chars` at scale with automatic sudden-cutoff WIP recovery) gives any incoming model your stack, locks, and next task — and `python -m strand resume` + lossless `.strand/STRAND.md` let zero-MCP ChatGPT/Claude Web users resume cleanly too.
- **Explicit 3-Tier Enforcement Model (Honest Trust Boundaries):**
  - **Advisory (MCP pre-edit checks):** `strand_check_drift` warns on decision conflicts, uncertain edits, and `APPROVAL_REQUIRED` impact — relies on the AI invoking and obeying MCP (not a local filesystem sandbox).
  - **Local Enforcement (`pre-commit` + `git_audit`):** `git_hook=True` / `python -m strand.hook install` blocks normal `git commit` calls touching `frozen_paths`, altered SHA-256 `locked_spans`, competing/removed approved dependencies, or stripped `.strand/` locks (and `git_audit` detects silent working-tree edits). Local hooks can still be bypassed via `--no-verify` if an agent has shell access.
  - **Remote Enforcement (CI + Branch Protection + CODEOWNERS):** `python -m strand.hook ci` ([`examples/strand-guard.yml`](examples/strand-guard.yml)) rejects PR/push commit ranges that bypassed `--no-verify`, while [`examples/CODEOWNERS`](examples/CODEOWNERS) + branch rules protect `.strand/` and workflows from unauthorized modification.
  - **Span lock scope:** SHA-256 span hashing verifies that a protected function itself was not altered or removed; pair with tests and review to catch duplicate shadow implementations placed elsewhere.
- **Zero-Token Auto Session Capture:** Captures compact Git + task deltas (`files_modified`, `diff_stat`, newly completed tasks, drift-block counts) with zero raw chat transcripts and zero LLM calls — optional `post-commit` hook captures every commit automatically.
- **Clean, Zero-Bloat Local Storage:** Stores everything inside `.strand/` as compact JSON + 2-generation `.json.bak`/`.json.bak2` corruption backups + auto-synced `.strand/STRAND.md` using only Python stdlib + `mcp>=2.0.0`, atomic `os.replace()` writes, and cross-process `.strand.lock` file locking.
- **Dependency-Gated Task Planning:** Milestones and tasks support validated `depends_on` DAGs with cycle detection and prerequisite completion gating.
- **Function/Span Locking + Caller Blast-Radius Gate:** Python `ast` + JS/TS/Go/Rust/Java lexer span hashing, plus `symbol_change` supporting **caller-supplied** Serena LSP refs, an optional **`STRAND_SERENA_CMD` stdio MCP bridge**, or an approximate regex fallback (`complete=False`/labeled approximate).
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

### Optional: Connect Serena LSP Bridge Automatically
```bash
# Optional: point Strand directly to a Serena MCP stdio server for automatic LSP span locking & caller lookups
export STRAND_SERENA_CMD="uvx --from git+https://github.com/oraios/serena serena start-mcp-server --context ide-assistant --project {root}"
```

### Optional: Install Git Enforcement, Auto-Capture & CI Guard
```bash
python -m strand.hook install --root /path/to/your/project --post-commit
python -m strand.hook ci --root /path/to/your/project --base origin/main --head HEAD
```
See [`examples/strand-guard.yml`](examples/strand-guard.yml) for a drop-in GitHub Actions workflow that catches `--no-verify` hook bypasses on pull requests, and [`examples/CODEOWNERS`](examples/CODEOWNERS) to require human approval for edits to `.strand/` or the guard workflow. Or ask your AI to run `strand_setup(..., git_hook=True)`.

---

## 💬 Just Talk Normally

You don't need to memorize tool names. Speak in plain English and the AI drives Strand in the background:

| What You Say | What Strand Does |
|---|---|
| *"Start tracking this project and enable git hooks"* | Scans repo, creates `.strand/`, optionally writes `CLAUDE.md`/`.cursorrules`/`AGENTS.md`/`GEMINI.md`, and installs `pre-commit`/`post-commit` hooks |
| *"Lock PostgreSQL and freeze `auth.py:login`"* | Records locked decision + hashes `login()` for drift checks & commit auditing |
| *"I hit my limit, switching to Gemini"* | Calls `strand_session(action="switch", model_name="gemini")` to capture Git delta, optional mid-task checkpoint, and emit the next-model briefing in one shot |
| *"Continue the project"* (in a new session) | Loads `AI-Zip` state, locked rules, blockers, checkpoint steps, and next unblocked task |

---

## 🌐 Client Compatibility Matrix

Strand stores state locally in `.strand/`, so **cross-model portability** works across MCP-native IDEs, CLIs, and zero-MCP web chat interfaces—with explicit limits on automatic execution per client:

| Client / Environment | Integration Mode | What Works | Honest Limit |
|---|---|---|---|
| **Claude Desktop / Claude Code CLI** | Native MCP (`stdio`) | Full 7 tools, 7 resources, 2 prompts + `CLAUDE.md` rule | Client model decides when to call MCP unless Git/CI hooks catch drift |
| **Cursor / Windsurf / Antigravity** | Native MCP (`stdio`) | Full 7 tools, 7 resources, prompts + `.cursorrules` / `GEMINI.md` / `AGENTS.md` | Pass `--project-root` in GUI config so `.strand/` resolves inside repo |
| **VS Code (MCP)** | Native MCP (`stdio`) | Full MCP tools/resources via `.vscode/mcp.json` (`${workspaceFolder}`) | Requires VS Code MCP support enabled |
| **ChatGPT Web / Gemini Web / Claude Web (Free Tiers)** | CLI + `.strand/STRAND.md` | Run `python -m strand resume` (or `--a2a`) and paste into web chat | Browser UIs do not auto-attach local stdio MCP servers without a bridge |
| **GitHub Actions / Team CI** | Headless CLI (`strand.hook ci`) | Rejects `--no-verify` hook bypasses, tampered `.strand/`, and broken span locks | Requires repo branch protection + `CODEOWNERS` for hard enforcement |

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
| `strand_session` | `start`, `end`, `switch` (one-shot close + capture + next-model briefing), `handoff` (`summary="a2a"` for A2A JSON), `ingest_handoff`, or `status`; optional `checkpoint` (`done`/`remaining`/`tests_run`/`build_passed`) |
| `strand_dna` | `get` (`full=True` for full JSON), `approve`, `update`, `add_guideline`, `add_constraint`, `freeze`/`unfreeze` (paths & `file:symbol` spans; `unfreeze` requires MCP elicitation or interactive CLI), `global_rule`, `search` |
| `strand_decisions` | `lock` (supports optional `deny_packages`/`allow_packages`), `unlock` (requires MCP elicitation or interactive CLI), or `list` |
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
                               ├── drift.py           # Pre-edit file, dependency & architecture drift checks
                               ├── git_audit.py       # Git working-tree, pre-commit & CI range auditing
                               ├── span_audit.py      # SHA-256 span locks, shadow detection & LSP symbol gate
                               ├── serena_bridge.py   # Optional stdio MCP client for Serena LSP
                               ├── hook.py            # Git pre-commit, post-commit & CI range CLI
                               ├── a2a.py            # A2A AgentCard & handoff artifact adapter
                               └── server.py         # Lazy DI container, 7 tools, 7 resources, 2 prompts
```

---

## 🛠️ Verification

```bash
python test_strand.py
python tests/test_adversarial.py
python benchmarks/run_benchmark.py
python examples/cross_model_demo.py
python -m strand resume --project-root /path/to/your/project
python -m strand uninstall --project-root /path/to/your/project
npx @modelcontextprotocol/inspector python -m strand --project-root /path/to/your/project
```

## 📄 License

MIT License — see [LICENSE](LICENSE).
