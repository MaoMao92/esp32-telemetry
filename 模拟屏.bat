@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 启动 OLED 模拟屏（假数据，不需要游戏、不需要板子）
echo 浏览器会自动打开 http://127.0.0.1:8123/
echo 关掉这个黑窗口就停止。
.venv\Scripts\python.exe bridge.py --mock --preview
pause
