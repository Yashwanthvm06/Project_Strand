"""
🧬 Strand DNA — DNA Generator Module
Creates and manages the Project DNA profile — the genetic blueprint
that defines your project's identity, stack, and architecture.
"""

from datetime import datetime
import heapq
from typing import Iterator, Optional, Tuple

from .ports import StrandStorePort
from .scanner import ProjectScanner


class DNAGenerator:
    """Generates, updates, and manages the project DNA profile."""

    __slots__ = ("store", "_scanner")

    def __init__(self, store: StrandStorePort):
        self.store = store
        self._scanner: Optional[ProjectScanner] = None

    @property
    def scanner(self) -> ProjectScanner:
        """Lazily instantiate ProjectScanner only when scanning is requested."""
        if self._scanner is None:
            self._scanner = ProjectScanner(str(self.store.project_root))
        return self._scanner

    def generate_dna(
        self,
        project_name: str = "",
        problem: str = "",
        solution: str = "",
    ) -> dict:
        """
        Generate the initial project DNA by scanning the project directory.

        Args:
            project_name: Name of the project (auto-detected if empty)
            problem: Problem statement
            solution: Proposed solution approach
        """
        scan_result = self.scanner.scan()

        dna = self.store.read_dna()
        dna["project_name"] = (
            project_name
            or scan_result.get("_project_name_hint", "")
            or self.store.project_root.name
        )
        dna["created_at"] = datetime.now().isoformat()
        dna["last_updated"] = datetime.now().isoformat()
        dna["problem_statement"] = problem
        dna["proposed_solution"] = solution
        dna["tech_stack"] = {
            "languages": scan_result["languages"],
            "frameworks": scan_result["frameworks"],
            "databases": scan_result["databases"],
            "tools": scan_result["tools"],
            "package_managers": scan_result["package_managers"],
            "dependencies": scan_result["dependencies"],
        }
        dna["architecture"] = {
            "pattern": "",
            "description": "",
            "key_files": scan_result["key_files"],
            "directory_structure": scan_result["directory_structure"],
        }
        dna["entry_points"] = scan_result.get("entry_points", [])

        self.store.write_dna(dna)
        return dna

    def update_dna(self, updates: dict) -> dict:
        """
        Update specific fields in the DNA.

        Args:
            updates: Dictionary of updates (supports nested paths).
        """
        dna = self.store.read_dna()
        self._deep_update(dna, updates)
        self.store.write_dna(dna)
        return dna

    def get_dna(self) -> dict:
        """Get the current project DNA."""
        return self.store.read_dna()

    def get_compact_dna(self) -> dict:
        """
        Return a token-light summary of the project DNA.
        Omits the large directory_structure tree and replaces full dependency
        lists with counts so big repos stay under ~300 tokens.
        """
        dna = self.store.read_dna()
        stack = dna.get("tech_stack", {})
        deps = stack.get("dependencies", {})
        arch = dna.get("architecture", {})

        return {
            "project_name": dna.get("project_name", ""),
            "approved_by_user": dna.get("approved_by_user", False),
            "current_phase": dna.get("current_phase", ""),
            "ai_sessions_count": dna.get("ai_sessions_count", 0),
            "problem_statement": dna.get("problem_statement", ""),
            "proposed_solution": dna.get("proposed_solution", ""),
            "tech_stack": {
                "languages": stack.get("languages", []),
                "frameworks": stack.get("frameworks", []),
                "databases": stack.get("databases", []),
                "tools": stack.get("tools", []),
                "package_managers": stack.get("package_managers", []),
                "dependency_counts": {k: len(v) for k, v in deps.items()},
            },
            "architecture": {
                "pattern": arch.get("pattern", ""),
                "description": arch.get("description", ""),
                "key_files": arch.get("key_files", []),
            },
            "guidelines": dna.get("guidelines", []),
            "constraints": dna.get("constraints", []),
            "frozen_paths": dna.get("frozen_paths", []),
        }

    def approve_dna(self) -> dict:
        """Mark the DNA as approved by the user. This locks the baseline."""
        dna = self.store.read_dna()
        dna["approved_by_user"] = True
        dna["approved_at"] = datetime.now().isoformat()
        self.store.write_dna(dna)
        return dna

    def unapprove_dna(self) -> dict:
        """Remove user approval (for re-editing)."""
        dna = self.store.read_dna()
        dna["approved_by_user"] = False
        dna["approved_at"] = None
        self.store.write_dna(dna)
        return dna

    def rescan(self) -> dict:
        """
        Re-scan the project and update tech stack info in the DNA.
        Preserves problem statement, solution, and user-entered data.
        """
        scan_result = self.scanner.scan()
        dna = self.store.read_dna()

        # Update only auto-detected fields
        dna["tech_stack"]["languages"] = scan_result["languages"]
        dna["tech_stack"]["frameworks"] = scan_result["frameworks"]
        dna["tech_stack"]["databases"] = scan_result["databases"]
        dna["tech_stack"]["tools"] = scan_result["tools"]
        dna["tech_stack"]["package_managers"] = scan_result["package_managers"]
        dna["tech_stack"]["dependencies"] = scan_result["dependencies"]
        dna["architecture"]["key_files"] = scan_result["key_files"]
        dna["architecture"]["directory_structure"] = scan_result["directory_structure"]

        self.store.write_dna(dna)
        return dna

    def set_problem(self, problem: str) -> dict:
        """Set or update the problem statement."""
        return self.update_dna({"problem_statement": problem})

    def set_solution(self, solution: str) -> dict:
        """Set or update the proposed solution."""
        return self.update_dna({"proposed_solution": solution})

    def set_architecture(self, pattern: str = "", description: str = "") -> dict:
        """Set or update the architecture details."""
        updates = {}
        if pattern:
            updates.setdefault("architecture", {})["pattern"] = pattern
        if description:
            updates.setdefault("architecture", {})["description"] = description
        return self.update_dna(updates)

    def add_guideline(self, guideline: str) -> dict:
        """Add a project guideline."""
        dna = self.store.read_dna()
        if guideline not in dna.get("guidelines", []):
            dna.setdefault("guidelines", []).append(guideline)
            self.store.write_dna(dna)
        return dna

    def add_constraint(self, constraint: str) -> dict:
        """Add a project constraint."""
        dna = self.store.read_dna()
        if constraint not in dna.get("constraints", []):
            dna.setdefault("constraints", []).append(constraint)
            self.store.write_dna(dna)
        return dna

    def set_phase(self, phase: str) -> dict:
        """Set the current project phase."""
        return self.update_dna({"current_phase": phase})

    def freeze_path(self, path: str) -> dict:
        """Freeze a file or folder path so AIs cannot modify it without unlocking."""
        norm = path.replace("\\", "/").strip()
        if not norm or "\x00" in norm or ".." in norm.split("/"):
            raise ValueError("Invalid path for freeze_path")
        dna = self.store.read_dna()
        frozen = dna.setdefault("frozen_paths", [])
        if norm not in frozen:
            frozen.append(norm)
            self.store.write_dna(dna)
        return dna

    def unfreeze_path(self, path: str) -> dict:
        """Unfreeze a previously frozen file or folder path."""
        dna = self.store.read_dna()
        norm = path.replace("\\", "/").strip()
        frozen = dna.get("frozen_paths", [])
        if norm in frozen:
            dna["frozen_paths"] = [p for p in frozen if p != norm]
            self.store.write_dna(dna)
        return dna

    def _iter_searchable_items(self) -> Iterator[Tuple[str, str]]:
        """Stream searchable records without materializing all items in RAM."""
        dna = self.store.read_dna()
        for g in dna.get("guidelines", []):
            yield ("guideline", g)
        for c in dna.get("constraints", []):
            yield ("constraint", c)
        for d in self.store.read_decisions().get("decisions", []):
            tag = "LOCKED" if d.get("locked") else "open"
            yield ("decision", f"[{tag}][{d['category']}] {d['title']}: {d['description']}")
        for ms in self.store.read_progress().get("milestones", []):
            for t in ms.get("tasks", []):
                yield ("task", f"[{t['status']}] {ms['title']} -> {t['title']} ({t['id']}) {t.get('notes','')}".strip())
        for s in self.store.read_sessions().get("sessions", []):
            yield ("session", f"[{s.get('model','?')}] {s.get('summary','')} {' '.join(s.get('work_done',[]))} {' '.join(s.get('files_modified',[]))}".strip())

    def search_memory(self, query: str, limit: int = 8) -> list:
        """
        Zero-dependency streaming search across decisions, tasks, guidelines,
        constraints, and session history using bounded top-k selection.
        """
        terms = tuple(w.lower() for w in query.split() if len(w) > 1)
        if not terms:
            return []

        limit = max(1, min(limit, 50))
        top = heapq.nlargest(
            limit,
            (
                (sum(1 for term in terms if term in text.lower()), idx, kind, text)
                for idx, (kind, text) in enumerate(self._iter_searchable_items())
                if any(term in text.lower() for term in terms)
            ),
            key=lambda x: (x[0], -x[1]),
        )
        return [{"type": k, "match": txt} for _, _, k, txt in top]

    def _deep_update(self, base: dict, updates: dict):
        """Recursively merge updates into the base dictionary."""
        for key, value in updates.items():
            if isinstance(value, dict) and key in base and isinstance(base[key], dict):
                self._deep_update(base[key], value)
            else:
                base[key] = value
