@echo off
setlocal
cd /d "%~dp0"
if not exist "prompts_to_generate.txt" (
  copy /y "sample.txt" "prompts_to_generate.txt" >nul
)
start "" notepad.exe "%~dp0prompts_to_generate.txt"
endlocal
