"""
🧬 Strand DNA — Progress Tracker
Tracks milestones and task completion with percentage-based progress.
Provides clear visibility into what's done, what's next, and who did what.
"""

import uuid
from datetime import datetime
from typing import List, Optional

from .ports import StrandStorePort


class ProgressTracker:
    """Tracks project milestones, tasks, and overall completion percentage."""

    __slots__ = ("store",)

    TASK_STATUSES = ["not_started", "in_progress", "completed", "blocked"]
    MILESTONE_STATUSES = ["not_started", "in_progress", "completed"]

    def __init__(self, store: StrandStorePort):
        self.store = store

    # ── Milestones ───────────────────────────────────────────────────

    def add_milestone(
        self,
        title: str,
        description: str = "",
        tasks: Optional[List[str]] = None,
    ) -> dict:
        """
        Add a new milestone with optional task list.

        Args:
            title: Milestone title
            description: What this milestone achieves
            tasks: List of task titles to create under this milestone
        """
        data = self.store.read_progress()
        milestone = {
            "id": f"ms_{uuid.uuid4().hex[:8]}",
            "title": title,
            "description": description,
            "status": "not_started",
            "order": len(data["milestones"]) + 1,
            "created_at": datetime.now().isoformat(),
            "completed_at": None,
            "tasks": [],
        }

        if tasks:
            for i, task_title in enumerate(tasks, 1):
                milestone["tasks"].append({
                    "id": f"task_{uuid.uuid4().hex[:8]}",
                    "title": task_title,
                    "status": "not_started",
                    "order": i,
                    "completed_by": None,
                    "completed_at": None,
                    "started_at": None,
                    "notes": "",
                })

        data["milestones"].append(milestone)
        self._recalculate_progress(data)
        self.store.write_progress(data)
        return milestone

    def update_milestone(
        self,
        milestone_id: str,
        title: Optional[str] = None,
        description: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Update a milestone's fields."""
        data = self.store.read_progress()
        for ms in data["milestones"]:
            if ms["id"] == milestone_id:
                if title is not None:
                    ms["title"] = title
                if description is not None:
                    ms["description"] = description
                if status is not None:
                    if status not in self.MILESTONE_STATUSES:
                        raise ValueError(f"Invalid status. Use: {self.MILESTONE_STATUSES}")
                    ms["status"] = status
                    if status == "completed":
                        ms["completed_at"] = datetime.now().isoformat()
                self._recalculate_progress(data)
                self.store.write_progress(data)
                return ms
        raise ValueError(f"Milestone not found: {milestone_id}")

    def remove_milestone(self, milestone_id: str) -> dict:
        """Remove a milestone and all its tasks."""
        data = self.store.read_progress()
        original_len = len(data["milestones"])
        data["milestones"] = [
            ms for ms in data["milestones"] if ms["id"] != milestone_id
        ]
        if len(data["milestones"]) == original_len:
            raise ValueError(f"Milestone not found: {milestone_id}")
        self._recalculate_progress(data)
        self.store.write_progress(data)
        return {"removed": milestone_id}

    # ── Tasks ────────────────────────────────────────────────────────

    def add_task(
        self,
        milestone_id: str,
        title: str,
        notes: str = "",
        depends_on: Optional[List[str]] = None,
    ) -> dict:
        """Add a task to an existing milestone with optional prerequisite task IDs."""
        data = self.store.read_progress()
        for ms in data["milestones"]:
            if ms["id"] == milestone_id:
                task = {
                    "id": f"task_{uuid.uuid4().hex[:8]}",
                    "title": title,
                    "status": "not_started",
                    "order": len(ms["tasks"]) + 1,
                    "depends_on": depends_on or [],
                    "completed_by": None,
                    "completed_at": None,
                    "started_at": None,
                    "notes": notes,
                }
                ms["tasks"].append(task)
                self._recalculate_progress(data)
                self.store.write_progress(data)
                return task
        raise ValueError(f"Milestone not found: {milestone_id}")

    def update_task(
        self,
        task_id: str,
        status: str,
        completed_by: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """
        Update a task's status and metadata.

        Args:
            task_id: The task ID
            status: not_started | in_progress | completed | blocked
            completed_by: Which AI/user did this (claude, gemini, gpt, user, etc.)
            notes: Additional notes about the work
        """
        if status not in self.TASK_STATUSES:
            raise ValueError(f"Invalid status '{status}'. Use: {self.TASK_STATUSES}")

        data = self.store.read_progress()
        for ms in data["milestones"]:
            for task in ms["tasks"]:
                if task["id"] == task_id:
                    task["status"] = status
                    if completed_by:
                        task["completed_by"] = completed_by
                    if notes is not None:
                        task["notes"] = notes
                    if status == "in_progress" and not task.get("started_at"):
                        task["started_at"] = datetime.now().isoformat()
                    if status == "completed":
                        task["completed_at"] = datetime.now().isoformat()

                    # Auto-update parent milestone status
                    self._update_milestone_status(ms)
                    self._recalculate_progress(data)
                    self.store.write_progress(data)
                    return task
        raise ValueError(f"Task not found: {task_id}")

    def remove_task(self, task_id: str) -> dict:
        """Remove a task from its milestone."""
        data = self.store.read_progress()
        for ms in data["milestones"]:
            original_len = len(ms["tasks"])
            ms["tasks"] = [t for t in ms["tasks"] if t["id"] != task_id]
            if len(ms["tasks"]) < original_len:
                self._update_milestone_status(ms)
                self._recalculate_progress(data)
                self.store.write_progress(data)
                return {"removed": task_id}
        raise ValueError(f"Task not found: {task_id}")

    # ── Queries ──────────────────────────────────────────────────────

    def get_progress(self) -> dict:
        """Get the full progress data structure."""
        return self.store.read_progress()

    def get_next_task(self) -> Optional[dict]:
        """Find the next task to work on (first not_started or in_progress)."""
        data = self.store.read_progress()
        return self._find_next_task(data)

    def get_progress_report(self, compact: bool = False) -> str:
        """
        Generate a human-readable progress report with visual indicators.

        Args:
            compact: When True, collapse completed milestones into a single line
                     to keep onboarding token-light on large projects.
        """
        data = self.store.read_progress()
        pct = data.get("overall_progress", 0)

        lines = [f"## 📊 PROGRESS: {pct:.1f}%"]

        if not data["milestones"]:
            lines.append("_No milestones defined yet._")
            return "\n".join(lines)

        if not compact:
            filled = int(pct / 5)
            bar = "█" * filled + "░" * (20 - filled)
            lines.append(f"`[{bar}]` {pct:.1f}%")
            lines.append("")

        for i, ms in enumerate(data["milestones"], 1):
            status_icon = {
                "not_started": "⬜",
                "in_progress": "🔶",
                "completed": "✅",
            }.get(ms["status"], "⬜")

            if compact and ms["status"] == "completed":
                total = len(ms["tasks"])
                lines.append(f"- {status_icon} **M{i}: {ms['title']}** ({total}/{total} done)")
                continue

            lines.append(f"### {status_icon} Milestone {i}: {ms['title']}")
            if ms.get("description") and not compact:
                lines.append(f"_{ms['description']}_")

            if ms["tasks"]:
                completed = sum(1 for t in ms["tasks"] if t["status"] == "completed")
                total = len(ms["tasks"])
                ms_pct = (completed / total * 100) if total > 0 else 0
                lines.append(f"Tasks: {completed}/{total} ({ms_pct:.0f}%)")

                for task in ms["tasks"]:
                    task_icon = {
                        "not_started": "⬜",
                        "in_progress": "🔶",
                        "completed": "✅",
                        "blocked": "🚫",
                    }.get(task["status"], "⬜")

                    by_str = f" ({task['completed_by']})" if task.get("completed_by") else ""
                    lines.append(f"  {task_icon} [{task['id']}] {task['title']}{by_str}")
                    if task.get("notes"):
                        lines.append(f"     ↳ {task['notes']}")
            else:
                lines.append(f"_Status: {ms['status']}_")
            lines.append("")

        # Highlight next task
        next_task = self._find_next_task(data)
        if next_task:
            lines.append("---")
            lines.append(f"### ➡️ NEXT TASK: {next_task['title']}")
            if next_task.get("notes"):
                lines.append(f"Context: {next_task['notes']}")

        return "\n".join(lines)

    # ── Internal helpers ─────────────────────────────────────────────

    def _update_milestone_status(self, milestone: dict):
        """Auto-update milestone status based on its tasks."""
        if not milestone["tasks"]:
            return

        statuses = [t["status"] for t in milestone["tasks"]]

        if all(s == "completed" for s in statuses):
            milestone["status"] = "completed"
            milestone["completed_at"] = datetime.now().isoformat()
        elif any(s in ("in_progress", "completed") for s in statuses):
            milestone["status"] = "in_progress"
        else:
            milestone["status"] = "not_started"

    def _recalculate_progress(self, data: dict):
        """Recalculate the overall progress percentage."""
        total_tasks = 0
        completed_tasks = 0

        for ms in data["milestones"]:
            if ms["tasks"]:
                total_tasks += len(ms["tasks"])
                completed_tasks += sum(
                    1 for t in ms["tasks"] if t["status"] == "completed"
                )
            else:
                # Milestone without tasks counts as 1 unit
                total_tasks += 1
                if ms["status"] == "completed":
                    completed_tasks += 1

        data["overall_progress"] = (
            (completed_tasks / total_tasks * 100) if total_tasks > 0 else 0.0
        )

    def _find_next_task(self, data: dict) -> Optional[dict]:
        """Find the first unblocked in_progress or not_started task."""
        completed_ids = {
            t["id"]
            for ms in data["milestones"]
            for t in ms["tasks"]
            if t["status"] == "completed"
        }

        def _is_unblocked(task: dict) -> bool:
            deps = task.get("depends_on", [])
            return all(dep_id in completed_ids for dep_id in deps)

        for ms in data["milestones"]:
            if ms["status"] == "completed":
                continue
            for task in ms["tasks"]:
                if task["status"] == "in_progress" and _is_unblocked(task):
                    return task
            for task in ms["tasks"]:
                if task["status"] == "not_started" and _is_unblocked(task):
                    return task
        return None
