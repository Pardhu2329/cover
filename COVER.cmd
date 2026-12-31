@echo off
cd /d "%~dp0"
where cover >nul 2>nul
if %errorlevel%==0 (
  cover app --db "%~dp0cover.db"
) else (
  python -m cover.cli app --db "%~dp0cover.db"
)
