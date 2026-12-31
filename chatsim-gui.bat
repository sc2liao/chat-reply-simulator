@echo off
rem Opens the chatsim window: double-click this file (or a desktop shortcut to it; set the shortcut's
rem "Run" to "Minimized" to hide the short black flash). Extra options pass through, e.g. --model qwen3:4b
rem Drop a chat export onto this file (or onto a shortcut to it): the window opens with that file in the import dialog.
rem Uses the private environment .venv when setup.bat has created it. Plain batch file only (AGENTS.md, rule 5).
setlocal
set "HERE=%~dp0"
if exist "%HERE%.venv\Scripts\pythonw.exe" goto venv
where pyw >nul 2>nul
if not errorlevel 1 goto pylauncher
where pythonw >nul 2>nul
if not errorlevel 1 goto pythonw
echo Python 3.10 or newer is needed. Install it from https://www.python.org (or the Microsoft Store), then run setup.bat.
pause
exit /b 1
:venv
start "" "%HERE%.venv\Scripts\pythonw.exe" "%HERE%run_chatsim.py" gui %*
exit /b 0
:pylauncher
start "" pyw -3 "%HERE%run_chatsim.py" gui %*
exit /b 0
:pythonw
start "" pythonw "%HERE%run_chatsim.py" gui %*
exit /b 0
