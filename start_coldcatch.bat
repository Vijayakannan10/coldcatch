@echo off
rem Starts the ColdCatch backend and the fake sensor in two windows.
set ROOT=C:\Users\SERVER\Downloads\fish-quality-cold-storage\fish-quality-cold-storage
start "ColdCatch Backend" cmd /k "cd /d %ROOT%\backend && venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --reload"
timeout /t 8 >nul
start "ColdCatch Sensor" cmd /k "cd /d %ROOT%\iot && ..\backend\venv\Scripts\python.exe sensor_simulator.py"
echo.
echo Backend and sensor are starting in two new windows.
echo Website on this PC:  http://127.0.0.1:8000
echo Android emulator app: http://10.0.2.2:8000
echo Keep both windows open while you work. Close them to stop.
pause
