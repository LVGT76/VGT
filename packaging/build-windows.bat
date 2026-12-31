@echo off
rem Gera a pasta dist\VGT (com VGT.exe lá dentro). Usa o Python 3.13 (testado); se nao existir, usa o que estiver instalado.
cd /d "%~dp0\.."
set PY=
py -3.13 --version >nul 2>&1 && set PY=py -3.13
if "%PY%"=="" py -3.12 --version >nul 2>&1 && set PY=py -3.12
if "%PY%"=="" set PY=python
echo A usar: %PY%
%PY% --version
if exist ".venv-build" rmdir /s /q ".venv-build"
%PY% -m venv .venv-build || exit /b 1
call .venv-build\Scripts\activate
python -m pip install -r requirements.txt pyinstaller || exit /b 1
python -m pip install -r requirements-app.txt || echo sem pywebview: abre no browser
pyinstaller --noconfirm --clean --distpath dist --workpath build-tmp packaging\facturacao.spec || exit /b 1
echo.
echo Pronto: dist\VGT\VGT.exe  (agora gere o instalador com o Inno Setup: packaging\instalador.iss)
pause
