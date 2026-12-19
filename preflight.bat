@echo off
rem Pre-launch bootstrap for agent-deck (Windows): runs preflight.ps1, which
rem finds (or installs) a Python and hands over to preflight.py.
rem   preflight.bat          the checks (as the app runs them)
rem   preflight.bat --cli    the checks, then agent-deck's CLI mode
rem
rem The work happens in PowerShell, not here (2026-12-20): cmd.exe keeps the
rem console at CP932 (Shift_JIS) on Japanese Windows, which limits what can be
rem shown; preflight.ps1 switches it to UTF-8. This file stays so that
rem `preflight.bat --cli` works from cmd.exe and from a PowerShell prompt
rem (where running a .ps1 directly is blocked by the default execution
rem policy), and for configs that still run `cmd /c preflight.bat`.
rem -ExecutionPolicy Bypass applies to this one process only.
rem
rem Keep this file pure ASCII and use no multi-line ( ... ) blocks: rules
rem learned the hard way (2026-07-21, see test_windows_utf8.py).
set "PSEXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PSEXE%" set "PSEXE=powershell.exe"
"%PSEXE%" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0preflight.ps1" %*
exit /b %errorlevel%
