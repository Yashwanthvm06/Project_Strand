# 🧬 Strand DNA

**AI Project Governance via Model Context Protocol**

> *Your project's DNA. Continuity. Decisions. Progress. Zero drift.*

---

Strand DNA solves the **#1 problem** when switching between AI assistants (Claude, Gemini, ChatGPT, Copilot): **context drift** — where the new AI changes your tech stack, rewrites approved code, or ignores decisions the previous AI made.

Strand acts as a **persistent project governance layer** via MCP (Model Context Protocol). It auto-detects your project, locks your decisions, tracks progress, and **forces every AI session to onboard** before touching your code.

---

## ✨ Features

| Module | What It Does |
|---|---|
| 🧬 **Auto DNA Generator** | Scans your project to auto-detect tech stack, frameworks, databases, tools, and directory structure |
| 🚦 **Mandatory Onboarding** | Forces every new AI session to read the full project context before working |
| 🔒 **Decision Locking** | Lock user-approved decisions (stack, architecture, patterns) — no AI can override them |
| 📊 **Progress Tracker** | Milestones and tasks with completion %, shows each AI exactly where to continue |
| 🛡️ **Drift Detection** | Detects when an AI tries to change locked decisions, add competing frameworks, or modify key files |
| 📋 **Session Management** | Logs every AI session — what model was used, what was done, which files were changed |
| 🤝 **Handoff Generator** | Creates a comprehensive handoff document when you switch AIs |

---

## 🚀 Quick Start

### 1. Install

```bash
cd strand-dna
pip install -e .
```

Or install dependencies directly:

```bash
pip install "mcp[cli]>=1.0.0"
```

### 2. Configure Your MCP Client

Add Strand DNA to your MCP client's configuration:

#### Claude Desktop (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "strand-dna": {
      "command": "python",
      "args": ["-m", "strand"],
      "env": {
        "STRAND_PROJECT_ROOT": "D:/your/project/path"
      }
    }
  }
}
```

#### Cursor (`.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "strand-dna": {
      "command": "python",
      "args": ["-m", "strand"],
      "env": {
        "STRAND_PROJECT_ROOT": "D:/your/project/path"
      }
    }
  }
}
```

#### Antigravity (`.gemini/settings.json` or Plugins Manager)

```json
{
  "mcpServers": {
    "strand-dna": {
      "command": "python",
      "args": ["-m", "strand"],
      "env": {
        "STRAND_PROJECT_ROOT": "D:/your/project/path"
      }
    }
  }
}
```

#### VS Code / Continue.dev

```json
{
  "mcpServers": {
    "strand-dna": {
      "command": "python",
      "args": ["-m", "strand"],
      "env": {
        "STRAND_PROJECT_ROOT": "D:/your/project/path"
      }
    }
  }
}
```

### 3. Use It

Once configured, the AI tools become available in your MCP client. Here's the workflow:

```
Step 1:  strand_init          → Initialize DNA for your project
Step 2:  strand_approve_dna   → Review and approve the detected stack
Step 3:  strand_lock_decision → Lock important architecture decisions
Step 4:  strand_add_milestone → Set up progress tracking
Step 5:  strand_onboard       → (Automatic) Every new AI session reads this first
```

---

## 🔧 Available Tools (20 MCP Tools)

### Initialization
| Tool | Description |
|---|---|
| `strand_init` | Initialize Strand DNA for a project (auto-scans stack) |
| `strand_rescan` | Re-scan project after changes |

### Onboarding & Sessions
| Tool | Description |
|---|---|
| `strand_onboard` | 🚦 **MANDATORY** — Call first in every AI session |
| `strand_end_session` | Log what was accomplished before finishing |
| `strand_handoff` | Generate handoff document for the next AI |
| `strand_status` | Quick overview of project state |

### DNA Management
| Tool | Description |
|---|---|
| `strand_get_dna` | Get the full project DNA |
| `strand_update_dna` | Update DNA sections (problem, solution, phase, etc.) |
| `strand_approve_dna` | User approves the DNA baseline |
| `strand_add_guideline` | Add a guideline for all AIs to follow |
| `strand_add_constraint` | Add a constraint no AI may violate |

### Decision Locking
| Tool | Description |
|---|---|
| `strand_lock_decision` | 🔒 Lock a decision (stack, architecture, pattern, etc.) |
| `strand_unlock_decision` | 🔓 Unlock with user approval |
| `strand_list_decisions` | List all decisions with lock status |

### Progress Tracking
| Tool | Description |
|---|---|
| `strand_add_milestone` | Add a milestone with tasks |
| `strand_add_task` | Add a task to a milestone |
| `strand_update_task` | Mark tasks as in_progress, completed, or blocked |
| `strand_progress` | 📊 Full progress report with % completion |

### Drift Detection
| Tool | Description |
|---|---|
| `strand_check_drift` | 🛡️ Check if a proposed change would cause drift |
| `strand_drift_log` | View drift detection history |

---

## 📁 Project Data Structure

Strand stores all data in a `.strand/` directory inside your project:

```
your-project/
├── .strand/
│   ├── project_dna.json      # Project identity, stack, architecture
│   ├── decisions.json         # Locked/unlocked decisions
│   ├── progress.json          # Milestones and task tracking
│   ├── sessions.json          # AI session history
│   └── drift_log.json         # Drift detection events
├── src/
├── package.json
└── ...
```

> 💡 **Tip:** Add `.strand/` to your `.gitignore` or commit it to share project governance with your team.

---

## 🔄 Typical Workflow

```
You + Claude                    You + Gemini (after Claude limit)
─────────────                   ──────────────────────────────────
1. strand_init                  1. strand_onboard  ← Reads EVERYTHING
2. Work on features             2. Sees locked decisions ← Can't change
3. strand_lock_decision         3. Sees progress (63%) ← Knows where to continue
4. strand_update_task           4. strand_check_drift ← Before any changes
5. strand_end_session           5. Continues from exact point
                                6. strand_update_task
                                7. strand_end_session
