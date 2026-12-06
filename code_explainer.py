#!/usr/bin/env python3
"""Code Explainer — read an application's code on the left, Claude's explanation on the right.

Open an application's folder: Code Explainer lists its code files (Python, JavaScript,
TypeScript, C, C++, Java, and also C#, Go, Rust, Kotlin, Swift and the scripts in HTML
pages) with the classes and functions in each. Pick a file, a function, or select some
lines, and press Explain: Claude, running in Code Explainer's own locked-down container
(claude-code-explainer-docker), reads the code and its explanation streams into the
right-hand pane. Line references in it (L12-L20) jump to the code. Explanations are
saved, so they come back instantly next time, and you can ask follow-up questions.
"""

from __future__ import annotations

import html
import os
import sys
import threading
import time
from pathlib import Path

from PyQt6.QtCore import (QObject, QProcess, QProcessEnvironment, QRect, QSize, Qt, QTimer, QUrl,
                          pyqtSignal)
from PyQt6.QtGui import (QAction, QColor, QDesktopServices, QFont, QFontDatabase, QIcon, QKeySequence,
                         QPainter, QPalette, QTextCursor, QTextFormat)
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
                             QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
                             QPushButton, QSplitter, QTextBrowser, QTextEdit, QToolBar, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget, QListWidget, QListWidgetItem,
                             QAbstractItemView, QSizePolicy)

import ce_claude as cc
import ce_export
import ce_scan
from ce_highlight import Highlighter

APP = "Code Explainer"
VERSION = "1.0.0"
HERE = Path(__file__).resolve().parent
ROLE_PATH = Qt.ItemDataRole.UserRole
ROLE_UNIT = Qt.ItemDataRole.UserRole + 1


def fit(w, width, height):
    scr = QApplication.primaryScreen().availableGeometry()
    w.resize(min(width, scr.width() - 40), min(height, scr.height() - 60))


def is_dark():
    return QApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


# ---- the code pane --------------------------------------------------------------------------
class LineNumbers(QWidget):
    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def sizeHint(self):
        return QSize(self.view.gutter_width(), 0)

    def paintEvent(self, e):
        self.view.paint_gutter(e)


class CodeView(QPlainTextEdit):
    """Read-only code with line numbers and a highlighted range."""

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        f = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        f.setPointSize(max(9, f.pointSize()))
        self.setFont(f)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                     | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.gutter = LineNumbers(self)
        self.blockCountChanged.connect(lambda _: self.setViewportMargins(self.gutter_width(), 0, 0, 0))
        self.updateRequest.connect(self._update_gutter)
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)
        self.highlighter = None
        self.mark = None            # (start, end) lines shown as the explained piece

    def gutter_width(self):
        return 14 + self.fontMetrics().horizontalAdvance("9") * max(3, len(str(self.blockCount())))

    def _update_gutter(self, rect, dy):
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        cr = self.contentsRect()
        self.gutter.setGeometry(QRect(cr.left(), cr.top(), self.gutter_width(), cr.height()))

    def paint_gutter(self, e):
        p = QPainter(self.gutter)
        pal = self.palette()
        p.fillRect(e.rect(), pal.color(QPalette.ColorRole.AlternateBase))
        block = self.firstVisibleBlock()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        h = self.fontMetrics().height()
        dim = pal.color(QPalette.ColorRole.PlaceholderText)
        strong = pal.color(QPalette.ColorRole.Text)
        while block.isValid() and top <= e.rect().bottom():
            n = block.blockNumber() + 1
            if block.isVisible():
                inside = self.mark and self.mark[0] <= n <= self.mark[1]
                p.setPen(strong if inside else dim)
                p.drawText(0, top, self.gutter.width() - 6, h, Qt.AlignmentFlag.AlignRight, str(n))
            top += round(self.blockBoundingRect(block).height())
            block = block.next()

    def set_code(self, text, lang):
        self.highlighter = None
        self.setPlainText(text)
        self.highlighter = Highlighter(self.document(), lang, dark=is_dark())
        self.mark = None
        self._paint_mark()

    def show_lines(self, start, end, select=False):
        """Mark lines start..end and scroll them into view."""
        self.mark = (start, end)
        self._paint_mark()
        doc = self.document()
        b = doc.findBlockByNumber(max(0, start - 1))
        cur = QTextCursor(b)
        if select:
            e = doc.findBlockByNumber(max(0, end - 1))
            cur.setPosition(e.position() + e.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        # scroll so the range starts near the top
        self.setTextCursor(QTextCursor(doc.lastBlock()))
        self.setTextCursor(QTextCursor(doc.findBlockByNumber(max(0, start - 4))))
        self.setTextCursor(cur)
        self.gutter.update()

    def clear_mark(self):
        self.mark = None
        self._paint_mark()
        self.gutter.update()

    def _paint_mark(self):
        sels = []
        if self.mark:
            col = QColor("#3a3f1e" if is_dark() else "#fff6c8")
            doc = self.document()
            for n in range(self.mark[0], min(self.mark[1], doc.blockCount()) + 1):
                s = QTextEdit.ExtraSelection()
                s.format.setBackground(col)
                s.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
                s.cursor = QTextCursor(doc.findBlockByNumber(n - 1))
                sels.append(s)
        self.setExtraSelections(sels)

    def selected_lines(self):
        """(first, last) lines of a real selection, or None."""
        c = self.textCursor()
        if not c.hasSelection():
            return None
        doc = self.document()
        a = doc.findBlock(c.selectionStart()).blockNumber() + 1
        bpos = c.selectionEnd()
        b = doc.findBlock(bpos).blockNumber() + 1
        if b > a and doc.findBlock(bpos).position() == bpos:
            b -= 1                                     # selection ends at the start of a line
        return a, b

    def cursor_line(self):
        return self.textCursor().blockNumber() + 1


# ---- background work ------------------------------------------------------------------------
class Worker(QObject):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)
    progress = pyqtSignal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def start(self):
        def run():
            try:
                self.done.emit(self.fn(self.progress.emit))
            except Exception as exc:                  # shown to the person
                self.failed.emit(str(exc))
        threading.Thread(target=run, daemon=True).start()


_workers = set()


def run_worker(fn, done, failed=None, progress=None):
    w = Worker(fn)
    _workers.add(w)
    w.done.connect(lambda r: (_workers.discard(w), done(r)))
    w.failed.connect(lambda m: (_workers.discard(w), failed(m) if failed else None))
    if progress:
        w.progress.connect(progress)
    w.start()
    return w


