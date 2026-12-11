"""End-to-end integration tests for Strand DNA."""

import json
import os
import shutil
import subprocess
import tempfile

from strand.decisions import DecisionLock
from strand.dna import DNAGenerator
from strand.drift import DriftDetector
from strand.onboarding import OnboardingGate
from strand.progress import ProgressTracker
from strand.store import StrandStore


def test_strand_end_to_end():
    """Verify store, DNA, decisions, progress, onboarding, and drift detection."""
    tmp = tempfile.mkdtemp(prefix="strand_test_")
    with open(os.path.join(tmp, "package.json"), "w", encoding="utf-8") as f:
        json.dump(
            {
                "name": "my-test-app",
                "dependencies": {"next": "^14", "react": "^18", "react-dom": "^18"},
                "devDependencies": {
                    "prisma": "^5",
                    "@prisma/client": "^5",
                    "typescript": "^5",
                },
            },
            f,
        )
    with open(os.path.join(tmp, "tsconfig.json"), "w", encoding="utf-8") as f:
        json.dump({}, f)
    with open(os.path.join(tmp, "tailwind.config.ts"), "w", encoding="utf-8") as f:
        f.write("")
    with open(os.path.join(tmp, ".env.example"), "w", encoding="utf-8") as f:
        f.write("DATABASE_URL=")
    os.makedirs(os.path.join(tmp, "src", "app"), exist_ok=True)

    try:
        # 1. Store
        store = StrandStore(tmp)
        store.initialize()
        assert store.is_initialized()
        print("✅ Store initialized")

        # 2. DNA generation
        gen = DNAGenerator(store)
        dna = gen.generate_dna(
            "my-test-app",
            "Build a task manager",
            "Use Next.js + Prisma + PostgreSQL",
        )
        frameworks = dna["tech_stack"]["frameworks"]
        tools = dna["tech_stack"]["tools"]
        assert "Next.js" in frameworks and "React" in frameworks
        assert "Tailwind CSS" in tools
        print(f"✅ DNA generated  |  Frameworks: {frameworks}  |  Tools: {tools}")
        approved_dna = gen.approve_dna()
        assert approved_dna["approved_by_user"] is True
        compact_dna = gen.get_compact_dna()
        assert "directory_structure" not in compact_dna["architecture"]
        assert compact_dna["tech_stack"]["dependency_counts"]["node"] == 6
        print("✅ DNA approved & compact DNA verified (no tree bloat)")

        # 3. Decision locking & filtering (including 'other')
        dec = DecisionLock(store)
        dec.add_decision(
            "Use PostgreSQL",
            "Primary DB is PostgreSQL, NOT MongoDB or SQLite",
            "database",
            locked=True,
            reason="Performance at scale",
        )
        dec.add_decision(
            "REST only — no GraphQL",
            "Use REST API pattern only",
            "architecture",
            locked=True,
        )
        dec.add_decision(
            "Keep UI minimal",
            "Avoid unnecessary animations",
            "other",
            locked=True,
        )
        locked = dec.list_decisions(locked_only=True)
        other_locked = dec.list_decisions(category="other", locked_only=True)
        assert len(locked) == 3
        assert len(other_locked) == 1
        print(f"✅ Decisions locked  |  Count: {len(locked)}  |  'other' filter: {len(other_locked)}")

        # 4. Progress tracking
        pt = ProgressTracker(store)
        ms1 = pt.add_milestone(
            "Database Setup",
            "Configure Prisma + PostgreSQL",
            ["Create schema", "Run migrations", "Seed data"],
        )
        pt.add_milestone(
            "Auth System",
            "JWT auth with NextAuth",
            ["Install NextAuth", "Configure providers", "Protect routes"],
        )
        pt.update_task(
            ms1["tasks"][0]["id"],
            "completed",
            completed_by="claude",
            notes="Schema created with User + Task models",
        )
        pt.update_task(ms1["tasks"][1]["id"], "completed", completed_by="claude")
        prog = pt.get_progress()
        pct = prog["overall_progress"]
        assert round(pct, 1) == 33.3
        assert len(prog["milestones"]) == 2
        print(f"✅ Progress tracked  |  Overall: {pct:.1f}%  |  Milestones: {len(prog['milestones'])}")

        # 5. Onboarding gate ("AI-Zip" semantic compression)
        gate = OnboardingGate(store)
        sess = gate.start_session("claude")
        briefing = gate.generate_onboarding()
        assert "STRAND ONBOARDING" in briefing
        assert "Use PostgreSQL" in briefing
        assert len(briefing) < 1200, f"AI-Zip onboarding too verbose: {len(briefing)} chars"
        gate.end_session(
            sess["id"],
            "Set up database schema and ran migrations",
            ["Created prisma schema", "Ran migrations"],
            ["prisma/schema.prisma"],
        )
        print(f"✅ Onboarding generated  |  Session: {sess['id']}  |  Briefing: {len(briefing)} chars")

        # 6. Drift detection
        drift = DriftDetector(store)
        safe_dep = drift.check_dependency_change("add", "react-query", "node")
        competing_dep = drift.check_dependency_change("add", "vue", "node")
        arch_change = drift.check_architecture_change(
            "convert", "Convert REST API to GraphQL with Apollo Server"
        )
        assert safe_dep["allowed"] is True
        assert competing_dep["allowed"] is False, "Adding Vue to an approved React project must be blocked"
        assert arch_change["allowed"] is False, "Switching REST to GraphQL must be blocked"
        print(
            f"✅ Drift detection  |  react-query: safe  |  vue (competing): BLOCKED  |  GraphQL: BLOCKED"
        )

        # 7. Git-aware post-edit drift audit
        subprocess.run(["git", "init"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "add", "package.json"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=tmp, check=True, capture_output=True)

        # Simulate an AI silently adding a competing framework ('vue') to package.json
        with open(os.path.join(tmp, "package.json"), "w", encoding="utf-8") as f:
            json.dump(
                {
                    "name": "my-test-app",
                    "dependencies": {"next": "^14", "react": "^18", "react-dom": "^18", "vue": "^3"},
                    "devDependencies": {"prisma": "^5", "@prisma/client": "^5", "typescript": "^5"},
                },
                f,
                indent=2,
            )
        git_audit = drift.audit_git_changes()
        assert git_audit["is_git_repo"] is True
        assert "package.json" in git_audit["modified_files"]
        assert git_audit["allowed"] is False, "git_audit must block silent 'vue' addition"
        print(f"✅ Git-aware drift audit  |  Silent 'vue' edit in package.json: BLOCKED")

        # 8. Next task
        next_task = pt.get_next_task()
        assert next_task is not None and next_task["title"] == "Seed data"
        print(f'✅ Next task: "{next_task["title"]}"')

        print("\n🧬 STRAND DNA — ALL ASSERTIONS PASSED!")

    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_strand_end_to_end()
