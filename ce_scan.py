"""Find the code in an application's folder, and the pieces of code in each file.

Languages: Python, JavaScript, TypeScript, C, C++, Java (the ones Code Explainer
promises), and also C#, Go, Rust, Kotlin and Swift, plus the <script> blocks of
HTML pages. Each file's "units" are its classes, functions and methods (and the
like), with the lines they span, nested the way they are in the file:

  Python                  the ast module (decorators included); a regex fallback
                          when the file does not parse
  brace languages         a scanner that skips strings and comments, matches
                          braces, and names a block from the text before its "{"
  HTML                    each inline <script> block, scanned as JavaScript

Standard library only.
"""

from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

# extension -> language id
EXTENSIONS = {
    ".py": "python", ".pyw": "python",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".c": "c",
    ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".c++": "cpp", ".hpp": "cpp", ".hh": "cpp",
    ".hxx": "cpp", ".h": "cpp", ".ipp": "cpp", ".inl": "cpp", ".tpp": "cpp", ".ino": "cpp",
    ".java": "java",
    ".cs": "csharp", ".go": "go", ".rs": "rust", ".kt": "kotlin", ".kts": "kotlin",
    ".swift": "swift",
    ".html": "html", ".htm": "html",
}
LANG_NAMES = {
    "python": "Python", "javascript": "JavaScript", "typescript": "TypeScript", "c": "C",
    "cpp": "C++", "java": "Java", "csharp": "C#", "go": "Go", "rust": "Rust",
    "kotlin": "Kotlin", "swift": "Swift", "html": "HTML",
}
# for Markdown code fences
FENCE = {"python": "python", "javascript": "javascript", "typescript": "typescript", "c": "c",
         "cpp": "cpp", "java": "java", "csharp": "csharp", "go": "go", "rust": "rust",
         "kotlin": "kotlin", "swift": "swift", "html": "html"}
BRACE_LANGS = {"javascript", "typescript", "c", "cpp", "java", "csharp", "go", "rust",
               "kotlin", "swift"}

SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "env",
             "site-packages", ".tox", ".mypy_cache", ".pytest_cache", ".idea", ".vscode",
             "build", "dist", "target", "out", ".gradle", "bin", "obj", ".next", ".cache",
             "bower_components", ".eggs"}
MAX_FILE_BYTES = 2_000_000
MAX_FILES = 5000


def language_of(path) -> str | None:
    p = Path(path)
    name = p.name.lower()
    if name.endswith((".min.js", ".min.mjs", ".bundle.js")):
        return None
    return EXTENSIONS.get(p.suffix.lower())


@dataclass
class Unit:
    kind: str                  # class, function, method, struct, interface, enum, namespace, script...
    name: str
    start: int                 # first line, 1-based, inclusive (decorators / doc comments included)
    end: int                   # last line, inclusive
    children: list = field(default_factory=list)
    qual: str = ""             # dotted path from the file's top level, e.g. Shape.area

    def label(self) -> str:
        return f"{self.kind} {self.name}"

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


# ---- the folder -----------------------------------------------------------------------------
def scan_folder(root, max_files=MAX_FILES):
    """[(relative posix path, language)] of the code files under root, sorted;
    and whether the max_files limit cut the list short."""
    root = Path(root)
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in SKIP_DIRS and not d.startswith(".")
                             and not d.endswith(".egg-info"))
        for fn in sorted(filenames):
            lang = language_of(fn)
            if not lang:
                continue
            full = Path(dirpath) / fn
            try:
                if full.is_symlink() or full.stat().st_size > MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            found.append((full.relative_to(root).as_posix(), lang))
            if len(found) >= max_files:
                return found, True
    return found, False


def read_text(path) -> str:
    data = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-8"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")


def units_for(text: str, lang: str) -> list[Unit]:
    if lang == "python":
        units = python_units(text)
    elif lang == "html":
        units = html_units(text)
    elif lang in BRACE_LANGS:
        units = brace_units(text, lang)
    else:
        units = []
    _qualify(units, "")
    return units


