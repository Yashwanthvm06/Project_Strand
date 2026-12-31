"""
🧬 Strand DNA — Mandatory Onboarding Gate
Forces every new AI session to fully understand the project context
before it's allowed to make any changes. No shortcuts.
"""

from pathlib import Path
import json
import uuid
from datetime import datetime
from typing import Optional

from .ports import StrandStorePort
from .decisions import DecisionLock
from .progress import ProgressTracker


class OnboardingGate:
    """
    Generates mandatory onboarding briefings and manages AI sessions.
    When a new AI connects, it MUST call strand_session(action='start') first.
    """

    __slots__ = ("store", "decisions", "progress")
    MAX_SESSIONS = 50

    def __init__(self, store: StrandStorePort):
        self.store = store
        self.decisions = DecisionLock(store)
        self.progress = ProgressTracker(store)

    def generate_onboarding(self) -> str:
        """
        Generate an ultra-compact, semantically compressed ("AI-Zip")
        onboarding briefing for a new AI session.
        """
        dna = self.store.read_dna()
        locked_decisions = self.decisions.get_locked_constraints(compact=True)
        prog = self.progress.get_progress()
        next_task = self.progress.get_next_task()
        sessions = self.store.read_sessions()

        # Header + identity on 2 dense lines
        phase = dna.get("current_phase") or "active"
        approved = "Yes" if dna.get("approved_by_user") else "No"
        briefing = [
            "STRAND ONBOARDING | Continue existing project; do NOT alter locked stack/arch without user approval.",
            f"PROJECT: {dna.get('project_name', 'Unknown')} | Approved: {approved} | Phase: {phase} | Sessions: {dna.get('ai_sessions_count', 0)}",
        ]

        if dna.get("problem_statement"):
            briefing.append(f"PROBLEM: {dna['problem_statement']}")
        if dna.get("proposed_solution"):
            briefing.append(f"SOLUTION: {dna['proposed_solution']}")

        # Tech stack on 1 dense line
        stack = dna.get("tech_stack", {})
        stack_parts = []
        for label, key in [
            ("Lang", "languages"),
            ("FW", "frameworks"),
            ("DB", "databases"),
            ("Tools", "tools"),
        ]:
            if stack.get(key):
                stack_parts.append(f"{label}={','.join(stack[key])}")
        if stack_parts:
            briefing.append(f"STACK[LOCKED]: {' | '.join(stack_parts)}")

        arch = dna.get("architecture", {})
        if arch.get("pattern") or arch.get("description"):
            arch_str = " - ".join(x for x in [arch.get("pattern"), arch.get("description")] if x)
            briefing.append(f"ARCH: {arch_str}")

        briefing.append(locked_decisions)

        # Progress on 1-2 dense lines
        pct = prog.get("overall_progress", 0)
        ms_summary = []
        for i, ms in enumerate(prog.get("milestones", []), 1):
            done = sum(1 for t in ms["tasks"] if t["status"] == "completed")
            total = len(ms["tasks"])
            icon = "✅" if ms["status"] == "completed" else ("🔶" if ms["status"] == "in_progress" else "⬜")
            ms_summary.append(f"{icon}M{i}:{ms['title']}({done}/{total})")
        ms_line = " | ".join(ms_summary) if ms_summary else "none"
        next_line = (
            f'"{next_task["title"]}" (id:{next_task["id"]})'
            if next_task
            else "none"
        )
        briefing.append(f"PROGRESS: {pct:.1f}% [{ms_line}] | NEXT: {next_line}")

        if dna.get("guidelines"):
            briefing.append(f"GUIDELINES: {'; '.join(dna['guidelines'])}")
        if dna.get("constraints"):
            briefing.append(f"CONSTRAINTS: {'; '.join(dna['constraints'])}")
        if dna.get("frozen_paths"):
            briefing.append(f"FROZEN[DO NOT EDIT]: {', '.join(dna['frozen_paths'])}")
        if dna.get("locked_spans"):
            spans = [f"{s['path']}:{s['symbol']}" for s in dna["locked_spans"]]
            briefing.append(f"LOCKED_SPANS: {', '.join(spans)}")

        # Load optional Global User DNA (~/.strand/global_dna.json)
        global_path = Path.home() / ".strand" / "global_dna.json"
        if global_path.exists():
            try:
                with open(global_path, "r", encoding="utf-8") as gf:
                    g_rules = json.load(gf).get("rules", [])
                if g_rules:
                    briefing.append(f"GLOBAL: {'; '.join(g_rules)}")
            except (IOError, json.JSONDecodeError):
                pass

        # Show the most recent completed/summarized PREVIOUS session (skip crashed/un-ended ones)
        sess_list = sessions.get("sessions", [])
        completed_sessions = [
            s for s in sess_list
            if s.get("ended_at") is not None or bool(s.get("summary"))
        ]
        if completed_sessions:
            last = completed_sessions[-1]
            model = last.get("model", "Unknown")
            started = last.get("started_at", "")[:16]
            summary = last.get("summary") or "In progress"
            files = f" [files: {', '.join(last['files_modified'][:6])}]" if last.get("files_modified") else ""
            briefing.append(f"LAST: [{model} {started}] {summary}{files}")

        briefing.append(
            "RULES: Work from NEXT | Respect LOCKS | `strand_check_drift` before arch/dep/git edits | "
            "`strand_progress(action='update_task')` & `strand_session(action='end')` when done."
        )

        return "\n".join(briefing)

    # ── Session Management ───────────────────────────────────────────

    def start_session(self, model_name: str = "unknown") -> dict:
        """
        Register a new AI session. Called automatically by strand_onboard.

        Args:
            model_name: Which AI model is working (claude, gemini, gpt, etc.)
        """
        # Increment session count atomically
        self.store.update_dna(
            lambda dna: dna.__setitem__("ai_sessions_count", dna.get("ai_sessions_count", 0) + 1)
        )

        # Create session record atomically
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

        def _mut(data: dict) -> dict:
            data["sessions"].append(session)
            if len(data["sessions"]) > self.MAX_SESSIONS:
                data["sessions"] = data["sessions"][-self.MAX_SESSIONS:]
            return session

        return self.store.update_sessions(_mut)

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
        def _mut(data: dict) -> dict:
            for s in data["sessions"]:
                if s["id"] == session_id:
                    s["ended_at"] = datetime.now().isoformat()
                    s["summary"] = summary
                    s["work_done"] = work_done or []
                    s["files_modified"] = files_modified or []
                    return s
            raise ValueError(f"Session not found: {session_id}")

        return self.store.update_sessions(_mut)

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
