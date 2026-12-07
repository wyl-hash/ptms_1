@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==========================================
echo   ptms_1 依赖安装
echo ==========================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 没有找到 python，请先安装 Python 3.10 及以上版本，
    echo        并在安装时勾选 "Add Python to PATH"。
    pause
    exit /b 1
)

python -m pip install --upgrade pip
python -m pip install -r requirements.txt

if errorlevel 1 (
    echo.
    echo [错误] 依赖安装失败，请检查网络后重试；
    echo        国内网络可加镜像：python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    pause
    exit /b 1
)

echo.
echo 依赖安装完成，双击 启动.bat 即可运行。
pause
