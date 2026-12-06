# claude-code-explainer-docker

Code Explainer's own copy of claude-docker: Claude Code in a locked-down Docker container, used by
**Explain** in Code Explainer. Forked 2026-12-04 from FamilyShrub's copy and maintained here; it does
not depend on any other claude-docker install. It has its own images (`claude-code-explainer-docker:latest`,
`claude-code-explainer-docker-proxy:latest`), settings (`~/.config/claude-code-explainer-docker`),
sign-in, sessions and held memory (`~/.local/share/claude-code-explainer-docker`).

What an explanation can do: read the application's folder (read-only, nothing writable), reach only
Anthropic (through a proxy container), and use only Claude Code's read, list and search tools, under a
policy it cannot change (no hooks, no MCP servers, no connectors). It runs headless:

    claude-code-explainer-docker --explain DIR --prompt-file PROMPT [--brief-file BRIEF] [--model NAME]

prints Claude Code's `stream-json` (one JSON object a line) on stdout and everything else on stderr.

    bash install.sh                            # install the launcher and build files
    claude-code-explainer-docker --rebuild    # build the two images (Code Explainer's first explanation does this)
    claude-code-explainer-docker --selftest   # check each protection
    claude-code-explainer-docker --help       # everything else

Changes from FamilyShrub's copy: names and paths, the `--explain` mode (claude -p; only Read, Glob and Grep; denied Bash, Write,
Edit, NotebookEdit, WebFetch, WebSearch and subagents as well; at most 25 turns; no transcript kept; not added
to the --resume list), and the self-test uses docs.python.org as its allowed host.

## Windows and macOS

The same launcher runs on Windows and macOS with **Docker Desktop**, which runs the Linux containers;
**on Windows Docker Desktop depends on WSL2** (the Windows Subsystem for Linux, version 2), so this
launcher does too there. Install with Code Explainer's `install.ps1` / `install-macos.sh`, which run:

    python claude-code-explainer-docker --install

What works there: `--explain` (Code Explainer's Explain), the terminal mode (Code Explainer's sign-in;
on Windows in a console window of its own), `--selftest`, and the commands that run on this machine
(`--allow`, `--memory`, `--policy`, `--models`, `--rebuild`). The Claude window (`--gui`) needs Linux
(X11 and xterm). Folders: `%APPDATA%` (settings) and `%LOCALAPPDATA%` (sign-in, sessions, cache) on
Windows; `~/Library/Application Support/claude-code-explainer-docker` (cache in `~/Library/Caches`) on
macOS. Files the containers read are written with Linux line endings, and Docker Desktop is started
when it isn't running.
