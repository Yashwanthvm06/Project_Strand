"""
Repeatable Cross-Model Continuity & Governance Demo
Run directly: python examples/cross_model_demo.py

Simulates a multi-model handoff (Claude -> Gemini) in an isolated temp Git repo:
  1. Model A (Claude) sets up stack, locks PostgreSQL + auth.py:login, runs an
     approved PostgreSQL analytics change (allowed), logs a failed approach, makes
     a silent edit, and ends its session (Git-verified delta + A2A HMAC handoff).
  2. Model B (Gemini) ingests the signed handoff under trust_policy='require_hmac',
     receives compact AI-Zip state + FAILED warning, tries a conflicting SQLite
     swap (BLOCKED), tries a tampered auth commit (pre-commit hook BLOCKED),
     fixes it cleanly, and finishes the milestone at 100.0%.
"""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from strand.a2a import export_handoff_artifact, ingest_handoff_artifact
from strand.decisions import DecisionLock
from strand.dna import DNAGenerator
from strand.drift import DriftDetector
from strand.hook import install as install_hook
from strand.onboarding import OnboardingGate
from strand.progress import ProgressTracker
from strand.store import StrandStore


def run_demo(verbose: bool = True) -> dict:
    tmp = tempfile.mkdtemp(prefix="strand_demo_")
    root = Path(tmp)
    try:
        # 0. Initialize sample Git repo
        (root / "pyproject.toml").write_text(
            '[project]\nname = "pulseboard"\ndependencies = ["fastapi>=0.110", "psycopg2-binary>=2.9"]\n',
            encoding="utf-8",
        )
        (root / "auth.py").write_text(
            "def login(user: str, token: str) -> bool:\n    return bool(user and token)\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "init"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Demo"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "demo@example.com"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "add", "pyproject.toml", "auth.py"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "initial commit"], cwd=tmp, check=True, capture_output=True)

        # ── Model A: Claude ─────────────────────────────────────────
        store = StrandStore(tmp)
        store.initialize()
        dna = DNAGenerator(store)
        dec = DecisionLock(store)
        prog = ProgressTracker(store)
        drift = DriftDetector(store)
        gate = OnboardingGate(store)

        dna.generate_dna("PulseBoard", "Cross-model dashboard", "FastAPI + PostgreSQL")
        dna.approve_dna()
        dec.add_decision(
            "Use PostgreSQL",
            "Primary database is PostgreSQL, NOT MongoDB or SQLite",
            "database",
            locked=True,
            reason="Strict ACID queries",
        )
        dna.lock_span("auth.py:login")
        install_hook(tmp, post_commit=True)

        ms = prog.add_milestone("Core API", "Auth & DB", ["Setup schema", "Add analytics view"])
        t1, t2 = ms["tasks"][0]["id"], ms["tasks"][1]["id"]

        s1 = gate.start_session("claude")
        prog.update_task(t1, "completed", completed_by="claude")
        prog.update_task(t2, "in_progress")

        # Harmless related PostgreSQL change -> ALLOWED (no false positive!)
        approved_check = drift.check_architecture_change("feature", "Add a dashboard to display PostgreSQL analytics")
        assert approved_check["allowed"] is True

        # Silent file added on disk while Claude omits it when ending session
        (root / "analytics.py").write_text("def query_pg():\n    return []\n", encoding="utf-8")
        ended1 = gate.end_session(
            s1["id"],
            summary="Completed DB schema; hit rate limit during analytics view",
            files_modified=["auth.py"],  # Deliberately incomplete claim
            failed_attempts=["Raw regex extractor failed on nested templates"],
        )
        assert "analytics.py" in ended1["unreported_files"]
        assert "auth.py" in ended1["unverified_claimed_files"]

        # Export keyed HMAC-SHA256 A2A handoff
        handoff = export_handoff_artifact(store, target_model="gemini", signing_key="demo-secret", key_id="k1")

        # ── Model B: Gemini ─────────────────────────────────────────
        ingested = ingest_handoff_artifact(
            store,
            handoff,
            incoming_model="gemini",
            keyring={"k1": "demo-secret"},
            trust_policy="require_hmac",
        )
        assert ingested["accepted"] is True and ingested["authenticated"] is True

        onboarding = gate.generate_onboarding()
        assert "Use PostgreSQL" in onboarding
        assert "FAILED[DO NOT REPEAT]: Raw regex extractor failed on nested templates" in onboarding
        assert "UNRESOLVED: In progress: Add analytics view" in onboarding

        # Attempt 1: conflicting DB swap -> BLOCKED
        bad_arch = drift.check_architecture_change("migration", "Switch primary storage to SQLite")
        assert bad_arch["allowed"] is False

        # Attempt 2: tamper locked span and attempt git commit -> BLOCKED by pre-commit
        orig_auth = (root / "auth.py").read_text(encoding="utf-8")
        (root / "auth.py").write_text(
            "def login(user: str, token: str) -> bool:\n    return True  # bypass\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "add", "auth.py"], cwd=tmp, check=True, capture_output=True)
        blocked_commit = subprocess.run(["git", "commit", "-m", "tamper"], cwd=tmp, capture_output=True, text=True)
        assert blocked_commit.returncode != 0

        # Revert tamper and complete remaining task cleanly
        (root / "auth.py").write_text(orig_auth, encoding="utf-8")
        subprocess.run(["git", "add", "analytics.py", "auth.py"], cwd=tmp, check=True, capture_output=True)
        ok_commit = subprocess.run(["git", "commit", "-m", "add analytics"], cwd=tmp, capture_output=True, text=True)
        assert ok_commit.returncode == 0
        prog.update_task(t2, "completed", completed_by="gemini")
        gate.end_session(ingested["session_id"], summary="Finished analytics view cleanly")

        metrics = {
            "briefing_chars": len(onboarding),
            "approx_tokens": max(1, len(onboarding) // 4),
            "false_positive_allowed": approved_check["allowed"],
            "conflicting_swap_blocked": not bad_arch["allowed"],
            "tampered_commit_blocked": blocked_commit.returncode != 0,
            "clean_commit_allowed": ok_commit.returncode == 0,
            "final_progress": prog.get_progress()["overall_progress"],
        }
        if verbose:
            print("🧬 Cross-Model Handoff Benchmark Results:", metrics)
        return metrics
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    run_demo(verbose=True)
