@echo off
rem Windows setup: create venv, install packages, run tests. Safe to run again.
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "VENV=%USERPROFILE%\venvs\fitness-advisor"
set "PYTHON=%VENV%\Scripts\python.exe"
set "BASE="

echo [1/4] 建立虛擬環境
if exist "%PYTHON%" goto install

py -3.11 --version >nul 2>&1
if not errorlevel 1 set "BASE=py -3.11"
if defined BASE goto create
python -c "import sys; sys.exit(sys.version_info[:2] != (3, 11))" >nul 2>&1
if not errorlevel 1 set "BASE=python"
if defined BASE goto create
set "MESSAGE=找不到 Python 3.11，請先到 python.org 安裝。"
goto fail

:create
%BASE% -m venv "%VENV%"
set "MESSAGE=無法建立虛擬環境。"
if errorlevel 1 goto fail

:install
echo 虛擬環境位置：%VENV%
echo [2/4] 安裝套件，可能需要幾分鐘
"%PYTHON%" -m pip install --disable-pip-version-check -q -r requirements.txt
set "MESSAGE=套件安裝失敗，請檢查網路後再試一次。"
if errorlevel 1 goto fail

echo [3/4] 檢查 .env
if exist ".env" goto has_env
copy ".env.example" ".env" >nul
set "MESSAGE=無法建立 .env。"
if errorlevel 1 goto fail
echo 已建立 .env，請打開後填入 GROQ_API_KEY。
goto test

:has_env
echo 已經有 .env，不會更動內容。

:test
echo [4/4] 執行測試
"%PYTHON%" -m unittest discover tests
set "MESSAGE=測試沒有通過，請查看上面的訊息。"
if errorlevel 1 goto fail

echo.
echo [完成] 這台電腦可以執行專案了。
pause
exit /b 0

:fail
echo.
echo [失敗] %MESSAGE%
pause
exit /b 1
