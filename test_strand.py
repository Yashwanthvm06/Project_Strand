"""End-to-end integration tests for Strand DNA."""

import asyncio
import json
import os
import shutil
import subprocess
import tempfile

import strand.server as srv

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

        # 5. Onboarding gate ("AI-Zip" semantic compression + LAST previous session check)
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
        # Start a 2nd session and verify LAST shows session 1's summary (not 'In progress')
        gate.start_session("gemini")
        briefing2 = gate.generate_onboarding()
        assert "Set up database schema and ran migrations" in briefing2, "LAST must show previous session summary"
        print(f"✅ Onboarding generated  |  Session: {sess['id']}  |  Briefing: {len(briefing)} chars  |  LAST bug fixed")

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

        # 8. Frozen Zones, Task Dependencies, Markdown Sync & Offline Search
        gen.freeze_path("src/auth")
        frozen_check = drift.check_file_change("src/auth/login.ts", "rewrite auth")
        assert frozen_check["allowed"] is False, "Editing a frozen path must be blocked"
        assert os.path.exists(os.path.join(tmp, ".strand", "STRAND.md")), "STRAND.md must auto-sync"
        hits = gen.search_memory("PostgreSQL")
        assert len(hits) >= 1 and any("Use PostgreSQL" in h["match"] for h in hits)
        syn_hits = gen.search_memory("db")
        assert len(syn_hits) >= 1 and any("Use PostgreSQL" in h["match"] for h in syn_hits), "Synonym search 'db' must find PostgreSQL"

        # SHA-256 function/span lock + auto-rules check
        auth_file = os.path.join(tmp, "auth.py")
        with open(auth_file, "w", encoding="utf-8") as f:
            f.write("def login(user):\n    return user == 'admin'\n\ndef helper():\n    return 1\n")
        gen.lock_span("auth.py:login")
        assert drift.check_span_locks()["allowed"] is True
        with open(auth_file, "w", encoding="utf-8") as f:
            f.write("def login(user):\n    return True  # bypassed!\n\ndef helper():\n    return 1\n")
        span_res = drift.check_span_locks()
        assert span_res["allowed"] is False, "Modifying a SHA-256 locked function must be blocked"
        pre_edit_span = drift.check_file_change("auth.py", "silent tamper")
        assert pre_edit_span["allowed"] is False, "file_change must also block tampered locked spans"

        # Absolute path rejection + TS export async function span locking
        for bad_path in ("/etc/passwd", "C:/Windows/win.ini", "../escape"):
            try:
                gen.freeze_path(bad_path)
                raise AssertionError(f"Should reject {bad_path}")
            except ValueError:
                pass
        ts_file = os.path.join(tmp, "session.ts")
        with open(ts_file, "w", encoding="utf-8") as f:
            f.write("export async function validateSession(id: string) {\n  return id.length > 0;\n}\n")
        gen.lock_span("session.ts:validateSession")
        assert drift.check_span_locks(target_path="session.ts")["allowed"] is True

        rules_created = gen.write_client_rules()
        assert "CLAUDE.md" in rules_created and ".cursorrules" in rules_created

        # Task dependency gating: mark ms1 done, then test blocked task in ms3 after ms2
        pt.update_task(ms1["tasks"][2]["id"], "completed", completed_by="claude")
        ms2 = pt.get_progress()["milestones"][1]
        for t in ms2["tasks"]:
            pt.update_task(t["id"], "completed", completed_by="claude")

        ms3 = pt.add_milestone("API", "Build endpoints", [])
        t_ready = pt.add_task(ms3["id"], "Write OpenAPI spec")
        t_blocked = pt.add_task(ms3["id"], "Deploy API", depends_on=[t_ready["id"]])
        # Even if we check next task, t_ready must come before t_blocked:
        assert pt.get_next_task()["id"] == t_ready["id"]
        # Reverse order: add a task blocked by t_ready BEFORE another unblocked task t_docs
        t_blocked_first = pt.add_task(ms3["id"], "Release v1", depends_on=[t_ready["id"]])
        t_docs = pt.add_task(ms3["id"], "Write docs")
        pt.update_task(t_ready["id"], "completed", completed_by="claude")
        assert pt.get_next_task()["id"] == t_blocked["id"]
        # Now test skipping: add t_needs_docs BEFORE t_docs? Already added, so mark t_blocked done
        # and add t_after_docs before t_final to verify t_final is picked when t_after_docs is blocked:
        pt.update_task(t_blocked["id"], "completed", completed_by="claude")
        pt.update_task(t_blocked_first["id"], "completed", completed_by="claude")
        t_after_docs = pt.add_task(ms3["id"], "Publish", depends_on=[t_docs["id"]])
        assert pt.get_next_task()["id"] == t_docs["id"]
        # Mark t_docs in_progress -> t_docs is next; if we instead create ms4 with blocked first, unblocked second:
        pt.update_task(t_docs["id"], "completed", completed_by="claude")
        pt.update_task(t_after_docs["id"], "completed", completed_by="claude")
        ms4 = pt.add_milestone("Polish", "Final checks", [])
        t_free = pt.add_task(ms4["id"], "Step 1 (unblocked)")
        t_dep = pt.add_task(ms4["id"], "Step 2 (blocked)", depends_on=[t_free["id"]])
        assert pt.get_next_task()["id"] == t_free["id"]
        assert t_dep["id"] != t_free["id"]

        # Strict DAG checks: unknown dep, cycle, premature completion
        try:
            pt.add_task(ms4["id"], "Bad dep", depends_on=["task_doesnotexist"])
            raise AssertionError("Unknown depends_on must raise ValueError")
        except ValueError:
            pass
        try:
            pt.update_task(t_dep["id"], "completed", completed_by="claude")
            raise AssertionError("Completing task before prerequisite must raise ValueError")
        except ValueError:
            pass

        # Python AST stacked decorator + TS class method span locks
        dec_py = os.path.join(tmp, "decorated.py")
        with open(dec_py, "w", encoding="utf-8") as f:
            f.write(
                "from functools import lru_cache\n\n"
                "@lru_cache(maxsize=8)\n"
                "def cached_calc(x: int) -> int:\n"
                '    """Doc\ncol0 line\n"""\n'
                "    return x * 2\n"
            )
        entry_dec = gen.lock_span("decorated.py:cached_calc")
        assert "@lru_cache" in gen._extract_span_text(Path(dec_py) if False else (store.project_root / "decorated.py"), "cached_calc")
        assert entry_dec["sha256"]

        # Real git pre-commit hook enforcement (blocks commit when locked span tampered)
        from strand.hook import install as install_hook
        install_hook(tmp)
        subprocess.run(["git", "add", "auth.py", "decorated.py"], cwd=tmp, check=True, capture_output=True)
        bad_commit = subprocess.run(
            ["git", "commit", "-m", "should be blocked by strand hook"],
            cwd=tmp,
            capture_output=True,
            text=True,
        )
        assert bad_commit.returncode != 0, "Git pre-commit hook must block tampered locked span!"

        # 20-thread concurrent RMW stress test (0 lost updates)
        from concurrent.futures import ThreadPoolExecutor
        conc_tmp = tempfile.mkdtemp(prefix="strand_conc_")
        try:
            cs = StrandStore(conc_tmp)
            cs.initialize()
            cd = DecisionLock(cs)
            with ThreadPoolExecutor(max_workers=10) as pool:
                list(pool.map(lambda idx: cd.add_decision(f"D{idx}", f"Desc {idx}", "stack", locked=True), range(40)))
            assert len(cd.list_decisions()) == 40, "Concurrent RMW must lose 0 updates"
        finally:
            shutil.rmtree(conc_tmp, ignore_errors=True)

        # Phase 2: Auto session capture (zero-token), Serena LSP symbol-hook, and A2A handoff
        s_auto = gate.start_session("gemini-helium")
        ended_auto = gate.end_session(s_auto["id"])  # Empty summary -> auto-captured!
        assert ended_auto["summary"] and isinstance(ended_auto["files_modified"], list)

        # Serena LSP semantic lock (works for Go/Rust/Java/40+ langs without regex)
        serena_entry = gen.lock_span(
            "service.go:Auth.Login",
            symbol_body="func (a *Auth) Login() bool {\n    return true\n}",
            symbol_kind="Method",
        )
        assert serena_entry["resolver"] == "serena_lsp"
        assert serena_entry["canonical_sha256"]
        sym_block = drift.check_symbol_change("service.go", "Auth.Login", operation="replace")
        assert sym_block["allowed"] is False, "Serena pre-edit gate must block locked symbol"
        blast_block = drift.check_symbol_change(
            "other.go", "Helper", operation="rename", referencing_paths=["src/auth/handler.go"]
        )
        assert blast_block["allowed"] is False, "Renaming symbol called from frozen path must block"

        # A2A Handoff Artifact export, validate, tamper-reject, and ingest
        from strand.a2a import (
            build_agent_card,
            export_handoff_artifact,
            validate_handoff_artifact,
            ingest_handoff_artifact,
        )
        card = build_agent_card("my-test-app")
        assert len(card["skills"]) == 3
        a2a_art = export_handoff_artifact(store, target_model="gpt-5")
        ok, errs = validate_handoff_artifact(a2a_art)
        assert ok and not errs, f"A2A artifact validation failed: {errs}"
        ingest_res = ingest_handoff_artifact(store, a2a_art, incoming_model="gpt-5")
        assert ingest_res["accepted"] is True
        a2a_art["artifacts"][0]["parts"][1]["data"]["progress"]["overall_progress"] = 99.9
        bad_ok, _ = validate_handoff_artifact(a2a_art)
        assert not bad_ok, "Tampered A2A handoff digest must fail validation"

        print("✅ Phase 2 verified: auto-capture, Serena symbol-hook, and A2A handoff artifact")
        print("✅ Frozen zones, AST/TS spans, strict DAG, pre-commit hook, and concurrent writes verified")

        print("\n🧬 STRAND DNA — ALL ASSERTIONS PASSED!")

    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_strand_end_to_end()
    # Also verify MCPServer tool + resource invocation
    tmp_mcp = tempfile.mkdtemp(prefix="strand_mcp_")
    try:
        with open(os.path.join(tmp_mcp, "package.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "mcp-e2e", "dependencies": {"react": "^18"}}, f)
        srv.set_project_root(tmp_mcp)

        async def _verify_mcp():
            r = await srv.mcp.call_tool("strand_setup", {"project_name": "E2E"})
            assert not r.is_error
            assert not (await srv.mcp.call_tool("strand_dna", {"action": "approve"})).is_error
            assert not (await srv.mcp.call_tool("strand_dna", {"action": "freeze", "value": "src/auth"})).is_error
            dec_r = await srv.mcp.call_tool("strand_decisions", {"action": "lock", "title": "PostgreSQL", "description": "Primary DB", "category": "database"})
            assert not dec_r.is_error
            dec_id = str(dec_r).split("[")[2].split("]")[0]
            unlock_blocked = await srv.mcp.call_tool("strand_decisions", {"action": "unlock", "decision_id": dec_id})
            assert "ERR:" in str(unlock_blocked), "Unlock without confirm_user_approved=True must fail"
            assert not (await srv.mcp.call_tool("strand_progress", {"action": "add_milestone", "title": "M1", "tasks": "T1,T2"})).is_error
            assert not (await srv.mcp.call_tool("strand_session", {"action": "start", "model_name": "gemini"})).is_error
            assert not (await srv.mcp.call_tool("strand_session", {"action": "status"})).is_error
            assert not (await srv.mcp.call_tool("strand_session", {"action": "handoff"})).is_error
            assert not (await srv.mcp.call_tool("strand_session", {"action": "end", "summary": "Done"})).is_error
            assert not (await srv.mcp.call_tool("strand_dna", {"action": "search", "value": "PostgreSQL"})).is_error
            drift_r = await srv.mcp.call_tool("strand_check_drift", {"action_type": "dependency", "action_description": "add vue"})
            assert "BLOCKED" in str(drift_r)
            assert not (await srv.mcp.call_tool("strand_drift_log", {"limit": 5})).is_error
            for uri in [
                "strand://project/dna",
                "strand://project/progress",
                "strand://project/decisions",
                "strand://project/sessions",
                "strand://project/onboarding",
                "strand://project/agent-card",
                "strand://project/handoff-a2a",
            ]:
                await srv.mcp.read_resource(uri)
            assert len(await srv.mcp.list_tools()) == 7
            prompts = await srv.mcp.list_prompts()
            assert {p.name for p in prompts} >= {"onboard", "handoff"}

        asyncio.run(_verify_mcp())
        print("✅ All 7 MCP tools, 7 MCP resources & 2 prompts verified end-to-end!")
    finally:
        shutil.rmtree(tmp_mcp, ignore_errors=True)
