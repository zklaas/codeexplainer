# Code Explainer on macOS

## What you need

- **Python 3.10 or newer**, from [python.org](https://www.python.org/downloads/macos/) or Homebrew
  (`brew install python@3.13`).
- **Docker Desktop**, for the explanations (Claude runs inside a locked-down Docker container):
  from [docker.com](https://docs.docker.com/desktop/setup/install/mac-install/) or Homebrew
  (`brew install --cask docker`). Open it once after installing, so it can finish setting up.
- **A Claude account** (Pro, Max, Team or Enterprise).
- **This Code Explainer folder**, copied anywhere you like, for example `Documents/CodeExplainer-app`
  (without git: **Code ▸ Download ZIP** on the project's GitHub page, then unzip it).

Reading code, and reading or saving explanations already made, work without Docker.

## Install

In **Terminal**, go to the Code Explainer folder and run:

```
bash install-macos.sh
```

It doesn't need administrator rights. It installs PyQt6 into a `.venv` folder inside Code Explainer,
adds a `code-explainer` command in `~/.local/bin`, installs `claude-code-explainer-docker` (the
container Claude runs in) beside it, and puts **Code Explainer** in `~/Applications`, so it opens from
Launchpad, Spotlight or the Dock.

## First start

Open Code Explainer from Launchpad, or type `code-explainer` in Terminal. Open an application's folder
with **File ▸ Open application folder…**.

- **Signing in:** **Claude ▸ Sign in to Claude…** shows a sign-in link and a box for the code the page
  gives you, the same three steps as on Linux. The sign-in is saved for Code Explainer only.
- **Docker Desktop** has to be running for an explanation; Code Explainer starts it if it isn't. The
  first explanation builds Claude's container, which takes a few minutes.
- **Where things are kept:** saved explanations and settings in
  `~/Library/Application Support/CodeExplainer`, the archive of explanations in
  `~/Documents/CodeExplainer/archive`, the container's sign-in and settings in
  `~/Library/Application Support/claude-code-explainer-docker`.
- **First launch warning:** if macOS says the app can't be checked, right-click Code Explainer in
  Applications and choose **Open**.

## From the command line

```
code-explainer                   the last application folder
code-explainer some-folder       open a particular folder
code-explainer --check           run the built-in checks (no Docker or Claude needed)
claude-code-explainer-docker --selftest
                                 check the container's protections one by one (needs Docker Desktop)
```

If something doesn't work, please write to zklaastest-testing@yahoo.com.
