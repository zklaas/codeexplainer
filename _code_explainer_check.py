#!/usr/bin/env python3
"""Code Explainer's offline checks:  code-explainer --check

Scanning (every language), prompts, the stream parser, saved explanations, line
links, and the window driven end to end with a stand-in launcher that replays a
recorded stream (no Docker, no Claude, no sign-in needed). Uses throwaway config
and data folders."""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="code-explainer-check-"))
os.environ["CODE_EXPLAINER_CONFIG"] = str(TMP / "config")
os.environ["CODE_EXPLAINER_DATA"] = str(TMP / "data")
os.environ["CODE_EXPLAINER_ARCHIVE"] = str(TMP / "archive")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ce_claude as cc   # noqa: E402
import ce_scan          # noqa: E402

# The checks delete saved explanations and write archives: refuse to run unless every
# folder they touch is a throwaway one (ce_claude or ce_export loaded earlier, with the
# real folders, would point them at real data).
for _name, _dir in (("config", cc.CONFIG_DIR), ("data", cc.DATA_DIR)):
    if not Path(_dir).resolve().is_relative_to(TMP.resolve()):
        sys.exit(f"Refusing to run the checks: the {_name} folder is {_dir}, not a throwaway one. "
                 "Run them as  code-explainer --check  or  python3 _code_explainer_check.py.")
if "ce_export" in sys.modules and not Path(sys.modules["ce_export"].ARCHIVE_ROOT).resolve().is_relative_to(TMP.resolve()):
    sys.exit("Refusing to run the checks: the archive folder is the real one.")

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  ok   {name}")
    else:
        failed += 1
        print(f"  FAIL {name}" + (f": {detail}" if detail else ""))


SAMPLES = {
    "app/main.py": '''import os

@cache
def top(a):
    def inner():
        return a
    return inner

class Shape:
    """A shape."""
    def area(self):
        return 0

    async def load(self):
        pass
''',
    "app/geo.cpp": '''#include <vector>

namespace geo {
// A circle.
class Circle {
public:
    Circle(double r) : r_(r), n_(0) {}
    double area() const override { return 3.14 * r_ * r_; }
private:
    double r_;
};
}

template <typename T>
T maxOf(T a, T b) noexcept {
    if (a > b) { return a; }
    const char* s = "}{";
    return b;
}

int geo::helper(int x) { return x; }
''',
    "app/Greeter.java": '''package demo;

/** Greets. */
public class Greeter implements Runnable {
    @Override
    public void run() {
        list.forEach(x -> {
            System.out.println("}" + x);
        });
    }

    static <T> T first(java.util.List<T> xs) throws IllegalStateException {
        return xs.get(0);
    }

    enum Mood { HAPPY, SAD }
}
''',
    "app/web/app.js": '''// adds
function add(a, b) {
  return a + b; // }
}
const mul = (a, b) => {
  const re = /[{}]/g;
  return a * b;
};
class Counter {
  inc(by = 1) { this.n += by; return `${this.n}}`; }
  static async load(url) { return fetch(url); }
}
const obj = {
  one() { return 1; },
  two: function () { return 2; },
};
''',
    "app/web/types.ts": '''export interface Point { x: number; y: number }
export function dist(a: Point, b: Point): number {
  return Math.hypot(a.x - b.x, a.y - b.y);
}
''',
    "app/page.html": '''<html><head>
<script src="lib.js"></script>
<script>
function go() {
  return 1;
}
</script>
</head></html>
''',
    "app/c/util.c": '''#include <stdio.h>
static int twice(int x) {
    return 2 * x;
}
''',
    "app/node_modules/dep/index.js": "function hidden() {}\n",
    "app/web/lib.min.js": "function minified(){}\n",
    "app/notes.txt": "not code\n",
}


def write_samples():
    root = TMP / "app"
    for rel, text in SAMPLES.items():
        p = TMP / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root


def flat(units):
    return [(v.kind, v.qual, v.start, v.end) for u in units for v in u.walk()]


