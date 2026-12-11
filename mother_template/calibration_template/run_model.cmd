@echo off
setlocal EnableExtensions

set "SCRIPT_DIR=%~dp0"

if defined SPHY_PYTHON if exist "%SPHY_PYTHON%" (
  set "PYTHON_BIN=%SPHY_PYTHON%"
  goto :run
)
if defined PYTHON if exist "%PYTHON%" (
  set "PYTHON_BIN=%PYTHON%"
  goto :run
)
if defined CONDA_PREFIX if exist "%CONDA_PREFIX%\python.exe" (
  set "PYTHON_BIN=%CONDA_PREFIX%\python.exe"
  goto :run
)
for /f "delims=" %%P in ('where python 2^>nul') do (
  set "PYTHON_BIN=%%P"
  goto :run
)

echo ERROR: Python was not found. Set PYTHON or SPHY_PYTHON.
exit /b 1

:run
if not exist "%SCRIPT_DIR%run_model.py" (
  echo ERROR: run_model.py not found: "%SCRIPT_DIR%run_model.py"
  exit /b 1
)
"%PYTHON_BIN%" "%SCRIPT_DIR%run_model.py" %*
exit /b %ERRORLEVEL%
