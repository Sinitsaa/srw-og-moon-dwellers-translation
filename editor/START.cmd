@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
py -3 -c "import sys, PySide6; assert sys.version_info >= (3,10)" >nul 2>&1
if errorlevel 1 goto trypython
py -3 -m mdeditor
if errorlevel 1 pause
exit /b
:trypython
python -c "import sys, PySide6; assert sys.version_info >= (3,10)" >nul 2>&1
if errorlevel 1 goto missing
python -m mdeditor
if errorlevel 1 pause
exit /b
:missing
echo Нужен Python 3.10+ с PySide6. Сначала запустите INSTALL-DEPS.cmd.
pause
exit /b 1
