"""Explanations as documents: one explanation, or a code file's whole archive.

Documents are composed as Markdown, laid out by Qt's QTextDocument, and written as
  .rtf   Rich Text Format (written here from the laid-out document: headings, bold,
         italic, code in a fixed-pitch font, lists, tables), opens in Word, LibreOffice,
         WordPad, TextEdit
  .odt   OpenDocument text (Qt's own writer)
  .html  a web page
  .md    the Markdown itself

The archive: for every code file that has explanations, one document in
~/Documents/CodeExplainer/archive/<application>/<path of the file>.<ext>, holding
every saved explanation of that file (the whole file first, then each function,
class or selection in line order, each at every level it was explained at, with
its follow-up questions). It is rewritten whenever an explanation of the file is
saved or deleted. Never written into the application's own folder.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import ce_claude as cc
import ce_scan

FORMATS = [("rtf", "Rich Text (*.rtf)"), ("odt", "OpenDocument text (*.odt)"),
           ("html", "Web page (*.html)"), ("md", "Markdown (*.md)")]
FORMAT_KEYS = [k for k, _ in FORMATS]
ARCHIVE_ROOT = Path(os.environ.get("CODE_EXPLAINER_ARCHIVE")
                    or (Path.home() / "Documents" / "CodeExplainer" / "archive"))
LEVEL_NAMES = {**{k: n for k, n, _ in cc.LEVELS}, **cc.OLD_LEVELS}


# ---- composing ------------------------------------------------------------------------------
def _fence(code, lang, first):
    return f"```{ce_scan.FENCE.get(lang, '')}\n{cc.numbered(code, first)}\n```"


def _code_for(rec, root, lang):
    """(code, first line, changed?) for a saved unit/selection explanation."""
    a, b = rec.get("lines") or (0, 0)
    if not a:
        return "", 0, False
    if rec.get("code"):
        code = rec["code"]
    else:
        try:
            code = "\n".join(ce_scan.read_text(Path(root) / rec["rel"]).split("\n")[a - 1:b])
        except OSError:
            return "", 0, False
    try:
        now = "\n".join(ce_scan.read_text(Path(root) / rec["rel"]).split("\n")[a - 1:b])
        changed = now != code
    except OSError:
        changed = True
    return code, a, changed


def _meta(rec):
    bits = [LEVEL_NAMES.get(rec.get("level"), rec.get("level", ""))]
    if rec.get("when"):
        bits.append("explained " + time.strftime("%Y-%m-%d %H:%M", time.localtime(rec["when"])))
    if rec.get("model"):
        bits.append(rec["model"])
    return " · ".join(bits)


def _body(rec, heading_shift=0):
    """The explanation and its follow-ups, headings pushed down a level or two."""
    md = cc.full_markdown(rec)
    if heading_shift:
        md = re.sub(r"(?m)^(#{1,5}) ", lambda m: "#" * min(6, len(m.group(1)) + heading_shift) + " ", md)
    return md


def explanation_markdown(rec, root, lang, code=None, first=None):
    """One explanation as a document: title, what it covers, the code, the explanation."""
    parts = [f"# {rec.get('title', '')}", "", f"*{_meta(rec)}*", ""]
    if code is None and rec.get("lines"):
        code, first, _ = _code_for(rec, root, lang)
    if code:
        parts += [_fence(code, lang, first or 1), ""]
    parts.append(_body(rec, 1))
    return "\n".join(parts) + "\n"


def _sort_key(rec):
    key = rec.get("key", "")
    order = cc.LEVEL_KEYS.index(rec["level"]) if rec.get("level") in cc.LEVEL_KEYS else 9
    if key.startswith("file:"):
        return (0, 0, 0, order)
    a, b = rec.get("lines") or (0, 0)
    return (1, a, -b, order)


def archive_markdown(root, rel, recs, lang):
    root = Path(root)
    recs = sorted(recs, key=_sort_key)
    parts = [f"# {rel}", "",
             f"*Explanations of `{rel}` in {root.name} ({ce_scan.LANG_NAMES.get(lang, lang)}), collected by "
             f"Code Explainer. {len(recs)} explanation(s); updated "
             f"{time.strftime('%Y-%m-%d %H:%M')}.*", ""]
    # contents
    parts += ["## Contents", ""]
    for r in recs:
        parts.append(f"- {_section_title(r)} — {LEVEL_NAMES.get(r.get('level'), '')}")
    parts.append("")
    for r in recs:
        parts += [f"## {_section_title(r)}", "", f"*{_meta(r)}*", ""]
        code, first, changed = _code_for(r, root, lang)
        if changed:
            parts += ["*The code has changed since this was explained; this is the code as it was then.*", ""]
        if code:
            parts += [_fence(code, lang, first), ""]
        parts += [_body(r, 2), ""]
    return "\n".join(parts) + "\n"


def _section_title(rec):
    key = rec.get("key", "")
    a, b = rec.get("lines") or (0, 0)
    if key.startswith("file:"):
        return "The whole file"
    if key.startswith("unit:"):
        title = rec.get("title", "")
        what = title.split(" — ")[0] if " — " in title else key.rsplit(":", 1)[-1]
        return f"{what} (lines {a}–{b})"
    return f"Lines {a}–{b}"


# ---- writing --------------------------------------------------------------------------------
def write(md: str, path, fmt: str):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    if fmt == "md":
        tmp.write_text(md, encoding="utf-8")
    elif fmt == "html":
        doc = _document(md)
        html = doc.toHtml()
        tmp.write_text(html, encoding="utf-8")
    elif fmt == "odt":
        from PyQt6.QtGui import QTextDocumentWriter
        w = QTextDocumentWriter(str(tmp), b"odf")
        if not w.write(_document(md)):
            raise OSError(f"could not write {path}")
    else:
        tmp.write_text(to_rtf(_document(md)), encoding="ascii")
    os.replace(tmp, path)
    return path


def _document(md):
    from PyQt6.QtGui import QFont, QTextDocument
    doc = QTextDocument()
    f = QFont("Sans Serif")
    f.setPointSize(11)
    doc.setDefaultFont(f)
    doc.setMarkdown(md)
    even_headings(doc)
    return doc


def even_headings(doc):
    """Give every part of a heading the heading's own size and boldness.

    Qt's Markdown reader drops both after any link or inline code in a heading: in
    "## Imports (L5-L9)" the line link L5-L9 and the ")" after it came out in body
    text, small and not bold, and so did a `name` in code and all that followed it.
    Here the size Qt gives that heading level (h1 +3 ... h6 -2, as a size adjustment)
    and bold are merged onto the whole line; links stay links, code stays fixed-pitch."""
    from PyQt6.QtGui import QFont, QTextCharFormat, QTextCursor, QTextFormat
    block = doc.begin()
    while block.isValid():
        level = block.blockFormat().headingLevel()
        if level > 0 and block.length() > 1:
            fix = QTextCharFormat()
            fix.setFontWeight(QFont.Weight.Bold.value)
            fix.setProperty(QTextFormat.Property.FontSizeAdjustment, 4 - level)
            cur = QTextCursor(block)
            cur.setPosition(block.position() + block.length() - 1, QTextCursor.MoveMode.KeepAnchor)
            cur.mergeCharFormat(fix)
        block = block.next()
    # A pane already on screen lays a long document out bit by bit in the background;
    # changing formats part-way through leaves the paragraphs after the change unlaid,
    # drawn as blank space. Ask for the whole document to be laid out again.
    doc.markContentsDirty(0, doc.characterCount())


def _rtf_text(s: str) -> str:
    out = []
    for ch in s:
        o = ord(ch)
        if ch in "\\{}":
            out.append("\\" + ch)
        elif ch == "\t":
            out.append("\\tab ")
        elif ch in " \n":
            out.append("\\line ")
        elif ch == " ":
            out.append("\\~")
        elif 32 <= o < 127:
            out.append(ch)
        elif o < 32:
            continue
        elif o <= 0xFFFF:
            out.append(f"\\u{o if o < 32768 else o - 65536}?")
        else:                                  # outside the BMP: a UTF-16 surrogate pair
            o -= 0x10000
            hi, lo = 0xD800 + (o >> 10), 0xDC00 + (o & 0x3FF)
            out.append(f"\\u{hi - 65536}?\\u{lo - 65536}?")
    return "".join(out)


HEADING_SIZES = {1: 40, 2: 32, 3: 28, 4: 24, 5: 22, 6: 22}     # half-points


def to_rtf(doc) -> str:
    """The laid-out document as RTF: headings, bold/italic/underline, fixed-pitch code
    (shaded blocks), links (as text + address), bullet and numbered lists, tables."""
    from PyQt6.QtGui import QFont, QTextCursor, QTextFormat, QTextListFormat
    out = [r"{\rtf1\ansi\ansicpg1252\deff0\uc1",
           r"{\fonttbl{\f0\fswiss\fcharset0 Arial;}{\f1\fmodern\fcharset0 Courier New;}}",
           r"{\colortbl;\red0\green0\blue0;\red11\green63\blue168;\red242\green242\blue242;\red106\green115\blue125;}",
           r"\viewkind4\f0\fs22"]

    def runs(block):
        it = block.begin()
        s = []
        while not it.atEnd():
            frag = it.fragment()
            if frag.isValid():
                cf = frag.charFormat()
                text = frag.text().replace("￼", "")
                mono = cf.fontFixedPitch() or any("mono" in f.lower() for f in (cf.fontFamilies() or []))
                bold = cf.fontWeight() >= QFont.Weight.DemiBold.value
                opener = ""
                if mono:
                    opener += r"\f1\fs20"
                if bold:
                    opener += r"\b"
                if cf.fontItalic():
                    opener += r"\i"
                if cf.fontUnderline() and not cf.isAnchor():
                    opener += r"\ul"
                if cf.isAnchor():
                    href = cf.anchorHref()
                    s.append(r"{\field{\*\fldinst{HYPERLINK \"" + _rtf_text(href).replace('"', "") + r"\"}}"
                             r"{\fldrslt{\ul\cf2 " + _rtf_text(text) + "}}}")
                else:
                    s.append("{" + opener + (" " if opener else "") + _rtf_text(text) + "}")
            it += 1
        return "".join(s)

    block = doc.begin()
    seen_tables = set()
    numbers = {}
    while block.isValid():
        cur = QTextCursor(block)
        table = cur.currentTable()
        if table is not None:
            tid = table.firstPosition()
            if tid not in seen_tables:
                seen_tables.add(tid)
                cols = table.columns()
                width = 9000 // max(1, cols)
                for r in range(table.rows()):
                    row = [r"\trowd\trgaph100"]
                    for c in range(cols):
                        row.append(r"\clbrdrt\brdrs\clbrdrl\brdrs\clbrdrb\brdrs\clbrdrr\brdrs\cellx"
                                   + str(width * (c + 1)))
                    cells = []
                    for c in range(cols):
                        cell = table.cellAt(r, c)
                        cc_ = cell.firstCursorPosition()
                        b = cc_.block()
                        txt = []
                        while b.isValid() and b.position() <= cell.lastCursorPosition().position():
                            txt.append(runs(b))
                            b = b.next()
                        bold = r"\b " if r == 0 else ""
                        cells.append(r"\pard\intbl{" + bold + r"\line ".join(txt) + r"}\cell")
                    out.append("".join(row) + "".join(cells) + r"\row")
                out.append(r"\pard")
            block = block.next()
            continue
        bf = block.blockFormat()
        level = bf.headingLevel()
        lst = block.textList()
        code_block = bf.nonBreakableLines()
        if level:
            out.append(r"\pard\sb240\sa80\keepn{\b\fs" + str(HEADING_SIZES.get(level, 22)) + " "
                       + _rtf_text(block.text()) + r"}\par")
        elif lst is not None:
            style = lst.format().style()
            depth = max(1, lst.format().indent())
            indent = 360 * depth
            if style in (QTextListFormat.Style.ListDecimal, QTextListFormat.Style.ListLowerAlpha,
                         QTextListFormat.Style.ListUpperAlpha):
                marker = f"{lst.itemNumber(block) + 1}."
            else:
                marker = "\\bullet"
            out.append(rf"\pard\li{indent + 360}\fi-360\sa40 {marker}\tab " + runs(block) + r"\par")
        elif code_block:
            out.append(r"\pard\li240\sa0\cbpat3{\f1\fs19 " + runs(block).replace("{\\f1\\fs20 ", "{") + r"}\par")
            nxt = block.next()
            if not (nxt.isValid() and nxt.blockFormat().nonBreakableLines()):
                out.append(r"\pard\sa60\par")
        elif bf.hasProperty(QTextFormat.Property.BlockTrailingHorizontalRulerWidth):
            out.append(r"\pard\brdrb\brdrs\brdrw10\brsp20\sa120\par")
        else:
            out.append(r"\pard\sa120 " + runs(block) + r"\par")
        block = block.next()
    out.append("}")
    return "\n".join(out)


# ---- the archive ----------------------------------------------------------------------------
def archive_dir(root) -> Path:
    """This application's archive folder: archive/<folder name>, or <name>-2… when
    another application with the same folder name already has that one."""
    root = str(Path(root).resolve())
    name = Path(root).name or "application"
    n = 1
    while True:
        d = ARCHIVE_ROOT / (name if n == 1 else f"{name}-{n}")
        marker = d / ".application"
        try:
            owner = marker.read_text(encoding="utf-8").strip()
        except OSError:
            owner = None
        if owner is None and not d.exists():
            return d
        if owner == root:
            return d
        n += 1


def _claim(root) -> Path:
    """This application's archive folder, made and marked as its own."""
    d = archive_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    (d / ".application").write_text(str(Path(root).resolve()) + "\n", encoding="utf-8")
    return d


