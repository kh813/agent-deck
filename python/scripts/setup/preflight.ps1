# Pre-launch bootstrap for agent-deck on Windows. The app runs it before a
# session starts (agent_config.json's pre_launch_windows), and it is the
# Windows way into the CLI mode:
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File python\scripts\setup\preflight.ps1          the checks
#   powershell -NoProfile -ExecutionPolicy Bypass -File python\scripts\setup\preflight.ps1 --cli    the checks, then the CLI
#   agent-deck.bat --checks | --cli ...   the same, from cmd.exe or PowerShell (it runs the line above;
#                                         with no arguments it starts agent-deck.exe instead)
#
# It lives in python\scripts\setup\ (2026-12-20; it was preflight.ps1 at the
# install root), so the install root is three folders up.
#
# All the real work (config, skill rebuild) and the CLI mode live in
# preflight.py, the same code on Windows and macOS. This file only makes sure
# there is a Python to run it with -- a fresh Windows PC may have none, and
# setup.bat downloads one -- and then hands over.
#
# Why PowerShell and not cmd.exe (2026-12-20): a console's code page on
# Japanese Windows is CP932 (Shift_JIS), and everything printed through it is
# limited to what CP932 can encode. This switches the console to UTF-8 first
# (and back on the way out), so the checks' output and the CLI mode can use
# any character.
#
# Execution policy: Windows refuses to run .ps1 files by default, so this is
# always started with `-ExecutionPolicy Bypass` (for this one process only;
# the machine's policy is unchanged; same as setup.bat's build-skills.ps1).
# Don't run it as `.\preflight.ps1` from a PowerShell prompt: use
# agent-deck.bat. A policy set by Group Policy (AllSigned/RemoteSigned/
# Restricted for MachinePolicy or UserPolicy) overrides -ExecutionPolicy, and
# then IT has to allow it (docs/admin_guide.md, "CLI mode").
#
# Rules: keep this file pure ASCII (Windows PowerShell 5.1 reads a .ps1
# without a BOM as the ANSI code page); bilingual text lives in
# messages\*.txt. Run non-interactively by the app (output captured), so
# never wait for input here. Run python at the script's top level, not inside
# a function: there PowerShell would capture its output, and the CLI mode
# needs the real console.

$ErrorActionPreference = 'Continue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = [IO.Path]::GetFullPath((Join-Path $here '..\..\..'))
# The CLI starts in the install root; it offers (and resolves relative
# paths against) the folder it was started from.
$env:AGENT_DECK_CALLER_CWD = (Get-Location).ProviderPath
Set-Location -LiteralPath $root

# The arguments as given. Taken from the raw command line rather than $args,
# which loses a bare `--` (the CLI uses it: `--cli start -- <engine args>`).
# Falls back to $args when run some other way (e.g. dot-sourced).
$passArgs = @($args)
$cmdLine = [Environment]::GetCommandLineArgs()
for ($i = 0; $i -lt $cmdLine.Length; $i++) {
    if ($cmdLine[$i] -match '(^|[\\/])preflight\.ps1$') {
        if ($i + 1 -lt $cmdLine.Length) { $passArgs = @($cmdLine[($i + 1)..($cmdLine.Length - 1)]) } else { $passArgs = @() }
        break
    }
}

# UTF-8 console in and out (no BOM), and for every Python started from here.
$utf8 = New-Object System.Text.UTF8Encoding $false
$savedOut = $null
$savedIn = $null
try { $savedOut = [Console]::OutputEncoding; [Console]::OutputEncoding = $utf8 } catch { }
try { $savedIn = [Console]::InputEncoding; [Console]::InputEncoding = $utf8 } catch { }
$OutputEncoding = $utf8
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

# Tells setup.py's _prompt() (and setup.bat) never to wait for input.
# preflight.py --cli lifts it again when a person is at the console.
$env:AGENT_DECK_NONINTERACTIVE = '1'

function Restore-Console {
    if ($null -ne $savedOut) { try { [Console]::OutputEncoding = $savedOut } catch { } }
    if ($null -ne $savedIn) { try { [Console]::InputEncoding = $savedIn } catch { } }
}

function Show-Message([string]$name) {
    $path = Join-Path $root (Join-Path 'messages' $name)
    if (Test-Path -LiteralPath $path) {
        [Console]::Out.WriteLine('')
        [Console]::Out.WriteLine(([IO.File]::ReadAllText($path, [Text.Encoding]::UTF8)).Trim())
        [Console]::Out.WriteLine('')
    }
}

function Test-Python([string]$exe) {
    try {
        & $exe -c "import sys" 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

# A venv whose python.exe exists but no longer runs is broken (its base
# Python was uninstalled or upgraded away): move it aside so setup.bat
# rebuilds it. An empty venv\ (setup.bat's "creation failed" marker, no
# python.exe) is left alone so a PC that can't build a venv doesn't retry the
# full setup on every launch.
$venvDir = Join-Path $root 'venv'
$venvPy = Join-Path $venvDir 'Scripts\python.exe'
if ((Test-Path -LiteralPath $venvPy) -and -not (Test-Python $venvPy)) {
    [Console]::Out.WriteLine('Python environment is broken; rebuilding it...')
    $broken = Join-Path $root 'venv.broken'
    if (Test-Path -LiteralPath $broken) { Remove-Item -LiteralPath $broken -Recurse -Force -ErrorAction SilentlyContinue }
    Move-Item -LiteralPath $venvDir -Destination $broken
}

if (-not (Test-Path -LiteralPath $venvDir -PathType Container)) {
    & cmd.exe /d /c (Join-Path $root 'python\scripts\setup\setup.bat')
    if ($LASTEXITCODE -ne 0) {
        Show-Message 'setup_failed.txt'
        Restore-Console
        exit 1
    }
}

# No usable venv interpreter: fall back to the system Python. Windows can
# have a "python" App Execution Alias stub that only opens the Microsoft
# Store, so check that `python --version` really prints "Python 3...".
$py = $null
if (Test-Path -LiteralPath $venvPy) {
    $py = $venvPy
} else {
    $found = Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $found) {
        $version = ''
        try { $version = (& $found.Source --version 2>$null | Out-String) } catch { }
        if ($version -match '^\s*Python 3') { $py = $found.Source }
    }
}
if ($null -eq $py) {
    Show-Message 'no_python.txt'
    Restore-Console
    exit 1
}

& $py (Join-Path $here 'preflight.py') @passArgs
$code = $LASTEXITCODE
if ($null -eq $code) { $code = 1 }
Restore-Console
exit $code
