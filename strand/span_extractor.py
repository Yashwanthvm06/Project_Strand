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
    range_parts = symbol.split("-")
    if len(range_parts) == 2 and range_parts[0].isdigit() and range_parts[1].isdigit():
        start, end = int(range_parts[0]), int(range_parts[1])
        if start < 1 or end < start or start > len(lines) or end > len(lines):
            raise ValueError(
                f"Line range '{symbol}' out of bounds for {filepath.name} ({len(lines)} lines)."
            )
        return "\n".join(lines[start - 1 : end]).rstrip()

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
        res = _extract_brace_span(content, symbol, js_mode=False, suffix=suffix)
        if res is not None:
            return res

    if "." not in symbol:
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


_REGEX_PREFIX_KEYWORDS = frozenset({
    "return", "throw", "case", "yield", "await", "typeof", "void",
    "delete", "in", "of", "instanceof", "new", "else", "do",
})
_NON_METHOD_KEYWORDS = frozenset({
    "return", "throw", "await", "yield", "new", "case", "else", "if",
    "for", "while", "switch", "catch", "typeof", "delete", "void",
    "export", "import", "in", "of", "instanceof",
})
_ASI_CONT_CHARS = frozenset("+-*/%&|^!~<>=?:,.([")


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
    prev_was_incdec = False
    cur_word: List[str] = []
    prev_word = ""

    while i < n:
        ch = content[i]
        nxt = content[i + 1] if i + 1 < n else ""

        if state == "NORMAL":
            if ch == "/" and nxt == "/":
                if cur_word:
                    prev_word = "".join(cur_word)
                    cur_word.clear()
                state = "LINE_COMMENT"
                i += 2
                continue
            if ch == "/" and nxt == "*":
                if cur_word:
                    prev_word = "".join(cur_word)
                    cur_word.clear()
                state = "BLOCK_COMMENT"
                i += 2
                continue
            if ch == "'":
                if not js_mode:
                    # Rust lifetimes ('a, 'static) are NOT char literals
                    is_char_lit = (
                        nxt == "\\"
                        or (i + 2 < n and content[i + 2] == "'" and nxt != "'")
                    )
                    if not is_char_lit:
                        mask[i] = True
                        prev_sig_char = ch
                        prev_was_incdec = False
                        i += 1
                        continue
                if cur_word:
                    prev_word = "".join(cur_word)
                    cur_word.clear()
                state = "SINGLE"
                i += 1
                continue
            if ch == '"':
                if cur_word:
                    prev_word = "".join(cur_word)
                    cur_word.clear()
                state = "DOUBLE"
                i += 1
                continue
            if js_mode and ch == "`":
                if cur_word:
                    prev_word = "".join(cur_word)
                    cur_word.clear()
                state = "TEMPLATE"
                i += 1
                continue
            if js_mode and ch == "/":
                word_before = "".join(cur_word) if cur_word else prev_word
                is_regex_after_kw = bool(word_before) and word_before in _REGEX_PREFIX_KEYWORDS and prev_sig_char.isalnum() or (
                    prev_sig_char == "" or prev_sig_char in ("(", "[", "{", ",", ";", "=", ":", "!", "&", "|", "?", "*", "%", "~", "^", "<", ">", "\n")
                )
                is_regex_after_op = prev_sig_char in ("+", "-") and not prev_was_incdec
                if is_regex_after_kw or is_regex_after_op:
                    cur_word.clear()
                    prev_word = ""
                    state = "REGEX"
                    i += 1
                    continue

            mask[i] = True
            if ch.isalnum() or ch in ("_", "$"):
                cur_word.append(ch)
                prev_was_incdec = False
            elif ch.isspace():
                if cur_word:
                    prev_word = "".join(cur_word)
                    cur_word.clear()
            else:
                if cur_word:
                    prev_word = "".join(cur_word)
                    cur_word.clear()
                if ch in ("+", "-") and i > 0 and content[i - 1] == ch and mask[i - 1] and not prev_was_incdec:
                    prev_was_incdec = True
                else:
                    prev_was_incdec = False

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
                prev_was_incdec = False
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
                prev_was_incdec = False
                prev_word = ""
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
                prev_was_incdec = False
                prev_word = ""
                i += 2
                continue
            if ch == "`":
                state = "NORMAL"
                prev_sig_char = "`"
                prev_was_incdec = False
                prev_word = ""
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
                prev_was_incdec = False
                prev_word = ""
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
    return _extract_brace_span(content, symbol, js_mode=True, suffix=".ts")


