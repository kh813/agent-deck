@echo off
rem agent-deck on Windows, from cmd.exe, PowerShell or a double-click:
rem   agent-deck.bat              starts agent-deck.exe (the app), as a double-click on
rem                               the .exe would: this file shows up as "agent-deck"
rem                               too when Explorer hides extensions
rem   agent-deck.bat --cli        agent-deck's CLI mode (the pre-launch checks first)
rem   agent-deck.bat --checks     the pre-launch checks only
rem
rem With arguments it runs python\scripts\setup\preflight.ps1 under PowerShell,
rem which finds (or installs) a Python and hands over to preflight.py next to
rem it. The work happens in PowerShell, not here: cmd.exe keeps the console at
rem CP932 (Shift_JIS) on Japanese Windows, which limits what can be shown;
rem preflight.ps1 switches it to UTF-8. Running a .ps1 directly from a
rem PowerShell prompt is blocked by the default execution policy, so this
rem file is the way in; -ExecutionPolicy Bypass applies to this one process only.
rem The app itself runs preflight.ps1 directly (pre_launch_windows), never this.
rem
rem Keep this file pure ASCII and use no multi-line ( ... ) blocks: rules
rem learned the hard way (2026-07-21, see test_windows_utf8.py).
if "%~1"=="" goto :app
set "PSEXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PSEXE%" set "PSEXE=powershell.exe"
"%PSEXE%" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0python\scripts\setup\preflight.ps1" %*
exit /b %errorlevel%

:app
if not exist "%~dp0agent-deck.exe" goto :noapp
start "" "%~dp0agent-deck.exe"
exit /b 0

:noapp
echo agent-deck.exe was not found next to this file.
echo For the CLI mode: agent-deck.bat --cli
pause
exit /b 1
