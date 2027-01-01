"""
🧬 Strand DNA — A2A (Agent2Agent) Handoff Artifact Adapter
Pure-stdlib implementation of A2A-compatible AgentCard and Task/Artifact
handoff envelopes (`strand.a2a.handoff/v1`) with an unkeyed SHA-256
integrity digest and optional keyed HMAC-SHA256 signing (`STRAND_HANDOFF_SECRET`).
"""

from datetime import datetime
import hashlib
import hmac
import json
import os
from typing import Any, Dict, List, Optional, Tuple
import uuid

from . import __version__
from .decisions import DecisionLock
from .dna import DNAGenerator
from .onboarding import OnboardingGate
from .ports import StrandStorePort
from .progress import ProgressTracker


SCHEMA_VERSION = "strand.a2a.handoff/v1"
TRUST_POLICIES = ("permissive", "warn_unsigned", "require_hmac")


def _canonical_json_bytes(data: dict) -> bytes:
    payload = {
        k: v for k, v in data.items()
        if k not in ("handoff_digest", "handoff_hmac", "handoff_key_id")
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return raw.encode("utf-8")


def _canonical_digest(data: dict) -> str:
    return hashlib.sha256(_canonical_json_bytes(data)).hexdigest()


def _canonical_hmac(data: dict, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), _canonical_json_bytes(data), hashlib.sha256).hexdigest()


def _resolve_trust_policy(trust_policy: Optional[str]) -> str:
    pol = (trust_policy or os.environ.get("STRAND_HANDOFF_POLICY", "warn_unsigned")).strip().lower()
    if pol not in TRUST_POLICIES:
        raise ValueError(f"Invalid trust_policy '{pol}'. Use: {TRUST_POLICIES}")
    return pol


def _load_keyring(
    signing_key: Optional[str],
    keyring: Optional[Dict[str, str]],
) -> Dict[str, str]:
    keys: Dict[str, str] = {}
    env_json = os.environ.get("STRAND_HANDOFF_KEYS", "").strip()
    if env_json:
        try:
            loaded = json.loads(env_json)
            if isinstance(loaded, dict):
                keys.update({str(k): str(v) for k, v in loaded.items() if isinstance(v, str) and v})
        except json.JSONDecodeError:
            pass
    if keyring:
        keys.update({str(k): str(v) for k, v in keyring.items() if isinstance(v, str) and v})
    single = signing_key if signing_key is not None else os.environ.get("STRAND_HANDOFF_SECRET", "")
    if single:
        keys.setdefault("__default__", single)
    return keys


def build_agent_card(project_name: str = "") -> Dict[str, Any]:
    """Return an A2A-compatible AgentCard describing Strand DNA capabilities."""
    return {
        "name": f"Strand DNA ({project_name})" if project_name else "Strand DNA",
        "description": "Local-first cross-model project continuity & change governance MCP server.",
        "version": __version__,
        "protocol": "A2A+MCP",
        "capabilities": {
            "stateTransitionHistory": True,
            "streaming": False,
        },
        "skills": [
            {
                "id": "strand.handoff.export",
                "name": "Export A2A Handoff Artifact",
                "description": "Package compact AI-Zip briefing + SHA-256-verified project state.",
            },
            {
                "id": "strand.handoff.ingest",
                "name": "Ingest A2A Handoff Artifact",
                "description": "Verify digest, check decision/span conflicts, and log incoming session.",
            },
            {
                "id": "strand.drift.verify",
                "name": "Verify Drift & Locked Spans",
                "description": "Audit staged Git changes, frozen paths, and AST/LSP locked spans.",
            },
        ],
    }


