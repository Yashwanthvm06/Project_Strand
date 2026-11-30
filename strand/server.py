"""
🧬 Strand DNA — MCP Server
AI Project Governance via Model Context Protocol.

The main entry point that exposes all Strand tools and resources
to any MCP-compatible client (Claude Desktop, Cursor, Antigravity,
VS Code, Continue.dev, etc.)

Usage:
    python -m strand.server                          # Uses CWD
    STRAND_PROJECT_ROOT=/path python -m strand.server # Specific project
"""

import json
import os
import sys
from typing import Optional

from mcp.server.mcpserver import MCPServer

from .store import StrandStore
from .dna import DNAGenerator
from .decisions import DecisionLock
from .onboarding import OnboardingGate
from .progress import ProgressTracker
from .drift import DriftDetector


# ═══════════════════════════════════════════════════════════════════════
# Server Setup
# ═══════════════════════════════════════════════════════════════════════

mcp = MCPServer(
    "strand-dna",
    description=(
        "🧬 Strand DNA — AI Project Governance MCP Server. "
        "Maintains project continuity across AI sessions, locks user-approved "
        "decisions, tracks milestone progress, and detects architectural drift. "
        "Call strand_onboard FIRST when starting any work session."
    ),
)

# Project root: env var > CLI arg > CWD
PROJECT_ROOT = os.environ.get(
    "STRAND_PROJECT_ROOT",
    sys.argv[1] if len(sys.argv) > 1 else os.getcwd(),
)

# Initialize core components
store = StrandStore(PROJECT_ROOT)
dna_gen = DNAGenerator(store)
decision_lock = DecisionLock(store)
onboarding_gate = OnboardingGate(store)
progress_tracker = ProgressTracker(store)
drift_detector = DriftDetector(store)


# ═══════════════════════════════════════════════════════════════════════
# 1. INITIALIZATION
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_init(
    project_name: str = "",
    problem_statement: str = "",
    proposed_solution: str = "",
) -> str:
    """
    🧬 Initialize Strand DNA for the current project.
    Auto-scans tech stack, structure, and creates the project DNA file.
    Run this ONCE at the start of a project.

    Args:
        project_name: Name of the project (auto-detected from directory if empty)
        problem_statement: What problem this project solves
        proposed_solution: The proposed approach/solution
    """
    store.initialize()
    dna = dna_gen.generate_dna(project_name, problem_statement, proposed_solution)

    return json.dumps(
        {
            "status": "✅ Strand DNA initialized successfully!",
            "project_name": dna["project_name"],
            "detected": {
                "languages": dna["tech_stack"]["languages"],
                "frameworks": dna["tech_stack"]["frameworks"],
                "databases": dna["tech_stack"]["databases"],
                "tools": dna["tech_stack"]["tools"],
            },
            "next_steps": [
                "Review the detected stack with strand_get_dna",
                "Update problem/solution with strand_update_dna if needed",
                "Approve the DNA with strand_approve_dna",
                "Add milestones with strand_add_milestone",
                "Lock important decisions with strand_lock_decision",
            ],
        },
        indent=2,
    )


# ═══════════════════════════════════════════════════════════════════════
# 2. MANDATORY ONBOARDING
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_onboard(model_name: str = "unknown") -> str:
    """
    🚦 MANDATORY — Call this FIRST when starting work on a project.

    Returns the full project context including: identity, problem/solution,
    tech stack, locked decisions, progress, and session history.
    You MUST read and follow everything in the onboarding briefing.

    Args:
        model_name: Which AI model is working (claude, gemini, gpt, copilot, etc.)
    """
    if not store.is_initialized():
        return (
            "❌ Strand DNA not initialized for this project.\n"
            "Run strand_init first to create the project DNA."
        )

    session = onboarding_gate.start_session(model_name)
    briefing = onboarding_gate.generate_onboarding()

    return f"📋 Session ID: {session['id']}\n\n{briefing}"


