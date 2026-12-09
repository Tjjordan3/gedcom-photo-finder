@echo off
REM Find Family Photos - SIMPLE version (one box, one button)
REM Double-click this file on Windows.
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 gedcom_photo_finder.py --simple
) else (
  python gedcom_photo_finder.py --simple
)
if %errorlevel% neq 0 (
  echo.
  echo Something went wrong. The usual cause is that Python is not installed yet.
  echo Install it free from https://www.python.org/downloads/
  echo IMPORTANT: on the first install screen, tick "Add python.exe to PATH".
  echo.
  pause
)
