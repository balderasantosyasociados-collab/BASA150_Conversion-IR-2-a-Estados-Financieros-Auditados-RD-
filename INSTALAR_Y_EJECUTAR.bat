@echo off
title Instalador y Lanzador Automatico - Sistema Auditoria IR-2 RD
color 1F
echo ============================================================================
echo   INSTALADOR Y LANZADOR AUTOMATICO - SISTEMA AUDITORIA Y EEFF (NIIF/NIA)
echo ============================================================================
echo.

python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python no esta instalado o no esta en el PATH del sistema.
    echo Descargue Python 3.10 o superior desde https://www.python.org/downloads/
    pause
    exit /b
)

if not exist "venv" (
    echo [1/3] Creando entorno virtual aislado (venv)...
    python -m venv venv
)

echo [2/3] Activando entorno e instalando dependencias universales...
call venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt

echo [3/3] Iniciando aplicacion en Streamlit y abriendo navegador...
start "" http://localhost:8501
streamlit run app_auditoria_ir2.py --server.port 8501 --server.headless true
pause