# ═══════════════════════════════════════════════════════════════════════
# 3. DNA MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_get_dna() -> str:
    """Get the complete project DNA — identity, stack, architecture, constraints, and status."""
    if not store.is_initialized():
        return "❌ Strand not initialized. Run strand_init first."
    return json.dumps(dna_gen.get_dna(), indent=2)


@mcp.tool()
def strand_update_dna(section: str, value: str) -> str:
    """
    Update a specific section of the project DNA.

    Args:
        section: Section to update. Supported:
            - problem_statement
            - proposed_solution
            - architecture.pattern
            - architecture.description
            - current_phase
            - guidelines (JSON array string)
            - constraints (JSON array string)
            - working_environment.os
        value: New value (plain string or JSON string for complex fields)
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."

    # Build nested update dict from dot-notation path
    parts = section.split(".")
    updates = {}
    current = updates
    for i, part in enumerate(parts):
        if i == len(parts) - 1:
            # Try parsing as JSON first, fall back to plain string
            try:
                current[part] = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                current[part] = value
        else:
            current[part] = {}
            current = current[part]

    dna = dna_gen.update_dna(updates)
    return f"✅ DNA section '{section}' updated successfully."


@mcp.tool()
def strand_approve_dna() -> str:
    """
    ✅ User approves the current project DNA.
    After approval, the stack and architecture become the locked baseline.
    Any AI that connects will see this as the approved foundation.
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."
    dna = dna_gen.approve_dna()
    return (
        f"✅ Project DNA APPROVED at {dna.get('approved_at')}.\n"
        f"The tech stack, architecture, and approach are now the official baseline.\n"
        f"All future AI sessions will be required to follow this DNA."
    )


@mcp.tool()
def strand_rescan() -> str:
    """
    Re-scan the project directory to detect stack changes.
    Useful after adding new dependencies or restructuring files.
    Preserves user-entered data (problem, solution, guidelines).
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."
    dna = dna_gen.rescan()
    return (
        f"✅ Project re-scanned.\n\n"
        f"Languages: {', '.join(dna['tech_stack']['languages']) or 'none detected'}\n"
        f"Frameworks: {', '.join(dna['tech_stack']['frameworks']) or 'none detected'}\n"
        f"Databases: {', '.join(dna['tech_stack']['databases']) or 'none detected'}\n"
        f"Tools: {', '.join(dna['tech_stack']['tools']) or 'none detected'}"
    )


@mcp.tool()
def strand_add_guideline(guideline: str) -> str:
    """
    Add a project guideline that all AI sessions must follow.

    Args:
        guideline: The guideline text (e.g., "Always use async/await, never callbacks")
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."
    dna_gen.add_guideline(guideline)
    return f"✅ Guideline added: {guideline}"


@mcp.tool()
def strand_add_constraint(constraint: str) -> str:
    """
    Add a project constraint that no AI session may violate.

    Args:
        constraint: The constraint text (e.g., "Do NOT use any CSS framework besides Tailwind")
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."
    dna_gen.add_constraint(constraint)
    return f"🚫 Constraint added: {constraint}"


# ═══════════════════════════════════════════════════════════════════════
# 4. DECISION LOCKING
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_lock_decision(
    title: str,
    description: str,
    category: str = "other",
    reason: str = "",
) -> str:
    """
    🔒 Lock a project decision. Locked decisions CANNOT be changed
    by any AI without explicit user approval.

    Args:
        title: Short title (e.g., "Use PostgreSQL for database")
        description: Detailed description of what was decided
        category: stack | architecture | pattern | dependency | structure | workflow | convention | api | database | other
        reason: Why this decision was made
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."
    dec = decision_lock.add_decision(title, description, category, locked=True, reason=reason)
    return (
        f"🔒 Decision LOCKED\n"
        f"Title: {dec['title']}\n"
        f"Category: [{dec['category']}]\n"
        f"ID: {dec['id']}\n"
        f"All future AI sessions will be required to respect this decision."
    )


