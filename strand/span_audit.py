"""
🧬 Strand DNA — Locked Span, Shadow Reroute & Symbol Impact Audit
Provides `SpanAuditMixin` for SHA-256 function/span verification, Serena LSP
symbol-change pre-edit checks, local regex blast-radius scanning, and shadow
implementation detection.
"""

import hashlib
import os
import re
import subprocess
from pathlib import Path
from typing import Optional

from .scanner import ProjectScanner


def _norm_rel(path: str) -> str:
    """Normalize a relative path without mangling dotfiles like .env or .github."""
    raw = path.replace("\\", "/").strip()
    while raw.startswith("./"):
        raw = raw[2:]
    return raw.rstrip("/")


class SpanAuditMixin:
    """Mixin supplying span lock verification and symbol impact checks for DriftDetector."""

    def _check_shadow_span_reroutes(self, dna: dict, diff_lines: list) -> list:
        """Detect diffs that drop call/import references to a locked span or add shadow siblings (e.g. fn_v2)."""
        spans = dna.get("locked_spans", [])
        if not spans or not diff_lines:
            return []
        leaves = []
        for s in spans:
            sym = s.get("symbol", "")
            leaf = sym.split(".")[-1].strip()
            if len(leaf) >= 3 and not any(c.isdigit() and "-" in sym for c in sym):
                leaves.append((s.get("path", ""), leaf))
        if not leaves:
            return []

        removed_by_file = {}
        added_by_file = {}
        cur_file = ""
        for ln in diff_lines:
            if ln.startswith("--- a/"):
                cur_file = _norm_rel(ln[6:].strip())
            elif ln.startswith("+++ b/"):
                cur_file = _norm_rel(ln[6:].strip())
            elif ln.startswith("-") and not ln.startswith("---"):
                removed_by_file.setdefault(cur_file, []).append(ln[1:])
            elif ln.startswith("+") and not ln.startswith("+++"):
                added_by_file.setdefault(cur_file, []).append(ln[1:])

        blocks = []
        for span_path, leaf in leaves:
            pat_exact = re.compile(rf"\b{re.escape(leaf)}\b")
            pat_shadow = re.compile(rf"\b{re.escape(leaf)}_[A-Za-z0-9_]+\b")
            dropped_in = []
            shadow_defs = []

            for fpath, rem_lines in removed_by_file.items():
                if not fpath or fpath.lower().startswith(".strand"):
                    continue
                add_lines = added_by_file.get(fpath, [])
                rem_has = any(pat_exact.search(l) for l in rem_lines)
                add_has_exact = any(pat_exact.search(l) for l in add_lines)
                if rem_has and not add_has_exact and fpath != _norm_rel(span_path):
                    dropped_in.append(fpath)

            for fpath, add_lines in added_by_file.items():
                for l in add_lines:
                    m = pat_shadow.search(l)
                    if m and any(kw in l for kw in ("def ", "function ", "fn ", "func ", "const ", "(")):
                        shadow_defs.append(f"{fpath}:{m.group(0)}")

            if dropped_in or (shadow_defs and dropped_in):
                msg_parts = []
                if dropped_in:
                    msg_parts.append(f"callers dropped reference(s) in {', '.join(dropped_in[:3])}")
                if shadow_defs:
                    msg_parts.append(f"shadow candidate(s) {', '.join(shadow_defs[:2])}")
                blocks.append({
                    "type": "shadow_bypass_risk",
                    "message": (
                        f"🚫 BLOCKED: Possible shadow bypass of locked span '{span_path}:{leaf}' "
                        f"({'; '.join(msg_parts)})."
                    ),
                })
        return blocks

    def check_span_locks(
        self,
        target_path: Optional[str] = None,
        from_index: bool = False,
        deleted_paths: Optional[set] = None,
        git_ref: str = "",
        dna_override: Optional[dict] = None,
    ) -> dict:
        """Verify SHA-256 hashes of locked functions/spans (disk, git index, or Serena bridge)."""
        from .dna import DNAGenerator

        dna = dna_override if dna_override is not None else self.store.read_dna()
        spans = dna.get("locked_spans", [])
        if target_path:
            norm_target = self._canonical_rel(target_path)
            cmp_target = norm_target.lower() if os.name == "nt" else norm_target
            spans = [
                s for s in spans
                if (_norm_rel(s["path"]).lower() if os.name == "nt" else _norm_rel(s["path"])) == cmp_target
            ]
        result = {"allowed": True, "warnings": [], "blocks": []}
        if not spans:
            return result

        gen = DNAGenerator(self.store)
        root = str(self.store.project_root)
        cmp_deleted = {
            (_norm_rel(p).lower() if os.name == "nt" else _norm_rel(p))
            for p in (deleted_paths or set())
        }
        bridge = None
        if any(s.get("resolver") == "serena_bridge_lsp" for s in spans):
            try:
                from .serena_bridge import SerenaBridge
                bridge = SerenaBridge.from_env(self.store.project_root)
            except Exception:
                bridge = None

        try:
            if bridge is not None:
                bridge.__enter__()
            for span in spans:
                rel = _norm_rel(span["path"])
                cmp_rel = rel.lower() if os.name == "nt" else rel
                fpath = self.store.project_root / rel
                content_override = None

                if from_index:
                    if cmp_rel in cmp_deleted:
                        result["blocks"].append({
                            "type": "locked_span_missing",
                            "message": f"🚫 BLOCKED: Staged deletion or rename of '{span['path']}' removes locked span '{span['symbol']}'.",
                        })
                        continue
                    obj_spec = f"{git_ref}:{rel}" if git_ref else f":{rel}"
                    show_proc = subprocess.run(
                        ["git", "show", obj_spec],
                        cwd=root,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=5,
                    )
                    if show_proc.returncode == 0:
                        content_override = show_proc.stdout
                    else:
                        result["blocks"].append({
                            "type": "locked_span_missing",
                            "message": f"🚫 BLOCKED: Locked span file '{span['path']}' is missing from the staged Git index.",
                        })
                        continue
                elif not fpath.is_file():
                    result["blocks"].append({
                        "type": "locked_span_missing",
                        "message": f"🚫 BLOCKED: File '{span['path']}' containing locked span '{span['symbol']}' is missing.",
                    })
                    continue

                snippet = None
                try:
                    snippet = gen._extract_span_text(fpath, span["symbol"], content_override=content_override)
                except ValueError:
                    if span.get("resolver") in ("serena_bridge_lsp", "serena_lsp"):
                        if bridge is not None and not from_index:
                            try:
                                fetched = bridge.find_symbol_body(rel, span["symbol"])
                                if fetched is not None:
                                    snippet = fetched[0]
                            except Exception:
                                snippet = None
                        if snippet is None:
                            result["warnings"].append({
                                "type": "serena_bridge_required",
                                "message": (
                                    f"⚠️ Locked span '{span['path']}:{span['symbol']}' uses {span.get('resolver')} "
                                    f"for an unsupported local extension; set STRAND_SERENA_CMD to verify."
                                ),
                            })
                            continue
                    else:
                        result["blocks"].append({
                            "type": "locked_span_deleted",
                            "message": f"🚫 BLOCKED: Locked span '{span['path']}:{span['symbol']}' was deleted or renamed.",
                        })
                        continue

                digest = hashlib.sha256(snippet.encode("utf-8")).hexdigest()
                if digest != span["sha256"]:
                    canon_expected = span.get("canonical_sha256")
                    if canon_expected and DNAGenerator._canonical_sha256(snippet) == canon_expected:
                        result["warnings"].append({
                            "type": "locked_span_whitespace_changed",
                            "message": (
                                f"⚠️ Locked span '{span['path']}:{span['symbol']}' has trailing-space/blank-line "
                                f"formatting changes (canonical hash matches)."
                            ),
                        })
                    else:
                        result["blocks"].append({
                            "type": "locked_span_modified",
                            "message": (
                                f"🚫 BLOCKED: Locked span '{span['path']}:{span['symbol']}' "
                                f"was modified (SHA-256 mismatch)."
                            ),
                        })
        finally:
            if bridge is not None:
                bridge.close()

        if result["blocks"]:
            result["allowed"] = False
        return result

    def check_symbol_change(
        self,
        filepath: str,
        name_path: str,
        operation: str = "replace",
        referencing_paths: Optional[list] = None,
        intent: str = "",
    ) -> dict:
        """
        Pre-edit gate designed for Serena LSP hooks (replace_symbol_body,
        rename_symbol, insert_before_symbol, insert_after_symbol).
        """
        dna = self.store.read_dna()
        norm_file = self._canonical_rel(filepath)
        cmp_file = norm_file.lower() if os.name == "nt" else norm_file
        norm_symbol = name_path.strip().strip("/").replace("/", ".")
        result = {
            "filepath": norm_file,
            "name_path": norm_symbol,
            "operation": operation,
            "allowed": True,
            "warnings": [],
            "blocks": [],
        }

        # 1. Frozen file/folder check
        frozen_list = dna.get("frozen_paths", [])
        for frozen in frozen_list:
            nf = _norm_rel(frozen)
            cf = nf.lower() if os.name == "nt" else nf
            if cmp_file == cf or cmp_file.startswith(cf + "/"):
                result["blocks"].append({
                    "type": "frozen_path",
                    "message": f"🚫 BLOCKED: '{norm_file}' is inside frozen zone '{frozen}'.",
                })
                break

        # 2. Hierarchical locked_spans check (Class locks Class.method; insert warns)
        for span in dna.get("locked_spans", []):
            sp = _norm_rel(span["path"])
            cp = sp.lower() if os.name == "nt" else sp
            if cp != cmp_file:
                continue
            locked_sym = span["symbol"].strip().strip("/").replace("/", ".")
            is_match = (
                norm_symbol == locked_sym
                or norm_symbol.startswith(locked_sym + ".")
                or locked_sym.startswith(norm_symbol + ".")
            )
            if is_match:
                if operation.startswith("insert"):
                    result["warnings"].append({
                        "type": "adjacent_to_locked_span",
                        "message": f"⚠️ Inserting adjacent to locked span '{sp}:{locked_sym}'.",
                    })
                else:
                    result["blocks"].append({
                        "type": "locked_span_target",
                        "message": (
                            f"🚫 BLOCKED: Operation '{operation}' targets locked span "
                            f"'{sp}:{locked_sym}'."
                        ),
                    })

        # 3. Blast-radius check: caller-supplied Serena refs, optional STRAND_SERENA_CMD bridge, or local regex fallback
        effective_refs = referencing_paths
        caller_source = "serena_lsp" if referencing_paths is not None else "none"
        bridge_error = ""
        if effective_refs is None and operation in ("rename", "replace", "delete"):
            try:
                from .serena_bridge import SerenaBridge
                bridge = SerenaBridge.from_env(self.store.project_root)
                if bridge is not None:
                    with bridge:
                        effective_refs = bridge.find_referencing_paths(norm_file, norm_symbol)
                    caller_source = "serena_bridge_lsp"
            except Exception as exc:
                bridge_error = str(exc)
                effective_refs = None

        if effective_refs is not None:
            stale_refs = []
            verified_count = 0
            if isinstance(effective_refs, (list, tuple)):
                for ref in effective_refs:
                    rn = self._canonical_rel(str(ref))
                    rpath = self.store.project_root / rn
                    if not rpath.is_file():
                        stale_refs.append(rn)
                    else:
                        verified_count += 1
                if stale_refs:
                    result["warnings"].append({
                        "type": "stale_caller_reference",
                        "message": (
                            f"⚠️ LSP reference(s) no longer exist on disk: "
                            f"{', '.join(stale_refs[:5])}. Refresh LSP index before trusting."
                        ),
                    })
            result["caller_scan"] = {
                "source": caller_source,
                "confidence": "lsp_bridge" if caller_source == "serena_bridge_lsp" else "caller_supplied",
                "complete": "lsp_bridge" if caller_source == "serena_bridge_lsp" else "unverified_caller_supplied",
                "supplied_count": len(effective_refs) if isinstance(effective_refs, (list, tuple)) else 0,
                "verified_on_disk": verified_count,
                "stale_references": stale_refs,
            }
        elif operation in ("rename", "replace", "delete"):
            scan_info = self._find_local_callers(norm_symbol, exclude_rel=norm_file)
            effective_refs = scan_info["callers"]
            caller_source = "local_regex_heuristic"
            result["caller_scan"] = {
                "source": "local_regex_heuristic",
                "confidence": scan_info["confidence"],
                "files_scanned": scan_info["files_scanned"],
                "truncated": scan_info["truncated"],
                "complete": scan_info["complete"],
                "note": scan_info["note"],
            }
            if bridge_error:
                result["caller_scan"]["serena_fallback_reason"] = bridge_error
            result["warnings"].append({
                "type": "approximate_caller_scan",
                "message": (
                    f"⚠️ {scan_info['note']} "
                    f"(scanned {scan_info['files_scanned']} files; truncated={scan_info['truncated']})."
                ),
            })
        else:
            effective_refs = None
            caller_source = "none"
            result["caller_scan"] = {"source": "none", "confidence": "none", "complete": True}
        result["caller_source"] = caller_source

        if effective_refs is not None:
            if not isinstance(effective_refs, (list, tuple)):
                result["warnings"].append({
                    "type": "invalid_referencing_paths",
                    "message": "⚠️ referencing_paths must be a list of file paths; blast-radius check skipped.",
                })
            else:
                result["callers"] = list(effective_refs)[:20]
                key_files = set(dna.get("architecture", {}).get("key_files", []))
                for ref in effective_refs:
                    rn = self._canonical_rel(str(ref))
                    rc = rn.lower() if os.name == "nt" else rn
                    for frozen in frozen_list:
                        nf = _norm_rel(frozen)
                        cf = nf.lower() if os.name == "nt" else nf
                        if rc == cf or rc.startswith(cf + "/"):
                            if operation in ("rename", "delete"):
                                result["blocks"].append({
                                    "type": "frozen_caller_blast_radius",
                                    "message": f"🚫 BLOCKED: {operation.title()} on '{norm_symbol}' affects caller in frozen zone '{rn}'.",
                                })
                            else:
                                result["warnings"].append({
                                    "type": "frozen_caller_blast_radius",
                                    "message": f"⚠️ Editing '{norm_symbol}' affects caller in frozen zone '{rn}'.",
                                })
                            break
                    if Path(rn).name in key_files:
                        result["warnings"].append({
                            "type": "key_file_caller",
                            "message": f"⚠️ Changing '{norm_symbol}' affects key file '{rn}'.",
                        })

        # 4. Locked decision conflict check
        viol = self.decisions.check_violation(f"{operation} {norm_file}:{norm_symbol} {intent}")
        result["related_decisions"] = viol.get("related_decisions", [])
        result["uncertain_decisions"] = viol.get("uncertain_decisions", [])
        for v in viol.get("violations", []):
            result["warnings"].append({
                "type": "locked_decision_conflict",
                "decision_id": v["decision_id"],
                "confidence": v.get("confidence", "medium"),
                "needs_approval": True,
                "message": f"⚠️ May conflict with locked decision: {v['decision_title']} ({v.get('reason', '')})",
            })
        for u in result["uncertain_decisions"]:
            result["warnings"].append({
                "type": "uncertain_decision_conflict",
                "decision_id": u["decision_id"],
                "decision_title": u["decision_title"],
                "confidence": u.get("confidence", "medium"),
                "needs_approval": True,
                "message": f"⚠️ Uncertain decision impact on '{u['decision_title']}': {u.get('reason', '')}",
            })

        related_tasks = self._find_related_tasks(norm_file, norm_symbol)
        if related_tasks:
            result["related_tasks"] = related_tasks

        if result["blocks"]:
            result["allowed"] = False
        self._finalize_approval(result)
        severity = "critical" if result["blocks"] else ("warning" if result["warnings"] else "info")
        self._log_drift_event("symbol_change", result, severity)
        return result

    def _find_local_callers(self, symbol: str, exclude_rel: str = "", max_files: int = 400) -> dict:
        """Approximate regex caller scanner fallback when Serena LSP isn't active."""
        note = "Local regex scan is approximate (may miss aliases, dynamic imports, or indirect dispatch)"
        leaf = symbol.split(".")[-1].strip()
        if len(leaf) < 2:
            return {"callers": [], "files_scanned": 0, "truncated": False, "complete": True, "confidence": "approximate", "note": note}
        pat = re.compile(rf"\b{re.escape(leaf)}\b")
        root = self.store.project_root
        code_exts = {
            ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".go", ".rs",
            ".java", ".cs", ".kt", ".swift", ".c", ".cpp", ".h", ".rb",
        }
        skip_dirs = ProjectScanner.SKIP_DIRS | {".strand"}
        matches = []
        scanned = 0
        truncated = False
        stack = [root]
        cmp_excl = exclude_rel.lower() if os.name == "nt" else exclude_rel

        while stack:
            curr = stack.pop()
            try:
                with os.scandir(curr) as it:
                    entries = list(it)
            except OSError:
                continue
            for entry in entries:
                if entry.name.startswith(".") and entry.name not in (".env",):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if entry.name not in skip_dirs and not entry.name.endswith(".egg-info"):
                        stack.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    if Path(entry.name).suffix.lower() not in code_exts:
                        continue
                    if scanned >= max_files:
                        truncated = True
                        break
                    scanned += 1
                    try:
                        if entry.stat().st_size > 262_144:
                            truncated = True
                            continue
                        rel = Path(entry.path).resolve().relative_to(root.resolve()).as_posix()
                    except (OSError, ValueError):
                        continue
                    if (rel.lower() if os.name == "nt" else rel) == cmp_excl:
                        continue
                    try:
                        txt = Path(entry.path).read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    if pat.search(txt):
                        matches.append(rel)
            if truncated:
                break
        return {
            "callers": matches,
            "files_scanned": scanned,
            "truncated": truncated,
            "complete": not truncated,
            "confidence": "approximate",
            "note": note,
        }

    def _find_related_tasks(self, filepath: str, symbol: str = "") -> list:
        """Find unfinished tasks whose title or notes reference this file or symbol."""
        try:
            prog = self.store.read_progress()
        except Exception:
            return []
        needles = {Path(filepath).stem.lower(), Path(filepath).name.lower()}
        if symbol:
            needles.add(symbol.split(".")[-1].lower())
        needles = {n for n in needles if len(n) >= 3 and n != "general"}
        if not needles:
            return []
        hits = []
        for ms in prog.get("milestones", []):
            for t in ms.get("tasks", []):
                if t.get("status") == "completed":
                    continue
                hay = f"{t.get('title', '')} {t.get('notes', '')}".lower()
                if any(nd in hay for nd in needles):
                    hits.append({"id": t["id"], "title": t["title"], "status": t["status"]})
        return hits[:5]
