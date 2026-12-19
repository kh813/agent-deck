@echo off
rem Pre-launch bootstrap for agent-deck (Windows), run by the app via
rem agent_config.json's pre_launch_command before a session starts.
rem
rem All the work (config, skill rebuild) and the CLI mode live in
rem preflight.py, the same code on Windows and macOS. This file only makes
rem sure there is a Python to run it with -- a fresh Windows PC may have
rem none, and setup.bat (pure batch/PowerShell) downloads one -- and then
rem hands over:
rem   preflight.bat          the checks (as the app runs them)
rem   preflight.bat --cli    the checks, then agent-deck's CLI mode
rem
rem Invoked non-interactively by the app (output captured, no console), so
rem never `pause`. Rules learned the hard way (2026-07-21): keep this file
rem pure ASCII (cmd.exe reads it as CP932 on Japanese Windows; bilingual
rem text lives in messages\*.txt, printed with `type`), and use single-line
rem `if ... goto :label` statements, never multi-line ( ... ) blocks.
cd /d "%~dp0"

rem Tells setup.py's _prompt() (and setup.bat) never to wait for input.
rem preflight.py --cli lifts it again when a person is at the console.
set "AGENT_DECK_NONINTERACTIVE=1"

rem A venv whose python.exe exists but no longer runs is broken (its base
rem Python was uninstalled or upgraded away): move it aside so setup.bat
rem rebuilds it. An empty venv\ (setup.bat's "creation failed" marker, no
rem python.exe) is left alone so a PC that can't build a venv doesn't retry
rem the full setup on every launch.
if not exist "venv\Scripts\python.exe" goto :venv_health_done
"venv\Scripts\python.exe" -c "import sys" >nul 2>&1
if not errorlevel 1 goto :venv_health_done
echo Python environment is broken; rebuilding it...
if exist "venv.broken\" rmdir /s /q "venv.broken"
move "venv" "venv.broken" >nul
:venv_health_done

if exist "venv\" goto :venv_exists
call "%~dp0python\scripts\setup\setup.bat"
if errorlevel 1 goto :setup_failed

:venv_exists
if exist "venv\Scripts\python.exe" goto :use_venv_python
rem No usable venv interpreter: fall back to the system Python. Windows can
rem have a "python" App Execution Alias stub that only opens the Microsoft
rem Store, so check that `python --version` really prints "Python 3...".
python --version 2>nul | findstr /r "^Python 3" >nul
if errorlevel 1 goto :no_python
set "PYEXE=python"
goto :run

:use_venv_python
set "PYEXE=venv\Scripts\python.exe"

:run
"%PYEXE%" "%~dp0preflight.py" %*
exit /b %errorlevel%

:setup_failed
echo.
type "%~dp0messages\setup_failed.txt"
echo.
exit /b 1

:no_python
echo.
type "%~dp0messages\no_python.txt"
echo.
exit /b 1
