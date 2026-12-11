@echo off
cd /d "%~dp0"
echo Opening the terminal in your browser... press Ctrl+C here to stop.
textual serve "python terminal.py"
pause
