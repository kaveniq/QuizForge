@echo off
setlocal
if /I "%~1"=="--dev" (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -Dev
) else (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
)
set "quizforge_exit=%ERRORLEVEL%"
if not "%quizforge_exit%"=="0" pause
exit /b %quizforge_exit%
