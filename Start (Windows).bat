@echo off
rem Opens the subject menu (all subjects). All the setup lives in launch.py (shared by Windows, macOS and Linux).
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 launch.py
) else (
  where python >nul 2>nul
  if errorlevel 1 (
    echo Python is not installed. Get it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  ) else (
    python launch.py
  )
)
pause