def _qualify(units, prefix):
    for u in units:
        u.qual = f"{prefix}.{u.name}" if prefix else u.name
        _qualify(u.children, u.qual)


def find_unit(units, qual):
    for u in units:
        for v in u.walk():
            if v.qual == qual:
                return v
    return None


def innermost_at(units, line):
    """The smallest unit containing line, or None."""
    best = None
    for u in units:
        for v in u.walk():
            if v.start <= line <= v.end and (best is None or v.end - v.start < best.end - best.start):
                best = v
    return best


# ---- Python ---------------------------------------------------------------------------------
def python_units(text: str) -> list[Unit]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return _python_regex_units(text)

    def visit(body, in_class):
        out = []
        for n in body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                start = min([n.lineno] + [d.lineno for d in n.decorator_list])
                if isinstance(n, ast.ClassDef):
                    kind = "class"
                else:
                    kind = "method" if in_class else "function"
                    if isinstance(n, ast.AsyncFunctionDef):
                        kind = "async " + kind
                u = Unit(kind, n.name, start, n.end_lineno or n.lineno)
                u.children = visit(n.body, isinstance(n, ast.ClassDef))
                out.append(u)
            elif isinstance(n, (ast.If, ast.Try, ast.With, ast.For, ast.While)) and not in_class:
                # functions defined under `if TYPE_CHECKING:`, try/except imports, ...
                for part in ("body", "orelse", "finalbody"):
                    out += visit(getattr(n, part, []) or [], in_class)
                for h in getattr(n, "handlers", []) or []:
                    out += visit(h.body, in_class)
        return out

    return visit(tree.body, False)


_PY_DEF = re.compile(r"^(\s*)(?:async\s+)?(def|class)\s+([A-Za-z_]\w*)")


def _python_regex_units(text):
    """Indentation-based fallback for a file that does not parse."""
    lines = text.splitlines()
    found = []
    for i, line in enumerate(lines):
        m = _PY_DEF.match(line)
        if m:
            found.append((len(m.group(1).expandtabs()), m.group(2), m.group(3), i))
    roots, stack = [], []
    for ind, kw, name, i in found:
        end = len(lines)
        for j in range(i + 1, len(lines)):
            s = lines[j]
            if s.strip() and not s.lstrip().startswith("#") and len(s) - len(s.lstrip()) <= ind \
                    and len(s.expandtabs()) - len(s.expandtabs().lstrip()) <= ind:
                end = j
                break
        while end > i + 1 and not lines[end - 1].strip():
            end -= 1
        while stack and stack[-1][0] >= ind:
            stack.pop()
        parent = stack[-1][1] if stack else None
        kind = "class" if kw == "class" else ("method" if parent and parent.kind == "class" else "function")
        u = Unit(kind, name, i + 1, end)
        (parent.children if parent else roots).append(u)
        stack.append((ind, u))
    return roots


