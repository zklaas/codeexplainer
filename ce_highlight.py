"""Syntax colouring for the code pane: keywords, strings, numbers, comments,
decorators/annotations and preprocessor lines, per language. Block comments and
Python triple-quoted strings carry over from line to line."""

from __future__ import annotations

import re

from PyQt6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat

KEYWORDS = {
    "python": """False None True and as assert async await break class continue def del elif else
        except finally for from global if import in is lambda nonlocal not or pass raise return try
        while with yield match case self cls""",
    "javascript": """async await break case catch class const continue debugger default delete do else
        export extends false finally for from function get if import in instanceof let new null of
        return set static super switch this throw true try typeof undefined var void while with yield""",
    "typescript": """abstract any as async await boolean break case catch class const constructor continue
        declare default delete do else enum export extends false finally for from function get if
        implements import in infer instanceof interface is keyof let module namespace never new null
        number object of private protected public readonly return set static string super switch
        symbol this throw true try type typeof undefined unknown var void while yield""",
    "c": """auto break case char const continue default do double else enum extern float for goto if
        inline int long register restrict return short signed sizeof static struct switch typedef
        union unsigned void volatile while bool true false NULL""",
    "cpp": """alignas alignof and auto bool break case catch char char8_t char16_t char32_t class
        concept const consteval constexpr constinit const_cast continue co_await co_return co_yield
        decltype default delete do double dynamic_cast else enum explicit export extern false final
        float for friend goto if inline int long mutable namespace new noexcept not nullptr operator
        or override private protected public register reinterpret_cast requires return short signed
        sizeof static static_assert static_cast struct switch template this thread_local throw true
        try typedef typeid typename union unsigned using virtual void volatile wchar_t while std""",
    "java": """abstract assert boolean break byte case catch char class const continue default do
        double else enum extends final finally float for goto if implements import instanceof int
        interface long native new null package private protected public record return sealed short
        static strictfp super switch synchronized this throw throws transient true false try var
        void volatile while yield permits""",
    "csharp": """abstract as async await base bool break byte case catch char checked class const
        continue decimal default delegate do double else enum event explicit extern false finally
        fixed float for foreach get goto if implicit in int interface internal is lock long namespace
        new null object operator out override params private protected public readonly record ref
        return sbyte sealed set short sizeof static string struct switch this throw true try typeof
        uint ulong unchecked unsafe ushort using var virtual void volatile while yield""",
    "go": """break case chan const continue default defer else fallthrough for func go goto if import
        interface map package range return select struct switch type var nil true false iota""",
    "rust": """as async await break const continue crate dyn else enum extern false fn for if impl in
        let loop match mod move mut pub ref return self Self static struct super trait true type
        unsafe use where while""",
    "kotlin": """abstract as break by catch class companion const constructor continue data do else
        enum false final finally for fun if import in init inner interface internal is lateinit
        null object open operator out override package private protected public return sealed super
        suspend this throw true try typealias val var when while""",
    "swift": """as associatedtype break case catch class continue default defer deinit do else enum
        extension fallthrough false fileprivate for func guard if import in init inout internal is
        let nil open operator private protocol public repeat rethrows return self Self static struct
        subscript super switch throw throws true try typealias var where while""",
}
KEYWORDS["html"] = KEYWORDS["javascript"]
LINE_COMMENT = {"python": "#"}
HASH_PREPROC = {"c", "cpp", "csharp", "swift"}

LIGHT = {"kw": "#0b3fa8", "str": "#a1460a", "num": "#0f7a5c", "com": "#6a737d", "deco": "#8a3ab9",
         "pre": "#8a3ab9", "tag": "#22863a"}
DARK = {"kw": "#82aaff", "str": "#e7a36b", "num": "#7fd1b9", "com": "#8b949e", "deco": "#d2a8ff",
        "pre": "#d2a8ff", "tag": "#7ee787"}

IN_BLOCK = 1          # /* ... */
IN_TRIPLE_D = 2       # """ ... """
IN_TRIPLE_S = 3       # ''' ... '''
IN_TEMPLATE = 4       # ` ... ` (JavaScript)


def _fmt(color, bold=False, italic=False):
    f = QTextCharFormat()
    f.setForeground(QColor(color))
    if bold:
        f.setFontWeight(QFont.Weight.Bold)
    if italic:
        f.setFontItalic(True)
    return f


