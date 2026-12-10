@echo off
setlocal
cd /d "%~dp0"
title Stereo Pose - RUN ME

echo ================================================================
echo Stereo Pose Task003B - camera midpoint XYZ and manual 5 Hz CSV
echo This test does NOT pip-install the project.
echo.
echo For a single stereo module, press B in the camera window.
echo If several cameras are shown, press the module's CAM number.
echo For two devices, choose LEFT then RIGHT by number.
echo Press Enter / Space or click Start to confirm.
echo ================================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found in PATH.
  echo.
  echo Please run this from the same Python environment that previously
  echo ran your stereo-pose PoC.
  echo.
  pause
  exit /b 1
)

python "%~dp0RUN_ME.py"

echo.
pause