```

### What the AI Sees on Onboarding

```
======================================================================
🧬 STRAND DNA — MANDATORY PROJECT ONBOARDING
======================================================================

╔══════════════════════════════════════════════════════════════════╗
║  ⚠️  READ THIS ENTIRELY BEFORE DOING ANY WORK                   ║
║  You are CONTINUING work on an existing project.                ║
║  Do NOT start fresh. Do NOT reinvent what's already built.      ║
╚══════════════════════════════════════════════════════════════════╝

## 📌 PROJECT IDENTITY
- Name: my-awesome-app
- AI Sessions So Far: 3
- DNA Approved by User: ✅ Yes

## 🎯 PROBLEM STATEMENT
Build a task management API with real-time notifications...

## 🛠️ TECH STACK — DO NOT CHANGE
- Languages: typescript
- Frameworks: Next.js, Express.js
- Databases: PostgreSQL, Prisma ORM

## 🔒 LOCKED DECISIONS — DO NOT MODIFY THESE
### [STACK]
- Use PostgreSQL (not MongoDB or SQLite)
### [ARCHITECTURE]
- RESTful API with Express, NOT GraphQL

## 📊 PROJECT PROGRESS
Overall Completion: 63.0%
[████████████░░░░░░░░] 63.0%

➡️ NEXT TASK: Implement notification service
======================================================================
```

---

## 🏗️ Architecture

```
strand/
├── __init__.py         # Package metadata
├── __main__.py         # Entry: python -m strand
├── server.py           # MCP server — all 20 tools + 5 resources
├── store.py            # Core storage layer (.strand/ directory)
├── scanner.py          # Auto-detects tech stack from project files
├── dna.py              # DNA generator and manager
├── decisions.py        # Decision lock system
├── onboarding.py       # Mandatory onboarding gate
├── progress.py         # Milestone and task tracker
└── drift.py            # Drift detection engine
```

---

## 🤝 Works With

Strand DNA works with **any MCP-compatible client**:

- ✅ Claude Desktop
- ✅ Cursor
- ✅ Antigravity
- ✅ VS Code (via Continue.dev, Copilot, Cline)
- ✅ Windsurf
- ✅ Any custom MCP client

---

## 📄 License

MIT License — see [LICENSE](LICENSE).

---

**Built with ❤️ to solve the #1 pain of multi-AI development.**
