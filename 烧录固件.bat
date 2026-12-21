@echo off
setlocal
cd /d "%~dp0"
set "CLI=C:\Users\Administrator\AppData\Local\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
set "PORT=COM3"
set "SK=%~dp0esp32\esp32_oled"

echo.
echo  烧录 OLED 固件（含“远程页面”模式）到 %PORT%
echo  烧录前请确认：没有窗口占用 %PORT%
echo.
pause
"%CLI%" compile --fqbn esp32:esp32:esp32 "%SK%"
if errorlevel 1 goto FAIL
"%CLI%" upload -p %PORT% --fqbn esp32:esp32:esp32 "%SK%"
if errorlevel 1 goto FAIL
echo.
echo 烧录完成。回到“上位机.bat”点“下发到屏幕”即可看到自己配的页面。
pause
exit /b 0

:FAIL
echo.
echo 失败：常见原因是串口被占用（关掉上位机/串口监视器），或板子没连好。
pause
exit /b 1