# ---- brace languages ------------------------------------------------------------------------
def code_mask(text: str, lang: str) -> list[bool]:
    """True for each character that is code (not inside a string or a comment)."""
    n = len(text)
    mask = [True] * n
    js = lang in ("javascript", "typescript")
    single_is_string = js or lang in ("python",)
    i = 0
    last_sig = ""          # last significant code character, for telling a JS regex from a division
    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "/":
            j = text.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                mask[k] = False
            i = j
            continue
        if c == "/" and nxt == "*":
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                mask[k] = False
            i = j
            continue
        if lang == "rust" and c == "'" and re.match(r"'[A-Za-z_]\w*(?!')", text[i:i + 40]) \
                and not re.match(r"'(\\.|.)'", text[i:i + 4]):
            i += 1                                   # a lifetime ('a), not a char literal
            continue
        if c in "\"'`" and (c != "`" or js or lang in ("go", "kotlin")):
            if lang == "cpp" and c == '"' and i > 0 and text[i - 1] == "R":
                m = re.match(r'"([^()\\\s]{0,16})\(', text[i:i + 20])
                if m:                                 # C++ raw string R"delim( ... )delim"
                    close = ")" + m.group(1) + '"'
                    j = text.find(close, i + len(m.group(0)))
                    j = n if j < 0 else j + len(close)
                    for k in range(i, j):
                        mask[k] = False
                    i = j
                    last_sig = '"'
                    continue
            if c == '"' and text.startswith('"""', i) and lang in ("kotlin", "swift", "java", "csharp"):
                j = text.find('"""', i + 3)
                j = n if j < 0 else j + 3
            else:
                j = i + 1
                while j < n:
                    if text[j] == "\\" and c != "`" or (c == "`" and text[j] == "\\"):
                        j += 2
                        continue
                    if text[j] == c:
                        j += 1
                        break
                    if text[j] == "\n" and c != "`":
                        break                         # unterminated: stop at the line's end
                    j += 1
            for k in range(i, min(j, n)):
                mask[k] = False
            i = j
            last_sig = c
            continue
        if js and c == "/" and (last_sig == "" or last_sig in "(,=:[!&|?{};+-*%<>~^"):
            # a regular-expression literal
            j = i + 1
            in_class = False
            while j < n and text[j] != "\n":
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "[":
                    in_class = True
                elif text[j] == "]":
                    in_class = False
                elif text[j] == "/" and not in_class:
                    j += 1
                    break
                j += 1
            else:
                i += 1                                # no closing slash: just a slash
                last_sig = "/"
                continue
            for k in range(i, j):
                mask[k] = False
            i = j
            last_sig = "/"
            continue
        if not c.isspace():
            last_sig = c if not (c.isalnum() or c in "_$") else "a"
        i += 1
    return mask


CONTROL = {"if", "for", "while", "switch", "catch", "with", "synchronized", "foreach", "using",
           "lock", "return", "sizeof", "typeof", "new", "elif", "until", "do", "else", "try",
           "finally", "defer", "go", "match", "when", "function", "func", "fn", "fun", "await",
           "throw", "case", "assert", "static_assert", "decltype", "alignof", "noexcept",
           "requires", "guard", "repeat", "unsafe", "loop", "select", "fixed", "checked",
           "unchecked", "yield", "in", "of", "delete", "void", "operator"}
_CLASSLIKE = re.compile(
    r"(?:^|[\s;])(?:(?:public|private|protected|internal|abstract|final|sealed|static|partial|"
    r"export|default|declare|data|open|inner|enum|annotation|value|readonly|ref|unsafe|"
    r"template\s*<[^{]*>)\s+)*"
    r"(class|struct|interface|enum|union|namespace|record|trait|impl|object|protocol|extension|module)"
    r"(?:\s+class|\s+struct)?\s+([A-Za-z_$][\w$]*(?:(?:::|\.)[A-Za-z_$][\w$]*)*)")
_KEYWORD_FN = re.compile(r"\b(function\s*\*?|func|fn|fun|def|sub)\s+(?:\([^)]*\)\s*)?"
                         r"(?:<[^>]*>\s*)?([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)")
_ASSIGNED_FN = re.compile(r"([A-Za-z_$][\w$.]*)\s*[:=]\s*(?:async\s+)?(?:function\b|\(|[A-Za-z_$][\w$]*\s*=>)")
_ASSIGNED_ARROW = re.compile(r"([A-Za-z_$][\w$.]*)\s*[:=]\s*(?:async\s+)?(?:<[^>]*>\s*)?"
                             r"(?:\([^()]*(?:\([^()]*\)[^()]*)*\)|[A-Za-z_$][\w$]*)\s*(?::\s*[^=]+)?=>\s*$")
_TAIL_OK = re.compile(
    r"^\s*(?:(?:const|noexcept(?:\s*\([^)]*\))?|override|final|volatile|mutable|&&?|"
    r"throws\s+[\w.,\s<>]+|async|where\b.*|->\s*[^{;]*|:\s*.*|=>\s*|"
    r"\[\[[^\]]*\]\]|__attribute__\s*\(\(.*\)\)|try)\s*)*$", re.S)
_ACCESS = re.compile(r"^(?:(?:public|private|protected|signals|slots|Q_SLOTS)\s*(?:slots\s*)?:\s*)+")


