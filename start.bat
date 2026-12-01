@echo off
title AutoClipping — AI Gaming Auto-Clipper
echo ============================================
echo   AutoClipping — AI Gaming Auto-Clipper
echo ============================================
echo.

cd /d "%~dp0"

echo [1/2] Menyalakan Backend FastAPI (http://127.0.0.1:8000)...
start "AutoClipping Backend" cmd /k "cd /d %~dp0backend && .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000"

timeout /t 2 /nobreak >nul

echo [2/2] Menyalakan Frontend Studio (http://127.0.0.1:5173)...
start "AutoClipping Frontend" cmd /k "cd /d %~dp0frontend && npm run dev"

timeout /t 3 /nobreak >nul
start http://127.0.0.1:5173

echo.
echo AutoClipping berjalan! Tutup kedua jendela terminal jika ingin menghentikan server.
