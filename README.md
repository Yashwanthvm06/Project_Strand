<!-- mcp-name: io.github.Yashwanthvm06/strand-dna -->

# 🧬 Strand DNA

**Stop Gemini/GPT from rewriting what Claude already built when you hit rate limits.**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-3776AB.svg)](https://www.python.org/downloads/)
[![MCP Compatible](https://img.shields.io/badge/MCP-Compatible-63B950.svg)](https://modelcontextprotocol.io)
[![Tools](https://img.shields.io/badge/MCP%20Tools-7%20tools-blueviolet.svg)](#under-the-hood-7-tools-5-resources-2-prompts)
[![Onboarding](https://img.shields.io/badge/Onboarding-~220%20tokens-orange.svg)](#ai-zip-onboarding-example)

> **7 tools · ~220-token handoff · 233 KB runtime RAM · 100% local & offline (zero API keys, zero vector DB)**

![Strand DNA Demo](assets/demo.gif)

---

## ⚡ 1-Click Install & Zero-Clone Quick Start

### Option A: 1-Click IDE Install

- **Cursor:** [`Add Strand DNA to Cursor`](cursor://anysphere.cursor-deeplink/mcp/install?name=strand-dna&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyItLXF1aWV0Iiwic3RyYW5kLWRuYSJdfQ==)
- **VS Code:** [`Add Strand DNA to VS Code`](vscode:mcp/install?%7B%22name%22%3A%22strand-dna%22%2C%22type%22%3A%22stdio%22%2C%22command%22%3A%22uvx%22%2C%22args%22%3A%5B%22--quiet%22%2C%22strand-dna%22%5D%7D)

### Option B: `uvx` (Recommended — No Clone Needed)

**Claude Desktop / Cursor / Windsurf / Antigravity (`~/.gemini/config/mcp_config.json`):**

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

**Claude Code CLI:**
```bash
claude mcp add strand-dna -- uvx --quiet strand-dna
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

> **GUI `PATH` tip:** If a desktop app reports `spawn uvx ENOENT`, replace `"uvx"` with the full path from `which uvx` (macOS/Linux) or `where uvx` (Windows).

### Option C: Docker (`ghcr.io`)
```bash
docker run -i --rm -v "${PWD}:/workspace" ghcr.io/yashwanthvm06/strand-dna:latest
```

---

## 🆚 Why Strand DNA vs. Alternatives?

| Capability | **🧬 Strand DNA** | Plain `CLAUDE.md` | Generic Memory MCP (`mcp/memory`, `mem0`) | `claude-task-master` |
|---|---|---|---|---|
| **Survives Claude → Gemini → GPT switches** | ✅ **~220-token `AI-Zip`** | ⚠️ Often ignored as files grow | ⚠️ Noisy retrieval | ⚠️ Large task trees |
| **Blocks competing frameworks** (`vue` in `React`, `flask` in `FastAPI`) | ✅ **BLOCKED** | ❌ Passive text | ❌ None | ❌ None |
| **SHA-256 function/span locks** (`auth.py:login`) | ✅ **BLOCKED on tamper** | ❌ None | ❌ None | ❌ None |
| **Git-diff post-edit audit (`git_audit`)** | ✅ **Catches silent edits** | ❌ None | ❌ None | ❌ None |
| **Dependency-gated tasks (`depends_on`)** | ✅ **Yes** | ❌ None | ❌ None | ✅ Yes |
| **Zero API keys / Zero Vector DB** | ✅ **100% local `.strand/`** | ✅ Yes | ❌ Vector DB / APIs | ❌ Needs LLM keys |

---

## 💬 Just Talk Normally (No Commands to Memorize)

You don't need to type tool names. Talk in plain English—the AI handles Strand in the background:

| What You Say | What Strand Does Automatically |
|---|---|
| *"Start tracking this project"* | Scans repo, detects stack, creates `.strand/` + optional `CLAUDE.md`/`.cursorrules` |
| *"Lock PostgreSQL and freeze `auth.py:login`"* | Locks decision + SHA-256 hashes `login()` so no AI can alter it |
| *"I hit my limit, switching to Gemini"* | Saves session summary & generates a compact handoff |
| *"Continue the project"* (in a new AI) | New AI loads `AI-Zip` DNA, frozen spans, and next unblocked task |

---

## 🧬 `AI-Zip` Onboarding Example (~220 Tokens)

Instead of dumping a 10,000-token directory tree, a new AI receives this dense ~840-character briefing:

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

## 🔧 Under the Hood (7 Tools, 5 Resources, 2 Prompts)

| Tool | Purpose |
|---|---|
| `strand_setup` | Initialize Strand DNA (`auto_rules=True` adds `CLAUDE.md`/`.cursorrules`) or `rescan` |
| `strand_session` | `start` (onboard), `end`, `handoff`, or `status` |
| `strand_dna` | `get`, `approve`, `update`, `add_guideline`, `add_constraint`, `freeze`/`unfreeze` (paths & `file:func` spans), `global_rule`, `search` |
| `strand_decisions` | `lock`, `unlock` (requires `confirm_user_approved=True`), or `list` |
| `strand_progress` | `report`, `add_milestone`, `add_task` (`depends_on`), or `update_task` |
| `strand_check_drift` | `file_change`, `dependency`, `architecture`, `git_audit`, or `general` |
| `strand_drift_log` | View recent drift blocks and warnings |

- **5 MCP Resources:** `strand://project/dna`, `progress`, `decisions`, `sessions`, `onboarding`
- **2 MCP Prompts:** `onboard`, `handoff`

---

## 📁 Data & Clean Architecture

```text
your-project/.strand/          strand/
├── project_dna.json           ├── ports.py         # StrandStorePort (Protocol)
├── decisions.json             ├── store.py         # Mtime-cached JSON + STRAND.md sync
├── progress.json              ├── scanner.py       # os.scandir() stack & key-file detector
├── sessions.json              ├── dna.py           # Compact DNA, SHA-256 spans, synonym search
├── drift_log.json             ├── decisions.py     # Decision lock & stopword-filtered checks
└── STRAND.md                  ├── progress.py      # Milestones & depends_on DAG
                               ├── onboarding.py    # ~220-token AI-Zip briefing + Global DNA
                               ├── drift.py         # Pre/post-edit & git_audit enforcement
                               └── server.py        # Lazy DI container, 7 tools, 5 resources, 2 prompts
```

---

## 🛠️ Local Development & Contributing

```bash
git clone https://github.com/Yashwanthvm06/Project_Strand.git
cd Project_Strand
pip install -e .
python test_strand.py
```

Verify via MCP Inspector:
```bash
npx @modelcontextprotocol/inspector uvx --quiet strand-dna
```

## 📄 License

MIT License — see [LICENSE](LICENSE).
