@echo off
setlocal
cd /d "%~dp0"
set "PORT=COM3"
set "PY=%~dp0.venv\Scripts\python.exe"

if exist "%~dp0passphrase.txt" goto RUN
echo.
echo [缺少 passphrase.txt]
echo  游戏内 Options - Comms, FOIP, VR and Head Tracking
echo  页面最下面 Game Telemetry Passphrase 那一串，复制到本目录 passphrase.txt
echo.
pause
exit /b 1

:RUN
echo.
echo 串口 %PORT%   游戏 127.0.0.1:2942
echo 关掉本窗口即停止。烧录固件前必须先关本窗口，否则串口被占用。
echo.
"%PY%" bridge.py --serial %PORT% --print
echo.
echo 桥接已退出。
echo 如果上面出现"打不开 COM3 / 拒绝访问"，说明串口被别的程序占用：
echo   1) 另一个桥接窗口还开着   2) Arduino IDE 的串口监视器开着   3) 换个串口号改本文件第5行
pause