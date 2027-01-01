"""
🧬 Strand DNA — Atomic, Concurrency-Safe File Storage Adapter
Implements StrandStorePort with:
  - Per-directory reentrant thread lock + cross-process OS file lock (.strand.lock)
  - Atomic temp-file + os.replace() writes (never truncates live JSON or STRAND.md)
  - Mtime+size read cache with deepcopy isolation
  - Transactional update_* helpers for race-free read-modify-write cycles
"""

from contextlib import contextmanager
import errno
import copy
from datetime import datetime
import json
import os
from pathlib import Path
import random
import tempfile
import threading
import time
from typing import Any, Callable, Dict, Iterator, Optional, Tuple

if os.name == "nt":
    import msvcrt
else:
    import fcntl


_DIR_LOCKS_GUARD = threading.Lock()
_DIR_LOCKS: Dict[str, Tuple[threading.RLock, Dict[str, Any]]] = {}


def _get_dir_lock(strand_dir: Path) -> Tuple[threading.RLock, Dict[str, Any]]:
    key = str(strand_dir.resolve())
    with _DIR_LOCKS_GUARD:
        if len(_DIR_LOCKS) > 128:
            # Prune idle locks to prevent unbounded growth across many temp dirs
            idle = [k for k, (rl, st) in _DIR_LOCKS.items() if st["depth"] == 0 and rl.acquire(blocking=False)]
            for k in idle:
                rl, _ = _DIR_LOCKS.pop(k)
                rl.release()
        entry = _DIR_LOCKS.get(key)
        if entry is None:
            entry = (threading.RLock(), {"depth": 0, "fd": None})
            _DIR_LOCKS[key] = entry
        return entry


