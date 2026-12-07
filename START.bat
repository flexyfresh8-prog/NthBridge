@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
title NthBridge setup
cd /d "%~dp0"

set "VENV=.venv"
set "PYEXE=%CD%\.venv\Scripts\python.exe"
set "TRANSPORT=usb:8087:0026"
set "LOGFILE=%TEMP%\nthbridge-start.log"
set "NO_LAUNCH="
set "FAILED="
set "STAGE=startup"
set "HCI_VERBOSE="
set "PYBASE="
set "HAVE_CURL="
set "HAVE_PS="
set "HAVE_WINGET="
set "HAVE_PY="
set "HAVE_PY3="
set "PYLAUNCH="
set "PYPATH="

rem -- "setup" stops before launch; "build" only compiles the capture DLL.
set "BUILD_ONLY="
for %%A in (%*) do if /i "%%~A"=="--verbose" set "HCI_VERBOSE=--verbose"
if /i "%~1"=="setup" set "NO_LAUNCH=1"
if /i "%~1"=="build" (
    set "BUILD_ONLY=1"
    set "NO_LAUNCH=1"
)

echo.
echo   NthBridge - laptop as a native Bluetooth keyboard and mouse for iPad
echo   -----------------------------------------------------------------
echo   This script sets the machine up end to end: it installs Python when it
echo   is missing, builds an isolated environment, installs pinned packages,
echo   compiles the native input module and checks the Bluetooth controller.
echo   It never installs, replaces or removes a Bluetooth driver.
echo.
echo   Log: %LOGFILE%
echo.
> "%LOGFILE%" echo NthBridge start log

if not exist "main.py" (
    echo   [error] main.py is missing. Run START.bat from the NthBridge folder.
    echo.
    pause
    exit /b 1
)

rem ===========================================================================
rem  STAGE 1 - environment preflight
rem ===========================================================================
call :preflight
if defined FAILED goto :halt

rem ===========================================================================
rem  STAGE 2 - find or install Python
rem ===========================================================================
call :stage_python
if defined FAILED goto :halt

rem ===========================================================================
rem  STAGE 3 - isolated environment
rem ===========================================================================
call :stage_venv
if defined FAILED goto :halt

rem ===========================================================================
rem  STAGE 4 - pinned dependencies
rem ===========================================================================
call :stage_deps
if defined FAILED goto :halt

rem ===========================================================================
rem  STAGE 5 - capture module status. Nothing is compiled unless "build" was
rem  asked for: this script runs the app, it does not package anything.
rem ===========================================================================
call :stage_native
if defined FAILED goto :halt
if defined BUILD_ONLY (
    call :stage_native_build
    if defined FAILED goto :halt
)

rem ===========================================================================
rem  STAGE 6 - HID descriptor and Bluetooth controller
rem ===========================================================================
call :stage_link
if defined FAILED goto :halt

if defined NO_LAUNCH goto :ready

rem ===========================================================================
rem  RUN - launch the app every time, from .venv, no packaging step
rem ===========================================================================
call :stage_launch
if defined FAILED goto :halt
exit /b 0


rem ---------------------------------------------------------------------------
rem  Preflight: operating system, architecture, and what is available to use.
rem ---------------------------------------------------------------------------
:preflight
echo [1/6] Checking this machine ...
set "STAGE=preflight"

set "WINVER=unknown"
for /f "tokens=*" %%A in ('ver') do set "WINVER=%%A"
set "ARCH=%PROCESSOR_ARCHITECTURE%"
if not defined ARCH set "ARCH=unknown"
echo        !WINVER!
echo        Architecture: %ARCH%
>> "%LOGFILE%" echo [preflight] version=!WINVER! arch=%ARCH% cwd=%CD%

echo !WINVER! | findstr /c:"10.0" >nul
if errorlevel 1 (
    echo        [warn] This does not look like Windows 10 or 11.
    echo               NthBridge needs Windows 10 1803 or newer.
)

