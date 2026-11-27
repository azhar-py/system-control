@echo off
REM Run this on a Windows PC that has Python 3.10+ installed.
python -m venv .venv || goto :err
call .venv\Scripts\activate.bat
pip install -r requirements.txt pyinstaller || goto :err
python build.py || goto :err
echo.
echo Done. Find the programs in the dist\ folder.
exit /b 0
:err
echo Build failed.
exit /b 1
