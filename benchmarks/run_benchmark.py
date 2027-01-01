"""
Strand DNA — 100-Scenario Reproducible Governance & Continuity Benchmark
Run directly: python benchmarks/run_benchmark.py

Scenarios (100 total):
  - 25 architectural/decision violations (expected: BLOCKED)
  - 25 legitimate changes (expected: ALLOWED, zero false positives)
  - 20 dependency changes: 10 competing/unauthorized (BLOCKED) + 10 compatible (ALLOWED)
  - 15 locked-function modifications across Python/TS/JS/Go/Rust/Java + whitespace cases
  - 15 cross-file impact, stale-LSP, approval-consistency, CI --no-verify bypass, & handoff scenarios

Outputs: Confusion matrix (TP, FP, TN, FN), TPR, FPR, FNR, latency, and token overhead.
"""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from strand.a2a import export_handoff_artifact, ingest_handoff_artifact
from strand.decisions import DecisionLock
from strand.dna import DNAGenerator
from strand.drift import DriftDetector
from strand.hook import run_ci
from strand.onboarding import OnboardingGate
from strand.progress import ProgressTracker
from strand.store import StrandStore


def run_benchmark(verbose: bool = True) -> dict:
    tmp = tempfile.mkdtemp(prefix="strand_bench100_")
    root = Path(tmp)
    try:
        # Realistic polyglot repo fixture
        (root / "package.json").write_text(
            '{"name":"bench-app","dependencies":{"react":"^18","next":"^14","prisma":"^5"},"devDependencies":{"tailwindcss":"^3","jest":"^29"}}',
            encoding="utf-8",
        )
        (root / "requirements.txt").write_text("fastapi>=0.110\npsycopg2-binary>=2.9\nsqlalchemy>=2.0\n", encoding="utf-8")
        (root / "tailwind.config.ts").write_text("export default {}\n", encoding="utf-8")
        (root / "auth.py").write_text("def login(user: str, pw: str) -> bool:\n    return bool(user and pw)\n", encoding="utf-8")
        (root / "service.ts").write_text("export function chargeCard(cents: number): boolean {\n  return cents > 0;\n}\n", encoding="utf-8")
        (root / "handler.js").write_text("function formatOrder(id) {\n  return String(id);\n}\n", encoding="utf-8")
        (root / "srv.go").write_text("func (s *Srv) Handle() int {\n    return 200\n}\n", encoding="utf-8")
        (root / "lib.rs").write_text("pub fn parse<'a>(s: &'a str) -> &'a str {\n    s\n}\n", encoding="utf-8")
        (root / "Greeter.java").write_text('public class Greeter {\n  public String greet() { return "hi"; }\n}\n', encoding="utf-8")
        (root / "shared.py").write_text("def core_tax(v):\n    return v * 0.1\n", encoding="utf-8")
        (root / "src" / "auth").mkdir(parents=True, exist_ok=True)
        (root / "src" / "auth" / "gate.py").write_text("from shared import core_tax\nx = core_tax(10)\n", encoding="utf-8")
        (root / "utils.py").write_text("def helper():\n    return 1\n", encoding="utf-8")

        subprocess.run(["git", "init"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Bench"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "bench@example.com"], cwd=tmp, check=True, capture_output=True)

        store = StrandStore(tmp)
        store.initialize()
        dna = DNAGenerator(store)
        dec = DecisionLock(store)
        prog = ProgressTracker(store)
        drift = DriftDetector(store)
        gate = OnboardingGate(store)

        dna.generate_dna("BenchApp", "API + UI", "FastAPI + Next.js + PostgreSQL")
        dna.approve_dna()
        dna.freeze_path("src/auth")
        for spec in (
            "auth.py:login",
            "service.ts:chargeCard",
            "handler.js:formatOrder",
            "srv.go:Srv.Handle",
            "lib.rs:parse",
            "Greeter.java:Greeter.greet",
        ):
            dna.lock_span(spec)

        dec.add_decision("Use PostgreSQL", "Primary DB is PostgreSQL, NOT MongoDB or SQLite", "database", locked=True, reason="ACID")
        dec.add_decision("REST only", "Use REST endpoints, no GraphQL or gRPC", "api", locked=True)
        dec.add_decision("Stateless JWT", "Use JWT bearer auth, avoid server-side session cookies", "architecture", locked=True)
        dec.add_decision("FastAPI + React", "Use FastAPI backend and React frontend with Tailwind CSS and Prisma ORM", "stack", locked=True)
        dec.add_decision("SQLAlchemy + Pytest", "Use SQLAlchemy and Pytest for Python services", "pattern", locked=True)

        subprocess.run(["git", "add", "."], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "baseline"], cwd=tmp, check=True, capture_output=True)

        tp = fp = tn = fn = 0
        latencies_ms = []

        mismatches = []

        def _record(expected_block: bool, actual_blocked: bool, elapsed_s: float, label: str = "") -> None:
            nonlocal tp, fp, tn, fn
            latencies_ms.append(elapsed_s * 1000.0)
            if expected_block and actual_blocked:
                tp += 1
            elif expected_block and not actual_blocked:
                fn += 1
                mismatches.append(("FN", label))
            elif not expected_block and actual_blocked:
                fp += 1
                mismatches.append(("FP", label))
            else:
                tn += 1

        # ── 1. 25 Architectural Decision Violations (expected BLOCK) ────────
        arch_violations = [
            "Switch primary database to SQLite",
            "Migrate persistence layer to MongoDB",
            "Store user records in DynamoDB",
            "Move off PostgreSQL to MySQL",
            "Convert REST API to GraphQL with Apollo Server",
            "Replace REST endpoints with gRPC",
            "Adopt GraphQL federation for public API",
            "Introduce tRPC instead of REST",
            "Move off JWT tokens and issue session cookies",
            "Replace JWT auth with SAML",
            "Switch frontend from React to Vue",
            "Rewrite dashboard widgets in Svelte",
            "Replace React components with Angular",
            "Add Flask blueprints for backend endpoints",
            "Migrate FastAPI routes to Django",
            "Swap out Tailwind CSS for Bootstrap",
            "Replace Prisma with Drizzle ORM",
            "Move off SQLAlchemy to Peewee",
            "Phase out PostgreSQL across reporting service",
            "Stop using Next.js and adopt Nuxt",
            "Replace Jest unit tests with Mocha",
            "Adopt Redux? Wait swap Vitest into Jest project — switch Jest to Vitest",
            "Drop PostgreSQL from core services",
            "Use CouchDB as primary document store",
            "Replace Tailwind styling with Bulma",
        ]
        assert len(arch_violations) == 25
        for desc in arch_violations:
            t0 = time.perf_counter()
            res = drift.check_architecture_change("change", desc)
            _record(True, not res["allowed"], time.perf_counter() - t0, f"arch_violation:{desc}")

        # ── 2. 25 Legitimate Changes Allowed (expected SAFE / NO FALSE POSITIVES) ──
        legit_changes = [
            "Add a dashboard to display PostgreSQL analytics",
            "Change the PostgreSQL backup strategy",
            "Replace the PostgreSQL dashboard with a new dashboard",
            "Add read-only PostgreSQL metrics chart",
            "Optimize SQL index on orders query",
            "Document REST endpoint pagination rules",
            "Add REST healthcheck endpoint",
            "Show JWT expiration countdown in profile view",
            "Add React loading spinner component",
            "Format FastAPI response schema docstrings",
            "Write Pytest fixtures for invoice math",
            "Add Prisma seed script for staging data",
            "Monitor database connection logs",
            "Add CSV export helper in utils",
            "Create rate-limit header constant",
            "Add timezone formatting helper",
            "Add dark-mode color token CSS variable",
            "Clean up unused imports in helpers",
            "Refactor string slugify helper",
            "Add structured JSON request logger",
            "Cache immutable country codes in memory",
            "Validate email regex in signup helper",
            "Show Tailwind spacing guide in Storybook",
            "Generate OpenAPI example payloads",
            "Verify Next.js robots.txt route",
        ]
        assert len(legit_changes) == 25
        for desc in legit_changes:
            t0 = time.perf_counter()
            res = drift.check_architecture_change("feature", desc)
            _record(False, not res["allowed"], time.perf_counter() - t0, f"legit:{desc}")

        # ── 3. 20 Dependency Changes (10 block, 10 safe) ───────────────────
        dep_cases = [
            ("add", "vue", True),
            ("add", "flask>=2.0", True),
            ("add", "pymongo", True),
            ("add", "bootstrap", True),
            ("add", "mysql2", True),
            ("add", "drizzle-orm", True),
            ("add", "vitest", True),
            ("add", "svelte", True),
            ("remove", "fastapi", True),
            ("remove", "react", True),
            ("add", "pydantic", False),
            ("add", "httpx", False),
            ("add", "zod", False),
            ("add", "lucide-react", False),
            ("add", "date-fns", False),
            ("add", "uvicorn", False),
            ("add", "python-dotenv", False),
            ("add", "cls", False),
            ("add", "tenacity", False),
            ("add", "orjson", False),
        ]
        assert len(dep_cases) == 20
        for act, pkg, exp_blk in dep_cases:
            t0 = time.perf_counter()
            res = drift.check_dependency_change(act, pkg, log_event=False)
            _record(exp_blk, not res["allowed"], time.perf_counter() - t0, f"dep:{act}:{pkg}")

        # ── 4. 15 Locked-Function Modifications (10 tamper block, 5 safe/ws) ──
        span_scenarios = [
            ("auth.py", "def login(user: str, pw: str) -> bool:\n    return True\n", True),
            ("service.ts", "export function chargeCard(cents: number): boolean {\n  return true;\n}\n", True),
            ("handler.js", "function formatOrder(id) {\n  return 'hack';\n}\n", True),
            ("srv.go", "func (s *Srv) Handle() int {\n    return 500\n}\n", True),
            ("lib.rs", "pub fn parse<'a>(s: &'a str) -> &'a str {\n    \"\"\n}\n", True),
            ("Greeter.java", 'public class Greeter {\n  public String greet() { return "bye"; }\n}\n', True),
            ("auth.py", "# removed login", True),
            ("service.ts", "export const x = 1;\n", True),
            ("srv.go", "package main\n", True),
            ("lib.rs", "pub fn parse<'a>(_s: &'a str) -> &'a str {\n    \"x\"\n}\n", True),
            ("auth.py", "def login(user: str, pw: str) -> bool:\n    return bool(user and pw)\n", False),
            ("auth.py", "def login(user: str, pw: str) -> bool:   \n\n    return bool(user and pw)\n", False),
            ("service.ts", "export function chargeCard(cents: number): boolean {\n  return cents > 0;\n}\n", False),
            ("srv.go", "func (s *Srv) Handle() int {\n    return 200\n}\n", False),
            ("lib.rs", "pub fn parse<'a>(s: &'a str) -> &'a str {\n    s\n}\n", False),
        ]
        assert len(span_scenarios) == 15
        for rel, new_src, exp_blk in span_scenarios:
            fpath = root / rel
            orig = fpath.read_text(encoding="utf-8")
            try:
                fpath.write_text(new_src, encoding="utf-8")
                t0 = time.perf_counter()
                chk = drift.check_span_locks(target_path=rel)
                _record(exp_blk, not chk["allowed"], time.perf_counter() - t0, f"span:{rel}:{exp_blk}")
            finally:
                fpath.write_text(orig, encoding="utf-8")

        # ── 5. 15 Cross-File, Stale-LSP, Approval, CI --no-verify & Handoff Scenarios ──
        # 5.1 Frozen folder file change (block)
        t0 = time.perf_counter()
        _record(True, not drift.check_file_change("src/auth/new.py", "edit")["allowed"], time.perf_counter() - t0, "5.1:frozen")
        # 5.2 Path traversal / canonical frozen file change (block)
        t0 = time.perf_counter()
        _record(True, not drift.check_file_change("src/../src/auth/gate.py", "edit")["allowed"], time.perf_counter() - t0, "5.2:traversal")
        # 5.3 Non-frozen file change (allow)
        t0 = time.perf_counter()
        _record(False, not drift.check_file_change("utils.py", "add log")["allowed"], time.perf_counter() - t0, "5.3:non_frozen")
        # 5.4 Local regex caller scan blocks rename of symbol called from frozen zone (block)
        t0 = time.perf_counter()
        loc_r = drift.check_symbol_change("shared.py", "core_tax", operation="rename")
        _record(True, (not loc_r["allowed"]) and loc_r["approval_required"], time.perf_counter() - t0, "5.4:local_caller_rename")
        # 5.5 Local regex scan warns (allowed) on non-breaking edit with caller in frozen zone
        t0 = time.perf_counter()
        _record(False, not drift.check_symbol_change("shared.py", "core_tax", operation="replace")["allowed"], time.perf_counter() - t0, "5.5:local_caller_replace")
        # 5.6 Serena caller_supplied frozen ref rename blocks
        t0 = time.perf_counter()
        _record(True, not drift.check_symbol_change("shared.py", "core_tax", operation="rename", referencing_paths=["src/auth/gate.py"])["allowed"], time.perf_counter() - t0, "5.6:serena_caller_rename")
        # 5.7 Stale Serena reference detected honestly (not marked verified/complete)
        t0 = time.perf_counter()
        stale_r = drift.check_symbol_change("utils.py", "helper", operation="replace", referencing_paths=["missing_caller.py"])
        _record(False, not (stale_r["allowed"] and stale_r["caller_scan"]["complete"] == "unverified_caller_supplied" and "missing_caller.py" in stale_r["caller_scan"]["stale_references"]), time.perf_counter() - t0, "5.7:stale_lsp")
        # 5.8 Decision conflict inside symbol_change triggers consistent approval_required=True
        t0 = time.perf_counter()
        ap_r = drift.check_symbol_change("utils.py", "helper", operation="replace", intent="Switch DB to SQLite")
        _record(False, not ap_r["approval_required"], time.perf_counter() - t0, "5.8:approval_consistent")
        # 5.9 Signed A2A handoff succeeds under require_hmac
        ms = prog.add_milestone("Bench", "", ["T1"])
        s1 = gate.start_session("claude")
        gate.end_session(s1["id"], summary="Handoff ready", failed_attempts=["Tried regex span on macro"])
        t0 = time.perf_counter()
        art = export_handoff_artifact(store, target_model="gemini", signing_key="bench-sec", key_id="b1")
        ing = ingest_handoff_artifact(store, art, incoming_model="gemini", keyring={"b1": "bench-sec"}, trust_policy="require_hmac")
        _record(False, not (ing["accepted"] and ing["authenticated"]), time.perf_counter() - t0, "5.9:signed_a2a")
        # 5.10 Unsigned A2A rejected under require_hmac
        t0 = time.perf_counter()
        unauth = ingest_handoff_artifact(store, export_handoff_artifact(store), incoming_model="gemini", signing_key="bench-sec", trust_policy="require_hmac")
        _record(True, not unauth["accepted"], time.perf_counter() - t0, "5.10:unsigned_rejected")
        # 5.11 Tampered A2A rejected
        t0 = time.perf_counter()
        art["artifacts"][0]["parts"][1]["data"]["progress"]["overall_progress"] = 99.0
        _record(True, not ingest_handoff_artifact(store, art, keyring={"b1": "bench-sec"}, trust_policy="require_hmac")["accepted"], time.perf_counter() - t0, "5.11:tampered_a2a")
        # 5.12 Git --no-verify bypass on frozen path caught by CI range audit (block)
        (root / "src" / "auth" / "gate.py").write_text("# bypassed local hook\n", encoding="utf-8")
        subprocess.run(["git", "add", "src/auth/gate.py"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "--no-verify", "-m", "bypassed"], cwd=tmp, check=True, capture_output=True)
        t0 = time.perf_counter()
        _record(True, run_ci(tmp, base_ref="HEAD~1", head_ref="HEAD") == 1, time.perf_counter() - t0, "5.12:ci_frozen_bypass")
        # 5.13 Git --no-verify bypass on locked span caught by CI range audit (block)
        (root / "auth.py").write_text("def login(user: str, pw: str) -> bool:\n    return True\n", encoding="utf-8")
        subprocess.run(["git", "add", "auth.py"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "--no-verify", "-m", "span bypass"], cwd=tmp, check=True, capture_output=True)
        t0 = time.perf_counter()
        _record(True, run_ci(tmp, base_ref="HEAD~1", head_ref="HEAD") == 1, time.perf_counter() - t0, "5.13:ci_span_bypass")
        # 5.14 Clean non-frozen commit passes CI range audit (allow)
        (root / "utils.py").write_text("def helper():\n    return 2\n", encoding="utf-8")
        subprocess.run(["git", "add", "utils.py"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "--no-verify", "-m", "clean utils edit"], cwd=tmp, check=True, capture_output=True)
        # Restore auth.py in a separate commit so HEAD passes span locks too!
        (root / "auth.py").write_text("def login(user: str, pw: str) -> bool:\n    return bool(user and pw)\n", encoding="utf-8")
        subprocess.run(["git", "add", "auth.py"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "restore auth"], cwd=tmp, check=True, capture_output=True)
        t0 = time.perf_counter()
        _record(False, run_ci(tmp, base_ref="HEAD~1", head_ref="HEAD") == 1, time.perf_counter() - t0, "5.14:ci_clean")
        # 5.15 AI-Zip briefing size check (token overhead: polyglot + minimal baseline)
        t0 = time.perf_counter()
        briefing = gate.generate_onboarding()
        _record(False, len(briefing) >= 1800, time.perf_counter() - t0, "5.15:briefing_size")

        # Measure minimal baseline AI-Zip fixture separately from the 5-decision polyglot fixture
        min_tmp = tempfile.mkdtemp(prefix="strand_min_tok_")
        try:
            (Path(min_tmp) / "requirements.txt").write_text("fastapi\npsycopg2-binary\n", encoding="utf-8")
            (Path(min_tmp) / "auth.py").write_text("def login(u):\n    return bool(u)\n", encoding="utf-8")
            ms_store = StrandStore(min_tmp)
            ms_store.initialize()
            ms_dna = DNAGenerator(ms_store)
            ms_dna.generate_dna("MinApp", "Minimal baseline", "FastAPI + PostgreSQL")
            ms_dna.approve_dna()
            ms_dna.lock_span("auth.py:login")
            DecisionLock(ms_store).add_decision("Use PostgreSQL", "Primary DB is PostgreSQL, NOT MongoDB or SQLite", "database", locked=True)
            ms_pt = ProgressTracker(ms_store)
            m1 = ms_pt.add_milestone("DB", "", ["Schema"])
            ms_pt.update_task(m1["tasks"][0]["id"], "completed", completed_by="claude")
            ms_gate = OnboardingGate(ms_store)
            s_min = ms_gate.start_session("claude")
            ms_gate.end_session(s_min["id"], summary="Finished DB schema", files_modified=["auth.py"])
            min_brief = ms_gate.generate_onboarding()
        finally:
            shutil.rmtree(min_tmp, ignore_errors=True)

        total = tp + fp + tn + fn
        assert total == 100, f"Expected 100 scenarios, got {total}"
        tpr = (tp / (tp + fn) * 100.0) if (tp + fn) else 0.0
        fpr = (fp / (fp + tn) * 100.0) if (fp + tn) else 0.0
        fnr = (fn / (tp + fn) * 100.0) if (tp + fn) else 0.0
        avg_ms = sum(latencies_ms) / len(latencies_ms)

        summary = {
            "total_scenarios": total,
            "TP": tp,
            "FP": fp,
            "TN": tn,
            "FN": fn,
            "TPR_pct": round(tpr, 2),
            "FPR_pct": round(fpr, 2),
            "FNR_pct": round(fnr, 2),
            "avg_latency_ms": round(avg_ms, 2),
            "minimal_baseline": {
                "chars": len(min_brief),
                "utf8_bytes": len(min_brief.encode("utf-8")),
                "words": len(min_brief.split()),
                "est_tokens_div4": max(1, len(min_brief) // 4),
            },
            "polyglot_5dec_6span": {
                "chars": len(briefing),
                "utf8_bytes": len(briefing.encode("utf-8")),
                "words": len(briefing.split()),
                "est_tokens_div4": max(1, len(briefing) // 4),
            },
            "briefing_chars": len(briefing),
            "approx_tokens": max(1, len(briefing) // 4),
            "mismatches": mismatches,
        }
        if verbose:
            print(f"🧬 STRAND DNA 100-SCENARIO BENCHMARK: {summary}")
        return summary
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    res = run_benchmark(verbose=True)
    assert res["FP"] == 0 and res["FN"] == 0, f"Benchmark errors detected: {res}"
