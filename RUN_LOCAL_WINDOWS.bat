@echo off
cd /d "%~dp0"
if not exist .venv (
  py -3 -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
set DATA_DIR=%cd%\data
set EXPORT_DIR=%cd%\exports
if "%APP_ADMIN_TOKEN%"=="" set APP_ADMIN_TOKEN=local-test
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
pause