def scanning(root):
    print("Scanning")
    files, cut = ce_scan.scan_folder(root)
    rels = [r for r, _ in files]
    check("finds the code files", set(rels) == {"main.py", "geo.cpp", "Greeter.java", "web/app.js",
                                               "web/types.ts", "page.html", "c/util.c"}, rels)
    check("skips node_modules and minified scripts", not any("node_modules" in r or ".min." in r for r in rels))
    check("not cut short", not cut)

    def units(rel):
        return flat(ce_scan.units_for(ce_scan.read_text(root / rel), ce_scan.language_of(rel)))
    u = units("main.py")
    check("Python: decorated function from its decorator", ("function", "top", 3, 7) in u, u)
    check("Python: nested function", ("function", "top.inner", 5, 6) in u, u)
    check("Python: class + methods", ("class", "Shape", 9, 15) in u and ("method", "Shape.area", 11, 12) in u
          and ("async method", "Shape.load", 14, 15) in u, u)
    broken = ce_scan.units_for("def ok():\n    pass\n\ndef bad(:\n    pass\n", "python")
    check("Python: a file that does not parse still lists its functions",
          [v[1] for v in flat(broken)] == ["ok", "bad"], flat(broken))
    u = units("geo.cpp")
    check("C++: namespace, class, constructor with init list, const override method",
          ("namespace", "geo", 3, 12) in u and ("class", "geo.Circle", 4, 11) in u
          and ("method", "geo.Circle.Circle", 7, 7) in u and ("method", "geo.Circle.area", 8, 8) in u, u)
    check("C++: template function, braces inside strings and if-blocks ignored", ("function", "maxOf", 14, 19) in u, u)
    check("C++: out-of-class definition", ("method", "geo::helper", 21, 21) in u, u)
    u = units("Greeter.java")
    check("Java: class from its doc comment, method with annotation, lambda not a unit",
          ("class", "Greeter", 3, 17) in u and ("method", "Greeter.run", 5, 10) in u
          and not any(q.endswith("forEach") for _, q, _, _ in u), u)
    check("Java: generic method with throws, enum", ("method", "Greeter.first", 12, 14) in u
          and ("enum", "Greeter.Mood", 16, 16) in u, u)
    u = units("web/app.js")
    check("JavaScript: function (with comment), arrow function, regex with braces",
          ("function", "add", 1, 4) in u and ("function", "mul", 5, 8) in u, u)
    check("JavaScript: class methods, template literal with braces",
          ("method", "Counter.inc", 10, 10) in u and ("method", "Counter.load", 11, 11) in u, u)
    check("JavaScript: object-literal methods", ("function", "one", 14, 14) in u and ("function", "two", 15, 15) in u, u)
    u = units("web/types.ts")
    check("TypeScript: interface and typed function", ("interface", "Point", 1, 1) in u
          and ("function", "dist", 2, 4) in u, u)
    u = units("page.html")
    check("HTML: inline script block (not src=) with its functions",
          ("script", "block 1", 3, 7) in u and ("function", "block 1.go", 4, 6) in u, u)
    u = units("c/util.c")
    check("C: static function after #include", ("function", "twice", 2, 4) in u, u)
    us = ce_scan.units_for(SAMPLES["app/geo.cpp"], "cpp")
    check("innermost unit at a line", ce_scan.innermost_at(us, 8).qual == "geo.Circle.area")
    go = flat(ce_scan.units_for("package main\n\ntype P struct {\n\tX int\n}\n\nfunc (p *P) M() (int, error) {\n\treturn 0, nil\n}\n", "go"))
    check("Go: struct and receiver method", ("struct", "P", 3, 5) in go and ("method", "P.M", 7, 9) in go, go)
    rs = flat(ce_scan.units_for("struct S<'a> { s: &'a str }\nimpl<'a> S<'a> {\n    fn new() -> Self { let c = '{'; S{s:\"\"} }\n}\n", "rust"))
    check("Rust: impl with lifetimes, char literal brace", ("impl", "S", 2, 4) in rs and ("method", "S.new", 3, 3) in rs, rs)
    kt = flat(ce_scan.units_for("class A {\n    fun f(x: Int): Int {\n        return x\n    }\n}\n", "kotlin"))
    check("Kotlin: class + fun", ("method", "A.f", 2, 4) in kt, kt)
    cs = flat(ce_scan.units_for("namespace N {\n  public class C {\n    public int F(int x) { return x; }\n  }\n}\n", "csharp"))
    check("C#: namespace, class, method", ("method", "N.C.F", 3, 3) in cs, cs)


