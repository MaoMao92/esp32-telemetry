@echo off
cd /d "%~dp0"
if not exist passphrase.txt (
  echo 先把游戏里的 Game Telemetry Passphrase 粘到 passphrase.txt
  pause
  exit /b 1
)
if "%~1"=="" (
  echo 用法: 启动.bat COM5     ^(只查看数据不接板子: 启动.bat -^)
  echo 可用串口:
  .venv\Scripts\python.exe bridge.py --list-ports
  pause
  exit /b 1
)
if "%~1"=="-" (
  .venv\Scripts\python.exe bridge.py --print --no-serial
) else (
  .venv\Scripts\python.exe bridge.py --serial %1 --print
)
pause
