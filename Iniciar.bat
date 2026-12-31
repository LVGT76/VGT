@echo off
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python nao esta instalado. Vai abrir a pagina de download.
  echo Instale e marque a opcao "Add python.exe to PATH". Depois volte a abrir este ficheiro.
  start https://www.python.org/downloads/
  pause
  exit /b
)
if not exist .venv python -m venv .venv
call .venv\Scripts\activate
echo A preparar o programa (so demora na primeira vez)...
pip install -q -r requirements.txt
start "" cmd /c "timeout /t 4 >nul & start http://localhost:8000"
echo.
echo O programa esta a funcionar em http://localhost:8000
echo NAO FECHE ESTA JANELA enquanto estiver a usar o programa.
python -m uvicorn facturacao.app:create_app --factory --port 8000
pause
