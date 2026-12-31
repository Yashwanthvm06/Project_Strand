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
    ) -> dict:
        """
        Add a new decision and optionally lock it.

        Args:
            title: Short title (e.g., "Use PostgreSQL for database")
            description: Detailed description of what was decided
            category: One of the CATEGORIES
            locked: Whether to lock immediately
            reason: Why this decision was made
        """
        if category not in self.CATEGORIES:
            category = "other"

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

        def _mut(data: dict) -> dict:
            data["decisions"].append(decision)
            return decision

        return self.store.update_decisions(_mut)

    def lock_decision(self, decision_id: str) -> dict:
        """Lock an existing decision by ID."""
        def _mut(data: dict) -> dict:
            for dec in data["decisions"]:
                if dec["id"] == decision_id:
                    dec["locked"] = True
                    dec["locked_at"] = datetime.now().isoformat()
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
                    return dec
            raise ValueError(f"Decision not found: {decision_id}")

        return self.store.update_decisions(_mut)

    def remove_decision(self, decision_id: str) -> dict:
        """Remove a decision entirely."""
        def _mut(data: dict) -> dict:
            original_len = len(data["decisions"])
            data["decisions"] = [d for d in data["decisions"] if d["id"] != decision_id]
            if len(data["decisions"]) == original_len:
                raise ValueError(f"Decision not found: {decision_id}")
            return {"removed": decision_id}

        return self.store.update_decisions(_mut)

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
                lines.append(f"- [{dec['category']}] {dec['title']}: {dec['description']}")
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

    @staticmethod
    def _extract_tokens(text: str, min_len: int = 3) -> set:
        """Extract normalized word tokens, keeping 3-letter tech terms and dotted/hyphenated names."""
        tokens = set()
        for raw in text.lower().split():
            cleaned = raw.strip(".,:;!?()[]{}\"'`/_")
            if len(cleaned) >= min_len and all(c.isalnum() or c in ".-" for c in cleaned):
                tokens.add(cleaned)
                if "-" in cleaned or "." in cleaned:
                    for part in cleaned.replace(".", "-").split("-"):
                        if len(part) >= min_len and part.isalnum():
                            tokens.add(part)
        return tokens

    def check_violation(
        self,
        proposed_action: str,
        proposed_category: Optional[str] = None,
    ) -> dict:
        """
        Check if a proposed action violates any locked decisions.

        Args:
            proposed_action: Description of what the AI wants to do
            proposed_category: Category of the proposed change

        Returns:
            Dict with has_violations, violations list, and message
        """
        locked = self.list_decisions(locked_only=True)
        violations = []
        proposed_words = self._extract_tokens(proposed_action, min_len=3)

        for dec in locked:
            dec_text = f"{dec['title']} {dec['description']}"
            dec_keywords = {
                kw for kw in self._extract_tokens(dec_text, min_len=3)
                if kw not in self._STOPWORDS
            }
            matching_keywords = [kw for kw in dec_keywords if kw in proposed_words]

            if matching_keywords:
                violations.append({
                    "decision_id": dec["id"],
                    "decision_title": dec["title"],
                    "decision_category": dec["category"],
                    "matching_keywords": matching_keywords[:10],
                    "severity": "high",
                })

        return {
            "has_violations": len(violations) > 0,
            "violation_count": len(violations),
            "violations": violations,
            "message": (
                f"⚠️ DRIFT ALERT: {len(violations)} locked decision(s) may be affected by this action."
                if violations
                else "✅ No violations detected. Action appears safe."
            ),
        }
