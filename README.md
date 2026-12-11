# 🧬 Strand DNA

**AI Project Governance via Model Context Protocol**

> *Your project's DNA. Continuity. Decisions. Progress. Zero drift.*

---

Strand DNA solves the **#1 problem** when switching between AI assistants (Claude, Gemini, ChatGPT, Copilot): **context drift** — where the new AI changes your tech stack, rewrites approved code, or ignores decisions the previous AI made.

You **don't need to memorize any commands**. Just talk to your AI in normal English—Strand works invisibly in the background via MCP (Model Context Protocol).

---

## 💬 Just Talk Normally (How You Use It)

| What You Say in Plain English | What Strand Does Automatically |
|---|---|
| *"Start tracking this project"* | Scans your repo, detects the stack, and creates `.strand/` |
| *"Approve this plan"* | Locks the baseline DNA for all future AI sessions |
| *"Remember we're using PostgreSQL, don't switch it"* | Locks the decision so no AI can override it |
| *"Set up milestones for Auth, API, and UI"* | Tracks milestones, tasks, and % completion |
| *"I hit my limit, switching to Gemini"* | Saves a session summary and handoff briefing |
| *"Continue the project"* (in a new AI) | New AI auto-reads the DNA, locked decisions, and next task |

---

## ✨ Features

| Module | What It Does |
|---|---|
| 🧬 **Auto DNA Generator** | Scans your project to auto-detect tech stack, frameworks, databases, tools, and key files |
| 🚦 **Token-Light Onboarding** | Compact ~220-token briefing (`AI-Zip` shorthand) so any new AI resumes instantly |
| 🔒 **Decision Locking & Frozen Zones** | Lock stack/architecture decisions and freeze finished files or folders (`freeze` / `unfreeze`) |
| 📊 **Dependency-Aware Progress** | Milestones and tasks (`depends_on` gating) with % completion and auto-synced `.strand/STRAND.md` |
| 🛡️ **Pre- & Post-Edit Drift Detection** | Blocks competing frameworks and runs `git_audit` on uncommitted changes |
| 🔍 **Offline Smart Search** | Search decisions, tasks, guidelines, and sessions without a vector DB or API keys |
| 🐳 **Docker Ready** | Run locally with `python -m strand` or in a container via `Dockerfile` |

---

## 🚀 Quick Start

### 1. Install

```bash
git clone https://github.com/Yashwanthvm06/Project_Strand.git
cd Project_Strand
pip install -e .
```

### 2. Add to Your MCP Client

#### Antigravity (`~/.gemini/config/mcp_config.json`) / Claude Desktop / Cursor

```json
{
  "mcpServers": {
    "strand-dna": {
      "command": "python",
      "args": ["-m", "strand"],
      "env": {
        "STRAND_PROJECT_ROOT": "D:/path/to/your/project"
      }
    }
  }
}
```

Restart your MCP client, then just say: **"Start tracking this project with Strand."**

---

## 🔧 Under the Hood (7 Clean MCP Tools)

Instead of making the AI juggle dozens of commands, Strand exposes **7 focused tools** with built-in background instructions:

| Tool | Purpose |
|---|---|
| `strand_setup` | Initialize Strand DNA or re-scan after code/dependency changes |
| `strand_session` | `start` (onboard), `end` (log work), `handoff`, or `status` |
| `strand_dna` | `get`, `approve`, `update`, `add_guideline`, or `add_constraint` |
| `strand_decisions` | `lock`, `unlock`, or `list` protected decisions |
| `strand_progress` | `report`, `add_milestone`, `add_task`, or `update_task` |
| `strand_check_drift` | Check before changing dependencies, key files, or architecture |
| `strand_drift_log` | View recent drift blocks and warnings |

Plus 5 MCP Resources (`strand://project/dna`, `progress`, `decisions`, `sessions`, `onboarding`).

---

## 📁 Project Data Structure

Strand stores all governance data locally in a `.strand/` folder inside your project:

```text
your-project/
├── .strand/
│   ├── project_dna.json      # Project identity, stack, architecture
│   ├── decisions.json        # Locked/unlocked decisions
│   ├── progress.json         # Milestones and task tracking
│   ├── sessions.json         # AI session history
│   └── drift_log.json        # Drift detection events
├── src/
└── ...
```

---

## 🏗️ Architecture

```text
strand/
├── __init__.py         # Package metadata
├── __main__.py         # Entry: python -m strand
├── server.py           # MCP server — 7 tools + 5 resources + AI instructions
├── store.py            # Core storage layer (.strand/ directory)
├── scanner.py          # Auto-detects tech stack from project files
├── dna.py              # DNA generator and manager
├── decisions.py        # Decision lock system
├── onboarding.py       # Mandatory onboarding gate
├── progress.py         # Milestone and task tracker
└── drift.py            # Drift detection engine
```

---

## 📄 License

MIT License — see [LICENSE](LICENSE).