@mcp.tool()
def strand_unlock_decision(decision_id: str) -> str:
    """
    🔓 Unlock a previously locked decision.
    Only do this with explicit user approval.

    Args:
        decision_id: The decision ID (e.g., dec_a1b2c3d4)
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."
    try:
        dec = decision_lock.unlock_decision(decision_id)
        return f"🔓 Decision UNLOCKED: {dec['title']}\nThis decision can now be changed by AI sessions."
    except ValueError as e:
        return f"❌ {e}"


@mcp.tool()
def strand_list_decisions(category: str = "", locked_only: bool = False) -> str:
    """
    List all project decisions.

    Args:
        category: Filter by category (empty for all). Options: stack, architecture, pattern, dependency, structure, workflow, convention, api, database, other
        locked_only: If true, only show locked decisions
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."
    decisions = decision_lock.list_decisions(
        category=category if category else None,
        locked_only=locked_only,
    )
    if not decisions:
        return "No decisions found matching the filter."

    lines = [f"Found {len(decisions)} decision(s):\n"]
    for dec in decisions:
        lock_icon = "🔒" if dec["locked"] else "🔓"
        lines.append(f"{lock_icon} **{dec['title']}** [{dec['category']}]")
        lines.append(f"   ID: {dec['id']}")
        lines.append(f"   {dec['description']}")
        if dec.get("reason"):
            lines.append(f"   Reason: {dec['reason']}")
        lines.append("")
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════
# 5. PROGRESS TRACKING
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_add_milestone(
    title: str,
    description: str = "",
    tasks: str = "",
) -> str:
    """
    Add a project milestone with optional tasks.

    Args:
        title: Milestone title (e.g., "Authentication System")
        description: What completing this milestone achieves
        tasks: Comma-separated task titles (e.g., "Setup DB,Create models,Build API,Write tests")
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."
    task_list = [t.strip() for t in tasks.split(",") if t.strip()] if tasks else []
    ms = progress_tracker.add_milestone(title, description, task_list)
    prog = progress_tracker.get_progress()

    return (
        f"✅ Milestone added: {ms['title']}\n"
        f"ID: {ms['id']}\n"
        f"Tasks: {len(ms['tasks'])}\n"
        f"Overall progress: {prog['overall_progress']:.1f}%"
    )


@mcp.tool()
def strand_add_task(
    milestone_id: str,
    title: str,
    notes: str = "",
) -> str:
    """
    Add a task to an existing milestone.

    Args:
        milestone_id: ID of the milestone (e.g., ms_a1b2c3d4)
        title: Task title
        notes: Additional context or implementation notes
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."
    try:
        task = progress_tracker.add_task(milestone_id, title, notes)
        return f"✅ Task added: {task['title']}\nID: {task['id']}"
    except ValueError as e:
        return f"❌ {e}"


@mcp.tool()
def strand_update_task(
    task_id: str,
    status: str,
    completed_by: str = "",
    notes: str = "",
) -> str:
    """
    Update a task's status. Use this to track progress as you work.

    Args:
        task_id: ID of the task (e.g., task_a1b2c3d4)
        status: not_started | in_progress | completed | blocked
        completed_by: Who did this work (claude, gemini, gpt, user, etc.)
        notes: Notes about the work done or why it's blocked
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."
    try:
        task = progress_tracker.update_task(
            task_id,
            status,
            completed_by=completed_by if completed_by else None,
            notes=notes if notes else None,
        )
        prog = progress_tracker.get_progress()
        return (
            f"✅ Task updated: {task['title']} → {status}\n"
            f"Overall progress: {prog['overall_progress']:.1f}%"
        )
    except ValueError as e:
        return f"❌ {e}"


@mcp.tool()
def strand_progress() -> str:
    """
    📊 Get the full progress report with visual progress bar,
    milestone status, task details, and next recommended task.
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."
    return progress_tracker.get_progress_report()


