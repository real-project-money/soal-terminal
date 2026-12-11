@echo off
cd /d "%~dp0"
python terminal.py 2> error_log.txt
echo.
echo Terminal closed. Any error is shown below and saved in error_log.txt:
type error_log.txt
pause
