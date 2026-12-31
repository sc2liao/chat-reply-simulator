@echo off
rem chatsim setup: checks this PC and installs what chatsim needs. It asks before every change.
rem   setup.bat            check and set up       setup.bat --check   only check, change nothing
rem   setup.bat --yes      answer yes to all      setup.bat --model qwen3:4b   fix this PC's chat model
rem Plain batch file and Python source only (AGENTS.md, rule 5). uninstall.bat removes what this installs.
setlocal
cd /d "%~dp0"
rem Started by a double-click (cmd /c, no options): keep the window open at the end so the summary can be read.
set "PAUSE_AT_END="
set "CMDLINE=%cmdcmdline:"=%"
if /i not "%CMDLINE: /c =%"=="%CMDLINE%" if "%~1"=="" set "PAUSE_AT_END=1"
where py >nul 2>nul
if not errorlevel 1 goto pylauncher
where python >nul 2>nul
if not errorlevel 1 goto python
echo Python 3.10 or newer is needed. Install it from https://www.python.org (or the Microsoft Store), then run setup.bat again.
set "RC=1"
goto end
:pylauncher
py -3 run_chatsim.py setup %*
set "RC=%errorlevel%"
goto end
:python
python run_chatsim.py setup %*
set "RC=%errorlevel%"
:end
if defined PAUSE_AT_END pause
exit /b %RC%