def export_handoff_artifact(
    store: StrandStorePort,
    target_model: str = "",
    task_id: str = "",
    signing_key: Optional[str] = None,
    key_id: str = "",
) -> Dict[str, Any]:
    """Export an A2A Task+Artifact bundle (TextPart AI-Zip + DataPart structured JSON)."""
    dna_gen = DNAGenerator(store)
    dec_lock = DecisionLock(store)
    prog_tracker = ProgressTracker(store)
    gate = OnboardingGate(store)

    dna = dna_gen.get_dna()
    compact_dna = dna_gen.get_compact_dna()
    prog = prog_tracker.get_progress()
    next_task = prog_tracker.get_next_task()
    locked_decs = dec_lock.list_decisions(locked_only=True)

    # Pick most recent summarized/ended session
    sessions = store.read_sessions().get("sessions", [])
    prev = [s for s in sessions if s.get("ended_at") is not None or bool(s.get("summary"))]
    last_sess = prev[-1] if prev else (sessions[-1] if sessions else {})

    ai_zip = gate.generate_onboarding()
    data_part: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now().isoformat(),
        "session": {
            "id": last_sess.get("id", ""),
            "source_model": last_sess.get("model", "unknown"),
            "target_model": target_model,
            "summary": last_sess.get("summary", ""),
            "files_modified": last_sess.get("files_modified", [])[:10],
            "failed_attempts": last_sess.get("failed_attempts", [])[:6],
            "unresolved": last_sess.get("unresolved", [])[:6],
            "diff_stat": last_sess.get("diff_stat", ""),
            **({"checkpoint": last_sess["checkpoint"]} if last_sess.get("checkpoint") else {}),
        },
        "dna_compact": compact_dna,
        "locked_decisions": [
            {
                "id": d["id"],
                "category": d["category"],
                "title": d["title"],
                "description": d["description"],
                "reason": d.get("reason", ""),
            }
            for d in locked_decs
        ],
        "progress": {
            "overall_progress": prog.get("overall_progress", 0.0),
            "next_task": (
                {"id": next_task["id"], "title": next_task["title"]} if next_task else None
            ),
            "milestones": [
                {
                    "id": ms["id"],
                    "title": ms["title"],
                    "status": ms["status"],
                    "done": sum(1 for t in ms["tasks"] if t["status"] == "completed"),
                    "total": len(ms["tasks"]),
                }
                for ms in prog.get("milestones", [])
            ],
        },
    }
    data_part["handoff_digest"] = _canonical_digest(data_part)
    secret = signing_key if signing_key is not None else os.environ.get("STRAND_HANDOFF_SECRET", "")
    if secret:
        if key_id:
            data_part["handoff_key_id"] = key_id
        data_part["handoff_hmac"] = _canonical_hmac(data_part, secret)

    return {
        "id": task_id or f"task_handoff_{uuid.uuid4().hex[:8]}",
        "contextId": dna.get("project_name", "strand-project"),
        "status": {
            "state": "COMPLETED",
            "timestamp": datetime.now().isoformat(),
        },
        "artifacts": [
            {
                "name": "strand_handoff_bundle",
                "parts": [
                    {"kind": "text", "text": ai_zip},
                    {"kind": "data", "data": data_part},
                ],
            }
        ],
    }


def validate_handoff_artifact(
    artifact: Dict[str, Any],
    signing_key: Optional[str] = None,
    keyring: Optional[Dict[str, str]] = None,
    trust_policy: Optional[str] = None,
) -> Tuple[bool, List[str]]:
    """
    Validate A2A handoff structure, SHA-256 digest, and HMAC trust policy
    ('permissive' | 'warn_unsigned' | 'require_hmac', supporting key_id rotation).
    """
    errors: List[str] = []
    if not isinstance(artifact, dict):
        return False, ["Artifact must be a JSON object."]

    policy = _resolve_trust_policy(trust_policy)
    keys = _load_keyring(signing_key, keyring)

    artifacts = artifact.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        return False, ["Missing non-empty 'artifacts' list."]

    parts = artifacts[0].get("parts") if isinstance(artifacts[0], dict) else None
    if not isinstance(parts, list) or len(parts) < 2:
        return False, ["Artifact must contain TextPart and DataPart."]

    data_part = next((p.get("data") for p in parts if isinstance(p, dict) and p.get("kind") == "data"), None)
    if not isinstance(data_part, dict):
        return False, ["Missing structured DataPart."]

    if data_part.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"Unsupported schema_version: {data_part.get('schema_version')!r}")

    expected = data_part.get("handoff_digest")
    if not expected or expected != _canonical_digest(data_part):
        errors.append("SHA-256 handoff_digest mismatch (artifact tampered or corrupted).")

    provided_hmac = data_part.get("handoff_hmac")
    provided_kid = data_part.get("handoff_key_id", "")

    if policy == "require_hmac":
        if not keys:
            errors.append("Trust policy 'require_hmac' requires a configured signing key or keyring.")
        elif not isinstance(provided_hmac, str) or not provided_hmac:
            errors.append("Trust policy 'require_hmac' rejected unsigned handoff artifact.")

    if isinstance(provided_hmac, str) and provided_hmac and keys:
        secret = keys.get(provided_kid) if provided_kid else keys.get("__default__")
        if not secret and not provided_kid and len(keys) == 1:
            secret = next(iter(keys.values()))
        if not secret or not hmac.compare_digest(provided_hmac, _canonical_hmac(data_part, secret)):
            errors.append("HMAC-SHA256 handoff_hmac verification failed (unknown key_id or invalid signature).")
    elif keys and policy != "require_hmac" and "__default__" in keys:
        # Backward-compat: when caller explicitly passed signing_key, enforce HMAC even in permissive mode
        if signing_key:
            errors.append("HMAC-SHA256 handoff_hmac missing for caller-supplied signing_key.")

    for req in ("session", "dna_compact", "locked_decisions", "progress"):
        if req not in data_part:
            errors.append(f"Missing required DataPart field: '{req}'")

    if "session" in data_part and not isinstance(data_part["session"], dict):
        errors.append("DataPart field 'session' must be an object.")
    if "dna_compact" in data_part and not isinstance(data_part["dna_compact"], dict):
        errors.append("DataPart field 'dna_compact' must be an object.")
    if "locked_decisions" in data_part:
        ld = data_part["locked_decisions"]
        if not isinstance(ld, list) or not all(
            isinstance(d, dict) and isinstance(d.get("id"), str)
            and isinstance(d.get("title", ""), str)
            and isinstance(d.get("description", ""), str)
            for d in ld
        ):
            errors.append("DataPart field 'locked_decisions' must be a list of decision objects with string IDs.")
    if "progress" in data_part:
        pr = data_part["progress"]
        if not isinstance(pr, dict):
            errors.append("DataPart field 'progress' must be an object.")
        elif "overall_progress" in pr and (
            isinstance(pr["overall_progress"], bool)
            or not isinstance(pr["overall_progress"], (int, float))
        ):
            errors.append("DataPart field 'progress.overall_progress' must be a number.")

    return (len(errors) == 0), errors