echo %ARCH% | findstr /i /c:"64" >nul
if errorlevel 1 (
    echo        [error] A 64-bit version of Windows is required.
    echo                Found: %ARCH%
    set "FAILED=1"
    goto :eof
)

rem -- Write access: the environment, build output and cache all live here.
echo. > "%CD%\.nthbridge_write_test" 2>nul
if not exist "%CD%\.nthbridge_write_test" (
    echo        [error] This folder is not writable.
    echo                Move NthBridge into your own user folder, for example
    echo                Documents\NthBridge, and run START.bat again.
    set "FAILED=1"
    goto :eof
)
del "%CD%\.nthbridge_write_test" >nul 2>nul
echo        Folder is writable

rem -- Free space. Roughly 2 GB covers the environment plus the pip cache.
set "FREEGB="
for /f "usebackq delims=" %%A in (`powershell -NoProfile -Command "try { [int]((Get-Item -LiteralPath '%CD%').PSDrive.Free / 1GB) } catch { }" 2^>nul`) do set "FREEGB=%%A"
if not defined FREEGB (
    echo        Free space: unavailable
) else (
    echo !FREEGB! | findstr /r "^[0-9][0-9]*$" >nul
    if errorlevel 1 (
        echo        Free space: unavailable
    ) else (
        echo        Free space on this drive: !FREEGB! GB
        if !FREEGB! LSS 2 (
            echo        [warn] Under 2 GB free. The environment and the pip
            echo               cache may not fit.
        )
    )
)

rem -- Helpers used later for downloading and for asking questions.
where curl >nul 2>nul
if not errorlevel 1 (
    set "HAVE_CURL=1"
    echo        curl: available
) else (
    echo        curl: not found
)

where powershell >nul 2>nul
if not errorlevel 1 (
    set "HAVE_PS=1"
    echo        powershell: available
) else (
    echo        powershell: not found
)

where winget >nul 2>nul
if not errorlevel 1 (
    set "HAVE_WINGET=1"
    echo        winget: available
) else (
    echo        winget: not found
)

rem -- Resolve interpreters on PATH to full paths. The python.exe in
rem    WindowsApps is a Store stub: running it opens the Store instead of an
rem    interpreter, so any candidate inside WindowsApps is ignored.
for /f "delims=" %%A in ('where py 2^>nul') do set "PYLAUNCH=%%A"
for /f "delims=" %%A in ('where python 2^>nul') do set "PYPATH=%%A"
if defined PYPATH (
    echo !PYPATH! | findstr /i /c:"WindowsApps" >nul
    if not errorlevel 1 set "PYPATH="
)
if defined PYLAUNCH (
    echo !PYLAUNCH! | findstr /i /c:"WindowsApps" >nul
    if not errorlevel 1 set "PYLAUNCH="
)
if defined PYPATH set "HAVE_PY=1"
if defined PYLAUNCH echo        Python launcher: available

rem -- The Bluetooth service is informational: a healthy radio that Windows is
rem    holding is the most common reason direct HCI fails later.
sc query bthserv >nul 2>nul
if errorlevel 1 (
    echo        Bluetooth service: not present
) else (
    echo        Bluetooth service: present
)
echo.
goto :eof


rem ---------------------------------------------------------------------------
rem  Locate a usable interpreter: 64-bit, Python 3.11 through 3.13, because the
rem  pinned wheels are published for those versions.
rem ---------------------------------------------------------------------------
:stage_python
echo [2/6] Looking for Python 3.11 - 3.13 ...
set "STAGE=python"

if defined PYLAUNCH (
    call :try_py "!PYLAUNCH!" -3.12
    if defined PYBASE goto :python_found
    call :try_py "!PYLAUNCH!" -3.13
    if defined PYBASE goto :python_found
    call :try_py "!PYLAUNCH!" -3.11
    if defined PYBASE goto :python_found
    call :try_py "!PYLAUNCH!" -3.10
    if defined PYBASE goto :python_found
)

