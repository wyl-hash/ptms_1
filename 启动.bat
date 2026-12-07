@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==========================================
echo   ptms_1 · 个人待办事项管理系统
echo ==========================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 没有找到 python，请先安装 Python 3.10 及以上版本，
    echo        并在安装时勾选 "Add Python to PATH"。
    pause
    exit /b 1
)

python -c "import flask" >nul 2>nul
if errorlevel 1 (
    echo 首次运行，正在安装依赖（只需要一次）...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo [错误] 依赖安装失败，请双击 安装依赖.bat 重试。
        pause
        exit /b 1
    )
)

echo 启动中：http://127.0.0.1:5000
echo 关闭本窗口即停止服务。
echo.
python app.py
pause
