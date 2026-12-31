"""
🧬 Strand DNA — AST & Lexer-Aware Span Extractor
Accurate symbol & line-range extraction for SHA-256 locking:
  - Python (.py/.pyw/.pyi): stdlib ast.parse() (decorators, nested defs, multiline sigs)
  - JS/TS (.ts/.tsx/.js/.jsx): single-pass lexer (strings, templates, regexes, comments,
    generic constraints, typed arrows, class methods, decorators)
  - C-like (.go/.rs/.java/.cs/.c/.cpp): brace-balanced lexer
"""

import ast
from collections import deque
from pathlib import Path
import re
from typing import List, Optional, Tuple


_PY_SUFFIXES = {".py", ".pyw", ".pyi"}
_JS_TS_SUFFIXES = {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"}
_CLIKE_SUFFIXES = {".go", ".rs", ".java", ".cs", ".c", ".cpp", ".cc", ".h", ".hpp", ".kt", ".swift"}


def extract_span_text(
    filepath: Path,
    symbol: str,
    content_override: Optional[str] = None,
) -> str:
    """Extract a function, class, method, or line range ('10-30') from source code."""
    content = content_override if content_override is not None else filepath.read_text(encoding="utf-8")
    lines = content.splitlines()

    # 1. Explicit line range: "start-end"
    if "-" in symbol and all(p.isdigit() for p in symbol.split("-", 1)):
        start, end = (int(p) for p in symbol.split("-", 1))
        return "\n".join(lines[max(0, start - 1) : min(len(lines), end)]).rstrip()

    suffix = filepath.suffix.lower()
    if suffix in _PY_SUFFIXES:
        res = _extract_python_ast(content, lines, symbol)
        if res is not None:
            return res
    elif suffix in _JS_TS_SUFFIXES:
        res = _extract_js_ts_span(content, symbol)
        if res is not None:
            return res
    elif suffix in _CLIKE_SUFFIXES:
        res = _extract_brace_span(content, symbol, js_mode=False)
        if res is not None:
            return res

    res = _extract_indent_fallback(lines, symbol)
    if res is not None:
        return res
    raise ValueError(f"Symbol or range '{symbol}' not found in {filepath.name}")


# ── Python AST Extractor ─────────────────────────────────────────────


def _extract_python_ast(content: str, lines: List[str], symbol: str) -> Optional[str]:
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return None

    node = _find_python_node(tree, symbol)
    if node is None:
        return None

    decs = getattr(node, "decorator_list", [])
    start_line = min([node.lineno] + [d.lineno for d in decs])
    end_line = getattr(node, "end_lineno", None) or node.lineno
    return "\n".join(lines[start_line - 1 : end_line]).rstrip()


def _find_python_node(tree: ast.AST, symbol: str) -> Optional[ast.AST]:
    def_types = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

    # Dotted path: ClassName.method or outer.inner
    if "." in symbol:
        parts = symbol.split(".")
        curr_body = getattr(tree, "body", [])
        found = None
        for part in parts:
            found = next((n for n in curr_body if isinstance(n, def_types) and n.name == part), None)
            if found is None:
                return None
            curr_body = getattr(found, "body", [])
        return found

    # BFS so top-level/outer definitions win over identically named inner helpers
    queue = deque(getattr(tree, "body", []))
    while queue:
        node = queue.popleft()
        if isinstance(node, def_types):
            if node.name == symbol:
                return node
            queue.extend(getattr(node, "body", []))
    return None


# ── Single-Pass JS/TS & C-Like Lexer ──────────────────────────────────


def _tokenize_normal_mask(content: str, js_mode: bool = True) -> List[bool]:
    """
    Return a boolean mask of length len(content) where True indicates
    a character is in NORMAL code (outside comments, strings, templates, regexes).
    """
    n = len(content)
    mask = [False] * n
    i = 0
    state = "NORMAL"
    template_brace_stack: List[int] = []
    brace_depth = 0
    prev_sig_char = ""  # Last non-whitespace NORMAL char for regex vs division

    while i < n:
        ch = content[i]
        nxt = content[i + 1] if i + 1 < n else ""

        if state == "NORMAL":
            if ch == "/" and nxt == "/":
                state = "LINE_COMMENT"
                i += 2
                continue
            if ch == "/" and nxt == "*":
                state = "BLOCK_COMMENT"
                i += 2
                continue
            if ch == "'":
                state = "SINGLE"
                i += 1
                continue
            if ch == '"':
                state = "DOUBLE"
                i += 1
                continue
            if js_mode and ch == "`":
                state = "TEMPLATE"
                i += 1
                continue
            if js_mode and ch == "/" and prev_sig_char in ("", "(", "[", "{", ",", ";", "=", ":", "!", "&", "|", "?", "+", "-", "*", "%", "~", "^", "<", ">", "\n"):
                state = "REGEX"
                i += 1
                continue

            mask[i] = True
            if ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth = max(0, brace_depth - 1)
                if template_brace_stack and brace_depth == template_brace_stack[-1]:
                    template_brace_stack.pop()
                    state = "TEMPLATE"
                    i += 1
                    continue
            if not ch.isspace():
                prev_sig_char = ch
            i += 1

        elif state == "LINE_COMMENT":
            if ch == "\n":
                state = "NORMAL"
                prev_sig_char = "\n"
            i += 1

        elif state == "BLOCK_COMMENT":
            if ch == "*" and nxt == "/":
                state = "NORMAL"
                i += 2
            else:
                i += 1

        elif state in ("SINGLE", "DOUBLE"):
            quote = "'" if state == "SINGLE" else '"'
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                state = "NORMAL"
                prev_sig_char = quote
            i += 1

        elif state == "TEMPLATE":
            if ch == "\\":
                i += 2
                continue
            if ch == "$" and nxt == "{":
                template_brace_stack.append(brace_depth)
                brace_depth += 1
                mask[i] = True
                mask[i + 1] = True
                state = "NORMAL"
                prev_sig_char = "{"
                i += 2
                continue
            if ch == "`":
                state = "NORMAL"
                prev_sig_char = "`"
            i += 1

        elif state == "REGEX":
            if ch == "\\":
                i += 2
                continue
            if ch == "[":
                state = "REGEX_CLASS"
                i += 1
                continue
            if ch == "/":
                state = "NORMAL"
                prev_sig_char = "/"
            i += 1

        elif state == "REGEX_CLASS":
            if ch == "\\":
                i += 2
                continue
            if ch == "]":
                state = "REGEX"
            i += 1

    return mask


def _extract_js_ts_span(content: str, symbol: str) -> Optional[str]:
    return _extract_brace_span(content, symbol, js_mode=True)


def _extract_brace_span(content: str, symbol: str, js_mode: bool) -> Optional[str]:
    mask = _tokenize_normal_mask(content, js_mode=js_mode)
    # Build masked text where non-NORMAL chars become spaces (preserves exact offsets!)
    masked = "".join(ch if mask[idx] else " " for idx, ch in enumerate(content))

    target = symbol.split(".")[-1]
    esc = re.escape(target)

    patterns = [
        # function / class (with optional export / default / declare / abstract / async / *)
        re.compile(
            rf"(?:^|[;\}}\n])\s*(?:(?:export\s+(?:default\s+)?|declare\s+|abstract\s+|async\s+|public\s+|private\s+|protected\s+|static\s+|fn\s+|func\s+)*)"
            rf"(?:function\*?|class|fn|func)\s+{esc}\b"
        ),
        # const / let / var with optional TS type annotation: export const foo: Bar = ...
        re.compile(
            rf"(?:^|[;\}}\n])\s*(?:export\s+)?(?:const|let|var)\s+{esc}\b(?:\s*:[^=]+?)?\s*="
        ),
        # Class method: public async submitOrder<T>(...) { ... }
        re.compile(
            rf"(?:^|[;\n])\s*(?:(?:public|private|protected|static|async|override|readonly|abstract|get|set)\s+)*{esc}\s*(?:<[^>]*>)?\s*\("
        ),
    ]

    match_pos = None
    for pat in patterns:
        m = pat.search(masked)
        if m:
            # Advance past leading separator/newline to the actual declaration line start
            pos = m.start()
            while pos < len(content) and content[pos] in ";}\r\n \t":
                pos += 1
            match_pos = content.rfind("\n", 0, pos) + 1
            break

    if match_pos is None:
        return None

    # Include contiguous preceding @Decorator(...) lines if present
    decl_start = _include_preceding_decorators(content, match_pos)

    # Scan forward from declaration start to find the matching end offset
    end_pos = _scan_js_decl_end(content, masked, match_pos)
    if end_pos is None:
        return None
    return content[decl_start:end_pos].rstrip()


def _include_preceding_decorators(content: str, line_start: int) -> int:
    pos = line_start
    while pos > 0:
        prev_end = pos - 1
        prev_start = content.rfind("\n", 0, prev_end) + 1
        line_str = content[prev_start:prev_end].strip()
        if line_str.startswith("@"):
            pos = prev_start
        else:
            break
    return pos


def _scan_js_decl_end(content: str, masked: str, start: int) -> Optional[int]:
    n = len(content)
    i = start
    paren_depth = 0
    bracket_depth = 0
    angle_depth = 0
    brace_depth = 0
    in_body = False
    saw_arrow = False

    while i < n:
        ch = masked[i]
        if ch == "(":
            paren_depth += 1
        elif ch == ")":
            paren_depth = max(0, paren_depth - 1)
        elif ch == "[":
            bracket_depth += 1
        elif ch == "]":
            bracket_depth = max(0, bracket_depth - 1)
        elif ch == "<" and not in_body and paren_depth == 0:
            angle_depth += 1
        elif ch == ">" and not in_body and paren_depth == 0 and angle_depth > 0:
            # Distinguish '=>' from generic '>'
            if i > 0 and masked[i - 1] == "=":
                saw_arrow = True
            else:
                angle_depth -= 1
        elif ch == "=" and i + 1 < n and masked[i + 1] == ">" and not in_body and paren_depth == 0:
            saw_arrow = True
            i += 2
            continue
        elif ch == "{":
            # Ignore '{' inside TS generic constraint (<T extends { id: string }>) or parameter destructuring
            if not in_body and paren_depth == 0 and angle_depth == 0 and bracket_depth == 0:
                in_body = True
            brace_depth += 1
        elif ch == "}":
            brace_depth = max(0, brace_depth - 1)
            if in_body and brace_depth == 0:
                end = i + 1
                if end < n and content[end] == ";":
                    end += 1
                return end
        elif ch == ";" and not in_body and saw_arrow and paren_depth == 0 and bracket_depth == 0 and brace_depth == 0:
            return i + 1
        i += 1

    return n if in_body or saw_arrow else None


def _extract_indent_fallback(lines: List[str], symbol: str) -> Optional[str]:
    target = symbol.split(".")[-1]
    pattern = re.compile(
        rf"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:(?:def|class|function|fn|func)\s+{re.escape(target)}\b|(?:const|let|var)\s+{re.escape(target)}\b)"
    )
    for idx, line in enumerate(lines):
        if pattern.match(line):
            base_indent = len(line) - len(line.lstrip())
            block = [line]
            for nxt in lines[idx + 1 :]:
                if nxt.strip() == "":
                    block.append(nxt)
                    continue
                if (len(nxt) - len(nxt.lstrip())) <= base_indent and not nxt.lstrip().startswith(("}", ")", "]")):
                    break
                block.append(nxt)
            return "\n".join(block).rstrip()
    return None
