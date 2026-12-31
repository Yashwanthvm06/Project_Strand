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

    # ── File Change Check ────────────────────────────────────────────

    def check_file_change(
        self, filepath: str, change_description: str, log_event: bool = True
    ) -> dict:
        """
        Check if modifying a file might cause drift.

        Args:
            filepath: Path of the file being changed
            change_description: What's being changed in the file
        """
        dna = self.store.read_dna()
        result = {
            "filepath": filepath,
            "allowed": True,
            "warnings": [],
            "blocks": [],
        }

        # Check if path is in frozen_paths (case-insensitive on Windows)
        norm_path = filepath.replace("\\", "/").lstrip("./")
        cmp_path = norm_path.lower() if os.name == "nt" else norm_path
        for frozen in dna.get("frozen_paths", []):
            norm_frozen = frozen.replace("\\", "/").lstrip("./").rstrip("/")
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

        # Check against locked decisions
        violation_check = self.decisions.check_violation(
            f"Modifying {filepath}: {change_description}"
        )
        if violation_check["has_violations"]:
            for v in violation_check["violations"]:
                result["warnings"].append({
                    "type": "locked_decision_conflict",
                    "decision_id": v["decision_id"],
                    "decision_title": v["decision_title"],
                    "message": (
                        f"This change may conflict with locked decision: "
                        f"{v['decision_title']}"
                    ),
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

        # Check if stack/dependency decisions are locked
        stack_decisions = self.decisions.list_decisions(
            category="stack", locked_only=True
        )
        dep_decisions = self.decisions.list_decisions(
            category="dependency", locked_only=True
        )

        if stack_decisions or dep_decisions or dna.get("approved_by_user"):
            if action == "add":
                result["warnings"].append({
                    "type": "new_dependency_while_locked",
                    "message": (
                        f"⚠️ Adding new dependency '{package_name}' while "
                        f"stack decisions are LOCKED. Verify this doesn't "
                        f"conflict with the approved tech stack."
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
                if competing:
                    result["blocks"].append({
                        "type": "competing_framework",
                        "message": (
                            f"🚫 BLOCKED: '{package_name}' appears to be a "
                            f"competing alternative to '{competing}' which is "
                            f"already in the approved stack."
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

        # Check architecture and pattern decisions
        arch_decisions = self.decisions.list_decisions(
            category="architecture", locked_only=True
        )
        pattern_decisions = self.decisions.list_decisions(
            category="pattern", locked_only=True
        )
        all_locked = arch_decisions + pattern_decisions

        if all_locked:
            violation = self.decisions.check_violation(description, "architecture")
            if violation["has_violations"]:
                result["blocks"].append({
                    "type": "architecture_violation",
                    "message": (
                        f"🚫 BLOCKED: This architectural change conflicts "
                        f"with {violation['violation_count']} locked decision(s)."
                    ),
                    "conflicting_decisions": [
                        v["decision_title"] for v in violation["violations"]
                    ],
                })
                result["allowed"] = False
            else:
                result["warnings"].append({
                    "type": "architecture_caution",
                    "message": (
                        "⚠️ Architecture decisions are locked. This change "
                        "doesn't directly conflict, but proceed with caution."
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

        severity = "critical" if result["blocks"] else "warning"
        self._log_drift_event("architecture_change", result, severity)

        return result

    # ── Git-Aware Drift Audit ────────────────────────────────────────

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
        changed_files = []
        deleted_files = set()
        for line in status_proc.stdout.splitlines():
            if staged_only:
                parts = line.split("\t")
                if len(parts) >= 2:
                    st_code = parts[0].strip()
                    path = parts[-1].strip().strip('"')
                    if not path.startswith(".strand"):
                        changed_files.append(path)
                        if st_code.startswith("D"):
                            deleted_files.add(path)
            else:
                if len(line) > 3:
                    path = line[3:].strip().strip('"')
                    if " -> " in path:
                        path = path.split(" -> ")[-1]
                    if not path.startswith(".strand"):
                        changed_files.append(path)

        result["modified_files"] = changed_files
        if not changed_files:
            return result

        # Check modified files against key/config files & locked decisions
        for filepath in changed_files:
            fc = self.check_file_change(filepath, "git_audit uncommitted edit", log_event=False)
            result["warnings"].extend(fc.get("warnings", []))
            if not staged_only:
                result["blocks"].extend(fc.get("blocks", []))
            else:
                # For staged_only, keep frozen_path blocks here; span blocks come from index below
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

        severity = "critical" if result["blocks"] else ("warning" if result["warnings"] else "info")
        self._log_drift_event("git_audit", result, severity)
        return result

    def check_span_locks(
        self,
        target_path: Optional[str] = None,
        from_index: bool = False,
        deleted_paths: Optional[set] = None,
    ) -> dict:
        """Verify SHA-256 hashes of locked functions/spans (disk or git index)."""
        from .dna import DNAGenerator

        dna = self.store.read_dna()
        spans = dna.get("locked_spans", [])
        if target_path:
            norm_target = target_path.replace("\\", "/").lstrip("./")
            cmp_target = norm_target.lower() if os.name == "nt" else norm_target
            spans = [
                s for s in spans
                if (s["path"].replace("\\", "/").lstrip("./").lower() if os.name == "nt" else s["path"].replace("\\", "/").lstrip("./")) == cmp_target
            ]
        result = {"allowed": True, "warnings": [], "blocks": []}
        if not spans:
            return result

        gen = DNAGenerator(self.store)
        root = str(self.store.project_root)
        for span in spans:
            rel = span["path"].replace("\\", "/").lstrip("./")
            fpath = self.store.project_root / rel
            content_override = None

            if from_index:
                if deleted_paths and rel in deleted_paths:
                    result["blocks"].append({
                        "type": "locked_span_missing",
                        "message": f"🚫 BLOCKED: Staged deletion of '{span['path']}' removes locked span '{span['symbol']}'.",
                    })
                    continue
                show_proc = subprocess.run(
                    ["git", "show", f":{rel}"],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if show_proc.returncode == 0:
                    content_override = show_proc.stdout
                elif not fpath.is_file():
                    result["blocks"].append({
                        "type": "locked_span_missing",
                        "message": f"🚫 BLOCKED: File '{span['path']}' containing locked span '{span['symbol']}' is missing.",
                    })
                    continue
            elif not fpath.is_file():
                result["blocks"].append({
                    "type": "locked_span_missing",
                    "message": f"🚫 BLOCKED: File '{span['path']}' containing locked span '{span['symbol']}' is missing.",
                })
                continue

            try:
                snippet = gen._extract_span_text(fpath, span["symbol"], content_override=content_override)
                digest = hashlib.sha256(snippet.encode("utf-8")).hexdigest()
                if digest != span["sha256"]:
                    result["blocks"].append({
                        "type": "locked_span_modified",
                        "message": (
                            f"🚫 BLOCKED: Locked span '{span['path']}:{span['symbol']}' "
                            f"was modified (SHA-256 mismatch)."
                        ),
                    })
            except ValueError:
                result["blocks"].append({
                    "type": "locked_span_deleted",
                    "message": f"🚫 BLOCKED: Locked span '{span['path']}:{span['symbol']}' was deleted or renamed.",
                })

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
        norm_file = filepath.replace("\\", "/").lstrip("./")
        cmp_file = norm_file.lower() if os.name == "nt" else norm_file
        result = {
            "filepath": norm_file,
            "name_path": name_path,
            "operation": operation,
            "allowed": True,
            "warnings": [],
            "blocks": [],
        }

        # 1. Frozen file/folder check
        frozen_list = dna.get("frozen_paths", [])
        for frozen in frozen_list:
            nf = frozen.replace("\\", "/").lstrip("./").rstrip("/")
            cf = nf.lower() if os.name == "nt" else nf
            if cmp_file == cf or cmp_file.startswith(cf + "/"):
                result["blocks"].append({
                    "type": "frozen_path",
                    "message": f"🚫 BLOCKED: '{norm_file}' is inside frozen zone '{frozen}'.",
                })
                break

        # 2. Hierarchical locked_spans check (Class locks Class.method; insert warns)
        for span in dna.get("locked_spans", []):
            sp = span["path"].replace("\\", "/").lstrip("./")
            cp = sp.lower() if os.name == "nt" else sp
            if cp != cmp_file:
                continue
            locked_sym = span["symbol"]
            is_match = (
                name_path == locked_sym
                or name_path.startswith(locked_sym + ".")
                or locked_sym.startswith(name_path + ".")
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

        # 3. Blast-radius check on callers from Serena find_referencing_symbols
        if operation == "rename" and referencing_paths:
            key_files = set(dna.get("architecture", {}).get("key_files", []))
            for ref in referencing_paths:
                rn = str(ref).replace("\\", "/").lstrip("./")
                rc = rn.lower() if os.name == "nt" else rn
                for frozen in frozen_list:
                    nf = frozen.replace("\\", "/").lstrip("./").rstrip("/")
                    cf = nf.lower() if os.name == "nt" else nf
                    if rc == cf or rc.startswith(cf + "/"):
                        result["blocks"].append({
                            "type": "frozen_caller_blast_radius",
                            "message": f"🚫 BLOCKED: Renaming '{name_path}' affects caller in frozen zone '{rn}'.",
                        })
                        break
                if Path(rn).name in key_files:
                    result["warnings"].append({
                        "type": "key_file_caller",
                        "message": f"⚠️ Renaming '{name_path}' affects key file '{rn}'.",
                    })

        # 4. Locked decision conflict check
        viol = self.decisions.check_violation(f"{operation} {norm_file}:{name_path} {intent}")
        for v in viol.get("violations", []):
            result["warnings"].append({
                "type": "locked_decision_conflict",
                "decision_id": v["decision_id"],
                "message": f"⚠️ May conflict with locked decision: {v['decision_title']}",
            })

        if result["blocks"]:
            result["allowed"] = False
        severity = "critical" if result["blocks"] else ("warning" if result["warnings"] else "info")
        self._log_drift_event("symbol_change", result, severity)
        return result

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
            "jest": "Jest", "vitest": "Vitest", "mocha": "Mocha",
            "webpack": "Webpack", "vite": "Vite", "rollup": "Rollup",
            "esbuild": "esbuild", "parcel": "Parcel",
        }

        new_framework = package_to_framework.get(package_name.lower())
        if not new_framework:
            return None

        for group in competing_groups:
            if new_framework in group:
                for existing in current_frameworks:
                    if existing in group and existing != new_framework:
                        return existing

        return None
