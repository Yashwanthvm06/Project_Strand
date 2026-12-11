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
        Generate a concise, token-light onboarding briefing for a new AI session.
        """
        dna = self.store.read_dna()
        locked_decisions = self.decisions.get_locked_constraints()
        progress_report = self.progress.get_progress_report(compact=True)
        sessions = self.store.read_sessions()

        briefing = [
            "# 🧬 STRAND ONBOARDING — READ BEFORE ACTING",
            "Continue this existing project. Do NOT reinvent built work or change locked stack/architecture without explicit user approval.",
            "",
            "## 📌 IDENTITY",
            f"- **Project:** {dna.get('project_name', 'Unknown')} | **Approved:** {'Yes' if dna.get('approved_by_user') else 'No'} | **Sessions:** {dna.get('ai_sessions_count', 0)}",
        ]
        if dna.get("current_phase"):
            briefing.append(f"- **Phase:** {dna['current_phase']}")
        briefing.append("")

        if dna.get("problem_statement"):
            briefing.append(f"## 🎯 PROBLEM\n{dna['problem_statement']}\n")

        if dna.get("proposed_solution"):
            briefing.append(f"## 💡 APPROVED SOLUTION\n{dna['proposed_solution']}\n")

        stack = dna.get("tech_stack", {})
        stack_parts = []
        for label, key in [
            ("Languages", "languages"),
            ("Frameworks", "frameworks"),
            ("Databases", "databases"),
            ("Tools", "tools"),
        ]:
            if stack.get(key):
                stack_parts.append(f"- **{label}:** {', '.join(stack[key])}")
        if stack_parts:
            briefing.append("## 🛠️ TECH STACK (DO NOT CHANGE)")
            briefing.extend(stack_parts)
            briefing.append("")

        arch = dna.get("architecture", {})
        if arch.get("pattern") or arch.get("description"):
            briefing.append("## 🏗️ ARCHITECTURE")
            if arch.get("pattern"):
                briefing.append(f"- **Pattern:** {arch['pattern']}")
            if arch.get("description"):
                briefing.append(arch["description"])
            briefing.append("")

        briefing.append(locked_decisions)
        briefing.append("")
        briefing.append(progress_report)
        briefing.append("")

        if dna.get("guidelines"):
            briefing.append("## 📏 GUIDELINES")
            briefing.extend([f"- {g}" for g in dna["guidelines"]])
            briefing.append("")

        if dna.get("constraints"):
            briefing.append("## 🚫 CONSTRAINTS")
            briefing.extend([f"- {c}" for c in dna["constraints"]])
            briefing.append("")

        if sessions.get("sessions"):
            briefing.append("## 📜 RECENT SESSIONS")
            for s in sessions["sessions"][-2:]:
                model = s.get("model", "Unknown")
                started = s.get("started_at", "")[:16]
                summary = s.get("summary") or "In progress"
                briefing.append(f"- **[{model}]** {started}: {summary}")
                if s.get("files_modified"):
                    briefing.append(f"  Files: {', '.join(s['files_modified'][:8])}")
            briefing.append("")

        briefing.append(
            "---\n**RULES:** Continue from next task | Respect locked decisions | "
            "`strand_check_drift` before arch/dep changes | "
            "`strand_progress(action='update_task')` as you work | "
            "`strand_session(action='end')` when done."
        )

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