call :try_py "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if defined PYBASE goto :python_found
call :try_py "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if defined PYBASE goto :python_found
call :try_py "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if defined PYBASE goto :python_found
call :try_py "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
if defined PYBASE goto :python_found
call :try_py "%ProgramFiles%\Python312\python.exe"
if defined PYBASE goto :python_found
call :try_py "%ProgramFiles%\Python311\python.exe"
if defined PYBASE goto :python_found
call :try_py "%ProgramFiles%\Python313\python.exe"
if defined PYBASE goto :python_found

if defined PYPATH call :try_py "!PYPATH!"
if defined PYBASE goto :python_found

echo        No usable Python found. Installing it now.
echo.
call :install_python
if not defined PYBASE (
    echo.
    echo        [error] Python could not be installed automatically.
    echo                Install Python 3.12 from https://www.python.org/downloads/
    echo                and tick "Add python.exe to PATH" in the installer,
    echo                then run START.bat again.
    set "FAILED=1"
    goto :eof
)

:python_found
if not defined PYBASE (
    set "FAILED=1"
    goto :eof
)
>> "%LOGFILE%" echo [python] base=%PYBASE%
echo        Using: %PYBASE%
%PYBASE% -c "import sys; print('        Version: %d.%d.%d (%d-bit)' % (sys.version_info[0], sys.version_info[1], sys.version_info[2], 64 if sys.maxsize > 2**32 else 32))" 2>nul
echo.
goto :eof

rem -- %1 is a quoted executable, %2 an optional version selector such as
rem    -3.12 for the py launcher. Succeeds only for a 64-bit interpreter
rem    between Python 3.11 and 3.13. PYBASE is stored as a command prefix.
:try_py
if "%~1"=="" exit /b 1
"%~1" %~2 -c "import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] < (3,14) and sys.maxsize > 2**32 else 1)" >nul 2>nul
if errorlevel 1 exit /b 1
set "PYBASE="%~1" %~2"
exit /b 0


rem ---------------------------------------------------------------------------
rem  Install Python: winget first, the official installer as a fallback.
rem ---------------------------------------------------------------------------
:install_python
set "STAGE=install_python"
if "%ARCH%"=="x86" (
    echo        [warn] 32-bit Windows has no supported installer. Skipping.
    goto :eof
)
if "%ARCH%"=="ARM64" (
    set "PYARCH=arm64"
) else (
    set "PYARCH=amd64"
)
set "PYVER=3.12.10"
set "PYURL=https://www.python.org/ftp/python/%PYVER%/python-%PYVER%-%PYARCH%.exe"
set "INSTALLER=%TEMP%\nthbridge-python-%PYVER%.exe"

if defined HAVE_WINGET (
    echo        Trying winget ...
    winget install --id Python.Python.3.12 -e --source winget --scope user --accept-package-agreements --accept-source-agreements --disable-interactivity >> "%LOGFILE%" 2>&1
    call :try_py "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    if defined PYBASE (
        echo        Installed with winget
        goto :install_done
    )
    echo        winget did not provide an interpreter, falling back to the installer
)

if not exist "%INSTALLER%" (
    echo        Downloading %PYURL%
    if defined HAVE_CURL (
        curl -L --fail --retry 3 --silent --show-error -o "%INSTALLER%" "%PYURL%" >> "%LOGFILE%" 2>&1
    ) else (
        if defined HAVE_PS powershell -NoProfile -ExecutionPolicy Bypass -Command "Invoke-WebRequest -UseBasicParsing -Uri '%PYURL%' -OutFile '%INSTALLER%'" >> "%LOGFILE%" 2>&1
    )
)

if not exist "%INSTALLER%" (
    echo        [warn] The installer could not be downloaded.
    goto :eof
)
set "INSTALLER_SIZE="
for %%A in ("%INSTALLER%") do set "INSTALLER_SIZE=%%~zA"
if defined INSTALLER_SIZE if !INSTALLER_SIZE! LSS 10000000 (
    echo        [warn] The downloaded installer looks truncated. Discarding it.
    del "%INSTALLER%" >nul 2>nul
    goto :eof
)