def ingest_handoff_artifact(
    store: StrandStorePort,
    artifact: Dict[str, Any],
    incoming_model: str = "incoming-agent",
    force: bool = False,
    signing_key: Optional[str] = None,
    keyring: Optional[Dict[str, str]] = None,
    trust_policy: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate an A2A handoff artifact under trust_policy, reject conflicts unless force=True, and record arrival."""
    policy = _resolve_trust_policy(trust_policy)
    ok, errors = validate_handoff_artifact(
        artifact,
        signing_key=signing_key,
        keyring=keyring,
        trust_policy=policy,
    )
    if not ok:
        return {"accepted": False, "errors": errors, "conflicts": [], "warnings": [], "trust_policy": policy}

    parts = artifact["artifacts"][0]["parts"]
    data_part = next(p["data"] for p in parts if isinstance(p, dict) and p.get("kind") == "data")
    local_locked = {
        d["id"]: d for d in store.read_decisions().get("decisions", []) if d.get("locked")
    }
    incoming_locked = {
        d["id"]: d for d in data_part["locked_decisions"] if isinstance(d, dict) and "id" in d
    }

    conflicts: List[str] = []
    missing_local = sorted(set(incoming_locked) - set(local_locked))
    if missing_local:
        conflicts.append(
            f"Incoming references locked decisions not in local store: {', '.join(missing_local)}"
        )
    missing_incoming = sorted(set(local_locked) - set(incoming_locked))
    if missing_incoming:
        conflicts.append(
            f"Incoming omits local locked decisions: {', '.join(missing_incoming)}"
        )
    for did in sorted(set(local_locked) & set(incoming_locked)):
        loc, inc = local_locked[did], incoming_locked[did]
        for field in ("title", "description", "category"):
            if field in inc and inc.get(field) != loc.get(field):
                conflicts.append(f"Locked decision '{did}' differs in '{field}'.")
                break

    # Compare compact tech stack and frozen_paths
    local_compact = DNAGenerator(store).get_compact_dna()
    inc_compact = data_part["dna_compact"]
    loc_stack = local_compact.get("tech_stack", {})
    inc_stack = inc_compact.get("tech_stack", {})
    if isinstance(inc_stack, dict):
        for key in ("languages", "frameworks", "databases"):
            if key in inc_stack and isinstance(inc_stack[key], list):
                if set(inc_stack[key]) != set(loc_stack.get(key, [])):
                    conflicts.append(f"Tech stack '{key}' differs between local and incoming DNA.")
    if isinstance(inc_compact.get("frozen_paths"), list):
        if set(inc_compact["frozen_paths"]) != set(local_compact.get("frozen_paths", [])):
            conflicts.append("frozen_paths differ between local and incoming DNA.")

    source_model = data_part["session"].get("source_model", "unknown")
    progress_val = data_part["progress"].get("overall_progress", 0.0)
    if conflicts and not force:
        return {
            "accepted": False,
            "source_model": source_model,
            "progress": progress_val,
            "conflicts": conflicts,
        }

    warnings: List[str] = []
    if policy == "warn_unsigned" and not data_part.get("handoff_hmac"):
        warnings.append("Unsigned A2A artifact accepted under 'warn_unsigned' policy (digest-only; not cryptographically authenticated).")

    gate = OnboardingGate(store)
    sess = gate.start_session(incoming_model)
    return {
        "accepted": True,
        "session_id": sess["id"],
        "source_model": source_model,
        "progress": progress_val,
        "conflicts": conflicts,
        "warnings": warnings,
        "authenticated": bool(data_part.get("handoff_hmac")),
        "trust_policy": policy,
    }
