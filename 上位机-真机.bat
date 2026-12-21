@echo off
setlocal
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
echo.
echo  SC 遥测上位机 · 桌面版（启动即尝试连游戏）
echo  需要 passphrase.txt + 游戏开着并进宇宙
echo.
"%PY%" desktop.py --live
pause