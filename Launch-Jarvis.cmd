@echo off
setlocal
set "JARVIS_APP=%~dp0artifacts\Jarvis\jarvis-desktop.exe"
if exist "%JARVIS_APP%" goto desktop
set "JARVIS_APP=%~dp0desktop\src-tauri\target\release\jarvis-desktop.exe"
if exist "%JARVIS_APP%" goto desktop

set "JARVIS_RUNTIME=%LOCALAPPDATA%\Jarvis\runtime\Scripts"
if not exist "%JARVIS_RUNTIME%\python.exe" goto missing
if not exist "%JARVIS_RUNTIME%\pythonw.exe" goto missing
"%JARVIS_RUNTIME%\python.exe" -B -X utf8 -c "import sys; from PyQt5.QtWidgets import QApplication; import win32api; sys.exit(sys.version_info[:2] != (3, 11))"
if errorlevel 1 goto missing
start "" "%JARVIS_RUNTIME%\pythonw.exe" -B -X utf8 "%~dp0Main.py" %*
exit /b %ERRORLEVEL%

:desktop
start "" "%JARVIS_APP%" %*
exit /b %ERRORLEVEL%

:missing
echo Jarvis needs a working Python 3.11 runtime. Run this command in PowerShell: 1>&2
echo powershell -File "%~dp0scripts\setup_local.ps1" 1>&2
pause
exit /b 1
