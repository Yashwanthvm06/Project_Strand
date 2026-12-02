"""
🧬 Strand DNA — Mandatory Onboarding Gate
Forces every new AI session to fully understand the project context
before it's allowed to make any changes. No shortcuts.
"""

import uuid
from datetime import datetime
from typing import Optional

from .store import StrandStore
from .decisions import DecisionLock
from .progress import ProgressTracker


class OnboardingGate:
    """
    Generates mandatory onboarding briefings and manages AI sessions.
    When a new AI connects, it MUST call strand_onboard first.
    """

    def __init__(self, store: StrandStore):
        self.store = store
        self.decisions = DecisionLock(store)
        self.progress = ProgressTracker(store)

    def generate_onboarding(self) -> str:
        """
        Generate the full onboarding briefing for a new AI session.
        This is the most critical output of Strand — it's what prevents
        context drift between different AI models.
        """
        dna = self.store.read_dna()
        locked_decisions = self.decisions.get_locked_constraints()
        progress_report = self.progress.get_progress_report()
        sessions = self.store.read_sessions()

        briefing = []

        # ── Header ───────────────────────────────────────────────────
        briefing.append("=" * 70)
        briefing.append("🧬 STRAND DNA — MANDATORY PROJECT ONBOARDING")
        briefing.append("=" * 70)
        briefing.append("")
        briefing.append("╔══════════════════════════════════════════════════════════════════╗")
        briefing.append("║  ⚠️  READ THIS ENTIRELY BEFORE DOING ANY WORK                   ║")
        briefing.append("║  You are CONTINUING work on an existing project.                ║")
        briefing.append("║  Do NOT start fresh. Do NOT reinvent what's already built.      ║")
        briefing.append("║  Do NOT change the architecture, stack, or approach unless      ║")
        briefing.append("║  the user EXPLICITLY asks you to.                               ║")
        briefing.append("╚══════════════════════════════════════════════════════════════════╝")
        briefing.append("")

        # ── Project Identity ─────────────────────────────────────────
        briefing.append("## 📌 PROJECT IDENTITY")
        briefing.append(f"- **Name:** {dna.get('project_name', 'Unknown')}")
        briefing.append(f"- **Created:** {dna.get('created_at', 'Unknown')}")
        briefing.append(f"- **Last Updated:** {dna.get('last_updated', 'Unknown')}")
        briefing.append(f"- **AI Sessions So Far:** {dna.get('ai_sessions_count', 0)}")
        briefing.append(f"- **DNA Approved by User:** {'✅ Yes' if dna.get('approved_by_user') else '❌ Not yet'}")
        if dna.get("current_phase"):
            briefing.append(f"- **Current Phase:** {dna['current_phase']}")
        briefing.append("")

        # ── Problem & Solution ───────────────────────────────────────
        if dna.get("problem_statement"):
            briefing.append("## 🎯 PROBLEM STATEMENT")
            briefing.append(dna["problem_statement"])
            briefing.append("")

        if dna.get("proposed_solution"):
            briefing.append("## 💡 APPROVED SOLUTION APPROACH")
            briefing.append(dna["proposed_solution"])
            briefing.append("")
            briefing.append("> ⚠️ Follow this approach. Do NOT propose a different solution")
            briefing.append("> unless the user explicitly asks for alternatives.")
            briefing.append("")

        # ── Tech Stack ───────────────────────────────────────────────
        stack = dna.get("tech_stack", {})
        briefing.append("## 🛠️ TECH STACK — DO NOT CHANGE")
        if stack.get("languages"):
            briefing.append(f"- **Languages:** {', '.join(stack['languages'])}")
        if stack.get("frameworks"):
            briefing.append(f"- **Frameworks:** {', '.join(stack['frameworks'])}")
        if stack.get("databases"):
            briefing.append(f"- **Databases:** {', '.join(stack['databases'])}")
        if stack.get("tools"):
            briefing.append(f"- **Tools:** {', '.join(stack['tools'])}")
        if stack.get("package_managers"):
            briefing.append(f"- **Package Managers:** {', '.join(stack['package_managers'])}")
        briefing.append("")
        briefing.append("> 🚫 Do NOT add new frameworks, switch databases, or introduce")
        briefing.append("> alternative tools without explicit user permission.")
        briefing.append("")

        # ── Architecture ─────────────────────────────────────────────
        arch = dna.get("architecture", {})
        if arch.get("pattern") or arch.get("description"):
            briefing.append("## 🏗️ ARCHITECTURE — DO NOT RESTRUCTURE")
            if arch.get("pattern"):
                briefing.append(f"- **Pattern:** {arch['pattern']}")
            if arch.get("description"):
                briefing.append(arch["description"])
            briefing.append("")

        # ── Locked Decisions ─────────────────────────────────────────
        briefing.append(locked_decisions)
        briefing.append("")

        # ── Progress ─────────────────────────────────────────────────
        briefing.append(progress_report)
        briefing.append("")

        # ── Guidelines ───────────────────────────────────────────────
        if dna.get("guidelines"):
            briefing.append("## 📏 PROJECT GUIDELINES — FOLLOW THESE")
            for g in dna["guidelines"]:
                briefing.append(f"- {g}")
            briefing.append("")

        # ── Constraints ──────────────────────────────────────────────
        if dna.get("constraints"):
            briefing.append("## 🚫 CONSTRAINTS — DO NOT VIOLATE")
            for c in dna["constraints"]:
                briefing.append(f"- {c}")
            briefing.append("")

        # ── Previous Sessions ────────────────────────────────────────
        if sessions.get("sessions"):
            briefing.append("## 📜 PREVIOUS AI SESSIONS (most recent last)")
            for s in sessions["sessions"][-5:]:
                model = s.get("model", "Unknown")
                started = s.get("started_at", "")[:16]  # Truncate to minutes
                summary = s.get("summary", "No summary recorded")
                briefing.append(f"- **[{model}]** {started}")
                briefing.append(f"  {summary}")
                if s.get("work_done"):
                    for w in s["work_done"][:5]:
                        briefing.append(f"  - ✅ {w}")
                if s.get("files_modified"):
                    briefing.append(f"  Files touched: {', '.join(s['files_modified'][:10])}")
            briefing.append("")

        # ── Footer ───────────────────────────────────────────────────
        briefing.append("=" * 70)
        briefing.append("🚦 ONBOARDING COMPLETE — You may now proceed.")
        briefing.append("")
        briefing.append("RULES OF ENGAGEMENT:")
        briefing.append("1. Continue from where the last session left off")
        briefing.append("2. Respect ALL locked decisions")
        briefing.append("3. Follow the approved solution approach")
        briefing.append("4. Use strand_progress(action='update_task') to mark progress as you work")
        briefing.append("5. Use strand_session(action='end') before you finish to log your work")
        briefing.append("6. Use strand_check_drift before making architectural changes")
        briefing.append("=" * 70)

        return "\n".join(briefing)

    # ── Session Management ───────────────────────────────────────────

    def start_session(self, model_name: str = "unknown") -> dict:
        """
        Register a new AI session. Called automatically by strand_onboard.

        Args:
            model_name: Which AI model is working (claude, gemini, gpt, etc.)
        """
        # Increment session count in DNA
        dna = self.store.read_dna()
        dna["ai_sessions_count"] = dna.get("ai_sessions_count", 0) + 1
        self.store.write_dna(dna)

        # Create session record
        sessions = self.store.read_sessions()
        session = {
            "id": f"sess_{uuid.uuid4().hex[:8]}",
            "model": model_name,
            "started_at": datetime.now().isoformat(),
            "ended_at": None,
            "summary": "",
            "work_done": [],
            "decisions_made": [],
            "files_modified": [],
        }
        sessions["sessions"].append(session)
        self.store.write_sessions(sessions)

        return session

    def end_session(
        self,
        session_id: str,
        summary: str,
        work_done: Optional[list] = None,
        files_modified: Optional[list] = None,
    ) -> dict:
        """
        End a session and log what was accomplished.

        Args:
            session_id: The session ID from start_session
            summary: Brief summary of work done
            work_done: List of completed work items
            files_modified: List of files that were changed
        """
        sessions = self.store.read_sessions()
        for s in sessions["sessions"]:
            if s["id"] == session_id:
                s["ended_at"] = datetime.now().isoformat()
                s["summary"] = summary
                s["work_done"] = work_done or []
                s["files_modified"] = files_modified or []
                self.store.write_sessions(sessions)
                return s
        raise ValueError(f"Session not found: {session_id}")

    def get_last_session(self) -> Optional[dict]:
        """Get the most recent session record."""
        sessions = self.store.read_sessions()
        if sessions.get("sessions"):
            return sessions["sessions"][-1]
        return None

    def get_session_history(self, limit: int = 10) -> list:
        """Get recent session history."""
        sessions = self.store.read_sessions()
        return sessions.get("sessions", [])[-limit:]
