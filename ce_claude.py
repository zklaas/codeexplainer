"""Code Explainer's side of claude-code-explainer-docker: prompts, the stream, saved answers.

An explanation is one headless run of the launcher:

    claude-code-explainer-docker --explain APP_FOLDER --prompt-file P --brief-file B [--model M]

The application's folder is mounted read-only; Claude may read, list and search it
for context but cannot run, change or fetch anything, and the network reaches
Anthropic only. Claude Code's stream-json comes back on stdout, one object a line;
StreamParser turns it into text for the right-hand pane.

Explanations are saved under DATA_DIR/explanations (~/.local/share/code-explainer on
Linux, %APPDATA%\\CodeExplainer on Windows, ~/Library/Application Support/CodeExplainer
on macOS; never in the application's folder), keyed by folder + file + what was explained + level,
with a hash of the code so a changed file is noticed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

import ce_scan

LAUNCHER = "claude-code-explainer-docker"
HERE = Path(__file__).resolve().parent
HOME = Path.home()
WINDOWS = os.name == "nt"
MACOS = sys.platform == "darwin"
# Claude runs in Docker: Docker Engine on Linux, Docker Desktop on Windows (with
# WSL2) and macOS.
SUPPORTED = WINDOWS or MACOS or sys.platform.startswith("linux")


def _launcher_folders():
    """(config, data) of claude-code-explainer-docker: the same places the launcher
    itself uses (see its _folders())."""
    if WINDOWS:
        roaming = Path(os.environ.get("APPDATA") or HOME / "AppData" / "Roaming")
        local = Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local")
        return roaming / LAUNCHER, local / LAUNCHER
    if MACOS:
        support = HOME / "Library" / "Application Support" / LAUNCHER
        return support / "Config", support / "Data"
    return HOME / ".config" / LAUNCHER, HOME / ".local" / "share" / LAUNCHER


LAUNCHER_CONF, LAUNCHER_DATA = _launcher_folders()
CREDS = LAUNCHER_DATA / "credentials.json"


def _app_folders():
    """(config, data) of Code Explainer itself. CODE_EXPLAINER_CONFIG / _DATA win
    (the checks use throwaway folders)."""
    if WINDOWS:
        base = Path(os.environ.get("APPDATA") or HOME / "AppData" / "Roaming") / "CodeExplainer"
        config = data = base
    elif MACOS:
        config = data = HOME / "Library" / "Application Support" / "CodeExplainer"
    else:
        config = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "code-explainer"
        data = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local" / "share") / "code-explainer"
    return (Path(os.environ.get("CODE_EXPLAINER_CONFIG") or config),
            Path(os.environ.get("CODE_EXPLAINER_DATA") or data))


CONFIG_DIR, DATA_DIR = _app_folders()
SETTINGS = CONFIG_DIR / "settings.json"
SAVED = DATA_DIR / "explanations"
REQUESTS = DATA_DIR / "requests"
SIGNIN_DIR = DATA_DIR / "signin"


def bin_dir() -> Path:
    """Where the launcher is installed (as the launcher's own --install puts it)."""
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local") / "Programs" / "CodeExplainer" / "bin"
    return HOME / ".local" / "bin"


def _extend_path():
    """Add the folders that hold `docker` and the launcher to PATH, for this process
    and everything it starts. An app opened from the macOS Finder gets only
    /usr/bin:/bin:/usr/sbin:/sbin, without Docker Desktop's /usr/local/bin."""
    if WINDOWS:
        extra = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker" / "resources" / "bin"]
    elif MACOS:
        extra = [Path("/usr/local/bin"), Path("/opt/homebrew/bin"), HOME / ".docker" / "bin",
                 Path("/Applications/Docker.app/Contents/Resources/bin")]
    else:
        extra = []
    have = os.environ.get("PATH", "").split(os.pathsep)
    add = [str(p) for p in [bin_dir(), *extra] if p.is_dir() and str(p) not in have]
    if add:
        os.environ["PATH"] = os.pathsep.join(add + [h for h in have if h])


_extend_path()

LEVELS = [
    ("beginner", "Beginner",
     "Explain it for someone still learning to program: what it does in plain words first, then "
     "how, explaining each language feature or library call it relies on the first time it appears."),
    ("advanced", "Advanced",
     "Explain it for an experienced programmer. Walk through the code in order, section by section, "
     "saying what each part does and why, with each section's line numbers; don't explain language "
     "basics. Then end with a section headed \"Review\": likely bugs, edge cases it misses, unclear "
     "parts, and how it could be made simpler or safer. Point at lines; describe changes in words or "
     "very short snippets, not a rewrite. If there is nothing worth raising, say so in one line."),
]
# Styles offered before 2026-12-04: their saved explanations are still shown (in Saved
# explanations and the archive), but they can no longer be chosen.
OLD_LEVELS = {"overview": "Overview (older style)", "steps": "Step by step (older style)",
              "review": "With a review (older style)"}
LEVEL_KEYS = [k for k, _, _ in LEVELS]
DEFAULT_LEVEL = "advanced"


def level_name(level):
    return {k: n for k, n, _ in LEVELS}.get(level) or OLD_LEVELS.get(level, level or "")

MODELS = [
    ("", "The launcher's default model"),
    ("sonnet", "Sonnet (newest): fast, good for most code"),
    ("opus", "Opus (newest): most thorough"),
    ("haiku", "Haiku (newest): fastest, lightest"),
]

INLINE_MAX_LINES = 1500          # longer pieces are read by Claude from the file itself
INLINE_MAX_CHARS = 120_000


# ---- settings -------------------------------------------------------------------------------
def load_settings() -> dict:
    try:
        d = json.loads(SETTINGS.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(d: dict):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2), encoding="utf-8")
    os.replace(tmp, SETTINGS)


