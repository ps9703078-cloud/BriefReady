@echo off
cd /d "%~dp0"
py -m pip install -r requirements.txt
if not exist .env (
  copy .env.example .env >nul
  echo A new .env file was created. Add your Gemini API key, then run this file again.
  pause
  exit /b 1
)
py app.py
pause
