"""
🧬 Strand DNA — MCP Server
AI Project Governance via Model Context Protocol.

Maintains project continuity across AI sessions, locks user-approved
decisions, tracks milestone progress, and detects architectural drift.
Designed so users just talk in plain English — the AI handles Strand
automatically in the background.

Usage:
    python -m strand                                  # Uses CWD
    STRAND_PROJECT_ROOT=/path python -m strand        # Specific project
"""

from datetime import datetime
import json
import os
import sys

from mcp.server.mcpserver import MCPServer

from .store import StrandStore
from .dna import DNAGenerator
from .decisions import DecisionLock
from .onboarding import OnboardingGate
from .progress import ProgressTracker
from .drift import DriftDetector


# ═══════════════════════════════════════════════════════════════════════
# Server Setup & Background AI Instructions
# ═══════════════════════════════════════════════════════════════════════

INSTRUCTIONS = """
You are connected to Strand DNA, a project governance and continuity server.
Users should NEVER have to memorize or type tool names — handle Strand invisibly
from natural English:

1. START OF SESSION: Before reading or editing code, call
   `strand_session(action="start", model_name="<your model>")` to load the
   project's DNA, locked decisions, and current progress.
2. NATURAL LANGUAGE MAPPING:
   - "Start tracking / set up this project" -> `strand_setup`
   - "Remember we chose X / don't change Y" -> `strand_decisions(action="lock", ...)`
   - "Approve the plan / lock this stack" -> `strand_dna(action="approve")`
   - "What's left / how far along are we?" -> `strand_progress(action="report")`
   - "I'm switching AIs / save my progress" -> `strand_session(action="end", ...)` or `"handoff"`
3. BEFORE ARCHITECTURE OR DEPENDENCY CHANGES: Call `strand_check_drift(...)` first.
   If it returns BLOCKED, stop and ask the user before proceeding.
4. AS YOU WORK: Update task progress with `strand_progress(action="update_task", ...)`
   and log your session with `strand_session(action="end", ...)` before finishing.
""".strip()

mcp = MCPServer(
    "strand-dna",
    instructions=INSTRUCTIONS,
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
# 1. SETUP & SCANNING
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_setup(
    project_name: str = "",
    problem_statement: str = "",
    proposed_solution: str = "",
    rescan: bool = False,
) -> str:
    """
    Initialize Strand DNA for this project or re-scan after code/dependency changes.
    Auto-detects languages, frameworks, databases, tools, and folder structure.

    Args:
        project_name: Project name (auto-detected if empty)
        problem_statement: What problem this project solves
        proposed_solution: The agreed solution approach
        rescan: Set true to re-scan an already-initialized project without resetting user notes
    """
    if rescan:
        if not store.is_initialized():
            return "❌ Strand is not initialized yet. Call strand_setup with rescan=False first."
        dna = dna_gen.rescan()
        return (
            f"✅ Project re-scanned.\n\n"
            f"Languages: {', '.join(dna['tech_stack']['languages']) or 'none detected'}\n"
            f"Frameworks: {', '.join(dna['tech_stack']['frameworks']) or 'none detected'}\n"
            f"Databases: {', '.join(dna['tech_stack']['databases']) or 'none detected'}\n"
            f"Tools: {', '.join(dna['tech_stack']['tools']) or 'none detected'}"
        )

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
                "Review the detected stack with strand_dna(action='get')",
                "Approve the baseline with strand_dna(action='approve')",
                "Lock key choices with strand_decisions(action='lock', ...)",
                "Add milestones with strand_progress(action='add_milestone', ...)",
            ],
        },
        indent=2,
    )