# ---- the launcher and its sign-in -----------------------------------------------------------
def launcher():
    """The installed launcher script, or None."""
    if not SUPPORTED:
        return None
    q = bin_dir() / LAUNCHER
    if WINDOWS or MACOS:
        return str(q) if q.is_file() else None
    p = shutil.which(LAUNCHER)
    if p:
        return p
    return str(q) if q.exists() else None


def launcher_argv():
    """How to start the launcher, or None. On Windows and macOS it runs with this
    Python: Windows can't run a script by its #! line, and an app opened from the
    Finder may find no python3 (or only Apple's stub, which asks to install tools)."""
    exe = launcher()
    if not exe:
        return None
    return [sys.executable, exe] if WINDOWS or MACOS else [exe]


def install_hint():
    if WINDOWS:
        return f"powershell -ExecutionPolicy Bypass -File \"{HERE / 'install.ps1'}\""
    if MACOS:
        return f"bash \"{HERE / 'install-macos.sh'}\""
    return f"bash {HERE / LAUNCHER / 'install.sh'}"


def docker_hint():
    """What to install for Docker, or '' when the docker command is there."""
    if shutil.which("docker"):
        return ""
    if WINDOWS:
        return ("Docker Desktop is not installed. Explanations need it: "
                "https://docs.docker.com/desktop/setup/install/windows-install/ "
                "(it needs WSL2, which its installer sets up).")
    if MACOS:
        return ("Docker Desktop is not installed. Explanations need it: "
                "https://docs.docker.com/desktop/setup/install/mac-install/")
    return ("Docker is not installed. Explanations need it: "
            "sudo apt install -y docker.io && sudo usermod -aG docker $USER (then log in again).")


def unavailable():
    """Why explanations can't run here, or None."""
    if not SUPPORTED:
        return ("Explanations need Linux, Windows or macOS with Docker: Claude runs inside a "
                "locked-down Docker container (claude-code-explainer-docker). Reading code and "
                "saved explanations works here.")
    if not launcher():
        return f"{LAUNCHER} is not installed. Run:\n\n{install_hint()}"
    return docker_hint() or None


def signin_expiry():
    try:
        o = json.loads(CREDS.read_text(encoding="utf-8")).get("claudeAiOauth", {})
        return o.get("expiresAt", 0) / 1000
    except (OSError, ValueError):
        return 0.0


