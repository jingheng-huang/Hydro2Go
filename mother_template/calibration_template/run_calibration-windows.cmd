@echo off
setlocal EnableExtensions EnableDelayedExpansion

rem ============================================================================
rem Windows PEST local calibration entrypoint.
rem Run from a generated Run_calibration folder with cmd.exe or PowerShell.
rem ============================================================================

set "SPHY_PATH_RAW=@modules_path"
set "MAIN_SPHY_RAW=@main_sphy"
set "AGENTS_NUM=@agents_num"
set "PARTITION_VALUE=@partition"
set "PORT_NUMBER=auto"
set "SENDING_JOBS=yes"
set "SUBMIT_BACKEND=local"
rem Create a new pest.pst from tsprocpest.dat: yes/no (true/false/1/0 also accepted, any case).
set "CREATE_PESTPST=yes"
set "RECALCULATE_WEIGHTS=no"

if defined PEST_AGENTS_NUM set "AGENTS_NUM=%PEST_AGENTS_NUM%"
if defined PEST_PARTITION set "PARTITION_VALUE=%PEST_PARTITION%"
if defined PEST_PORT_NUMBER set "PORT_NUMBER=%PEST_PORT_NUMBER%"
if defined PEST_SENDING_JOBS set "SENDING_JOBS=%PEST_SENDING_JOBS%"
if defined PEST_SUBMIT_BACKEND set "SUBMIT_BACKEND=%PEST_SUBMIT_BACKEND%"
if defined PEST_CREATE_PESTPST set "CREATE_PESTPST=%PEST_CREATE_PESTPST%"
if defined PEST_RECALCULATE_WEIGHTS set "RECALCULATE_WEIGHTS=%PEST_RECALCULATE_WEIGHTS%"

rem PEST_WINDOWS_QUICK_DEFAULTS=yes: short test calibration (1 iteration, 1 lambda, no posterior draws).
if not defined PEST_WINDOWS_QUICK_DEFAULTS set "PEST_WINDOWS_QUICK_DEFAULTS=no"
if /I "%PEST_WINDOWS_QUICK_DEFAULTS%"=="yes" (
  echo ==========================================
  echo WARNING: PEST_WINDOWS_QUICK_DEFAULTS=yes
  echo This is a SHORT TEST calibration: NOPTMAX=1, one lambda, no posterior draws,
  echo at most 5 agents. Results are NOT a full calibration.
  echo ==========================================
  if not defined PEST_MAX_AUTO_AGENTS set "PEST_MAX_AUTO_AGENTS=5"
  if not defined PEST_NOPTMAX_OVERRIDE set "PEST_NOPTMAX_OVERRIDE=1"
  if not defined PEST_GLM_NUM_REALS set "PEST_GLM_NUM_REALS=0"
  if not defined PEST_GLM_LAMBDAS set "PEST_GLM_LAMBDAS=1"
  if not defined PEST_GLM_LAMBDA_SCALE_FAC set "PEST_GLM_LAMBDA_SCALE_FAC=1.0"
  if not defined PEST_MAX_RUN_FAIL set "PEST_MAX_RUN_FAIL=5"
  if not defined PEST_LOCAL_MANAGER_STARTUP_SECONDS set "PEST_LOCAL_MANAGER_STARTUP_SECONDS=3"
)

pushd "%~dp0"
if errorlevel 1 goto :fail_no_popd
set "PEST_PATH=%CD%"

call :ResolvePath "%SPHY_PATH_RAW%" SPHY_PATH || goto :fail
call :ResolvePath "%MAIN_SPHY_RAW%" MAIN_SPHY || goto :fail
set "SPHY_RUNMODEL_ROOT=%SPHY_PATH%"
set "RUNTIME_CHECKS=%SPHY_PATH%\utilities\calibration_runtime_checks.py"
set "PARALLEL_PY=%SPHY_PATH%\utilities\parallel.py"

call :ChoosePython || goto :fail
call :ConfigurePythonEnvironment

echo ==========================================
echo Windows PEST local calibration
echo ==========================================
echo Run_calibration: %PEST_PATH%
echo Runmodel: %SPHY_PATH%
echo Python:   %PYTHON_BIN%
echo Agents:   %AGENTS_NUM%
echo Backend:  %SUBMIT_BACKEND%
echo.

if not exist "%RUNTIME_CHECKS%" (
  echo ERROR: runtime checks not found: "%RUNTIME_CHECKS%"
  goto :fail
)
if not exist "%PARALLEL_PY%" (
  echo ERROR: parallel helper not found: "%PARALLEL_PY%"
  goto :fail
)
if not exist "%MAIN_SPHY%" (
  echo ERROR: sphy.py not found: "%MAIN_SPHY%"
  goto :fail
)

"%PYTHON_BIN%" "%RUNTIME_CHECKS%" preflight --pest-path "%PEST_PATH%" --countdown 0 --recalculate-weights "%RECALCULATE_WEIGHTS%"
if errorlevel 1 goto :fail

call :PatchTsprocModelCommand || goto :fail
call :ResolveTsproc || goto :fail

"%PYTHON_BIN%" to_txt_align.py
if errorlevel 1 goto :fail
del /q pest.ins 2>nul

