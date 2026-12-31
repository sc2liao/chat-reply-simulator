@echo off
rem Runs chatsim, e.g.  chatsim.bat chat PERSON  or  chatsim.bat ui
rem Uses the private environment .venv when setup.bat has created it.
setlocal
set "HERE=%~dp0"
if exist "%HERE%.venv\Scripts\python.exe" goto venv
where py >nul 2>nul
if not errorlevel 1 goto pylauncher
python "%HERE%run_chatsim.py" %*
exit /b %errorlevel%
:venv
"%HERE%.venv\Scripts\python.exe" "%HERE%run_chatsim.py" %*
exit /b %errorlevel%
:pylauncher
py -3 "%HERE%run_chatsim.py" %*
exit /b %errorlevel%
