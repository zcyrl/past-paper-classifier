@echo off
rem Installs Past Paper Classifier as an app: Start menu entry + desktop icon. It opens in its own window
rem (no black window, no typing localhost); closing the window stops everything. Run it again if you move this folder.
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 launch.py --install
) else (
  where python >nul 2>nul
  if errorlevel 1 (
    echo Python is not installed. Get it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  ) else (
    python launch.py --install
  )
)
pause
