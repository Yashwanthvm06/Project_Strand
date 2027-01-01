"""
🧬 Strand DNA — Decision Lock System
Locks user-approved decisions to prevent AI drift.
Once a decision is locked, no AI can override it without explicit user approval.
"""

import json
import uuid
from datetime import datetime
from typing import List, Optional

from .ports import StrandStorePort


class DecisionLock:
    """Manages project decisions and their lock status."""

    __slots__ = ("store",)

    CATEGORIES = [
        "stack",        # Technology stack choices
        "architecture", # Architectural patterns and structure
        "pattern",      # Design patterns and coding conventions
        "dependency",   # Specific dependency choices
        "structure",    # File/folder structure decisions
        "workflow",     # Development workflow decisions
        "convention",   # Naming, formatting, and style conventions
        "api",          # API design decisions
        "database",     # Database schema and design decisions
        "other",        # Anything else
    ]

    def __init__(self, store: StrandStorePort):
        self.store = store

    def add_decision(
        self,
        title: str,
        description: str,
        category: str = "other",
        locked: bool = True,
        reason: str = "",
        deny_packages: Optional[List[str]] = None,
        allow_packages: Optional[List[str]] = None,
    ) -> dict:
        """
        Add a new decision and optionally lock it.

        Args:
            title: Short title (e.g., "Use PostgreSQL for database")
            description: Detailed description of what was decided
            category: One of the CATEGORIES
            locked: Whether to lock immediately
            reason: Why this decision was made
            deny_packages: Explicit list of blocked package names for deterministic checking
            allow_packages: Explicit list of permitted package names overriding heuristic matches
        """
        if category not in self.CATEGORIES:
            category = "other"

        def _norm_pkgs(pkgs: Optional[List[str]]) -> List[str]:
            if not pkgs:
                return []
            out = []
            for p in pkgs:
                s = self._normalize_pkg_name(str(p))
                if s and s not in out:
                    out.append(s)
            return out

        decision = {
            "id": f"dec_{uuid.uuid4().hex[:8]}",
            "category": category,
            "title": title,
            "description": description,
            "locked": locked,
            "locked_at": datetime.now().isoformat() if locked else None,
            "created_at": datetime.now().isoformat(),
            "reason": reason,
        }
        norm_deny = _norm_pkgs(deny_packages)
        norm_allow = _norm_pkgs(allow_packages)
        if norm_deny:
            decision["deny_packages"] = norm_deny
        if norm_allow:
            decision["allow_packages"] = norm_allow

        def _mut(data: dict) -> dict:
            data["decisions"].append(decision)
            hist = data.setdefault("history", [])
            hist.append({
                "action": "lock" if locked else "add",
                "decision_id": decision["id"],
                "title": title,
                "reason": reason,
                "timestamp": decision["created_at"],
            })
            if len(hist) > 200:
                data["history"] = hist[-200:]
            return decision

        return self.store.update_decisions(_mut)

    def lock_decision(self, decision_id: str) -> dict:
        """Lock an existing decision by ID."""
        def _mut(data: dict) -> dict:
            for dec in data["decisions"]:
                if dec["id"] == decision_id:
                    dec["locked"] = True
                    dec["locked_at"] = datetime.now().isoformat()
                    hist = data.setdefault("history", [])
                    hist.append({
                        "action": "lock",
                        "decision_id": decision_id,
                        "title": dec["title"],
                        "reason": dec.get("reason", ""),
                        "timestamp": dec["locked_at"],
                    })
                    if len(hist) > 200:
                        data["history"] = hist[-200:]
                    return dec
            raise ValueError(f"Decision not found: {decision_id}")

        return self.store.update_decisions(_mut)

    def unlock_decision(self, decision_id: str) -> dict:
        """Unlock a decision (requires user approval)."""
        def _mut(data: dict) -> dict:
            for dec in data["decisions"]:
                if dec["id"] == decision_id:
                    dec["locked"] = False
                    dec["locked_at"] = None
                    hist = data.setdefault("history", [])
                    hist.append({
                        "action": "unlock",
                        "decision_id": decision_id,
                        "title": dec["title"],
                        "reason": dec.get("reason", ""),
                        "timestamp": datetime.now().isoformat(),
                    })
                    if len(hist) > 200:
                        data["history"] = hist[-200:]
                    return dec
            raise ValueError(f"Decision not found: {decision_id}")

        return self.store.update_decisions(_mut)

    def remove_decision(self, decision_id: str) -> dict:
        """Remove a decision entirely."""
        def _mut(data: dict) -> dict:
            removed_dec = next((d for d in data["decisions"] if d["id"] == decision_id), None)
            if removed_dec is None:
                raise ValueError(f"Decision not found: {decision_id}")
            data["decisions"] = [d for d in data["decisions"] if d["id"] != decision_id]
            hist = data.setdefault("history", [])
            hist.append({
                "action": "remove",
                "decision_id": decision_id,
                "title": removed_dec.get("title", ""),
                "reason": removed_dec.get("reason", ""),
                "timestamp": datetime.now().isoformat(),
            })
            if len(hist) > 200:
                data["history"] = hist[-200:]
            return {"removed": decision_id}

        return self.store.update_decisions(_mut)

    def get_history(self, limit: int = 50) -> List[dict]:
        """Return append-only decision lock/unlock/remove audit history."""
        return list(self.store.read_decisions().get("history", []))[-limit:]

    def list_decisions(
        self,
        category: Optional[str] = None,
        locked_only: bool = False,
    ) -> List[dict]:
        """
        List decisions with optional filtering.

        Args:
            category: Filter by category (None for all)
            locked_only: If True, only return locked decisions
        """
        data = self.store.read_decisions()
        decisions = data["decisions"]
        if category:
            decisions = [d for d in decisions if d["category"] == category]
        if locked_only:
            decisions = [d for d in decisions if d["locked"]]
        return decisions

    def get_locked_constraints(self, compact: bool = False) -> str:
        """
        Generate a formatted string of all locked decisions.
        Used in AI onboarding to clearly communicate what cannot be changed.
        """
        locked = self.list_decisions(locked_only=True)
        if not locked:
            return "LOCKS: none" if compact else "## 🔒 LOCKED DECISIONS\nNo decisions locked yet."

        if compact:
            lines = ["LOCKS[DO NOT CHANGE]:"]
            for dec in locked:
                why = f" (why: {dec['reason']})" if dec.get("reason") else ""
                lines.append(f"- [{dec['category']}] {dec['title']}: {dec['description']}{why}")
            return "\n".join(lines)

        lines = [
            "## 🔒 LOCKED DECISIONS — DO NOT MODIFY THESE",
            "",
            "The following decisions have been approved and locked by the user.",
            "You MUST NOT change, override, or work around these decisions.",
            "If you believe a locked decision needs to change, ASK the user first.",
            "",
        ]

        # Group by category
        by_category = {}
        for dec in locked:
            cat = dec["category"]
            by_category.setdefault(cat, []).append(dec)

        for cat, decs in sorted(by_category.items()):
            lines.append(f"### [{cat.upper()}]")
            for dec in decs:
                lines.append(f"- **{dec['title']}** (ID: {dec['id']})")
                lines.append(f"  {dec['description']}")
                if dec.get("reason"):
                    lines.append(f"  _Reason: {dec['reason']}_")
                lines.append("")

        return "\n".join(lines)

    _STOPWORDS = frozenset({
        "with", "this", "that", "from", "into", "have", "will", "must",
        "only", "when", "what", "where", "which", "using", "used", "uses",
        "make", "keep", "your", "their", "about", "should", "never",
        "the", "and", "for", "not", "but", "use", "are", "all", "can",
        "had", "has", "was", "one", "our", "out", "get", "set", "run",
        "add", "new", "old", "via", "per", "any", "its", "may", "too",
        "non", "try", "see", "end", "how", "why", "who", "you", "now",
        "way", "own", "two", "put", "let", "yet", "off",
    })

    _NEGATION_CUES = frozenset({
        "no", "not", "never", "avoid", "without", "ban", "banned",
        "forbid", "forbidden", "prohibit", "prohibited", "neither", "nor",
        "instead", "rather", "dont", "don't",
    })

    _CONFLICT_VERBS = frozenset({
        "replace", "replacing", "switch", "switching", "swap", "swapping",
        "migrate", "migrating", "convert", "converting", "remove", "removing",
        "drop", "dropping", "delete", "deleting", "override", "overriding",
        "bypass", "bypassing", "disable", "disabling", "change", "changing",
        "rewrite", "rewriting", "abandon", "abandoning", "ditch", "ditching",
        "substitute", "substituting", "deprecate", "deprecating", "instead",
        "without", "rip", "port", "porting", "move", "moving",
        "phase", "phasing", "stop", "adopt", "adopting", "introduce",
    })
    _DOC_CONTEXT_WORDS = frozenset({
        "document", "docs", "documentation", "readme", "contrast", "contrasts",
        "compare", "compares", "comparing", "comparison", "explain", "explaining",
        "mention", "mentions", "markdown", "changelog",
    })
    _STRICT_SWAP_VERBS = frozenset({
        "replace", "replacing", "switch", "switching", "swap", "swapping",
        "migrate", "migrating", "convert", "converting", "remove", "removing",
        "drop", "dropping", "delete", "deleting", "rewrite", "rewriting",
        "abandon", "abandoning", "ditch", "ditching", "substitute",
        "substituting", "adopt", "adopting", "introduce", "move", "moving",
        "phase", "phasing", "stop", "rip",
    })

    @staticmethod
    def _normalize_pkg_name(package_name: str) -> str:
        """Normalize a package specifier (stripping versions/extras) for deterministic matching."""
        import re as _re
        raw = package_name.strip().lower()
        if not raw:
            return ""
        if raw.startswith("@"):
            parts = raw.split("@")
            return "@" + parts[1] if len(parts) >= 2 else raw
        return _re.split(r"[=<>~!\[\s;@]", raw, maxsplit=1)[0]

    def check_package_rule(self, package_name: str, action: str = "add") -> dict:
        """Evaluate structured deny_packages / allow_packages rules on locked decisions."""
        base_pkg = self._normalize_pkg_name(package_name)
        denied_by: List[dict] = []
        allowed_decision_ids: List[str] = []
        if not base_pkg:
            return {"denied_by": denied_by, "allowed_decision_ids": allowed_decision_ids}

        for dec in self.list_decisions(locked_only=True):
            allows = {self._normalize_pkg_name(p) for p in dec.get("allow_packages", [])}
            denies = {self._normalize_pkg_name(p) for p in dec.get("deny_packages", [])}
            if base_pkg in allows:
                allowed_decision_ids.append(dec["id"])
            elif action == "add" and base_pkg in denies:
                denied_by.append({
                    "decision_id": dec["id"],
                    "decision_title": dec["title"],
                    "decision_category": dec["category"],
                    "package": base_pkg,
                    "reason": f"Explicitly denied by decision '{dec['title']}' deny_packages rule",
                })
        return {"denied_by": denied_by, "allowed_decision_ids": allowed_decision_ids}

    _COMPATIBLE_VERBS = frozenset({
        "display", "show", "showing", "dashboard", "analytics", "chart",
        "charts", "report", "reporting", "query", "queries", "querying",
        "read", "reading", "view", "viewing", "monitor", "monitoring",
        "logging", "log", "metrics", "index", "indexing", "backup",
        "inspect", "document", "docs", "test", "testing", "verify",
        "verifying", "healthcheck", "paginate", "pagination", "seed",
        "seeding", "pool", "pooling", "add", "adding", "create",
        "build", "implement", "format", "clean", "refactor", "optimize",
        "fix", "fixing", "typo", "bump", "bumping", "upgrade", "upgrading",
        "update", "updating", "patch", "patching", "tune", "tuning", "pin", "pinning",
    })

    # Nouns indicating the action operates ON a subcomponent rather than replacing the locked tech
    _OPERATIONAL_SUBCOMPONENTS = frozenset({
        "dashboard", "dashboards", "analytics", "backup", "backups",
        "strategy", "strategies", "monitor", "monitoring", "alert",
        "alerts", "metrics", "log", "logs", "logging", "report",
        "reports", "widget", "chart", "charts", "view", "views", "ui",
        "doc", "docs", "documentation", "test", "tests", "fixture",
        "fixtures", "query", "queries", "index", "indexes", "indices",
        "seed", "seeding", "healthcheck", "script", "scripts",
        "component", "components", "spinner", "button", "page", "pages",
        "route", "routes", "endpoint", "endpoints", "docstring",
        "docstrings", "comment", "comments", "helper", "helpers",
        "type", "types", "interface", "interfaces", "serializer",
        "validator", "loading", "response",
        "error", "errors", "message", "messages", "warning", "warnings",
        "version", "versions", "release",
    })
    _STRUCTURAL_SUBCOMPONENTS = frozenset({
        "schema", "schemas", "config", "configs", "configuration",
        "pool", "pooling", "connection", "connections", "migration",
        "migrations", "client", "clients", "driver", "adapter",
    })

    _CLAUSE_CONT_WORDS = frozenset({"or", "and"})

    # Bidirectional concept aliases + competing clusters (pure stdlib, zero external APIs)
    _CONCEPT_ALIASES = {
        # Databases
        "postgres": "postgresql", "postgresql": "postgresql", "psql": "postgresql", "psycopg2": "postgresql",
        "mysql": "mysql", "mariadb": "mysql",
        "sqlite": "sqlite", "sqlite3": "sqlite", "better-sqlite3": "sqlite",
        "mongo": "mongodb", "mongodb": "mongodb", "mongoose": "mongodb", "pymongo": "mongodb",
        "motor": "mongodb", "mongoengine": "mongodb", "beanie": "mongodb",
        "documentdb": "document_db", "nosql": "document_db",
        "dynamodb": "dynamodb", "couchdb": "couchdb", "firestore": "firestore", "cassandra": "cassandra",
        # Frontend
        "react": "react", "reactjs": "react",
        "vue": "vue", "vuejs": "vue", "vue.js": "vue",
        "angular": "angular", "angularjs": "angular",
        "svelte": "svelte", "sveltekit": "svelte",
        "solid": "solidjs", "solidjs": "solidjs", "preact": "preact",
        # Meta-frameworks
        "next": "nextjs", "nextjs": "nextjs", "next.js": "nextjs",
        "nuxt": "nuxtjs", "nuxtjs": "nuxtjs", "nuxt.js": "nuxtjs",
        "remix": "remix", "astro": "astro",
        # Backend JS/TS
        "express": "express", "expressjs": "express",
        "fastify": "fastify", "koa": "koa", "hono": "hono", "nestjs": "nestjs",
        # Backend Python
        "fastapi": "fastapi", "flask": "flask", "django": "django",
        # ORMs
        "prisma": "prisma", "sequelize": "sequelize", "typeorm": "typeorm",
        "drizzle": "drizzle", "knex": "knex",
        "sqlalchemy": "sqlalchemy", "tortoise": "tortoise", "peewee": "peewee",
        # API styles
        "rest": "rest", "restful": "rest",
        "graphql": "graphql", "apollo": "graphql",
        "grpc": "grpc", "trpc": "trpc", "soap": "soap",
        # Auth
        "jwt": "jwt", "bearer": "jwt",
        "oauth": "oauth", "oauth2": "oauth",
        "cookie": "session_cookie", "cookies": "session_cookie", "session": "session_cookie",
        "saml": "saml", "passkey": "passkey", "webauthn": "passkey",
        # Styling
        "tailwind": "tailwind", "tailwindcss": "tailwind",
        "bootstrap": "bootstrap", "bulma": "bulma", "mui": "mui",
        # State
        "redux": "redux", "zustand": "zustand", "mobx": "mobx",
        "recoil": "recoil", "jotai": "jotai", "pinia": "pinia",
        # Tests
        "pytest": "pytest", "unittest": "unittest",
        "jest": "jest", "vitest": "vitest", "mocha": "mocha",
        "playwright": "playwright", "cypress": "cypress",
        # Architectures
        "monolith": "monolith", "monolithic": "monolith",
        "microservices": "microservices", "microservice": "microservices",
        "serverless": "serverless", "lambda": "serverless",
    }

    _SEMANTIC_CLUSTERS = (
        ("database", frozenset({"postgresql", "mysql", "sqlite", "mongodb", "document_db", "dynamodb", "couchdb", "firestore", "cassandra"})),
        ("frontend", frozenset({"react", "vue", "angular", "svelte", "solidjs", "preact"})),
        ("meta_framework", frozenset({"nextjs", "nuxtjs", "remix", "astro"})),
        ("node_backend", frozenset({"express", "fastify", "koa", "hono", "nestjs"})),
        ("python_backend", frozenset({"fastapi", "flask", "django"})),
        ("node_orm", frozenset({"prisma", "sequelize", "typeorm", "drizzle", "knex"})),
        ("python_orm", frozenset({"sqlalchemy", "tortoise", "peewee"})),
        ("api_style", frozenset({"rest", "graphql", "grpc", "trpc", "soap"})),
        ("auth", frozenset({"jwt", "session_cookie", "saml", "passkey"})),
        ("styling", frozenset({"tailwind", "bootstrap", "bulma", "mui"})),
        ("state", frozenset({"redux", "zustand", "mobx", "recoil", "jotai", "pinia"})),
        ("js_testing", frozenset({"jest", "vitest", "mocha"})),
        ("py_testing", frozenset({"pytest", "unittest"})),
        ("e2e_testing", frozenset({"playwright", "cypress"})),
        ("architecture", frozenset({"monolith", "microservices", "serverless"})),
    )

    _CONCEPT_TO_CLUSTER = {
        concept: (cluster_name, members)
        for cluster_name, members in _SEMANTIC_CLUSTERS
        for concept in members
    }

    @staticmethod
    def _extract_tokens(text: str, min_len: int = 3) -> set:
        """Extract normalized word tokens, keeping 3-letter tech terms, phrases, and dotted/hyphenated names."""
        low = text.lower()
        for phrase, canon in (
            ("tailwind css", "tailwindcss"),
            ("drizzle orm", "drizzle"),
            ("django orm", "django"),
            ("tortoise orm", "tortoise"),
            ("peewee orm", "peewee"),
            ("apollo server", "apollo"),
            ("session cookie", "cookie"),
            ("session cookies", "cookies"),
            ("server side", "session"),
            ("document-oriented", "documentdb"),
            ("document oriented", "documentdb"),
            ("document store", "documentdb"),
            ("document database", "documentdb"),
            ("embedded file db", "sqlite"),
            ("embedded db", "sqlite"),
            ("embedded database", "sqlite"),
            ("file db", "sqlite"),
            ("file-based db", "sqlite"),
            ("typed query", "graphql"),
            ("single resolver", "graphql"),
        ):
            if phrase in low:
                low = low.replace(phrase, canon)
        tokens = set()
        for raw in low.split():
            cleaned = raw.strip(".,:;!?()[]{}\"'`/_")
            if len(cleaned) >= min_len and all(c.isalnum() or c in ".-" for c in cleaned):
                tokens.add(cleaned)
                if "-" in cleaned or "." in cleaned:
                    for part in cleaned.replace(".", "-").split("-"):
                        if len(part) >= min_len and part.isalnum():
                            tokens.add(part)
        return tokens

    @classmethod
    def _extract_concepts(cls, tokens: set) -> set:
        return {cls._CONCEPT_ALIASES[t] for t in tokens if t in cls._CONCEPT_ALIASES}

    @classmethod
    def _split_affirmed_and_prohibited(cls, text: str) -> tuple:
        """Split decision text into affirmed concepts vs explicitly prohibited terms/concepts."""
        affirmed_tokens = set()
        prohibited_tokens = set()
        negating = False

        for raw in text.lower().split():
            has_boundary = any(ch in raw for ch in (",", ";", ".", "!", "?", "\n", "—"))
            cleaned = raw.strip(".,:;!?()[]{}\"'`/_—-")
            if cleaned in cls._NEGATION_CUES:
                negating = True
                if has_boundary:
                    negating = False
                continue

            if cleaned in ("use", "using", "prefer", "keep", "only", "but") and not negating:
                continue

            if len(cleaned) >= 2:
                target = prohibited_tokens if negating else affirmed_tokens
                if len(cleaned) >= 3 and all(c.isalnum() or c in ".-" for c in cleaned) and cleaned not in cls._STOPWORDS:
                    target.add(cleaned)
                    if "-" in cleaned or "." in cleaned:
                        for part in cleaned.replace(".", "-").split("-"):
                            if len(part) >= 3 and part.isalnum() and part not in cls._STOPWORDS:
                                target.add(part)

            if has_boundary or (negating and cleaned not in cls._CLAUSE_CONT_WORDS and cleaned not in cls._CONCEPT_ALIASES and cleaned in cls._STOPWORDS):
                negating = False

        return (
            cls._extract_concepts(affirmed_tokens),
            cls._extract_concepts(prohibited_tokens),
            prohibited_tokens,
        )

    @classmethod
    def _classify_target_role(cls, proposed_action: str, matched_terms: list) -> str:
        """
        Inspect word order to distinguish replacing a locked tech vs modifying a
        subcomponent of it (e.g. 'Change PostgreSQL backup strategy' -> operational;
        'Replace PostgreSQL dashboard' -> operational; 'Replace PostgreSQL' -> direct).
        Returns: 'operational_subcomponent' | 'structural_subcomponent' | 'direct_target'
        """
        words = [
            w.strip(".,:;!?()[]{}\"'`/_—-")
            for w in proposed_action.lower().split()
        ]
        matched_set = set(matched_terms)
        saw_operational = False
        saw_structural = False

        for idx, tok in enumerate(words):
            if tok not in matched_set:
                continue
            lookahead = words[idx + 1 : idx + 3]
            if any(nxt in cls._OPERATIONAL_SUBCOMPONENTS for nxt in lookahead):
                saw_operational = True
            elif any(nxt in cls._STRUCTURAL_SUBCOMPONENTS for nxt in lookahead):
                saw_structural = True
            else:
                return "direct_target"

        if saw_structural:
            return "structural_subcomponent"
        if saw_operational:
            return "operational_subcomponent"
        return "direct_target"

    @classmethod
    def _is_doc_mention(cls, proposed_action: str, proposed_words: set) -> bool:
        """Return True for pure documentation/comparison mentions without swap intent."""
        low = proposed_action.lower()
        has_doc_cue = bool(proposed_words & cls._DOC_CONTEXT_WORDS) or ".md" in low or "readme" in low
        has_strict_swap = bool(proposed_words & cls._STRICT_SWAP_VERBS)
        return has_doc_cue and not has_strict_swap

    def check_stack_conflict(self, proposed_action: str, stack_items: List[str]) -> List[dict]:
        """Detect competing-cluster swaps against an approved project tech_stack."""
        if not stack_items:
            return []
        stack_tokens = self._extract_tokens(" ".join(str(x) for x in stack_items), min_len=2)
        stack_concepts = self._extract_concepts(stack_tokens)
        if not stack_concepts:
            return []
        proposed_words = self._extract_tokens(proposed_action, min_len=2)
        if self._is_doc_mention(proposed_action, proposed_words):
            return []
        proposed_concepts = self._extract_concepts(proposed_words)
        conflicts = []
        for a_concept in sorted(stack_concepts):
            cluster_info = self._CONCEPT_TO_CLUSTER.get(a_concept)
            if not cluster_info:
                continue
            _, cluster_members = cluster_info
            for p_concept in sorted(proposed_concepts):
                if p_concept != a_concept and p_concept in cluster_members:
                    # Skip harmless subcomponent mentions (e.g. 'PostgreSQL analytics/dashboard')
                    p_terms = {
                        t for t, c in self._CONCEPT_ALIASES.items()
                        if c == p_concept and t in proposed_words
                    }
                    if p_terms and self._classify_target_role(proposed_action, list(p_terms)) == "operational_subcomponent":
                        continue
                    conflicts.append({
                        "decision_id": f"stack:{a_concept}",
                        "decision_title": f"Approved stack uses {a_concept}",
                        "decision_category": "stack",
                        "classification": "conflict",
                        "confidence": "high",
                        "reason": f"{p_concept} conflicts with approved stack {a_concept}",
                        "needs_approval": True,
                        "severity": "high",
                    })
        return conflicts

    def check_violation(
        self,
        proposed_action: str,
        proposed_category: Optional[str] = None,
    ) -> dict:
        """
        Classify how a proposed action interacts with locked decisions:
          - conflict (severity=high, confidence=high|medium): prohibited hits,
            competing-cluster swaps, or direct mutation of the locked choice.
          - uncertain (severity=medium, confidence=medium): mutation verb targeting
            a structural subcomponent (e.g. 'change PostgreSQL config/pool').
          - related (severity=low, confidence=low): harmless read/analytics or
            operational subcomponents (e.g. 'Replace PostgreSQL dashboard',
            'Change PostgreSQL backup strategy').
        """
        locked = self.list_decisions(locked_only=True)
        violations = []
        uncertain_decisions = []
        related_decisions = []
        proposed_words = self._extract_tokens(proposed_action, min_len=2)
        proposed_concepts = self._extract_concepts(proposed_words)
        has_conflict_verb = bool(proposed_words & self._CONFLICT_VERBS)
        has_compatible_verb = bool(proposed_words & self._COMPATIBLE_VERBS)
        is_doc_mention = self._is_doc_mention(proposed_action, proposed_words)
        is_file_edit_context = proposed_action.startswith(("Modifying ", "git_audit "))

        for dec in locked:
            dec_text = f"{dec['title']} {dec['description']}"
            dec_keywords = {
                kw for kw in self._extract_tokens(dec_text, min_len=3)
                if kw not in self._STOPWORDS and kw not in self._NEGATION_CUES
            }
            matching_keywords = [kw for kw in dec_keywords if kw in proposed_words]

            affirmed_c, prohibited_c, prohibited_terms = self._split_affirmed_and_prohibited(dec_text)
            prohibited_hits = sorted(
                list((prohibited_c & proposed_concepts) | (prohibited_terms & proposed_words))
            )

            competing_hits = []
            for a_concept in affirmed_c:
                cluster_info = self._CONCEPT_TO_CLUSTER.get(a_concept)
                if not cluster_info:
                    continue
                _, cluster_members = cluster_info
                for p_concept in proposed_concepts:
                    if p_concept != a_concept and p_concept in cluster_members:
                        competing_hits.append(f"{p_concept} conflicts with {a_concept}")

            semantic_reasons = prohibited_hits + sorted(set(competing_hits))

            if semantic_reasons and is_doc_mention:
                related_decisions.append({
                    "decision_id": dec["id"],
                    "decision_title": dec["title"],
                    "decision_category": dec["category"],
                    "classification": "related",
                    "confidence": "low",
                    "reason": f"Documentation/comparison mention ({'; '.join(semantic_reasons[:3])})",
                    "needs_approval": False,
                    "matching_keywords": (matching_keywords or semantic_reasons)[:10],
                    "severity": "low",
                })
            elif semantic_reasons:
                reason = "; ".join(semantic_reasons[:4])
                violations.append({
                    "decision_id": dec["id"],
                    "decision_title": dec["title"],
                    "decision_category": dec["category"],
                    "classification": "conflict",
                    "confidence": "high",
                    "reason": reason,
                    "needs_approval": True,
                    "matching_keywords": (matching_keywords or semantic_reasons)[:10],
                    "semantic_conflicts": semantic_reasons[:10],
                    "severity": "high",
                })
            elif matching_keywords:
                target_role = self._classify_target_role(proposed_action, matching_keywords)
                if target_role == "operational_subcomponent":
                    related_decisions.append({
                        "decision_id": dec["id"],
                        "decision_title": dec["title"],
                        "decision_category": dec["category"],
                        "classification": "related",
                        "confidence": "low",
                        "reason": f"Operational subcomponent mention ({', '.join(matching_keywords[:5])})",
                        "needs_approval": False,
                        "matching_keywords": matching_keywords[:10],
                        "severity": "low",
                    })
                elif target_role == "structural_subcomponent" and has_conflict_verb:
                    uncertain_decisions.append({
                        "decision_id": dec["id"],
                        "decision_title": dec["title"],
                        "decision_category": dec["category"],
                        "classification": "uncertain",
                        "confidence": "medium",
                        "reason": f"Structural subcomponent change referencing {', '.join(matching_keywords[:5])}",
                        "needs_approval": True,
                        "matching_keywords": matching_keywords[:10],
                        "severity": "medium",
                    })
                elif has_conflict_verb or (not has_compatible_verb and not is_file_edit_context):
                    violations.append({
                        "decision_id": dec["id"],
                        "decision_title": dec["title"],
                        "decision_category": dec["category"],
                        "classification": "conflict",
                        "confidence": "medium" if not has_conflict_verb else "high",
                        "reason": f"Direct change referencing locked terms ({', '.join(matching_keywords[:5])})",
                        "needs_approval": True,
                        "matching_keywords": matching_keywords[:10],
                        "semantic_conflicts": [],
                        "severity": "high",
                    })
                else:
                    related_decisions.append({
                        "decision_id": dec["id"],
                        "decision_title": dec["title"],
                        "decision_category": dec["category"],
                        "classification": "related",
                        "confidence": "low",
                        "reason": f"Compatible mention ({', '.join(matching_keywords[:5])})",
                        "needs_approval": False,
                        "matching_keywords": matching_keywords[:10],
                        "severity": "low",
                    })

        return {
            "has_violations": len(violations) > 0,
            "violation_count": len(violations),
            "violations": violations,
            "uncertain_decisions": uncertain_decisions,
            "related_decisions": related_decisions,
            "message": (
                f"⚠️ DRIFT ALERT: {len(violations)} locked decision(s) conflict with this action."
                if violations
                else "✅ No violations detected. Action appears safe."
            ),
        }
