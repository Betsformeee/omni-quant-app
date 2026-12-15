@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" "run_syndicate.py" --live --monitor %*
  exit /b
)
where py >nul 2>&1
if not errorlevel 1 (
  py -3 "run_syndicate.py" --live --monitor %*
  exit /b
)
python "run_syndicate.py" --live --monitor %*

