"""Regression tests covering parser precision, DAG validation, Git hooks, backups, A2A, switch, and checkpoints."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from benchmarks.run_benchmark import run_benchmark
from examples.cross_model_demo import run_demo
from strand.a2a import (
    _canonical_digest,
    export_handoff_artifact,
    ingest_handoff_artifact,
    validate_handoff_artifact,
)
from strand.capture import capture_session_delta
from strand.decisions import DecisionLock
from strand.dna import DNAGenerator
from strand.drift import DriftDetector
from strand.hook import (
    install as install_hook,
    status as hook_status,
    uninstall as uninstall_hook,
    uninstall_project,
)
from strand.onboarding import OnboardingGate
from strand.progress import ProgressTracker
from strand.scanner import ProjectScanner
from strand.span_extractor import extract_span_text
from strand.store import StrandStore
from tests.test_adversarial import run_adversarial_suite, test_serena_mcp_bridge


def test_review_regressions():
    """Regression tests covering all security, parser, DAG, Git, v1.1 switch/checkpoint, and A2A fixes."""
    tmp = tempfile.mkdtemp(prefix="strand_reg_")
    try:
        root = Path(tmp)
        # 1. Scanner false-positives, MongoDB normalization, UTF-8 BOM + inline comments
        (root / "package.json").write_text(
            json.dumps({"name": "scan-test", "dependencies": {"sqlite3": "^5", "i18next": "^23", "preact": "^10", "mongoose": "^8"}}),
            encoding="utf-8",
        )
        (root / "requirements.txt").write_text(
            "\ufefffastapi>=0.110  # web framework\nmotor>=3.0; python_version >= '3.10'\n",
            encoding="utf-8",
        )
        scan = ProjectScanner(tmp).scan()
        assert "Lit" not in scan["frameworks"], f"sqlite3 falsely matched Lit: {scan['frameworks']}"
        assert "Next.js" not in scan["frameworks"], f"i18next falsely matched Next.js: {scan['frameworks']}"
        assert "React" not in scan["frameworks"], f"preact falsely matched React: {scan['frameworks']}"
        assert "Preact" in scan["frameworks"]
        assert "MongoDB" in scan["databases"] and "mongoose" not in scan["databases"] and "motor" not in scan["databases"]

        # 2. Store cache rollback + ProgressTracker validation & reopening
        store = StrandStore(tmp)
        store.initialize()
        gen = DNAGenerator(store)
        gen.generate_dna("RegTest", "Test regressions", "Fix all")
        gen.approve_dna()
        pt = ProgressTracker(store)
        ms = pt.add_milestone("M1", "", [])
        t1 = pt.add_task(ms["id"], "Task 1")
        t2 = pt.add_task(ms["id"], "Task 2", depends_on=[t1["id"]])
        try:
            pt.remove_task(t1["id"])
            raise AssertionError("Removing depended-on task must fail")
        except ValueError:
            pass
        assert len(pt.get_progress()["milestones"][0]["tasks"]) == 2
        pt.update_task(t1["id"], "completed", completed_by="claude")
        pt.update_task(t1["id"], "in_progress")
        reopened = next(t for t in pt.get_progress()["milestones"][0]["tasks"] if t["id"] == t1["id"])
        assert reopened["completed_by"] is None, "Reopening task must clear completed_by"
        pt.update_task(t1["id"], "completed", completed_by="claude")
        pt.update_task(t2["id"], "completed", completed_by="claude")
        try:
            pt.update_milestone(ms["id"], status="not_started")
            raise AssertionError("Resetting completed milestone to not_started must fail")
        except ValueError:
            pass
        pt.remove_task(t2["id"])
        pt.remove_task(t1["id"])
        assert pt.get_progress()["milestones"][0]["status"] == "not_started", "Empty milestone must reset to not_started"

        ms_cyc = pt.add_milestone("Cyc", "", ["A", "B"])
        aid, bid = ms_cyc["tasks"][0]["id"], ms_cyc["tasks"][1]["id"]
        clean_p = store.read_progress()
        cyc_p = store.read_progress()
        cyc_p["milestones"][-1]["tasks"][0]["depends_on"] = [bid]
        cyc_p["milestones"][-1]["tasks"][1]["depends_on"] = [aid]
        store.write_progress(cyc_p)
        try:
            pt.get_progress_report()
            raise AssertionError("get_progress_report must detect DAG cycle")
        except ValueError as e:
            assert "cycle" in str(e).lower()
        store.write_progress(clean_p)

        # 3. Dotfile preservation, '.' rejection, protected update_dna keys
        gen.freeze_path(".env")
        gen.freeze_path("./.github/workflows")
        assert ".env" in gen.get_dna()["frozen_paths"]
        assert ".github/workflows" in gen.get_dna()["frozen_paths"]
        for bad in (".", "./"):
            try:
                gen.freeze_path(bad)
                raise AssertionError(f"Should reject {bad!r}")
            except ValueError:
                pass
        for prot_key, prot_val in (("frozen_paths", []), ("locked_spans", []), ("approved_by_user", False)):
            try:
                gen.update_dna({prot_key: prot_val})
                raise AssertionError(f"update_dna must block {prot_key}")
            except ValueError:
                pass

        # 4. Span extractor precision fixes
        js_file = root / "app.ts"
        js_code = (
            "class A {\n  save() { return 1; }\n}\n"
            "class B {\n  other() { return 2; }\n}\n"
            "const arrow = (x: number) =>\n  x + 1\n"
            "const after = 42;\n"
            "function rx() { return /}/g; }\n"
            "function div(a: number, b: number) { return a++ / b; }\n"
            "const first = 1; function second() { return 2; }\n"
            "function callSite() { save(); }\n"
        )
        js_file.write_text(js_code, encoding="utf-8")
        try:
            extract_span_text(js_file, "99-105")
            raise AssertionError("OOB line range must raise ValueError")
        except ValueError:
            pass
        try:
            extract_span_text(js_file, "5-1")
            raise AssertionError("Inverted line range must raise ValueError")
        except ValueError:
            pass
        try:
            extract_span_text(js_file, "B.save")
            raise AssertionError("B.save must NOT match A.save")
        except ValueError:
            pass
        arrow_txt = extract_span_text(js_file, "arrow")
        assert "after = 42" not in arrow_txt, f"ASI arrow swallowed next decl: {arrow_txt!r}"
        assert "return /}/g;" in extract_span_text(js_file, "rx")
        assert "a++ / b" in extract_span_text(js_file, "div")
        second_txt = extract_span_text(js_file, "second")
        assert second_txt.startswith("function second()"), f"Single-line backtrack: {second_txt!r}"

        rs_file = root / "lib.rs"
        rs_file.write_text("pub fn parse<'a>(s: &'a str) -> &'a str {\n    s\n}\n", encoding="utf-8")
        assert "pub fn parse<'a>" in extract_span_text(rs_file, "parse")

        go_file = root / "srv.go"
        go_file.write_text("func (s *Srv) Handle() int {\n    return 1\n}\n", encoding="utf-8")
        assert "func (s *Srv) Handle()" in extract_span_text(go_file, "Srv.Handle")

        java_file = root / "Greeter.java"
        java_file.write_text("public class Greeter {\n  public String greet() { return \"hi\"; }\n}\n", encoding="utf-8")
        assert "public String greet()" in extract_span_text(java_file, "Greeter.greet")

        # 5. Decisions 3-letter, dotted tokens, semantic clusters, prohibitions & intent
        dec = DecisionLock(store)
        dec.add_decision("JWT Auth", "Use JWT with Next.js", "architecture", locked=True, reason="Stateless edge verify")
        assert dec.check_violation("Replace JWT in Next.js")["has_violations"] is True
        dec.add_decision("Use PostgreSQL", "Primary DB is PostgreSQL, NOT MongoDB or SQLite", "database", locked=True)
        dec.add_decision("FastAPI API", "Build REST backend with FastAPI; avoid celery", "architecture", locked=True)
        assert dec.check_violation("Switch primary storage to SQLite")["has_violations"] is True
        assert dec.check_violation("Migrate persistence layer to DynamoDB")["has_violations"] is True
        assert dec.check_violation("Switch authentication to session cookies")["has_violations"] is True
        assert dec.check_violation("Add a Flask blueprint for admin")["has_violations"] is True
        assert dec.check_violation("Schedule background jobs with Celery")["has_violations"] is True
        assert "(why: Stateless edge verify)" in dec.get_locked_constraints(compact=True)
        for ok_action in (
            "Add a dashboard to display PostgreSQL analytics",
            "Change the PostgreSQL backup strategy",
            "Replace the PostgreSQL dashboard with a new dashboard",
        ):
            chk = dec.check_violation(ok_action)
            assert chk["has_violations"] is False, f"False positive on {ok_action!r}: {chk}"
            assert DriftDetector(store).check_architecture_change("feature", ok_action)["allowed"] is True
        unc = dec.check_violation("Change PostgreSQL pool config")
        assert unc["has_violations"] is False and len(unc["uncertain_decisions"]) == 1

        # 5a. Pure-stdlib local caller scan reports approximate confidence & completeness
        (root / "utils.py").write_text("def helper_fn():\n    return 42\n", encoding="utf-8")
        (root / "src" / "auth").mkdir(parents=True, exist_ok=True)
        (root / "src" / "auth" / "gate.py").write_text("from utils import helper_fn\nx = helper_fn()\n", encoding="utf-8")
        gen.freeze_path("src/auth")
        local_blast = DriftDetector(store).check_symbol_change("utils.py", "helper_fn", operation="rename")
        assert local_blast["allowed"] is False and local_blast["caller_source"] == "local_regex_heuristic"
        assert local_blast["caller_scan"]["confidence"] == "approximate"
        assert local_blast["caller_scan"]["complete"] is True
        assert "src/auth/gate.py" in local_blast.get("callers", [])

        # 5aa. Storage rotating backup (.bak -> .bak2) + schema validation recovery
        dec.add_decision("Backup check", "Second decision to populate bak2", "other", locked=False)
        (root / ".strand" / "decisions.json").write_text("{corrupt_json", encoding="utf-8")
        (root / ".strand" / "decisions.json.bak").write_text('{"bad_schema": true}', encoding="utf-8")
        healed_decs = store.read_decisions()
        assert len(healed_decs.get("decisions", [])) >= 3, "Must recover from .json.bak2 when primary and .bak fail"
        assert len(store.get_recovery_events()) >= 1 and store.get_recovery_events()[-1]["recovered_from"] == "decisions.json.bak2"

        # 5b. Requirements consistency check
        proj_root_repo = Path(__file__).resolve().parent.parent
        req_text = (proj_root_repo / "requirements.txt").read_text(encoding="utf-8")
        pyp_text = (proj_root_repo / "pyproject.toml").read_text(encoding="utf-8")
        assert "mcp>=2.0.0" in req_text and "mcp>=2.0.0" in pyp_text

        # 5c. Intent, failed_attempts & unresolved work capture
        ms_cap = pt.add_milestone("Capture", "", ["Work A"])
        pt.update_task(ms_cap["tasks"][0]["id"], "in_progress")
        gate = OnboardingGate(store)
        s_cap = gate.start_session("claude")
        ended_cap = gate.end_session(s_cap["id"], failed_attempts=["Regex parser broke on templates"])
        assert ended_cap["failed_attempts"] == ["Regex parser broke on templates"]
        assert any("Work A" in u for u in ended_cap["unresolved"]), f"Must auto-capture in_progress task: {ended_cap}"
        cap_briefing = gate.generate_onboarding()
        assert "FAILED[DO NOT REPEAT]: Regex parser broke on templates" in cap_briefing
        assert "UNRESOLVED: In progress: Work A" in cap_briefing
        pt.update_task(ms_cap["tasks"][0]["id"], "completed", completed_by="claude")

        # 6. Drift canonical paths, version-stripped deps, Serena '/' normalization, canonical whitespace hash
        drift = DriftDetector(store)
        gen.freeze_path("src/auth")
        assert drift.check_file_change("src/../src/auth/login.ts", "edit")["allowed"] is False
        assert drift.check_file_change(str(root / "src" / "auth" / "login.ts"), "edit")["allowed"] is False
        assert drift.check_file_change(".env", "leak")["allowed"] is False
        assert drift.check_dependency_change("add", "flask>=2.0", "python")["allowed"] is False

        ws_py = root / "ws.py"
        ws_py.write_text("def f():\n    return 1\n", encoding="utf-8")
        gen.lock_span("ws.py:f")
        ws_py.write_text("def f():   \n\n    return 1\n", encoding="utf-8")
        ws_res = drift.check_span_locks(target_path="ws.py")
        assert ws_res["allowed"] is True and any(w["type"] == "locked_span_whitespace_changed" for w in ws_res["warnings"])

        sym_res = drift.check_symbol_change("ws.py", "/f", operation="replace", referencing_paths="invalid")
        assert sym_res["allowed"] is False

        # 7. Git pre-commit: git mv rename bypass, staged .strand tamper, missing index file, hook uninstall
        subprocess.run(["git", "init"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp, check=True, capture_output=True)
        (root / "src" / "auth").mkdir(parents=True, exist_ok=True)
        (root / "src" / "auth" / "login.ts").write_text("export const ok = true;\n", encoding="utf-8")
        ws_py.write_text("def f():\n    return 1\n", encoding="utf-8")
        subprocess.run(
            ["git", "add", "src/auth/login.ts", "ws.py", ".strand/project_dna.json", ".strand/decisions.json"],
            cwd=tmp,
            check=True,
            capture_output=True,
        )
        subprocess.run(["git", "commit", "-m", "baseline"], cwd=tmp, check=True, capture_output=True)

        subprocess.run(["git", "mv", "src/auth/login.ts", "src/moved_login.ts"], cwd=tmp, check=True, capture_output=True)
        mv_audit = drift.audit_git_changes(staged_only=True)
        assert mv_audit["allowed"] is False, "git mv out of frozen zone must be blocked"
        subprocess.run(["git", "reset", "--hard", "HEAD"], cwd=tmp, check=True, capture_output=True)

        tampered_dna = json.loads((root / ".strand" / "project_dna.json").read_text(encoding="utf-8"))
        tampered_dna["frozen_paths"] = []
        (root / ".strand" / "project_dna.json").write_text(json.dumps(tampered_dna), encoding="utf-8")
        subprocess.run(["git", "add", ".strand/project_dna.json"], cwd=tmp, check=True, capture_output=True)
        tamper_audit = drift.audit_git_changes(staged_only=True)
        assert tamper_audit["allowed"] is False and any(b["type"] == "governance_tamper" for b in tamper_audit["blocks"])
        subprocess.run(["git", "reset", "--hard", "HEAD"], cwd=tmp, check=True, capture_output=True)

        tampered_decs = json.loads((root / ".strand" / "decisions.json").read_text(encoding="utf-8"))
        for d in tampered_decs["decisions"]:
            d["locked"] = False
        (root / ".strand" / "decisions.json").write_text(json.dumps(tampered_decs), encoding="utf-8")
        subprocess.run(["git", "add", ".strand/decisions.json"], cwd=tmp, check=True, capture_output=True)
        dec_tamper = drift.audit_git_changes(staged_only=True)
        assert dec_tamper["allowed"] is False and any(b["type"] == "governance_tamper" for b in dec_tamper["blocks"])
        subprocess.run(["git", "reset", "--hard", "HEAD"], cwd=tmp, check=True, capture_output=True)

        subprocess.run(["git", "rm", "--cached", "ws.py"], cwd=tmp, check=True, capture_output=True)
        idx_res = drift.check_span_locks(from_index=True)
        assert idx_res["allowed"] is False and any(b["type"] == "locked_span_missing" for b in idx_res["blocks"])
        subprocess.run(["git", "reset", "--hard", "HEAD"], cwd=tmp, check=True, capture_output=True)

        install_hook(tmp, post_commit=True)
        st = hook_status(tmp)
        assert st["installed"] is True and st["post_commit_installed"] is True
        assert uninstall_hook(tmp) is True
        st2 = hook_status(tmp)
        assert st2["installed"] is False and st2["post_commit_installed"] is False

        # 8. Capture: baseline=None must NOT fabricate work_done or drift_blocks
        delta = capture_session_delta(store, baseline=None, from_last_commit=True)
        assert delta["work_done"] == [] and delta["drift_blocks"] == 0, f"Unexpected fabricated delta: {delta}"

        # 9. A2A validation, conflicts & HMAC signing
        bad_art = export_handoff_artifact(store, target_model="gpt")
        bad_art["artifacts"][0]["parts"][1]["data"]["locked_decisions"] = "not-a-list"
        bad_art["artifacts"][0]["parts"][1]["data"]["handoff_digest"] = _canonical_digest(bad_art["artifacts"][0]["parts"][1]["data"])
        ok, errs = validate_handoff_artifact(bad_art)
        assert not ok and errs

        conflict_art = export_handoff_artifact(store, target_model="gpt")
        conflict_art["artifacts"][0]["parts"][1]["data"]["locked_decisions"].append(
            {"id": "dec_foreign", "category": "stack", "title": "Foreign", "description": "Conflict"}
        )
        conflict_art["artifacts"][0]["parts"][1]["data"]["handoff_digest"] = _canonical_digest(
            conflict_art["artifacts"][0]["parts"][1]["data"]
        )
        assert ingest_handoff_artifact(store, conflict_art)["accepted"] is False
        assert ingest_handoff_artifact(store, conflict_art, force=True)["accepted"] is True

        signed_art = export_handoff_artifact(store, target_model="gpt", signing_key="secret-k")
        assert validate_handoff_artifact(signed_art, signing_key="secret-k")[0] is True
        assert validate_handoff_artifact(signed_art, signing_key="wrong-k")[0] is False
        assert ingest_handoff_artifact(store, signed_art, incoming_model="gpt", signing_key="secret-k")["accepted"] is True

        unsigned_art = export_handoff_artifact(store, target_model="gpt")
        assert validate_handoff_artifact(unsigned_art, trust_policy="require_hmac", signing_key="secret-k")[0] is False
        warn_res = ingest_handoff_artifact(store, unsigned_art, incoming_model="gpt", trust_policy="warn_unsigned")
        assert warn_res["accepted"] is True and warn_res["warnings"]

        rotated_art = export_handoff_artifact(store, target_model="gpt", signing_key="k2-secret", key_id="k2")
        keyring = {"k1": "k1-secret", "k2": "k2-secret"}
        assert validate_handoff_artifact(rotated_art, keyring=keyring, trust_policy="require_hmac")[0] is True
        assert validate_handoff_artifact(rotated_art, keyring={"k1": "k1-secret"}, trust_policy="require_hmac")[0] is False

        # 10. Claim-vs-Git truth
        (root / "silent_edit.py").write_text("x = 1\n", encoding="utf-8")
        for idx in range(24):
            (root / f"bulk_{idx:02d}.py").write_text(f"v = {idx}\n", encoding="utf-8")
        subprocess.run(["git", "add", "utils.py"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "track utils"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "rm", "utils.py"], cwd=tmp, check=True, capture_output=True)
        s_truth = gate.start_session("cursor")
        ended_truth = gate.end_session(s_truth["id"], summary="Claimed edit", files_modified=["fabricated_file.py"])
        assert "fabricated_file.py" in ended_truth.get("unverified_claimed_files", [])
        assert "silent_edit.py" in ended_truth["unreported_files"]
        assert "utils.py" in ended_truth.get("deleted_files", [])
        assert len(ended_truth["git_verified_files"]) >= 25

        # 11. Cross-model demo, 100-scenario benchmark & adversarial suites
        demo_metrics = run_demo(verbose=False)
        assert demo_metrics["final_progress"] == 100.0
        assert demo_metrics["conflicting_swap_blocked"] is True
        assert demo_metrics["tampered_commit_blocked"] is True
        assert demo_metrics["false_positive_allowed"] is True

        assert len(dec.get_history()) >= 3
        stale_sym = DriftDetector(store).check_symbol_change(
            "silent_edit.py", "x", operation="replace", referencing_paths=["missing_caller.py"], intent="Switch DB to SQLite"
        )
        assert stale_sym["caller_scan"]["complete"] == "unverified_caller_supplied"
        assert "missing_caller.py" in stale_sym["caller_scan"]["stale_references"]
        assert stale_sym["approval_required"] is True

        b_res = run_benchmark(verbose=False)
        assert b_res["total_scenarios"] == 100
        assert b_res["FP"] == 0 and b_res["FN"] == 0, f"100-scenario benchmark had errors: {b_res}"

        run_adversarial_suite()
        test_serena_mcp_bridge()

        # 12. DX, Scale, v1.1 switch_session & structured checkpoints
        assert (root / ".strand" / ".gitignore").is_file()
        assert ".strand.lock" in (root / ".strand" / ".gitignore").read_text(encoding="utf-8")

        (root / "Main.java").write_text("class Main {}\n", encoding="utf-8")
        assert "java" in ProjectScanner(tmp).scan()["languages"]

        strand_md = (root / ".strand" / "STRAND.md").read_text(encoding="utf-8")
        assert "Locked Spans (SHA-256)" in strand_md and "Auto-generated from" in strand_md

        ms_wip = pt.add_milestone("WIP", "", ["Resume check"])
        pt.update_task(ms_wip["tasks"][0]["id"], "in_progress", notes="Halfway through route")
        (root / "dirty_wip.py").write_text("wip = True\n", encoding="utf-8")
        gate.start_session("claude")
        s_next = gate.start_session("gemini")
        wip_brief = gate.generate_onboarding(exclude_session_id=s_next["id"])
        assert "WIP[CUTOFF_RECOVERY]:" in wip_brief and "Halfway through route" in wip_brief
        assert "dirty=[" in wip_brief

        for idx in range(20):
            dec.add_decision(f"ScaleRule {idx}", f"Always enforce deterministic rule #{idx} across modules", "other", locked=True)
        capped_brief = gate.generate_onboarding(max_chars=2200, exclude_session_id=s_next["id"])
        assert len(capped_brief) <= 2200, f"Scale onboarding exceeded budget: {len(capped_brief)}"

        res_cli = subprocess.run(
            [sys.executable, "-m", "strand", "resume", "--project-root", tmp],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        assert "STRAND ONBOARDING" in res_cli.stdout and "WIP[CUTOFF_RECOVERY]:" in res_cli.stdout

        gen.write_client_rules()
        claude_md = (root / "CLAUDE.md").read_text(encoding="utf-8")
        assert "MANDATORY PROJECT RULE (Strand DNA)" in claude_md and "<!-- /strand-dna -->" in claude_md

        cp_payload = {
            "task": "Implement JWT middleware",
            "completed": ["JWT dependency installed", "Token validator helper created"],
            "remaining": ["Add middleware wiring", "Write expiry tests"],
            "failed_attempts": ["Middleware class caused circular import"],
            "verification": {"tests_run": False, "build_passed": True},
        }
        sw_res = gate.switch_session(
            target_model="gemini",
            summary="80% JWT middleware done",
            checkpoint=cp_payload,
        )
        assert sw_res["status"] == "switched" and sw_res["target_model"] == "gemini"
        assert "CHECKPOINT:" in sw_res["next_onboarding"]
        assert "done=[JWT dependency installed, Token validator helper created]" in sw_res["next_onboarding"]
        assert "rem=[Add middleware wiring, Write expiry tests]" in sw_res["next_onboarding"]
        assert "verify=(tests_run=no, build_passed=yes)" in sw_res["next_onboarding"]
        assert "FAILED[DO NOT REPEAT]:" in sw_res["next_onboarding"] and "circular import" in sw_res["next_onboarding"]
        md_text = (root / ".strand" / "STRAND.md").read_text(encoding="utf-8")
        assert "**Checkpoint Completed:**" in md_text and "**Verification:** tests_run=False, build_passed=True" in md_text
        a2a_cp = export_handoff_artifact(store, target_model="gemini")
        assert a2a_cp["artifacts"][0]["parts"][1]["data"]["session"]["checkpoint"]["completed"] == cp_payload["completed"]

        sw_no_active = gate.switch_session(target_model="gpt", summary="Emergency handoff")
        assert sw_no_active["status"] == "switched" and "Emergency handoff" in sw_no_active["next_onboarding"]

        un_res = uninstall_project(tmp, purge_strand=True)
        assert "CLAUDE.md" in un_res["rules_cleaned"] and un_res["strand_purged"] is True
        assert not (root / ".strand").exists()
        assert not (root / "CLAUDE.md").exists()

        print("✅ All brutal-review regression, adversarial, Serena bridge, council DX & 100-scenario tests passed!")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_review_regressions()