# ---- sign-in --------------------------------------------------------------------------------
class SigninDialog(QDialog):
    """Sign in to Claude in three steps, without a terminal (see ce_signin.py)."""

    def __init__(self, win):
        import ce_signin
        super().__init__(win)
        self.win = win
        self.console = ce_signin.CONSOLE
        self.session = ce_signin.ConsoleSession() if self.console else ce_signin.Session()
        self.link = ""
        self.setWindowTitle("Sign in to Claude")
        fit(self, 620, 430)
        lay = QVBoxLayout(self)
        if self.console:
            self._build_console(lay)
            return
        intro = QLabel("Explanations need you signed in to your Claude account (Pro, Max, Team or "
                       "Enterprise). Code Explainer keeps this sign-in for its own Claude container only.")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        def step(n, text):
            l = QLabel(f"<b>{n}.</b> {text}")
            l.setWordWrap(True)
            lay.addWidget(l)
            return l
        self.s1 = step(1, "Getting the sign-in page ready (the first time also builds the container, "
                          "which takes a few minutes)…")
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#777")
        lay.addWidget(self.status)
        self.s2 = step(2, "On the sign-in page, sign in to your Claude account if asked, and approve "
                          "(the page calls it <i>Claude Code</i>, which is what writes the explanations).")
        row = QHBoxLayout()
        self.open_btn = QPushButton("Open the sign-in page")
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.link)))
        self.copy_btn = QPushButton("Copy the link")
        self.copy_btn.clicked.connect(lambda: (QApplication.clipboard().setText(self.link),
                                               self.status.setText("Link copied.")))
        row.addWidget(self.open_btn)
        row.addWidget(self.copy_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.s3 = step(3, "The page then shows a code. Copy it, paste it here, and press <i>Finish signing in</i>.")
        row = QHBoxLayout()
        self.code = QLineEdit()
        self.code.setPlaceholderText("Paste the code here")
        self.code.returnPressed.connect(self.finish)
        self.finish_btn = QPushButton("Finish signing in")
        self.finish_btn.clicked.connect(self.finish)
        row.addWidget(self.code, 1)
        row.addWidget(self.finish_btn)
        lay.addLayout(row)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.result, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._enable(False)
        self._work(lambda progress: (setattr(self.session, "log", progress), self.session.start())[1],
                   self._got_link)

    def _build_console(self, lay):
        """Windows: no pseudo-terminal to drive Claude through, so its sign-in opens in
        a console window of its own and the person follows it there."""
        intro = QLabel("Explanations need you signed in to your Claude account (Pro, Max, Team or "
                       "Enterprise). Code Explainer keeps this sign-in for its own Claude container only.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        for n, text in ((1, "A Claude window opens (the first time, it first builds the container, "
                            "which takes a few minutes)."),
                        (2, "In it, press <i>Enter</i> to choose your Claude account. Open the link it "
                            "shows (select it and press <i>Ctrl+C</i> to copy it, then paste it into your "
                            "browser), sign in and approve. The page calls it <i>Claude Code</i>."),
                        (3, "Copy the code the page shows, paste it into the Claude window (right-click "
                            "pastes) and press <i>Enter</i>. Then type <b>/exit</b> and press <i>Enter</i>: "
                            "the window closes and the sign-in is saved.")):
            l = QLabel(f"<b>{n}.</b> {text}")
            l.setWordWrap(True)
            lay.addWidget(l)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#777")
        lay.addWidget(self.status)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.result, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.status.setText("Opening the Claude window…")

        def run(progress):
            self.session.log = progress
            self.session.start()
            progress("Waiting for the Claude window to close (type /exit in it when you are signed in)…")
            return self.session.wait()
        self._work(run, self._finished)

    def _enable(self, on):
        for w in (self.open_btn, self.copy_btn, self.code, self.finish_btn, self.s2, self.s3):
            w.setEnabled(on)

    def _work(self, fn, done):
        run_worker(fn, done, self._failed, self.status.setText)

    def _got_link(self, link):
        self.link = link
        self.s1.setText("<b>1.</b> The sign-in page is ready. ✔")
        self._enable(True)
        QDesktopServices.openUrl(QUrl(link))
        self.status.setText("The sign-in page should now be open in your browser. If not, press "
                            "Open the sign-in page.")
        self.code.setFocus()

    def finish(self):
        code = self.code.text().strip()
        if not code:
            self.status.setText("Paste the code from the sign-in page first.")
            return
        self._enable(False)
        self._work(lambda progress: (setattr(self.session, "log", progress), self.session.finish(code))[1],
                   self._finished)

    def _finished(self, res):
        ok, text = res
        if ok:
            self.result.setText(f"<span style='color:#2e7d32;font-size:13pt'><b>Signed in. ✔</b></span><br>"
                                f"{html.escape(text)}. You can close this window.")
            self.status.setText("")
        else:
            self.result.setText(f"<span style='color:#c62828'><b>Not signed in.</b></span> "
                                f"{html.escape(text)}<br>Close this window and try again.")
        self.win.update_signin()

    def _failed(self, msg):
        self.result.setText(f"<span style='color:#c62828'><b>Something went wrong.</b></span> "
                            f"{html.escape(msg)}")
        self.status.setText("")

    def done(self, r):
        if self.session.proc and self.session.proc.poll() is None:
            threading.Thread(target=self.session.stop, daemon=True).start()
        self.win.update_signin()
        super().done(r)


# ---- saved explanations ---------------------------------------------------------------------
class SavedDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Saved explanations")
        fit(self, 720, 460)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Explanations saved for <b>{html.escape(win.root.name)}</b>, newest first:"))
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.itemDoubleClicked.connect(self.open)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        b = QPushButton("Show")
        b.clicked.connect(lambda: self.open(self.list.currentItem()))
        row.addWidget(b)
        b = QPushButton("Delete")
        b.clicked.connect(self.delete)
        row.addWidget(b)
        row.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay.addLayout(row)
        self.fill()

    def fill(self):
        self.list.clear()
        names = {k: cc.level_name(k) for k in cc.LEVEL_KEYS + list(cc.OLD_LEVELS)}
        for rec in cc.saved_for_root(self.win.root):
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(rec.get("when", 0)))
            fu = len(rec.get("followups") or [])
            it = QListWidgetItem(f"{rec.get('title', rec.get('key'))}   ·   {names.get(rec.get('level'), '')}"
                                 f"   ·   {when}" + (f"   ·   {fu} follow-up(s)" if fu else ""))
            it.setData(ROLE_PATH, rec)
            self.list.addItem(it)

    def open(self, it):
        if it:
            self.win.show_saved_record(it.data(ROLE_PATH))
            self.accept()

    def delete(self):
        items = self.list.selectedItems()
        if not items:
            return
        if QMessageBox.question(self, APP, f"Delete {len(items)} saved explanation(s)?") \
                != QMessageBox.StandardButton.Yes:
            return
        rels = set()
        for it in items:
            rec = it.data(ROLE_PATH)
            cc.delete_saved(rec["_path"])
            if rec.get("rel"):
                rels.add(rec["rel"])
        for rel in rels:
            self.win.update_archive(rel)
        if any(it.data(ROLE_PATH).get("key") == "project" for it in items):
            self.win.update_archive(None)
        self.fill()
        self.win.follow_code(force=True)


