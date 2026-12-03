@echo off
rem Inicia o scraper do SIGMA e abre a tela no navegador. Feche esta janela para parar o sistema.
chcp 65001 >nul
cd /d "%~dp0"
title Scraper SIGMA

where python >nul 2>nul || (echo Python nao encontrado. Instale em https://www.python.org/downloads/ e marque "Add python.exe to PATH". & pause & exit /b 1)

python -c "import flask, requests" 2>nul || (echo Instalando dependencias... & python -m pip install -r requirements.txt || (echo Falha ao instalar as dependencias. & pause & exit /b 1))

if not defined PORT set PORT=5000

rem abre o navegador 3 s depois, quando o servidor ja subiu (nao use o Edge em modo IE)
start "" cmd /c "timeout /t 3 >nul & start http://127.0.0.1:%PORT%"

echo SIGMA rodando em http://127.0.0.1:%PORT%  (Ctrl+C ou feche a janela para parar)
python -m sigma_scraper.app
echo.
echo O sistema parou. Se apareceu erro de porta em uso, outro servidor ja esta rodando em %PORT%.
pause