class Highlighter(QSyntaxHighlighter):
    def __init__(self, doc, lang: str, dark=False):
        super().__init__(doc)
        self.lang = lang
        c = DARK if dark else LIGHT
        self.f_kw = _fmt(c["kw"], bold=True)
        self.f_str = _fmt(c["str"])
        self.f_num = _fmt(c["num"])
        self.f_com = _fmt(c["com"], italic=True)
        self.f_deco = _fmt(c["deco"])
        self.f_tag = _fmt(c["tag"])
        words = KEYWORDS.get(lang, "").split()
        self.kw_re = re.compile(r"\b(?:" + "|".join(map(re.escape, words)) + r")\b") if words else None
        self.num_re = re.compile(r"\b(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)[uUlLfFnd]*\b")
        self.py = lang == "python"
        self.js = lang in ("javascript", "typescript", "html")
        self.tag_re = re.compile(r"</?[A-Za-z][\w:-]*|/?>") if lang == "html" else None

    def highlightBlock(self, text):
        n = len(text)
        if self.tag_re:
            for m in self.tag_re.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), self.f_tag)
        if self.kw_re:
            for m in self.kw_re.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), self.f_kw)
        for m in self.num_re.finditer(text):
            self.setFormat(m.start(), m.end() - m.start(), self.f_num)
        stripped = text.lstrip()
        if stripped.startswith("@") and self.lang != "html":
            m = re.match(r"\s*@[\w.]+", text)
            if m:
                self.setFormat(0, m.end(), self.f_deco)
        if self.lang in HASH_PREPROC and stripped.startswith("#"):
            self.setFormat(0, n, self.f_deco)
            self.setCurrentBlockState(0)
            return

        # strings and comments, left to right, carrying state across lines
        state = self.previousBlockState()
        i = 0
        self.setCurrentBlockState(0)
        if state == IN_BLOCK:
            j = text.find("*/")
            if j < 0:
                self.setFormat(0, n, self.f_com)
                self.setCurrentBlockState(IN_BLOCK)
                return
            self.setFormat(0, j + 2, self.f_com)
            i = j + 2
        elif state in (IN_TRIPLE_D, IN_TRIPLE_S):
            q = '"""' if state == IN_TRIPLE_D else "'''"
            j = text.find(q)
            if j < 0:
                self.setFormat(0, n, self.f_str)
                self.setCurrentBlockState(state)
                return
            self.setFormat(0, j + 3, self.f_str)
            i = j + 3
        elif state == IN_TEMPLATE:
            j = self._end_quote(text, 0, "`")
            if j < 0:
                self.setFormat(0, n, self.f_str)
                self.setCurrentBlockState(IN_TEMPLATE)
                return
            self.setFormat(0, j + 1, self.f_str)
            i = j + 1
        while i < n:
            c = text[i]
            if self.py and c == "#" or (not self.py and text.startswith("//", i)):
                self.setFormat(i, n - i, self.f_com)
                return
            if not self.py and text.startswith("/*", i):
                j = text.find("*/", i + 2)
                if j < 0:
                    self.setFormat(i, n - i, self.f_com)
                    self.setCurrentBlockState(IN_BLOCK)
                    return
                self.setFormat(i, j + 2 - i, self.f_com)
                i = j + 2
                continue
            if self.py and text.startswith(('"""', "'''"), i):
                q = text[i:i + 3]
                j = text.find(q, i + 3)
                if j < 0:
                    self.setFormat(i, n - i, self.f_str)
                    self.setCurrentBlockState(IN_TRIPLE_D if q == '"""' else IN_TRIPLE_S)
                    return
                self.setFormat(i, j + 3 - i, self.f_str)
                i = j + 3
                continue
            if c == "`" and self.js:
                j = self._end_quote(text, i + 1, "`")
                if j < 0:
                    self.setFormat(i, n - i, self.f_str)
                    self.setCurrentBlockState(IN_TEMPLATE)
                    return
                self.setFormat(i, j + 1 - i, self.f_str)
                i = j + 1
                continue
            if c in "\"'" and not (self.lang == "rust" and c == "'" and not re.match(r"'(\\.|[^\\'])'", text[i:i + 4])):
                j = self._end_quote(text, i + 1, c)
                j = n - 1 if j < 0 else j
                self.setFormat(i, j + 1 - i, self.f_str)
                i = j + 1
                continue
            i += 1

    @staticmethod
    def _end_quote(text, i, q):
        while i < len(text):
            if text[i] == "\\":
                i += 2
                continue
            if text[i] == q:
                return i
            i += 1
        return -1
