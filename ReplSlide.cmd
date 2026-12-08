@echo off
setlocal
set "APP_DIR=%~dp0"
if exist "%APP_DIR%dist\ReplSlide\ReplSlide.exe" (
    start "" "%APP_DIR%dist\ReplSlide\ReplSlide.exe" %*
    exit /b 0
)
if exist "%APP_DIR%.venv\Scripts\pythonw.exe" (
    start "" "%APP_DIR%.venv\Scripts\pythonw.exe" "%APP_DIR%app.py" %*
    exit /b 0
)
python "%APP_DIR%app.py" %*
