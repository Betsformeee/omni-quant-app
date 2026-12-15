@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m streamlit run app.py --server.address 127.0.0.1 %*
  exit /b
)
where py >nul 2>&1
if not errorlevel 1 (
  py -3 -m streamlit run app.py --server.address 127.0.0.1 %*
  exit /b
)
python -m streamlit run app.py --server.address 127.0.0.1 %*
