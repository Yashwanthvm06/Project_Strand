"""
🧬 Strand DNA — Optional Serena MCP Stdio Bridge (Zero Extra Dependencies)
Connects to a configured Serena MCP server via JSON-RPC over stdio when
`STRAND_SERENA_CMD` is set (e.g. "uvx --from ... serena start-mcp-server --project {root}"),
automatically retrieving semantic symbol bodies and cross-file caller references.
"""

import json
import os
from pathlib import Path
import queue
import re
import shlex
import subprocess
import threading
from typing import List, Optional, Tuple


class SerenaBridge:
    """Lightweight pure-stdlib MCP stdio client for optional Serena LSP integration."""

    __slots__ = ("project_root", "command", "timeout", "_proc", "_next_id")

    def __init__(
        self,
        project_root: Path,
        command: List[str],
        timeout: float = 12.0,
    ):
        self.project_root = Path(project_root)
        self.command = list(command)
        self.timeout = timeout
        self._proc: Optional[subprocess.Popen] = None
        self._next_id = 1

    @classmethod
    def from_env(cls, project_root: Path) -> Optional["SerenaBridge"]:
        """Instantiate SerenaBridge if STRAND_SERENA_CMD is configured, else return None."""
        raw_cmd = os.environ.get("STRAND_SERENA_CMD", "").strip()
        if not raw_cmd:
            return None
        resolved = raw_cmd.replace("{root}", str(Path(project_root).resolve()))
        parts = shlex.split(resolved, posix=(os.name != "nt"))
        # Strip accidental surrounding quotes preserved on Windows shlex
        clean_parts = [p.strip('"') if (len(p) >= 2 and p[0] == p[-1] == '"') else p for p in parts]
        if not clean_parts:
            return None
        return cls(project_root=Path(project_root), command=clean_parts)

    def __enter__(self) -> "SerenaBridge":
        self._proc = subprocess.Popen(
            self.command,
            cwd=str(self.project_root),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self._rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "strand-dna-serena-bridge", "version": "1.0.0"},
            },
        )
        self._notify("notifications/initialized")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        if self._proc is None:
            return
        try:
            if self._proc.stdin:
                self._proc.stdin.close()
        except Exception:
            pass
        try:
            self._proc.terminate()
            self._proc.wait(timeout=3)
        except Exception:
            try:
                self._proc.kill()
            except Exception:
                pass
        self._proc = None

    def _notify(self, method: str) -> None:
        if self._proc is None or self._proc.stdin is None:
            return
        self._proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self._proc.stdin.flush()

    def _rpc(self, method: str, params: dict) -> dict:
        if self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
            raise RuntimeError("SerenaBridge process is not started.")
        req_id = self._next_id
        self._next_id += 1
        self._proc.stdin.write(
            json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}) + "\n"
        )
        self._proc.stdin.flush()

        q: queue.Queue = queue.Queue(maxsize=1)
        proc = self._proc

        def _reader() -> None:
            try:
                while True:
                    raw = proc.stdout.readline()
                    if not raw:
                        q.put(("eof", None))
                        return
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        msg = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if msg.get("id") == req_id:
                        q.put(("msg", msg))
                        return
            except Exception as exc:
                q.put(("err", exc))

        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        try:
            kind, val = q.get(timeout=self.timeout)
        except queue.Empty:
            self.close()
            raise TimeoutError(f"Serena MCP server timed out after {self.timeout}s")
        if kind == "eof":
            raise RuntimeError("Serena MCP server closed stdout unexpectedly.")
        if kind == "err":
            raise RuntimeError(f"SerenaBridge read failed: {val}")
        return val

    def call_tool(self, tool_name: str, arguments: dict) -> str:
        resp = self._rpc("tools/call", {"name": tool_name, "arguments": arguments})
        if "error" in resp:
            raise RuntimeError(f"Serena RPC error: {resp['error']}")
        result = resp.get("result", {})
        if result.get("isError"):
            raise RuntimeError(f"Serena tool error: {result}")
        parts = [c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"]
        return "\n".join(parts)

    def find_symbol_body(
        self, relative_path: str, name_path: str
    ) -> Optional[Tuple[str, str]]:
        """Query Serena `find_symbol` for a symbol body & kind; return (body, kind) or None."""
        pattern = name_path.replace(".", "/")
        text = self.call_tool(
            "find_symbol",
            {
                "name_path_pattern": pattern,
                "relative_path": relative_path,
                "include_body": True,
            },
        )
        if not text.strip():
            return None
        try:
            payload = json.loads(text)
            items = payload if isinstance(payload, list) else payload.get("symbols", [payload])
            for item in items:
                if isinstance(item, dict) and isinstance(item.get("body"), str) and item["body"].strip():
                    return item["body"].rstrip(), str(item.get("kind", ""))
        except json.JSONDecodeError:
            # Some Serena builds return plain text body directly
            return text.rstrip(), ""
        return None

    def find_referencing_paths(self, relative_path: str, name_path: str) -> Optional[List[str]]:
        """Query Serena `find_referencing_symbols` and return normalized referencing file paths."""
        sym_path = name_path.replace(".", "/")
        text = self.call_tool(
            "find_referencing_symbols",
            {
                "name_path": sym_path,
                "relative_path": relative_path,
            },
        )
        if not text.strip():
            return []
        paths: List[str] = []
        seen = set()

        def _add_path(p: str) -> None:
            clean = p.replace("\\", "/").strip()
            while clean.startswith("./"):
                clean = clean[2:]
            if clean and clean not in seen:
                seen.add(clean)
                paths.append(clean)

        try:
            payload = json.loads(text)
            items = payload if isinstance(payload, list) else payload.get("references", payload.get("symbols", [payload]))
            for item in items:
                if isinstance(item, str):
                    _add_path(item)
                elif isinstance(item, dict):
                    for key in ("relative_path", "file", "filepath", "path"):
                        val = item.get(key)
                        if isinstance(val, str) and val.strip():
                            _add_path(val)
                            break
            return paths
        except json.JSONDecodeError:
            for m in re.finditer(r"([A-Za-z0-9_./\\-]+\.[A-Za-z0-9]+)", text):
                _add_path(m.group(1))
            return paths
