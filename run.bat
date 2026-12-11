@echo off
title SN Voice LR
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python install nahi hai. python.org se Python 3.10+ install karein ^(Add to PATH tick karein^).
  pause & exit /b
)
if not exist venv (
  echo Pehli baar setup ho raha hai, internet chahiye...
  python -m venv venv
  call venv\Scripts\activate.bat
  python -m pip install --upgrade pip
  pip install -r requirements.txt
) else (
  call venv\Scripts\activate.bat
  pip install -q -r requirements.txt
)
if not exist .streamlit\secrets.toml (
  copy .streamlit\secrets.toml.example .streamlit\secrets.toml >nul
  echo.
  echo .streamlit\secrets.toml bana diya hai. Notepad mein apni GEMINI_API_KEY daalein.
  notepad .streamlit\secrets.toml
)
streamlit run app.py --server.address 0.0.0.0 --server.port 8501
pause
