"""
🧬 Strand DNA — Zero-Token Auto Session Capture
Captures compact deterministic Git + task deltas (NO raw chat transcripts, NO LLM calls):
  - Changed file paths (capped at 10)
  - Diff shortstat (e.g. "+42/-12")
  - Tasks completed since session start
  - Drift block count since session start
Typical record size: ~200-350 bytes (bounded by MAX_SESSIONS=50 -> ~18 KB max disk).
"""

from datetime import datetime
from pathlib import Path
import re
import subprocess
from typing import Dict, List, Optional

from .ports import StrandStorePort


def _run_git(root: Path, args: List[str]) -> Optional[str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        return proc.stdout if proc.returncode == 0 else None
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


def get_git_changes_summary(store: StrandStorePort, since_commit: str = "") -> Dict[str, object]:
    """
    Inspect Git working tree + commits since since_commit without truncating file lists.
    Returns explicit deleted/renamed/modified file lists and whether Git verification ran.
    """
    rev = _run_git(store.project_root, ["rev-parse", "--is-inside-work-tree"])
    if not rev or rev.strip() != "true":
        return {
            "is_git_repo": False,
            "files": [],
            "deleted": [],
            "renamed": [],
        }

    files: List[str] = []
    seen = set()
    deleted: List[str] = []
    renamed: List[dict] = []

    def _record_file(path: str) -> None:
        if path and not path.lower().startswith(".strand") and path not in seen:
            seen.add(path)
            files.append(path)

    status_raw = _run_git(store.project_root, ["status", "--porcelain", "-uall"]) or ""
    for line in status_raw.splitlines():
        if len(line) <= 3:
            continue
        code = line[:2]
        raw_path = line[3:].strip().strip('"')
        if " -> " in raw_path:
            old_p, new_p = (p.strip().strip('"') for p in raw_path.split(" -> ", 1))
            if not old_p.lower().startswith(".strand") or not new_p.lower().startswith(".strand"):
                renamed.append({"from": old_p, "to": new_p})
            _record_file(new_p)
        else:
            if "D" in code and raw_path and not raw_path.lower().startswith(".strand") and raw_path not in deleted:
                deleted.append(raw_path)
            _record_file(raw_path)

    if since_commit:
        diff_raw = _run_git(store.project_root, ["diff", "--name-status", f"{since_commit}..HEAD"]) or ""
        for line in diff_raw.splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            st_code = parts[0].strip()
            if st_code.startswith(("R", "C")) and len(parts) >= 3:
                old_p, new_p = parts[1].strip('"'), parts[2].strip('"')
                renamed.append({"from": old_p, "to": new_p})
                _record_file(new_p)
            else:
                p = parts[-1].strip('"')
                if st_code.startswith("D") and not p.lower().startswith(".strand") and p not in deleted:
                    deleted.append(p)
                _record_file(p)

    return {
        "is_git_repo": True,
        "files": files,
        "deleted": deleted,
        "renamed": renamed,
    }


def get_working_tree_files(store: StrandStorePort) -> List[str]:
    """Return all modified/untracked file paths (excluding .strand/) from Git."""
    return list(get_git_changes_summary(store).get("files", []))


def capture_baseline(store: StrandStorePort) -> Dict[str, object]:
    """Record tiny session-start baseline (HEAD SHA + completed task IDs + drift count)."""
    head = (_run_git(store.project_root, ["rev-parse", "--short", "HEAD"]) or "").strip()
    completed_ids = []
    try:
        for ms in store.read_progress().get("milestones", []):
            for t in ms.get("tasks", []):
                if t.get("status") == "completed":
                    completed_ids.append(t["id"])
    except Exception:
        pass
    drift_count = 0
    try:
        drift_count = len(store.read_drift_log().get("drift_events", []))
    except Exception:
        pass
    return {
        "head": head,
        "completed_task_ids": completed_ids,
        "drift_count": drift_count,
    }


def capture_session_delta(
    store: StrandStorePort,
    baseline: Optional[Dict[str, object]] = None,
    from_last_commit: bool = False,
) -> Dict[str, object]:
    """
    Build a compact (~200-350 B) deterministic delta since session start
    (or from HEAD commit when triggered by Git post-commit hook).
    """
    root = store.project_root
    files: List[str] = []
    diff_stat = ""

    if from_last_commit:
        names = _run_git(root, ["diff-tree", "--root", "--no-commit-id", "--name-only", "-r", "HEAD"])
        if names:
            files = [ln.strip() for ln in names.splitlines() if ln.strip() and not ln.lower().startswith(".strand")][:10]
        stat_raw = _run_git(root, ["show", "--shortstat", "--format=", "HEAD"]) or ""
        diff_stat = _parse_shortstat(stat_raw)
        commit_msg = (_run_git(root, ["log", "-1", "--pretty=%s"]) or "").strip()[:120]
    else:
        status_raw = _run_git(root, ["status", "--porcelain", "-uall"]) or ""
        for line in status_raw.splitlines():
            if len(line) > 3:
                path = line[3:].strip().strip('"')
                if " -> " in path:
                    path = path.split(" -> ")[-1]
                if path and not path.lower().startswith(".strand"):
                    files.append(path)
        files = files[:10]
        stat_raw = _run_git(root, ["diff", "--shortstat", "HEAD"]) or ""
        diff_stat = _parse_shortstat(stat_raw)
        commit_msg = ""

    # Only attribute tasks/drift deltas when a session baseline was captured
    tasks_done: List[str] = []
    unresolved_tasks: List[str] = []
    drift_blocks = 0
    if baseline is not None:
        prev_done = set(baseline.get("completed_task_ids", []))
        try:
            for ms in store.read_progress().get("milestones", []):
                for t in ms.get("tasks", []):
                    if t.get("status") == "completed" and t["id"] not in prev_done:
                        tasks_done.append(t["title"])
                    elif not from_last_commit and t.get("status") == "in_progress":
                        unresolved_tasks.append(f"In progress: {t['title']}")
        except Exception:
            pass
        tasks_done = tasks_done[:6]
        unresolved_tasks = unresolved_tasks[:4]

        prev_drift = int(baseline.get("drift_count", 0))
        try:
            events = store.read_drift_log().get("drift_events", [])
            for ev in events[prev_drift:]:
                if ev.get("severity") == "critical":
                    drift_blocks += 1
        except Exception:
            pass

    # Build crisp 1-line summary (0 LLM tokens!)
    parts = []
    if commit_msg:
        parts.append(commit_msg)
    if files:
        stat_suffix = f" ({diff_stat})" if diff_stat else ""
        parts.append(f"{len(files)} file(s){stat_suffix}")
    if tasks_done:
        parts.append(f"{len(tasks_done)} task(s) done")
    if drift_blocks:
        parts.append(f"{drift_blocks} drift block(s)")

    summary = " | ".join(parts) if parts else "No uncommitted changes recorded"
    return {
        "summary": summary,
        "files_modified": files,
        "work_done": tasks_done,
        "unresolved": unresolved_tasks,
        "diff_stat": diff_stat,
        "drift_blocks": drift_blocks,
        "captured_at": datetime.now().isoformat(),
    }


def _parse_shortstat(raw: str) -> str:
    ins = re.search(r"(\d+)\s+insertion", raw)
    dels = re.search(r"(\d+)\s+deletion", raw)
    if not ins and not dels:
        return ""
    return f"+{ins.group(1) if ins else 0}/-{dels.group(1) if dels else 0}"
