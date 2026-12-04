@echo off
rem Zabra launcher - no console window.
rem Uses the "py -3" launcher when available, otherwise "python" on PATH.
where py >nul 2>&1
if %ERRORLEVEL% EQU 0 (
  start "" /D "%~dp0" py -3 "%~dp0zabra.py"
) else (
  start "" /D "%~dp0" python "%~dp0zabra.py"
)
