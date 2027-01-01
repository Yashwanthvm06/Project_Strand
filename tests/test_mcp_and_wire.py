"""End-to-End MCP Tools, Resources, Prompts, and Subprocess Stdio Wire Protocol Tests."""

import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

from mcp.server.elicitation import AcceptedElicitation

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import strand.server as srv


def test_mcp_server_tools():
    """Verify all 7 MCP tools, 7 resources, 2 prompts, and governance guards."""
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
            upd_blk = await srv.mcp.call_tool("strand_dna", {"action": "update", "section": "frozen_paths", "value": "[]"})
            assert "ERR:" in str(upd_blk), "Generic update must block frozen_paths"
            unf_blk = await srv.mcp.call_tool("strand_dna", {"action": "unfreeze", "value": "src/auth", "confirm_user_approved": True})
            assert unf_blk.is_error is True and "ERR:" in str(unf_blk), "Unfreeze without elicitation must fail closed even if confirm_user_approved=True"

            async def _accept_elicit(self, message, schema):
                return AcceptedElicitation(action="accept", data=schema(confirm=True))

            with patch("mcp.server.mcpserver.Context.elicit", new=_accept_elicit):
                unf_ok = await srv.mcp.call_tool("strand_dna", {"action": "unfreeze", "value": "src/auth"})
            assert not unf_ok.is_error and "UNFROZEN:" in str(unf_ok)
            dec_r = await srv.mcp.call_tool("strand_decisions", {"action": "lock", "title": "PostgreSQL", "description": "Primary DB", "category": "database"})
            assert not dec_r.is_error
            dec_id = str(dec_r).split("[")[2].split("]")[0]
            unlock_blocked = await srv.mcp.call_tool("strand_decisions", {"action": "unlock", "decision_id": dec_id, "confirm_user_approved": True})
            assert unlock_blocked.is_error is True and "ERR:" in str(unlock_blocked), "Unlock without elicitation must fail closed"
            assert not (await srv.mcp.call_tool("strand_progress", {"action": "add_milestone", "title": "M1", "tasks": "T1,T2"})).is_error
            assert not (await srv.mcp.call_tool("strand_session", {"action": "start", "model_name": "gemini"})).is_error
            assert not (await srv.mcp.call_tool("strand_session", {"action": "status"})).is_error
            assert not (await srv.mcp.call_tool("strand_session", {"action": "handoff"})).is_error
            assert not (await srv.mcp.call_tool("strand_session", {"action": "end", "summary": "Done"})).is_error
            end_again = await srv.mcp.call_tool("strand_session", {"action": "end", "summary": "Oops"})
            assert "ERR:" in str(end_again), "Ending with no active un-ended session must return ERR"
            assert not (await srv.mcp.call_tool("strand_session", {"action": "start", "model_name": "claude"})).is_error
            sw_mcp = await srv.mcp.call_tool(
                "strand_session",
                {
                    "action": "switch",
                    "model_name": "gemini",
                    "summary": "Switching at quota limit",
                    "checkpoint": "task=Auth; done=Token helper; rem=Middleware tests; tests_run=false; build_passed=true",
                },
            )
            assert "SWITCHED:" in str(sw_mcp) and "CHECKPOINT:" in str(sw_mcp) and "verify=(tests_run=no, build_passed=yes)" in str(sw_mcp)
            bad_cp = await srv.mcp.call_tool("strand_session", {"action": "switch", "model_name": "gpt", "checkpoint": "{bad json"})
            assert "ERR:" in str(bad_cp)
            assert not (await srv.mcp.call_tool("strand_dna", {"action": "search", "value": "PostgreSQL"})).is_error
            drift_r = await srv.mcp.call_tool("strand_check_drift", {"action_type": "dependency", "action_description": "add vue"})
            assert "BLOCKED" in str(drift_r)
            win_fc = await srv.mcp.call_tool("strand_check_drift", {"action_type": "file_change", "action_description": r"D:\repo\app.py:refactor"})
            assert not win_fc.is_error
            win_sc = await srv.mcp.call_tool("strand_check_drift", {"action_type": "symbol_change", "action_description": r"D:\repo\app.py:Auth.login:replace"})
            assert not win_sc.is_error
            sym_conflict = await srv.mcp.call_tool(
                "strand_check_drift",
                {"action_type": "symbol_change", "action_description": json.dumps({"filepath": "db.py", "name_path": "init", "operation": "replace", "intent": "Switch DB to MongoDB"})},
            )
            assert "APPROVAL_REQUIRED:" in str(sym_conflict)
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


def test_mcp_stdio_wire_protocol():
    """Verify real subprocess stdio JSON-RPC framing across initialize, list, and tool calls."""
    tmp_stdio = tempfile.mkdtemp(prefix="strand_stdio_")
    try:
        with open(os.path.join(tmp_stdio, "pyproject.toml"), "w", encoding="utf-8") as f:
            f.write('[project]\nname = "stdio-app"\ndependencies = ["fastapi>=0.110"]\n')

        proc = subprocess.Popen(
            [sys.executable, "-m", "strand", "--project-root", tmp_stdio],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        try:
            messages = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test", "version": "1.0"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
                {"jsonrpc": "2.0", "id": 4, "method": "prompts/list"},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "strand_setup", "arguments": {"project_name": "StdioTest"}}},
            ]
            assert proc.stdin is not None and proc.stdout is not None
            for msg in messages:
                proc.stdin.write(json.dumps(msg) + "\n")
            proc.stdin.flush()

            responses = {}
            while len(responses) < 5:
                raw_line = proc.stdout.readline()
                if not raw_line:
                    break
                line = raw_line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                if "id" in obj:
                    responses[obj["id"]] = obj
            proc.stdin.close()

            assert 1 in responses and "result" in responses[1], f"Missing initialize: {responses}"
            assert len(responses[2]["result"]["tools"]) == 7
            assert len(responses[3]["result"]["resources"]) == 7
            assert len(responses[4]["result"]["prompts"]) == 2
            assert not responses[5]["result"].get("isError", False)
            print("✅ Real stdio MCP JSON-RPC protocol verified (7 tools, 7 resources, 2 prompts)!")
        finally:
            proc.terminate()
            proc.wait(timeout=5)
    finally:
        shutil.rmtree(tmp_stdio, ignore_errors=True)


if __name__ == "__main__":
    test_mcp_server_tools()
    test_mcp_stdio_wire_protocol()
