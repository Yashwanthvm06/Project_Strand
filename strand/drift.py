"""
🧬 Strand DNA — Drift Detection Engine
Detects when an AI is about to deviate from the approved project approach.
Checks proposed changes against locked decisions, tech stack, and architecture.
"""

import hashlib
import json
import os
import re
import subprocess
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from .ports import StrandStorePort
from .decisions import DecisionLock
from .scanner import ProjectScanner


def _norm_rel(path: str) -> str:
    """Normalize a relative path without mangling dotfiles like .env or .github."""
    raw = path.replace("\\", "/").strip()
    while raw.startswith("./"):
        raw = raw[2:]
    return raw.rstrip("/")


class DriftDetector:
    """
    Monitors and detects architectural drift — when an AI tries to change
    something that's been locked or approved by the user.
    """

    __slots__ = ("store", "decisions")
    MAX_DRIFT_EVENTS = 100

    def __init__(self, store: StrandStorePort):
        self.store = store
        self.decisions = DecisionLock(store)

    @staticmethod
    def _finalize_approval(result: dict) -> dict:
        """Keep approval_required and approval_reasons consistent across all drift checks."""
        reasons = [b.get("message", "") for b in result.get("blocks", []) if b.get("message")]
        for w in result.get("warnings", []):
            if w.get("needs_approval") or w.get("type") in (
                "locked_decision_conflict",
                "uncertain_decision_conflict",
            ):
                w["needs_approval"] = True
                if w.get("message"):
                    reasons.append(w["message"])
        result["approval_required"] = bool(reasons)
        result["approval_reasons"] = reasons
        return result

    def _canonical_rel(self, filepath: str) -> str:
        """Resolve absolute or '..'-containing paths relative to project_root."""
        if filepath == "general":
            return "general"
        raw = filepath.replace("\\", "/").strip()
        root = self.store.project_root.resolve()
        cand = Path(raw)
        is_abs = cand.is_absolute() or raw.startswith("/") or (len(raw) > 1 and raw[1] == ":")
        try:
            resolved = cand.resolve() if is_abs else (root / raw).resolve()
            return resolved.relative_to(root).as_posix()
        except (ValueError, OSError):
            return _norm_rel(raw)

    # ── File Change Check ────────────────────────────────────────────

    def check_file_change(
        self,
        filepath: str,
        change_description: str,
        log_event: bool = True,
        dna_override: Optional[dict] = None,
    ) -> dict:
        """
        Check if modifying a file might cause drift.

        Args:
            filepath: Path of the file being changed
            change_description: What's being changed in the file
            dna_override: Optional baseline DNA snapshot (used by CI commit-range audits)
        """
        dna = dna_override if dna_override is not None else self.store.read_dna()
        result = {
            "filepath": filepath,
            "allowed": True,
            "warnings": [],
            "blocks": [],
        }

        # Check if path is in frozen_paths (canonicalized; case-insensitive on Windows)
        norm_path = self._canonical_rel(filepath)
        cmp_path = norm_path.lower() if os.name == "nt" else norm_path
        for frozen in dna.get("frozen_paths", []):
            norm_frozen = _norm_rel(frozen)
            cmp_frozen = norm_frozen.lower() if os.name == "nt" else norm_frozen
            if cmp_path == cmp_frozen or cmp_path.startswith(cmp_frozen + "/"):
                result["blocks"].append({
                    "type": "frozen_path",
                    "message": (
                        f"🚫 BLOCKED: '{filepath}' is inside frozen zone '{frozen}'. "
                        f"Unfreeze with user approval before editing."
                    ),
                })
                result["allowed"] = False
                break

        # Check against locked decisions (conflict vs uncertain vs compatible mention)
        violation_check = self.decisions.check_violation(
            f"Modifying {filepath}: {change_description}"
        )
        result["related_decisions"] = violation_check.get("related_decisions", [])
        result["uncertain_decisions"] = violation_check.get("uncertain_decisions", [])
        if violation_check["has_violations"]:
            for v in violation_check["violations"]:
                result["warnings"].append({
                    "type": "locked_decision_conflict",
                    "decision_id": v["decision_id"],
                    "decision_title": v["decision_title"],
                    "confidence": v.get("confidence", "medium"),
                    "reason": v.get("reason", ""),
                    "needs_approval": True,
                    "message": (
                        f"This change may conflict with locked decision: "
                        f"{v['decision_title']} ({v.get('reason', '')})"
                    ),
                })
        for u in result["uncertain_decisions"]:
            result["warnings"].append({
                "type": "uncertain_decision_conflict",
                "decision_id": u["decision_id"],
                "decision_title": u["decision_title"],
                "confidence": u.get("confidence", "medium"),
                "needs_approval": True,
                "message": (
                    f"⚠️ Uncertain impact on '{u['decision_title']}': {u.get('reason', '')}"
                ),
            })

        # Surface unresolved/blocked tasks mentioning this file or module
        if filepath != "general":
            related_tasks = self._find_related_tasks(norm_path)
            if related_tasks:
                result["related_tasks"] = related_tasks
                for rt in related_tasks[:3]:
                    if rt.get("status") == "blocked":
                        result["warnings"].append({
                            "type": "related_blocked_task",
                            "message": f"⚠️ Related task [{rt['id']}] '{rt['title']}' is currently blocked.",
                        })

        # Check if it's a key architectural file
        key_files = dna.get("architecture", {}).get("key_files", [])
        filename = Path(filepath).name
        if filename in key_files:
            result["warnings"].append({
                "type": "key_file_modification",
                "message": (
                    f"⚠️ '{filename}' is a KEY ARCHITECTURAL FILE. "
                    f"Modifications require extra caution."
                ),
            })

        # Check if it's a config file that affects the whole project
        config_files = {
            "package.json", "tsconfig.json", "pyproject.toml",
            "requirements.txt", "Cargo.toml", "go.mod",
            "docker-compose.yml", "docker-compose.yaml", "Dockerfile",
            "next.config.js", "next.config.mjs", "next.config.ts",
            "vite.config.ts", "vite.config.js", "angular.json",
        }
        if filename in config_files:
            result["warnings"].append({
                "type": "config_file_modification",
                "message": (
                    f"⚠️ '{filename}' is a project configuration file. "
                    f"Changes here affect the entire project."
                ),
            })

        # Check locked SHA-256 spans inside this file even outside Git
        if filepath != "general":
            span_check = self.check_span_locks(target_path=norm_path)
            result["blocks"].extend(span_check.get("blocks", []))
            result["warnings"].extend(span_check.get("warnings", []))
            if not span_check.get("allowed", True):
                result["allowed"] = False

        self._finalize_approval(result)

        # Log the event
        if log_event:
            severity = "warning" if result["warnings"] else "info"
            if result["blocks"]:
                severity = "critical"
            self._log_drift_event("file_change", result, severity)

        return result

    # ── Dependency Change Check ──────────────────────────────────────

    def check_dependency_change(
        self,
        action: str,
        package_name: str,
        ecosystem: Optional[str] = None,
        log_event: bool = True,
    ) -> dict:
        """
        Check if adding/removing a dependency violates locked decisions.

        Args:
            action: "add" or "remove"
            package_name: Name of the package
            ecosystem: "node", "python", "rust", etc.
        """
        dna = self.store.read_dna()
        result = {
            "action": action,
            "package": package_name,
            "ecosystem": ecosystem,
            "allowed": True,
            "warnings": [],
            "blocks": [],
        }

        # Run dependency checks whenever ANY decision is locked OR project DNA is approved
        any_locked = self.decisions.list_decisions(locked_only=True)

        if any_locked or dna.get("approved_by_user"):
            if action == "add":
                pkg_rule = self.decisions.check_package_rule(package_name, action="add")
                allowed_dec_ids = set(pkg_rule.get("allowed_decision_ids", []))
                for d_hit in pkg_rule.get("denied_by", []):
                    result["blocks"].append({
                        "type": "decision_deny_packages",
                        "decision_id": d_hit["decision_id"],
                        "message": (
                            f"🚫 BLOCKED: '{package_name}' is explicitly denied by locked decision "
                            f"'{d_hit['decision_title']}' ({d_hit['reason']})."
                        ),
                    })
                    result["allowed"] = False

                result["warnings"].append({
                    "type": "new_dependency_while_locked",
                    "message": (
                        f"⚠️ Adding new dependency '{package_name}' while "
                        f"project decisions or stack are LOCKED. Verify this doesn't "
                        f"conflict with locked decisions."
                    ),
                })

                # Check if the new package is a competing framework or database
                tech = dna.get("tech_stack", {})
                current_stack = (
                    tech.get("frameworks", [])
                    + tech.get("databases", [])
                    + tech.get("tools", [])
                )
                competing = self._check_competing_framework(
                    package_name, current_stack
                )
                if competing and not allowed_dec_ids:
                    result["blocks"].append({
                        "type": "competing_framework",
                        "message": (
                            f"🚫 BLOCKED: '{package_name}' appears to be a "
                            f"competing alternative to '{competing}' which is "
                            f"already in the approved stack."
                        ),
                    })
                    result["allowed"] = False

                # Also check against locked decisions (e.g. 'NOT MongoDB', SQLite vs PostgreSQL)
                raw_pkg = package_name.strip().lower()
                if raw_pkg.startswith("@"):
                    pkg_parts = raw_pkg.split("@")
                    base_pkg = "@" + pkg_parts[1] if len(pkg_parts) >= 2 else raw_pkg
                else:
                    base_pkg = re.split(r"[=<>~!\[\s;@]", raw_pkg, maxsplit=1)[0]
                dep_viol = self.decisions.check_violation(f"add dependency {base_pkg}")
                for v in dep_viol.get("violations", []):
                    if v.get("classification") == "conflict" and v.get("decision_id") not in allowed_dec_ids:
                        result["blocks"].append({
                            "type": "decision_dependency_conflict",
                            "decision_id": v["decision_id"],
                            "message": (
                                f"🚫 BLOCKED: '{package_name}' conflicts with locked decision "
                                f"'{v['decision_title']}' ({v.get('reason', '')})."
                            ),
                        })
                        result["allowed"] = False

            elif action == "remove":
                deps_map = dna.get("tech_stack", {}).get("dependencies", {})
                if ecosystem:
                    current_deps = deps_map.get(ecosystem, [])
                else:
                    current_deps = [d for dep_list in deps_map.values() for d in dep_list]
                if package_name in current_deps:
                    result["blocks"].append({
                        "type": "removing_approved_dependency",
                        "message": (
                            f"🚫 BLOCKED: '{package_name}' is part of the "
                            f"approved tech stack. Cannot remove without "
                            f"user approval."
                        ),
                    })
                    result["allowed"] = False

        self._finalize_approval(result)

        if log_event:
            severity = "info"
            if result["warnings"]:
                severity = "warning"
            if result["blocks"]:
                severity = "critical"
            self._log_drift_event("dependency_change", result, severity)

        return result

    # ── Architecture Change Check ────────────────────────────────────

    def check_architecture_change(
        self,
        change_type: str,
        description: str,
    ) -> dict:
        """
        Check if an architectural change is allowed.

        Args:
            change_type: Type of change (restructure, refactor, new_pattern, etc.)
            description: What's being changed
        """
        dna = self.store.read_dna()
        result = {
            "change_type": change_type,
            "description": description,
            "allowed": True,
            "warnings": [],
            "blocks": [],
        }

        # Check all locked decisions AND approved tech stack concepts
        all_locked = self.decisions.list_decisions(locked_only=True)
        stack_conflicts = []
        if dna.get("approved_by_user"):
            tech = dna.get("tech_stack", {})
            stack_items = (
                tech.get("languages", [])
                + tech.get("frameworks", [])
                + tech.get("databases", [])
                + tech.get("tools", [])
            )
            stack_conflicts = self.decisions.check_stack_conflict(description, stack_items)

        if all_locked or stack_conflicts:
            violation = self.decisions.check_violation(description, "architecture")
            result["related_decisions"] = violation.get("related_decisions", [])
            result["uncertain_decisions"] = violation.get("uncertain_decisions", [])
            combined_violations = list(violation.get("violations", [])) + stack_conflicts
            if combined_violations:
                result["blocks"].append({
                    "type": "architecture_violation",
                    "message": (
                        f"🚫 BLOCKED: This architectural change conflicts "
                        f"with {len(combined_violations)} locked rule(s)."
                    ),
                    "conflicting_decisions": [
                        v["decision_title"] for v in combined_violations
                    ],
                })
                result["allowed"] = False
            elif result["uncertain_decisions"]:
                for u in result["uncertain_decisions"]:
                    result["warnings"].append({
                        "type": "uncertain_decision_conflict",
                        "decision_id": u["decision_id"],
                        "decision_title": u["decision_title"],
                        "confidence": u.get("confidence", "medium"),
                        "needs_approval": True,
                        "message": f"⚠️ Uncertain impact on '{u['decision_title']}': {u.get('reason', '')}",
                    })
            else:
                result["warnings"].append({
                    "type": "architecture_caution",
                    "message": (
                        "⚠️ Locked decisions exist. This change doesn't directly conflict, "
                        "but proceed with caution."
                    ),
                })

        # Check if DNA is approved
        if dna.get("approved_by_user"):
            result["warnings"].append({
                "type": "dna_approved",
                "message": (
                    "⚠️ Project DNA has been approved by the user. "
                    "Major architectural changes should be discussed first."
                ),
            })

        self._finalize_approval(result)
        severity = "critical" if result["blocks"] else "warning"
        self._log_drift_event("architecture_change", result, severity)

        return result

    # ── Git & CI-Range Drift Audit ───────────────────────────────────

    def _read_git_json(self, root: str, git_ref: str, rel_path: str) -> Optional[dict]:
        """Read and parse a JSON file stored at a specific Git ref/commit."""
        try:
            proc = subprocess.run(
                ["git", "show", f"{git_ref}:{rel_path}"],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
            if proc.returncode != 0:
                return None
            obj = json.loads(proc.stdout)
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None

    def audit_git_range(
        self,
        base_ref: str = "",
        head_ref: str = "HEAD",
        allow_governance_updates: bool = False,
    ) -> dict:
        """
        CI-side commit-range governance audit (catches edits committed with --no-verify).
        Evaluates frozen_paths & locked_spans against the BASE commit snapshot so
        working-tree tampering cannot hide code edits even if allow_governance_updates=True.
        """
        root = str(self.store.project_root)
        result = {
            "is_git_repo": False,
            "allowed": True,
            "base_ref": base_ref,
            "head_ref": head_ref,
            "modified_files": [],
            "warnings": [],
            "blocks": [],
        }
        try:
            rev = subprocess.run(
                ["git", "rev-parse", "--verify", head_ref],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            result["warnings"].append({"type": "git_unavailable", "message": "⚠️ Git CLI not available."})
            return result
        if rev.returncode != 0:
            result["warnings"].append({"type": "not_a_git_repo", "message": "⚠️ Not a Git repo or invalid head_ref."})
            return result

        result["is_git_repo"] = True
        resolved_base = base_ref
        if not resolved_base:
            p1 = subprocess.run(
                ["git", "rev-parse", "--verify", f"{head_ref}~1"],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
            if p1.returncode == 0:
                resolved_base = f"{head_ref}~1"

        if resolved_base:
            diff_cmd = ["git", "diff", "--name-status", f"{resolved_base}..{head_ref}"]
        else:
            diff_cmd = ["git", "diff-tree", "--root", "--no-commit-id", "--name-status", "-r", head_ref]
        proc = subprocess.run(
            diff_cmd,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        raw_lines = proc.stdout.splitlines() if proc.returncode == 0 else []

        # Use baseline DNA snapshot from resolved_base (immune to working-tree/HEAD tampering)
        base_dna = self._read_git_json(root, resolved_base, ".strand/project_dna.json") if resolved_base else None
        effective_dna = base_dna if base_dna is not None else self.store.read_dna()

        if resolved_base and not allow_governance_updates:
            result["blocks"].extend(
                self._check_git_ref_strand_tamper(root, raw_lines, resolved_base, head_ref)
            )

        changed_files = []
        deleted_files = set()
        for line in raw_lines:
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            st_code = parts[0].strip()
            if st_code.startswith(("R", "C")) and len(parts) >= 3:
                old_p = _norm_rel(parts[1].strip('"'))
                new_p = _norm_rel(parts[2].strip('"'))
                if st_code.startswith("R") and not old_p.lower().startswith(".strand"):
                    changed_files.append(old_p)
                    deleted_files.add(old_p)
                if not new_p.lower().startswith(".strand"):
                    changed_files.append(new_p)
            else:
                p = _norm_rel(parts[-1].strip('"'))
                if not p.lower().startswith(".strand"):
                    changed_files.append(p)
                    if st_code.startswith("D"):
                        deleted_files.add(p)

        result["modified_files"] = changed_files

        # Protect CI workflow & CODEOWNERS enforcement infrastructure itself
        if not allow_governance_updates:
            for cf in changed_files:
                cf_low = cf.lower()
                if cf_low.startswith(".github/workflows/") or cf_low == ".github/codeowners":
                    result["blocks"].append({
                        "type": "governance_infra_modified",
                        "message": (
                            f"🚫 BLOCKED: CI/governance enforcement file '{cf}' was modified without "
                            "allow_governance_updates."
                        ),
                    })

        for filepath in changed_files:
            fc = self.check_file_change(
                filepath, "ci_range_audit commit edit", log_event=False, dna_override=effective_dna
            )
            result["warnings"].extend(fc.get("warnings", []))
            result["blocks"].extend(b for b in fc.get("blocks", []) if b.get("type") == "frozen_path")

        # Check manifest diffs over the commit range
        dep_files = [
            f for f in changed_files
            if Path(f).name in ("package.json", "requirements.txt", "pyproject.toml")
        ]
        for dep_file in dep_files:
            if resolved_base:
                dcmd = ["git", "diff", "--unified=0", f"{resolved_base}..{head_ref}", "--", dep_file]
            else:
                dcmd = ["git", "show", "--unified=0", "--format=", head_ref, "--", dep_file]
            dproc = subprocess.run(
                dcmd, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5
            )
            if dproc.returncode == 0:
                self._audit_manifest_diff_lines(Path(dep_file).name, dproc.stdout.splitlines(), result)

        # Verify all locked spans directly from git show <head_ref>:<rel> against baseline DNA
        span_check = self.check_span_locks(
            from_index=True,
            deleted_paths=deleted_files,
            git_ref=head_ref,
            dna_override=effective_dna,
        )
        seen_b = {(b.get("type"), b.get("message")) for b in result["blocks"]}
        for b in span_check.get("blocks", []):
            key = (b.get("type"), b.get("message"))
            if key not in seen_b:
                result["blocks"].append(b)
                seen_b.add(key)
        result["warnings"].extend(span_check.get("warnings", []))

        # Check for shadow-function reroutes / dropped calls to locked spans
        if resolved_base:
            diff_full_cmd = ["git", "diff", "--unified=0", f"{resolved_base}..{head_ref}"]
            diff_full = subprocess.run(
                diff_full_cmd, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5
            )
            if diff_full.returncode == 0:
                for b in self._check_shadow_span_reroutes(effective_dna, diff_full.stdout.splitlines()):
                    key = (b.get("type"), b.get("message"))
                    if key not in seen_b:
                        result["blocks"].append(b)
                        seen_b.add(key)

        if result["blocks"]:
            result["allowed"] = False
        self._finalize_approval(result)
        severity = "critical" if result["blocks"] else ("warning" if result["warnings"] else "info")
        self._log_drift_event("ci_range_audit", result, severity)
        return result

    def _audit_manifest_diff_lines(self, fname: str, diff_lines: list, result: dict) -> None:
        ecosystem = "node" if fname == "package.json" else "python"
        removed_pkgs = set()
        added_pkgs = []
        for diff_line in diff_lines:
            if diff_line.startswith("---") or diff_line.startswith("+++"):
                continue
            is_add = diff_line.startswith("+")
            is_rem = diff_line.startswith("-")
            if not (is_add or is_rem):
                continue
            raw = diff_line[1:].strip()
            pkg_name = None
            if fname == "package.json":
                m = re.match(r'^"([^"]+)":\s*"', raw)
                if m and m.group(1) not in ("name", "version", "description", "scripts"):
                    pkg_name = m.group(1)
            elif fname == "pyproject.toml":
                m = re.match(r'^["\']([A-Za-z0-9_.\-]+)', raw)
                if m:
                    pkg_name = m.group(1)
            else:
                if raw and not raw.startswith("#"):
                    pkg_name = re.split(r"[=<>~!\[ ]", raw)[0].strip()

            if pkg_name:
                if is_rem:
                    removed_pkgs.add(pkg_name)
                else:
                    added_pkgs.append(pkg_name)

        for pkg_name in added_pkgs:
            if pkg_name not in removed_pkgs:
                dc = self.check_dependency_change("add", pkg_name, ecosystem, log_event=False)
                result["warnings"].extend(dc.get("warnings", []))
                result["blocks"].extend(dc.get("blocks", []))

        for pkg_name in (removed_pkgs - set(added_pkgs)):
            dc = self.check_dependency_change("remove", pkg_name, ecosystem, log_event=False)
            result["warnings"].extend(dc.get("warnings", []))
            result["blocks"].extend(dc.get("blocks", []))

    def audit_git_changes(self, staged_only: bool = False) -> dict:
        """
        Inspect Git changes to catch drift:
          - staged_only=False (default): working tree + untracked (-uall)
          - staged_only=True (pre-commit hook): staged index only (git diff --cached & git show :<path>)
        """
        root = str(self.store.project_root)
        result = {
            "is_git_repo": False,
            "allowed": True,
            "modified_files": [],
            "warnings": [],
            "blocks": [],
        }

        try:
            cmd = (
                ["git", "diff", "--cached", "--name-status"]
                if staged_only
                else ["git", "status", "--porcelain", "-uall"]
            )
            status_proc = subprocess.run(
                cmd,
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            result["warnings"].append({
                "type": "git_unavailable",
                "message": "⚠️ Git CLI not available for post-edit audit.",
            })
            return result

        if status_proc.returncode != 0:
            result["warnings"].append({
                "type": "not_a_git_repo",
                "message": "⚠️ Project is not a Git repository; ran span-lock check only.",
            })
            span_check = self.check_span_locks()
            result["blocks"].extend(span_check.get("blocks", []))
            if result["blocks"]:
                result["allowed"] = False
            return result

        result["is_git_repo"] = True
        raw_lines = status_proc.stdout.splitlines()

        has_head = True
        if staged_only:
            head_chk = subprocess.run(
                ["git", "rev-parse", "--verify", "HEAD"],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
            has_head = head_chk.returncode == 0
            # In pre-commit mode, block staged removal/corruption of Strand governance files
            if has_head:
                tamper_blocks = self._check_staged_strand_tamper(root, raw_lines)
                if tamper_blocks:
                    result["blocks"].extend(tamper_blocks)

        changed_files = []
        deleted_files = set()
        for line in raw_lines:
            if staged_only:
                parts = line.split("\t")
                if len(parts) >= 2:
                    st_code = parts[0].strip()
                    if st_code.startswith(("R", "C")) and len(parts) >= 3:
                        old_path = _norm_rel(parts[1].strip('"'))
                        new_path = _norm_rel(parts[2].strip('"'))
                        if st_code.startswith("R") and not old_path.lower().startswith(".strand"):
                            changed_files.append(old_path)
                            deleted_files.add(old_path)
                        if not new_path.lower().startswith(".strand"):
                            changed_files.append(new_path)
                    else:
                        path = _norm_rel(parts[-1].strip('"'))
                        if not path.lower().startswith(".strand"):
                            changed_files.append(path)
                            if st_code.startswith("D"):
                                deleted_files.add(path)
            else:
                if len(line) > 3:
                    path = line[3:].strip().strip('"')
                    if " -> " in path:
                        old_p, new_p = path.split(" -> ", 1)
                        old_norm = _norm_rel(old_p.strip().strip('"'))
                        new_norm = _norm_rel(new_p.strip().strip('"'))
                        if not old_norm.lower().startswith(".strand"):
                            changed_files.append(old_norm)
                        if not new_norm.lower().startswith(".strand"):
                            changed_files.append(new_norm)
                    else:
                        norm_p = _norm_rel(path)
                        if not norm_p.lower().startswith(".strand"):
                            changed_files.append(norm_p)

        # Deduplicate while preserving order
        seen_cf = set()
        deduped_cf = []
        for f in changed_files:
            kf = f.lower() if os.name == "nt" else f
            if kf not in seen_cf:
                seen_cf.add(kf)
                deduped_cf.append(f)
        changed_files = deduped_cf

        result["modified_files"] = changed_files
        if not changed_files:
            if result["blocks"]:
                result["allowed"] = False
                self._log_drift_event("git_audit", result, "critical")
            return result

        # Check modified files against key/config files & locked decisions
        for filepath in changed_files:
            fc = self.check_file_change(filepath, "git_audit uncommitted edit", log_event=False)
            result["warnings"].extend(fc.get("warnings", []))
            if not staged_only:
                result["blocks"].extend(fc.get("blocks", []))
            elif has_head:
                # For initial root commit bootstrap (no HEAD), skip frozen_path block so baseline can be committed
                result["blocks"].extend(b for b in fc.get("blocks", []) if b.get("type") == "frozen_path")

        # Inspect added & removed dependencies in manifests
        dep_files = [
            f for f in changed_files
            if Path(f).name in ("package.json", "requirements.txt", "pyproject.toml")
        ]
        for dep_file in dep_files:
            diff_cmd = (
                ["git", "diff", "--cached", "--unified=0", "--", dep_file]
                if staged_only
                else ["git", "diff", "HEAD", "--unified=0", "--", dep_file]
            )
            diff_proc = subprocess.run(
                diff_cmd,
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
            if diff_proc.returncode != 0:
                continue

            fname = Path(dep_file).name
            ecosystem = "node" if fname == "package.json" else "python"
            removed_pkgs = set()
            added_pkgs = []
            for diff_line in diff_proc.stdout.splitlines():
                if diff_line.startswith("---") or diff_line.startswith("+++"):
                    continue
                is_add = diff_line.startswith("+")
                is_rem = diff_line.startswith("-")
                if not (is_add or is_rem):
                    continue
                raw = diff_line[1:].strip()
                pkg_name = None
                if fname == "package.json":
                    m = re.match(r'^"([^"]+)":\s*"', raw)
                    if m and m.group(1) not in ("name", "version", "description", "scripts"):
                        pkg_name = m.group(1)
                elif fname == "pyproject.toml":
                    m = re.match(r'^["\']([A-Za-z0-9_.\-]+)', raw)
                    if m:
                        pkg_name = m.group(1)
                else:
                    if raw and not raw.startswith("#"):
                        pkg_name = re.split(r"[=<>~!\[ ]", raw)[0].strip()

                if pkg_name:
                    if is_rem:
                        removed_pkgs.add(pkg_name)
                    else:
                        added_pkgs.append(pkg_name)

            # Ignore packages that were only re-formatted (e.g. trailing comma added)
            for pkg_name in added_pkgs:
                if pkg_name in removed_pkgs:
                    continue
                dep_check = self.check_dependency_change("add", pkg_name, ecosystem, log_event=False)
                result["warnings"].extend(dep_check.get("warnings", []))
                result["blocks"].extend(dep_check.get("blocks", []))

            # Check removed approved dependencies
            for pkg_name in (removed_pkgs - set(added_pkgs)):
                dep_check = self.check_dependency_change("remove", pkg_name, ecosystem, log_event=False)
                result["warnings"].extend(dep_check.get("warnings", []))
                result["blocks"].extend(dep_check.get("blocks", []))

        # Verify any SHA-256 locked code spans (from git index when staged_only=True)
        span_check = self.check_span_locks(
            from_index=staged_only,
            deleted_paths=deleted_files if staged_only else None,
        )
        seen_blocks = {(b.get("type"), b.get("message")) for b in result["blocks"]}
        for b in span_check.get("blocks", []):
            key = (b.get("type"), b.get("message"))
            if key not in seen_blocks:
                result["blocks"].append(b)
                seen_blocks.add(key)
        result["warnings"].extend(span_check.get("warnings", []))

        if result["blocks"]:
            result["allowed"] = False
        elif not staged_only or has_head:
            # Check for shadow-function reroutes / dropped call-sites to locked spans
            diff_all_cmd = (
                ["git", "diff", "--cached", "--unified=0"]
                if staged_only
                else ["git", "diff", "HEAD", "--unified=0"]
            )
            diff_all = subprocess.run(
                diff_all_cmd, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5
            )
            if diff_all.returncode == 0:
                for b in self._check_shadow_span_reroutes(self.store.read_dna(), diff_all.stdout.splitlines()):
                    key = (b.get("type"), b.get("message"))
                    if key not in seen_blocks:
                        result["blocks"].append(b)
                        seen_blocks.add(key)

        if result["blocks"]:
            result["allowed"] = False
        self._finalize_approval(result)

        severity = "critical" if result["blocks"] else ("warning" if result["warnings"] else "info")
        self._log_drift_event("git_audit", result, severity)
        return result

    def _check_shadow_span_reroutes(self, dna: dict, diff_lines: list) -> list:
        """Detect diffs that drop call/import references to a locked span or add shadow siblings (e.g. fn_v2)."""
        spans = dna.get("locked_spans", [])
        if not spans or not diff_lines:
            return []
        leaves = []
        for s in spans:
            sym = s.get("symbol", "")
            leaf = sym.split(".")[-1].strip()
            if len(leaf) >= 3 and not any(c.isdigit() and "-" in sym for c in sym):
                leaves.append((s.get("path", ""), leaf))
        if not leaves:
            return []

        removed_by_file = {}
        added_by_file = {}
        cur_file = ""
        for ln in diff_lines:
            if ln.startswith("--- a/"):
                cur_file = _norm_rel(ln[6:].strip())
            elif ln.startswith("+++ b/"):
                cur_file = _norm_rel(ln[6:].strip())
            elif ln.startswith("-") and not ln.startswith("---"):
                removed_by_file.setdefault(cur_file, []).append(ln[1:])
            elif ln.startswith("+") and not ln.startswith("+++"):
                added_by_file.setdefault(cur_file, []).append(ln[1:])

        blocks = []
        for span_path, leaf in leaves:
            pat_exact = re.compile(rf"\b{re.escape(leaf)}\b")
            pat_shadow = re.compile(rf"\b{re.escape(leaf)}_[A-Za-z0-9_]+\b")
            dropped_in = []
            shadow_defs = []

            for fpath, rem_lines in removed_by_file.items():
                if not fpath or fpath.lower().startswith(".strand"):
                    continue
                add_lines = added_by_file.get(fpath, [])
                rem_has = any(pat_exact.search(l) for l in rem_lines)
                add_has_exact = any(pat_exact.search(l) for l in add_lines)
                if rem_has and not add_has_exact and fpath != _norm_rel(span_path):
                    dropped_in.append(fpath)

            for fpath, add_lines in added_by_file.items():
                for l in add_lines:
                    m = pat_shadow.search(l)
                    if m and any(kw in l for kw in ("def ", "function ", "fn ", "func ", "const ", "(")):
                        shadow_defs.append(f"{fpath}:{m.group(0)}")

            if dropped_in or (shadow_defs and dropped_in):
                msg_parts = []
                if dropped_in:
                    msg_parts.append(f"callers dropped reference(s) in {', '.join(dropped_in[:3])}")
                if shadow_defs:
                    msg_parts.append(f"shadow candidate(s) {', '.join(shadow_defs[:2])}")
                blocks.append({
                    "type": "shadow_bypass_risk",
                    "message": (
                        f"🚫 BLOCKED: Possible shadow bypass of locked span '{span_path}:{leaf}' "
                        f"({'; '.join(msg_parts)})."
                    ),
                })
        return blocks

    def _check_staged_strand_tamper(self, root: str, staged_lines: list) -> list:
        """Block commits that delete/corrupt .strand/ locks or decisions compared to HEAD."""
        head_proc = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        if head_proc.returncode != 0:
            return []
        return self._check_git_ref_strand_tamper(root, staged_lines, "HEAD", "")

    def _check_git_ref_strand_tamper(
        self, root: str, diff_lines: list, base_ref: str, target_ref: str
    ) -> list:
        """Compare base_ref vs target_ref ('' = staged index) for .strand/ governance lock tampering."""
        blocks = []
        guarded = {".strand/project_dna.json", ".strand/decisions.json"}
        for line in diff_lines:
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            st_code = parts[0].strip()
            checks = []
            if st_code.startswith(("R", "C")) and len(parts) >= 3:
                checks.append((_norm_rel(parts[1].strip('"')), st_code.startswith("R")))
                checks.append((_norm_rel(parts[2].strip('"')), False))
            else:
                checks.append((_norm_rel(parts[-1].strip('"')), st_code.startswith("D")))

            for rel, is_deleted in checks:
                if rel.lower() not in guarded:
                    continue
                head_show = subprocess.run(
                    ["git", "show", f"{base_ref}:{rel}"],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5,
                )
                if head_show.returncode != 0:
                    continue
                if is_deleted:
                    blocks.append({
                        "type": "governance_tamper",
                        "message": f"🚫 BLOCKED: Deletion of '{rel}' removes Strand governance state.",
                    })
                    continue
                idx_spec = f"{target_ref}:{rel}" if target_ref else f":{rel}"
                idx_show = subprocess.run(
                    ["git", "show", idx_spec],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5,
                )
                if idx_show.returncode != 0:
                    blocks.append({
                        "type": "governance_tamper",
                        "message": f"🚫 BLOCKED: Unable to read '{rel}' for governance verification.",
                    })
                    continue
                try:
                    old_obj = json.loads(head_show.stdout)
                    new_obj = json.loads(idx_show.stdout)
                except json.JSONDecodeError:
                    blocks.append({
                        "type": "governance_tamper",
                        "message": f"🚫 BLOCKED: '{rel}' is invalid JSON.",
                    })
                    continue

                if rel.lower().endswith("project_dna.json"):
                    if old_obj.get("approved_by_user") and not new_obj.get("approved_by_user"):
                        blocks.append({
                            "type": "governance_tamper",
                            "message": "🚫 BLOCKED: '.strand/project_dna.json' clears approved_by_user.",
                        })
                    old_f = {_norm_rel(p) for p in old_obj.get("frozen_paths", []) if isinstance(p, str)}
                    new_f = {_norm_rel(p) for p in new_obj.get("frozen_paths", []) if isinstance(p, str)}
                    if os.name == "nt":
                        old_map = {p.lower(): p for p in old_f}
                        new_set = {p.lower() for p in new_f}
                        dropped_f = sorted(v for k, v in old_map.items() if k not in new_set)
                    else:
                        dropped_f = sorted(old_f - new_f)
                    if dropped_f:
                        blocks.append({
                            "type": "governance_tamper",
                            "message": (
                                f"🚫 BLOCKED: '.strand/project_dna.json' removes frozen_paths: {', '.join(dropped_f)}. "
                                "User-approved override required for deliberate lock removal."
                            ),
                        })
                    old_s = {
                        (s.get("path"), s.get("symbol")): s.get("sha256")
                        for s in old_obj.get("locked_spans", [])
                        if isinstance(s, dict)
                    }
                    new_s = {
                        (s.get("path"), s.get("symbol")): s.get("sha256")
                        for s in new_obj.get("locked_spans", [])
                        if isinstance(s, dict)
                    }
                    dropped_s = sorted(f"{p}:{sym}" for (p, sym), dig in old_s.items() if new_s.get((p, sym)) != dig)
                    if dropped_s:
                        blocks.append({
                            "type": "governance_tamper",
                            "message": (
                                f"🚫 BLOCKED: '.strand/project_dna.json' alters locked_spans: {', '.join(dropped_s)}. "
                                "User-approved override required for deliberate lock removal."
                            ),
                        })
                elif rel.lower().endswith("decisions.json"):
                    old_d = {
                        d["id"]
                        for d in old_obj.get("decisions", [])
                        if isinstance(d, dict) and d.get("locked") and "id" in d
                    }
                    new_d = {
                        d["id"]
                        for d in new_obj.get("decisions", [])
                        if isinstance(d, dict) and d.get("locked") and "id" in d
                    }
                    dropped_d = sorted(old_d - new_d)
                    if dropped_d:
                        blocks.append({
                            "type": "governance_tamper",
                            "message": (
                                f"🚫 BLOCKED: '.strand/decisions.json' unlocks or deletes locked decisions: {', '.join(dropped_d)}. "
                                "User-approved override required for deliberate unlock."
                            ),
                        })
        return blocks

    def check_span_locks(
        self,
        target_path: Optional[str] = None,
        from_index: bool = False,
        deleted_paths: Optional[set] = None,
        git_ref: str = "",
        dna_override: Optional[dict] = None,
    ) -> dict:
        """Verify SHA-256 hashes of locked functions/spans (disk, git index, or Serena bridge)."""
        from .dna import DNAGenerator

        dna = dna_override if dna_override is not None else self.store.read_dna()
        spans = dna.get("locked_spans", [])
        if target_path:
            norm_target = self._canonical_rel(target_path)
            cmp_target = norm_target.lower() if os.name == "nt" else norm_target
            spans = [
                s for s in spans
                if (_norm_rel(s["path"]).lower() if os.name == "nt" else _norm_rel(s["path"])) == cmp_target
            ]
        result = {"allowed": True, "warnings": [], "blocks": []}
        if not spans:
            return result

        gen = DNAGenerator(self.store)
        root = str(self.store.project_root)
        cmp_deleted = {
            (_norm_rel(p).lower() if os.name == "nt" else _norm_rel(p))
            for p in (deleted_paths or set())
        }
        bridge = None
        if any(s.get("resolver") == "serena_bridge_lsp" for s in spans):
            try:
                from .serena_bridge import SerenaBridge
                bridge = SerenaBridge.from_env(self.store.project_root)
            except Exception:
                bridge = None

        try:
            if bridge is not None:
                bridge.__enter__()
            for span in spans:
                rel = _norm_rel(span["path"])
                cmp_rel = rel.lower() if os.name == "nt" else rel
                fpath = self.store.project_root / rel
                content_override = None

                if from_index:
                    if cmp_rel in cmp_deleted:
                        result["blocks"].append({
                            "type": "locked_span_missing",
                            "message": f"🚫 BLOCKED: Staged deletion or rename of '{span['path']}' removes locked span '{span['symbol']}'.",
                        })
                        continue
                    obj_spec = f"{git_ref}:{rel}" if git_ref else f":{rel}"
                    show_proc = subprocess.run(
                        ["git", "show", obj_spec],
                        cwd=root,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=5,
                    )
                    if show_proc.returncode == 0:
                        content_override = show_proc.stdout
                    else:
                        result["blocks"].append({
                            "type": "locked_span_missing",
                            "message": f"🚫 BLOCKED: Locked span file '{span['path']}' is missing from the staged Git index.",
                        })
                        continue
                elif not fpath.is_file():
                    result["blocks"].append({
                        "type": "locked_span_missing",
                        "message": f"🚫 BLOCKED: File '{span['path']}' containing locked span '{span['symbol']}' is missing.",
                    })
                    continue

                snippet = None
                try:
                    snippet = gen._extract_span_text(fpath, span["symbol"], content_override=content_override)
                except ValueError:
                    if span.get("resolver") in ("serena_bridge_lsp", "serena_lsp"):
                        if bridge is not None and not from_index:
                            try:
                                fetched = bridge.find_symbol_body(rel, span["symbol"])
                                if fetched is not None:
                                    snippet = fetched[0]
                            except Exception:
                                snippet = None
                        if snippet is None:
                            result["warnings"].append({
                                "type": "serena_bridge_required",
                                "message": (
                                    f"⚠️ Locked span '{span['path']}:{span['symbol']}' uses {span.get('resolver')} "
                                    f"for an unsupported local extension; set STRAND_SERENA_CMD to verify."
                                ),
                            })
                            continue
                    else:
                        result["blocks"].append({
                            "type": "locked_span_deleted",
                            "message": f"🚫 BLOCKED: Locked span '{span['path']}:{span['symbol']}' was deleted or renamed.",
                        })
                        continue

                digest = hashlib.sha256(snippet.encode("utf-8")).hexdigest()
                if digest != span["sha256"]:
                    canon_expected = span.get("canonical_sha256")
                    if canon_expected and DNAGenerator._canonical_sha256(snippet) == canon_expected:
                        result["warnings"].append({
                            "type": "locked_span_whitespace_changed",
                            "message": (
                                f"⚠️ Locked span '{span['path']}:{span['symbol']}' has trailing-space/blank-line "
                                f"formatting changes (canonical hash matches)."
                            ),
                        })
                    else:
                        result["blocks"].append({
                            "type": "locked_span_modified",
                            "message": (
                                f"🚫 BLOCKED: Locked span '{span['path']}:{span['symbol']}' "
                                f"was modified (SHA-256 mismatch)."
                            ),
                        })
        finally:
            if bridge is not None:
                bridge.close()

        if result["blocks"]:
            result["allowed"] = False
        return result

    # ── Serena LSP Symbol-Change Gate ────────────────────────────────

    def check_symbol_change(
        self,
        filepath: str,
        name_path: str,
        operation: str = "replace",
        referencing_paths: Optional[list] = None,
        intent: str = "",
    ) -> dict:
        """
        Pre-edit gate designed for Serena LSP hooks (replace_symbol_body,
        rename_symbol, insert_before_symbol, insert_after_symbol).
        """
        dna = self.store.read_dna()
        norm_file = self._canonical_rel(filepath)
        cmp_file = norm_file.lower() if os.name == "nt" else norm_file
        norm_symbol = name_path.strip().strip("/").replace("/", ".")
        result = {
            "filepath": norm_file,
            "name_path": norm_symbol,
            "operation": operation,
            "allowed": True,
            "warnings": [],
            "blocks": [],
        }

        # 1. Frozen file/folder check
        frozen_list = dna.get("frozen_paths", [])
        for frozen in frozen_list:
            nf = _norm_rel(frozen)
            cf = nf.lower() if os.name == "nt" else nf
            if cmp_file == cf or cmp_file.startswith(cf + "/"):
                result["blocks"].append({
                    "type": "frozen_path",
                    "message": f"🚫 BLOCKED: '{norm_file}' is inside frozen zone '{frozen}'.",
                })
                break

        # 2. Hierarchical locked_spans check (Class locks Class.method; insert warns)
        for span in dna.get("locked_spans", []):
            sp = _norm_rel(span["path"])
            cp = sp.lower() if os.name == "nt" else sp
            if cp != cmp_file:
                continue
            locked_sym = span["symbol"].strip().strip("/").replace("/", ".")
            is_match = (
                norm_symbol == locked_sym
                or norm_symbol.startswith(locked_sym + ".")
                or locked_sym.startswith(norm_symbol + ".")
            )
            if is_match:
                if operation.startswith("insert"):
                    result["warnings"].append({
                        "type": "adjacent_to_locked_span",
                        "message": f"⚠️ Inserting adjacent to locked span '{sp}:{locked_sym}'.",
                    })
                else:
                    result["blocks"].append({
                        "type": "locked_span_target",
                        "message": (
                            f"🚫 BLOCKED: Operation '{operation}' targets locked span "
                            f"'{sp}:{locked_sym}'."
                        ),
                    })

        # 3. Blast-radius check: caller-supplied Serena refs, optional STRAND_SERENA_CMD bridge, or local regex fallback
        effective_refs = referencing_paths
        caller_source = "serena_lsp" if referencing_paths is not None else "none"
        bridge_error = ""
        if effective_refs is None and operation in ("rename", "replace", "delete"):
            try:
                from .serena_bridge import SerenaBridge
                bridge = SerenaBridge.from_env(self.store.project_root)
                if bridge is not None:
                    with bridge:
                        effective_refs = bridge.find_referencing_paths(norm_file, norm_symbol)
                    caller_source = "serena_bridge_lsp"
            except Exception as exc:
                bridge_error = str(exc)
                effective_refs = None

        if effective_refs is not None:
            stale_refs = []
            verified_count = 0
            if isinstance(effective_refs, (list, tuple)):
                for ref in effective_refs:
                    rn = self._canonical_rel(str(ref))
                    rpath = self.store.project_root / rn
                    if not rpath.is_file():
                        stale_refs.append(rn)
                    else:
                        verified_count += 1
                if stale_refs:
                    result["warnings"].append({
                        "type": "stale_caller_reference",
                        "message": (
                            f"⚠️ LSP reference(s) no longer exist on disk: "
                            f"{', '.join(stale_refs[:5])}. Refresh LSP index before trusting."
                        ),
                    })
            result["caller_scan"] = {
                "source": caller_source,
                "confidence": "lsp_bridge" if caller_source == "serena_bridge_lsp" else "caller_supplied",
                "complete": "lsp_bridge" if caller_source == "serena_bridge_lsp" else "unverified_caller_supplied",
                "supplied_count": len(effective_refs) if isinstance(effective_refs, (list, tuple)) else 0,
                "verified_on_disk": verified_count,
                "stale_references": stale_refs,
            }
        elif operation in ("rename", "replace", "delete"):
            scan_info = self._find_local_callers(norm_symbol, exclude_rel=norm_file)
            effective_refs = scan_info["callers"]
            caller_source = "local_regex_heuristic"
            result["caller_scan"] = {
                "source": "local_regex_heuristic",
                "confidence": scan_info["confidence"],
                "files_scanned": scan_info["files_scanned"],
                "truncated": scan_info["truncated"],
                "complete": scan_info["complete"],
                "note": scan_info["note"],
            }
            if bridge_error:
                result["caller_scan"]["serena_fallback_reason"] = bridge_error
            result["warnings"].append({
                "type": "approximate_caller_scan",
                "message": (
                    f"⚠️ {scan_info['note']} "
                    f"(scanned {scan_info['files_scanned']} files; truncated={scan_info['truncated']})."
                ),
            })
        else:
            effective_refs = None
            caller_source = "none"
            result["caller_scan"] = {"source": "none", "confidence": "none", "complete": True}
        result["caller_source"] = caller_source

        if effective_refs is not None:
            if not isinstance(effective_refs, (list, tuple)):
                result["warnings"].append({
                    "type": "invalid_referencing_paths",
                    "message": "⚠️ referencing_paths must be a list of file paths; blast-radius check skipped.",
                })
            else:
                result["callers"] = list(effective_refs)[:20]
                key_files = set(dna.get("architecture", {}).get("key_files", []))
                for ref in effective_refs:
                    rn = self._canonical_rel(str(ref))
                    rc = rn.lower() if os.name == "nt" else rn
                    for frozen in frozen_list:
                        nf = _norm_rel(frozen)
                        cf = nf.lower() if os.name == "nt" else nf
                        if rc == cf or rc.startswith(cf + "/"):
                            if operation in ("rename", "delete"):
                                result["blocks"].append({
                                    "type": "frozen_caller_blast_radius",
                                    "message": f"🚫 BLOCKED: {operation.title()} on '{norm_symbol}' affects caller in frozen zone '{rn}'.",
                                })
                            else:
                                result["warnings"].append({
                                    "type": "frozen_caller_blast_radius",
                                    "message": f"⚠️ Editing '{norm_symbol}' affects caller in frozen zone '{rn}'.",
                                })
                            break
                    if Path(rn).name in key_files:
                        result["warnings"].append({
                            "type": "key_file_caller",
                            "message": f"⚠️ Changing '{norm_symbol}' affects key file '{rn}'.",
                        })

        # 4. Locked decision conflict check
        viol = self.decisions.check_violation(f"{operation} {norm_file}:{norm_symbol} {intent}")
        result["related_decisions"] = viol.get("related_decisions", [])
        result["uncertain_decisions"] = viol.get("uncertain_decisions", [])
        for v in viol.get("violations", []):
            result["warnings"].append({
                "type": "locked_decision_conflict",
                "decision_id": v["decision_id"],
                "confidence": v.get("confidence", "medium"),
                "needs_approval": True,
                "message": f"⚠️ May conflict with locked decision: {v['decision_title']} ({v.get('reason', '')})",
            })
        for u in result["uncertain_decisions"]:
            result["warnings"].append({
                "type": "uncertain_decision_conflict",
                "decision_id": u["decision_id"],
                "decision_title": u["decision_title"],
                "confidence": u.get("confidence", "medium"),
                "needs_approval": True,
                "message": f"⚠️ Uncertain decision impact on '{u['decision_title']}': {u.get('reason', '')}",
            })

        related_tasks = self._find_related_tasks(norm_file, norm_symbol)
        if related_tasks:
            result["related_tasks"] = related_tasks

        if result["blocks"]:
            result["allowed"] = False
        self._finalize_approval(result)
        severity = "critical" if result["blocks"] else ("warning" if result["warnings"] else "info")
        self._log_drift_event("symbol_change", result, severity)
        return result

    def _find_local_callers(self, symbol: str, exclude_rel: str = "", max_files: int = 400) -> dict:
        """Approximate regex caller scanner fallback when Serena LSP isn't active."""
        note = "Local regex scan is approximate (may miss aliases, dynamic imports, or indirect dispatch)"
        leaf = symbol.split(".")[-1].strip()
        if len(leaf) < 2:
            return {"callers": [], "files_scanned": 0, "truncated": False, "complete": True, "confidence": "approximate", "note": note}
        pat = re.compile(rf"\b{re.escape(leaf)}\b")
        root = self.store.project_root
        code_exts = {
            ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".go", ".rs",
            ".java", ".cs", ".kt", ".swift", ".c", ".cpp", ".h", ".rb",
        }
        skip_dirs = ProjectScanner.SKIP_DIRS | {".strand"}
        matches = []
        scanned = 0
        truncated = False
        stack = [root]
        cmp_excl = exclude_rel.lower() if os.name == "nt" else exclude_rel

        while stack:
            curr = stack.pop()
            try:
                with os.scandir(curr) as it:
                    entries = list(it)
            except OSError:
                continue
            for entry in entries:
                if entry.name.startswith(".") and entry.name not in (".env",):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if entry.name not in skip_dirs and not entry.name.endswith(".egg-info"):
                        stack.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    if Path(entry.name).suffix.lower() not in code_exts:
                        continue
                    if scanned >= max_files:
                        truncated = True
                        break
                    scanned += 1
                    try:
                        if entry.stat().st_size > 262_144:
                            truncated = True
                            continue
                        rel = Path(entry.path).resolve().relative_to(root.resolve()).as_posix()
                    except (OSError, ValueError):
                        continue
                    if (rel.lower() if os.name == "nt" else rel) == cmp_excl:
                        continue
                    try:
                        txt = Path(entry.path).read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    if pat.search(txt):
                        matches.append(rel)
            if truncated:
                break
        return {
            "callers": matches,
            "files_scanned": scanned,
            "truncated": truncated,
            "complete": not truncated,
            "confidence": "approximate",
            "note": note,
        }

    def _find_related_tasks(self, filepath: str, symbol: str = "") -> list:
        """Find unfinished tasks whose title or notes reference this file or symbol."""
        try:
            prog = self.store.read_progress()
        except Exception:
            return []
        needles = {Path(filepath).stem.lower(), Path(filepath).name.lower()}
        if symbol:
            needles.add(symbol.split(".")[-1].lower())
        needles = {n for n in needles if len(n) >= 3 and n != "general"}
        if not needles:
            return []
        hits = []
        for ms in prog.get("milestones", []):
            for t in ms.get("tasks", []):
                if t.get("status") == "completed":
                    continue
                hay = f"{t.get('title', '')} {t.get('notes', '')}".lower()
                if any(nd in hay for nd in needles):
                    hits.append({"id": t["id"], "title": t["title"], "status": t["status"]})
        return hits[:5]

    # ── Drift Log ────────────────────────────────────────────────────

    def get_drift_log(self, limit: int = 20) -> list:
        """Get recent drift events."""
        data = self.store.read_drift_log()
        events = data.get("drift_events", [])
        return events[-limit:]

    def get_drift_summary(self, limit: int = 20) -> str:
        """Generate a human-readable drift detection summary."""
        events = self.get_drift_log(limit=limit)
        if not events:
            return "## 🛡️ DRIFT DETECTION\n✅ No drift events detected. Project is on track."

        lines = ["## 🛡️ DRIFT DETECTION LOG"]

        critical = [e for e in events if e.get("severity") == "critical"]
        warnings = [e for e in events if e.get("severity") == "warning"]
        info = [e for e in events if e.get("severity") == "info"]

        lines.append(f"- 🚫 Critical blocks: {len(critical)}")
        lines.append(f"- ⚠️ Warnings: {len(warnings)}")
        lines.append(f"- ℹ️ Info: {len(info)}")
        lines.append("")

        # Show recent events
        for event in events[-10:]:
            icon = {
                "critical": "🚫",
                "warning": "⚠️",
                "info": "ℹ️",
            }.get(event.get("severity", "info"), "ℹ️")

            timestamp = event.get("timestamp", "")[:16]
            event_type = event.get("event_type", "unknown")
            lines.append(f"{icon} **[{timestamp}]** `{event_type}`")

            # Show key details
            details = event.get("details", {})
            if details.get("blocks"):
                for block in details["blocks"]:
                    lines.append(f"   {block.get('message', '')}")
            if details.get("warnings"):
                for warn in details["warnings"][:2]:
                    lines.append(f"   {warn.get('message', '')}")
            lines.append("")

        return "\n".join(lines)

    # ── Internal ─────────────────────────────────────────────────────

    def _log_drift_event(
        self,
        event_type: str,
        details: dict,
        severity: str = "info",
    ):
        """Log a drift event to the drift log file."""
        event = {
            "id": f"drift_{uuid.uuid4().hex[:8]}",
            "event_type": event_type,
            "severity": severity,
            "timestamp": datetime.now().isoformat(),
            "details": {
                "allowed": details.get("allowed", True),
                "warnings": details.get("warnings", []),
                "blocks": details.get("blocks", []),
                "filepath": details.get("filepath"),
                "package": details.get("package"),
                "action": details.get("action"),
                "change_type": details.get("change_type"),
            },
        }

        def _mut(data: dict) -> None:
            data["drift_events"].append(event)
            if len(data["drift_events"]) > self.MAX_DRIFT_EVENTS:
                data["drift_events"] = data["drift_events"][-self.MAX_DRIFT_EVENTS:]

        self.store.update_drift_log(_mut)

    def _check_competing_framework(
        self,
        package_name: str,
        current_frameworks: list,
    ) -> Optional[str]:
        """
        Check if a package is a competing alternative to an existing framework.
        Returns the name of the competing framework, or None.
        """
        # Groups of competing frameworks
        competing_groups = [
            # Frontend frameworks
            {"React", "Vue.js", "Angular", "Svelte", "SolidJS", "Preact"},
            # Backend frameworks (Node)
            {"Express.js", "Fastify", "Koa", "Hono", "NestJS"},
            # Backend frameworks (Python)
            {"FastAPI", "Flask", "Django"},
            # CSS frameworks
            {"Tailwind CSS", "Bootstrap", "Bulma"},
            # ORMs (Node)
            {"Prisma ORM", "Sequelize ORM", "TypeORM", "Drizzle ORM", "Knex.js"},
            # ORMs (Python)
            {"SQLAlchemy", "Tortoise ORM", "Peewee ORM", "Django ORM"},
            # Databases
            {"PostgreSQL", "MySQL", "SQLite"},
            # NoSQL
            {"MongoDB", "CouchDB", "DynamoDB"},
            # Test runners
            {"Jest", "Vitest", "Mocha"},
            # Bundlers
            {"Webpack", "Vite", "Rollup", "esbuild", "Parcel"},
            # Meta-frameworks
            {"Next.js", "Nuxt", "SvelteKit", "Remix", "Astro"},
        ]

        # Map package names to framework names
        package_to_framework = {
            "react": "React", "vue": "Vue.js", "@angular/core": "Angular",
            "svelte": "Svelte", "solid-js": "SolidJS", "preact": "Preact",
            "express": "Express.js", "fastify": "Fastify", "koa": "Koa",
            "hono": "Hono", "@nestjs/core": "NestJS",
            "fastapi": "FastAPI", "flask": "Flask", "django": "Django",
            "next": "Next.js", "nuxt": "Nuxt", "remix": "Remix",
            "@sveltejs/kit": "SvelteKit", "astro": "Astro",
            "tailwindcss": "Tailwind CSS", "bootstrap": "Bootstrap", "bulma": "Bulma",
            "prisma": "Prisma ORM", "@prisma/client": "Prisma ORM",
            "sequelize": "Sequelize ORM", "typeorm": "TypeORM",
            "drizzle-orm": "Drizzle ORM", "knex": "Knex.js",
            "sqlalchemy": "SQLAlchemy", "tortoise-orm": "Tortoise ORM", "peewee": "Peewee ORM",
            "pg": "PostgreSQL", "psycopg2": "PostgreSQL", "psycopg2-binary": "PostgreSQL",
            "mysql": "MySQL", "mysql2": "MySQL",
            "sqlite3": "SQLite", "better-sqlite3": "SQLite",
            "pymongo": "MongoDB", "mongoose": "MongoDB", "mongodb": "MongoDB",
            "motor": "MongoDB", "mongoengine": "MongoDB", "beanie": "MongoDB",
            "jest": "Jest", "vitest": "Vitest", "mocha": "Mocha",
            "webpack": "Webpack", "vite": "Vite", "rollup": "Rollup",
            "esbuild": "esbuild", "parcel": "Parcel",
        }

        raw_pkg = package_name.strip().lower()
        if raw_pkg.startswith("@"):
            parts = raw_pkg.split("@")
            base_pkg = "@" + parts[1] if len(parts) >= 2 else raw_pkg
        else:
            base_pkg = re.split(r"[=<>~!\[\s;@]", raw_pkg, maxsplit=1)[0]
        new_framework = package_to_framework.get(base_pkg)
        if not new_framework:
            return None

        for group in competing_groups:
            if new_framework in group:
                for existing in current_frameworks:
                    if existing in group and existing != new_framework:
                        return existing

        return None
