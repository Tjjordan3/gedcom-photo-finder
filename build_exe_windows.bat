@echo off
REM Build standalone .exe versions on Windows (no Python needed to RUN them).
REM Run this once on a Windows PC that has Python installed.
REM Output in dist\ : "Find Family Photos" (simple) and "GEDCOM Photo Finder" (helper),
REM each a folder containing an .exe of the same name, with Python built in.
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (set PY=py -3) else (set PY=python)
%PY% -m pip install --upgrade pyinstaller pillow customtkinter
if %errorlevel% neq 0 (echo Pip/PyInstaller failed. & pause & exit /b 1)
%PY% -m PyInstaller --noconfirm --windowed --collect-all customtkinter --name "Find Family Photos" --distpath dist --workpath build\simple --specpath build app_simple.py
%PY% -m PyInstaller --noconfirm --windowed --collect-all customtkinter --name "GEDCOM Photo Finder" --distpath dist --workpath build\helper --specpath build gedcom_photo_finder.py
echo.
echo Built. Look in the dist folder. Copy a whole app folder to any Windows PC
echo and run its .exe - no Python install needed there.
echo To give an app its API keys, put config.json in the same folder as the .exe.
pause