# ═══════════════════════════════════════════════════════════════════════
# 6. DRIFT DETECTION
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_check_drift(
    action_description: str,
    action_type: str = "general",
) -> str:
    """
    🛡️ Check if a proposed action might violate locked decisions or cause drift.
    Call this BEFORE making significant changes.

    Args:
        action_description: Describe what you plan to do.
            For dependency changes: "add react" or "remove express"
        action_type: file_change | dependency | architecture | general
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."

    if action_type == "dependency":
        parts = action_description.strip().split(maxsplit=1)
        action = parts[0] if parts else "add"
        package = parts[1] if len(parts) > 1 else action_description
        result = drift_detector.check_dependency_change(action, package)
    elif action_type == "architecture":
        result = drift_detector.check_architecture_change(
            "modification", action_description
        )
    elif action_type == "file_change":
        parts = action_description.split(":", maxsplit=1)
        filepath = parts[0].strip()
        desc = parts[1].strip() if len(parts) > 1 else ""
        result = drift_detector.check_file_change(filepath, desc)
    else:
        # General check against all locked decisions
        result = drift_detector.check_file_change("general", action_description)

    # Build readable response
    lines = []
    if result.get("allowed", True):
        lines.append("✅ Action appears safe to proceed.")
    else:
        lines.append("🚫 ACTION BLOCKED — See details below.")

    if result.get("blocks"):
        lines.append("\n**BLOCKS:**")
        for block in result["blocks"]:
            lines.append(f"  🚫 {block['message']}")

    if result.get("warnings"):
        lines.append("\n**WARNINGS:**")
        for warn in result["warnings"]:
            lines.append(f"  ⚠️ {warn['message']}")

    return "\n".join(lines)


@mcp.tool()
def strand_drift_log(limit: int = 20) -> str:
    """
    View recent drift detection events and their outcomes.

    Args:
        limit: Number of recent events to show (default: 20)
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."
    return drift_detector.get_drift_summary()