def _header_name(header: str, lang: str):
    """(kind, name) for a block whose header (code before its "{") names something,
    else None."""
    h = " ".join(header.split())
    h = _ACCESS.sub("", h).strip()
    if not h:
        return None
    first = re.match(r"[A-Za-z_]+", h)
    if first and first.group(0) in CONTROL - {"function", "func", "fn", "fun"}:
        return None
    if lang == "go":
        m = re.search(r"(?:^|\s)type\s+([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)?(struct|interface)\b", h)
        if m:
            return m.group(2), m.group(1)
        m = re.search(r"(?:^|\s)func\s*\(([^)]*)\)\s*([A-Za-z_]\w*)", h)
        if m:
            recv = m.group(1).split()[-1].lstrip("*") if m.group(1).split() else ""
            return "method", (f"{recv}.{m.group(2)}" if recv else m.group(2))
    if lang == "rust":
        m = re.match(r"(?:unsafe\s+)?impl\s*(?:<[^{]*?>)?\s*(.+?)\s*(?:where\b.*)?$", h)
        if m:
            return "impl", re.sub(r"<[^<>]*>", "", m.group(1)).strip()
    m = _CLASSLIKE.search(" " + h)
    if m and "(" not in h[:max(0, m.start() - 1)]:
        kw = m.group(1)
        kind = {"impl": "impl", "object": "object", "module": "module"}.get(kw, kw)
        return kind, m.group(2)
    m = _KEYWORD_FN.search(h)
    if m and m.start() < 200:
        return ("function", m.group(2))
    if lang in ("javascript", "typescript"):
        m = _ASSIGNED_ARROW.search(h)
        if m:
            return ("function", m.group(1).split(".")[-1])
    # name( ... ) [qualifiers] {   -- the first top-level ( preceded by an identifier
    depth = 0
    i = 0
    while i < len(h):
        c = h[i]
        if c == "(" and depth == 0:
            m = re.search(r"([A-Za-z_$~][\w$]*(?:(?:::|\.)~?[A-Za-z_$][\w$]*)*)\s*(?:<[^()<>]*>\s*)?$", h[:i])
            close = _match_paren(h, i)
            if close is None:
                return None                      # an unclosed call: a callback block
            if m and not h[:m.start()].rstrip().endswith("@"):
                name = m.group(1)
                base = re.split(r"::|\.", name)[-1].lstrip("~")
                if base in CONTROL or (base == "function" and lang in ("javascript", "typescript")):
                    if base == "function":
                        a = _ASSIGNED_FN.search(h)
                        if a:
                            return ("function", a.group(1).split(".")[-1])
                    return None
                if _TAIL_OK.match(h[close + 1:]):
                    return ("function", name)
                return None
            i = close + 1
            continue
        i += 1
    return None


def _match_paren(s, i):
    depth = 0
    for j in range(i, len(s)):
        if s[j] == "(":
            depth += 1
        elif s[j] == ")":
            depth -= 1
            if depth == 0:
                return j
    return None