set "CREATE_PESTPST_FLAG="
for %%V in (yes y true 1 on) do if /I "%CREATE_PESTPST%"=="%%V" set "CREATE_PESTPST_FLAG=1"
for %%V in (no n false 0 off) do if /I "%CREATE_PESTPST%"=="%%V" set "CREATE_PESTPST_FLAG=0"
if not defined CREATE_PESTPST_FLAG (
  echo ERROR: CREATE_PESTPST must be yes or no ^(true/false/1/0 also accepted^), got "%CREATE_PESTPST%".
  goto :fail
)
if "%CREATE_PESTPST_FLAG%"=="1" (
  del /q pest.pst 2>nul
  "%TSPROC_PROGRAM%" tsprocpest.dat junk.txt
  if errorlevel 1 goto :fail
) else (
  if exist pest.pst move /Y pest.pst temp.pst >nul
  "%TSPROC_PROGRAM%" tsprocpest.dat junk.txt
  if errorlevel 1 goto :fail
  if exist temp.pst move /Y temp.pst pest.pst >nul
  echo will use the existing pest.pst
)

"%PYTHON_BIN%" pest++option.py pest.pst
if errorlevel 1 goto :fail

copy /Y "%MAIN_SPHY%" "%PEST_PATH%\sphy.py" >nul
if errorlevel 1 goto :fail

"%PYTHON_BIN%" "%PARALLEL_PY%" "%PEST_PATH%" "%AGENTS_NUM%" "%PORT_NUMBER%" "%SENDING_JOBS%" "%PARTITION_VALUE%" "%SUBMIT_BACKEND%"
if errorlevel 1 goto :fail

echo.
echo Windows PEST run finished successfully.
popd
set "EXIT_CODE=0"
goto :Finish

:ResolvePath
set "RAW_PATH=%~1"
if "%RAW_PATH%"=="" exit /b 1
set "RAW_PATH=%RAW_PATH:/=\%"
if exist "%RAW_PATH%" (
  for %%I in ("%RAW_PATH%") do set "%~2=%%~fI"
  exit /b 0
)
if exist "%PEST_PATH%\%RAW_PATH%" (
  for %%I in ("%PEST_PATH%\%RAW_PATH%") do set "%~2=%%~fI"
  exit /b 0
)
for %%I in ("%PEST_PATH%\%RAW_PATH%") do set "%~2=%%~fI"
exit /b 0

:ChoosePython
if defined SPHY_PYTHON if exist "%SPHY_PYTHON%" (
  set "PYTHON_BIN=%SPHY_PYTHON%"
  exit /b 0
)
if defined PYTHON if exist "%PYTHON%" (
  set "PYTHON_BIN=%PYTHON%"
  exit /b 0
)
if defined CONDA_PREFIX if exist "%CONDA_PREFIX%\python.exe" (
  set "PYTHON_BIN=%CONDA_PREFIX%\python.exe"
  exit /b 0
)
if exist "%SPHY_PATH%\..\_env\python.exe" (
  for %%I in ("%SPHY_PATH%\..\_env\python.exe") do set "PYTHON_BIN=%%~fI"
  exit /b 0
)
for /f "delims=" %%P in ('where python 2^>nul') do (
  set "PYTHON_BIN=%%P"
  exit /b 0
)
echo ERROR: Python was not found. Set PYTHON or SPHY_PYTHON to a Windows Python with SPHY dependencies.
exit /b 1

:ConfigurePythonEnvironment
for %%I in ("%PYTHON_BIN%") do set "PYTHON_HOME=%%~dpI"
set "PATH=%PYTHON_HOME%;%PYTHON_HOME%Library\bin;%PYTHON_HOME%Scripts;%PATH%"
set "PYTHONNOUSERSITE=1"
if exist "%PYTHON_HOME%Library\share\gdal" set "GDAL_DATA=%PYTHON_HOME%Library\share\gdal"
if exist "%PYTHON_HOME%Library\share\proj" set "PROJ_LIB=%PYTHON_HOME%Library\share\proj"
exit /b 0

:PatchTsprocModelCommand
if not exist run_model.cmd (
  echo ERROR: run_model.cmd not found in "%PEST_PATH%"
  exit /b 1
)
if not exist run_model.py (
  echo ERROR: run_model.py not found in "%PEST_PATH%"
  exit /b 1
)
"%PYTHON_BIN%" -c "from pathlib import Path; p=Path('tsprocpest.dat'); s=p.read_text(); s=s.replace('MODEL_COMMAND_LINE ./run_model-linux.sh','MODEL_COMMAND_LINE run_model.cmd'); p.write_text(s)"
exit /b %ERRORLEVEL%

:ResolveTsproc
if defined TSPROC_BIN if exist "%TSPROC_BIN%" (
  set "TSPROC_PROGRAM=%TSPROC_BIN%"
  exit /b 0
)
if exist "%PEST_PATH%\tsproc_windows64.exe" (
  set "TSPROC_PROGRAM=%PEST_PATH%\tsproc_windows64.exe"
  exit /b 0
)
if exist "%PEST_PATH%\tsproc_windows32.exe" (
  set "TSPROC_PROGRAM=%PEST_PATH%\tsproc_windows32.exe"
  exit /b 0
)
echo ERROR: tsproc_windows64.exe or tsproc_windows32.exe was not found.
exit /b 1

:fail
echo.
echo ERROR: Windows PEST run failed.
popd
set "EXIT_CODE=1"
goto :Finish

:fail_no_popd
echo.
echo ERROR: Windows PEST run failed before entering the script folder.
set "EXIT_CODE=1"
goto :Finish

:Finish
if /I not "%HYDRO2GO_SUPPRESS_PEST_PAUSE%"=="1" (
  echo.
  pause
)
exit /b %EXIT_CODE%