def archive_path(root, rel, fmt) -> Path:
    return archive_dir(root) / f"{rel}.{fmt}"


def update_archive(root, rel, fmt="rtf", lang=None):
    """Rewrite one code file's archive from its saved explanations (or remove it when
    there are none left). Returns its path, or None."""
    root = Path(root).resolve()
    recs = [r for r in cc.saved_for_root(root) if r.get("rel") == rel and r.get("key") != "project"]
    d = archive_dir(root)
    paths = {k: d / f"{rel}.{k}" for k in FORMAT_KEYS}
    if not recs:
        for p in paths.values():
            if p.exists():
                p.unlink()
        return None
    lang = lang or ce_scan.language_of(rel) or ""
    _claim(root)
    p = write(archive_markdown(root, rel, recs, lang), paths[fmt], fmt)
    for k, other in paths.items():                # one format at a time: drop the old one
        if k != fmt and other.exists():
            other.unlink()
    return p


def update_all(root, fmt="rtf"):
    """Every code file's archive for this application (and the application overview)."""
    root = Path(root).resolve()
    rels = sorted({r.get("rel") for r in cc.saved_for_root(root) if r.get("rel")})
    done = [p for p in (update_archive(root, rel, fmt) for rel in rels) if p]
    proj = [r for r in cc.saved_for_root(root) if r.get("key") == "project"]
    ov = archive_dir(root) / f"_the-whole-application.{fmt}"
    for k in FORMAT_KEYS:
        o = archive_dir(root) / f"_the-whole-application.{k}"
        if o.exists() and (k != fmt or not proj):
            o.unlink()
    if proj:
        _claim(root)
        md = "\n\n".join(explanation_markdown(r, root, "") for r in sorted(proj, key=_sort_key))
        done.append(write(md, ov, fmt))
    return done