def signin_state():
    """('ok'|'renews'|'expired'|'none', text)."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "ok", "Using ANTHROPIC_API_KEY"
    try:
        o = json.loads(CREDS.read_text(encoding="utf-8")).get("claudeAiOauth", {})
    except (OSError, ValueError):
        return "none", "Not signed in to Claude yet"
    exp, now = o.get("expiresAt", 0) / 1000, time.time()
    if not exp or exp > now:
        return "ok", "Signed in to Claude"
    if o.get("refreshToken") and now - exp < 14 * 86400:
        return "renews", "Signed in to Claude (renews itself when used)"
    return "expired", ("Claude sign-in not used since " + time.strftime("%Y-%m-%d", time.localtime(exp))
                       + "; it may need signing in again")


def images_built():
    exe = shutil.which("docker")
    if not exe:
        return False
    import subprocess
    try:
        r = subprocess.run([exe, "image", "inspect", f"{LAUNCHER}:latest"], capture_output=True, timeout=10)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# ---- what is being explained ----------------------------------------------------------------
class Target:
    """A piece of code to explain.

    scope: 'project' (the whole application), 'file', 'unit' (a class/function, by
    qualified name) or 'lines' (a selection)."""

    def __init__(self, root, scope, rel="", lang="", text="", start=0, end=0, unit=None):
        self.root = str(Path(root).resolve())
        self.scope = scope
        self.rel = rel
        self.lang = lang
        self.text = text            # the whole file's text (not for 'project')
        self.start, self.end = start, end
        self.unit = unit            # ce_scan.Unit for scope 'unit'

    @property
    def key(self) -> str:
        if self.scope == "project":
            return "project"
        if self.scope == "file":
            return f"file:{self.rel}"
        if self.scope == "unit":
            return f"unit:{self.rel}:{self.unit.qual}"
        return f"lines:{self.rel}:{self.start}-{self.end}"

    def code(self) -> str:
        if self.scope == "project":
            return ""
        lines = self.text.split("\n")
        if self.scope == "file":
            return self.text
        return "\n".join(lines[self.start - 1:self.end])

    def code_hash(self) -> str:
        return hashlib.sha256(self.code().encode("utf-8", "replace")).hexdigest()[:16]

    def title(self) -> str:
        if self.scope == "project":
            return f"The application in {Path(self.root).name}"
        if self.scope == "file":
            return self.rel
        if self.scope == "unit":
            return f"{self.unit.kind} {self.unit.qual} — {self.rel}, lines {self.start}–{self.end}"
        return f"{self.rel}, lines {self.start}–{self.end}"


def numbered(text: str, first: int) -> str:
    lines = text.split("\n")
    w = len(str(first + len(lines) - 1))
    return "\n".join(f"{str(first + i).rjust(w)}| {l}" for i, l in enumerate(lines))


BRIEF = """# You are explaining code for Code Explainer

Code Explainer shows an application's code on the left and your explanation on the right. Your
whole reply is shown there as the explanation, rendered as Markdown, as soon as you write it.

- The application's folder is /workspace (read-only). Paths in the request are relative to it.
- Write the explanation itself: no preamble ("Sure", "Let me look"), no narration of what you are
  reading, no closing offers. Nobody can answer a question here.
- Refer to lines of the file being explained as L12 or L12-L20 (the real line numbers, which the
  code you are given carries in its margin). Code Explainer turns these into links that jump to the
  lines. For a line in another file, write it in backticks as path:line, e.g. `utils/io.py:40`.
- Use headings and short paragraphs or lists. Quote code only in short snippets.
- When the code uses something defined elsewhere in the application (a module it imports, a
  function it calls, a class it extends, a config it loads), look it up rather than inferring it
  from how it is used: find the definition with Grep or Glob, then Read the part you need. Don't
  write that you did not open a file, or that something "appears to" do X, when you could have
  checked; check. Standard-library and third-party code you may describe from what you know.
- Look up what the explanation needs, not the whole project: read the relevant parts, not every
  file from top to bottom. "Compact" in the instructions below is about how you write, not about
  how much you check.
- If something cannot be known from the code (what an external service returns, say), say so
  rather than guessing.
