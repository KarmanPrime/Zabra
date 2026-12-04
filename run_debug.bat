@echo off
rem Zabra with a visible console for troubleshooting.
rem Extra arguments are passed through, e.g. run_debug.bat --selftest
where py >nul 2>&1
if %ERRORLEVEL% EQU 0 (
  py -3 "%~dp0zabra.py" %*
) else (
  python "%~dp0zabra.py" %*
)
echo.
pause
