@echo off
setlocal EnableExtensions

rem Clean only the generated Run_calibration* directory that contains this script.
rem This script intentionally refuses to run from source templates or unrelated
rem directories because it removes almost everything except the keep list below.

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"
for %%I in ("%SCRIPT_DIR%") do set "SCRIPT_DIR=%%~fI"
for %%I in ("%SCRIPT_DIR%") do set "SCRIPT_DIR_NAME=%%~nxI"

if /I not "%SCRIPT_DIR_NAME:~0,15%"=="Run_calibration" (
  echo Refusing to clean: clean-windows.cmd must be inside a generated Run_calibration* directory.
  echo Resolved script directory: "%SCRIPT_DIR%"
  echo Copy or run this script from the generated Run_calibration or Run_calibration_* folder only.
  goto :fail
)

if not exist "%SCRIPT_DIR%\run_calibration-windows.cmd" (
  echo Refusing to clean: "%SCRIPT_DIR%" does not look like a generated Windows Run_calibration directory.
  echo Expected run_calibration-windows.cmd.
  goto :fail
)
if not exist "%SCRIPT_DIR%\pest++option.py" (
  echo Refusing to clean: "%SCRIPT_DIR%" does not look like a generated Run_calibration directory.
  echo Expected pest++option.py.
  goto :fail
)

echo This will clean the Run_calibration* folder below and keep only required files:
echo %SCRIPT_DIR%
echo The following items will be DELETED (everything except the names in clean_keep_list.txt):
set "CLEAN_ROOT=%SCRIPT_DIR%"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$root=[System.IO.Path]::GetFullPath($env:CLEAN_ROOT);" ^
  "$keepFile=Join-Path $root 'clean_keep_list.txt'; if(-not (Test-Path -LiteralPath $keepFile)){throw ('Refusing to clean: missing '+$keepFile)};" ^
  "$keep=@(Get-Content -LiteralPath $keepFile | ForEach-Object { $_.Trim() } | Where-Object { $_ -and -not $_.StartsWith('#') }); if($keep.Count -eq 0){throw ('Refusing to clean: empty '+$keepFile)};" ^
  "Get-ChildItem -LiteralPath $root -Force | Where-Object { $n=$_.Name; -not ($keep | Where-Object { $n -like $_ }) } | ForEach-Object { Write-Host ('  '+$_.Name) }"
if errorlevel 1 goto :fail
set "HAS_SMART_TUNE_STATE="
if exist "%SCRIPT_DIR%\smart_tune_state.json" set "HAS_SMART_TUNE_STATE=1"
if exist "%SCRIPT_DIR%\smart_tune_transaction.json" set "HAS_SMART_TUNE_STATE=1"
if defined HAS_SMART_TUNE_STATE echo Smart Tune state found: the original observation weights ^(standard_global.tpl, tsprocpest.dat^) and parameter.csv initials are restored before it is deleted.
set /p "ANSWER=Type yes to continue: "
if /I not "%ANSWER%"=="yes" (
  echo Cleanup aborted.
  goto :success
)

rem Refuse cleanup until this project's recorded Slurm jobs have stopped.
if not exist "%SCRIPT_DIR%\submission_manifest.json" goto :slurm_checked
call :ChoosePython
if not defined PYTHON_BIN (
  echo Refusing to clean: Python is required to check the Slurm submission manifest.
  goto :fail
)
"%PYTHON_BIN%" "%SCRIPT_DIR%\calibration_cleanup.py" --pest-path "%SCRIPT_DIR%"
if errorlevel 1 goto :fail
:slurm_checked

rem A clean must give a truly fresh calibration. Smart Tune changes the observation
rem weights (standard_global.tpl AND tsprocpest.dat) and the parameter.csv initials,
rem and this script keeps those files. Put the originals recorded in the Smart Tune
rem state back before the state is deleted, or refuse without deleting anything.
if not defined HAS_SMART_TUNE_STATE goto :smart_tune_restored
call :ChoosePython
if not defined PYTHON_BIN (
  echo Refusing to clean: a Smart Tune state exists but Python was not found to restore the original weights and parameter initials. Set PYTHON or SPHY_PYTHON.
  goto :fail
)
rem --message prints what restore-base actually did (or why it failed).
"%PYTHON_BIN%" "%SCRIPT_DIR%\smart_tune_weight.py" restore-base --pest-path "%SCRIPT_DIR%" --message
if not errorlevel 1 goto :smart_tune_restored
set "KEEP_TUNED="
for %%V in (yes true 1) do if /I "%SMART_TUNE_CLEAN_KEEP_TUNED%"=="%%V" set "KEEP_TUNED=1"
if defined KEEP_TUNED (
  echo WARNING: SMART_TUNE_CLEAN_KEEP_TUNED=%SMART_TUNE_CLEAN_KEEP_TUNED%: cleaning anyway; standard_global.tpl, tsprocpest.dat and parameter.csv keep the Smart Tune weights and initials.
  goto :smart_tune_restored
)
echo Refusing to clean: the original ^(pre-Smart-Tune^) inputs could not be restored ^(see the error above^). Nothing was deleted and no process was stopped.
echo Set SMART_TUNE_CLEAN_KEEP_TUNED=yes to clean anyway and keep the tuned weights and initials.
goto :fail