# ═══════════════════════════════════════════════════════════════════════
# 7. SESSION MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_end_session(
    session_id: str,
    summary: str,
    work_done: str = "",
    files_modified: str = "",
) -> str:
    """
    End the current AI session and log what was accomplished.
    Always call this before you finish working.

    Args:
        session_id: Session ID from strand_onboard
        summary: Brief summary of the session's work
        work_done: Comma-separated list of completed work items
        files_modified: Comma-separated list of modified files
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."
    try:
        work_list = [w.strip() for w in work_done.split(",") if w.strip()] if work_done else []
        files_list = [f.strip() for f in files_modified.split(",") if f.strip()] if files_modified else []
        session = onboarding_gate.end_session(session_id, summary, work_list, files_list)
        return (
            f"✅ Session ended and logged.\n"
            f"Summary: {session['summary']}\n"
            f"Work items: {len(work_list)}\n"
            f"Files modified: {len(files_list)}\n\n"
            f"The next AI session will see this in its onboarding briefing."
        )
    except ValueError as e:
        return f"❌ {e}"


@mcp.tool()
def strand_handoff() -> str:
    """
    📋 Generate a comprehensive handoff document for the next AI session.
    Use this when you're about to hit a rate limit or finish working.
    The handoff captures the current state so the next AI can continue seamlessly.
    """
    if not store.is_initialized():
        return "❌ Strand not initialized."

    dna = dna_gen.get_dna()
    progress_report = progress_tracker.get_progress_report()
    locked = decision_lock.get_locked_constraints()
    last_session = onboarding_gate.get_last_session()

    handoff = []
    handoff.append("# 🧬 STRAND DNA — HANDOFF DOCUMENT")
    handoff.append(f"**Project:** {dna.get('project_name', 'Unknown')}")
    handoff.append(f"**Generated:** {__import__('datetime').datetime.now().isoformat()}")
    handoff.append("")

    if last_session:
        handoff.append("## 📌 Last Session Summary")
        handoff.append(f"- **Model:** {last_session.get('model', 'Unknown')}")
        handoff.append(f"- **Started:** {last_session.get('started_at', 'N/A')[:16]}")
        if last_session.get("summary"):
            handoff.append(f"- **Summary:** {last_session['summary']}")
        if last_session.get("work_done"):
            handoff.append("- **Work completed:**")
            for w in last_session["work_done"]:
                handoff.append(f"  - ✅ {w}")
        if last_session.get("files_modified"):
            handoff.append(f"- **Files touched:** {', '.join(last_session['files_modified'])}")
        handoff.append("")

    handoff.append(progress_report)
    handoff.append("")
    handoff.append(locked)
    handoff.append("")

    if dna.get("current_phase"):
        handoff.append(f"## 🏷️ Current Phase: {dna['current_phase']}")
        handoff.append("")

    if dna.get("guidelines"):
        handoff.append("## 📏 Guidelines to Follow")
        for g in dna["guidelines"]:
            handoff.append(f"- {g}")
        handoff.append("")

    if dna.get("constraints"):
        handoff.append("## 🚫 Constraints")
        for c in dna["constraints"]:
            handoff.append(f"- {c}")

    return "\n".join(handoff)


# ═══════════════════════════════════════════════════════════════════════
# 8. QUICK STATUS
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_status() -> str:
    """
    🧬 Quick project overview: name, progress %, phase, sessions, and next task.
    A fast way to check where the project stands.
    """
    if not store.is_initialized():
        return (
            "❌ Strand DNA not initialized for this project.\n"
            "Run strand_init to get started."
        )

    dna = dna_gen.get_dna()
    prog = progress_tracker.get_progress()
    locked_count = len(decision_lock.list_decisions(locked_only=True))
    total_decisions = len(decision_lock.list_decisions())

    # Find next task
    next_task_obj = progress_tracker.get_next_task()
    next_task = next_task_obj["title"] if next_task_obj else "No tasks defined"

    # Count milestones
    total_ms = len(prog["milestones"])
    completed_ms = sum(1 for ms in prog["milestones"] if ms["status"] == "completed")

    pct = prog.get("overall_progress", 0)
    filled = int(pct / 5)
    bar = "█" * filled + "░" * (20 - filled)

    return (
        f"🧬 STRAND DNA — PROJECT STATUS\n"
        f"{'━' * 50}\n"
        f"📌 Project:      {dna.get('project_name', 'Unknown')}\n"
        f"📊 Progress:     [{bar}] {pct:.1f}%\n"
        f"🏷️ Phase:        {dna.get('current_phase') or 'Not set'}\n"
        f"🎯 Milestones:   {completed_ms}/{total_ms} completed\n"
        f"🔒 Decisions:    {locked_count} locked / {total_decisions} total\n"
        f"🤖 AI Sessions:  {dna.get('ai_sessions_count', 0)}\n"
        f"✅ DNA Approved: {'Yes' if dna.get('approved_by_user') else 'No'}\n"
        f"➡️ Next Task:    {next_task}\n"
        f"{'━' * 50}"
    )


# ═══════════════════════════════════════════════════════════════════════
# MCP Resources
# ═══════════════════════════════════════════════════════════════════════


@mcp.resource("strand://project/dna")
def resource_dna() -> str:
    """The complete project DNA as JSON."""
    if not store.is_initialized():
        return json.dumps({"error": "Strand not initialized"})
    return json.dumps(dna_gen.get_dna(), indent=2)


@mcp.resource("strand://project/progress")
def resource_progress() -> str:
    """Current progress report."""
    if not store.is_initialized():
        return "Strand not initialized"
    return progress_tracker.get_progress_report()


@mcp.resource("strand://project/decisions")
def resource_decisions() -> str:
    """All project decisions as JSON."""
    if not store.is_initialized():
        return json.dumps([])
    return json.dumps(decision_lock.list_decisions(), indent=2)


@mcp.resource("strand://project/sessions")
def resource_sessions() -> str:
    """Session history as JSON."""
    if not store.is_initialized():
        return json.dumps({"sessions": []})
    return json.dumps(store.read_sessions(), indent=2)


@mcp.resource("strand://project/onboarding")
def resource_onboarding() -> str:
    """The full onboarding briefing (what a new AI session sees)."""
    if not store.is_initialized():
        return "Strand not initialized"
    return onboarding_gate.generate_onboarding()


# ═══════════════════════════════════════════════════════════════════════
# Entry Point
# ═══════════════════════════════════════════════════════════════════════


def main():
    """Run the Strand DNA MCP server via stdio transport."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