def prompts(root):
    print("Prompts")
    text = ce_scan.read_text(root / "geo.cpp")
    us = ce_scan.units_for(text, "cpp")
    u = ce_scan.find_unit(us, "maxOf")
    t = cc.Target(root, "unit", "geo.cpp", "cpp", text, u.start, u.end, u)
    p = cc.build_prompt(t, "advanced")
    check("unit prompt names the unit, file, language and lines",
          "the function `maxOf` in `geo.cpp` (C++, 22 lines in all), lines 14-19" in p, p[:200])
    check("unit prompt carries the code with real line numbers", "14| template <typename T>" in p
          and "19| }" in p and "13|" not in p)
    check("Advanced = step by step with a review at the end", "section by section" in p and '"Review"' in p)
    check("only two styles: Beginner and Advanced", [n for _, n, _ in cc.LEVELS] == ["Beginner", "Advanced"])
    pf = cc.build_prompt(cc.Target(root, "file", "geo.cpp", "cpp", text), "advanced")
    check("file prompt numbers from 1", " 1| #include <vector>" in pf)
    pp = cc.build_prompt(cc.Target(root, "project"), "advanced")
    check("project prompt lists the files", "- web/app.js (JavaScript)" in pp and "Glob" in pp)
    big = "x = 1\n" * (cc.INLINE_MAX_LINES + 5)
    pb = cc.build_prompt(cc.Target(root, "file", "big.py", "python", big), "advanced")
    check("a very long file is read by Claude, not pasted", "too long to include" in pb and "```" not in pb)
    q = cc.build_prompt(t, "advanced", question="Why noexcept?", previous="It returns the larger.")
    check("follow-up prompt carries the question and the earlier answer",
          "Why noexcept?" in q and "<previous>" in q and "It returns the larger." in q)
    req = cc.prepare_request(t, "advanced")
    check("request folder has prompt + brief", (req / "prompt.md").is_file() and (req / "brief.md").is_file())


