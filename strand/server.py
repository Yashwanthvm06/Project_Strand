"""
🧬 Strand DNA — MCP Server (Token-Optimized)
"""

import argparse
from datetime import datetime
import json
import os
import sys
from typing import Literal, Optional, Union

from mcp.server.mcpserver import AcceptedElicitation, Context, MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, Field

from . import __version__

from .store import StrandStore
from .dna import DNAGenerator
from .decisions import DecisionLock
from .onboarding import OnboardingGate
from .progress import ProgressTracker
from .drift import DriftDetector


INSTRUCTIONS = (
    "Strand DNA: manage project continuity invisibly from plain English. "
    "Call `strand_session(action='start', model_name='<model>')` first. "
    "Call `strand_check_drift` before dep/arch/git changes (stop if BLOCKED). "
    "Update tasks via `strand_progress` and call `strand_session(action='end'|'switch')` when done or switching."
)

mcp = MCPServer("strand-dna", instructions=INSTRUCTIONS)

PROJECT_ROOT = os.environ.get(
    "STRAND_PROJECT_ROOT",
    sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else os.getcwd(),
)

class _Container:
    """Lazy DI container with __slots__ so services allocate RAM only on first use."""

    __slots__ = ("_store", "_dna", "_decisions", "_onboarding", "_progress", "_drift")

    def __init__(self, project_root: str):
        self.reset(StrandStore(project_root))

    def reset(self, new_store: StrandStore) -> None:
        self._store = new_store
        self._dna = None
        self._decisions = None
        self._onboarding = None
        self._progress = None
        self._drift = None

    @property
    def store(self) -> StrandStore:
        return self._store

    @property
    def dna(self) -> DNAGenerator:
        if self._dna is None:
            self._dna = DNAGenerator(self._store)
        return self._dna

    @property
    def decisions(self) -> DecisionLock:
        if self._decisions is None:
            self._decisions = DecisionLock(self._store)
        return self._decisions

    @property
    def onboarding(self) -> OnboardingGate:
        if self._onboarding is None:
            self._onboarding = OnboardingGate(self._store)
        return self._onboarding

    @property
    def progress(self) -> ProgressTracker:
        if self._progress is None:
            self._progress = ProgressTracker(self._store)
        return self._progress

    @property
    def drift(self) -> DriftDetector:
        if self._drift is None:
            self._drift = DriftDetector(self._store)
        return self._drift


_c = _Container(PROJECT_ROOT)


def set_project_root(project_root: str) -> None:
    """Rebind the server container to a different project root (useful in tests)."""
    _c.reset(StrandStore(project_root))


def _compact_json(data: dict) -> str:
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


def _tool_ok(text: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=text)], isError=False)


def _tool_err(text: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=text)], isError=True)


def _not_initialized_err() -> CallToolResult:
    return _tool_err(
        f"ERR: No .strand/ initialized at '{_c.store.project_root}'. "
        "Pass --project-root <repo> (or set STRAND_PROJECT_ROOT), or call strand_setup first."
    )


def _split_list_arg(raw: Union[list[str], str]) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    return [x.strip() for x in str(raw).split(",") if x.strip()] if raw else []


class _ConfirmHumanApproval(BaseModel):
    confirm: bool = Field(
        default=False,
        description="Set true only if the human explicitly approves unlocking or unfreezing.",
    )


async def _require_human_confirmation(
    ctx: Optional[Context],
    prompt_msg: str,
    cli_cmd: str,
) -> Optional[CallToolResult]:
    """Fail-closed human confirmation via MCP elicitation; directs non-elicitation clients to interactive CLI."""
    if ctx is None:
        return _tool_err(f"ERR: Human confirmation required. Run interactively via CLI: `{cli_cmd}`.")
    try:
        res = await ctx.elicit(message=prompt_msg, schema=_ConfirmHumanApproval)
    except Exception:
        return _tool_err(
            f"ERR: Human confirmation via MCP elicitation is unavailable; run interactively via CLI: `{cli_cmd}`."
        )
    if isinstance(res, AcceptedElicitation) and getattr(res, "data", None) and getattr(res.data, "confirm", False) is True:
        return None
    return _tool_err("ERR: User declined or cancelled human confirmation.")


def _status_line() -> str:
    dna = _c.dna.get_dna()
    prog = _c.progress.get_progress()
    locked_count = len(_c.decisions.list_decisions(locked_only=True))
    total_decisions = len(_c.decisions.list_decisions())
    next_task_obj = _c.progress.get_next_task()
    next_task = next_task_obj["title"] if next_task_obj else "none"
    total_ms = len(prog["milestones"])
    completed_ms = sum(1 for ms in prog["milestones"] if ms["status"] == "completed")
    pct = prog.get("overall_progress", 0)
    return (
        f"PROJECT:{dna.get('project_name', 'Unknown')} | "
        f"PROGRESS:{pct:.1f}% ({completed_ms}/{total_ms} ms) | "
        f"PHASE:{dna.get('current_phase') or 'active'} | "
        f"LOCKS:{locked_count}/{total_decisions} | "
        f"SESSIONS:{dna.get('ai_sessions_count', 0)} | "
        f"APPROVED:{'Yes' if dna.get('approved_by_user') else 'No'} | "
        f"NEXT:{next_task}"
    )