echo        Running the official installer, about a minute ...
echo        A User Account Control prompt may appear.
"%INSTALLER%" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_test=0 Include_pip=1 Shortcuts=0 >> "%LOGFILE%" 2>&1
call :try_py "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PYBASE (
    echo        [warn] The installer finished but no interpreter was found.
    goto :eof
)
echo        Installed from python.org
set "PATH=%LOCALAPPDATA%\Programs\Python\Python312;%LOCALAPPDATA%\Programs\Python\Python312\Scripts;!PATH!"

:install_done
goto :eof


rem ---------------------------------------------------------------------------
rem  Isolated environment. Rebuilt automatically when it is missing, broken or
rem  built from the wrong Python, so a half-finished run is never fatal.
rem ---------------------------------------------------------------------------
:stage_venv
echo [3/6] Preparing the isolated environment ...
set "STAGE=venv"

if exist "%PYEXE%" (
    "%PYEXE%" -c "import sys" >nul 2>nul
    if errorlevel 1 (
        echo        Existing environment is broken, rebuilding it
        rmdir /s /q "%VENV%" >nul 2>nul
    )
)

if exist "%PYEXE%" (
    "%PYEXE%" -c "import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] < (3,14) and sys.maxsize > 2**32 else 1)" >nul 2>nul
    if errorlevel 1 (
        echo        Existing environment uses an unsupported Python, rebuilding it
        rmdir /s /q "%VENV%" >nul 2>nul
    )
)

if not exist "%PYEXE%" (
    echo        Creating %VENV% ...
    %PYBASE% -m venv "%VENV%" >> "%LOGFILE%" 2>&1
    if errorlevel 1 (
        echo        [error] Could not create the virtual environment.
        echo                Check that this folder is writable and that Python's venv
        echo                module is present. Full output: %LOGFILE%
        set "FAILED=1"
        goto :eof
    )
) else (
    echo        Reusing %VENV%
)

if not exist "%PYEXE%" (
    echo        [error] The environment was created but python.exe is missing.
    set "FAILED=1"
    goto :eof
)
echo.
goto :eof


rem ---------------------------------------------------------------------------
rem  Pinned dependencies. Installed only when the installed set differs, then
rem  verified by the app's own check rather than trusting pip's exit code.
rem ---------------------------------------------------------------------------
:stage_deps
echo [4/6] Checking dependencies ...
set "STAGE=deps"

"%PYEXE%" -m pip --version >nul 2>nul
if errorlevel 1 (
    echo        pip is missing, bootstrapping it
    "%PYEXE%" -m ensurepip --upgrade >> "%LOGFILE%" 2>&1
    if errorlevel 1 (
        echo        [error] Could not bootstrap pip in %VENV%.
        echo                Delete the .venv folder and run START.bat again.
        set "FAILED=1"
        goto :eof
    )
)

"%PYEXE%" tools\check_deps.py --quiet >nul 2>nul
if errorlevel 1 (
    echo        Installing pinned packages, the slow step on a first run ...
    "%PYEXE%" -m pip install --disable-pip-version-check --no-input --upgrade pip >> "%LOGFILE%" 2>&1
    "%PYEXE%" -m pip install --disable-pip-version-check --no-input -r requirements.txt >> "%LOGFILE%" 2>&1
    if errorlevel 1 (
        echo        First attempt failed, retrying once without the cache ...
        "%PYEXE%" -m pip install --disable-pip-version-check --no-input --no-cache-dir -r requirements.txt >> "%LOGFILE%" 2>&1
    )
    "%PYEXE%" tools\check_deps.py --quiet >nul 2>nul
    if errorlevel 1 (
        echo        [error] Dependencies are still incomplete.
        echo                The full pip output is in %LOGFILE%
        echo.
        echo                Common causes:
        echo                  - no network access right now
        echo                  - a proxy or firewall blocking pypi.org
        echo                  - Python built for a different architecture
        echo.
        echo                Wheels are cached in !LOCALAPPDATA!\pip\Cache, so a
        echo                successful run works offline afterwards.
        set "FAILED=1"
        goto :eof
    )
    echo        Dependencies installed
) else (
    echo        Pinned versions already satisfied
)
echo.
goto :eof


