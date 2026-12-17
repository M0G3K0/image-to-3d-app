@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 py -3 -c "import sys; raise SystemExit(sys.version_info < (3, 12))" >nul 2>nul
if not errorlevel 1 goto use_py
where python3.12 >nul 2>nul
if not errorlevel 1 goto use_python312
where python >nul 2>nul
if not errorlevel 1 python -c "import sys; raise SystemExit(sys.version_info < (3, 12))" >nul 2>nul
if not errorlevel 1 goto use_python
echo アプリを起動できません: Python 3.12 以上が見つかりません。
pause
exit /b 1

:use_py
py -3 "%~dp0start.py"
goto done

:use_python312
python3.12 "%~dp0start.py"
goto done

:use_python
python "%~dp0start.py"

:done
if errorlevel 1 pause
