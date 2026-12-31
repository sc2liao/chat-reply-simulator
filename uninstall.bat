@echo off
rem chatsim uninstall: removes what setup.bat installed. It asks before every change.
rem   uninstall.bat            chatsim's models and the .venv folder     uninstall.bat --check   only list, change nothing
rem   uninstall.bat --ollama   also uninstall Ollama itself              uninstall.bat --data    also delete the saved people
rem The code folder itself stays (delete it by hand afterwards). Plain batch file only (AGENTS.md, rule 5).
rem It runs with this PC's Python, not the one in .venv, because .venv is one of the things it removes.
setlocal
cd /d "%~dp0"
set "CHATSIM_NO_VENV=1"
rem Started by a double-click (cmd /c, no options): keep the window open at the end so the summary can be read.
set "PAUSE_AT_END="
set "CMDLINE=%cmdcmdline:"=%"
if /i not "%CMDLINE: /c =%"=="%CMDLINE%" if "%~1"=="" set "PAUSE_AT_END=1"
where py >nul 2>nul
if not errorlevel 1 goto pylauncher
where python >nul 2>nul
if not errorlevel 1 goto python
echo This PC's Python (py or python) was not found. Install Python 3.10 or newer, or delete the .venv folder by hand.
set "RC=1"
goto end
:pylauncher
py -3 run_chatsim.py uninstall %*
set "RC=%errorlevel%"
goto end
:python
python run_chatsim.py uninstall %*
set "RC=%errorlevel%"
:end
if defined PAUSE_AT_END pause
exit /b %RC%
