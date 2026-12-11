@echo off
rem Hydro2Go launcher for Windows: double-click this file.
rem
rem It prepares the Python runtime once, shared by every Hydro2Go package of
rem this user (%LOCALAPPDATA%\Hydro2Go\runtime, or HYDRO2GO_HOME), and then
rem hands over to model\hydro2go.py (menu: model run, calibration, course
rem notebooks). Arguments are passed on, e.g. "Run-Windows.bat run". The
rem runtime file named in model\runtime.env is downloaded once and checked
rem with its sha256; put the file next to this one to install without
rem internet. HYDRO2GO_PYTHON skips all of this and uses that python.exe.
setlocal EnableExtensions

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "MODEL=%ROOT%\model"

if not exist "%MODEL%\hydro2go.py" goto :no_core
if not exist "%MODEL%\runtime.env" goto :no_env

set "RUNTIME_VERSION="
set "RUNTIME_BASE_URL="
set "WINDOWS_X64_FILE="
set "WINDOWS_X64_SHA256="
for /f "usebackq eol=# tokens=1,* delims==" %%A in ("%MODEL%\runtime.env") do (
    if /i "%%A"=="RUNTIME_VERSION" set "RUNTIME_VERSION=%%B"
    if /i "%%A"=="RUNTIME_BASE_URL" set "RUNTIME_BASE_URL=%%B"
    if /i "%%A"=="WINDOWS_X64_FILE" set "WINDOWS_X64_FILE=%%B"
    if /i "%%A"=="WINDOWS_X64_SHA256" set "WINDOWS_X64_SHA256=%%B"
)

if defined HYDRO2GO_PYTHON (
    set "PYTHON_BIN=%HYDRO2GO_PYTHON%"
    goto :run
)
if not defined WINDOWS_X64_FILE (
    echo ERROR: No Windows runtime is listed in model\runtime.env.
    echo Set HYDRO2GO_PYTHON to a python.exe that has the SPHY libraries.
    goto :fail
)

if defined HYDRO2GO_HOME (set "BASE=%HYDRO2GO_HOME%") else (set "BASE=%LOCALAPPDATA%\Hydro2Go")
set "RT=%BASE%\runtime\%RUNTIME_VERSION%"
set "PYTHON_BIN=%RT%\python.exe"
if exist "%RT%\.hydro2go-ready" goto :run
if not exist "%BASE%\runtime" mkdir "%BASE%\runtime" || goto :fail

rem One window prepares the runtime; others wait for it.
set "LOCK=%RT%.lock"
set "WAITED="
:lock
mkdir "%LOCK%" 2>nul && goto :locked
if exist "%RT%\.hydro2go-ready" goto :run
if not defined WAITED echo Another window is preparing the runtime. Waiting ... ^(delete %LOCK% if no other window is open^)
set "WAITED=1"
timeout /t 5 /nobreak >nul
goto :lock

:locked
echo ==========================================
echo Preparing the Hydro2Go runtime (first run only)
echo ==========================================
echo Folder: %RT%
set "ARCHIVE="
set "DOWNLOADED="
if exist "%ROOT%\%WINDOWS_X64_FILE%" set "ARCHIVE=%ROOT%\%WINDOWS_X64_FILE%"
if not defined ARCHIVE if exist "%MODEL%\%WINDOWS_X64_FILE%" set "ARCHIVE=%MODEL%\%WINDOWS_X64_FILE%"
if not defined ARCHIVE if exist "%BASE%\runtime\%WINDOWS_X64_FILE%" set "ARCHIVE=%BASE%\runtime\%WINDOWS_X64_FILE%"
if defined ARCHIVE goto :verify
set "ARCHIVE=%BASE%\runtime\%WINDOWS_X64_FILE%"
set "URL=%RUNTIME_BASE_URL%/%RUNTIME_VERSION%/%WINDOWS_X64_FILE%"
echo Downloading %URL%
"%SystemRoot%\System32\curl.exe" -fL --retry 5 --retry-delay 5 -C - -o "%ARCHIVE%.part" "%URL%"
if errorlevel 1 goto :download_failed
move /y "%ARCHIVE%.part" "%ARCHIVE%" >nul
set "DOWNLOADED=1"

:verify
echo Checking the download ...
set "ACTUAL="
for /f "usebackq delims=" %%H in (`powershell -NoProfile -Command "(Get-FileHash -Algorithm SHA256 -LiteralPath $env:ARCHIVE).Hash.ToLower()"`) do set "ACTUAL=%%H"
if /i not "%ACTUAL%"=="%WINDOWS_X64_SHA256%" goto :damaged
echo Unpacking ...
if exist "%RT%" rmdir /s /q "%RT%"
mkdir "%RT%"
"%SystemRoot%\System32\tar.exe" -xf "%ARCHIVE%" -C "%RT%"
if errorlevel 1 goto :unpack_failed
if exist "%RT%\Scripts\conda-unpack.exe" "%RT%\Scripts\conda-unpack.exe"
if errorlevel 1 goto :unpack_failed
"%PYTHON_BIN%" -c "import pcraster, osgeo.gdal, netCDF4, pandas"
if errorlevel 1 goto :broken
type nul > "%RT%\.hydro2go-ready"
if defined DOWNLOADED del /q "%ARCHIVE%"
rmdir "%LOCK%" 2>nul
echo Runtime ready.
echo.

:run
"%PYTHON_BIN%" "%MODEL%\hydro2go.py" %*
set "EXIT_CODE=%ERRORLEVEL%"
if not defined HYDRO2GO_NO_PAUSE pause
exit /b %EXIT_CODE%

:no_core
echo ERROR: model\hydro2go.py was not found. Keep this file next to the model folder.
echo Do not start it from inside the zip file: unzip the whole package first (right-click the zip,
echo Extract All, into a short folder such as C:\Hydro2Go\) and start Run-Windows.bat there.
goto :fail

:no_env
echo ERROR: model\runtime.env was not found.
goto :fail

:download_failed
echo.
echo ERROR: Download failed. Check the internet connection and run again (the download resumes).
echo You can also download %URL%
echo yourself and put it next to this file.
goto :unlock_fail

:damaged
echo ERROR: The runtime file is damaged (sha256 mismatch): %ARCHIVE%
if defined DOWNLOADED del /q "%ARCHIVE%"
echo Run again to download it again.
goto :unlock_fail

:unpack_failed
echo ERROR: Could not unpack %ARCHIVE% into %RT%
goto :unlock_fail

:broken
echo ERROR: The runtime in %RT% does not work. Delete that folder and run again.
goto :unlock_fail

:unlock_fail
rmdir "%LOCK%" 2>nul
:fail
echo.
if not defined HYDRO2GO_NO_PAUSE pause
exit /b 1
