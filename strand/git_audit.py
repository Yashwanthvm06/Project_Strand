"""
🧬 Strand DNA — Git Working-Tree, Staged Pre-Commit & CI-Range Audit
Provides `GitAuditMixin` for pre-commit enforcement (`staged_only=True`),
post-edit Git drift audits, CI commit-range checks (`--no-verify` bypass detection),
and governance tamper checks on `.strand/`.
"""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Optional

from .span_audit import _norm_rel


class GitAuditMixin:
    """Mixin supplying Git working-tree, staged-index, and CI-range governance auditing."""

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
            if diff_proc.returncode == 0:
                self._audit_manifest_diff_lines(Path(dep_file).name, diff_proc.stdout.splitlines(), result)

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
