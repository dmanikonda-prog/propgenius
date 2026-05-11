@echo off
echo Starting ClaudeBidding...

start "ClaudeBidding Scheduler" cmd /k "cd /d C:\ClaudeBidding && python scheduler.py"
start "ClaudeBidding Dashboard" cmd /k "cd /d C:\ClaudeBidding && uvicorn dashboard.server:app --port 8002 --reload"

echo.
echo ClaudeBidding is running:
echo   Dashboard  : http://localhost:8002
echo   Scheduler  : picks at 9:30 AM CST, results at 10:30 PM CST
echo   Logs       : scheduler.log
echo.