def _split_colon_fields(raw: str, maxsplit: int = -1) -> list:
    """Split ':' fields while keeping Windows drive letters (e.g. D:\\repo\\a.py) intact."""
    if len(raw) >= 2 and raw[0].isalpha() and raw[1] == ":":
        rest = raw[2:].split(":", maxsplit) if maxsplit >= 0 else raw[2:].split(":")
        return [raw[:2] + rest[0]] + rest[1:]
    return raw.split(":", maxsplit) if maxsplit >= 0 else raw.split(":")


def _has_span_colon(raw: str) -> bool:
    """Return True if raw contains a ':' beyond any Windows drive-letter prefix."""
    tail = raw[2:] if (len(raw) >= 2 and raw[0].isalpha() and raw[1] == ":") else raw
    return ":" in tail


@mcp.tool(
    annotations=ToolAnnotations(
        title="Setup Strand DNA",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def strand_setup(
    project_name: str = Field("", description="Project name stored in DNA."),
    problem_statement: str = Field("", description="Problem statement the project solves."),
    proposed_solution: str = Field("", description="Approved high-level solution approach."),
    rescan: bool = Field(False, description="Rescan existing initialized repo instead of creating DNA."),
    auto_rules: bool = Field(False, description="Write mandatory onboarding snippet to CLAUDE.md/.cursorrules/AGENTS.md/GEMINI.md."),
    git_hook: bool = Field(False, description="Install local pre-commit & post-commit Git hooks."),
) -> CallToolResult:
    """Initialize Strand DNA or rescan stack/structure (git_hook=True installs pre-commit enforcement)."""
    if rescan:
        if not _c.store.is_initialized():
            return _not_initialized_err()
        dna = _c.dna.rescan()
        ts = dna["tech_stack"]
        return _tool_ok(
            f"OK rescan | lang={','.join(ts['languages'])} | "
            f"fw={','.join(ts['frameworks'])} | db={','.join(ts['databases'])} | "
            f"tools={','.join(ts['tools'])}"
        )

    _c.store.initialize()
    dna = _c.dna.generate_dna(project_name, problem_statement, proposed_solution)
    rules_written = _c.dna.write_client_rules() if auto_rules else []
    hook_installed = False
    if git_hook:
        from .hook import install as install_hook
        try:
            install_hook(str(_c.store.project_root), post_commit=True)
            hook_installed = True
        except (RuntimeError, FileExistsError):
            hook_installed = False
    ts = dna["tech_stack"]
    return _tool_ok(
        _compact_json(
            {
                "status": "initialized",
                "project": dna["project_name"],
                "lang": ts["languages"],
                "fw": ts["frameworks"],
                "db": ts["databases"],
                "tools": ts["tools"],
                "rules_written": rules_written,
                "git_hook": hook_installed,
            }
        )
    )


def _parse_checkpoint_arg(raw: str) -> Optional[dict]:
    """Parse optional JSON or 'done=a,b; rem=c,d; tests_run=true; build_passed=false' checkpoint string."""
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("{"):
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            raise ValueError("checkpoint JSON must be an object.")
        return parsed
    out: dict = {}
    for seg in text.split(";"):
        if "=" not in seg:
            continue
        k, v = seg.split("=", 1)
        key = k.strip().lower()
        val = v.strip()
        if key in ("task",):
            out["task"] = val
        elif key in ("done", "completed"):
            out["completed"] = [x.strip() for x in val.split(",") if x.strip()]
        elif key in ("rem", "remaining"):
            out["remaining"] = [x.strip() for x in val.split(",") if x.strip()]
        elif key in ("tests_run", "build_passed"):
            out.setdefault("verification", {})[key] = val.lower() in ("1", "true", "yes", "pass", "passed")
    if not out:
        raise ValueError("checkpoint must be a JSON object or key=value pairs (done=...; rem=...; tests_run=true).")
    return out


@mcp.tool(
    annotations=ToolAnnotations(
        title="Manage AI Session & Handoff",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=False,
    )
)
def strand_session(
    action: Literal["start", "end", "switch", "handoff", "ingest_handoff", "status"] = Field(
        "start", description="Session lifecycle operation."
    ),
    model_name: str = Field("unknown", description="Current or target model name (e.g. claude, gemini, gpt)."),
    session_id: str = Field("", description="Session ID (auto-detects latest active session when omitted)."),
    summary: str = Field("", description="Session summary (or 'a2a' / A2A JSON payload for handoff/ingest_handoff)."),
    work_done: Union[list[str], str] = Field("", description="Completed items as array or comma-separated text."),
    files_modified: Union[list[str], str] = Field("", description="Modified paths as array or comma-separated text."),
    failed_attempts: Union[list[str], str] = Field("", description="Failed approaches not to repeat."),
    unresolved: Union[list[str], str] = Field("", description="Unresolved items remaining."),
    checkpoint: str = Field("", description="Optional structured checkpoint JSON or 'done=...; rem=...; tests_run=false'."),
) -> CallToolResult:
    """Manage sessions: action=start|end|switch|handoff|ingest_handoff|status."""
    if not _c.store.is_initialized():
        return _not_initialized_err()

    if action == "start":
        session = _c.onboarding.start_session(model_name)
        return _tool_ok(
            f"SESSION:{session['id']}\n{_c.onboarding.generate_onboarding(exclude_session_id=session['id'])}"
        )

    if action == "status":
        return _tool_ok(_status_line())

    if action == "end":
        if not session_id:
            sess_list = _c.store.read_sessions().get("sessions", [])
            active = [
                s for s in sess_list
                if s.get("ended_at") is None and s.get("model") != "git-post-commit"
            ]
            if not active:
                return _tool_err("ERR: No active un-ended session. Pass session_id from action='start'.")
            session_id = active[-1]["id"]
        try:
            cp_dict = _parse_checkpoint_arg(checkpoint)
            work_list = _split_list_arg(work_done)
            files_list = _split_list_arg(files_modified)
            failed_list = _split_list_arg(failed_attempts)
            unresolved_list = _split_list_arg(unresolved)
            session = _c.onboarding.end_session(
                session_id,
                summary,
                work_list,
                files_list,
                auto_capture=True,
                failed_attempts=failed_list or None,
                unresolved=unresolved_list or None,
                checkpoint=cp_dict,
            )
            return _tool_ok(
                f"OK session ended ({session['id']}): {session['summary']} "
                f"[{len(session['work_done'])} items, {len(session['files_modified'])} files]"
            )
        except (ValueError, json.JSONDecodeError) as e:
            return _tool_err(f"ERR: {e}")

    if action == "switch":
        try:
            cp_dict = _parse_checkpoint_arg(checkpoint)
            work_list = _split_list_arg(work_done)
            files_list = _split_list_arg(files_modified)
            failed_list = _split_list_arg(failed_attempts)
            unresolved_list = _split_list_arg(unresolved)
            want_a2a = summary.strip().lower() == "a2a"
            res = _c.onboarding.switch_session(
                target_model=model_name,
                session_id=session_id,
                summary="" if want_a2a else summary,
                work_done=work_list,
                files_modified=files_list,
                failed_attempts=failed_list or None,
                unresolved=unresolved_list or None,
                checkpoint=cp_dict,
                auto_capture=True,
            )
            if want_a2a:
                from .a2a import export_handoff_artifact
                return _tool_ok(_compact_json(export_handoff_artifact(_c.store, target_model=res["target_model"])))
            closed = res["closed_session"]
            return _tool_ok(
                f"SWITCHED:{closed['id']} -> {res['target_model']} "
                f"[{len(closed['work_done'])} items, {len(closed['files_modified'])} files]\n"
                f"{res['next_onboarding']}"
            )
        except (ValueError, json.JSONDecodeError) as e:
            return _tool_err(f"ERR: {e}")

    if action == "handoff":
        if summary.strip().lower() == "a2a":
            from .a2a import export_handoff_artifact
            return _tool_ok(_compact_json(export_handoff_artifact(_c.store, target_model=model_name)))
        dna = _c.dna.get_dna()
        parts = [f"HANDOFF: {dna.get('project_name', 'Unknown')}"]
        sess_list = _c.store.read_sessions().get("sessions", [])
        completed_prev = [
            s for s in sess_list
            if s.get("ended_at") is not None or bool(s.get("summary"))
        ]
        if completed_prev:
            last = completed_prev[-1]
            parts.append(f"LAST:[{last.get('model','?')}] {last.get('summary','')}")
            if last.get("files_modified"):
                parts.append(f"FILES:{','.join(last['files_modified'][:8])}")
            if last.get("unverified_claimed_files"):
                parts.append(f"CLAIM_MISMATCH:{','.join(last['unverified_claimed_files'][:4])}")
            if last.get("deleted_files"):
                parts.append(f"DELETED:{','.join(last['deleted_files'][:4])}")
            if last.get("failed_attempts"):
                parts.append(f"FAILED:{'; '.join(last['failed_attempts'][:4])}")
            if last.get("unresolved"):
                parts.append(f"UNRESOLVED:{'; '.join(last['unresolved'][:4])}")
        if dna.get("frozen_paths"):
            parts.append(f"FROZEN:{','.join(dna['frozen_paths'])}")
        if dna.get("locked_spans"):
            parts.append(f"SPANS:{','.join(s['path'] + ':' + s['symbol'] for s in dna['locked_spans'])}")
        parts.append(_c.progress.get_progress_report(compact=True))
        parts.append(_c.decisions.get_locked_constraints(compact=True))
        if dna.get("guidelines"):
            parts.append(f"GUIDELINES:{'; '.join(dna['guidelines'])}")
        if dna.get("constraints"):
            parts.append(f"CONSTRAINTS:{'; '.join(dna['constraints'])}")
        return _tool_ok("\n".join(parts))

    if action == "ingest_handoff":
        from .a2a import ingest_handoff_artifact
        try:
            payload = json.loads(summary)
        except (json.JSONDecodeError, TypeError):
            return _tool_err("ERR: Pass valid A2A handoff JSON in 'summary'.")
        res = ingest_handoff_artifact(_c.store, payload, incoming_model=model_name)
        return _tool_ok(_compact_json(res))

    return _tool_err("ERR: action must be start|end|switch|handoff|ingest_handoff|status")


@mcp.tool(
    annotations=ToolAnnotations(
        title="Manage Project DNA & Span Locks",
        readOnlyHint=False,
        destructiveHint=True,
        idempotentHint=False,
        openWorldHint=False,
    )
)
async def strand_dna(
    action: Literal[
        "get", "approve", "update", "add_guideline", "add_constraint",
        "freeze", "unfreeze", "global_rule", "search",
    ] = Field("get", description="DNA management operation."),
    section: str = Field("", description="Dotted DNA field path for update (e.g. 'architecture.pattern')."),
    value: str = Field("", description="Value, file/span spec ('file.py:symbol'), or search query."),
    full: bool = Field(False, description="Return full DNA JSON on action='get'."),
    confirm_user_approved: bool = Field(False, description="Deprecated; unfreeze uses interactive MCP elicitation or CLI."),
    ctx: Optional[Context] = None,
) -> CallToolResult:
    """Manage DNA: action=get|approve|update|add_guideline|add_constraint|freeze|unfreeze|global_rule|search."""
    if not _c.store.is_initialized():
        return _not_initialized_err()

    if action == "get":
        data = _c.dna.get_dna() if full else _c.dna.get_compact_dna()
        return _tool_ok(_compact_json(data))

    if action == "approve":
        dna = _c.dna.approve_dna()
        return _tool_ok(f"OK DNA approved ({dna.get('approved_at')}).")

    if action == "update":
        if not section:
            return _tool_err("ERR: Provide 'section' and 'value'.")
        parts = section.split(".")
        updates = {}
        current = updates
        for i, part in enumerate(parts):
            if i == len(parts) - 1:
                try:
                    current[part] = json.loads(value)
                except (json.JSONDecodeError, TypeError):
                    current[part] = value
            else:
                current[part] = {}
                current = current[part]
        try:
            _c.dna.update_dna(updates)
            return _tool_ok(f"OK updated {section}.")
        except ValueError as e:
            return _tool_err(f"ERR: {e}")

    if action == "add_guideline":
        if not value:
            return _tool_err("ERR: Provide guideline in 'value'.")
        _c.dna.add_guideline(value)
        return _tool_ok(f"OK guideline added: {value}")

    if action == "add_constraint":
        if not value:
            return _tool_err("ERR: Provide constraint in 'value'.")
        _c.dna.add_constraint(value)
        return _tool_ok(f"OK constraint added: {value}")

    if action == "freeze":
        if not value:
            return _tool_err("ERR: Provide file/folder path or 'file.py:func' span in 'value'.")
        try:
            if _has_span_colon(value):
                entry = _c.dna.lock_span(value)
                return _tool_ok(f"LOCKED_SPAN: {entry['path']}:{entry['symbol']} ({entry['sha256'][:12]})")
            _c.dna.freeze_path(value)
            return _tool_ok(f"FROZEN: {value}")
        except ValueError as e:
            return _tool_err(f"ERR: {e}")

    if action == "unfreeze":
        if not value:
            return _tool_err("ERR: Provide file/folder path or 'file.py:func' span in 'value'.")
        err_res = await _require_human_confirmation(
            ctx,
            f"Confirm human approval to unfreeze/unlock protected target '{value}'?",
            f"python -m strand unfreeze {value} --project-root \"{_c.store.project_root}\"",
        )
        if err_res is not None:
            return err_res
        try:
            if _has_span_colon(value):
                _c.dna.unlock_span(value)
                _c.drift._log_drift_event(
                    "span_unlock",
                    {"allowed": True, "filepath": value, "warnings": [{"type": "span_unlock", "message": f"Unlocked span '{value}' via human confirmation."}]},
                    "warning",
                )
                return _tool_ok(f"UNLOCKED_SPAN: {value}")
            _c.dna.unfreeze_path(value)
            _c.drift._log_drift_event(
                "path_unfreeze",
                {"allowed": True, "filepath": value, "warnings": [{"type": "path_unfreeze", "message": f"Unfroze path '{value}' via human confirmation."}]},
                "warning",
            )
            return _tool_ok(f"UNFROZEN: {value}")
        except ValueError as e:
            return _tool_err(f"ERR: {e}")

    if action == "global_rule":
        if not value:
            return _tool_err("ERR: Provide rule text in 'value'.")
        try:
            rules = _c.dna.add_global_rule(value)
            return _tool_ok(f"OK global rule saved ({len(rules)} total).")
        except ValueError as e:
            return _tool_err(f"ERR: {e}")

    if action == "search":
        if not value:
            return _tool_err("ERR: Provide search query in 'value'.")
        hits = _c.dna.search_memory(value)
        if not hits:
            return _tool_ok("No matches found.")
        return _tool_ok("\n".join(f"[{h['type']}] {h['match']}" for h in hits))

    return _tool_err("ERR: action must be get|approve|update|add_guideline|add_constraint|freeze|unfreeze|global_rule|search")


@mcp.tool(
    annotations=ToolAnnotations(
        title="Manage Decision Locks",
        readOnlyHint=False,
        destructiveHint=True,
        idempotentHint=False,
        openWorldHint=False,
    )
)
async def strand_decisions(
    action: Literal["list", "lock", "unlock"] = Field("list", description="Decision operation."),
    title: str = Field("", description="Short decision title (required for lock)."),
    description: str = Field("", description="Decision rule/constraint description (required for lock)."),
    category: str = Field("", description="Category: stack|architecture|pattern|dependency|structure|workflow|convention|api|database|other."),
    reason: str = Field("", description="Rationale for the decision."),
    decision_id: str = Field("", description="Decision ID (required for unlock)."),
    locked_only: bool = Field(False, description="Filter list to locked decisions only."),
    confirm_user_approved: bool = Field(False, description="Deprecated; unlock uses interactive MCP elicitation or CLI."),
    deny_packages: Union[list[str], str] = Field("", description="Explicit blocked package names for deterministic checking."),
    allow_packages: Union[list[str], str] = Field("", description="Explicit allowed package names for this decision."),
    ctx: Optional[Context] = None,
) -> CallToolResult:
    """Manage locked decisions: action=list|lock|unlock. unlock requires MCP human elicitation or interactive CLI."""
    if not _c.store.is_initialized():
        return _not_initialized_err()

    if action == "lock":
        if not title or not description:
            return _tool_err("ERR: 'title' and 'description' required.")
        dec = _c.decisions.add_decision(
            title,
            description,
            category or "other",
            locked=True,
            reason=reason,
            deny_packages=_split_list_arg(deny_packages) or None,
            allow_packages=_split_list_arg(allow_packages) or None,
        )
        return _tool_ok(f"LOCKED [{dec['id']}] [{dec['category']}] {dec['title']}")

    if action == "unlock":
        if not decision_id:
            return _tool_err("ERR: Provide 'decision_id'.")
        err_res = await _require_human_confirmation(
            ctx,
            f"Confirm human approval to unlock decision '{decision_id}'?",
            f"python -m strand unlock {decision_id} --project-root \"{_c.store.project_root}\"",
        )
        if err_res is not None:
            return err_res
        try:
            dec = _c.decisions.unlock_decision(decision_id)
            _c.drift._log_drift_event(
                "decision_unlock",
                {"allowed": True, "warnings": [{"type": "decision_unlock", "message": f"Unlocked decision '{dec['id']}' ({dec['title']}) via human confirmation."}]},
                "warning",
            )
            return _tool_ok(f"UNLOCKED [{dec['id']}] {dec['title']}")
        except ValueError as e:
            return _tool_err(f"ERR: {e}")

    if action == "list":
        decisions = _c.decisions.list_decisions(
            category=category if category else None,
            locked_only=locked_only,
        )
        if not decisions:
            return _tool_ok("No decisions found.")
        lines = []
        for dec in decisions:
            tag = "🔒" if dec["locked"] else "🔓"
            lines.append(f"{tag}[{dec['id']}][{dec['category']}] {dec['title']}: {dec['description']}")
        return _tool_ok("\n".join(lines))

    return _tool_err("ERR: action must be list|lock|unlock")


@mcp.tool(
    annotations=ToolAnnotations(
        title="Track Milestones & Tasks",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=False,
    )
)
def strand_progress(
    action: Literal["report", "add_milestone", "add_task", "update_task"] = Field(
        "report", description="Progress tracking action."
    ),
    title: str = Field("", description="Milestone or task title."),
    description: str = Field("", description="Milestone description."),
    tasks: Union[list[str], str] = Field("", description="Initial tasks for add_milestone (array or CSV)."),
    milestone_id: str = Field("", description="Parent milestone ID for add_task."),
    task_id: str = Field("", description="Target task ID for update_task."),
    status: str = Field("", description="New task status: not_started|in_progress|completed|blocked."),
    completed_by: str = Field("", description="Model name when marking completed."),
    notes: str = Field("", description="Task implementation notes."),
    depends_on: Union[list[str], str] = Field("", description="Prerequisite task IDs (array or CSV)."),
) -> CallToolResult:
    """Track progress: action=report|add_milestone|add_task|update_task."""
    if not _c.store.is_initialized():
        return _not_initialized_err()

    if action == "report":
        return _tool_ok(_c.progress.get_progress_report(compact=True))

    if action == "add_milestone":
        if not title:
            return _tool_err("ERR: Provide 'title'.")
        task_list = _split_list_arg(tasks)
        ms = _c.progress.add_milestone(title, description, task_list)
        prog = _c.progress.get_progress()
        return _tool_ok(f"OK milestone [{ms['id']}] {ms['title']} ({len(ms['tasks'])} tasks) | {prog['overall_progress']:.1f}%")

    if action == "add_task":
        if not milestone_id or not title:
            return _tool_err("ERR: Provide 'milestone_id' and 'title'.")
        try:
            deps = _split_list_arg(depends_on) or None
            task = _c.progress.add_task(milestone_id, title, notes, depends_on=deps)
            return _tool_ok(f"OK task [{task['id']}] {task['title']}")
        except (ValueError, TypeError) as e:
            return _tool_err(f"ERR: {e}")

    if action == "update_task":
        if not task_id or not status:
            return _tool_err("ERR: Provide 'task_id' and 'status'.")
        try:
            task = _c.progress.update_task(
                task_id,
                status,
                completed_by=completed_by if completed_by else None,
                notes=notes if notes else None,
            )
            prog = _c.progress.get_progress()
            return _tool_ok(f"OK [{task['id']}] {task['title']}->{status} | {prog['overall_progress']:.1f}%")
        except (ValueError, TypeError) as e:
            return _tool_err(f"ERR: {e}")

    return _tool_err("ERR: action must be report|add_milestone|add_task|update_task")


@mcp.tool(
    annotations=ToolAnnotations(
        title="Check Architectural & Code Drift",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def strand_check_drift(
    action_description: str = Field("", description="Proposed change description, '<add|remove> <pkg>', 'path:desc', or symbol JSON."),
    action_type: Literal["file_change", "dependency", "architecture", "symbol_change", "git_audit", "general"] = Field(
        "general", description="Type of drift check to execute."
    ),
) -> CallToolResult:
    """Check drift before/after edits: action_type=file_change|dependency|architecture|symbol_change|git_audit|general."""
    if not _c.store.is_initialized():
        return _not_initialized_err()

    if action_type == "git_audit":
        result = _c.drift.audit_git_changes()
    elif action_type == "dependency":
        parts = action_description.strip().split(maxsplit=1)
        if len(parts) == 2 and parts[0].lower() in ("add", "remove"):
            act, package = parts[0].lower(), parts[1]
        elif len(parts) == 1 and parts[0]:
            act, package = "add", parts[0]
        else:
            return _tool_err("ERR: Provide '<add|remove> <package>'.")
        result = _c.drift.check_dependency_change(act, package, ecosystem=None)
    elif action_type == "architecture":
        result = _c.drift.check_architecture_change("modification", action_description)
    elif action_type == "symbol_change":
        parsed = None
        try:
            candidate = json.loads(action_description)
            if isinstance(candidate, dict):
                parsed = candidate
        except (json.JSONDecodeError, TypeError, ValueError):
            parsed = None
        if parsed is not None:
            if "filepath" not in parsed or "name_path" not in parsed:
                return _tool_err("ERR: JSON symbol_change requires 'filepath' and 'name_path'.")
            result = _c.drift.check_symbol_change(
                filepath=str(parsed["filepath"]),
                name_path=str(parsed["name_path"]),
                operation=str(parsed.get("operation", "replace")),
                referencing_paths=parsed.get("referencing_paths"),
                intent=str(parsed.get("intent", "")),
            )
        else:
            parts = [p.strip() for p in _split_colon_fields(action_description)]
            if len(parts) < 2 or not parts[0] or not parts[1]:
                return _tool_err("ERR: Pass JSON {filepath,name_path,operation,referencing_paths} or 'file:symbol[:op]'.")
            result = _c.drift.check_symbol_change(
                filepath=parts[0],
                name_path=parts[1],
                operation=parts[2] if len(parts) > 2 and parts[2] else "replace",
            )
    elif action_type == "file_change":
        parts = _split_colon_fields(action_description, maxsplit=1)
        filepath = parts[0].strip()
        desc = parts[1].strip() if len(parts) > 1 else ""
        result = _c.drift.check_file_change(filepath, desc)
    elif action_type == "general":
        result = _c.drift.check_file_change("general", action_description)
    else:
        return _tool_err(
            "ERR: action_type must be file_change|dependency|architecture|symbol_change|git_audit|general"
        )

    lines = ["SAFE" if result.get("allowed", True) else "BLOCKED"]
    if result.get("approval_required") and result.get("allowed", True):
        lines.append("APPROVAL_REQUIRED: Decision conflict or uncertain impact requires user confirmation.")
    for block in result.get("blocks", []):
        lines.append(f"BLOCK: {block['message']}")
    for warn in result.get("warnings", []):
        lines.append(f"WARN: {warn['message']}")
    for rel in result.get("related_decisions", []):
        lines.append(f"INFO: Related locked decision [{rel['decision_id']}] {rel['decision_title']} ({rel.get('reason', '')})")
    if result.get("callers"):
        scan_meta = result.get("caller_scan", {})
        tag = f"{result.get('caller_source', 'local_scan')}/{scan_meta.get('confidence', 'heuristic')}"
        lines.append(f"CALLERS({tag}): {', '.join(result['callers'][:8])}")
    for rt in result.get("related_tasks", []):
        lines.append(f"TASK: [{rt['id']}] {rt['title']} ({rt['status']})")
    return _tool_ok("\n".join(lines))


@mcp.tool(
    annotations=ToolAnnotations(
        title="Read Drift Log",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def strand_drift_log(
    limit: int = Field(20, ge=1, le=100, description="Maximum number of recent drift events to return."),
) -> CallToolResult:
    """View recent drift blocks and warnings."""
    if not _c.store.is_initialized():
        return _not_initialized_err()
    return _tool_ok(_c.drift.get_drift_summary(limit=max(1, min(limit, 100))))


@mcp.resource("strand://project/dna")
def resource_dna() -> str:
    """Compact project DNA JSON."""
    if not _c.store.is_initialized():
        return '{"error":"not_initialized"}'
    return _compact_json(_c.dna.get_compact_dna())


@mcp.resource("strand://project/progress")
def resource_progress() -> str:
    """Compact progress report."""
    if not _c.store.is_initialized():
        return "not_initialized"
    return _c.progress.get_progress_report(compact=True)


@mcp.resource("strand://project/decisions")
def resource_decisions() -> str:
    """Project decisions JSON."""
    if not _c.store.is_initialized():
        return "[]"
    return json.dumps(_c.decisions.list_decisions(), separators=(",", ":"))


@mcp.resource("strand://project/sessions")
def resource_sessions() -> str:
    """Session history JSON."""
    if not _c.store.is_initialized():
        return '{"sessions":[]}'
    return json.dumps(_c.store.read_sessions(), separators=(",", ":"))


@mcp.resource("strand://project/onboarding")
def resource_onboarding() -> str:
    """Compact onboarding briefing."""
    if not _c.store.is_initialized():
        return "not_initialized"
    return _c.onboarding.generate_onboarding()


@mcp.resource("strand://project/agent-card")
def resource_agent_card() -> str:
    """A2A-compatible AgentCard JSON."""
    from .a2a import build_agent_card
    name = _c.dna.get_dna().get("project_name", "") if _c.store.is_initialized() else ""
    return _compact_json(build_agent_card(name))


@mcp.resource("strand://project/handoff-a2a")
def resource_handoff_a2a() -> str:
    """A2A Task+Artifact handoff JSON (strand.a2a.handoff/v1)."""
    if not _c.store.is_initialized():
        return '{"error":"not_initialized"}'
    from .a2a import export_handoff_artifact
    return _compact_json(export_handoff_artifact(_c.store))


@mcp.prompt()
def onboard(model_name: str = "assistant") -> str:
    """Mandatory project onboarding prompt for a new AI session."""
    return (
        f"Call `strand_session(action='start', model_name='{model_name}')` immediately, "
        f"read the returned DNA, locked decisions, frozen paths/spans, and continue from NEXT."
    )


@mcp.prompt()
def handoff() -> str:
    """Save progress, optional structured checkpoint, and generate a next-model briefing in one call."""
    return (
        "Call `strand_check_drift(action_type='git_audit')`, update tasks via `strand_progress`, "
        "then run `strand_session(action='switch', model_name='<next-model>', checkpoint=...)`."
    )


def main():
    """Run the Strand DNA MCP server (or resume/status/uninstall CLI helpers for non-MCP workflows)."""
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    cli_cmds = {"resume", "handoff", "status", "uninstall", "unlock", "unfreeze"}
    if len(sys.argv) > 1 and sys.argv[1] in cli_cmds:
        sub_parser = argparse.ArgumentParser(prog="strand-dna", description="Strand DNA CLI")
        sub_parser.add_argument("cmd", choices=sorted(cli_cmds))
        sub_parser.add_argument("target", nargs="?", default="", help="Decision ID (unlock) or path/span (unfreeze)")
        sub_parser.add_argument("--project-root", dest="project_root", default=os.environ.get("STRAND_PROJECT_ROOT") or os.getcwd())
        sub_parser.add_argument("--a2a", action="store_true", help="Emit A2A JSON bundle on resume/handoff")
        sub_parser.add_argument("--purge", action="store_true", help="Also remove .strand/ directory on uninstall")
        sargs = sub_parser.parse_args()
        set_project_root(sargs.project_root)

        if sargs.cmd == "uninstall":
            from .hook import uninstall_project
            res = uninstall_project(sargs.project_root, purge_strand=sargs.purge)
            print(_compact_json(res))
            return

        if not _c.store.is_initialized():
            print(
                f"ERR: No .strand/ initialized at '{_c.store.project_root}'.",
                file=sys.stderr,
            )
            sys.exit(1)

        if sargs.cmd in ("resume", "handoff"):
            if sargs.a2a:
                from .a2a import export_handoff_artifact
                print(_compact_json(export_handoff_artifact(_c.store)))
            else:
                print(_c.onboarding.generate_onboarding())
        elif sargs.cmd == "status":
            print(_status_line())
        elif sargs.cmd == "unlock":
            if not sargs.target:
                print("ERR: Pass <decision_id> to unlock.", file=sys.stderr)
                sys.exit(1)
            matches = [d for d in _c.decisions.list_decisions() if d["id"] == sargs.target]
            if not matches:
                print(f"ERR: Decision not found: {sargs.target}", file=sys.stderr)
                sys.exit(1)
            dec = matches[0]
            try:
                ans = input(f"Unlock decision [{dec['id']}] '{dec['title']}'? Type 'y' or 'yes' to confirm: ").strip().lower()
            except EOFError:
                ans = ""
            if ans not in ("y", "yes"):
                print("Aborted: unlock declined or non-interactive input.", file=sys.stderr)
                sys.exit(1)
            _c.decisions.unlock_decision(dec["id"])
            _c.drift._log_drift_event(
                "decision_unlock",
                {"allowed": True, "warnings": [{"type": "decision_unlock", "message": f"Unlocked decision '{dec['id']}' ({dec['title']}) via interactive CLI."}]},
                "warning",
            )
            print(f"UNLOCKED [{dec['id']}] {dec['title']}")
        elif sargs.cmd == "unfreeze":
            if not sargs.target:
                print("ERR: Pass <path_or_span> to unfreeze.", file=sys.stderr)
                sys.exit(1)
            try:
                ans = input(f"Unfreeze/unlock protected target '{sargs.target}'? Type 'y' or 'yes' to confirm: ").strip().lower()
            except EOFError:
                ans = ""
            if ans not in ("y", "yes"):
                print("Aborted: unfreeze declined or non-interactive input.", file=sys.stderr)
                sys.exit(1)
            try:
                if _has_span_colon(sargs.target):
                    _c.dna.unlock_span(sargs.target)
                    _c.drift._log_drift_event(
                        "span_unlock",
                        {"allowed": True, "filepath": sargs.target, "warnings": [{"type": "span_unlock", "message": f"Unlocked span '{sargs.target}' via interactive CLI."}]},
                        "warning",
                    )
                    print(f"UNLOCKED_SPAN: {sargs.target}")
                else:
                    _c.dna.unfreeze_path(sargs.target)
                    _c.drift._log_drift_event(
                        "path_unfreeze",
                        {"allowed": True, "filepath": sargs.target, "warnings": [{"type": "path_unfreeze", "message": f"Unfroze path '{sargs.target}' via interactive CLI."}]},
                        "warning",
                    )
                    print(f"UNFROZEN: {sargs.target}")
            except ValueError as e:
                print(f"ERR: {e}", file=sys.stderr)
                sys.exit(1)
        return

    parser = argparse.ArgumentParser(
        prog="strand-dna",
        description="Strand DNA — Local MCP server for AI project continuity and drift blocking.",
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=None,
        help="Optional project root directory (defaults to STRAND_PROJECT_ROOT or CWD).",
    )
    parser.add_argument(
        "--project-root",
        dest="project_root",
        default=None,
        help="Explicit project root directory.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    args = parser.parse_args()
    target_root = args.project_root or args.path or os.environ.get("STRAND_PROJECT_ROOT")
    if target_root:
        set_project_root(target_root)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
