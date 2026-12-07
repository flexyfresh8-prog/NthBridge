@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
title NthBridge
cd /d "%~dp0"

set "VENV=.venv"
set "PYEXE=%CD%\%VENV%\Scripts\python.exe"
set "TRANSPORT=usb:8087:0026"

echo.
echo   NthBridge - laptop as a native Bluetooth keyboard and mouse for iPad
echo   ---------------------------------------------------------------
echo.

rem ---------------------------------------------------------------------------
rem 1. Locate a suitable Python interpreter to create the environment with.
rem ---------------------------------------------------------------------------
set "PYBASE="
where py >nul 2>nul
if not errorlevel 1 (
    py -3.12 -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PYBASE=py -3.12"
)
if not defined PYBASE (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 -c "import sys" >nul 2>nul
        if not errorlevel 1 set "PYBASE=py -3"
    )
)
if not defined PYBASE (
    where python >nul 2>nul
    if not errorlevel 1 set "PYBASE=python"
)
if not defined PYBASE (
    echo [X] No Python interpreter found.
    echo     Install Python 3.12 from python.org and enable "Add python.exe to PATH",
    echo     then run START.bat again.
    goto :halt
)

rem ---------------------------------------------------------------------------
rem 2. Create the isolated environment once, then reuse it.
rem ---------------------------------------------------------------------------
if not exist "%PYEXE%" (
    echo [1/5] Creating isolated environment in %VENV% ...
    %PYBASE% -m venv "%VENV%"
    if errorlevel 1 (
        echo [X] Could not create the virtual environment.
        echo     Check that %CD% is writable and that Python's venv module is installed.
        goto :halt
    )
) else (
    echo [1/5] Reusing existing environment in %VENV%
)

"%PYEXE%" -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if errorlevel 1 (
    echo [X] The environment in %VENV% is older than Python 3.10.
    echo     Delete the .venv folder and run START.bat again.
    goto :halt
)

rem ---------------------------------------------------------------------------
rem 3. Install verified, pinned dependencies only when they are missing or differ.
rem    pip's own wheel cache makes a re-run of this step fast.
rem ---------------------------------------------------------------------------
echo [2/5] Checking dependencies ...
"%PYEXE%" tools\check_deps.py --quiet >nul 2>nul
if errorlevel 1 (
    echo        Installing pinned packages from requirements.txt ...
    "%PYEXE%" -m pip install --disable-pip-version-check --no-input --upgrade pip >nul
    "%PYEXE%" -m pip install --disable-pip-version-check --no-input -r requirements.txt
    if errorlevel 1 (
        echo [X] Dependency installation failed. The last pip output above says why.
        echo     If the machine is offline, connect once so the wheels can be cached
        echo     in %%LOCALAPPDATA%%\pip\Cache; later runs work without a network.
        goto :halt
    )
) else (
    echo        Dependencies already satisfied
)

rem ---------------------------------------------------------------------------
rem 4. Build the native input module if a compiler is available. A missing
rem    compiler is not fatal: the application falls back to ctypes Raw Input
rem    and says so in the interface.
rem ---------------------------------------------------------------------------
echo [3/5] Building native input module ...
"%PYEXE%" tools\build_native.py
set "BUILD_RC=%ERRORLEVEL%"
if "%BUILD_RC%"=="0" (
    echo        Native module ready
) else (
    echo        [!] Native module not built ^(code %BUILD_RC%^).
    echo            NthBridge will use the slower ctypes Raw Input fallback.
    echo            Install "Build Tools for Visual Studio" with the C++ workload
    echo            to get the native module; nothing else changes.
)

rem ---------------------------------------------------------------------------
rem 5. Validate the existing WinUSB controller. This never installs or replaces
rem    a driver - WinUSB is already configured on this machine.
rem ---------------------------------------------------------------------------
echo [4/5] Checking the Intel Bluetooth controller on %TRANSPORT% ...
"%PYEXE%" tools\hci_probe.py --transport %TRANSPORT%
if errorlevel 1 (
    echo.
    echo        [!] Direct HCI communication is not available right now.
    echo            NthBridge will start so you can inspect settings, but pairing
    echo            cannot work until the controller answers.
    echo.
    echo            Usual causes, in order:
    echo              1. Windows Bluetooth is enabled and holding the controller.
    echo                 Turn the Windows Bluetooth radio off, then retry.
    echo              2. Another copy of NthBridge is still running.
    echo              3. The device is not bound to WinUSB. Do not reinstall the
    echo                 driver blindly - see docs\DRIVER_RESTORE.md, section
    echo                 "Re-checking the WinUSB binding".
    echo.
    echo            Raw comparison command:
    echo              %VENV%\Scripts\bumble-controller-info %TRANSPORT%
    echo.
    choice /C YN /N /M "Start NthBridge anyway? [Y/N] "
    if errorlevel 2 goto :halt
)

rem ---------------------------------------------------------------------------
rem 6. Launch. The engine starts on its own thread; the window appears first so
rem    connecting never looks like a hang.
rem ---------------------------------------------------------------------------
echo [5/5] Starting NthBridge ...
echo.
echo   Emergency shortcut: Ctrl + Alt + Q restores local keyboard and mouse.
echo   Closing this window closes NthBridge and releases every held key.
echo.
"%PYEXE%" main.py %*
set "APP_RC=%ERRORLEVEL%"
if not "%APP_RC%"=="0" (
    echo.
    echo [X] NthBridge exited with code %APP_RC%.
    echo     Log: %APPDATA%\NthBridge\logs\nthbridge.log
    goto :halt
)
echo NthBridge closed.
goto :eof

:halt
echo.
pause
exit /b 1
