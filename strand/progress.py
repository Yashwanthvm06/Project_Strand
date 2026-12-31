"""
🧬 Strand DNA — Progress Tracker (Strict DAG Validation)
Tracks milestones and task completion with percentage-based progress,
referential integrity on depends_on, 3-color DFS cycle detection, and
prerequisite completion gating.
"""

from datetime import datetime
from typing import Dict, List, Optional, Set
import uuid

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
        """Add a new milestone with optional task list."""
        def _mut(data: dict) -> dict:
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
                        "depends_on": [],
                        "completed_by": None,
                        "completed_at": None,
                        "started_at": None,
                        "notes": "",
                    })
            data["milestones"].append(milestone)
            self._recalculate_progress(data)
            return milestone

        return self.store.update_progress(_mut)

    def update_milestone(
        self,
        milestone_id: str,
        title: Optional[str] = None,
        description: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Update a milestone's fields (validating status before mutating)."""
        if status is not None and status not in self.MILESTONE_STATUSES:
            raise ValueError(f"Invalid status. Use: {self.MILESTONE_STATUSES}")

        def _mut(data: dict) -> dict:
            for ms in data["milestones"]:
                if ms["id"] == milestone_id:
                    if status is not None:
                        tasks = ms["tasks"]
                        if status == "completed" and any(t["status"] != "completed" for t in tasks):
                            raise ValueError("Cannot mark milestone completed while tasks remain unfinished.")
                        if status == "not_started" and any(t["status"] in ("in_progress", "completed") for t in tasks):
                            raise ValueError("Cannot reset milestone to 'not_started' while tasks are active or completed.")
                        if status == "in_progress" and tasks and all(t["status"] == "completed" for t in tasks):
                            raise ValueError("Cannot mark milestone 'in_progress' when all tasks are completed.")
                    if title is not None:
                        ms["title"] = title
                    if description is not None:
                        ms["description"] = description
                    if status is not None:
                        ms["status"] = status
                        ms["completed_at"] = datetime.now().isoformat() if status == "completed" else None
                    self._recalculate_progress(data)
                    return ms
            raise ValueError(f"Milestone not found: {milestone_id}")

        return self.store.update_progress(_mut)

    def remove_milestone(self, milestone_id: str, cascade: bool = False) -> dict:
        """Remove a milestone and its tasks, enforcing referential integrity before mutating."""
        def _mut(data: dict) -> dict:
            target = next((ms for ms in data["milestones"] if ms["id"] == milestone_id), None)
            if target is None:
                raise ValueError(f"Milestone not found: {milestone_id}")
            removed_ids = {t["id"] for t in target["tasks"]}
            self._handle_removed_dependencies(data, removed_ids, cascade)
            data["milestones"] = [ms for ms in data["milestones"] if ms["id"] != milestone_id]
            self._recalculate_progress(data)
            return {"removed": milestone_id}

        return self.store.update_progress(_mut)

    # ── Tasks ────────────────────────────────────────────────────────

    def add_task(
        self,
        milestone_id: str,
        title: str,
        notes: str = "",
        depends_on: Optional[List[str]] = None,
    ) -> dict:
        """Add a task to an existing milestone with validated depends_on IDs."""
        def _mut(data: dict) -> dict:
            task_by_id = self._task_index(data)
            for ms in data["milestones"]:
                if ms["id"] == milestone_id:
                    task_id = f"task_{uuid.uuid4().hex[:8]}"
                    clean_deps = self._normalize_depends_on(depends_on, set(task_by_id.keys()), self_id=task_id)
                    task = {
                        "id": task_id,
                        "title": title,
                        "status": "not_started",
                        "order": len(ms["tasks"]) + 1,
                        "depends_on": clean_deps,
                        "completed_by": None,
                        "completed_at": None,
                        "started_at": None,
                        "notes": notes,
                    }
                    ms["tasks"].append(task)
                    self._validate_dag(data)
                    self._update_milestone_status(ms)
                    self._recalculate_progress(data)
                    return task
            raise ValueError(f"Milestone not found: {milestone_id}")

        return self.store.update_progress(_mut)

    def update_task(
        self,
        task_id: str,
        status: str,
        completed_by: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Update a task's status while enforcing prerequisite completion."""
        if status not in self.TASK_STATUSES:
            raise ValueError(f"Invalid status '{status}'. Use: {self.TASK_STATUSES}")

        def _mut(data: dict) -> dict:
            task_by_id = self._validate_dag(data)
            target_ms = None
            target_task = None
            for ms in data["milestones"]:
                for task in ms["tasks"]:
                    if task["id"] == task_id:
                        target_ms = ms
                        target_task = task
                        break
                if target_task is not None:
                    break

            if target_task is None:
                raise ValueError(f"Task not found: {task_id}")

            # Prerequisite gate before starting or completing
            if status in ("in_progress", "completed"):
                unmet = [
                    f"{dep_id} ({task_by_id[dep_id]['status']})"
                    for dep_id in target_task.get("depends_on", [])
                    if task_by_id[dep_id]["status"] != "completed"
                ]
                if unmet:
                    raise ValueError(
                        f"Cannot mark '{task_id}' as {status}; unmet prerequisites: {', '.join(unmet)}"
                    )

            # Reopening guard: prevent breaking completed/in-progress downstream tasks
            if target_task["status"] == "completed" and status != "completed":
                active_dependents = [
                    t["id"]
                    for t in task_by_id.values()
                    if task_id in t.get("depends_on", []) and t["status"] in ("in_progress", "completed")
                ]
                if active_dependents:
                    raise ValueError(
                        f"Cannot reopen '{task_id}' while downstream tasks are active/completed: {', '.join(active_dependents)}"
                    )
                target_task["completed_at"] = None
                if not completed_by:
                    target_task["completed_by"] = None

            target_task["status"] = status
            if completed_by:
                target_task["completed_by"] = completed_by
            if notes is not None:
                target_task["notes"] = notes
            if status == "in_progress" and not target_task.get("started_at"):
                target_task["started_at"] = datetime.now().isoformat()
            if status == "completed":
                target_task["completed_at"] = datetime.now().isoformat()

            self._update_milestone_status(target_ms)
            self._recalculate_progress(data)
            return target_task

        return self.store.update_progress(_mut)

    def remove_task(self, task_id: str, cascade: bool = False) -> dict:
        """Remove a task from its milestone, checking downstream references before mutating."""
        def _mut(data: dict) -> dict:
            for ms in data["milestones"]:
                if any(t["id"] == task_id for t in ms["tasks"]):
                    self._handle_removed_dependencies(data, {task_id}, cascade)
                    ms["tasks"] = [t for t in ms["tasks"] if t["id"] != task_id]
                    if not ms["tasks"]:
                        ms["status"] = "not_started"
                        ms["completed_at"] = None
                    else:
                        self._update_milestone_status(ms)
                    self._recalculate_progress(data)
                    return {"removed": task_id}
            raise ValueError(f"Task not found: {task_id}")

        return self.store.update_progress(_mut)

    # ── Queries ──────────────────────────────────────────────────────

    def get_progress(self) -> dict:
        """Get the full progress data structure."""
        return self.store.read_progress()

    def get_next_task(self) -> Optional[dict]:
        """Find the next unblocked task (validates DAG integrity first)."""
        data = self.store.read_progress()
        self._validate_dag(data)
        return self._find_next_task(data)

    def get_progress_report(self, compact: bool = False) -> str:
        """Generate a human-readable progress report with task IDs and next task."""
        data = self.store.read_progress()
        self._validate_dag(data)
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
            status_icon = {"not_started": "⬜", "in_progress": "🔶", "completed": "✅"}.get(ms["status"], "⬜")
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
                    task_icon = {"not_started": "⬜", "in_progress": "🔶", "completed": "✅", "blocked": "🚫"}.get(task["status"], "⬜")
                    by_str = f" ({task['completed_by']})" if task.get("completed_by") else ""
                    deps = task.get("depends_on", [])
                    dep_str = f" [after: {','.join(deps)}]" if deps else ""
                    lines.append(f"  {task_icon} [{task['id']}] {task['title']}{by_str}{dep_str}")
                    if task.get("notes"):
                        lines.append(f"     ↳ {task['notes']}")
            else:
                lines.append(f"_Status: {ms['status']}_")
            lines.append("")

        next_task = self._find_next_task(data)
        if next_task:
            lines.append("---")
            lines.append(f"### ➡️ NEXT TASK: [{next_task['id']}] {next_task['title']}")
            if next_task.get("notes"):
                lines.append(f"Context: {next_task['notes']}")

        return "\n".join(lines)

    # ── DAG Validation & Helpers ─────────────────────────────────────

    def _task_index(self, data: dict) -> Dict[str, dict]:
        index: Dict[str, dict] = {}
        for ms in data["milestones"]:
            for task in ms["tasks"]:
                tid = task["id"]
                if tid in index:
                    raise ValueError(f"Duplicate task ID detected: {tid}")
                index[tid] = task
        return index

    def _normalize_depends_on(
        self,
        depends_on: Optional[List[str]],
        valid_task_ids: Set[str],
        self_id: Optional[str] = None,
    ) -> List[str]:
        if depends_on is None:
            return []
        if not isinstance(depends_on, (list, tuple)):
            raise TypeError("depends_on must be a list of task IDs")
        cleaned: List[str] = []
        for dep in depends_on:
            if not isinstance(dep, str) or not dep.strip() or dep != dep.strip():
                raise ValueError(f"Invalid dependency task ID: {dep!r}")
            if self_id and dep == self_id:
                raise ValueError(f"Task '{self_id}' cannot depend on itself")
            if dep not in valid_task_ids:
                raise ValueError(f"Unknown dependency task ID: {dep}")
            if dep not in cleaned:
                cleaned.append(dep)
        return cleaned

    def _validate_dag(self, data: dict) -> Dict[str, dict]:
        """Validate all depends_on edges and detect cycles via 3-color DFS."""
        task_by_id = self._task_index(data)
        for tid, task in task_by_id.items():
            deps = task.get("depends_on", [])
            if not isinstance(deps, list):
                raise ValueError(f"Task '{tid}' has non-list depends_on")
            for dep in deps:
                if dep == tid:
                    raise ValueError(f"Dependency cycle detected: {tid} -> {tid}")
                if dep not in task_by_id:
                    raise ValueError(f"Task '{tid}' depends on missing task '{dep}'")

        state: Dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=visited
        for start in task_by_id:
            if state.get(start, 0) != 0:
                continue
            path: List[str] = [start]
            path_idx: Dict[str, int] = {start: 0}
            state[start] = 1
            frames = [(start, iter(task_by_id[start].get("depends_on", [])))]
            while frames:
                node_id, dep_iter = frames[-1]
                try:
                    dep = next(dep_iter)
                except StopIteration:
                    frames.pop()
                    path.pop()
                    path_idx.pop(node_id, None)
                    state[node_id] = 2
                    continue
                dep_state = state.get(dep, 0)
                if dep_state == 1:
                    cycle = path[path_idx[dep] :] + [dep]
                    raise ValueError(f"Dependency cycle detected: {' -> '.join(cycle)}")
                if dep_state == 0:
                    state[dep] = 1
                    path_idx[dep] = len(path)
                    path.append(dep)
                    frames.append((dep, iter(task_by_id[dep].get("depends_on", []))))

        return task_by_id

    def _handle_removed_dependencies(
        self, data: dict, removed_ids: Set[str], cascade: bool
    ) -> None:
        if not removed_ids:
            return
        dependents = [
            t["id"]
            for ms in data["milestones"]
            for t in ms["tasks"]
            if any(d in removed_ids for d in t.get("depends_on", []))
        ]
        if dependents and not cascade:
            raise ValueError(
                f"Cannot remove task(s) {sorted(removed_ids)}; depended on by: {', '.join(dependents)}"
            )
        if cascade:
            for ms in data["milestones"]:
                for t in ms["tasks"]:
                    if t.get("depends_on"):
                        t["depends_on"] = [d for d in t["depends_on"] if d not in removed_ids]

    def _update_milestone_status(self, milestone: dict) -> None:
        if not milestone["tasks"]:
            return
        statuses = [t["status"] for t in milestone["tasks"]]
        if all(s == "completed" for s in statuses):
            milestone["status"] = "completed"
            milestone["completed_at"] = datetime.now().isoformat()
        else:
            milestone["completed_at"] = None
            if any(s in ("in_progress", "completed") for s in statuses):
                milestone["status"] = "in_progress"
            else:
                milestone["status"] = "not_started"

    def _recalculate_progress(self, data: dict) -> None:
        total_tasks = 0
        completed_tasks = 0
        for ms in data["milestones"]:
            if ms["tasks"]:
                total_tasks += len(ms["tasks"])
                completed_tasks += sum(1 for t in ms["tasks"] if t["status"] == "completed")
            else:
                total_tasks += 1
                if ms["status"] == "completed":
                    completed_tasks += 1
        data["overall_progress"] = (completed_tasks / total_tasks * 100) if total_tasks > 0 else 0.0

    def _find_next_task(self, data: dict) -> Optional[dict]:
        completed_ids = {
            t["id"]
            for ms in data["milestones"]
            for t in ms["tasks"]
            if t["status"] == "completed"
        }

        def _is_unblocked(task: dict) -> bool:
            return all(dep_id in completed_ids for dep_id in task.get("depends_on", []))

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
