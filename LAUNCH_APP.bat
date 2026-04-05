@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo.
  echo The app is not set up yet.
  echo Run FIRST_RUN_SETUP.bat first.
  echo.
  pause
  exit /b 1
)

if "%OPENAI_API_KEY%"=="" (
  echo.
  echo OPENAI_API_KEY is not set for this session.
  echo Run FIRST_RUN_SETUP.bat to save it to your Windows user environment,
  echo or run SET_API_KEY.bat to update it.
  echo.
)

".venv\Scripts\python.exe" app.py
endlocal