def _find_decl_range(
    content: str,
    masked: str,
    target: str,
    base_offset: int = 0,
    js_mode: bool = True,
    suffix: str = "",
) -> Optional[Tuple[int, int]]:
    esc = re.escape(target)
    region = masked[base_offset:]

    # Go: func (s *Server) Handle(...) { ... } or func Handle(...) { ... }
    if suffix == ".go":
        go_pat = re.compile(rf"(?:^|[;\}}\n])\s*func\s+(?:\([^)]*\)\s*)?{esc}\b")
        m = go_pat.search(region)
        if m:
            pos = base_offset + m.start()
            while pos < len(content) and content[pos] in ";}\r\n \t":
                pos += 1
            end_pos = _scan_js_decl_end(content, masked, pos, require_body=True)
            if end_pos is not None:
                return (pos, end_pos)

    patterns = [
        # function / class / fn / func (including Rust pub/pub(crate)/unsafe/extern/const)
        (
            "decl",
            re.compile(
                rf"(?:^|[;\}}\n])\s*(?:(?:export\s+(?:default\s+)?|declare\s+|abstract\s+|async\s+|"
                rf"pub(?:\([^)]*\))?\s+|unsafe\s+|const\s+|extern(?:\s+\"[^\"]*\")?\s+|"
                rf"public\s+|private\s+|protected\s+|static\s+|final\s+|default\s+)*)"
                rf"(?:function\*?|class|struct|enum|trait|fn|func)\s+{esc}\b"
            ),
        ),
        # const / let / var with optional TS type annotation: export const foo: Bar = ...
        (
            "var",
            re.compile(
                rf"(?:^|[;\}}\n])\s*(?:export\s+)?(?:const|let|var)\s+{esc}\b(?:\s*:[^=]+?)?\s*="
            ),
        ),
        # Class method (JS/TS/Java/C#/Kotlin): requires body '{' and rejects keyword calls
        (
            "method",
            re.compile(
                rf"(?:^|[;\}}\n])\s*(?:(?:public|private|protected|static|async|override|readonly|"
                rf"abstract|final|synchronized|virtual|suspend|get|set)\s+)*"
                rf"(?:[\w<>\[\],.?]+\s+)?{esc}\s*(?:<[^>]*>)?\s*\("
            ),
        ),
    ]

    for kind, pat in patterns:
        for m in pat.finditer(region):
            pos = base_offset + m.start()
            while pos < len(content) and content[pos] in ";}\r\n \t":
                pos += 1
            # For method pattern, reject keyword statements like `return foo();`
            if kind == "method":
                head = content[pos : m.end() + base_offset]
                tokens = re.findall(r"[A-Za-z_]\w*", head)
                if len(tokens) >= 2 and tokens[-2] in _NON_METHOD_KEYWORDS:
                    continue
                if suffix == ".rs" and "fn" not in tokens:
                    continue
            end_pos = _scan_js_decl_end(content, masked, pos, require_body=(kind == "method"))
            if end_pos is not None:
                return (pos, end_pos)
    return None


