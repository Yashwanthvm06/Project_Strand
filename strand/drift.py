"""
🧬 Strand DNA — Drift Detection Engine
Detects when an AI is about to deviate from the approved project approach.
Checks proposed changes against locked decisions, tech stack, and architecture,
and composes `GitAuditMixin` and `SpanAuditMixin` into `DriftDetector`.
"""

import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from .ports import StrandStorePort
from .decisions import DecisionLock
from .git_audit import GitAuditMixin
from .span_audit import SpanAuditMixin, _norm_rel


class DriftDetector(GitAuditMixin, SpanAuditMixin):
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
        competing_groups = [
            {"React", "Vue.js", "Angular", "Svelte", "SolidJS", "Preact"},
            {"Express.js", "Fastify", "Koa", "Hono", "NestJS"},
            {"FastAPI", "Flask", "Django"},
            {"Tailwind CSS", "Bootstrap", "Bulma"},
            {"Prisma ORM", "Sequelize ORM", "TypeORM", "Drizzle ORM", "Knex.js"},
            {"SQLAlchemy", "Tortoise ORM", "Peewee ORM", "Django ORM"},
            {"PostgreSQL", "MySQL", "SQLite"},
            {"MongoDB", "CouchDB", "DynamoDB"},
            {"Jest", "Vitest", "Mocha"},
            {"Webpack", "Vite", "Rollup", "esbuild", "Parcel"},
            {"Next.js", "Nuxt", "SvelteKit", "Remix", "Astro"},
        ]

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