HOW_IT_WORKS = """
<h3>Reading code</h3>
<p>Open an application's folder (<b>File ▸ Open application folder…</b>). The list on the left shows
its code files; open a file's arrow to see its classes, functions and methods. Folders such as
<code>node_modules</code>, <code>.git</code>, virtual environments and build output are skipped,
as are minified scripts.</p>
<p>Languages: Python, JavaScript, TypeScript, C, C++ and Java, and also C#, Go, Rust, Kotlin,
Swift, and the scripts inside HTML pages.</p>

<h3>Explaining</h3>
<p><b>Explain</b> (Ctrl+E) explains, in this order of preference: the lines you have selected, the
function or class the cursor is in, or the whole file. <b>Whole file</b> and <b>Whole application</b>
do what they say. Choose how to explain in the list beside it: <b>Beginner</b> (plain words first,
each language feature explained as it appears) or <b>Advanced</b> (step by step through the code,
with a review at the end: likely bugs, edge cases, simpler or safer ways). Explanations in the
styles offered earlier (Overview, Step by step, With a review) are still kept and can be opened from
<b>Explain ▸ Saved explanations…</b> and the archive.</p>
<p>The explanation streams into the right-hand pane. References such as <b>L12–L20</b> are links:
click one to see those lines. Ask a follow-up question in the box under the explanation.</p>
<p>Explanations are saved (in <code>{data}</code>, never in the application's
folder) and come back at once next time. If the code has changed since, Code Explainer says so;
press <b>Explain again</b> for a fresh one. <b>Explain ▸ Saved explanations…</b> lists them all.</p>
<p>The right-hand pane follows the code: open a file, pick a function or select some lines, and
it shows that piece's saved explanation, or stays <b>blank</b> if it has not been explained yet
(at the level chosen). Moving the cursor within an explanation's code keeps it in view.</p>

<h3>Documents and the archive</h3>
<p><b>File ▸ Save the explanation as…</b> (Ctrl+S) writes the explanation in the right-hand pane,
together with the code it explains, as a Rich Text file (<code>.rtf</code>, opens in Word,
LibreOffice or WordPad); OpenDocument, web page and Markdown are offered too.</p>
<p>Code Explainer also keeps an <b>archive</b>: one document for each code file, collecting every
explanation of that file (the whole file first, then each function, class or selection in line
order, at every level, with the follow-up questions and the code as it was when explained). It is
rewritten whenever one of that file's explanations is saved or deleted, in
<code>~/Documents/CodeExplainer/archive/&lt;application&gt;/</code>, laid out like the application's
folders. <b>File ▸ Archive of explanations</b> opens it, rebuilds it, or switches it off;
<b>File ▸ Document format</b> chooses the format for both.</p>

<h3>Where Claude runs</h3>
<p>Claude runs in Code Explainer's own container, <code>claude-code-explainer-docker</code>: the
application's folder is mounted <b>read-only</b>, nothing is writable, the network reaches only
Anthropic, and Claude can only read, list and search files there (no commands, no editing, no web).
Files that look like credentials (<code>.env</code>, <code>*.pem</code>, <code>*.key</code>…) appear
empty to it. It has its own Claude sign-in (<b>Claude ▸ Sign in…</b>), separate from any other.</p>
<p>The first explanation builds the container's two images, which takes a few minutes. Each
explanation then starts a fresh container, which adds a few seconds.</p>
<p>The container needs Docker: Docker Engine on Linux, <b>Docker Desktop</b> on Windows and macOS
(Code Explainer starts it if it isn't running). On Windows, Docker Desktop needs <b>WSL2</b>
(the Windows Subsystem for Linux), which its installer sets up.</p>
"""


