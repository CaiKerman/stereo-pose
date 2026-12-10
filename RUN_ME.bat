@echo off
setlocal
if defined VIRTUAL_ENV if exist "%VIRTUAL_ENV%\Scripts\pythonw.exe" (
  start "" "%VIRTUAL_ENV%\Scripts\pythonw.exe" "%~dp0RUN_ME.pyw"
  exit /b
)
if defined CONDA_PREFIX if exist "%CONDA_PREFIX%\pythonw.exe" (
  start "" "%CONDA_PREFIX%\pythonw.exe" "%~dp0RUN_ME.pyw"
  exit /b
)
where /q pyw.exe
if not errorlevel 1 (
  start "" pyw.exe -3.12 "%~dp0RUN_ME.pyw"
  exit /b
)
start "" pythonw.exe "%~dp0RUN_ME.pyw"