def stream():
    print("Stream")
    p = cc.StreamParser()
    lines = [
        {"type": "system", "subtype": "init", "model": "claude-test"},
        {"type": "stream_event", "event": {"type": "message_start"}},
        {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Let me look."}}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Let me look."},
                                                      {"type": "tool_use", "name": "Read", "input": {"file_path": "/workspace/util/io.py"}}]}},
        {"type": "user", "message": {}},
        {"type": "stream_event", "event": {"type": "message_start"}},
        {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "## What it does\n\n"}}},
        {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Adds (L2-L4)."}}},
    ]
    for o in lines:
        p.feed(json.dumps(o))
    check("text streams in; narration before a tool call is dropped", p.text == "## What it does\n\nAdds (L2-L4).", p.text)
    check("files Claude read are listed", p.files_read == ["util/io.py"], p.files_read)
    check("model noted", p.model == "claude-test")
    p.feed("not json")
    p.feed(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "## What it does\n\nAdds (L2-L4).",
                       "total_cost_usd": 0.0123, "num_turns": 2}))
    check("result ends the stream", p.done and not p.error and p.cost == 0.0123)
    e = cc.StreamParser()
    e.feed(json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in · Please run /login"}))
    check("a not-signed-in result is an error that asks for sign-in", e.error and cc.needs_signin(e.error))
    m = cc.StreamParser()
    m.feed(json.dumps({"type": "result", "subtype": "error_max_turns", "is_error": True}))
    check("running out of turns is explained", "turns" in m.error)


def heading_links():
    import ce_export
    from PyQt6.QtGui import QTextDocument, QTextFormat
    from PyQt6.QtWidgets import QApplication, QTextBrowser
    app = QApplication.instance() or QApplication([])
    doc = QTextDocument()
    doc.setMarkdown(cc.link_lines("## `name` and (L5-L9) after\n\nBody L3"))
    ce_export.even_headings(doc)
    b = doc.begin()
    it, frags = b.begin(), []
    while not it.atEnd():
        cf = it.fragment().charFormat()
        frags.append((it.fragment().text(), cf.fontWeight(), cf.intProperty(QTextFormat.Property.FontSizeAdjustment), cf.isAnchor()))
        it += 1
    w0, s0 = frags[0][1], frags[0][2]
    check("a line link or code in a heading keeps the heading's size and bold",
          all(f[1] == w0 and f[2] == s0 for f in frags) and w0 >= 600 and s0 == 2 and any(f[3] for f in frags), frags)
    it = b.next().begin()
    body = []
    while not it.atEnd():
        body.append(it.fragment().charFormat().fontWeight())
        it += 1
    check("body text is left as it was", all(x < 600 for x in body), body)
    view = QTextBrowser()                       # already on screen, as in the window
    view.resize(500, 400)
    view.show()
    app.processEvents()
    view.setMarkdown(cc.link_lines("\n\n".join(f"## Part {i} (L{i})\n\n" + "Some words. " * 40
                                                for i in range(1, 80))))
    ce_export.even_headings(view.document())
    for _ in range(50):
        app.processEvents()
    b, blank = view.document().begin(), 0
    while b.isValid():
        blank += bool(b.text().strip()) and b.layout().lineCount() == 0
        b = b.next()
    check("a long explanation on screen keeps all its text after the headings are fixed", blank == 0, blank)
    view.close()


def links():
    print("Line links")
    md = cc.link_lines("See L12-L20, L5 and L7–L9; not `L3` or `io.py:40` or HTML5.\n```\nL99\n```")
    check("L12-L20 and L5 become links", "[L12-L20](line:12-20)" in md and "[L5](line:5-5)" in md, md)
    check("en dash ranges too", "[L7–L9](line:7-9)" in md, md)
    check("not inside code spans or fences", "`L3`" in md and "\nL99\n" in md and "HTML5" in md, md)


def saved(root):
    print("Saved explanations")
    text = ce_scan.read_text(root / "web/app.js")
    us = ce_scan.units_for(text, "javascript")
    u = ce_scan.find_unit(us, "add")
    t = cc.Target(root, "unit", "web/app.js", "javascript", text, u.start, u.end, u)
    check("nothing saved yet", cc.load_saved(t, "advanced") is None)
    cc.save(t, "advanced", "Adds two numbers.", model="m")
    rec = cc.load_saved(t, "advanced")
    check("saved and found again", rec and rec["text"] == "Adds two numbers." and not cc.is_stale(t, rec))
    check("another level is separate", cc.load_saved(t, "beginner") is None)
    cc.save(t, "advanced", "Because + adds.", question="Why?")
    rec = cc.load_saved(t, "advanced")
    check("follow-ups kept with it", rec["followups"][0]["q"] == "Why?" and "### Q: Why?" in cc.full_markdown(rec))
    t2 = cc.Target(root, "unit", "web/app.js", "javascript", text.replace("a + b", "a - b"), u.start, u.end, u)
    check("changed code is noticed", cc.is_stale(t2, cc.load_saved(t2, "advanced")))
    check("listed for the folder", len(cc.saved_for_root(root)) == 1)
    check("not written into the application's folder", not any(p.suffix == ".json" for p in root.rglob("*")))
    cc.save(t, "advanced", "Adds again.")
    check("a fresh explanation replaces the old one and its follow-ups",
          cc.load_saved(t, "advanced")["followups"] == [])


FAKE = r'''#!/usr/bin/env python3
import json, sys, time
args = sys.argv[1:]
prompt = open(args[args.index("--prompt-file") + 1]).read()
open(__file__ + ".args", "w").write(json.dumps(args))
print("claude-code-explainer-docker: model claude-test (test)", file=sys.stderr, flush=True)
def out(o):
    print(json.dumps(o), flush=True)
    time.sleep(0.05)
out({"type": "system", "subtype": "init", "model": "claude-test"})
out({"type": "stream_event", "event": {"type": "message_start"}})
answer = "## Answer\n\nIt adds a and b (L2-L3)." if "Now answer this question" in prompt else "## What it does\n\nAdds a and b on L2-L3."
for w in answer.split(" "):
    out({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": w + " "}}})
out({"type": "result", "subtype": "success", "is_error": False, "result": answer, "total_cost_usd": 0.001, "num_turns": 1})
'''


def export_checks(root):
    print("Documents")
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    import ce_export
    md = ("# Title\n\nSome **bold**, *italic* and `code` — café 😀 {braces} \\back.\n\n"
          "```python\nx = {1: 2}\n```\n\n- one\n- two\n\n1. first\n2. second\n\n"
          "| A | B |\n|---|---|\n| 1 | 2 |\n\n---\n\n[link](https://example.org)\n")
    rtf = ce_export.to_rtf(ce_export._document(md))
    check("RTF: a valid header and balanced braces", rtf.startswith("{\\rtf1") and _balanced(rtf), rtf[:80])
    check("RTF: heading, bold, italic", "\\b\\fs40 Title" in rtf and "{\\b bold}" in rtf and "{\\i italic}" in rtf, rtf)
    check("RTF: inline and block code in Courier", "{\\f1\\fs20 code}" in rtf and "x = \\{1: 2\\}" in rtf, rtf)
    check("RTF: non-ASCII as \\u escapes (incl. surrogate pairs)", "caf\\u233?" in rtf and "\\u-10179?\\u-8704?" in rtf, rtf)
    check("RTF: lists, table and link", "\\bullet" in rtf and "1.\\tab" in rtf and "\\cell" in rtf
          and "HYPERLINK" in rtf, rtf)
    check("RTF is plain ASCII", all(ord(ch) < 128 for ch in rtf))
    a = ce_export.archive_dir(root)
    other = TMP / "elsewhere" / root.name
    other.mkdir(parents=True)
    a.mkdir(parents=True, exist_ok=True)
    (a / ".application").write_text(str(root.resolve()))
    check("another application with the same folder name gets its own archive",
          ce_export.archive_dir(other).name == root.name + "-2" and ce_export.archive_dir(root) == a)


def _balanced(s):
    depth = 0
    i = 0
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        depth += {"{": 1, "}": -1}.get(s[i], 0)
        if depth < 0:
            return False
        i += 1
    return depth == 0


def window(root):
    print("Window (with a stand-in launcher)")
    import shutil
    shutil.rmtree(cc.SAVED, ignore_errors=True)       # start without the saved() section's answers
    from PyQt6.QtCore import QUrl
    from PyQt6.QtWidgets import QApplication
    fake_dir = TMP / "bin"
    fake_dir.mkdir()
    fake = fake_dir / cc.LAUNCHER
    fake.write_text(FAKE, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    os.environ["PATH"] = f"{fake_dir}{os.pathsep}{os.environ.get('PATH', '')}"
    cc.launcher = lambda: str(fake)              # (on Windows/macOS it runs with this Python)
    cc.SUPPORTED = True
    creds = TMP / "creds.json"
    creds.write_text(json.dumps({"claudeAiOauth": {"expiresAt": (time.time() + 3600) * 1000}}))
    cc.CREDS = creds
    cc.images_built = lambda: True
    import code_explainer as ce
    app = QApplication.instance() or QApplication([])
    w = ce.MainWindow(str(root))
    w.show()
    app.processEvents()
    check("opens the folder at its entry point", w.cur_rel == "main.py", w.cur_rel)
    check("files list has the files", w._find_item("web/app.js") is not None)
    it = w._find_item("web/app.js")
    w.tree.expandItem(it)
    app.processEvents()
    names = [it.child(i).data(0, ce.ROLE_UNIT) for i in range(it.childCount())]
    check("a file opens to its functions and classes", "add" in names and "Counter" in names, names)
    add_item = it.child(names.index("add"))
    w._tree_clicked(add_item)
    app.processEvents()
    check("clicking a function opens the file and marks its lines", w.cur_rel == "web/app.js" and w.code.mark == (1, 4),
          (w.cur_rel, w.code.mark))
    check("Explain button names the function", w.explain_btn.text() == "Explain function add", w.explain_btn.text())
    w.explain_auto()

    def wait(cond, secs=20):
        end = time.time() + secs
        while time.time() < end and not cond():
            app.processEvents()
            time.sleep(0.02)
        return cond()
    check("the explanation streams in and finishes", wait(lambda: w.proc is None and "Adds a and b" in w.shown_md),
          w.shown_md + " | " + w.status_lbl.text())
    args = json.loads(Path(str(fake) + ".args").read_text())
    check("launcher called with --explain on the folder, prompt and brief",
          args[0] == "--explain" and args[1] == str(root.resolve()) and "--prompt-file" in args and "--brief-file" in args, args)
    check("status shows the model and cost", "claude-test" in w.status_lbl.text() and "$0.001" in w.status_lbl.text(),
          w.status_lbl.text())
    check("line references became links", "line:2-3" in w.view.toHtml())
    w.code.clear_mark()
    w._link(QUrl("line:2-3"))
    check("clicking a line link marks those lines", w.code.mark == (2, 3), w.code.mark)
    os.remove(str(fake) + ".args")
    w.explain_auto()
    app.processEvents()
    check("explaining it again shows the saved one without calling Claude",
          w.proc is None and not Path(str(fake) + ".args").exists() and "saved" in w.exp_lbl.text())
    w.ask.setText("What types work?")
    w.ask_question()
    check("a follow-up question is answered under the explanation",
          wait(lambda: w.proc is None and "### Q: What types work?" in w.shown_md and "It adds a and b" in w.shown_md),
          w.shown_md)
    rec = cc.load_saved(w.target, "advanced")
    check("the follow-up is saved", rec and len(rec.get("followups", [])) == 1)
    w.level_box.setCurrentIndex(cc.LEVEL_KEYS.index("beginner"))
    app.processEvents()
    check("another level shows a blank pane that says so",
          w.shown_md == "" and "Not explained yet this way" in w.exp_lbl.text(), w.exp_lbl.text())
    w.level_box.setCurrentIndex(cc.LEVEL_KEYS.index("advanced"))
    app.processEvents()
    # an explanation in a style no longer offered
    import json as _json
    ut = cc.Target(root, "file", "web/types.ts", "typescript", SAMPLES["app/web/types.ts"])
    p = cc._saved_path(root, ut.key, "overview")
    p.write_text(_json.dumps({"root": str(root.resolve()), "key": ut.key, "level": "overview", "title": ut.title(),
                              "rel": "web/types.ts", "text": "Old overview.", "when": time.time(), "followups": []}))
    w.open_file("web/types.ts")
    app.processEvents()
    check("a piece explained only in an older style is blank, with a pointer to it",
          w.shown_md == "" and "older style: Overview" in w.exp_lbl.text(), w.exp_lbl.text())
    rec_old = next(r for r in cc.saved_for_root(root) if r["level"] == "overview")
    w.show_saved_record(rec_old)
    check("it opens from Saved explanations, labelled as an older style, without changing the style chosen",
          "Old overview." in w.shown_md and "Overview (older style)" in w.exp_lbl.text() and w.level == "advanced",
          (w.exp_lbl.text(), w.level))
    cc.delete_saved(p)
    # the archive
    import ce_export
    arc = ce_export.archive_path(root, "web/app.js", "rtf")
    check("the file's archive was written as RTF", arc.is_file() and arc.read_text().startswith("{\\rtf1"),
          str(arc))
    body = arc.read_text() if arc.is_file() else ""
    check("the archive holds the explanation, the follow-up and the code",
          "Adds a and b" in body and "What types work?" in body and "function add(a, b)" in body)
    check("the archive is not in the application's folder", root not in arc.parents)
    # the pane follows the code
    w.open_file("c/util.c")
    app.processEvents()
    check("opening a file not yet explained shows a blank pane",
          w.shown_md == "" and "Not explained yet" in w.exp_lbl.text(), (w.shown_md, w.exp_lbl.text()))
    w.open_file("web/app.js")
    app.processEvents()
    check("a file not explained as a whole is blank too", w.shown_md == "")
    c = w.code.textCursor()
    c.setPosition(w.code.document().findBlockByNumber(1).position())
    w.code.setTextCursor(c)
    wait(lambda: "Adds a and b" in w.shown_md, 3)
    check("moving the cursor into an explained function shows its explanation", "Adds a and b" in w.shown_md)
    c.setPosition(w.code.document().findBlockByNumber(2).position())
    w.code.setTextCursor(c)
    for _ in range(30):
        app.processEvents(); time.sleep(0.02)
    check("moving within it keeps it", "Adds a and b" in w.shown_md)
    c.setPosition(w.code.document().findBlockByNumber(5).position())
    w.code.setTextCursor(c)
    wait(lambda: w.shown_md == "", 3)
    check("moving into a function not yet explained blanks the pane", w.shown_md == "" and w.target.unit.name == "mul",
          (w.shown_md[:40], w.target.key))
    # saving the explanation as a document
    w._tree_clicked(add_item)
    app.processEvents()
    from PyQt6.QtWidgets import QFileDialog
    out = TMP / "saved-explanation.rtf"
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out), "Rich Text (*.rtf)"))
    w.save_document()
    txt = out.read_text() if out.is_file() else ""
    check("Save the explanation as… writes RTF with the code and the explanation",
          txt.startswith("{\\rtf1") and "function add(a, b)" in txt and "Adds a and b" in txt, txt[:200])
    out2 = TMP / "saved-explanation.odt"
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out2), "OpenDocument text (*.odt)"))
    w.save_document()
    import zipfile
    check("…or OpenDocument", out2.is_file() and "content.xml" in zipfile.ZipFile(out2).namelist())
    # a selection
    w.open_file("geo.cpp")
    from PyQt6.QtGui import QTextCursor
    c = w.code.textCursor()
    c.setPosition(w.code.document().findBlockByNumber(14).position())
    c.setPosition(w.code.document().findBlockByNumber(16).position(), QTextCursor.MoveMode.KeepAnchor)
    w.code.setTextCursor(c)
    app.processEvents()
    t = w.auto_target()
    check("a selection is explained as those lines", t.scope == "lines" and (t.start, t.end) == (15, 16), (t.scope, t.start, t.end))
    w.explain_project()
    check("whole application explained", wait(lambda: w.proc is None and w.target.scope == "project" and "Adds" in w.shown_md))
    d = ce.SavedDialog(w)
    check("saved list shows both (the function and the application)", d.list.count() == 2, d.list.count())
    import ce_export
    check("the whole-application explanation is archived too",
          (ce_export.archive_dir(root) / "_the-whole-application.rtf").is_file())
    check("an archive holding only the whole-application explanation is still marked as this application's",
          (ce_export.archive_dir(root) / ".application").is_file())
    from PyQt6.QtWidgets import QMessageBox
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    for i in range(d.list.count()):
        d.list.item(i).setSelected(True)
    d.delete()
    check("deleting explanations removes their archive documents",
          not ce_export.archive_path(root, "web/app.js", "rtf").exists()
          and not (ce_export.archive_dir(root) / "_the-whole-application.rtf").exists())
    d.close()
    # not signed in
    creds.unlink()
    w.explain(cc.Target(root, "file", "c/util.c", "c", SAMPLES["app/c/util.c"]))
    check("without a sign-in, it asks for one instead of starting", w.proc is None and "Sign in" in w.shown_md)
    w.close()


