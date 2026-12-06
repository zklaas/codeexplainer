# Code Explainer on Windows

## What you need

- **Python 3.10 or newer.** If you don't have it, type this in **PowerShell**:
  `winget install --id Python.Python.3.13 -e --scope user`
- **Docker Desktop**, for the explanations (Claude runs inside a locked-down Docker container).
  In **PowerShell**: `winget install --id Docker.DockerDesktop -e`, or download it from
  [docker.com](https://docs.docker.com/desktop/setup/install/windows-install/).
- **WSL2** (the Windows Subsystem for Linux, version 2). **Docker Desktop on Windows depends on it**:
  Docker's containers run inside WSL2. Docker Desktop's installer sets it up; if it doesn't, type
  `wsl --install` in PowerShell and restart Windows. WSL2 needs Windows 10 (version 22H2) or Windows 11,
  with virtualization switched on.
- **A Claude account** (Pro, Max, Team or Enterprise).
- **This Code Explainer folder**, copied anywhere you like, for example `Documents\CodeExplainer-app`
  (without git: **Code ▸ Download ZIP** on the project's GitHub page, then unzip it).

Reading code, and reading or saving explanations already made, work without Docker or WSL2.

## Install

In **PowerShell**, go to the Code Explainer folder and run:

```
powershell -ExecutionPolicy Bypass -File install.ps1
```

It doesn't need administrator rights. It installs PyQt6 into a `.venv` folder inside Code Explainer,
adds a `code-explainer` command, installs `claude-code-explainer-docker` (the container Claude runs
in), and puts **Code Explainer** in the Start menu. At the end it says whether Docker Desktop and
WSL2 are still missing.

## First start

Open Code Explainer from the Start menu, or type `code-explainer` in a **new** PowerShell or Command
Prompt window. Open an application's folder with **File ▸ Open application folder…**.

- **Signing in:** **Claude ▸ Sign in to Claude…** opens a Claude window. In it, press Enter to choose
  your Claude account, open the link it shows in your browser, approve, paste the code the page gives
  you back into the Claude window, press Enter, then type `/exit` and press Enter. The sign-in is
  saved for Code Explainer only.
- **Docker Desktop** has to be running for an explanation; Code Explainer starts it if it isn't. The
  first explanation builds Claude's container, which takes a few minutes.
- **Where things are kept:** saved explanations and settings in `%APPDATA%\CodeExplainer`, the archive
  of explanations in `Documents\CodeExplainer\archive`, the container's sign-in and settings in
  `%APPDATA%\claude-code-explainer-docker` and `%LOCALAPPDATA%\claude-code-explainer-docker`.
- If Docker Desktop reports a WSL problem, type `wsl --update` in PowerShell and start it again.

## From the command line

```
code-explainer                   the last application folder
code-explainer some-folder       open a particular folder
code-explainer --check           run the built-in checks (no Docker or Claude needed)
claude-code-explainer-docker --selftest
                                 check the container's protections one by one (needs Docker Desktop)
```

If something doesn't work, please write to zklaastest-testing@yahoo.com.
