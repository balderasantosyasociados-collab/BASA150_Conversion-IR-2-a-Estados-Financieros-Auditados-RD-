# Sistema Integral de Auditoría y Estados Financieros Auditados (RD - NIIF / NIA)

Sistema desarrollado en **Python + Streamlit + SQLite (WAL)** para la extracción, validación, edición interactiva en línea y generación automatizada de matrices en Excel y Estados Financieros Auditados en Word conforme a las Normas Internacionales de Auditoría (NIA), NIIF para las PYMES y normativa tributaria de la DGII (República Dominicana).

## 1. Ejecución Local Automática en Windows (1 Clic)
1. Coloca todos los archivos descargados (`app_auditoria_ir2.py`, `INSTALAR_Y_EJECUTAR.bat`, `requirements.txt`) en una misma carpeta en tu computadora.
2. Haz doble clic sobre **`INSTALAR_Y_EJECUTAR.bat`**.
3. El instalador creará automáticamente el entorno virtual, instalará todas las librerías necesarias y abrirá el sistema en tu navegador en `http://localhost:8501`.

## 2. Despliegue en GitHub y Streamlit Community Cloud (En Línea con Internet)
1. Crea un repositorio nuevo en tu cuenta de **GitHub** (por ejemplo: `sistema-auditoria-ir2-rd`).
2. Sube los archivos `app_auditoria_ir2.py`, `requirements.txt` y `README.md` a la rama `main`.
3. Ingresa a [share.streamlit.io](https://share.streamlit.io), haz clic en **New app**, selecciona tu repositorio, elige la rama `main` y establece **`app_auditoria_ir2.py`** como archivo principal.
4. Haz clic en **Deploy** para tener el sistema disponible 24/7 en la nube desde cualquier dispositivo.