- Write in English unless the request asks otherwise.
"""


def level_text(level):
    for k, _, t in LEVELS:
        if k == level:
            return t
    return LEVELS[0][2]


def build_prompt(t: Target, level: str, question: str = "", previous: str = "") -> str:
    lang = ce_scan.script_language(t.lang) if t.lang else ""
    if t.scope == "project":
        parts = [
            "Explain this application as a whole.",
            "",
            "Start by listing its files (Glob) and reading what tells you most: a README, the entry "
            "point(s), and the main modules. Then explain: what the application is for, how it is "
            "organised (which file does what, and how they connect), how it runs from start to "
            "finish, the main data it works with, and where a newcomer should start reading. "
            "Give file paths (and line numbers where useful) so the reader can follow along.",
        ]
        files, _ = ce_scan.scan_folder(t.root, max_files=400)
        if files:
            parts += ["", "Code files Code Explainer found (up to 400):", ""]
            parts += [f"- {rel} ({ce_scan.LANG_NAMES.get(lg, lg)})" for rel, lg in files]
    else:
        n_lines = t.text.count("\n") + 1
        what = {"file": "the whole file", "unit": f"the {t.unit.kind} `{t.unit.qual}`" if t.unit else "",
                "lines": "a selection"}[t.scope]
        parts = [f"Explain {what} in `{t.rel}` ({lang}, {n_lines} lines in all)"
                 + ("" if t.scope == "file" else f", lines {t.start}-{t.end}") + "."]
        if t.lang == "html":
            parts.append("The file is an HTML page; explain its script (and the markup only as far as "
                         "the script uses it).")
        code = t.code()
        first = 1 if t.scope == "file" else t.start
        if code.count("\n") + 1 <= INLINE_MAX_LINES and len(code) <= INLINE_MAX_CHARS:
            parts += ["", "The code, with its line numbers in the margin:", "",
                      f"```{ce_scan.FENCE.get(t.lang, '')}", numbered(code, first), "```"]
        else:
            parts += ["", f"The code is too long to include here: read `/workspace/{t.rel}` "
                      + ("" if t.scope == "file" else f"lines {t.start}-{t.end} ") + "yourself, in parts."]
    parts += ["", "## How to explain it", "", level_text(level)]
    if question:
        parts += ["", "## The reader's question", ""]
        if previous:
            parts += ["You already explained this code. Your explanation was:", "", "<previous>",
                      previous.strip(), "</previous>", ""]
        parts += [f"Now answer this question about it: {question.strip()}",
                  "", "Answer the question itself; don't repeat the earlier explanation."]
    return "\n".join(parts) + "\n"


def prepare_request(t: Target, level: str, question="", previous="") -> Path:
    REQUESTS.mkdir(parents=True, exist_ok=True)
    os.chmod(REQUESTS, 0o700)
    d = REQUESTS / (time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}-{int(time.time() * 1000) % 1000:03d}")
    d.mkdir()
    (d / "prompt.md").write_text(build_prompt(t, level, question, previous), encoding="utf-8")
    (d / "brief.md").write_text(BRIEF, encoding="utf-8")
    # keep only the 20 newest request folders
    old = sorted(REQUESTS.iterdir())[:-20]
    for o in old:
        shutil.rmtree(o, ignore_errors=True)
    return d


def argv_for(t: Target, req: Path, model: str = "") -> list[str]:
    start = launcher_argv()
    if not start:
        raise FileNotFoundError(unavailable())
    argv = [*start, "--explain", t.root, "--prompt-file", str(req / "prompt.md"),
            "--brief-file", str(req / "brief.md")]
    if model:
        argv += ["--model", model]
    return argv


# ---- the stream -----------------------------------------------------------------------------
class StreamParser:
    """Feed it stdout lines of Claude Code's stream-json; read .text, .status, .done."""

    def __init__(self):
        self.text = ""              # what the pane shows
        self._msg = ""              # the current assistant message's text
        self.status = "Starting…"
        self.done = False
        self.error = ""
        self.cost = None
        self.turns = 0
        self.model = ""
        self.files_read = []
        self.searches = 0

    def feed(self, line: str) -> bool:
        """True if what the pane shows (text or status) changed."""
        line = line.strip()
        if not line.startswith("{"):
            return False
        try:
            o = json.loads(line)
        except ValueError:
            return False
        typ = o.get("type")
        if typ == "system" and o.get("subtype") == "init":
            self.model = o.get("model", "")
            self.status = "Claude is reading the code…"
            return True
        if typ == "stream_event":
            ev = o.get("event", {})
            et = ev.get("type")
            if et == "message_start":
                self._msg = ""
                return False
            if et == "content_block_delta" and ev.get("delta", {}).get("type") == "text_delta":
                self._msg += ev["delta"].get("text", "")
                self.text = self._join()
                self.status = "Writing…"
                return True
            return False
        if typ == "assistant":
            content = o.get("message", {}).get("content", []) or []
            full = "".join(c.get("text", "") for c in content if c.get("type") == "text")
            tools = [c for c in content if c.get("type") == "tool_use"]
            if full and len(full) >= len(self._msg):
                self._msg = full
            if tools:
                # interim words before a tool call are not part of the explanation
                self._msg = ""
                for c in tools:
                    inp = c.get("input", {}) or {}
                    target = inp.get("file_path") or inp.get("pattern") or inp.get("path") or ""
                    target = str(target).replace("/workspace/", "", 1)
                    if c.get("name") == "Read" and target and target not in self.files_read:
                        self.files_read.append(target)
                    if c.get("name") in ("Grep", "Glob"):
                        self.searches += 1
                    self.status = {"Read": "Reading", "Glob": "Listing files", "Grep": "Searching for"}.get(
                        c.get("name"), c.get("name", "Working")) + (f" {target}" if target else "") + "…"
            self.text = self._join()
            return True
        if typ == "result":
            self.done = True
            self.turns = o.get("num_turns", 0)
            self.cost = o.get("total_cost_usd")
            res = o.get("result") or ""
            if o.get("is_error") or o.get("subtype", "success") != "success":
                self.error = res or o.get("subtype", "error")
                if o.get("subtype") == "error_max_turns":
                    self.error = ("Claude used up its turns (it reads files one turn at a time) before "
                                  "finishing. Try a smaller piece of code.")
            elif res.strip():
                self.text = res.strip()
            self.status = "Done" if not self.error else "Failed"
            return True
        return False

    def _join(self):
        return self._msg.strip()


