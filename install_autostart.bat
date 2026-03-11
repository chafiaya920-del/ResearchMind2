@echo off
echo Installing ResearchMind autostart on Windows login...

set TASK_NAME=ResearchMind2
set SCRIPT=C:\ResearchMind2\start.bat
set PYTHON=python

schtasks /delete /tn "%TASK_NAME%" /f 2>nul

schtasks /create ^
  /tn "%TASK_NAME%" ^
  /tr "\"%SCRIPT%\"" ^
  /sc ONLOGON ^
  /rl HIGHEST ^
  /f

echo.
echo Done! ResearchMind will auto-start on every Windows login.
echo To remove: schtasks /delete /tn ResearchMind2 /f
pause
