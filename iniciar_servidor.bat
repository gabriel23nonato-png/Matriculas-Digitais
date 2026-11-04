@echo off
title Sistema de Matriculas - Servidor
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
:inicio
echo [%date% %time%] Iniciando servidor...
"%PY%" app.py
set CODIGO=%errorlevel%
echo [%date% %time%] Servidor parou. Codigo de saida: %CODIGO%>> reinicios.log
echo Servidor parou (codigo %CODIGO%). Reiniciando em 3 segundos... (feche esta janela para encerrar de vez)
timeout /t 3 /nobreak >nul
goto inicio
