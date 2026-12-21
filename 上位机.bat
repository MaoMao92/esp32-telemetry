@echo off
setlocal
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
echo.
echo  SC 遥测上位机 · 桌面版（窗口界面，不开浏览器）
echo  演示数据起步：点顶部「连接游戏」再进游戏真数据
echo.
"%PY%" desktop.py
if errorlevel 1 (
  echo.
  echo  PySide6 没装？先跑一次 .venv\Scripts\python.exe -m pip install PySide6-Essentials
  pause
)