# ═══════════════════════════════════════════════════════════════════════
# 2. SESSION LIFECYCLE (Start/Onboard, End, Handoff, Quick Status)
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_session(
    action: str = "start",
    model_name: str = "unknown",
    session_id: str = "",
    summary: str = "",
    work_done: str = "",
    files_modified: str = "",
) -> str:
    """
    Manage AI work sessions and continuity between models.

    Args:
        action:
            - "start": Call FIRST in every session to read DNA, locked decisions, and progress.
            - "end": Log what you accomplished before finishing or switching models.
            - "handoff": Generate a full handoff summary for the next AI.
            - "status": Quick one-glance project status (progress %, phase, next task).
        model_name: For "start" — which AI is working (claude, gemini, gpt, etc.)
        session_id: For "end" — the session ID returned by action="start"
        summary: For "end" — brief summary of what was accomplished
        work_done: For "end" — comma-separated list of completed items
        files_modified: For "end" — comma-separated list of modified files
    """
    if not store.is_initialized():
        return (
            "❌ Strand DNA is not initialized for this project.\n"
            "Call strand_setup first to initialize it."
        )

    if action == "start":
        session = onboarding_gate.start_session(model_name)
        briefing = onboarding_gate.generate_onboarding()
        return f"📋 Session ID: {session['id']}\n\n{briefing}"

    if action == "status":
        dna = dna_gen.get_dna()
        prog = progress_tracker.get_progress()
        locked_count = len(decision_lock.list_decisions(locked_only=True))
        total_decisions = len(decision_lock.list_decisions())
        next_task_obj = progress_tracker.get_next_task()
        next_task = next_task_obj["title"] if next_task_obj else "No tasks defined"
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

    if action == "end":
        if not session_id:
            last = onboarding_gate.get_last_session()
            if not last:
                return "❌ No active session found. Provide session_id from strand_session(action='start')."
            session_id = last["id"]
        try:
            work_list = [w.strip() for w in work_done.split(",") if w.strip()] if work_done else []
            files_list = [f.strip() for f in files_modified.split(",") if f.strip()] if files_modified else []
            session = onboarding_gate.end_session(session_id, summary, work_list, files_list)
            return (
                f"✅ Session ended and logged.\n"
                f"Summary: {session['summary']}\n"
                f"Work items: {len(work_list)}\n"
                f"Files modified: {len(files_list)}\n\n"
                f"The next AI session will see this automatically."
            )
        except ValueError as e:
            return f"❌ {e}"

    if action == "handoff":
        dna = dna_gen.get_dna()
        progress_report = progress_tracker.get_progress_report()
        locked = decision_lock.get_locked_constraints()
        last_session = onboarding_gate.get_last_session()

        handoff = [
            "# 🧬 STRAND DNA — HANDOFF DOCUMENT",
            f"**Project:** {dna.get('project_name', 'Unknown')}",
            f"**Generated:** {datetime.now().isoformat()}",
            "",
        ]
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

        handoff.extend([progress_report, "", locked, ""])
        if dna.get("current_phase"):
            handoff.extend([f"## 🏷️ Current Phase: {dna['current_phase']}", ""])
        if dna.get("guidelines"):
            handoff.append("## 📏 Guidelines to Follow")
            handoff.extend([f"- {g}" for g in dna["guidelines"]])
            handoff.append("")
        if dna.get("constraints"):
            handoff.append("## 🚫 Constraints")
            handoff.extend([f"- {c}" for c in dna["constraints"]])

        return "\n".join(handoff)

    return "❌ Unknown action. Use: start | end | handoff | status"


# ═══════════════════════════════════════════════════════════════════════
# 3. PROJECT DNA, GUIDELINES & CONSTRAINTS
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_dna(
    action: str = "get",
    section: str = "",
    value: str = "",
) -> str:
    """
    Read, approve, or update the Project DNA, guidelines, and constraints.

    Args:
        action:
            - "get": Return the full project DNA JSON.
            - "approve": Mark the current DNA as approved by the user.
            - "update": Update a DNA field (set section & value).
              Sections: problem_statement, proposed_solution, architecture.pattern,
              architecture.description, current_phase, working_environment.os
            - "add_guideline": Add a coding/workflow guideline (pass text in value).
            - "add_constraint": Add a hard constraint no AI may violate (pass text in value).
        section: Dot-notation field path when action="update"
        value: Text or JSON string for update / add_guideline / add_constraint
    """
    if not store.is_initialized():
        return "❌ Strand not initialized. Call strand_setup first."

    if action == "get":
        return json.dumps(dna_gen.get_dna(), indent=2)

    if action == "approve":
        dna = dna_gen.approve_dna()
        return (
            f"✅ Project DNA APPROVED at {dna.get('approved_at')}.\n"
            f"The tech stack, architecture, and approach are now the official baseline."
        )

    if action == "update":
        if not section:
            return "❌ Provide 'section' and 'value' to update."
        parts = section.split(".")
        updates = {}
        current = updates
        for i, part in enumerate(parts):
            if i == len(parts) - 1:
                try:
                    current[part] = json.loads(value)
                except (json.JSONDecodeError, TypeError):
                    current[part] = value
            else:
                current[part] = {}
                current = current[part]
        dna_gen.update_dna(updates)
        return f"✅ DNA section '{section}' updated successfully."

    if action == "add_guideline":
        if not value:
            return "❌ Provide the guideline text in 'value'."
        dna_gen.add_guideline(value)
        return f"✅ Guideline added: {value}"

    if action == "add_constraint":
        if not value:
            return "❌ Provide the constraint text in 'value'."
        dna_gen.add_constraint(value)
        return f"🚫 Constraint added: {value}"

    return "❌ Unknown action. Use: get | approve | update | add_guideline | add_constraint"


