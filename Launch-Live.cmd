@echo off
setlocal
set "JARVIS_PY=%LOCALAPPDATA%\Jarvis\runtime\Scripts\pythonw.exe"
if not exist "%JARVIS_PY%" (
    echo Run powershell -File "%~dp0scripts\setup_local.ps1" first.
    pause
    exit /b 1
)
start "" "%JARVIS_PY%" -B -X utf8 "%~dp0Main.py" --live --no-listen
exit /b %ERRORLEVEL%