class StrandStore:
    """
    Manages the .strand/ directory within a project root.
    Uses __slots__, atomic os.replace() writes, and OS file locking.
    """

    __slots__ = ("project_root", "strand_dir", "_cache", "_recovery_events")

    STRAND_DIR = ".strand"
    LOCK_FILE = ".strand.lock"
    DNA_FILE = "project_dna.json"
    DECISIONS_FILE = "decisions.json"
    PROGRESS_FILE = "progress.json"
    SESSIONS_FILE = "sessions.json"
    DRIFT_LOG_FILE = "drift_log.json"

    def __init__(self, project_root: Optional[str] = None):
        self.project_root = Path(project_root) if project_root else Path.cwd()
        self.strand_dir = self.project_root / self.STRAND_DIR
        self._cache: Dict[str, Tuple[int, int, dict]] = {}
        self._recovery_events: list = []

    def get_recovery_events(self) -> list:
        """Return backup-recovery events observed by this store instance."""
        return list(self._recovery_events)

    @contextmanager
    def locked(self, timeout: float = 15.0) -> Iterator[None]:
        """Acquire both in-process RLock and cross-process OS lock on .strand.lock."""
        self.strand_dir.mkdir(parents=True, exist_ok=True)
        rlock, state = _get_dir_lock(self.strand_dir)
        with rlock:
            if state["depth"] == 0:
                state["fd"] = self._acquire_os_lock(self.strand_dir / self.LOCK_FILE, timeout)
            state["depth"] += 1
            try:
                yield
            finally:
                state["depth"] -= 1
                if state["depth"] == 0:
                    fd = state["fd"]
                    state["fd"] = None
                    if fd is not None:
                        self._release_os_lock(fd)

    def _acquire_os_lock(self, lock_path: Path, timeout: float) -> int:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o666)
        deadline = time.monotonic() + timeout
        delay = 0.0005
        try:
            if os.name == "nt":
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"0")
                while True:
                    os.lseek(fd, 0, os.SEEK_SET)
                    try:
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                        return fd
                    except OSError as exc:
                        win_err = getattr(exc, "winerror", None)
                        if exc.errno not in (errno.EACCES, errno.EAGAIN) and win_err not in (33, 36):
                            raise
                        if time.monotonic() >= deadline:
                            raise TimeoutError(f"Timed out waiting for Strand lock: {lock_path}")
                        time.sleep(delay + random.uniform(0, delay))
                        delay = min(delay * 1.5, 0.02)
            else:
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        return fd
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise TimeoutError(f"Timed out waiting for Strand lock: {lock_path}")
                        time.sleep(delay + random.uniform(0, delay))
                        delay = min(delay * 1.5, 0.02)
        except BaseException:
            os.close(fd)
            raise

    def _release_os_lock(self, fd: int) -> None:
        try:
            if os.name == "nt":
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def initialize(self) -> None:
        """Create the .strand/ directory and all initial data files atomically."""
        with self.locked():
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
                    self._write_unlocked(filepath, default_data)
            gi_path = self.strand_dir / ".gitignore"
            if not gi_path.exists():
                self._atomic_write_text(gi_path, ".strand.lock\n*.bak\n*.bak2\n")

    def is_initialized(self) -> bool:
        """Check if Strand has been initialized for this project."""
        return (self.strand_dir / self.DNA_FILE).exists()

    # ── DNA ──────────────────────────────────────────────────────────

    def read_dna(self) -> dict:
        return self._read(self.strand_dir / self.DNA_FILE)

    def write_dna(self, data: dict) -> None:
        with self.locked():
            snap = copy.deepcopy(data)
            snap["last_updated"] = datetime.now().isoformat()
            self._write_unlocked(self.strand_dir / self.DNA_FILE, snap)
            self.sync_markdown(dna=snap)

    def update_dna(self, mutator: Callable[[dict], Any]) -> dict:
        with self.locked():
            work = copy.deepcopy(self._read_unlocked(self.strand_dir / self.DNA_FILE))
            mutator(work)
            work["last_updated"] = datetime.now().isoformat()
            self._write_unlocked(self.strand_dir / self.DNA_FILE, work)
            self.sync_markdown(dna=work)
            return copy.deepcopy(work)

    # ── Decisions ────────────────────────────────────────────────────

    def read_decisions(self) -> dict:
        return self._read(self.strand_dir / self.DECISIONS_FILE)

    def write_decisions(self, data: dict) -> None:
        with self.locked():
            snap = copy.deepcopy(data)
            self._write_unlocked(self.strand_dir / self.DECISIONS_FILE, snap)
            self.sync_markdown(decisions_data=snap)

    def update_decisions(self, mutator: Callable[[dict], Any]) -> Any:
        with self.locked():
            work = copy.deepcopy(self._read_unlocked(self.strand_dir / self.DECISIONS_FILE))
            res = mutator(work)
            self._write_unlocked(self.strand_dir / self.DECISIONS_FILE, work)
            self.sync_markdown(decisions_data=work)
            return copy.deepcopy(res)

    # ── Progress ─────────────────────────────────────────────────────

    def read_progress(self) -> dict:
        return self._read(self.strand_dir / self.PROGRESS_FILE)

    def write_progress(self, data: dict) -> None:
        with self.locked():
            snap = copy.deepcopy(data)
            self._write_unlocked(self.strand_dir / self.PROGRESS_FILE, snap)
            self.sync_markdown(progress=snap)

    def update_progress(self, mutator: Callable[[dict], Any]) -> Any:
        with self.locked():
            work = copy.deepcopy(self._read_unlocked(self.strand_dir / self.PROGRESS_FILE))
            res = mutator(work)
            self._write_unlocked(self.strand_dir / self.PROGRESS_FILE, work)
            self.sync_markdown(progress=work)
            return copy.deepcopy(res)

    # ── Sessions ─────────────────────────────────────────────────────

    def read_sessions(self) -> dict:
        return self._read(self.strand_dir / self.SESSIONS_FILE)

    def write_sessions(self, data: dict) -> None:
        with self.locked():
            snap = copy.deepcopy(data)
            self._write_unlocked(self.strand_dir / self.SESSIONS_FILE, snap)
            self.sync_markdown(sessions_data=snap)

    def update_sessions(self, mutator: Callable[[dict], Any]) -> Any:
        with self.locked():
            work = copy.deepcopy(self._read_unlocked(self.strand_dir / self.SESSIONS_FILE))
            res = mutator(work)
            self._write_unlocked(self.strand_dir / self.SESSIONS_FILE, work)
            self.sync_markdown(sessions_data=work)
            return copy.deepcopy(res)

    # ── Drift Log ────────────────────────────────────────────────────

    def read_drift_log(self) -> dict:
        return self._read(self.strand_dir / self.DRIFT_LOG_FILE)

    def write_drift_log(self, data: dict) -> None:
        with self.locked():
            self._write_unlocked(self.strand_dir / self.DRIFT_LOG_FILE, copy.deepcopy(data))

    def update_drift_log(self, mutator: Callable[[dict], Any]) -> Any:
        with self.locked():
            work = copy.deepcopy(self._read_unlocked(self.strand_dir / self.DRIFT_LOG_FILE))
            res = mutator(work)
            self._write_unlocked(self.strand_dir / self.DRIFT_LOG_FILE, work)
            return copy.deepcopy(res)

    # ── Human-Readable Markdown Sync ─────────────────────────────────

    def sync_markdown(
        self,
        dna: Optional[dict] = None,
        decisions_data: Optional[dict] = None,
        progress: Optional[dict] = None,
        sessions_data: Optional[dict] = None,
    ) -> None:
        """Atomically sync lossless .strand/STRAND.md inside the directory lock."""
        if not self.is_initialized():
            return
        with self.locked():
            try:
                dna = dna if dna is not None else self._read_unlocked(self.strand_dir / self.DNA_FILE)
                decisions = (
                    decisions_data
                    if decisions_data is not None
                    else self._read_unlocked(self.strand_dir / self.DECISIONS_FILE)
                ).get("decisions", [])
                progress = progress if progress is not None else self._read_unlocked(self.strand_dir / self.PROGRESS_FILE)
                sessions = (
                    sessions_data
                    if sessions_data is not None
                    else self._read_unlocked(self.strand_dir / self.SESSIONS_FILE)
                ).get("sessions", [])
            except (IOError, json.JSONDecodeError, ValueError):
                return

            lines = [
                f"# 🧬 {dna.get('project_name') or 'Strand Project'}",
                "",
                "> Auto-generated from `.strand/*.json` (do not edit manually; use Strand MCP/CLI).",
                "",
                f"- **Approved:** {'Yes' if dna.get('approved_by_user') else 'No'} | **Phase:** {dna.get('current_phase') or 'active'} | **Progress:** {progress.get('overall_progress', 0):.1f}%",
            ]
            if dna.get("problem_statement"):
                lines.append(f"- **Problem:** {dna['problem_statement']}")
            if dna.get("proposed_solution"):
                lines.append(f"- **Solution:** {dna['proposed_solution']}")

            stack = dna.get("tech_stack", {})
            stack_items = stack.get("languages", []) + stack.get("frameworks", []) + stack.get("databases", []) + stack.get("tools", [])
            if stack_items:
                lines.append(f"- **Stack:** {', '.join(stack_items)}")
            if dna.get("frozen_paths"):
                lines.append(f"- **Frozen Paths:** {', '.join(dna['frozen_paths'])}")
            if dna.get("locked_spans"):
                spans = [f"`{s['path']}:{s['symbol']}`" for s in dna["locked_spans"]]
                lines.append(f"- **Locked Spans (SHA-256):** {', '.join(spans)}")
            if dna.get("guidelines"):
                lines.append(f"- **Guidelines:** {'; '.join(dna['guidelines'])}")
            if dna.get("constraints"):
                lines.append(f"- **Constraints:** {'; '.join(dna['constraints'])}")

            locked = [d for d in decisions if d.get("locked")]
            if locked:
                lines.extend(["", "## 🔒 Locked Decisions"])
                for d in locked:
                    why = f" *(why: {d['reason']})*" if d.get("reason") else ""
                    lines.append(f"- **[{d['category']}] {d['title']}:** {d['description']}{why}")

            milestones = progress.get("milestones", [])
            completed_ids = {t["id"] for ms in milestones for t in ms.get("tasks", []) if t.get("status") == "completed"}
            next_task = None
            for ms in milestones:
                for t in ms.get("tasks", []):
                    if t.get("status") in ("in_progress", "not_started") and all(dep in completed_ids for dep in t.get("depends_on", [])):
                        next_task = t
                        break
                if next_task:
                    break

            if milestones:
                lines.extend(["", "## 📊 Milestones"])
                for i, ms in enumerate(milestones, 1):
                    icon = "✅" if ms["status"] == "completed" else ("🔶" if ms["status"] == "in_progress" else "⬜")
                    lines.append(f"### {icon} {i}. {ms['title']}")
                    for t in ms.get("tasks", []):
                        t_icon = "✅" if t["status"] == "completed" else ("🔶" if t["status"] == "in_progress" else ("🚫" if t["status"] == "blocked" else "⬜"))
                        deps = f" `[after: {','.join(t['depends_on'])}]`" if t.get("depends_on") else ""
                        lines.append(f"- {t_icon} `{t['id']}` {t['title']}{deps}")

            if next_task:
                lines.extend(["", f"## ➡️ Next Unblocked Task", f"- `{next_task['id']}` **{next_task['title']}**"])
                if next_task.get("notes"):
                    lines.append(f"  - Note: {next_task['notes']}")

            ended = [s for s in sessions if s.get("ended_at") is not None or bool(s.get("summary"))]
            if ended:
                last = max(ended, key=lambda s: s.get("ended_at") or s.get("started_at") or "")
                lines.extend(["", "## 🔄 Latest Session Handoff"])
                lines.append(f"- **Last (`{last.get('model', 'unknown')}`):** {last.get('summary', '')}")
                cp = last.get("checkpoint")
                if isinstance(cp, dict) and cp:
                    if cp.get("task"):
                        lines.append(f"- **Checkpoint Task:** {cp['task']}")
                    if cp.get("completed"):
                        lines.append(f"- **Checkpoint Completed:** {'; '.join(cp['completed'][:6])}")
                    if cp.get("remaining"):
                        lines.append(f"- **Checkpoint Remaining:** {'; '.join(cp['remaining'][:6])}")
                    ver = cp.get("verification") or {}
                    if ver:
                        v_str = ", ".join(f"{k}={v}" for k, v in ver.items())
                        lines.append(f"- **Verification:** {v_str}")
                if last.get("failed_attempts"):
                    lines.append(f"- **Failed (DO NOT REPEAT):** {'; '.join(last['failed_attempts'][:4])}")
                if last.get("unresolved"):
                    lines.append(f"- **Unresolved:** {'; '.join(last['unresolved'][:4])}")

            self._atomic_write_text(self.strand_dir / "STRAND.md", "\n".join(lines) + "\n")

    # ── Internals ────────────────────────────────────────────────────

    def _read(self, filepath: Path) -> dict:
        with self.locked():
            return copy.deepcopy(self._read_unlocked(filepath))

    def _read_unlocked(self, filepath: Path) -> dict:
        key = filepath.name
        try:
            st = filepath.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = (-1, -1)

        cached = self._cache.get(key)
        if cached is not None and (cached[0], cached[1]) == sig:
            return cached[2]

        data = None
        primary_err: Optional[Exception] = None
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                candidate = json.load(f)
            if not self._validate_store_schema(filepath.name, candidate):
                raise ValueError(f"Schema validation failed for '{filepath.name}'")
            data = candidate
        except (json.JSONDecodeError, ValueError) as exc:
            primary_err = exc

        if data is None:
            bak1 = filepath.with_suffix(".json.bak")
            bak2 = filepath.with_suffix(".json.bak2")
            for bak in (bak1, bak2):
                if not bak.exists():
                    continue
                try:
                    with open(bak, "r", encoding="utf-8") as bf:
                        candidate = json.load(bf)
                    if not self._validate_store_schema(filepath.name, candidate):
                        continue
                    data = candidate
                    # Atomically restore primary from validated backup and record event
                    self._atomic_write_text(
                        filepath,
                        json.dumps(data, separators=(",", ":"), ensure_ascii=False),
                    )
                    self._recovery_events.append({
                        "file": filepath.name,
                        "recovered_from": bak.name,
                        "reason": str(primary_err),
                        "timestamp": datetime.now().isoformat(),
                    })
                    if len(self._recovery_events) > 20:
                        self._recovery_events = self._recovery_events[-20:]
                    break
                except (IOError, json.JSONDecodeError, ValueError):
                    continue
            if data is None:
                raise ValueError(
                    f"Corrupted Strand store '{filepath.name}' and no schema-valid backup available."
                ) from primary_err

        if filepath.name == self.DNA_FILE and isinstance(data, dict):
            self._normalize_dna_schema(data)

        try:
            st2 = filepath.stat()
            self._cache[key] = (st2.st_mtime_ns, st2.st_size, data)
        except OSError:
            self._cache.pop(key, None)
        return data

    def _write_unlocked(self, filepath: Path, data: dict) -> None:
        if not self._validate_store_schema(filepath.name, data):
            raise ValueError(f"Refusing to write invalid schema to '{filepath.name}'")
        payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
        self._atomic_write_text(filepath, payload)
        # Maintain 2-generation atomic rotating backups (.json.bak -> .json.bak2)
        if filepath.suffix == ".json":
            bak1 = filepath.with_suffix(".json.bak")
            bak2 = filepath.with_suffix(".json.bak2")
            try:
                if bak1.exists():
                    try:
                        prev_raw = bak1.read_text(encoding="utf-8")
                        if self._validate_store_schema(filepath.name, json.loads(prev_raw)):
                            os.replace(bak1, bak2)
                    except (IOError, json.JSONDecodeError):
                        pass
                self._atomic_write_text(bak1, payload)
            except OSError:
                pass
        try:
            st = filepath.stat()
            self._cache[filepath.name] = (st.st_mtime_ns, st.st_size, copy.deepcopy(data))
        except OSError:
            self._cache.pop(filepath.name, None)

    def _validate_store_schema(self, filename: str, data: Any) -> bool:
        """Verify structural invariants of a Strand store JSON payload before trusting it."""
        if not isinstance(data, dict):
            return False
        if filename == self.DNA_FILE:
            return (
                "project_name" in data
                and isinstance(data.get("tech_stack"), dict)
                and isinstance(data.get("frozen_paths", []), list)
                and isinstance(data.get("locked_spans", []), list)
            )
        if filename == self.DECISIONS_FILE:
            decs = data.get("decisions")
            return isinstance(decs, list) and all(isinstance(d, dict) and "id" in d for d in decs)
        if filename == self.PROGRESS_FILE:
            return (
                isinstance(data.get("milestones"), list)
                and isinstance(data.get("overall_progress", 0.0), (int, float))
                and not isinstance(data.get("overall_progress", 0.0), bool)
            )
        if filename == self.SESSIONS_FILE:
            return isinstance(data.get("sessions"), list)
        if filename == self.DRIFT_LOG_FILE:
            return isinstance(data.get("drift_events"), list)
        return True

    def _normalize_dna_schema(self, data: dict) -> None:
        """Migrate/backfill missing keys on older .strand/project_dna.json schemas."""
        defaults = self._default_dna()
        for key, val in defaults.items():
            if key not in data:
                data[key] = copy.deepcopy(val)
        data.setdefault("strand_version", "1.0.0")

    def _atomic_write_text(self, filepath: Path, content: str) -> None:
        fd, tmp_name = tempfile.mkstemp(
            dir=str(filepath.parent),
            prefix=f".{filepath.name}.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            for attempt in range(8):
                try:
                    os.replace(tmp_name, filepath)
                    return
                except PermissionError:
                    if attempt == 7:
                        raise
                    time.sleep(0.002 * (attempt + 1))
        except BaseException:
            try:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def _default_dna(self) -> dict:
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
