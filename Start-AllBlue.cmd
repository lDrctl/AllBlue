@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv
    if errorlevel 1 goto python_error
)
fc /b "requirements.txt" ".venv\allblue-requirements.txt" >nul 2>&1
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto launch_error
    copy /y "requirements.txt" ".venv\allblue-requirements.txt" >nul
)
".venv\Scripts\python.exe" -m streamlit run app.py --server.address=127.0.0.1
if errorlevel 1 goto launch_error
exit /b 0

:python_error
echo Install Python 3.11 or later from python.org and try again.
pause
exit /b 1

:launch_error
echo AllBlue could not start. See the details above.
pause
exit /b 1
