@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" "auto_grader.py" %*
  exit /b
)
where py >nul 2>&1
if not errorlevel 1 (
  py -3 "auto_grader.py" %*
  exit /b
)
python "auto_grader.py" %*

