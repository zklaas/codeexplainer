# Code Explainer

<!-- classifier:ai-notice -->
> **Vibe-coded:** made by Zachary Klaas with Claude (an artificial intelligence system made by Anthropic) writing the code. See the AI disclosure in [LICENSE](LICENSE).

Read an application's code on the left, with Claude's explanation of it on the right. It runs on
Linux, Windows and macOS: the claude-docker container Claude explains code in now works with Docker
Desktop on Windows (which needs WSL2) and macOS.

Open an application's folder and Code Explainer lists its code files, and the classes, functions and
methods in each. Pick a file or a function, or select some lines, and press **Explain**: Claude reads
the code and its explanation streams into the right-hand pane. References such as `L12-L20` in the
explanation are links to those lines. Ask follow-up questions in the box under it. Explanations are
saved and come back at once next time; if the code has changed since, Code Explainer says so.

**Languages:** Python, JavaScript, TypeScript, C, C++ and Java, and also C#, Go, Rust, Kotlin, Swift
and the scripts inside HTML pages. Functions and classes are found with Python's `ast` module for
Python, and for the brace languages by a scanner that skips strings, comments and regex literals and
matches braces.

**How to explain:** Beginner (plain words first, each language feature explained as it appears) or
Advanced (step by step through the code, then a review: likely bugs, edge cases, simplifications). Each
is saved separately; explanations in the earlier styles (Overview, Step by step, With a review) are
kept, labelled "older style". **Whole application** explains how the whole thing fits
together (Claude lists and reads the files it needs).

The right-hand pane follows the code: a file, function or selection that has not been explained
yet (at the chosen level) shows a blank pane.

## Documents and the archive

- **File ▸ Save the explanation as…** (Ctrl+S): the explanation in the right-hand pane, with the code
  it explains, as Rich Text (`.rtf`), OpenDocument (`.odt`), a web page or Markdown.
- **Archive:** one document per code file collecting all of its explanations (whole file first, then
  functions, classes and selections in line order, every level, follow-ups, and the code as it was when
  explained), rewritten whenever one is saved or deleted, in
  `~/Documents/CodeExplainer/archive/<application>/<path of the file>.rtf`. The whole-application
  explanation goes in `_the-whole-application.rtf`. **File ▸ Archive of explanations** opens, rebuilds or
  switches it off; **File ▸ Document format** picks the format.

## Where Claude runs

Explanations come from Claude Code running in Code Explainer's own locked-down container,
[claude-code-explainer-docker](claude-code-explainer-docker/README.md), headless (`--explain`):

- the application's folder is mounted **read-only**, and nothing is writable;
- the network reaches Anthropic only, through a proxy container;
- only Claude Code's Read, Glob and Grep tools exist in the session: no commands, no editing, no web;
- files that look like credentials (`.env`, `*.pem`, `*.key`, …) appear empty;
- it has its own Claude sign-in (**Claude ▸ Sign in to Claude…**), separate from any other.

Explanations are stored in Code Explainer's data folder, never in the application's folder:
`~/.local/share/code-explainer` on Linux (settings in `~/.config/code-explainer`),
`%APPDATA%\CodeExplainer` on Windows, `~/Library/Application Support/CodeExplainer` on macOS.

## Runs on Linux, Windows and macOS

The container needs Docker: Docker Engine on Linux, **Docker Desktop** on Windows and macOS (Code
Explainer starts Docker Desktop when it isn't running). **On Windows, Docker Desktop depends on WSL2**
(the Windows Subsystem for Linux, version 2), so the Windows version of Code Explainer needs WSL2 for
its explanations; Docker Desktop's installer sets it up. Reading code and reading or saving existing
explanations need neither Docker nor WSL2.

- **Windows:** see [WINDOWS.md](WINDOWS.md) (`install.ps1`). Signing in opens a Claude window to
  follow, as Windows has no pseudo-terminal for Code Explainer to drive the sign-in through.
- **macOS:** see [MACOS.md](MACOS.md) (`install-macos.sh`).
- **Linux:** below.

## Install (Linux)

Needs Python 3 with PyQt6, plus Docker for the explanations.

    bash install-desktop.sh      # the code-explainer command, menu entry, icon, and the container launcher
    code-explainer [FOLDER]      # the window
    code-explainer --check       # offline checks (no Docker or Claude needed)

The first explanation builds the container's two images (a few minutes; **Claude ▸ Build or upgrade
the container now** does it ahead of time). Each explanation then starts a fresh container, which
adds a few seconds before Claude starts writing.

If something doesn't work, please write to zklaastest-testing@yahoo.com.