rem ---------------------------------------------------------------------------
rem  Capture module status. This never compiles anything: the script's job is to
rem  run main.py, not to produce binaries. If a capture DLL was built earlier it
rem  is used; otherwise the app loads the ctypes backend and says so.
rem ---------------------------------------------------------------------------
:stage_native
echo [5/6] Checking the capture module ...
set "STAGE=capture"

"%PYEXE%" tools\build_native.py --check >nul 2>nul
if errorlevel 1 (
    echo        No compiled capture module, using the ctypes backend
    echo        This is a normal run. To add the native one later:
    echo          START.bat build
) else (
    echo        Compiled capture module found, verifying it loads ...
    "%PYEXE%" tools\verify_native.py >nul 2>nul
    if errorlevel 1 (
        echo        [warn] The DLL exists but did not load; using the ctypes backend
    ) else (
        echo        Native capture module loads correctly
    )
)
echo.
goto :eof


rem ---------------------------------------------------------------------------
rem  Optional: compile the capture DLL. Only reached from "START.bat build".
rem  A missing compiler is not fatal, the ctypes backend covers it.
rem ---------------------------------------------------------------------------
:stage_native_build
set "STAGE=native_build"
echo        Compiling the native capture module ...

"%PYEXE%" tools\build_native.py --force >> "%LOGFILE%" 2>&1
if not errorlevel 1 (
    echo        Native module ready
    echo.
    goto :eof
)

echo        No usable C++ compiler was found.
echo        MinGW-w64 is enough for this module: about 250 MB, no administrator
echo        approval, and it does not touch anything else on the machine.
if not defined HAVE_WINGET goto :native_hint
choice /C YN /N /T 40 /D Y /M "        Install MinGW-w64 now? [Y/N] "
if errorlevel 2 goto :native_hint
echo        Installing BrechtSanders.WinLibs.POSIX.UCRT ...
winget install --id BrechtSanders.WinLibs.POSIX.UCRT -e --source winget --accept-package-agreements --accept-source-agreements --disable-interactivity >> "%LOGFILE%" 2>&1
echo        Rebuilding ...
"%PYEXE%" tools\build_native.py --force >> "%LOGFILE%" 2>&1
if errorlevel 1 (
    echo        [warn] The build still failed. Details: %LOGFILE%
    echo               Visual Studio Build Tools also work, at about 3 GB:
    echo                 winget install --id Microsoft.VisualStudio.2022.BuildTools -e --override "--quiet --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
    echo               Then run: START.bat build
) else (
    echo        Native module ready
    goto :eof
)

rem -- Reached only when the explicit build did not produce a module.
:native_hint
set "FAILED=1"
echo.
goto :eof


rem ---------------------------------------------------------------------------
rem  HID descriptor sanity plus the real controller handshake. This never
rem  touches the driver: WinUSB is already bound on this machine.
rem ---------------------------------------------------------------------------
:stage_link
echo [6/6] Checking the HID descriptor and Bluetooth controller ...
set "STAGE=link"

"%PYEXE%" tools\validate_hid.py >> "%LOGFILE%" 2>&1
if errorlevel 1 (
    echo        [error] The HID descriptor failed validation.
    echo                That is a bug, not a configuration problem. Details:
    echo                %LOGFILE%
    set "FAILED=1"
    goto :eof
)
echo        HID descriptor is valid

