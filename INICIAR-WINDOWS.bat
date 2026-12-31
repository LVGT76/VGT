@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Facturacao - a iniciar
echo.
echo  === FACTURACAO ===
echo.

rem 1) escolher o Python: o programa foi testado com o 3.13
set PY=
py -3.13 --version >nul 2>&1 && set PY=py -3.13
if "%PY%"=="" py -3.12 --version >nul 2>&1 && set PY=py -3.12
if "%PY%"=="" py -3.14 --version >nul 2>&1 && set PY=py -3.14
if "%PY%"=="" (
  echo.
  echo Nao encontrei o Python 3.13 neste computador.
  echo Versoes encontradas:
  py -0 2>nul
  echo.
  echo Instale o Python 3.13 em https://www.python.org/downloads/release/python-3138/
  echo ^(escolha "Windows installer 64-bit"^) e marque "Add python.exe to PATH".
  echo Pode ficar com a outra versao instalada tambem. Depois abra este ficheiro outra vez.
  pause
  exit /b 1
)
echo A usar: %PY%

rem 2) instalar (so na primeira vez; se falhou antes, tenta de novo)
if not exist ".venv\instalado2.txt" (
  if exist ".venv" rmdir /s /q ".venv"
  echo A preparar o programa pela primeira vez. Pode demorar alguns minutos...
  %PY% -m venv .venv
  if errorlevel 1 ( echo Erro ao criar o ambiente. & pause & exit /b 1 )
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo.
    echo ERRO ao instalar as dependencias. Tire uma captura desta janela e envie.
    pause
    exit /b 1
  )
  echo ok> ".venv\instalado2.txt"
)

rem 3) arrancar e abrir o browser
echo.
echo O programa vai abrir no browser em http://127.0.0.1:8000
echo NAO FECHE ESTA JANELA enquanto estiver a usar o programa.
echo.
start "" /min cmd /c "timeout /t 10 /nobreak >nul & start http://127.0.0.1:8000"
".venv\Scripts\python.exe" -m uvicorn facturacao.app:create_app --factory --port 8000
echo.
echo O programa parou. Se foi por erro, tire uma captura desta janela.
pause
