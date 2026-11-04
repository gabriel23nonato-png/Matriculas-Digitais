@echo off
setlocal
cd /d "%~dp0"
title Atualizar Sistema de Matriculas
echo ============================================================
echo  ATUALIZAR O SISTEMA DE MATRICULAS
echo ============================================================
echo.
echo  Uso:  atualizar.bat            (instala a versao mais recente)
echo        atualizar.bat v1.0.0     (volta para uma versao especifica)
echo.
echo  1) FECHE a janela do servidor (iniciar_servidor.bat) antes de continuar.
echo  2) Sera feito um backup do banco antes de qualquer alteracao.
echo.
pause
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
echo.
echo [1/4] Backup do banco...
"%PY%" backup_banco.py
if errorlevel 1 goto erro_backup
echo.
echo [2/4] Buscando novidades no GitHub...
git fetch --tags origin
if errorlevel 1 goto erro_git
echo.
echo [3/4] Aplicando a versao...
if "%~1"=="" goto ultima
git checkout %~1
if errorlevel 1 goto erro_git
goto deps
:ultima
git checkout main
if errorlevel 1 goto erro_git
git pull --ff-only origin main
if errorlevel 1 goto erro_git
:deps
echo.
echo [4/4] Conferindo bibliotecas...
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto erro_pip
echo.
echo ============================================================
echo  Versao instalada:
git describe --tags --always
echo ============================================================
echo  Agora abra o sistema (iniciar_servidor.bat) e teste o login.
pause
exit /b 0
:erro_backup
echo.
echo  FALHA NO BACKUP - nada foi alterado. Resolva isso antes de atualizar.
pause
exit /b 1
:erro_git
echo.
echo  FALHA NO GIT (sem internet, sem acesso ao GitHub, ou arquivos alterados no PC).
echo  O banco NAO foi alterado. Se precisar, chame o suporte.
pause
exit /b 1
:erro_pip
echo.
echo  FALHA AO INSTALAR BIBLIOTECAS. O codigo foi atualizado, mas confira a internet
echo  e rode de novo. Para voltar: atualizar.bat NUMERO_DA_VERSAO_ANTERIOR
pause
exit /b 1
