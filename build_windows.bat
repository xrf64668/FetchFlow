@echo off
setlocal
cd /d "%~dp0"
py -3 -m venv .build-venv || exit /b 1
call .build-venv\Scripts\activate.bat
python -m pip install -r requirements-build.txt || exit /b 1
python build\package.py || exit /b 1
echo EXE created in release/
pause
