# Install Code Explainer on Windows (current user, no admin needed).
#
#   powershell -ExecutionPolicy Bypass -File install.ps1
#
# Creates .venv in this folder with PyQt6, writes a `code-explainer` command into a
# per-user bin folder on PATH, adds a Start-menu shortcut with the Code Explainer icon,
# and installs claude-code-explainer-docker (the locked-down container Claude runs in)
# next to that command. Settings and saved explanations go to %APPDATA%\CodeExplainer;
# the archive of explanations to Documents\CodeExplainer\archive.
#
# Explanations need Docker Desktop, which on Windows needs WSL2 (the Windows Subsystem
# for Linux, version 2). Docker Desktop's installer sets WSL2 up.
param([string]$BinDir = "")

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$AppDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $BinDir) { $BinDir = Join-Path $env:LOCALAPPDATA 'Programs\CodeExplainer\bin' }

function Test-RealPython([string]$Exe) {
    if (-not $Exe -or -not (Test-Path -LiteralPath $Exe)) { return $false }
    if ($Exe -match '\\WindowsApps\\') { return $false }      # Microsoft Store stub
    try {
        $out = & $Exe -c 'import sys; print(sys.version_info >= (3, 10))' 2>$null
        return ($LASTEXITCODE -eq 0 -and "$out".Trim() -eq 'True')
    } catch { return $false }
}

function Find-Python {
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        foreach ($v in @('-3.13', '-3.12', '-3')) {
            try {
                $exe = (& $py.Source $v -c 'import sys; print(sys.executable)' 2>$null)
                if ($exe -and (Test-RealPython $exe.Trim())) { return $exe.Trim() }
            } catch { }
        }
    }
    $onPath = Get-Command python -ErrorAction SilentlyContinue
    if ($onPath -and (Test-RealPython $onPath.Source)) { return $onPath.Source }
    throw "No Python 3.10+ found. Install one, then run this again:`n    winget install --id Python.Python.3.13 -e --scope user"
}

$python = Find-Python
Write-Host "Python: $python"
$venv = Join-Path $AppDir '.venv'
$vpy = Join-Path $venv 'Scripts\python.exe'
$vpyw = Join-Path $venv 'Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $vpy)) {
    & $python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create $venv" }
}
& $vpy -m pip install --quiet --upgrade pip
& $vpy -m pip install --quiet PyQt6
if ($LASTEXITCODE -ne 0) { throw "pip install PyQt6 failed" }

# `code-explainer` command
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
$shim = Join-Path $BinDir 'code-explainer.cmd'
Set-Content -LiteralPath $shim -Encoding ASCII -Value "@`"$vpy`" `"$AppDir\code_explainer.py`" %*"
Write-Host "Installed: $shim"
$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (-not $userPath) { $userPath = '' }
if (($userPath -split ';') -notcontains $BinDir) {
    [Environment]::SetEnvironmentVariable('Path', ($userPath.TrimEnd(';') + ';' + $BinDir).TrimStart(';'), 'User')
    Write-Host "Added $BinDir to your PATH (open a new terminal to use it)."
}

# claude-code-explainer-docker, the container Claude runs in (into the same bin folder)
& $vpy (Join-Path $AppDir 'claude-code-explainer-docker\claude-code-explainer-docker') --install
if ($LASTEXITCODE -ne 0) { throw "Installing claude-code-explainer-docker failed" }

# Start-menu shortcut (pythonw: no console window)
$startMenu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Code Explainer.lnk'
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut($startMenu)
$lnk.TargetPath = $vpyw
$lnk.Arguments = "`"$AppDir\code_explainer.py`""
$lnk.WorkingDirectory = $AppDir
$lnk.IconLocation = (Join-Path $AppDir 'icons\code-explainer.ico')
$lnk.Description = "Read an application's code, with Claude's explanation of it beside it"
$lnk.Save()
Write-Host "Start menu: $startMenu"

# What explanations still need
$wslOk = $false
try {
    $null = & wsl.exe --status 2>$null
    $wslOk = ($LASTEXITCODE -eq 0)
} catch { }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host ""
    Write-Host "Explanations need Docker Desktop, which is not installed yet:"
    Write-Host "    winget install --id Docker.DockerDesktop -e"
    Write-Host "  or https://docs.docker.com/desktop/setup/install/windows-install/"
    Write-Host "Docker Desktop needs WSL2; its installer sets it up (or run:  wsl --install  and restart)."
} elseif (-not $wslOk) {
    Write-Host ""
    Write-Host "Docker Desktop needs WSL2, which did not answer. Run:  wsl --install   (then restart)"
}
Write-Host ""
Write-Host "Done. Run it with:  code-explainer      (or from the Start menu)"
Write-Host "The first explanation builds Claude's container (one time, a few minutes)."
