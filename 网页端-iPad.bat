@echo off
chcp 936 >nul
cd /d "%~dp0"
echo 正在启动：上位机 + 网页端（iPad / 手机浏览器用）
echo 启动后看窗口右上角的「iPad 打开 http://192.168.x.x:8021/」
start "" "SC遥测上位机.exe" --web