"%PYEXE%" tools\hci_probe.py --transport %TRANSPORT% %HCI_VERBOSE%
rem Exit code 5 means WinUSB opened, but controller initialization did not
rem complete. Keep this separate from a driver-binding failure: do not
rem reinstall or replace WinUSB.
if errorlevel 5 (
    echo.
    echo        [error] Controller initialization failed after WinUSB opened.
    echo                The probe message above identifies the failed command
    echo                or state. Do not reinstall or replace the driver.
    echo                If the error says the AX201 firmware file is missing,
    echo                download it to user data with:
    echo                 "%PYEXE%" -m bumble.tools.intel_fw_download --single ibt-19-0-4
    echo                Then run START.bat again. No administrator rights or
    echo                driver changes are needed. Run START.bat --verbose to
    echo                include the summarized HCI command trace next time.
    choice /C YN /N /T 45 /D Y /M "        Open NthBridge anyway? [Y/N] "
    if errorlevel 2 (
        set "FAILED=1"
        goto :eof
    )
    goto :stage_link_continue
)
rem Exit code 4 means the radio answered but the installed Bumble does
rem not provide the API NthBridge calls. That is a Python package
rem mismatch: no driver, binding or radio change is involved.
if errorlevel 4 (
    echo.
    echo        [error] Bumble is not the version NthBridge expects.
    echo                The controller answered, so the WinUSB binding is
    echo                fine. Do not reinstall or replace any driver.
    echo                The probe above names the missing attribute.
    echo                Run "START.bat setup" to install the pinned version
    echo                from requirements.txt.
    echo                Details: %LOGFILE%
    set "FAILED=1"
    goto :eof
)
if errorlevel 1 (
    echo.
    echo        [warn] Direct HCI communication is not available right now.
    echo               NthBridge can still open so you can inspect settings,
    echo               but pairing will not work until the controller answers.
    echo.
    echo               Usual causes, in order:
    echo                 1. Windows Bluetooth is on and holding the controller.
    echo                    Turn the radio off, then try again.
    echo                 2. Another copy of NthBridge is still running.
    echo                 3. The device is not bound to WinUSB. Do not reinstall
    echo                    the driver blindly: see docs\DRIVER_RESTORE.md,
    echo                    section "Re-checking the WinUSB binding".
    echo.
    echo               Raw comparison command:
    echo                 %VENV%\Scripts\bumble-controller-info %TRANSPORT%
    echo.
    choice /C YN /N /T 45 /D Y /M "        Open NthBridge anyway? [Y/N] "
    if errorlevel 2 (
        set "FAILED=1"
        goto :eof
    )
)
:stage_link_continue
echo.
goto :eof


rem ---------------------------------------------------------------------------
rem  Launch. The engine runs on its own thread and the window appears first, so
rem  connecting never looks like a hang.
rem ---------------------------------------------------------------------------
:stage_launch
echo Starting NthBridge ...
set "STAGE=launch"

"%PYEXE%" -c "import PySide6, bumble, psutil" >nul 2>nul
if errorlevel 1 (
    echo        [error] The installed packages cannot be imported.
    echo                Run "START.bat setup" to repair the environment.
    set "FAILED=1"
    goto :eof
)

echo.
echo   Emergency shortcut: Ctrl + Alt + Q restores local keyboard and mouse.
echo   Closing this window closes NthBridge and releases every held key.
echo.
"%PYEXE%" main.py %*
set "APP_RC=!ERRORLEVEL!"
if not "!APP_RC!"=="0" (
    echo.
    echo        [error] NthBridge exited with code !APP_RC!
    echo                Log: !APPDATA!\NthBridge\logs\nthbridge.log
    set "FAILED=1"
    goto :eof
)
echo NthBridge closed.
goto :eof


:ready
echo.
echo   Finished. Nothing was launched.
echo   Run START.bat without arguments to start NthBridge.
echo.
goto :eof

:halt
echo.
echo   Stopped at stage: %STAGE%
echo   Full output: %LOGFILE%
echo.
pause
exit /b 1
