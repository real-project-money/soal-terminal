@echo off
cd /d "%~dp0"
python -m pip install -r requirements.txt > install_log.txt 2>&1
type install_log.txt | findstr /i "Successfully error"
if not exist .env copy .env.example .env
echo.
echo Done. Double-click run_terminal.bat to start.
pause
