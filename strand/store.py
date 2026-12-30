"""
🧬 Strand DNA — File Storage Adapter
Implements StrandStorePort with mtime-aware caching to minimize
repeated JSON parsing and transient RAM allocations.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, Tuple


class StrandStore:
    """
    Manages the .strand/ directory within a project root.
    Uses __slots__ and an mtime-checked cache to keep RAM minimal.
    """

    __slots__ = ("project_root", "strand_dir", "_cache")

    STRAND_DIR = ".strand"
    DNA_FILE = "project_dna.json"
    DECISIONS_FILE = "decisions.json"
    PROGRESS_FILE = "progress.json"
    SESSIONS_FILE = "sessions.json"
    DRIFT_LOG_FILE = "drift_log.json"

    def __init__(self, project_root: Optional[str] = None):
        self.project_root = Path(project_root) if project_root else Path.cwd()
        self.strand_dir = self.project_root / self.STRAND_DIR
        self._cache: Dict[str, Tuple[int, dict]] = {}

    def initialize(self) -> None:
        """Create the .strand/ directory and all initial data files."""
        self.strand_dir.mkdir(parents=True, exist_ok=True)
        self._cache.clear()

        defaults = {
            self.DNA_FILE: self._default_dna(),
            self.DECISIONS_FILE: {"decisions": []},
            self.PROGRESS_FILE: {"milestones": [], "overall_progress": 0.0},
            self.SESSIONS_FILE: {"sessions": []},
            self.DRIFT_LOG_FILE: {"drift_events": []},
        }

        for filename, default_data in defaults.items():
            filepath = self.strand_dir / filename
            if not filepath.exists():
                self._write(filepath, default_data)

    def is_initialized(self) -> bool:
        """Check if Strand has been initialized for this project."""
        return (self.strand_dir / self.DNA_FILE).exists()

    # ── DNA ──────────────────────────────────────────────────────────

    def read_dna(self) -> dict:
        return self._read(self.strand_dir / self.DNA_FILE)

    def write_dna(self, data: dict) -> None:
        data["last_updated"] = datetime.now().isoformat()
        self._write(self.strand_dir / self.DNA_FILE, data)
        self.sync_markdown(dna=data)

    # ── Decisions ────────────────────────────────────────────────────

    def read_decisions(self) -> dict:
        return self._read(self.strand_dir / self.DECISIONS_FILE)

    def write_decisions(self, data: dict) -> None:
        self._write(self.strand_dir / self.DECISIONS_FILE, data)
        self.sync_markdown(decisions_data=data)

    # ── Progress ─────────────────────────────────────────────────────

    def read_progress(self) -> dict:
        return self._read(self.strand_dir / self.PROGRESS_FILE)

    def write_progress(self, data: dict) -> None:
        self._write(self.strand_dir / self.PROGRESS_FILE, data)
        self.sync_markdown(progress=data)

    # ── Sessions ─────────────────────────────────────────────────────

    def read_sessions(self) -> dict:
        return self._read(self.strand_dir / self.SESSIONS_FILE)

    def write_sessions(self, data: dict) -> None:
        self._write(self.strand_dir / self.SESSIONS_FILE, data)

    # ── Drift Log ────────────────────────────────────────────────────

    def read_drift_log(self) -> dict:
        return self._read(self.strand_dir / self.DRIFT_LOG_FILE)

    def write_drift_log(self, data: dict) -> None:
        self._write(self.strand_dir / self.DRIFT_LOG_FILE, data)

    # ── Human-Readable Markdown Sync ─────────────────────────────────

    def sync_markdown(
        self,
        dna: Optional[dict] = None,
        decisions_data: Optional[dict] = None,
        progress: Optional[dict] = None,
    ) -> None:
        """
        Sync .strand/STRAND.md using already-loaded dicts when available
        to avoid redundant disk reads and JSON allocations.
        """
        if not self.is_initialized():
            return
        try:
            dna = dna if dna is not None else self.read_dna()
            decisions = (
                decisions_data if decisions_data is not None else self.read_decisions()
            ).get("decisions", [])
            progress = progress if progress is not None else self.read_progress()
        except (IOError, json.JSONDecodeError):
            return

        lines = [
            f"# 🧬 {dna.get('project_name') or 'Strand Project'}",
            "",
            f"- **Approved:** {'Yes' if dna.get('approved_by_user') else 'No'} | **Phase:** {dna.get('current_phase') or 'unset'} | **Progress:** {progress.get('overall_progress', 0):.1f}%",
        ]
        if dna.get("problem_statement"):
            lines.append(f"- **Problem:** {dna['problem_statement']}")
        if dna.get("proposed_solution"):
            lines.append(f"- **Solution:** {dna['proposed_solution']}")

        stack = dna.get("tech_stack", {})
        stack_items = stack.get("languages", []) + stack.get("frameworks", []) + stack.get("databases", [])
        if stack_items:
            lines.append(f"- **Stack:** {', '.join(stack_items)}")
        if dna.get("frozen_paths"):
            lines.append(f"- **Frozen Paths:** {', '.join(dna['frozen_paths'])}")

        locked = [d for d in decisions if d.get("locked")]
        if locked:
            lines.extend(["", "## 🔒 Locked Decisions"])
            for d in locked:
                lines.append(f"- **[{d['category']}] {d['title']}:** {d['description']}")

        milestones = progress.get("milestones", [])
        if milestones:
            lines.extend(["", "## 📊 Milestones"])
            for i, ms in enumerate(milestones, 1):
                icon = "✅" if ms["status"] == "completed" else ("🔶" if ms["status"] == "in_progress" else "⬜")
                lines.append(f"### {icon} {i}. {ms['title']}")
                for t in ms.get("tasks", []):
                    t_icon = "✅" if t["status"] == "completed" else ("🔶" if t["status"] == "in_progress" else "⬜")
                    lines.append(f"- {t_icon} `{t['id']}` {t['title']}")

        with open(self.strand_dir / "STRAND.md", "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    # ── Internals ────────────────────────────────────────────────────

    def _read(self, filepath: Path) -> dict:
        """Read and parse a JSON file with mtime-based cache validation."""
        key = filepath.name
        try:
            mtime_ns = filepath.stat().st_mtime_ns
        except OSError:
            mtime_ns = -1

        cached = self._cache.get(key)
        if cached is not None and cached[0] == mtime_ns:
            return cached[1]

        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
        self._cache[key] = (mtime_ns, data)
        return data

    def _write(self, filepath: Path, data: dict) -> None:
        """Write compact JSON to disk and refresh the mtime cache."""
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"), ensure_ascii=False)
        try:
            self._cache[filepath.name] = (filepath.stat().st_mtime_ns, data)
        except OSError:
            self._cache.pop(filepath.name, None)

    def _default_dna(self) -> dict:
        """Return the default empty DNA structure."""
        return {
            "strand_version": "1.0.0",
            "project_name": "",
            "created_at": datetime.now().isoformat(),
            "last_updated": datetime.now().isoformat(),
            "problem_statement": "",
            "proposed_solution": "",
            "tech_stack": {
                "languages": [],
                "frameworks": [],
                "databases": [],
                "tools": [],
                "package_managers": [],
                "dependencies": {},
            },
            "architecture": {
                "pattern": "",
                "description": "",
                "key_files": [],
                "directory_structure": {},
            },
            "working_environment": {
                "os": "",
                "runtime_versions": {},
                "environment_variables": [],
            },
            "constraints": [],
            "guidelines": [],
            "frozen_paths": [],
            "locked_spans": [],
            "approved_by_user": False,
            "approved_at": None,
            "current_phase": "",
            "ai_sessions_count": 0,
        }
