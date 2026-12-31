"""
🧬 Strand DNA — A2A (Agent2Agent) Handoff Artifact Adapter
Pure-stdlib implementation of A2A-compatible AgentCard and Task/Artifact
handoff envelopes (`strand.a2a.handoff/v1`) with SHA-256 tamper digests.
"""

from datetime import datetime
import hashlib
import json
from typing import Any, Dict, List, Optional, Tuple
import uuid

from . import __version__
from .decisions import DecisionLock
from .dna import DNAGenerator
from .onboarding import OnboardingGate
from .ports import StrandStorePort
from .progress import ProgressTracker


SCHEMA_VERSION = "strand.a2a.handoff/v1"


def _canonical_digest(data: dict) -> str:
    payload = {k: v for k, v in data.items() if k != "handoff_digest"}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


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
            "diff_stat": last_sess.get("diff_stat", ""),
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


def validate_handoff_artifact(artifact: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Validate A2A handoff envelope structure and SHA-256 digest integrity."""
    errors: List[str] = []
    if not isinstance(artifact, dict):
        return False, ["Artifact must be a JSON object."]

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

    for req in ("session", "dna_compact", "locked_decisions", "progress"):
        if req not in data_part:
            errors.append(f"Missing required DataPart field: '{req}'")

    return (len(errors) == 0), errors


def ingest_handoff_artifact(
    store: StrandStorePort,
    artifact: Dict[str, Any],
    incoming_model: str = "incoming-agent",
) -> Dict[str, Any]:
    """Validate an A2A handoff artifact, detect conflicts, and record arrival."""
    ok, errors = validate_handoff_artifact(artifact)
    if not ok:
        return {"accepted": False, "errors": errors, "conflicts": []}

    parts = artifact["artifacts"][0]["parts"]
    data_part = next(p["data"] for p in parts if p.get("kind") == "data")
    local_decs = {d["id"] for d in store.read_decisions().get("decisions", []) if d.get("locked")}
    incoming_decs = {d["id"] for d in data_part.get("locked_decisions", []) if "id" in d}

    conflicts = []
    missing_local = sorted(incoming_decs - local_decs)
    if missing_local:
        conflicts.append(f"Incoming references locked decisions not in local store: {', '.join(missing_local)}")

    gate = OnboardingGate(store)
    sess = gate.start_session(incoming_model)
    return {
        "accepted": True,
        "session_id": sess["id"],
        "source_model": data_part["session"].get("source_model", "unknown"),
        "progress": data_part["progress"].get("overall_progress", 0.0),
        "conflicts": conflicts,
    }
