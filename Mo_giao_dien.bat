@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Creating Python environment, first run only...
  python -m venv .venv || goto nopython
)
".venv\Scripts\python.exe" -c "import browser_use, openpyxl, dotenv" 2>nul || (
  echo Installing packages, this takes a few minutes...
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
)
".venv\Scripts\python.exe" giao_dien.py
pause
exit /b
:nopython
echo Python not found. Install Python 3.12 from python.org and tick "Add python.exe to PATH".
pause
exit /b 1
:failed
echo Package installation failed. Check your internet connection and try again.
pause
exit /b 1
