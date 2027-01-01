@echo off
rem chatsim's only launcher on Windows (decision D44). Plain batch file only (AGENTS.md, rule 5).
rem   double-click            open the window (no console stays open)
rem   drop an export on it    open the window with that file in the import
rem   chatsim.bat setup       check this PC and install what is missing (asks first; --check only reports)
rem   chatsim.bat uninstall   remove what setup installed (asks first)
rem   chatsim.bat COMMAND     any other command, e.g.  chatsim.bat chat PERSON   (chatsim.bat --help lists them)
rem It starts this PC's Python; run_chatsim.py then switches to the private environment .venv when setup made it.
setlocal
set "HERE=%~dp0"
if "%~1"=="" goto window
set "ARG=%~1"
if not "%ARG:\=%"=="%ARG%" if exist "%~f1" goto window
where py >nul 2>nul
if not errorlevel 1 goto pylauncher
where python >nul 2>nul
if not errorlevel 1 goto python
echo Python 3.10 or newer is needed. Install it from https://www.python.org (or the Microsoft Store), then run: chatsim.bat setup
exit /b 1
:pylauncher
py -3 "%HERE%run_chatsim.py" %*
exit /b %errorlevel%
:python
python "%HERE%run_chatsim.py" %*
exit /b %errorlevel%
:window
where pyw >nul 2>nul
if not errorlevel 1 goto pyw
where pythonw >nul 2>nul
if not errorlevel 1 goto pythonw
echo Python 3.10 or newer is needed. Install it from https://www.python.org (or the Microsoft Store), then run: chatsim.bat setup
pause
exit /b 1
:pyw
start "" pyw -3 "%HERE%run_chatsim.py" gui %*
exit /b 0
:pythonw
start "" pythonw "%HERE%run_chatsim.py" gui %*
exit /b 0