def needs_signin(text: str) -> bool:
    return bool(re.search(r"(?i)not logged in|please run /login|invalid api key|oauth token has expired|"
                          r"authentication_error|login expired|credit balance", text or ""))


# ---- saved explanations ---------------------------------------------------------------------
def _saved_path(root, key, level) -> Path:
    h = hashlib.sha256(f"{Path(root).resolve()}\n{key}\n{level}".encode()).hexdigest()[:24]
    return SAVED / f"{h}.json"


def save(t: Target, level, text, question="", model="", cost=None, files_read=()):
    SAVED.mkdir(parents=True, exist_ok=True)
    p = _saved_path(t.root, t.key, level)
    rec = load_saved(t, level) or {"root": t.root, "key": t.key, "level": level, "title": t.title(),
                                   "rel": t.rel, "followups": []}
    if question:
        rec.setdefault("followups", []).append({"q": question, "a": text, "when": time.time()})
    else:
        rec.update(text=text, code_hash=t.code_hash(), when=time.time(), model=model,
                   cost=cost, files_read=list(files_read), title=t.title(), followups=[])
        if t.scope in ("unit", "lines"):
            rec["lines"] = [t.start, t.end]
            rec["code"] = t.code()            # as it was when explained (for the archive)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    os.replace(tmp, p)
    return rec


def load_saved(t: Target, level) -> dict | None:
    try:
        rec = json.loads(_saved_path(t.root, t.key, level).read_text(encoding="utf-8"))
        return rec if isinstance(rec, dict) and rec.get("text") else None
    except (OSError, ValueError):
        return None


def is_stale(t: Target, rec) -> bool:
    return t.scope != "project" and rec.get("code_hash") != t.code_hash()


def saved_for_root(root) -> list[dict]:
    root = str(Path(root).resolve())
    out = []
    if SAVED.is_dir():
        for p in SAVED.glob("*.json"):
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(rec, dict) and rec.get("root") == root and rec.get("text"):
                rec["_path"] = str(p)
                out.append(rec)
    out.sort(key=lambda r: -r.get("when", 0))
    return out


def delete_saved(path):
    try:
        Path(path).unlink()
    except OSError:
        pass


def full_markdown(rec) -> str:
    """The saved explanation and its follow-up answers, as one Markdown text."""
    parts = [rec.get("text", "")]
    for f in rec.get("followups", []) or []:
        parts += ["", "---", "", f"### Q: {f.get('q', '')}", "", f.get("a", "")]
    return "\n".join(parts)


_LINE_REF = re.compile(r"(?<![\w/`.])L(\d{1,6})(?:\s*[-–—]\s*L?(\d{1,6}))?(?![\w])")


def link_lines(md: str) -> str:
    """Turn L12 / L12-L20 into Markdown links Code Explainer can follow (line:12-20).
    Fenced code blocks are left alone."""
    out = []
    fence = False
    for line in md.split("\n"):
        if line.lstrip().startswith("```"):
            fence = not fence
            out.append(line)
            continue
        if fence:
            out.append(line)
            continue
        # not inside inline code spans
        bits = re.split(r"(`[^`]*`)", line)
        for i in range(0, len(bits), 2):
            bits[i] = _LINE_REF.sub(lambda m: f"[{m.group(0)}](line:{m.group(1)}-{m.group(2) or m.group(1)})",
                                    bits[i])
        out.append("".join(bits))
    return "\n".join(out)