# ---- the main window ------------------------------------------------------------------------
class MainWindow(QMainWindow):
    def __init__(self, folder=None):
        super().__init__()
        self.settings = cc.load_settings()
        self.root: Path | None = None
        self.files = []
        self.cur_rel = ""
        self.cur_lang = ""
        self.cur_text = ""
        self.cur_units = []
        self.target: cc.Target | None = None     # what the right pane is about
        self.level = self.settings.get("level", cc.DEFAULT_LEVEL)
        if self.level not in cc.LEVEL_KEYS:
            # a style that is no longer offered: For a beginner stays Beginner, the rest Advanced
            self.level = "beginner" if self.level == "beginner" else cc.DEFAULT_LEVEL
        self.proc: QProcess | None = None
        self.parser: cc.StreamParser | None = None
        self.run_info = {}
        self.stderr_tail = ""
        self.shown_md = ""
        self.render_timer = QTimer(self)
        self.render_timer.setSingleShot(True)
        self.render_timer.timeout.connect(self._render_stream)
        # the right pane follows the code: its saved explanation, or blank
        self.follow_timer = QTimer(self)
        self.follow_timer.setSingleShot(True)
        self.follow_timer.timeout.connect(self.follow_code)
        self.setWindowTitle(APP)
        icon = HERE / "icons" / "code-explainer-256.png"
        if icon.exists():
            self.setWindowIcon(QIcon(str(icon)))
        self._build()
        fit(self, 1280, 760)
        self.update_signin()
        start = folder or self.settings.get("last_folder")
        if start and Path(start).is_dir():
            self.open_folder(start)
        else:
            self.show_markdown(self._welcome())

    # ---- layout
    def _build(self):
        mb = self.menuBar()
        m = mb.addMenu("&File")
        self._act(m, "&Open application folder…", self.choose_folder, "Ctrl+O")
        self.recent_menu = m.addMenu("Open &recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self._act(m, "Re&load the folder", lambda: self.root and self.open_folder(self.root), "F5")
        m.addSeparator()
        self._act(m, "&Save the explanation as…", self.save_document, "Ctrl+S")
        am = m.addMenu("&Archive of explanations")
        self._act(am, "Open &this file's archive", self.open_file_archive)
        self._act(am, "Open the &archive folder", self.open_archive_folder)
        self._act(am, "&Rebuild the archive for this application", self.rebuild_archive)
        am.addSeparator()
        self.a_archive = self._act(am, "&Keep an archive for each code file", self.toggle_archive)
        self.a_archive.setCheckable(True)
        self.a_archive.setChecked(self.settings.get("archive", True))
        self.format_menu = m.addMenu("Document &format")
        self.format_menu.aboutToShow.connect(self._fill_formats)
        m.addSeparator()
        self._act(m, "&Quit", self.close, "Ctrl+Q")
        m = mb.addMenu("&Explain")
        self.a_explain = self._act(m, "&Explain (selection, else the function or class, else the file)",
                                   self.explain_auto, "Ctrl+E")
        self._act(m, "Explain the whole &file", self.explain_file, "Ctrl+Shift+E")
        self._act(m, "Explain the whole &application", self.explain_project, "Ctrl+Alt+E")
        self._act(m, "Explain &again (ignore the saved one)", lambda: self.explain(self.target, fresh=True)
                  if self.target else None, "Ctrl+R")
        self.a_stop = self._act(m, "&Stop", self.stop, "Esc")
        m.addSeparator()
        self._act(m, "Sa&ved explanations…", self.show_saved_list, "Ctrl+Shift+S")
        m = mb.addMenu("&Claude")
        self._act(m, "&Sign in to Claude…", self.sign_in)
        self.model_menu = m.addMenu("&Model")
        self.model_menu.aboutToShow.connect(self._fill_models)
        m.addSeparator()
        self._act(m, "Build or &upgrade the container now", self.upgrade_images)
        m = mb.addMenu("&View")
        self.a_files = self._act(m, "&Files list", self.toggle_files, "Ctrl+B")
        self.a_files.setCheckable(True)
        self.a_files.setChecked(True)
        self._act(m, "&Bigger text", lambda: self.zoom(1), "Ctrl+=")
        self._act(m, "&Smaller text", lambda: self.zoom(-1), "Ctrl+-")
        m = mb.addMenu("&Help")
        self._act(m, "&How Code Explainer works", self.how, "F1")
        self._act(m, "&About Code Explainer", self.about)

        tb = QToolBar("Explain")
        tb.setMovable(False)
        self.addToolBar(tb)
        b = QPushButton("Open folder…")
        b.clicked.connect(self.choose_folder)
        tb.addWidget(b)
        tb.addSeparator()
        self.explain_btn = QPushButton("Explain")
        self.explain_btn.setDefault(True)
        f = self.explain_btn.font()
        f.setBold(True)
        self.explain_btn.setFont(f)
        self.explain_btn.clicked.connect(self.explain_auto)
        tb.addWidget(self.explain_btn)
        self.level_box = QComboBox()
        for k, name, _ in cc.LEVELS:
            self.level_box.addItem(name, k)
        self.level_box.setCurrentIndex(cc.LEVEL_KEYS.index(self.level))
        self.level_box.currentIndexChanged.connect(self._level_changed)
        self.level_box.setToolTip("How to explain")
        tb.addWidget(self.level_box)
        b = QPushButton("Whole file")
        b.clicked.connect(self.explain_file)
        tb.addWidget(b)
        b = QPushButton("Whole application")
        b.clicked.connect(self.explain_project)
        tb.addWidget(b)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self.stop)
        self.stop_btn.setEnabled(False)
        tb.addWidget(self.stop_btn)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        self.signin_lbl = QLabel()
        self.signin_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.signin_lbl.linkActivated.connect(lambda _: self.sign_in())
        tb.addWidget(self.signin_lbl)

        # left: files list + code
        self.files_panel = QWidget()
        fl = QVBoxLayout(self.files_panel)
        fl.setContentsMargins(0, 0, 0, 0)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter files…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        fl.addWidget(self.filter)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemExpanded.connect(self._expand_file)
        self.tree.itemClicked.connect(self._tree_clicked)
        self.tree.itemActivated.connect(self._tree_clicked)
        fl.addWidget(self.tree, 1)
        self.count_lbl = QLabel()
        self.count_lbl.setStyleSheet("color:#888")
        fl.addWidget(self.count_lbl)

        code_panel = QWidget()
        cl = QVBoxLayout(code_panel)
        cl.setContentsMargins(0, 0, 0, 0)
        self.code_lbl = QLabel("No file open")
        self.code_lbl.setTextFormat(Qt.TextFormat.PlainText)
        cl.addWidget(self.code_lbl)
        self.code = CodeView()
        self.code.cursorPositionChanged.connect(self._update_explain_label)
        self.code.selectionChanged.connect(self._update_explain_label)
        self.code.cursorPositionChanged.connect(lambda: self.follow_timer.start(300))
        self.code.selectionChanged.connect(lambda: self.follow_timer.start(300))
        cl.addWidget(self.code, 1)

        # right: the explanation
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.exp_lbl = QLabel()
        self.exp_lbl.setWordWrap(True)
        self.exp_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.exp_lbl.linkActivated.connect(self._header_link)
        rl.addWidget(self.exp_lbl)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self._link)
        self.view.document().setDefaultStyleSheet("code, pre { font-family: monospace; }")
        rl.addWidget(self.view, 1)
        self.status_lbl = QLabel()
        self.status_lbl.setStyleSheet("color:#888")
        self.status_lbl.setWordWrap(True)
        rl.addWidget(self.status_lbl)
        row = QHBoxLayout()
        self.ask = QLineEdit()
        self.ask.setPlaceholderText("Ask a question about this code…")
        self.ask.returnPressed.connect(self.ask_question)
        row.addWidget(self.ask, 1)
        self.ask_btn = QPushButton("Ask")
        self.ask_btn.clicked.connect(self.ask_question)
        row.addWidget(self.ask_btn)
        b = QPushButton("Copy")
        b.setToolTip("Copy the explanation (Markdown)")
        b.clicked.connect(lambda: QApplication.clipboard().setText(self.shown_md))
        row.addWidget(b)
        rl.addLayout(row)

        self.left = QSplitter(Qt.Orientation.Horizontal)
        self.left.addWidget(self.files_panel)
        self.left.addWidget(code_panel)
        self.left.setStretchFactor(1, 1)
        self.main = QSplitter(Qt.Orientation.Horizontal)
        self.main.addWidget(self.left)
        self.main.addWidget(right)
        self.setCentralWidget(self.main)
        sizes = self.settings.get("splits")
        self.left.setSizes(sizes[0] if sizes else [230, 560])
        self.main.setSizes(sizes[1] if sizes else [790, 490])
        self.zoom(self.settings.get("zoom", 0), save=False)
        self._busy(False)

    def _act(self, menu, text, fn, key=None):
        a = QAction(text, self)
        if key:
            a.setShortcut(QKeySequence(key))
        a.triggered.connect(fn)
        menu.addAction(a)
        return a

    # ---- settings
    def _save_settings(self):
        self.settings["splits"] = [self.left.sizes(), self.main.sizes()]
        self.settings["level"] = self.level
        cc.save_settings(self.settings)

    def closeEvent(self, e):
        self.stop()
        self._save_settings()
        super().closeEvent(e)

    def zoom(self, step, save=True):
        z = max(-4, min(12, (self.settings.get("zoom", 0) + step) if save else step))
        self.settings["zoom"] = z
        for w in (self.code, self.view):
            f = w.font()
            base = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont if w is self.code
                                            else QFontDatabase.SystemFont.GeneralFont).pointSize()
            f.setPointSize(max(6, max(9, base) + z))
            w.setFont(f)
        self.code.setViewportMargins(self.code.gutter_width(), 0, 0, 0)
        if save:
            self._save_settings()

    def toggle_files(self):
        self.files_panel.setVisible(not self.files_panel.isVisible())
        self.a_files.setChecked(self.files_panel.isVisible())

    def _level_changed(self):
        self.level = self.level_box.currentData()
        self._save_settings()
        if self.target and not self.proc:
            rec = cc.load_saved(self.target, self.level)
            if rec:
                self._show_record(self.target, rec)
            else:
                self.show_blank(self.target)

    def _fill_recent(self):
        self.recent_menu.clear()
        for f in self.settings.get("recent", []):
            a = self.recent_menu.addAction(f)
            a.triggered.connect(lambda _=False, f=f: self.open_folder(f))
        if not self.settings.get("recent"):
            self.recent_menu.addAction("(none yet)").setEnabled(False)

    def _fill_models(self):
        self.model_menu.clear()
        cur = self.settings.get("model", "")
        for k, name in cc.MODELS:
            a = self.model_menu.addAction(name)
            a.setCheckable(True)
            a.setChecked(k == cur)
            a.triggered.connect(lambda _=False, k=k: (self.settings.__setitem__("model", k), self._save_settings()))

    # ---- the folder
    def choose_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Open an application's folder",
                                             str(self.root or Path.home()))
        if d:
            self.open_folder(d)

    def open_folder(self, folder):
        root = Path(folder).resolve()
        if root == Path.home() or root == Path("/"):
            QMessageBox.information(self, APP, "Open the folder of one application, not your whole home "
                                    "folder: Claude is given the folder you open (read-only).")
            return
        self.stop()
        self.root = root
        self.files, cut = ce_scan.scan_folder(root)
        self.settings["last_folder"] = str(root)
        rec = [str(root)] + [f for f in self.settings.get("recent", []) if f != str(root)]
        self.settings["recent"] = rec[:12]
        self._save_settings()
        self.setWindowTitle(f"{root.name} — {APP}")
        self._fill_tree()
        langs = {}
        for _, lg in self.files:
            langs[lg] = langs.get(lg, 0) + 1
        self.count_lbl.setText(f"{len(self.files)} code files" + (" (first 5000)" if cut else "") + ": "
                               + ", ".join(f"{ce_scan.LANG_NAMES[k]} {v}" for k, v in
                                           sorted(langs.items(), key=lambda kv: -kv[1])))
        self.count_lbl.setWordWrap(True)
        self.cur_rel = ""
        self.code.set_code("", "")
        self.code_lbl.setText(str(root))
        self.target = None
        if not self.files:
            self.show_markdown(f"# No code found\n\nCode Explainer found no Python, JavaScript, TypeScript, "
                               f"C, C++, Java, C#, Go, Rust, Kotlin, Swift or HTML files in `{root}`.")
        else:
            proj = cc.Target(root, "project")
            rec = cc.load_saved(proj, self.level)
            if rec:
                self._show_record(proj, rec)
            else:
                self.show_markdown(self._welcome(folder_open=True))
        # open the likeliest entry point
        first = self._entry_point()
        if first:
            self.open_file(first, follow=False)
        self._update_explain_label()

    def _entry_point(self):
        names = [r for r, _ in self.files]
        base = self.root.name.lower().replace("-", "").replace("_", "")
        for r in names:
            stem = Path(r).stem.lower().replace("-", "").replace("_", "")
            if "/" not in r and stem == base:
                return r
        for pref in ("main.py", "app.py", "__main__.py", "index.js", "main.js", "main.cpp", "main.c",
                     "Main.java", "index.html", "main.go", "main.rs", "index.ts"):
            for r in names:
                if r == pref or r.endswith("/" + pref) and r.count("/") <= 2:
                    return r
        return names[0] if names else None

    def _fill_tree(self):
        self.tree.clear()
        folders = {"": self.tree.invisibleRootItem()}

        def folder(path):
            if path in folders:
                return folders[path]
            parent = folder(path.rsplit("/", 1)[0] if "/" in path else "")
            it = QTreeWidgetItem([path.rsplit("/", 1)[-1] + "/"])
            parent.addChild(it)
            folders[path] = it
            return it
        style = self.style()
        dir_icon = style.standardIcon(style.StandardPixmap.SP_DirIcon)
        file_icon = style.standardIcon(style.StandardPixmap.SP_FileIcon)
        for rel, lang in self.files:
            parent = folder(rel.rsplit("/", 1)[0] if "/" in rel else "")
            it = QTreeWidgetItem([rel.rsplit("/", 1)[-1]])
            it.setIcon(0, file_icon)
            it.setToolTip(0, f"{rel} ({ce_scan.LANG_NAMES.get(lang, lang)})")
            it.setData(0, ROLE_PATH, rel)
            it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            parent.addChild(it)
        for p, it in folders.items():
            if p:
                it.setIcon(0, dir_icon)
                it.setExpanded(p.count("/") < 1 and len(self.files) < 300)

    def _apply_filter(self, text):
        text = text.lower().strip()

        def visit(it):
            rel = it.data(0, ROLE_PATH)
            unit = it.data(0, ROLE_UNIT)
            if unit is not None:
                return True
            if rel:
                show = not text or text in rel.lower()
                it.setHidden(not show)
                return show
            any_shown = False
            for i in range(it.childCount()):
                any_shown |= visit(it.child(i))
            it.setHidden(not any_shown)
            if text and any_shown:
                it.setExpanded(True)
            return any_shown
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):
            visit(root.child(i))

    def _units_of(self, rel):
        """(text, lang, units) for a file, or raises OSError."""
        lang = dict(self.files).get(rel) or ce_scan.language_of(rel)
        text = ce_scan.read_text(self.root / rel)
        return text, lang, ce_scan.units_for(text, lang)

    def _expand_file(self, it):
        rel = it.data(0, ROLE_PATH)
        if not rel or it.childCount():
            return
        try:
            if rel == self.cur_rel:
                units = self.cur_units
            else:
                _, _, units = self._units_of(rel)
        except OSError as exc:
            it.addChild(QTreeWidgetItem([f"(cannot read: {exc})"]))
            return
        self._add_units(it, rel, units)
        if not units:
            it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)

    def _add_units(self, parent, rel, units):
        for u in units:
            c = QTreeWidgetItem([f"{u.name}"])
            c.setToolTip(0, f"{u.kind} {u.qual} — lines {u.start}–{u.end}")
            c.setData(0, ROLE_PATH, rel)
            c.setData(0, ROLE_UNIT, u.qual)
            c.setText(0, f"{u.name}  ·  {u.kind}")
            parent.addChild(c)
            self._add_units(c, rel, u.children)

    def _tree_clicked(self, it, col=0):
        rel = it.data(0, ROLE_PATH)
        if not rel:
            return
        qual = it.data(0, ROLE_UNIT)
        if rel != self.cur_rel:
            self.open_file(rel)
        if qual:
            u = ce_scan.find_unit(self.cur_units, qual)
            if u:
                self.code.show_lines(u.start, u.end)
                self.follow_timer.stop()
                self.code.setFocus()
                t = cc.Target(self.root, "unit", rel, self.cur_lang, self.cur_text, u.start, u.end, u)
                if not self.proc:
                    self.show_saved_or_blank(t)
        self._update_explain_label()

    def open_file(self, rel, follow=True):
        try:
            text, lang, units = self._units_of(rel)
        except OSError as exc:
            QMessageBox.warning(self, APP, f"Cannot read {rel}: {exc}")
            return
        self.cur_rel, self.cur_lang, self.cur_text, self.cur_units = rel, lang, text, units
        self.code.set_code(text, lang)
        n = text.count("\n") + 1
        self.code_lbl.setText(f"{rel}   ·   {ce_scan.LANG_NAMES.get(lang, lang)}   ·   {n} lines   ·   "
                              f"{sum(1 for u in units for _ in u.walk())} classes/functions")
        # select it in the tree
        it = self._find_item(rel)
        if it:
            self.tree.setCurrentItem(it)
        self.follow_timer.stop()
        if follow and not self.proc:
            self.show_saved_or_blank(cc.Target(self.root, "file", rel, lang, text))
        self._update_explain_label()

    def _find_item(self, rel):
        def visit(it):
            for i in range(it.childCount()):
                c = it.child(i)
                if c.data(0, ROLE_PATH) == rel and c.data(0, ROLE_UNIT) is None:
                    return c
                if c.data(0, ROLE_PATH) is None:
                    r = visit(c)
                    if r:
                        return r
            return None
        return visit(self.tree.invisibleRootItem())

    # ---- what Explain will explain
    def auto_target(self):
        if not self.root or not self.cur_rel:
            return None
        sel = self.code.selected_lines()
        if sel:
            # a selection that is exactly a unit counts as that unit
            for u in self.cur_units:
                for v in u.walk():
                    if (v.start, v.end) == sel:
                        return cc.Target(self.root, "unit", self.cur_rel, self.cur_lang, self.cur_text,
                                         v.start, v.end, v)
            return cc.Target(self.root, "lines", self.cur_rel, self.cur_lang, self.cur_text, *sel)
        u = ce_scan.innermost_at(self.cur_units, self.code.cursor_line())
        if u:
            return cc.Target(self.root, "unit", self.cur_rel, self.cur_lang, self.cur_text, u.start, u.end, u)
        return cc.Target(self.root, "file", self.cur_rel, self.cur_lang, self.cur_text)

    def _update_explain_label(self):
        t = self.auto_target()
        if not t:
            self.explain_btn.setText("Explain")
            self.explain_btn.setToolTip("Open a file first")
            return
        if t.scope == "lines":
            txt = f"Explain lines {t.start}–{t.end}"
        elif t.scope == "unit":
            txt = f"Explain {t.unit.kind} {t.unit.name}"
        else:
            txt = "Explain this file"
        if len(txt) > 42:
            txt = txt[:40] + "…"
        self.explain_btn.setText(txt)
        self.explain_btn.setToolTip(t.title())

    # ---- explaining
    def explain_auto(self):
        t = self.auto_target()
        if t:
            self.explain(t)
        elif self.root:
            self.explain_project()
        else:
            self.choose_folder()

    def explain_file(self):
        if self.cur_rel:
            self.explain(cc.Target(self.root, "file", self.cur_rel, self.cur_lang, self.cur_text))

    def explain_project(self):
        if self.root:
            self.explain(cc.Target(self.root, "project"))
        else:
            self.choose_folder()

    def explain(self, t: cc.Target, fresh=False, question=""):
        if self.proc:
            self.stop()
        if not question and not fresh:
            rec = cc.load_saved(t, self.level)
            if rec and not cc.is_stale(t, rec):
                self._show_record(t, rec)
                return
        why = cc.unavailable()
        if why:
            self.target = t
            self._header(t)
            self.show_markdown("# Claude is not available here\n\n" + why.replace("\n\n", "\n\n    ", 1))
            return
        state, _ = cc.signin_state()
        if state in ("none",):
            self.target = t
            self._header(t)
            self.show_markdown("# Sign in to Claude first\n\nExplanations come from Claude, and Code "
                               "Explainer's container has its own sign-in. Choose **Claude ▸ Sign in to "
                               "Claude…** (or the link at the top right), then press Explain again.")
            return
        previous = ""
        if question:
            rec = cc.load_saved(t, self.level)
            previous = rec.get("text", "") if rec else self.shown_md
        req = cc.prepare_request(t, self.level, question, previous)
        model = self.settings.get("model", "")
        argv = cc.argv_for(t, req, model)
        self.target = t
        if t.scope in ("unit", "lines") and t.rel == self.cur_rel:
            self.code.show_lines(t.start, t.end)
            self.follow_timer.stop()
        self.parser = cc.StreamParser()
        self.run_info = {"target": t, "level": self.level, "question": question, "started": time.time(),
                         "before": self.shown_md if question else ""}
        self.stderr_tail = ""
        self._header(t, note=("Answering: " + html.escape(question)) if question else "")
        if not question:
            self.show_markdown("")
        self.status_lbl.setText("Starting Claude's container…" + ("" if cc.images_built() else
                                " The first time, this builds it: a few minutes."))
        p = QProcess(self)
        # PATH already holds the launcher's and Docker's folders (ce_claude._extend_path)
        p.setProcessEnvironment(QProcessEnvironment.systemEnvironment())
        p.readyReadStandardOutput.connect(self._stdout)
        p.readyReadStandardError.connect(self._stderr)
        p.finished.connect(self._finished)
        p.errorOccurred.connect(self._proc_error)
        self._out_buf = b""
        self.proc = p
        self._busy(True)
        p.start(argv[0], argv[1:])

    def ask_question(self):
        q = self.ask.text().strip()
        if not q:
            return
        if not self.target:
            QMessageBox.information(self, APP, "Explain something first, then ask about it.")
            return
        self.ask.clear()
        self.explain(self.target, question=q)

    def stop(self):
        if self.proc:
            p = self.proc
            self.proc = None
            self.status_lbl.setText("Stopped.")
            try:
                p.finished.disconnect()
            except TypeError:
                pass
            p.terminate()
            if not p.waitForFinished(8000):
                p.kill()
                p.waitForFinished(2000)
            self._busy(False)

    def _busy(self, on):
        self.stop_btn.setEnabled(on)
        self.a_stop.setEnabled(on)
        self.ask_btn.setEnabled(not on)

    def _stdout(self):
        if not self.proc:
            return
        self._out_buf += bytes(self.proc.readAllStandardOutput())
        *lines, self._out_buf = self._out_buf.split(b"\n")
        changed = False
        for line in lines:
            changed |= self.parser.feed(line.decode("utf-8", "replace"))
        if changed:
            self.status_lbl.setText(self.parser.status)
            if not self.render_timer.isActive():
                self.render_timer.start(120)

    def _stderr(self):
        if not self.proc:
            return
        txt = bytes(self.proc.readAllStandardError()).decode("utf-8", "replace")
        self.stderr_tail = (self.stderr_tail + txt)[-4000:]
        last = [l.strip() for l in txt.splitlines() if l.strip()]
        if last and self.parser and not self.parser.text:
            line = last[-1]
            if "model" in line and line.startswith(cc.LAUNCHER):
                line = "Claude's container is starting (" + line.split(": ", 1)[-1] + ")…"
            self.status_lbl.setText(line[:200])

    def _render_stream(self):
        if not self.parser:
            return
        q = self.run_info.get("question")
        if q:
            md = self.run_info["before"] + f"\n\n---\n\n### Q: {q}\n\n" + self.parser.text
        else:
            md = self.parser.text
        self.show_markdown(md, keep_scroll=True)

    def _proc_error(self, err):
        if err == QProcess.ProcessError.FailedToStart and self.proc:
            self.proc = None
            self._busy(False)
            self.show_markdown(f"# Could not start Claude\n\n{cc.unavailable() or 'The launcher did not start.'}")

    def _finished(self, code, status):
        p = self.proc
        if p is None:
            return
        self._out_buf += bytes(p.readAllStandardOutput())
        for line in self._out_buf.split(b"\n"):
            self.parser.feed(line.decode("utf-8", "replace"))
        self._out_buf = b""
        self.proc = None
        self._busy(False)
        self.render_timer.stop()
        info = self.run_info
        t, pz = info["target"], self.parser
        secs = time.time() - info["started"]
        if pz.done and not pz.error and pz.text:
            rec = cc.save(t, info["level"], pz.text, info["question"], pz.model, pz.cost, pz.files_read)
            self._show_record(t, rec, just_made=True)
            self.update_archive(t.rel if t.scope != "project" else None)
            cost = f" · ${pz.cost:.3f}" if isinstance(pz.cost, (int, float)) else ""
            looked = []
            if pz.files_read:
                looked.append(f"read {len(pz.files_read)} file(s)")
            if pz.searches:
                looked.append(f"{pz.searches} search(es)")
            reads = (" · " + ", ".join(looked)) if looked else " · looked nothing up"
            self.status_lbl.setText(f"Done in {secs:.0f} s · {pz.model or 'Claude'}{cost}{reads}")
            return
        tail = self.stderr_tail.strip().splitlines()[-12:]
        err = pz.error or "\n".join(tail) or f"The launcher ended with code {code}."
        self.status_lbl.setText("Failed.")
        if cc.needs_signin(err) or cc.needs_signin(self.stderr_tail):
            self.show_markdown("# Claude needs you to sign in\n\nThe container's Claude sign-in is missing "
                               "or has expired. Choose **Claude ▸ Sign in to Claude…**, then press Explain "
                               f"again.\n\n```\n{err.strip()}\n```")
            self.update_signin()
            return
        partial = (pz.text + "\n\n---\n\n") if pz.text else ""
        self.show_markdown(partial + f"# The explanation did not finish\n\n```\n{err.strip()}\n```")

    # ---- the right pane
    def _header(self, t, rec=None, note=""):
        bits = [f"<b>{html.escape(t.title())}</b>"]
        sub = [cc.level_name(rec.get("level") if rec else self.level)]
        if rec:
            sub.append("saved " + time.strftime("%Y-%m-%d %H:%M", time.localtime(rec.get("when", 0))))
            if rec.get("model"):
                sub.append(html.escape(rec["model"]))
            sub.append("<a href='again'>Explain again</a>")
        if t.scope in ("unit", "lines") and t.rel:
            sub.append(f"<a href='show'>Show the code</a>")
        bits.append(" · ".join(s for s in sub if s))
        if note:
            bits.append(note)
        self.exp_lbl.setText("<br>".join(bits))

    def _header_link(self, href):
        if href == "again" and self.target:
            self.explain(self.target, fresh=True)
        elif href == "show" and self.target:
            self._goto(self.target.rel, self.target.start, self.target.end)

    def _show_record(self, t, rec, just_made=False):
        self.target = t
        note = ""
        if not just_made and cc.is_stale(t, rec):
            note = ("<span style='color:#c62828'>The code has changed since this was written.</span> "
                    "<a href='again'>Explain again</a>")
        self._header(t, rec, note)
        self.show_markdown(cc.full_markdown(rec), keep_scroll=just_made and bool(rec.get("followups")))
        if not just_made:
            self.status_lbl.setText("")

    def show_saved_record(self, rec):
        """Open a saved explanation from the list: its file and lines too."""
        key = rec.get("key", "")
        if self.level != rec.get("level") and rec.get("level") in cc.LEVEL_KEYS:
            self.level_box.blockSignals(True)
            self.level = rec["level"]
            self.level_box.setCurrentIndex(cc.LEVEL_KEYS.index(self.level))
            self.level_box.blockSignals(False)
        if key == "project":
            self._show_record(cc.Target(self.root, "project"), rec)
            return
        rel = rec.get("rel", "")
        if rel and (self.root / rel).is_file():
            if rel != self.cur_rel:
                self.open_file(rel)
            if key.startswith("unit:"):
                u = ce_scan.find_unit(self.cur_units, key.rsplit(":", 1)[-1])
                if u:
                    t = cc.Target(self.root, "unit", rel, self.cur_lang, self.cur_text, u.start, u.end, u)
                    self.code.show_lines(u.start, u.end)
                    self._show_record(t, rec)
                    return
            elif key.startswith("lines:"):
                a, b = rec.get("lines", [1, 1])
                t = cc.Target(self.root, "lines", rel, self.cur_lang, self.cur_text, a, b)
                self.code.show_lines(a, b)
                self._show_record(t, rec)
                return
            self._show_record(cc.Target(self.root, "file", rel, self.cur_lang, self.cur_text), rec)
            return
        self.exp_lbl.setText(f"<b>{html.escape(rec.get('title', ''))}</b> (the file is no longer there)")
        self.show_markdown(cc.full_markdown(rec))

    def show_markdown(self, md, keep_scroll=False):
        self.shown_md = md
        sb = self.view.verticalScrollBar()
        at_end = sb.value() >= sb.maximum() - 4
        pos = sb.value()
        self.view.setMarkdown(cc.link_lines(md))
        ce_export.even_headings(self.view.document())
        if keep_scroll:
            sb.setValue(sb.maximum() if at_end and self.proc else pos)

    def _link(self, url: QUrl):
        s = url.toString()
        if s.startswith("line:"):
            try:
                a, b = (int(x) for x in s[5:].split("-"))
            except ValueError:
                return
            rel = self.target.rel if self.target and self.target.rel else self.cur_rel
            self._goto(rel, a, b)
        elif url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)

    def _goto(self, rel, a, b):
        if not rel:
            return
        if rel != self.cur_rel:
            self.open_file(rel)
        self.code.show_lines(a, max(a, b))
        self.follow_timer.stop()
        self.code.setFocus()

    def _welcome(self, folder_open=False):
        if not folder_open:
            return ("# Code Explainer\n\nOpen an application's folder (**File ▸ Open application folder…**). "
                    "Its code appears on the left; Claude's explanations appear here.\n\n"
                    "Press **F1** for how it works.")
        return (f"# {self.root.name}\n\n{len(self.files)} code files. Pick a file or a function on the left, "
                "or select some lines, and press **Explain** (Ctrl+E). **Whole application** explains how "
                "the whole thing fits together.\n\nReferences like L12-L20 in an explanation are links "
                "to the code.")

    # ---- following the code
    def show_blank(self, t):
        """Nothing saved for this piece of code (at this level): an empty pane."""
        self.target = t
        other = [k for k in cc.LEVEL_KEYS if k != self.level and cc.load_saved(t, k)]
        old = [k for k in cc.OLD_LEVELS if cc.load_saved(t, k)]
        why = ""
        if other:
            why = f" this way (it has a {cc.level_name(other[0])} explanation)"
        elif old:
            why = (" this way (it has an explanation in an older style: "
                   + ", ".join(cc.level_name(k).replace(" (older style)", "") for k in old)
                   + ", under Explain ▸ Saved explanations)")
        self._header(t, note="<span style='color:#888'>Not explained yet" + why
                             + ": press <b>Explain</b>.</span>")
        self.show_markdown("")
        self.status_lbl.setText("")

    def show_saved_or_blank(self, t):
        rec = cc.load_saved(t, self.level)
        if rec:
            if not (self.target and self.target.key == t.key and self.shown_md):
                self._show_record(t, rec)
        else:
            self.show_blank(t)

    def follow_code(self, force=False):
        """The cursor or selection moved: show the saved explanation of the piece of code
        now in question, keep an explanation that covers where the cursor is, or else
        show a blank pane."""
        if self.proc or not self.root or not self.cur_rel:
            return
        t = self.auto_target()
        if t is None:
            return
        rec = cc.load_saved(t, self.level)
        if rec:
            if force or not (self.target and self.target.key == t.key and self.shown_md):
                self._show_record(t, rec)
            return
        cur = self.target
        if not force and cur and cur.rel == self.cur_rel and self.shown_md.strip() \
                and not self.code.selected_lines():
            line = self.code.cursor_line()
            if cur.scope == "file" or (cur.scope in ("unit", "lines") and cur.start <= line <= cur.end):
                return
        self.show_blank(t)

    # ---- documents and the archive
    def doc_format(self):
        f = self.settings.get("format", "rtf")
        return f if f in ce_export.FORMAT_KEYS else "rtf"

    def _fill_formats(self):
        self.format_menu.clear()
        for k, label in ce_export.FORMATS:
            a = self.format_menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(k == self.doc_format())
            a.triggered.connect(lambda _=False, k=k: self.set_format(k))

    def set_format(self, k):
        if k == self.doc_format():
            return
        self.settings["format"] = k
        self._save_settings()
        if self.root and self.settings.get("archive", True):
            self.rebuild_archive(quiet=True)

    def save_document(self):
        """The explanation in the right pane, with the code it explains, as a document."""
        if not self.shown_md.strip() or not self.target:
            QMessageBox.information(self, APP, "There is no explanation in the right-hand pane to save.")
            return
        t = self.target
        rec = cc.load_saved(t, self.level) or {"title": t.title(), "level": self.level, "text": self.shown_md,
                                               "when": time.time()}
        if not rec.get("text"):
            rec = dict(rec, text=self.shown_md)
        code, first = "", 1
        if t.scope in ("unit", "lines"):
            code, first = t.code(), t.start
        elif t.scope == "file" and t.text.count("\n") < cc.INLINE_MAX_LINES:
            code = t.text
        md = ce_export.explanation_markdown(rec, t.root, t.lang, code=code, first=first)
        fmt = self.doc_format()
        name = t.title().split(" — ")[0].replace("/", "-")
        name = "".join(c if c.isalnum() or c in "-_." else "-" for c in name).strip("-")[:70] or "explanation"
        start = Path(self.settings.get("save_dir") or (Path.home() / "Documents")) / f"{name}.{fmt}"
        filters = [lab for k, lab in ce_export.FORMATS]
        chosen = filters[ce_export.FORMAT_KEYS.index(fmt)]
        fn, flt = QFileDialog.getSaveFileName(self, "Save the explanation", str(start), ";;".join(filters), chosen)
        if not fn:
            return
        k = ce_export.FORMAT_KEYS[filters.index(flt)] if flt in filters else fmt
        if not fn.lower().endswith("." + k):
            fn += "." + k
        try:
            ce_export.write(md, fn, k)
        except OSError as exc:
            QMessageBox.warning(self, APP, f"Could not save {fn}:\n{exc}")
            return
        self.settings["save_dir"] = str(Path(fn).parent)
        self._save_settings()
        self.status_lbl.setText(f"Saved {fn}")

    def update_archive(self, rel):
        """Rewrite one code file's archive (rel None: the whole-application overview)."""
        if not self.root or not self.settings.get("archive", True):
            return None
        try:
            if rel is None:
                ce_export.update_all(self.root, self.doc_format())
                return None
            return ce_export.update_archive(self.root, rel, self.doc_format())
        except OSError as exc:
            self.status_lbl.setText(f"Could not update the archive: {exc}")
            return None

    def toggle_archive(self):
        on = self.a_archive.isChecked()
        self.settings["archive"] = on
        self._save_settings()
        if on and self.root:
            self.rebuild_archive(quiet=True)

    def rebuild_archive(self, quiet=False):
        if not self.root:
            return
        try:
            done = ce_export.update_all(self.root, self.doc_format())
        except OSError as exc:
            QMessageBox.warning(self, APP, f"Could not write the archive: {exc}")
            return
        if not quiet:
            QMessageBox.information(self, APP, f"The archive for {self.root.name} has {len(done)} document(s), in\n"
                                    f"{ce_export.archive_dir(self.root)}")

    def open_file_archive(self):
        if not self.root or not self.cur_rel:
            return
        p = ce_export.archive_path(self.root, self.cur_rel, self.doc_format())
        if not p.exists():
            p = self.update_archive(self.cur_rel) if self.settings.get("archive", True) else None
        if not p:
            QMessageBox.information(self, APP, f"{self.cur_rel} has no saved explanations yet"
                                    + ("" if self.settings.get("archive", True)
                                       else " (and the archive is switched off)") + ".")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def open_archive_folder(self):
        d = ce_export.archive_dir(self.root) if self.root else ce_export.ARCHIVE_ROOT
        if not d.exists():
            d = ce_export.ARCHIVE_ROOT
            d.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))

    def show_saved_list(self):
        if self.root:
            SavedDialog(self).exec()

    # ---- Claude
    def update_signin(self):
        why = cc.unavailable()
        if why:
            self.signin_lbl.setText("<span style='color:#c62828'>Claude not set up</span>")
            self.signin_lbl.setToolTip(why)
            return
        state, text = cc.signin_state()
        if state in ("ok", "renews"):
            self.signin_lbl.setText(f"<span style='color:#2e7d32'>● {html.escape(text)}</span>")
        else:
            self.signin_lbl.setText(f"<span style='color:#c62828'>● {html.escape(text)}</span> "
                                    "<a href='signin'>Sign in…</a>")
        self.signin_lbl.setToolTip(text)

    def sign_in(self):
        why = cc.unavailable()
        if why:
            QMessageBox.information(self, APP, why)
            return
        SigninDialog(self).exec()
        self.update_signin()

    def upgrade_images(self):
        argv = cc.launcher_argv()
        if not argv:
            QMessageBox.information(self, APP, cc.unavailable())
            return
        if QMessageBox.question(self, APP, "Build Claude's container images now, with the newest Claude "
                                "Code? It takes a few minutes; you can keep reading code meanwhile.") \
                != QMessageBox.StandardButton.Yes:
            return
        self.status_lbl.setText("Building the container images…")
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        p.readyReadStandardOutput.connect(lambda: self.status_lbl.setText(
            (bytes(p.readAllStandardOutput()).decode("utf-8", "replace").strip().splitlines() or [""])[-1][:200]))
        p.finished.connect(lambda c, s: self.status_lbl.setText(
            "The container images are ready." if c == 0 else f"Building the images failed (code {c})."))
        self._build_proc = p
        p.start(argv[0], [*argv[1:], "--upgrade"])

    # ---- help
    def how(self):
        d = QDialog(self)
        d.setWindowTitle("How Code Explainer works")
        fit(d, 640, 560)
        lay = QVBoxLayout(d)
        b = QTextBrowser()
        b.setHtml(HOW_IT_WORKS.replace("{data}", html.escape(str(cc.DATA_DIR))))
        lay.addWidget(b)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        d.exec()

    def about(self):
        QMessageBox.about(self, f"About {APP}",
                          f"<b>{APP}</b> {VERSION}<br><br>Read an application's code on the left and "
                          "Claude's explanation of it on the right.<br><br>Claude runs in Code Explainer's own "
                          "locked-down container, claude-code-explainer-docker (read-only folder, Anthropic-only "
                          "network). It needs Docker (on Windows, Docker Desktop with WSL2).")


def main():
    if "--version" in sys.argv:
        print(f"{APP} {VERSION}")
        return 0
    if "--check" in sys.argv:              # the offline checks, on any OS (run.sh does the same)
        # In a fresh Python: this one has already loaded ce_claude and ce_export with
        # the real data and archive folders, and the checks must only ever touch
        # throwaway ones (they delete saved explanations as part of the test).
        import subprocess
        env = dict(os.environ)
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
        rest = [a for a in sys.argv[1:] if a != "--check"]
        return subprocess.call([sys.executable, str(HERE / "_code_explainer_check.py"), *rest], env=env)
    QApplication.setDesktopFileName("code-explainer")
    app = QApplication(sys.argv)
    app.setApplicationName("code-explainer")
    app.setApplicationDisplayName(APP)
    folder = next((a for a in sys.argv[1:] if not a.startswith("-")), None)
    w = MainWindow(folder)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
