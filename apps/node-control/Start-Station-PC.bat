@echo off
title Station Node Control - Windows PC Node (12 Blocks)
cd /d "%~dp0"
echo Starting Station Node Control on Windows PC...
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 "%~dp0start_pc.py"
) else (
  python "%~dp0start_pc.py"
)
pause