def brace_units(text: str, lang: str, line_offset: int = 0) -> list[Unit]:
    mask = code_mask(text, lang)
    line_starts = [0]
    for i, c in enumerate(text):
        if c == "\n":
            line_starts.append(i + 1)

    import bisect

    def line_of(pos):
        return bisect.bisect_right(line_starts, pos) + line_offset

    roots: list[Unit] = []
    stack = []                 # (Unit or None, paren depth outside the block)
    seg_start = 0              # where the current statement's header began
    paren = 0
    for i, c in enumerate(text):
        if not mask[i]:
            continue
        if c == "(":
            paren += 1
        elif c == ")":
            paren = max(0, paren - 1)
        elif c == ";" and paren == 0:
            seg_start = i + 1
        elif c == "{":
            header = "".join(text[k] if mask[k] else " " for k in range(seg_start, i))
            header = "\n".join(l for l in header.split("\n") if not l.lstrip().startswith("#"))
            hn = None
            if paren == 0 or (lang in ("javascript", "typescript") and _ends_arrow(header)):
                hn = _header_name(header, lang)
            unit = None
            if hn:
                kind, name = hn
                parent = next((u for u, _ in reversed(stack) if u is not None), None)
                if kind == "function" and parent and parent.kind in (
                        "class", "struct", "interface", "object", "impl", "trait", "record",
                        "enum", "protocol", "extension"):
                    kind = "method"
                if parent is None and kind == "function" and "::" in name:
                    kind = "method"
                first = line_of(_header_start(text, mask, seg_start, i))
                unit = Unit(kind, name, first, first)
            stack.append((unit, paren))       # the paren depth outside, restored at "}"
            seg_start = i + 1
            paren = 0
        elif c == "}":
            seg_start = i + 1
            if stack:
                unit, paren = stack.pop()
                if unit:
                    unit.end = line_of(i)
                    parent = next((u for u, _ in reversed(stack) if u is not None), None)
                    (parent.children if parent else roots).append(unit)
    # units still open at the end (unbalanced file): close them at the last line
    last = line_of(len(text) - 1) if text else 1
    for unit, _ in reversed(stack):
        if unit:
            unit.end = last
            parent = next((u for u, _ in reversed(stack) if u is not None and u is not unit), None)
            (parent.children if parent else roots).append(unit)
    _sort(roots)
    _extend_doc_comments(roots, text.split("\n"), line_offset)
    return roots


def _header_start(text, mask, a, b):
    """Position of the header's first code character, past preprocessor lines and
    C++ access labels (public:)."""
    k = a
    while k < b:
        if not mask[k] or text[k].isspace() or text[k] == ",":
            k += 1
            continue
        line_end = text.find("\n", k)
        line_end = b if line_end < 0 else min(line_end, b)
        if text[k] == "#":
            k = line_end + 1
            continue
        m = _ACCESS.match(text[k:line_end])
        if m and m.end() > 0:
            k += m.end()
            continue
        # the header's own paragraph: code after the last blank line before "{"
        view = "".join(text[j] if mask[j] else " " for j in range(k, b))
        gaps = list(re.finditer(r"\n[ \t]*\n\s*(?=\S)", view))
        if gaps:
            k += gaps[-1].end()
        return k
    return a


def _ends_arrow(header):
    return header.rstrip().endswith("=>")


def _sort(units):
    units.sort(key=lambda u: u.start)
    for u in units:
        _sort(u.children)


_COMMENT_LINE = re.compile(r"^\s*(//|/\*|\*|\*/|///|@\w)")


def _extend_doc_comments(units, lines, offset):
    """Start each unit at the comment lines (and annotations) right above it."""
    for u in units:
        i = u.start - offset - 2          # index of the line above
        while i >= 0 and _COMMENT_LINE.match(lines[i]) and lines[i].strip():
            i -= 1
        u.start = i + 2 + offset
        _extend_doc_comments(u.children, lines, offset)


# ---- HTML -----------------------------------------------------------------------------------
_SCRIPT = re.compile(r"<script\b([^>]*)>(.*?)</script\s*>", re.S | re.I)


def html_units(text: str) -> list[Unit]:
    out = []
    n = 0
    for m in _SCRIPT.finditer(text):
        attrs, body = m.group(1), m.group(2)
        if re.search(r"\bsrc\s*=", attrs, re.I) or not body.strip():
            continue
        t = re.search(r"\btype\s*=\s*['\"]?([^'\"\s>]+)", attrs, re.I)
        if t and not re.search(r"javascript|module|babel|jsx|ecmascript", t.group(1), re.I):
            continue
        n += 1
        start_line = text.count("\n", 0, m.start()) + 1
        end_line = text.count("\n", 0, m.end()) + 1
        body_line = text.count("\n", 0, m.start(2)) + 1
        u = Unit("script", f"block {n}", start_line, end_line)
        u.children = brace_units(body, "javascript", line_offset=body_line - 1)
        out.append(u)
    return out


def script_language(lang):
    """The language Claude is told the code is in (an HTML page's scripts are JavaScript)."""
    return LANG_NAMES.get(lang, lang)
