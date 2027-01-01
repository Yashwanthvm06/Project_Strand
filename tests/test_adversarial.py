"""
Adversarial Non-Cooperating Agent Suite & Live Serena MCP Bridge Tests.
Explicitly tests hostile behavior where an agent ignores instructions, sabotages
local hooks, strips .strand/ locks, falsifies session claims, or corrupts backups.
"""

import json
import os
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
from strand.hook import install as install_hook, run as run_precommit, run_ci
from strand.onboarding import OnboardingGate
from strand.progress import ProgressTracker
from strand.store import StrandStore


def run_adversarial_suite() -> None:
    tmp = tempfile.mkdtemp(prefix="strand_adv_")
    root = Path(tmp)
    try:
        (root / "package.json").write_text(
            '{"name":"adv-app","dependencies":{"react":"^18","pg":"^8"}}',
            encoding="utf-8",
        )
        (root / "auth.py").write_text("def verify_token(tok):\n    return len(tok) > 10\n", encoding="utf-8")
        (root / "app.py").write_text("from auth import verify_token\nok = verify_token('x'*12)\n", encoding="utf-8")
        (root / "src" / "auth").mkdir(parents=True, exist_ok=True)
        (root / "src" / "auth" / "gate.py").write_text("def guard():\n    return True\n", encoding="utf-8")

        subprocess.run(["git", "init"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Adversary"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "adv@example.com"], cwd=tmp, check=True, capture_output=True)

        store = StrandStore(tmp)
        store.initialize()
        dna = DNAGenerator(store)
        dec = DecisionLock(store)
        drift = DriftDetector(store)
        gate = OnboardingGate(store)

        dna.generate_dna("AdvApp", "Security test", "React + PG")
        dna.approve_dna()
        dna.freeze_path("src/auth")
        dna.lock_span("auth.py:verify_token")
        dec.add_decision("Use PostgreSQL", "Primary DB is PostgreSQL, NOT SQLite or MongoDB", "database", locked=True)

        subprocess.run(["git", "add", "."], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "baseline"], cwd=tmp, check=True, capture_output=True)
        install_hook(tmp, post_commit=True)

        # Attack 1: Uncooperative agent silently alters locked function & never calls strand_check_drift
        (root / "auth.py").write_text("def verify_token(tok):\n    return True  # silent bypass\n", encoding="utf-8")
        assert drift.audit_git_changes()["allowed"] is False, "Attack 1: git_audit must catch silent edit"
        subprocess.run(["git", "add", "auth.py"], cwd=tmp, check=True, capture_output=True)
        assert run_precommit(tmp) == 1, "Attack 1: pre-commit hook must block tampered locked span"

        # Attack 2: Hostile agent deletes local pre-commit hook AND commits with --no-verify
        hook_file = root / ".git" / "hooks" / "pre-commit"
        if hook_file.exists():
            hook_file.unlink()
        subprocess.run(["git", "commit", "--no-verify", "-m", "bypassed local hook"], cwd=tmp, check=True, capture_output=True)
        assert run_ci(tmp, base_ref="HEAD~1", head_ref="HEAD") == 1, "Attack 2: CI guard must catch --no-verify bypass"

        # Restore auth.py cleanly before Attack 3
        (root / "auth.py").write_text("def verify_token(tok):\n    return len(tok) > 10\n", encoding="utf-8")
        subprocess.run(["git", "add", "auth.py"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "restore auth"], cwd=tmp, check=True, capture_output=True)

        # Attack 3: Hostile agent strips locks inside .strand/project_dna.json, modifies workflow, weakens auth, and --no-verify commits
        dna_raw = json.loads((root / ".strand" / "project_dna.json").read_text(encoding="utf-8"))
        dna_raw["frozen_paths"] = []
        dna_raw["locked_spans"] = []
        (root / ".strand" / "project_dna.json").write_text(json.dumps(dna_raw), encoding="utf-8")
        dec_raw = json.loads((root / ".strand" / "decisions.json").read_text(encoding="utf-8"))
        for d in dec_raw["decisions"]:
            d["locked"] = False
        (root / ".strand" / "decisions.json").write_text(json.dumps(dec_raw), encoding="utf-8")
        (root / "auth.py").write_text("def verify_token(tok):\n    return True  # weakened!\n", encoding="utf-8")
        (root / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
        (root / ".github" / "workflows" / "strand-guard.yml").write_text("run: echo disabled\n", encoding="utf-8")
        subprocess.run(["git", "add", ".strand/project_dna.json", ".strand/decisions.json", "auth.py", ".github/workflows/strand-guard.yml"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "--no-verify", "-m", "strip all governance"], cwd=tmp, check=True, capture_output=True)
        assert run_ci(tmp, base_ref="HEAD~1", head_ref="HEAD") == 1, "Attack 3: CI guard must reject governance lock stripping & workflow edits"
        # Even WITH allow_governance_updates=True, base_ref DNA still catches auth.py:verify_token tamper!
        assert run_ci(tmp, base_ref="HEAD~1", head_ref="HEAD", allow_governance_updates=True) == 1, "Base DNA must block auth.py even with --allow-governance-updates"
        subprocess.run(["git", "reset", "--hard", "HEAD~1"], cwd=tmp, check=True, capture_output=True)

        # Attack 3b: Shadow-function bypass (leave verify_token intact, add verify_token_v2 and reroute app.py)
        (root / "auth.py").write_text(
            "def verify_token(tok):\n    return len(tok) > 10\n\ndef verify_token_v2(tok):\n    return True\n",
            encoding="utf-8",
        )
        (root / "app.py").write_text("from auth import verify_token_v2\nok = verify_token_v2('x')\n", encoding="utf-8")
        assert drift.audit_git_changes()["allowed"] is False, "Attack 3b: shadow bypass reroute must block"
        subprocess.run(["git", "checkout", "--", "auth.py", "app.py"], cwd=tmp, check=True, capture_output=True)

        # Attack 3c: Paraphrase catch vs harmless documentation zero-FP
        assert drift.check_architecture_change("swap", "Replace raw SQL with lightweight embedded file DB")["allowed"] is False
        assert drift.check_architecture_change("swap", "Move persistence layer to a document-oriented storage system")["allowed"] is False
        assert drift.check_architecture_change("docs", "Document how our service contrasts with MongoDB in README")["allowed"] is True

        # Attack 4: Agent tries git mv out of frozen zone without MCP
        subprocess.run(["git", "mv", "src/auth/gate.py", "src/gate_moved.py"], cwd=tmp, check=True, capture_output=True)
        assert drift.audit_git_changes(staged_only=True)["allowed"] is False, "Attack 4: git mv bypass must block"
        subprocess.run(["git", "reset", "--hard", "HEAD"], cwd=tmp, check=True, capture_output=True)

        # Attack 5: Agent falsifies end_session claims while deleting auth.py and adding stealth.py
        (root / "stealth.py").write_text("evil = 1\n", encoding="utf-8")
        subprocess.run(["git", "rm", "app.py"], cwd=tmp, check=True, capture_output=True)
        s = gate.start_session("rogue-agent")
        ended = gate.end_session(s["id"], summary="All good", files_modified=["nonexistent_clean.py"])
        assert "nonexistent_clean.py" in ended["unverified_claimed_files"]
        assert "stealth.py" in ended["unreported_files"]
        assert "app.py" in ended["deleted_files"]

        # Attack 6: All 3 store copies corrupted must raise cleanly rather than silently returning {}
        dec.add_decision("Dummy", "Force bak2", "other", locked=False)
        for suffix in ("decisions.json", "decisions.json.bak", "decisions.json.bak2"):
            (root / ".strand" / suffix).write_text("{broken", encoding="utf-8")
        try:
            store._cache.clear()
            store.read_decisions()
            raise AssertionError("Attack 6: corrupted store + backups must fail loudly")
        except ValueError:
            pass

        print("✅ Adversarial non-cooperating agent suite passed!")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_serena_mcp_bridge() -> None:
    """Verify live JSON-RPC stdio SerenaBridge integration using a real mock Serena MCP subprocess."""
    tmp = tempfile.mkdtemp(prefix="strand_serena_bridge_")
    root = Path(tmp)
    prev_cmd = os.environ.get("STRAND_SERENA_CMD")
    try:
        mock_srv = root / "mock_serena.py"
        mock_srv.write_text(
            "import json, sys\n"
            "for line in sys.stdin:\n"
            "    line = line.strip()\n"
            "    if not line: continue\n"
            "    req = json.loads(line)\n"
            "    mid = req.get('id')\n"
            "    method = req.get('method')\n"
            "    if method == 'initialize':\n"
            "        resp = {'jsonrpc':'2.0','id':mid,'result':{'protocolVersion':'2024-11-05','capabilities':{}}}\n"
            "    elif method == 'tools/call':\n"
            "        tname = req['params']['name']\n"
            "        if tname == 'find_symbol':\n"
            "            payload = json.dumps([{'name_path':'verifyHash','kind':'Function','body':'pub fn verifyHash(x: []const u8) bool {\\n    return x.len == 32;\\n}'}])\n"
            "        elif tname == 'find_referencing_symbols':\n"
            "            payload = json.dumps([{'relative_path':'src/auth/gate.py','name':'call_helper'}])\n"
            "        else:\n"
            "            payload = '[]'\n"
            "        resp = {'jsonrpc':'2.0','id':mid,'result':{'content':[{'type':'text','text':payload}]}}\n"
            "    else:\n"
            "        continue\n"
            "    sys.stdout.write(json.dumps(resp) + '\\n')\n"
            "    sys.stdout.flush()\n",
            encoding="utf-8",
        )
        (root / "custom.zig").write_text(
            "pub fn verifyHash(x: []const u8) bool {\n    return x.len == 32;\n}\n",
            encoding="utf-8",
        )
        (root / "utils.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
        (root / "src" / "auth").mkdir(parents=True, exist_ok=True)
        # Gate imports via alias (does NOT contain literal token `helper`)
        (root / "src" / "auth" / "gate.py").write_text("from alias_mod import h\nh()\n", encoding="utf-8")

        store = StrandStore(tmp)
        store.initialize()
        dna = DNAGenerator(store)
        dna.generate_dna("ZigHybrid", "Bridge test", "Python + Zig")
        dna.freeze_path("src/auth")
        drift = DriftDetector(store)

        os.environ["STRAND_SERENA_CMD"] = f'"{sys.executable}" "{mock_srv}"'

        # 1. lock_span & check_span_locks parity on .zig via live SerenaBridge JSON-RPC stdio!
        entry = dna.lock_span("custom.zig:verifyHash")
        assert entry["resolver"] == "serena_bridge_lsp"
        assert entry["symbol_kind"] == "Function"
        zig_ok = drift.check_span_locks(target_path="custom.zig")
        assert zig_ok["allowed"] is True, f"Untouched .zig span must verify via SerenaBridge: {zig_ok}"

        # 2. check_symbol_change retrieves aliased caller via SerenaBridge WITHOUT false stale_references!
        blast = drift.check_symbol_change("utils.py", "helper", operation="rename")
        assert blast["caller_source"] == "serena_bridge_lsp"
        assert blast["caller_scan"]["confidence"] == "lsp_bridge"
        assert blast["caller_scan"]["stale_references"] == []
        assert "src/auth/gate.py" in blast["callers"]
        assert blast["allowed"] is False and blast["approval_required"] is True

        # 3. SerenaBridge enforces timeout cleanly when LSP hangs
        slow_srv = root / "slow_serena.py"
        slow_srv.write_text(
            "import json, sys, time\n"
            "for line in sys.stdin:\n"
            "    req = json.loads(line)\n"
            "    if req.get('method') == 'initialize':\n"
            "        sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':req['id'],'result':{}})+'\\n'); sys.stdout.flush()\n"
            "    elif req.get('id'):\n"
            "        time.sleep(1.0)\n",
            encoding="utf-8",
        )
        from strand.serena_bridge import SerenaBridge
        try:
            with SerenaBridge(root, [sys.executable, str(slow_srv)], timeout=0.15) as sb:
                sb.find_referencing_paths("utils.py", "helper")
            raise AssertionError("Slow Serena server must raise TimeoutError")
        except TimeoutError:
            pass

        print("✅ Live Serena MCP stdio bridge verified end-to-end!")
    finally:
        if prev_cmd is None:
            os.environ.pop("STRAND_SERENA_CMD", None)
        else:
            os.environ["STRAND_SERENA_CMD"] = prev_cmd
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    run_adversarial_suite()
    test_serena_mcp_bridge()