:smart_tune_restored

set "CLEAN_ROOT=%SCRIPT_DIR%"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop';" ^
  "$root=[System.IO.Path]::GetFullPath($env:CLEAN_ROOT);" ^
  "if(-not (Split-Path -Leaf $root).StartsWith('Run_calibration')){throw 'Refusing to clean outside Run_calibration*: '+$root};" ^
  "$keepFile=Join-Path $root 'clean_keep_list.txt'; if(-not (Test-Path -LiteralPath $keepFile)){throw ('Refusing to clean: missing '+$keepFile)};" ^
  "$keep=@(Get-Content -LiteralPath $keepFile | ForEach-Object { $_.Trim() } | Where-Object { $_ -and -not $_.StartsWith('#') }); if($keep.Count -eq 0){throw ('Refusing to clean: empty '+$keepFile)};" ^
  "$procs=Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($root) -and ($_.Name -match '^(pestpp|python|pythonw)') };" ^
  "foreach($proc in $procs){ Write-Host ('Stopping process ID: '+$proc.ProcessId+' '+$proc.Name); Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue };" ^
  "Get-ChildItem -LiteralPath $root -Force | Where-Object { $n=$_.Name; -not ($keep | Where-Object { $n -like $_ }) } | Remove-Item -Recurse -Force"

if errorlevel 1 goto :fail
echo Cleanup complete.
call :OfferSimuFilesCleanup
goto :success

:OfferSimuFilesCleanup
rem Saved per-run outputs of this Run_calibration (Runmodel\calibration_simu_files\<Run_calibration>) are outside
rem the folder, can be large and are only deleted on request (env PEST_CLEAN_SIMU_FILES=yes|no
rem answers without asking).
for %%I in ("%SCRIPT_DIR%\..") do set "RUNMODEL_DIR=%%~fI"
set "SIMU_FILES_DIR=%RUNMODEL_DIR%\calibration_simu_files\%SCRIPT_DIR_NAME%"
if not exist "%SIMU_FILES_DIR%\" exit /b 0
set "SIMU_ANSWER=%PEST_CLEAN_SIMU_FILES%"
if not defined SIMU_ANSWER (
  echo Saved per-run outputs of this Run_calibration exist: "%SIMU_FILES_DIR%"
  set /p "SIMU_ANSWER=Delete them too? They are only needed to inspect old rows of calibration_run_report.csv. Type yes to delete, anything else keeps them: "
)
set "DELETE_SIMU="
for %%V in (yes true 1) do if /I "%SIMU_ANSWER%"=="%%V" set "DELETE_SIMU=1"
if defined DELETE_SIMU (
  rmdir /s /q "%SIMU_FILES_DIR%"
  echo Deleted "%SIMU_FILES_DIR%".
) else (
  echo Kept "%SIMU_FILES_DIR%".
)
exit /b 0

:ChoosePython
rem Same lookup order as run_calibration-windows.cmd: SPHY_PYTHON, PYTHON, CONDA_PREFIX,
rem the portable package environment (Runmodel\..\_env), then python on PATH.
set "PYTHON_BIN="
if defined SPHY_PYTHON if exist "%SPHY_PYTHON%" set "PYTHON_BIN=%SPHY_PYTHON%"
if not defined PYTHON_BIN if defined PYTHON if exist "%PYTHON%" set "PYTHON_BIN=%PYTHON%"
if not defined PYTHON_BIN if defined CONDA_PREFIX if exist "%CONDA_PREFIX%\python.exe" set "PYTHON_BIN=%CONDA_PREFIX%\python.exe"
if not defined PYTHON_BIN if exist "%SCRIPT_DIR%\..\..\_env\python.exe" for %%I in ("%SCRIPT_DIR%\..\..\_env\python.exe") do set "PYTHON_BIN=%%~fI"
if not defined PYTHON_BIN for /f "delims=" %%P in ('where python 2^>nul') do if not defined PYTHON_BIN set "PYTHON_BIN=%%P"
exit /b 0

:fail
echo.
echo ERROR: Cleanup failed.
set "EXIT_CODE=1"
goto :finish

:success
set "EXIT_CODE=0"
goto :finish

:finish
if /I not "%HYDRO2GO_SUPPRESS_CLEAN_PAUSE%"=="1" (
  echo.
  pause
)
exit /b %EXIT_CODE%
