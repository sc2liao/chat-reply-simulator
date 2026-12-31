@echo off
rem chatsim setup: checks this PC and installs what chatsim needs. It asks before every change.
rem   setup.bat            check and set up       setup.bat --check   only check, change nothing
rem   setup.bat --yes      answer yes to all      setup.bat --model qwen3:4b   fix this PC's chat model
rem Plain batch file and Python source only (AGENTS.md, rule 5).
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 goto pylauncher
where python >nul 2>nul
if not errorlevel 1 goto python
echo Python 3.10 or newer is needed. Install it from https://www.python.org (or the Microsoft Store), then run setup.bat again.
exit /b 1
:pylauncher
py -3 run_chatsim.py setup %*
exit /b %errorlevel%
:python
python run_chatsim.py setup %*
exit /b %errorlevel%