# ═══════════════════════════════════════════════════════════════════════
# 4. DECISION LOCKING
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_decisions(
    action: str = "list",
    title: str = "",
    description: str = "",
    category: str = "other",
    reason: str = "",
    decision_id: str = "",
    locked_only: bool = False,
) -> str:
    """
    Lock, unlock, or list user-approved project decisions to prevent AI drift.

    Args:
        action:
            - "list": List decisions (filter with category / locked_only).
            - "lock": Lock a new decision (requires title & description).
            - "unlock": Unlock a decision by decision_id (only with user approval).
        title: Short title for action="lock" (e.g. "Use PostgreSQL")
        description: What was decided and what must not be changed
        category: stack | architecture | pattern | dependency | structure | workflow | convention | api | database | other
        reason: Why this decision was made
        decision_id: Decision ID for action="unlock" (e.g. dec_a1b2c3d4)
        locked_only: For action="list", show only locked decisions
    """
    if not store.is_initialized():
        return "❌ Strand not initialized. Call strand_setup first."

    if action == "lock":
        if not title or not description:
            return "❌ Both 'title' and 'description' are required to lock a decision."
        dec = decision_lock.add_decision(title, description, category, locked=True, reason=reason)
        return (
            f"🔒 Decision LOCKED\n"
            f"Title: {dec['title']}\n"
            f"Category: [{dec['category']}]\n"
            f"ID: {dec['id']}\n"
            f"All future AI sessions must respect this decision."
        )

    if action == "unlock":
        if not decision_id:
            return "❌ Provide 'decision_id' to unlock."
        try:
            dec = decision_lock.unlock_decision(decision_id)
            return f"🔓 Decision UNLOCKED: {dec['title']}"
        except ValueError as e:
            return f"❌ {e}"

    if action == "list":
        decisions = decision_lock.list_decisions(
            category=category if category and category != "other" else None,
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

    return "❌ Unknown action. Use: list | lock | unlock"


# ═══════════════════════════════════════════════════════════════════════
# 5. PROGRESS TRACKING
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_progress(
    action: str = "report",
    title: str = "",
    description: str = "",
    tasks: str = "",
    milestone_id: str = "",
    task_id: str = "",
    status: str = "",
    completed_by: str = "",
    notes: str = "",
) -> str:
    """
    Track project milestones, tasks, and % completion across AI sessions.

    Args:
        action:
            - "report": Show progress %, milestones, tasks, and the next task.
            - "add_milestone": Create a milestone (title, description, comma-separated tasks).
            - "add_task": Add a task to an existing milestone_id (title, notes).
            - "update_task": Update a task_id status (not_started | in_progress | completed | blocked).
        title: Milestone or task title
        description: Milestone description
        tasks: Comma-separated task titles when adding a milestone
        milestone_id: Milestone ID when adding a task
        task_id: Task ID when updating a task
        status: New status for update_task
        completed_by: Which AI/user completed the task (claude, gemini, gpt, user)
        notes: Additional notes
    """
    if not store.is_initialized():
        return "❌ Strand not initialized. Call strand_setup first."

    if action == "report":
        return progress_tracker.get_progress_report()

    if action == "add_milestone":
        if not title:
            return "❌ Provide 'title' for the milestone."
        task_list = [t.strip() for t in tasks.split(",") if t.strip()] if tasks else []
        ms = progress_tracker.add_milestone(title, description, task_list)
        prog = progress_tracker.get_progress()
        return (
            f"✅ Milestone added: {ms['title']}\n"
            f"ID: {ms['id']}\n"
            f"Tasks: {len(ms['tasks'])}\n"
            f"Overall progress: {prog['overall_progress']:.1f}%"
        )

    if action == "add_task":
        if not milestone_id or not title:
            return "❌ Provide both 'milestone_id' and 'title'."
        try:
            task = progress_tracker.add_task(milestone_id, title, notes)
            return f"✅ Task added: {task['title']}\nID: {task['id']}"
        except ValueError as e:
            return f"❌ {e}"

    if action == "update_task":
        if not task_id or not status:
            return "❌ Provide both 'task_id' and 'status'."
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

    return "❌ Unknown action. Use: report | add_milestone | add_task | update_task"


# ═══════════════════════════════════════════════════════════════════════
# 6. DRIFT DETECTION
# ═══════════════════════════════════════════════════════════════════════


@mcp.tool()
def strand_check_drift(
    action_description: str,
    action_type: str = "general",
) -> str:
    """
    Check if a planned change violates locked decisions, stack choices, or architecture.
    Call this BEFORE adding dependencies, modifying key files, or changing architecture.

    Args:
        action_description: What you plan to do (e.g. "add vue" or "switch REST to GraphQL")
        action_type: file_change | dependency | architecture | general
    """
    if not store.is_initialized():
        return "❌ Strand not initialized. Call strand_setup first."

    if action_type == "dependency":
        parts = action_description.strip().split(maxsplit=1)
        act = parts[0] if parts else "add"
        package = parts[1] if len(parts) > 1 else action_description
        result = drift_detector.check_dependency_change(act, package)
    elif action_type == "architecture":
        result = drift_detector.check_architecture_change("modification", action_description)
    elif action_type == "file_change":
        parts = action_description.split(":", maxsplit=1)
        filepath = parts[0].strip()
        desc = parts[1].strip() if len(parts) > 1 else ""
        result = drift_detector.check_file_change(filepath, desc)
    else:
        result = drift_detector.check_file_change("general", action_description)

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
    View recent drift detection events and blocks.

    Args:
        limit: Number of recent events to show (default: 20)
    """
    if not store.is_initialized():
        return "❌ Strand not initialized. Call strand_setup first."
    return drift_detector.get_drift_summary()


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