def _extract_brace_span(
    content: str, symbol: str, js_mode: bool, suffix: str = ""
) -> Optional[str]:
    mask = _tokenize_normal_mask(content, js_mode=js_mode)
    masked = "".join(ch if mask[idx] else " " for idx, ch in enumerate(content))

    found_range: Optional[Tuple[int, int]] = None
    if "." in symbol:
        class_part, member_part = symbol.rsplit(".", 1)
        class_esc = re.escape(class_part.split(".")[-1])
        member_esc = re.escape(member_part)

        # Go receiver method: func (s *Srv) Handle(...) { ... }
        if suffix == ".go":
            go_recv = re.compile(
                rf"(?:^|[;\}}\n])\s*func\s*\(\s*[^)]*?\*?\s*{class_esc}\s*\)\s*{member_esc}\b"
            )
            m = go_recv.search(masked)
            if m:
                pos = m.start()
                while pos < len(content) and content[pos] in ";}\r\n \t":
                    pos += 1
                end_pos = _scan_js_decl_end(content, masked, pos, require_body=True)
                if end_pos is not None:
                    found_range = (pos, end_pos)
            if found_range is None:
                return None
        else:
            # Find enclosing class / struct / impl block for class_part
            container_pat = re.compile(
                rf"(?:^|[;\}}\n])\s*(?:(?:export\s+(?:default\s+)?|abstract\s+|pub(?:\([^)]*\))?\s+|"
                rf"public\s+|private\s+|protected\s+|final\s+)*)"
                rf"(?:class\s+{class_esc}\b|impl(?:<[^>]*>)?\s+(?:[\w:<>\s]+?\s+for\s+)?{class_esc}\b)"
            )
            m = container_pat.search(masked)
            if not m:
                return None
            c_start = m.start()
            while c_start < len(content) and content[c_start] in ";}\r\n \t":
                c_start += 1
            c_end = _scan_js_decl_end(content, masked, c_start, require_body=True)
            if c_end is None:
                return None
            body_open = masked.find("{", c_start, c_end)
            if body_open == -1:
                return None
            inner_range = _find_decl_range(
                content, masked[: c_end - 1], member_part, base_offset=body_open + 1, js_mode=js_mode, suffix=suffix
            )
            if inner_range is None:
                return None
            found_range = inner_range
    else:
        found_range = _find_decl_range(content, masked, symbol, base_offset=0, js_mode=js_mode, suffix=suffix)

    if found_range is None:
        return None
    match_pos, end_pos = found_range

    # Include contiguous preceding @Decorator(...) lines only if match starts its line
    line_start = content.rfind("\n", 0, match_pos) + 1
    if content[line_start:match_pos].strip() == "":
        decl_start = _include_preceding_decorators(content, line_start)
    else:
        decl_start = match_pos

    return content[decl_start:end_pos].rstrip()


def _include_preceding_decorators(content: str, line_start: int) -> int:
    pos = line_start
    while pos > 0:
        prev_end = pos - 1
        prev_start = content.rfind("\n", 0, prev_end) + 1
        line_str = content[prev_start:prev_end].strip()
        if line_str.startswith("@") or line_str.startswith("#["):
            pos = prev_start
        else:
            break
    return pos


def _scan_js_decl_end(
    content: str, masked: str, start: int, require_body: bool = False
) -> Optional[int]:
    n = min(len(content), len(masked))
    i = start
    paren_depth = 0
    bracket_depth = 0
    angle_depth = 0
    brace_depth = 0
    in_body = False
    saw_arrow = False
    last_sig = ""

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
            if i > 0 and masked[i - 1] == "=":
                saw_arrow = True
            else:
                angle_depth -= 1
        elif ch == "=" and i + 1 < n and masked[i + 1] == ">" and not in_body and paren_depth == 0:
            saw_arrow = True
            last_sig = ">"
            i += 2
            continue
        elif ch == "{":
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
        elif ch == ";" and not in_body and paren_depth == 0 and bracket_depth == 0 and brace_depth == 0:
            if saw_arrow and not require_body:
                return i + 1
            return None
        elif ch == "\n" and saw_arrow and not in_body and paren_depth == 0 and bracket_depth == 0 and brace_depth == 0:
            if last_sig and last_sig not in _ASI_CONT_CHARS:
                j = i + 1
                while j < n and masked[j].isspace():
                    j += 1
                if j >= n or (masked[j] not in ".?:+-*/%&|,)]={" and not masked[j : j + 2] == "=>"):
                    return i
        if not ch.isspace():
            last_sig = ch
        i += 1

    if require_body and not in_body:
        return None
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