def platforms():
    """Windows and macOS: the app and the launcher must agree on where the launcher
    keeps its sign-in and where it is installed, or the app cannot find either."""
    print("Platforms")
    import importlib.machinery
    import importlib.util
    lpath = cc.HERE / cc.LAUNCHER / cc.LAUNCHER
    loader = importlib.machinery.SourceFileLoader("ce_launcher_under_test", str(lpath))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    L = importlib.util.module_from_spec(spec)
    loader.exec_module(L)
    saved = (cc.WINDOWS, cc.MACOS, L.WINDOWS, L.MACOS)
    env = dict(os.environ)
    os.environ.update(APPDATA=str(TMP / "Roaming"), LOCALAPPDATA=str(TMP / "Local"))
    try:
        for name, win, mac in (("Linux", False, False), ("Windows", True, False), ("macOS", False, True)):
            cc.WINDOWS, cc.MACOS, L.WINDOWS, L.MACOS = win, mac, win, mac
            check(f"{name}: app and launcher agree on the launcher's config and data folders",
                  cc._launcher_folders() == L._folders()[:2], (cc._launcher_folders(), L._folders()))
            check(f"{name}: app looks for the launcher where --install puts it",
                  cc.bin_dir() == L.bin_dir(), (cc.bin_dir(), L.bin_dir()))
        cc.WINDOWS, cc.MACOS = False, True
        real = cc.launcher
        cc.launcher = lambda: "/x/claude-code-explainer-docker"
        check("macOS: the launcher runs with this Python (a Finder app may find no python3)",
              cc.launcher_argv() == [sys.executable, "/x/claude-code-explainer-docker"], cc.launcher_argv())
        cc.WINDOWS, cc.MACOS = False, False
        check("Linux: the launcher runs by itself", cc.launcher_argv() == ["/x/claude-code-explainer-docker"])
        cc.launcher = real
        L.WINDOWS, L.MACOS = False, True
        for bad in ("/Users", "/Volumes/Backup", str(Path.home()), "/"):
            check(f"macOS: {bad} refused as a launch folder", L.refused_workspace(Path(bad)) is not None)
        check("macOS: an application folder is accepted",
              L.refused_workspace(TMP / "an-app") is None, L.refused_workspace(TMP / "an-app"))
    finally:
        cc.WINDOWS, cc.MACOS, L.WINDOWS, L.MACOS = saved
        os.environ.clear()
        os.environ.update(env)
    # --install, into a throwaway home; a Windows checkout's CRLF must not reach the containers
    import shutil
    import subprocess
    src = TMP / "launcher-src"
    shutil.copytree(cc.HERE / cc.LAUNCHER, src)
    (src / "proxy" / "squid.conf").write_bytes((src / "proxy" / "squid.conf").read_bytes().replace(b"\n", b"\r\n"))
    home = TMP / "home"
    home.mkdir()
    r = subprocess.run([sys.executable, str(src / cc.LAUNCHER), "--install"], capture_output=True, text=True,
                       env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)), timeout=60)
    conf = home / ".config" / cc.LAUNCHER
    check("--install installs the launcher and its build files", r.returncode == 0
          and (home / ".local" / "bin" / cc.LAUNCHER).is_file() and (conf / "Dockerfile").is_file()
          and (conf / "policy" / "managed-settings.json").is_file(), r.stdout + r.stderr)
    check("--install gives the containers Linux line endings",
          b"\r" not in (conf / "proxy" / "squid.conf").read_bytes())
    check("--install sets the default launch folder",
          (conf / "default-workspace").read_text().strip() == str(home / "Documents" / "CodeExplainer"))


def main():
    root = write_samples()
    scanning(root)
    prompts(root)
    stream()
    links()
    saved(root)
    export_checks(root)
    heading_links()
    platforms()
    window(root)
    print(f"\n{passed} passed, {failed} failed")
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
