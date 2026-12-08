@echo off
setlocal
cd /d "%~dp0"
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo 依赖安装失败，请确认已安装 Python 3.10+ 并加入 PATH。
    pause
    exit /b 1
)
echo.
echo 依赖安装完成，正在验证登录态和签到状态...
python checkin.py --verify
echo.
pause
