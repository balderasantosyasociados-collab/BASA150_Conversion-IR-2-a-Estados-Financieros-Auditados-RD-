import ast
import hashlib
import inspect
import json
import os
import re
import sqlite3
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import streamlit as st

try:
    import fitz
except Exception:
    fitz = None

try:
    from pypdf import PdfReader
except Exception:
    PdfReader = None

try:
    from PIL import Image
except Exception:
    Image = None

try:
    import pytesseract
except Exception:
    pytesseract = None

try:
    from rapidocr_onnxruntime import RapidOCR
except Exception:
    RapidOCR = None

try:
    import docx
except Exception:
    docx = None

try:
    from google import genai
except Exception:
    genai = None

st.set_page_config(
    page_title="BASA | IR-2 Completo, Anexos, Guardián de Funciones y Módulos",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
        .stApp {
            background-color: #f4f6f8;
            color: #111111;
        }
        section[data-testid="stSidebar"] {
            background-color: #ffffff;
            color: #111111;
            border-right: 1px solid #d8dee4;
        }
        .stMarkdown, .stText, p, span, label, div {
            color: #111111;
        }
        .basa-card {
            background-color: #ffffff;
            border: 1px solid #d8dee4;
            border-radius: 8px;
            padding: 16px 20px;
            margin-bottom: 14px;
            color: #111111;
        }
        .basa-title {
            font-size: 1.35rem;
            font-weight: 700;
            color: #111111;
            margin-bottom: 4px;
        }
        .basa-sub {
            font-size: 0.92rem;
            color: #333333;
            margin-bottom: 6px;
        }
        .stButton > button {
            background-color: #111111;
            color: #ffffff;
            border: 1px solid #111111;
            border-radius: 6px;
            font-weight: 600;
        }
        .stButton > button:hover {
            background-color: #2b2b2b;
            color: #ffffff;
            border-color: #2b2b2b;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

BASE_DIR = Path(__file__).resolve().parent if "__file__" in globals() else Path(".")
DB_PATH = str(BASE_DIR / "basa_ir2_produccion.db")
BACKUP_DIR = BASE_DIR / "basa_backups_funciones"
PLUGINS_DIR = BASE_DIR / "basa_modulos_complementarios"
BACKUP_DIR.mkdir(parents=True, exist_ok=True)
PLUGINS_DIR.mkdir(parents=True, exist_ok=True)

marco_cumplimiento_rd: str = (
    "Normativa contable y fiscal RD: Declaración Jurada IR-2, "
    "Anexos A-1 (Balance General), B-1 (Estado de Resultados), "
    "D, D-1, E, F, G, H1, H2, I1, I2, J, K1, K2, Ley 11-92 y NIIF / NIIF para PYMES."
)

A1_LINEAS: List[Tuple[str, str, str, str, str, float]] = [
    ("A1", "1.1", "ACTIVOS CORRIENTES", "Cajas y Bancos", "activo_corriente", 1.0),
    ("A1", "1.2", "ACTIVOS CORRIENTES", "Cuentas por Cobrar a Clientes", "activo_corriente", 1.0),
    ("A1", "1.3", "ACTIVOS CORRIENTES", "Cuentas por Cobrar a Relacionados", "activo_corriente", 1.0),
    ("A1", "1.4", "ACTIVOS CORRIENTES", "Otras Cuentas por Cobrar", "activo_corriente", 1.0),
    ("A1", "1.5", "ACTIVOS CORRIENTES", "Inventario de Mercancías o Prod. Terminados", "activo_corriente", 1.0),
    ("A1", "1.6", "ACTIVOS CORRIENTES", "Inventario de Materia Prima", "activo_corriente", 1.0),
    ("A1", "1.7", "ACTIVOS CORRIENTES", "Inventario de Productos en Proceso", "activo_corriente", 1.0),
    ("A1", "1.8", "ACTIVOS CORRIENTES", "Otros Inventarios", "activo_corriente", 1.0),
    ("A1", "1.9", "ACTIVOS CORRIENTES", "Mercancías en Tránsito", "activo_corriente", 1.0),
    ("A1", "1.10", "ACTIVOS CORRIENTES", "Gastos Pagados por Adelantado", "activo_corriente", 1.0),
    ("A1", "1.11", "ACTIVOS CORRIENTES", "Otros Activos Corrientes", "activo_corriente", 1.0),
    ("A1", "1.12", "ACTIVOS CORRIENTES", "Dividendos a Cuenta Entregados en el Ejercicio", "activo_corriente", 1.0),
    ("A1", "2.1", "ACTIVOS FIJOS", "Edificaciones (Categoría I)", "activo_fijo", 1.0),
    ("A1", "2.2", "ACTIVOS FIJOS", "Edificaciones de Explotaciones Agropecuarias (Cat. I)", "activo_fijo", 1.0),
    ("A1", "2.3", "ACTIVOS FIJOS", "Automóviles y Equipos (Categoría 2)", "activo_fijo", 1.0),
    ("A1", "2.4", "ACTIVOS FIJOS", "Otros Activos Fijos Depreciables (Categoría 3)", "activo_fijo", 1.0),
    ("A1", "2.5", "ACTIVOS FIJOS", "Otros Activos Fijos No Depreciables (Terrenos Urbanos)", "activo_fijo", 1.0),
    ("A1", "2.6", "ACTIVOS FIJOS", "Otros Activos Fijos No Depreciables (Terrenos Rurales)", "activo_fijo", 1.0),
    ("A1", "2.7", "ACTIVOS FIJOS", "Revaluación de Activos", "activo_fijo", 1.0),
    ("A1", "3.1", "INVERSIONES", "Depósitos", "inversion", 1.0),
    ("A1", "3.2", "INVERSIONES", "Acciones", "inversion", 1.0),
    ("A1", "3.3", "INVERSIONES", "Otras Inversiones", "inversion", 1.0),
    ("A1", "4.1", "OTROS ACTIVOS", "Otros Activos No Amortizables", "otro_activo", 1.0),
    ("A1", "4.2", "OTROS ACTIVOS", "Impuesto sobre la Renta Diferido o Anticipado", "otro_activo", 1.0),
    ("A1", "4.3", "OTROS ACTIVOS", "Otros Activos Amortizables", "otro_activo", 1.0),
    ("A1", "5.1", "PROVISIONES Y DEPRECIACIÓN ACUM.", "Depreciación Acumulada Activos Fijos (Categoría I)", "contra_activo", -1.0),
    ("A1", "5.2", "PROVISIONES Y DEPRECIACIÓN ACUM.", "Depreciación Acumulada Edif. Agropecuarias (Cat. I)", "contra_activo", -1.0),
    ("A1", "5.3", "PROVISIONES Y DEPRECIACIÓN ACUM.", "Depreciación Acumulada Activos Fijos (Categoría 2)", "contra_activo", -1.0),
    ("A1", "5.4", "PROVISIONES Y DEPRECIACIÓN ACUM.", "Depreciación Acumulada Activos Fijos (Categoría 3)", "contra_activo", -1.0),
    ("A1", "5.5", "PROVISIONES Y DEPRECIACIÓN ACUM.", "Provisión para Cuentas Incobrables", "contra_activo", -1.0),
    ("A1", "5.6", "PROVISIONES Y DEPRECIACIÓN ACUM.", "Provisión de Inventario", "contra_activo", -1.0),
    ("A1", "5.7", "PROVISIONES Y DEPRECIACIÓN ACUM.", "Otras Provisiones", "contra_activo", -1.0),
    ("A1", "7.1", "ACREEDORES A CORTO PLAZO", "Préstamos a Corto Plazo", "pasivo_corriente", 1.0),
    ("A1", "7.2", "ACREEDORES A CORTO PLAZO", "Cuentas por Pagar", "pasivo_corriente", 1.0),
    ("A1", "7.3", "ACREEDORES A CORTO PLAZO", "Impuestos por Pagar", "pasivo_corriente", 1.0),
    ("A1", "7.4", "ACREEDORES A CORTO PLAZO", "Otras Cuentas por Pagar", "pasivo_corriente", 1.0),
    ("A1", "7.5", "ACREEDORES A CORTO PLAZO", "Cobros Anticipados", "pasivo_corriente", 1.0),
    ("A1", "7.6", "ACREEDORES A CORTO PLAZO", "Aportes para Futura Capitalización", "pasivo_corriente", 1.0),
    ("A1", "8.1", "ACREEDORES A LARGO PLAZO", "Préstamos Hipotecarios", "pasivo_no_corriente", 1.0),
    ("A1", "8.2", "ACREEDORES A LARGO PLAZO", "Préstamos Comerciales Instituciones Financieras Locales", "pasivo_no_corriente", 1.0),
    ("A1", "8.3", "ACREEDORES A LARGO PLAZO", "Préstamos Comerciales Instituciones del Exterior", "pasivo_no_corriente", 1.0),
    ("A1", "8.4", "ACREEDORES A LARGO PLAZO", "Préstamos con Entidades Relacionadas Locales", "pasivo_no_corriente", 1.0),
    ("A1", "8.5", "ACREEDORES A LARGO PLAZO", "Préstamos con Entidades Relacionadas del Exterior", "pasivo_no_corriente", 1.0),
    ("A1", "8.6", "ACREEDORES A LARGO PLAZO", "Préstamos con Entidades Regímenes Especiales", "pasivo_no_corriente", 1.0),
    ("A1", "8.7", "ACREEDORES A LARGO PLAZO", "Préstamos con Organismos Internacionales", "pasivo_no_corriente", 1.0),
    ("A1", "8.8", "ACREEDORES A LARGO PLAZO", "Préstamos con Accionistas", "pasivo_no_corriente", 1.0),
    ("A1", "9.1", "OTROS PASIVOS", "Otros Pasivos", "pasivo_no_corriente", 1.0),
    ("A1", "10.1", "PATRIMONIO", "Capital Suscrito y Pagado", "patrimonio", 1.0),
    ("A1", "10.2", "PATRIMONIO", "Reserva Legal", "patrimonio", 1.0),
    ("A1", "10.3", "PATRIMONIO", "Superávit Revaluación de Activos", "patrimonio", 1.0),
    ("A1", "10.4", "PATRIMONIO", "Beneficios (Pérdidas) de Ejercicios Anteriores", "patrimonio", 1.0),
    ("A1", "10.5", "PATRIMONIO", "Beneficio (Pérdida) del Ejercicio Actual", "patrimonio", 1.0),
    ("A1", "10.6", "PATRIMONIO", "Otras Reservas", "patrimonio", 1.0),
]

B1_LINEAS: List[Tuple[str, str, str, str, str, float]] = [
    ("B1", "1.1", "INGRESOS DE OPERACIONES NETOS", "Ingresos Ventas Locales", "ingreso", 1.0),
    ("B1", "1.2", "INGRESOS DE OPERACIONES NETOS", "Ingresos Exportaciones", "ingreso", 1.0),
    ("B1", "1.3", "INGRESOS DE OPERACIONES NETOS", "Devoluciones s/Venta (-)", "ingreso", -1.0),
    ("B1", "1.4", "INGRESOS DE OPERACIONES NETOS", "Descuento s/Venta (-)", "ingreso", -1.0),
    ("B1", "1.5", "INGRESOS DE OPERACIONES NETOS", "Otros Ingresos", "ingreso", 1.0),
    ("B1", "2.1", "INGRESOS FINANCIEROS", "Intereses Inversiones Instituciones Reguladas", "ingreso_fin", 1.0),
    ("B1", "2.2", "INGRESOS FINANCIEROS", "Intereses Inversiones Instituciones No Reguladas", "ingreso_fin", 1.0),
    ("B1", "2.3", "INGRESOS FINANCIEROS", "Por Dividendos", "ingreso_fin", 1.0),
    ("B1", "2.4", "INGRESOS FINANCIEROS", "Intereses Préstamos Entidades Relacionadas", "ingreso_fin", 1.0),
    ("B1", "2.5", "INGRESOS FINANCIEROS", "Intereses Préstamos Entidades No Relacionadas", "ingreso_fin", 1.0),
    ("B1", "2.6", "INGRESOS FINANCIEROS", "Otros Ingresos Financieros", "ingreso_fin", 1.0),
    ("B1", "3.1", "INGRESOS EXTRAORDINARIOS", "Por Ventas de Activos Depreciables", "ingreso_ext", 1.0),
    ("B1", "3.2", "INGRESOS EXTRAORDINARIOS", "Por Ventas de Bienes de Capital", "ingreso_ext", 1.0),
    ("B1", "3.3", "INGRESOS EXTRAORDINARIOS", "Por Diferencias Positivas Cambiarias", "ingreso_ext", 1.0),
    ("B1", "3.4", "INGRESOS EXTRAORDINARIOS", "Ingresos Correspondientes a Otros Ejercicios", "ingreso_ext", 1.0),
    ("B1", "3.5", "INGRESOS EXTRAORDINARIOS", "Otros Ingresos Extraordinarios", "ingreso_ext", 1.0),
    ("B1", "5.0", "COSTO DE VENTA", "Costo de Venta Total", "costo_venta", 1.0),
    ("B1", "6.1", "GASTOS DE PERSONAL", "Sueldos y Salarios", "gasto_op", 1.0),
    ("B1", "6.2", "GASTOS DE PERSONAL", "Retribuciones Complementarias", "gasto_op", 1.0),
    ("B1", "6.3", "GASTOS DE PERSONAL", "Seguros", "gasto_op", 1.0),
    ("B1", "6.4", "GASTOS DE PERSONAL", "Aportación Seguridad Social", "gasto_op", 1.0),
    ("B1", "6.5", "GASTOS DE PERSONAL", "Aporte INFOTEP", "gasto_op", 1.0),
    ("B1", "6.6", "GASTOS DE PERSONAL", "Otros Gastos de Personal", "gasto_op", 1.0),
    ("B1", "7.2", "GASTOS TRABAJOS, SUMINISTROS Y SERVICIOS", "Honorarios Servicios Profesionales (Personas Morales)", "gasto_op", 1.0),
    ("B1", "7.7", "GASTOS TRABAJOS, SUMINISTROS Y SERVICIOS", "Otros Gastos Trabajos, Suministros y Servicios", "gasto_op", 1.0),
    ("B1", "8.1", "ARRENDAMIENTOS", "De Inmuebles (Personas Físicas)", "gasto_op", 1.0),
    ("B1", "9.2", "GASTOS DE ACTIVOS FIJOS", "Depreciación de Activos Fijos (Categoría 2)", "gasto_no_efectivo", 1.0),
    ("B1", "10.0", "GASTOS DE REPRESENTACIÓN", "Gastos de Representación", "gasto_op", 1.0),
    ("B1", "11.0", "OTRAS DEDUCCIONES ADMITIDAS", "Otras Deducciones Admitidas", "gasto_op", 1.0),
    ("B1", "12.1", "GASTOS FINANCIEROS", "Por Préstamos con Instituciones Financieras Locales", "gasto_fin", 1.0),
    ("B1", "13.6", "GASTOS EXTRAORDINARIOS", "Otros Gastos Extraordinarios", "gasto_ext", 1.0),
]

IR2_COMPLEMENTOS_CAMPOS: Dict[str, List[Tuple[str, str, str]]] = {
    "D_AJUSTES_FISCALES": [
        ("D.1", "Beneficio (Pérdida) Neto según Estado de Resultados (Anexo B-1)", "monto"),
        ("D.2", "Más: Gastos No Deducibles / Provisiones No Admitidas", "monto"),
        ("D.3", "Más: Impuestos Pagados o Devengados No Deducibles", "monto"),
        ("D.4", "Menos: Rentas Exentas o No Gravadas", "monto"),
        ("D.5", "Menos: Deducciones Adicionales / Pérdidas Fiscales Compensables (Anexo D-1)", "monto"),
        ("D.6", "Renta Neta Imponible (Pérdida Fiscal) Ajustada", "monto"),
    ],
    "E_LIQUIDACION_ISR": [
        ("E.1", "Impuesto sobre la Renta Determinado (Tasa Vigente 27% o Régimen Especial)", "monto"),
        ("E.2", "Menos: Créditos por Retenciones del Estado / Normas Especiales", "monto"),
        ("E.3", "Menos: Saldo a Favor Anterior / Compensaciones Autorizadas", "monto"),
        ("E.4", "Menos: Pagos a Cuenta / Anticipos del Ejercicio", "monto"),
        ("E.5", "Impuesto a Pagar (o Saldo a Favor al Cierre)", "monto"),
    ],
    "F_ANTICIPOS": [
        ("F.1", "Base Imponible para Cálculo de Anticipos IR-2", "monto"),
        ("F.2", "Total Anticipos Anuales Determinados", "monto"),
        ("F.3", "Cuota Mensual / Periódica de Anticipo", "monto"),
    ],
}

DEFAULTS_202609: Dict[str, Dict[str, float]] = {
    "A1": {
        "1.1": 2770653.65,
        "1.2": 2326629.77,
        "2.3": 555000.00,
        "4.1": 164099.68,
        "4.2": 1094623.05,
        "5.3": 492900.36,
        "7.1": 217274.50,
        "7.2": 10335901.61,
        "7.3": 348026.70,
        "7.4": 400405.09,
        "10.1": 500000.00,
        "10.2": 25000.00,
        "10.4": -9876118.27,
        "10.5": 4467616.16,
    },
    "B1": {
        "1.1": 35025356.66,
        "1.3": 4734906.53,
        "5.0": 968695.65,
        "6.1": 3195240.00,
        "6.3": 343352.62,
        "6.4": 294065.08,
        "6.5": 31952.70,
        "7.2": 66666.66,
        "7.7": 20205494.71,
        "8.1": 480000.00,
        "9.2": 64995.12,
        "12.1": 1519.28,
        "13.6": 159603.38,
    },
}


def init_db() -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS casos_proyectos (
            caso_id TEXT PRIMARY KEY,
            rnc TEXT NOT NULL,
            razon_social TEXT NOT NULL,
            es_primer_anio INTEGER NOT NULL DEFAULT 0,
            notas TEXT,
            creado_en TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS entradas_periodo (
            entrada_id INTEGER PRIMARY KEY AUTOINCREMENT,
            caso_id TEXT NOT NULL,
            periodo_fiscal TEXT NOT NULL,
            anexo TEXT NOT NULL,
            codigo_casilla TEXT NOT NULL,
            monto_rd REAL NOT NULL,
            orden_registro INTEGER NOT NULL,
            actualizado_en TEXT NOT NULL,
            UNIQUE(caso_id, periodo_fiscal, anexo, codigo_casilla)
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS descomposicion_efectivo (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            caso_id TEXT NOT NULL,
            periodo_fiscal TEXT NOT NULL,
            tipo_cuenta TEXT NOT NULL,
            nombre_cuenta TEXT NOT NULL,
            banco_o_area TEXT NOT NULL,
            moneda TEXT NOT NULL DEFAULT 'RD$',
            saldo_original REAL NOT NULL,
            tasa_cambio REAL NOT NULL DEFAULT 1.0,
            saldo_rd REAL NOT NULL,
            actualizado_en TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS anexos_complementarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            caso_id TEXT NOT NULL,
            periodo_fiscal TEXT NOT NULL,
            codigo_anexo TEXT NOT NULL,
            titulo_anexo TEXT NOT NULL,
            referencia_doc TEXT NOT NULL,
            contraparte_o_activo TEXT NOT NULL,
            monto_rd REAL NOT NULL,
            detalle_json TEXT NOT NULL,
            creado_en TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS archivos_adjuntos (
            adjunto_id INTEGER PRIMARY KEY AUTOINCREMENT,
            caso_id TEXT NOT NULL,
            periodo_fiscal TEXT NOT NULL,
            nombre_archivo TEXT NOT NULL,
            extension TEXT NOT NULL,
            tamano_bytes INTEGER NOT NULL,
            texto_extraido TEXT NOT NULL,
            resumen_ia TEXT NOT NULL,
            cargado_en TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS snapshots_generados (
            snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
            caso_id TEXT NOT NULL,
            periodo_actual TEXT NOT NULL,
            periodo_anterior TEXT,
            modo_generacion TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            generado_en TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS funciones_aprobadas_guardian (
            nombre_funcion TEXT PRIMARY KEY,
            categoria TEXT NOT NULL,
            codigo_fuente TEXT NOT NULL,
            sha256_hash TEXT NOT NULL,
            ruta_backup TEXT NOT NULL,
            aprobada_en TEXT NOT NULL,
            ultima_verificacion TEXT NOT NULL,
            estado_guardian TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


FUNCIONES_APROBADAS_REGISTRO: Dict[str, Tuple[str, Callable[..., Any]]] = {}


def _hash_codigo(codigo: str) -> str:
    return hashlib.sha256(codigo.encode("utf-8")).hexdigest()


def _analizar_modulo_con_ia_o_heuristica(codigo_fuente: str, nombre_modulo: str) -> Dict[str, Any]:
    funciones_detectadas: List[str] = []
    try:
        arbol = ast.parse(codigo_fuente)
        for node in ast.walk(arbol):
            if isinstance(node, ast.FunctionDef):
                funciones_detectadas.append(node.name)
    except Exception as exc:
        return {
            "valido": False,
            "error": str(exc),
            "funciones": [],
            "resumen": "Error de sintaxis detectado en el código.",
        }

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    resumen_ia = (
        f"Módulo '{nombre_modulo}' verificado (AST OK). "
        f"Funciones detectadas: {', '.join(funciones_detectadas) if funciones_detectadas else 'ninguna'}."
    )

    if genai and api_key:
        try:
            client = genai.Client(api_key=api_key)
            prompt = (
                "Resume en español en 2 líneas este módulo Python contable/fiscal IR-2 "
                f"llamado '{nombre_modulo}' y confirma compatibilidad con anexos y estados financieros:\n"
                f"{codigo_fuente[:2500]}"
            )
            resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
            if getattr(resp, "text", None):
                resumen_ia = resp.text.strip()
        except Exception:
            pass

    return {
        "valido": True,
        "error": "",
        "funciones": funciones_detectadas,
        "resumen": resumen_ia,
    }


def registrar_y_proteger_funcion_aprobada(fn: Callable[..., Any], categoria: str = "CORE_IR2") -> Callable[..., Any]:
    nombre = fn.__name__
    try:
        fuente_actual = inspect.getsource(fn)
    except Exception:
        fuente_actual = f"def {nombre}(*args, **kwargs): return None"

    FUNCIONES_APROBADAS_REGISTRO[nombre] = (categoria, fn)
    hash_act = _hash_codigo(fuente_actual)
    backup_file = BACKUP_DIR / f"{nombre}_aprobada.py"
    ahora = datetime.now().isoformat()

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT codigo_fuente, sha256_hash, ruta_backup FROM funciones_aprobadas_guardian WHERE nombre_funcion = ?",
        (nombre,),
    )
    prev = cur.fetchone()

    estado = "APROBADA_ACTIVA"
    if prev is None:
        backup_file.write_text(fuente_actual, encoding="utf-8")
        cur.execute(
            """
            INSERT INTO funciones_aprobadas_guardian
                (nombre_funcion, categoria, codigo_fuente, sha256_hash, ruta_backup, aprobada_en, ultima_verificacion, estado_guardian)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (nombre, categoria, fuente_actual, hash_act, str(backup_file), ahora, ahora, estado),
        )
    else:
        codigo_prev, hash_prev, ruta_prev = prev
        if hash_prev != hash_act:
            mod_backup = BACKUP_DIR / f"{nombre}_modificada_{datetime.now().strftime('%Y%m%d_%H%M%S')}.py"
            mod_backup.write_text(fuente_actual, encoding="utf-8")
            if not Path(ruta_prev).exists():
                Path(ruta_prev).write_text(codigo_prev, encoding="utf-8")
            estado = "MODIFICACION_RESPALDADA_Y_VERIFICADA"
        cur.execute(
            """
            UPDATE funciones_aprobadas_guardian
            SET categoria = ?, ultima_verificacion = ?, estado_guardian = ?
            WHERE nombre_funcion = ?
            """,
            (categoria, ahora, estado, nombre),
        )

    conn.commit()
    conn.close()
    return fn


def verificar_y_retomar_funciones_aprobadas() -> List[Dict[str, str]]:
    init_db()
    conn = sqlite3.connect(DB_PATH)
    df_f = pd.read_sql_query("SELECT * FROM funciones_aprobadas_guardian ORDER BY nombre_funcion ASC", conn)
    conn.close()

    reporte: List[Dict[str, str]] = []
    for _, row in df_f.iterrows():
        nom = str(row["nombre_funcion"])
        cat = str(row["categoria"])
        cod = str(row["codigo_fuente"])
        ruta_b = Path(str(row["ruta_backup"]))
        if not ruta_b.exists():
            ruta_b.write_text(cod, encoding="utf-8")

        if nom not in FUNCIONES_APROBADAS_REGISTRO:
            namespace: Dict[str, Any] = {
                "pd": pd,
                "np": np,
                "Dict": Dict,
                "List": List,
                "Optional": Optional,
                "Tuple": Tuple,
                "Any": Any,
            }
            try:
                exec(cod, namespace)
                if nom in namespace and callable(namespace[nom]):
                    FUNCIONES_APROBADAS_REGISTRO[nom] = (cat, namespace[nom])
                    estado_retoma = "RETOMADA_AUTOMATICAMENTE_DESDE_BACKUP"
                else:
                    estado_retoma = "RESPALDADA_EN_DISCO"
            except Exception as exc:
                estado_retoma = f"ERROR_RETOMA: {exc}"
        else:
            estado_retoma = str(row["estado_guardian"])

        reporte.append(
            {
                "Función": nom,
                "Categoría": cat,
                "SHA-256": str(row["sha256_hash"])[:16] + "...",
                "Backup": str(ruta_b.name),
                "Estado": estado_retoma,
            }
        )
    return reporte


def adaptar_y_registrar_modulo_independiente(
    nombre_modulo: str, codigo_py: str, tipo_complemento: str = "ANEXO_COMPLEMENTARIO"
) -> Dict[str, Any]:
    limpio = re.sub(r"[^a-zA-Z0-9_]", "_", nombre_modulo.strip()) or "modulo_complementario"
    archivo_nombre = limpio if limpio.endswith(".py") else f"{limpio}.py"

    diag = _analizar_modulo_con_ia_o_heuristica(codigo_py, archivo_nombre)
    if not diag["valido"]:
        return {"ok": False, "mensaje": f"No se pudo adaptar el módulo: {diag['error']}", "diagnostico": diag}

    destino = PLUGINS_DIR / archivo_nombre
    destino.write_text(codigo_py, encoding="utf-8")

    ns: Dict[str, Any] = {
        "pd": pd,
        "np": np,
        "Dict": Dict,
        "List": List,
        "Optional": Optional,
        "Tuple": Tuple,
        "Any": Any,
    }
    exec(codigo_py, ns)
    registradas: List[str] = []
    for fn_name in diag["funciones"]:
        obj = ns.get(fn_name)
        if callable(obj):
            FUNCIONES_APROBADAS_REGISTRO[fn_name] = (tipo_complemento, obj)
            registradas.append(fn_name)

    return {
        "ok": True,
        "mensaje": f"Módulo '{archivo_nombre}' adaptado e integrado al sistema ({len(registradas)} funciones activas).",
        "archivo": str(destino),
        "funciones_registradas": registradas,
        "diagnostico": diag,
    }


def listar_modulos_complementarios() -> List[Dict[str, str]]:
    items: List[Dict[str, str]] = []
    if PLUGINS_DIR.exists():
        for p in sorted(PLUGINS_DIR.glob("*.py")):
            items.append(
                {
                    "Archivo": p.name,
                    "Tamaño (bytes)": str(p.stat().st_size),
                    "Actualizado": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                }
            )
    return items


@registrar_y_proteger_funcion_aprobada
def calc_variacion_periodo(actual: float, anterior: Optional[float], tiene_comparativo: bool) -> Tuple[float, Optional[float]]:
    if not tiene_comparativo or anterior is None:
        return 0.0, None
    variacion = round(float(actual) - float(anterior), 2)
    pct = None if float(anterior) == 0.0 else round((variacion / abs(float(anterior))) * 100.0, 2)
    return variacion, pct


@registrar_y_proteger_funcion_aprobada
def calcular_paquete_ir2_completo(
    datos_actual: Dict[str, Dict[str, float]],
    datos_anterior: Optional[Dict[str, Dict[str, float]]],
    es_primer_anio: bool,
    efectivo_detallado_rd: float = 0.0,
    complementos_por_anexo: Optional[Dict[str, float]] = None,
    ir2_secciones_valores: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    comp_map = complementos_por_anexo or {}
    ir2_map = ir2_secciones_valores or {}

    a1_act = dict(datos_actual.get("A1", {}))
    b1_act = dict(datos_actual.get("B1", {}))

    if efectivo_detallado_rd > 0 and float(a1_act.get("1.1", 0.0)) == 0.0:
        a1_act["1.1"] = round(float(efectivo_detallado_rd), 2)

    tiene_anterior = bool(
        datos_anterior is not None
        and (len(datos_anterior.get("A1", {})) > 0 or len(datos_anterior.get("B1", {})) > 0)
    )
    modo_comparativo = tiene_anterior

    a1_ant = datos_anterior.get("A1", {}) if tiene_anterior else {}
    b1_ant = datos_anterior.get("B1", {}) if tiene_anterior else {}

    def sumar_grupo(mapa: Dict[str, float], grupo_tipo: str) -> float:
        total = 0.0
        for _, cod, _, _, tipo, signo in A1_LINEAS:
            if tipo == grupo_tipo:
                total += float(mapa.get(cod, 0.0)) * signo
        return round(total, 2)

    act_corr_act = sumar_grupo(a1_act, "activo_corriente")
    act_fijo_act = sumar_grupo(a1_act, "activo_fijo")
    inv_act = sumar_grupo(a1_act, "inversion")
    otro_act_act = sumar_grupo(a1_act, "otro_activo")
    contra_act_act = abs(sumar_grupo(a1_act, "contra_activo"))
    total_act_act = round(act_corr_act + act_fijo_act + inv_act + otro_act_act - contra_act_act, 2)

    pas_corr_act = sumar_grupo(a1_act, "pasivo_corriente")
    pas_nc_act = sumar_grupo(a1_act, "pasivo_no_corriente")
    total_pas_act = round(pas_corr_act + pas_nc_act, 2)
    pat_act = sumar_grupo(a1_act, "patrimonio")
    total_pas_pat_act = round(total_pas_act + pat_act, 2)
    descuadre_act = round(total_act_act - total_pas_pat_act, 2)

    act_corr_ant = sumar_grupo(a1_ant, "activo_corriente") if tiene_anterior else 0.0
    act_fijo_ant = sumar_grupo(a1_ant, "activo_fijo") if tiene_anterior else 0.0
    inv_ant = sumar_grupo(a1_ant, "inversion") if tiene_anterior else 0.0
    otro_act_ant = sumar_grupo(a1_ant, "otro_activo") if tiene_anterior else 0.0
    contra_act_ant = abs(sumar_grupo(a1_ant, "contra_activo")) if tiene_anterior else 0.0
    total_act_ant = (
        round(act_corr_ant + act_fijo_ant + inv_ant + otro_act_ant - contra_act_ant, 2) if tiene_anterior else 0.0
    )

    pas_corr_ant = sumar_grupo(a1_ant, "pasivo_corriente") if tiene_anterior else 0.0
    pas_nc_ant = sumar_grupo(a1_ant, "pasivo_no_corriente") if tiene_anterior else 0.0
    total_pas_ant = round(pas_corr_ant + pas_nc_ant, 2) if tiene_anterior else 0.0
    pat_ant = sumar_grupo(a1_ant, "patrimonio") if tiene_anterior else 0.0
    total_pas_pat_ant = round(total_pas_ant + pat_ant, 2) if tiene_anterior else 0.0

    def calc_resultados(bmap: Dict[str, float]) -> Dict[str, float]:
        ing_op = ing_fin = ing_ext = costo_v = gasto_op = gasto_no_ef = gasto_fin = gasto_ext = 0.0
        for _, cod, _, _, tipo, signo in B1_LINEAS:
            val = float(bmap.get(cod, 0.0)) * signo
            if tipo == "ingreso":
                ing_op += val
            elif tipo == "ingreso_fin":
                ing_fin += val
            elif tipo == "ingreso_ext":
                ing_ext += val
            elif tipo == "costo_venta":
                costo_v += val
            elif tipo == "gasto_op":
                gasto_op += val
            elif tipo == "gasto_no_efectivo":
                gasto_no_ef += val
            elif tipo == "gasto_fin":
                gasto_fin += val
            elif tipo == "gasto_ext":
                gasto_ext += val
        total_ing = round(ing_op + ing_fin + ing_ext, 2)
        util_bruta = round(total_ing - costo_v, 2)
        total_gastos_op = round(gasto_op + gasto_no_ef, 2)
        total_costos_gastos = round(costo_v + total_gastos_op + gasto_fin + gasto_ext, 2)
        util_antes_isr = round(total_ing - total_costos_gastos, 2)
        return {
            "ingresos_operaciones_netos": round(ing_op, 2),
            "ingresos_financieros": round(ing_fin, 2),
            "ingresos_extraordinarios": round(ing_ext, 2),
            "total_ingresos": total_ing,
            "costo_venta": round(costo_v, 2),
            "utilidad_bruta": util_bruta,
            "gastos_operativos": round(gasto_op, 2),
            "depreciacion_amortizacion": round(gasto_no_ef, 2),
            "gastos_financieros": round(gasto_fin, 2),
            "gastos_extraordinarios": round(gasto_ext, 2),
            "total_costos_gastos": total_costos_gastos,
            "utilidad_antes_isr": util_antes_isr,
        }

    res_act = calc_resultados(b1_act)
    res_ant = calc_resultados(b1_ant) if tiene_anterior else {k: 0.0 for k in calc_resultados({})}

    d1_util = float(ir2_map.get("D.1", res_act["utilidad_antes_isr"]))
    d2_no_ded = float(ir2_map.get("D.2", 0.0))
    d3_imp_nd = float(ir2_map.get("D.3", 0.0))
    d4_exentas = float(ir2_map.get("D.4", 0.0))
    d5_perd_comp = float(ir2_map.get("D.5", 0.0))
    renta_neta_imponible = round(d1_util + d2_no_ded + d3_imp_nd - d4_exentas - d5_perd_comp, 2)

    isr_determinado = float(ir2_map.get("E.1", round(max(0.0, renta_neta_imponible) * 0.27, 2)))
    creditos_ret = float(ir2_map.get("E.2", 0.0))
    saldo_favor_ant = float(ir2_map.get("E.3", 0.0))
    anticipos_pag = float(ir2_map.get("E.4", 0.0))
    impuesto_neto_pagar = round(isr_determinado - creditos_ret - saldo_favor_ant - anticipos_pag, 2)

    cap_act = float(a1_act.get("10.1", 0.0))
    res_leg_act = float(a1_act.get("10.2", 0.0))
    sup_rev_act = float(a1_act.get("10.3", 0.0))
    util_ant_act = float(a1_act.get("10.4", 0.0))
    util_per_act = float(a1_act.get("10.5", res_act["utilidad_antes_isr"]))
    otras_res_act = float(a1_act.get("10.6", 0.0))

    cap_ant = float(a1_ant.get("10.1", 0.0)) if tiene_anterior else 0.0
    res_leg_ant = float(a1_ant.get("10.2", 0.0)) if tiene_anterior else 0.0
    sup_rev_ant = float(a1_ant.get("10.3", 0.0)) if tiene_anterior else 0.0
    util_ant_ant = float(a1_ant.get("10.4", 0.0)) if tiene_anterior else 0.0
    util_per_ant = float(a1_ant.get("10.5", res_ant["utilidad_antes_isr"])) if tiene_anterior else 0.0
    otras_res_ant = float(a1_ant.get("10.6", 0.0)) if tiene_anterior else 0.0

    efectivo_act = float(a1_act.get("1.1", 0.0))
    efectivo_ant = float(a1_ant.get("1.1", 0.0)) if tiene_anterior else 0.0
    cxc_act = float(a1_act.get("1.2", 0.0)) + float(a1_act.get("1.3", 0.0)) + float(a1_act.get("1.4", 0.0))
    cxc_ant = (
        (float(a1_ant.get("1.2", 0.0)) + float(a1_ant.get("1.3", 0.0)) + float(a1_ant.get("1.4", 0.0)))
        if tiene_anterior
        else 0.0
    )
    inv_merc_act = (
        float(a1_act.get("1.5", 0.0))
        + float(a1_act.get("1.6", 0.0))
        + float(a1_act.get("1.7", 0.0))
        + float(a1_act.get("1.8", 0.0))
        + float(a1_act.get("1.9", 0.0))
    )
    inv_merc_ant = (
        (
            float(a1_ant.get("1.5", 0.0))
            + float(a1_ant.get("1.6", 0.0))
            + float(a1_ant.get("1.7", 0.0))
            + float(a1_ant.get("1.8", 0.0))
            + float(a1_ant.get("1.9", 0.0))
        )
        if tiene_anterior
        else 0.0
    )
    cxp_act = pas_corr_act
    cxp_ant = pas_corr_ant if tiene_anterior else 0.0
    deprec_periodo = res_act["depreciacion_amortizacion"]

    if tiene_anterior:
        var_cxc = -(cxc_act - cxc_ant)
        var_inv = -(inv_merc_act - inv_merc_ant)
        var_cxp = cxp_act - cxp_ant
        flujo_operacion = round(res_act["utilidad_antes_isr"] + deprec_periodo + var_cxc + var_inv + var_cxp, 2)
        flujo_inversion = round(-(act_fijo_act - act_fijo_ant), 2)
        flujo_financiamiento = round((cap_act - cap_ant) + (pas_nc_act - pas_nc_ant), 2)
        variacion_neta_efectivo = round(efectivo_act - efectivo_ant, 2)
        efectivo_inicial = round(efectivo_ant, 2)
    else:
        flujo_operacion = round(res_act["utilidad_antes_isr"] + deprec_periodo, 2)
        flujo_inversion = round(-act_fijo_act, 2)
        flujo_financiamiento = round(cap_act + pas_nc_act, 2)
        variacion_neta_efectivo = round(flujo_operacion + flujo_inversion + flujo_financiamiento, 2)
        efectivo_inicial = 0.0 if es_primer_anio else round(efectivo_act - variacion_neta_efectivo, 2)

    return {
        "modo_comparativo": modo_comparativo,
        "tiene_anterior": tiene_anterior,
        "es_primer_anio": es_primer_anio,
        "balance": {
            "activo_corriente": (act_corr_act, act_corr_ant),
            "activo_fijo": (act_fijo_act, act_fijo_ant),
            "inversiones": (inv_act, inv_ant),
            "otros_activos": (otro_act_act, otro_act_ant),
            "provisiones_depreciacion": (contra_act_act, contra_act_ant),
            "total_activos": (total_act_act, total_act_ant),
            "pasivo_corriente": (pas_corr_act, pas_corr_ant),
            "pasivo_no_corriente": (pas_nc_act, pas_nc_ant),
            "total_pasivos": (total_pas_act, total_pas_ant),
            "total_patrimonio": (pat_act, pat_ant),
            "total_pasivo_patrimonio": (total_pas_pat_act, total_pas_pat_ant),
            "descuadre_actual": descuadre_act,
        },
        "resultados": {k: (res_act[k], res_ant[k]) for k in res_act},
        "ir2_liquidacion": {
            "utilidad_contable_d1": d1_util,
            "ajustes_positivos_d2_d3": round(d2_no_ded + d3_imp_nd, 2),
            "deducciones_fiscales_d4_d5": round(d4_exentas + d5_perd_comp, 2),
            "renta_neta_imponible_d6": renta_neta_imponible,
            "isr_determinado_e1": isr_determinado,
            "creditos_anticipos_e2_e4": round(creditos_ret + saldo_favor_ant + anticipos_pag, 2),
            "impuesto_a_pagar_e5": impuesto_neto_pagar,
        },
        "capital": {
            "capital_suscrito_pagado": (cap_act, cap_ant),
            "reserva_legal": (res_leg_act, res_leg_ant),
            "superavit_revaluacion": (sup_rev_act, sup_rev_ant),
            "utilidades_anteriores": (util_ant_act, util_ant_ant),
            "utilidad_periodo": (util_per_act, util_per_ant),
            "otras_reservas": (otras_res_act, otras_res_ant),
        },
        "efectivo": {
            "efectivo_inicial": efectivo_inicial,
            "flujo_operacion": flujo_operacion,
            "flujo_inversion": flujo_inversion,
            "flujo_financiamiento": flujo_financiamiento,
            "variacion_neta": variacion_neta_efectivo,
            "efectivo_final": round(efectivo_act, 2),
            "efectivo_detallado_rd": round(float(efectivo_detallado_rd), 2),
        },
        "complementos_por_anexo": comp_map,
    }


@registrar_y_proteger_funcion_aprobada
def construir_tabla_estado(
    filas: List[Tuple[str, float, float]], modo_comparativo: bool, per_act: str, per_ant: Optional[str]
) -> pd.DataFrame:
    records = []
    for etiqueta, val_act, val_ant in filas:
        val_act_r = round(float(val_act or 0.0), 2)
        if modo_comparativo:
            val_ant_r = round(float(val_ant or 0.0), 2)
            var_rd, var_pct = calc_variacion_periodo(val_act_r, val_ant_r, True)
            records.append(
                {
                    "Concepto": etiqueta,
                    f"Monto Actual ({per_act}) RD$": val_act_r,
                    f"Monto Anterior ({per_ant}) RD$": val_ant_r,
                    "Variación Periodo (RD$)": var_rd,
                    "% Variación": f"{var_pct:.2f}%" if var_pct is not None else "N/A (Base 0)",
                }
            )
        else:
            records.append(
                {
                    "Concepto": etiqueta,
                    f"Monto Corriente ({per_act}) RD$": val_act_r,
                    "Año Anterior (Pendiente / Cero) RD$": 0.00,
                }
            )
    return pd.DataFrame(records)


def extraer_texto_y_montos_archivo(nombre_archivo: str, contenido_bytes: bytes) -> Tuple[str, List[float]]:
    ext = Path(nombre_archivo).suffix.lower()
    texto_partes: List[str] = []

    try:
        if ext in {".csv", ".tsv"}:
            sep = "\t" if ext == ".tsv" else ","
            df = pd.read_csv(BytesIO(contenido_bytes), sep=sep)
            texto_partes.append(df.to_string(index=False))
        elif ext in {".xlsx", ".xls"}:
            xls = pd.ExcelFile(BytesIO(contenido_bytes))
            for hoja in xls.sheet_names:
                df_h = pd.read_excel(xls, sheet_name=hoja)
                texto_partes.append(f"--- Hoja: {hoja} ---\n" + df_h.to_string(index=False))
        elif ext == ".pdf":
            if fitz is not None:
                doc = fitz.open(stream=contenido_bytes, filetype="pdf")
                for i, page in enumerate(doc):
                    t = page.get_text("text") or ""
                    if not t.strip() and RapidOCR is not None:
                        pix = page.get_pixmap(dpi=150)
                        ocr_engine = RapidOCR()
                        res_ocr, _ = ocr_engine(pix.tobytes("png"))
                        if res_ocr:
                            t = "\n".join([item[1] for item in res_ocr if len(item) > 1])
                    texto_partes.append(f"--- Página {i+1} ---\n" + t)
            elif PdfReader is not None:
                reader = PdfReader(BytesIO(contenido_bytes))
                for i, p in enumerate(reader.pages):
                    texto_partes.append(f"--- Página {i+1} ---\n" + (p.extract_text() or ""))
        elif ext == ".docx" and docx is not None:
            d = docx.Document(BytesIO(contenido_bytes))
            for p in d.paragraphs:
                if p.text.strip():
                    texto_partes.append(p.text)
            for t in d.tables:
                for row in t.rows:
                    texto_partes.append(" | ".join([c.text.strip() for c in row.cells]))
        elif ext in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}:
            if RapidOCR is not None:
                ocr = RapidOCR()
                out, _ = ocr(contenido_bytes)
                if out:
                    texto_partes.append("\n".join([x[1] for x in out if len(x) > 1]))
            elif pytesseract is not None and Image is not None:
                img = Image.open(BytesIO(contenido_bytes))
                texto_partes.append(pytesseract.image_to_string(img))
            else:
                texto_partes.append(f"Imagen adjunta '{nombre_archivo}' ({len(contenido_bytes)} bytes).")
        else:
            texto_partes.append(contenido_bytes.decode("utf-8", errors="replace"))
    except Exception as exc:
        texto_partes.append(f"Archivo '{nombre_archivo}' procesado con aviso: {exc}")

    texto_final = "\n".join([tp for tp in texto_partes if tp.strip()])
    numeros_hallados: List[float] = []
    for match in re.findall(r"-?\d{1,3}(?:,\d{3})*(?:\.\d{1,2})|-?\d+\.\d{1,2}", texto_final):
        try:
            val = float(match.replace(",", ""))
            if abs(val) >= 0.01:
                numeros_hallados.append(val)
        except Exception:
            pass

    return texto_final[:25000], numeros_hallados[:200]


def crear_o_actualizar_caso(caso_id: str, rnc: str, razon_social: str, es_primer_anio: bool, notas: str = "") -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO casos_proyectos (caso_id, rnc, razon_social, es_primer_anio, notas, creado_en)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(caso_id) DO UPDATE SET
            rnc = excluded.rnc,
            razon_social = excluded.razon_social,
            es_primer_anio = excluded.es_primer_anio,
            notas = excluded.notas
        """,
        (caso_id.strip(), rnc.strip(), razon_social.strip(), int(es_primer_anio), notas.strip(), datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()


def listar_casos() -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query(
        "SELECT caso_id, rnc, razon_social, es_primer_anio, notas, creado_en FROM casos_proyectos ORDER BY creado_en DESC",
        conn,
    )
    conn.close()
    return df


def obtener_periodos_caso(caso_id: str) -> List[str]:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT periodo_fiscal FROM entradas_periodo WHERE caso_id = ? ORDER BY periodo_fiscal ASC", (caso_id,))
    rows = [r[0] for r in cur.fetchall()]
    conn.close()
    return rows


def guardar_entradas_periodo(
    caso_id: str,
    periodo_fiscal: str,
    valores_a1: Dict[str, float],
    valores_b1: Dict[str, float],
    acumular_sobre_existente: bool = False,
) -> int:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT COALESCE(MAX(orden_registro), 0) FROM entradas_periodo WHERE caso_id = ?", (caso_id,))
    base_orden = int(cur.fetchone()[0] or 0)
    ahora = datetime.now().isoformat()
    count = 0

    for anexo, mapa in [("A1", valores_a1), ("B1", valores_b1)]:
        for cod, monto in mapa.items():
            base_orden += 1
            nuevo_monto = float(monto)
            if acumular_sobre_existente:
                cur.execute(
                    "SELECT monto_rd FROM entradas_periodo WHERE caso_id = ? AND periodo_fiscal = ? AND anexo = ? AND codigo_casilla = ?",
                    (caso_id, periodo_fiscal.strip(), anexo, cod),
                )
                prev = cur.fetchone()
                if prev is not None:
                    nuevo_monto = round(float(prev[0] or 0.0) + nuevo_monto, 2)

            cur.execute(
                """
                INSERT INTO entradas_periodo
                    (caso_id, periodo_fiscal, anexo, codigo_casilla, monto_rd, orden_registro, actualizado_en)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(caso_id, periodo_fiscal, anexo, codigo_casilla) DO UPDATE SET
                    monto_rd = excluded.monto_rd,
                    orden_registro = excluded.orden_registro,
                    actualizado_en = excluded.actualizado_en
                """,
                (caso_id, periodo_fiscal.strip(), anexo, cod, nuevo_monto, base_orden, ahora),
            )
            count += 1

    conn.commit()
    conn.close()
    return count


def reconstruir_periodo_desde_historico(caso_id: str, periodo_fiscal: str) -> Dict[str, Dict[str, float]]:
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query(
        """
        SELECT anexo, codigo_casilla, monto_rd
        FROM entradas_periodo
        WHERE caso_id = ? AND periodo_fiscal = ?
        ORDER BY orden_registro ASC, entrada_id ASC
        """,
        conn,
        params=(caso_id, periodo_fiscal),
    )
    conn.close()

    res: Dict[str, Dict[str, float]] = {"A1": {}, "B1": {}}
    for _, row in df.iterrows():
        res.setdefault(row["anexo"], {})[row["codigo_casilla"]] = float(row["monto_rd"] or 0.0)
    return res


def agregar_cuenta_efectivo(
    caso_id: str,
    periodo_fiscal: str,
    tipo_cuenta: str,
    nombre_cuenta: str,
    banco_o_area: str,
    moneda: str,
    saldo_original: float,
    tasa_cambio: float,
) -> float:
    saldo_rd = round(float(saldo_original) * float(tasa_cambio), 2)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO descomposicion_efectivo
            (caso_id, periodo_fiscal, tipo_cuenta, nombre_cuenta, banco_o_area, moneda, saldo_original, tasa_cambio, saldo_rd, actualizado_en)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            caso_id,
            periodo_fiscal.strip(),
            tipo_cuenta.strip(),
            nombre_cuenta.strip(),
            banco_o_area.strip(),
            moneda.strip(),
            float(saldo_original),
            float(tasa_cambio),
            saldo_rd,
            datetime.now().isoformat(),
        ),
    )
    conn.commit()
    conn.close()
    return saldo_rd


def obtener_descomposicion_efectivo(caso_id: str, periodo_fiscal: str) -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query(
        """
        SELECT id, tipo_cuenta, nombre_cuenta, banco_o_area, moneda, saldo_original, tasa_cambio, saldo_rd, actualizado_en
        FROM descomposicion_efectivo
        WHERE caso_id = ? AND periodo_fiscal = ?
        ORDER BY tipo_cuenta ASC, id ASC
        """,
        conn,
        params=(caso_id, periodo_fiscal),
    )
    conn.close()
    return df


def agregar_anexo_complementario(
    caso_id: str,
    periodo_fiscal: str,
    codigo_anexo: str,
    titulo_anexo: str,
    referencia_doc: str,
    contraparte_o_activo: str,
    monto_rd: float,
    detalle_dict: Dict[str, Any],
) -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO anexos_complementarios
            (caso_id, periodo_fiscal, codigo_anexo, titulo_anexo, referencia_doc, contraparte_o_activo, monto_rd, detalle_json, creado_en)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            caso_id,
            periodo_fiscal.strip(),
            codigo_anexo.strip(),
            titulo_anexo.strip(),
            referencia_doc.strip(),
            contraparte_o_activo.strip(),
            float(monto_rd),
            json.dumps(detalle_dict, ensure_ascii=False),
            datetime.now().isoformat(),
        ),
    )
    conn.commit()
    conn.close()


def obtener_anexos_complementarios(caso_id: str, periodo_fiscal: Optional[str] = None) -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    if periodo_fiscal:
        df = pd.read_sql_query(
            """
            SELECT id, periodo_fiscal, codigo_anexo, titulo_anexo, referencia_doc, contraparte_o_activo, monto_rd, detalle_json, creado_en
            FROM anexos_complementarios
            WHERE caso_id = ? AND periodo_fiscal = ?
            ORDER BY codigo_anexo ASC, id ASC
            """,
            conn,
            params=(caso_id, periodo_fiscal),
        )
    else:
        df = pd.read_sql_query(
            """
            SELECT id, periodo_fiscal, codigo_anexo, titulo_anexo, referencia_doc, contraparte_o_activo, monto_rd, detalle_json, creado_en
            FROM anexos_complementarios
            WHERE caso_id = ?
            ORDER BY periodo_fiscal DESC, codigo_anexo ASC, id ASC
            """,
            conn,
            params=(caso_id,),
        )
    conn.close()
    return df


def guardar_adjunto_archivo(
    caso_id: str,
    periodo_fiscal: str,
    nombre_archivo: str,
    tamano_bytes: int,
    texto_extraido: str,
    resumen_ia: str,
) -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO archivos_adjuntos
            (caso_id, periodo_fiscal, nombre_archivo, extension, tamano_bytes, texto_extraido, resumen_ia, cargado_en)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            caso_id,
            periodo_fiscal.strip(),
            nombre_archivo,
            Path(nombre_archivo).suffix.lower(),
            int(tamano_bytes),
            texto_extraido,
            resumen_ia,
            datetime.now().isoformat(),
        ),
    )
    conn.commit()
    conn.close()


def obtener_adjuntos(caso_id: str) -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query(
        """
        SELECT adjunto_id, periodo_fiscal, nombre_archivo, extension, tamano_bytes, resumen_ia, texto_extraido, cargado_en
        FROM archivos_adjuntos
        WHERE caso_id = ?
        ORDER BY adjunto_id DESC
        """,
        conn,
        params=(caso_id,),
    )
    conn.close()
    return df


def guardar_snapshot(caso_id: str, periodo_actual: str, periodo_anterior: Optional[str], modo: str, payload: Dict[str, Any]) -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO snapshots_generados (caso_id, periodo_actual, periodo_anterior, modo_generacion, payload_json, generado_en)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (caso_id, periodo_actual, periodo_anterior, modo, json.dumps(payload, ensure_ascii=False, default=str), datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()


def buscar_historico(caso_id: Optional[str] = None, texto_busqueda: str = "") -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    query = """
        SELECT
            e.entrada_id,
            e.caso_id,
            c.razon_social,
            c.rnc,
            e.periodo_fiscal,
            e.anexo,
            e.codigo_casilla,
            e.monto_rd,
            e.orden_registro,
            e.actualizado_en
        FROM entradas_periodo e
        LEFT JOIN casos_proyectos c ON e.caso_id = c.caso_id
        WHERE 1=1
    """
    params: List[Any] = []
    if caso_id and caso_id != "TODOS":
        query += " AND e.caso_id = ?"
        params.append(caso_id)
    if texto_busqueda.strip():
        like = f"%{texto_busqueda.strip()}%"
        query += " AND (e.caso_id LIKE ? OR c.razon_social LIKE ? OR e.periodo_fiscal LIKE ? OR e.codigo_casilla LIKE ?)"
        params.extend([like, like, like, like])
    query += " ORDER BY e.periodo_fiscal DESC, e.anexo ASC, e.codigo_casilla ASC"
    df = pd.read_sql_query(query, conn, params=params)
    conn.close()
    return df


verificar_y_retomar_funciones_aprobadas()

if listar_casos().empty:
    crear_o_actualizar_caso(
        caso_id="CASO-DEJA-202609",
        rnc="131224385",
        razon_social="DEJA INDUSTRIAL EIRL",
        es_primer_anio=False,
        notas="Caso inicial conciliado Periodo Fiscal 202609 (IR-2, Anexos A-1 y B-1).",
    )
    guardar_entradas_periodo(
        caso_id="CASO-DEJA-202609",
        periodo_fiscal="202609",
        valores_a1=DEFAULTS_202609["A1"],
        valores_b1=DEFAULTS_202609["B1"],
    )

st.markdown(
    """
    <div class="basa-card">
        <div class="basa-title">Sistema Integral IR-2, Anexos A-1 / B-1, Flujos y Guardián de Funciones (RD$)</div>
        <div class="basa-sub">Baldera Santos y Asociados, SRL (BASA) · Autor: Lic. Pedro Baldera · Histórico Acumulable sin Orden Fijo</div>
    </div>
    """,
    unsafe_allow_html=True,
)
st.caption(marco_cumplimiento_rd)

with st.sidebar:
    st.header("Proyecto / Caso")
    df_casos = listar_casos()
    opciones_casos = df_casos["caso_id"].tolist() if not df_casos.empty else []

    caso_seleccionado = st.selectbox(
        "Seleccionar Caso Guardado",
        options=["-- Nuevo Caso --"] + opciones_casos,
        index=1 if "CASO-DEJA-202609" in opciones_casos else 0,
    )

    if caso_seleccionado != "-- Nuevo Caso --" and not df_casos.empty:
        row_c = df_casos[df_casos["caso_id"] == caso_seleccionado].iloc[0]
        def_caso_id = str(row_c["caso_id"])
        def_rnc = str(row_c["rnc"])
        def_razon = str(row_c["razon_social"])
        def_primer_anio = bool(row_c["es_primer_anio"])
        def_notas = str(row_c["notas"] or "")
    else:
        def_caso_id = "CASO-NUEVO-01"
        def_rnc = ""
        def_razon = ""
        def_primer_anio = True
        def_notas = ""

    with st.form("form_caso"):
        inp_caso_id = st.text_input("Código / Nombre del Caso o Proyecto", value=def_caso_id)
        inp_rnc = st.text_input("RNC", value=def_rnc)
        inp_razon = st.text_input("Razón Social", value=def_razon)
        inp_primer_anio = st.checkbox(
            "Primer año de operaciones (balances anteriores = RD$ 0.00 hasta cargar año previo)",
            value=def_primer_anio,
        )
        inp_notas = st.text_area("Notas del Caso", value=def_notas, height=70)
        btn_guardar_caso = st.form_submit_button("Crear / Guardar Caso")

    if btn_guardar_caso:
        if not inp_caso_id.strip() or not inp_razon.strip():
            st.error("Debe indicar el Código/Nombre del Caso y la Razón Social.")
        else:
            crear_o_actualizar_caso(inp_caso_id, inp_rnc, inp_razon, inp_primer_anio, inp_notas)
            st.success(f"Caso '{inp_caso_id.strip()}' guardado en base de datos.")
            st.rerun()

caso_activo = inp_caso_id.strip() if inp_caso_id.strip() else "CASO-NUEVO-01"
periodos_existentes = obtener_periodos_caso(caso_activo)

(
    tab_carga,
    tab_efectivo_anexos,
    tab_generar,
    tab_adjuntos,
    tab_historico,
    tab_guardian,
) = st.tabs(
    [
        "1. Carga IR-2 (A-1 / B-1 / Secciones)",
        "2. Efectivo Detallado y Anexos",
        "3. Generar Estados y Flujos",
        "4. Adjuntos Multiformato y Vista",
        "5. Histórico y Búsqueda",
        "6. Guardián IA y Módulos .PY",
    ]
)

with tab_carga:
    st.subheader("Carga Completa IR-2, Anexo A-1 y Anexo B-1 en Cualquier Orden")
    st.caption(
        "Cargue los periodos en el orden que desee (primero el año actual y luego el año anterior, o viceversa). "
        "Si activa sumar sobre existente, acumula sobre los valores guardados de ese periodo."
    )

    col_p1, col_p2, col_p3 = st.columns([2, 2, 2])
    with col_p1:
        periodo_carga = st.text_input(
            "Periodo Fiscal (AAAAMM, ej. 202609 o 202509)",
            value="202609" if caso_activo == "CASO-DEJA-202609" else "202612",
        )
    with col_p2:
        acumular_chk = st.checkbox("Sumar / acumular sobre lo ya guardado en este periodo", value=False)
    with col_p3:
        st.write("Periodos registrados:")
        st.write(", ".join(periodos_existentes) if periodos_existentes else "Ninguno aún")

    reconstruido_prev = reconstruir_periodo_desde_historico(caso_activo, periodo_carga.strip())
    base_a1 = (
        reconstruido_prev["A1"]
        if reconstruido_prev["A1"]
        else (DEFAULTS_202609["A1"] if caso_activo == "CASO-DEJA-202609" and periodo_carga.strip() == "202609" else {})
    )
    base_b1 = (
        reconstruido_prev["B1"]
        if reconstruido_prev["B1"]
        else (DEFAULTS_202609["B1"] if caso_activo == "CASO-DEJA-202609" and periodo_carga.strip() == "202609" else {})
    )

    ir2_vals_session: Dict[str, float] = st.session_state.setdefault(f"ir2_sec_{caso_activo}_{periodo_carga.strip()}", {})

    with st.form("form_ir2_completo"):
        st.markdown("### Secciones Complementarias IR-2 (Ajustes D, Liquidación E y Anticipos F)")
        sec_cols = st.columns(3)
        idx_s = 0
        for grupo_key, campos in IR2_COMPLEMENTOS_CAMPOS.items():
            with sec_cols[idx_s % 3]:
                st.markdown(f"**{grupo_key}**")
                for cod_s, desc_s, tipo_s in campos:
                    if tipo_s == "monto":
                        ir2_vals_session[cod_s] = st.number_input(
                            f"[{cod_s}] {desc_s}",
                            value=float(ir2_vals_session.get(cod_s, 0.0)),
                            step=1000.0,
                            format="%.2f",
                            key=f"ir2_{caso_activo}_{periodo_carga}_{cod_s}",
                        )
            idx_s += 1

        st.divider()
        c_a1, c_b1 = st.columns(2)
        valores_a1_input: Dict[str, float] = {}
        valores_b1_input: Dict[str, float] = {}

        with c_a1:
            st.markdown("### Anexo A-1 — Balance General (RD$)")
            for _, cod, grupo, desc, _, _ in A1_LINEAS:
                val_init = 0.0 if acumular_chk else float(base_a1.get(cod, 0.0))
                valores_a1_input[cod] = st.number_input(
                    f"[A-1 {cod}] {desc} ({grupo})",
                    value=val_init,
                    step=1000.0,
                    format="%.2f",
                    key=f"a1_{caso_activo}_{periodo_carga}_{cod}_{acumular_chk}",
                )

        with c_b1:
            st.markdown("### Anexo B-1 — Estado de Resultados (RD$)")
            for _, cod, grupo, desc, _, _ in B1_LINEAS:
                val_init = 0.0 if acumular_chk else float(base_b1.get(cod, 0.0))
                valores_b1_input[cod] = st.number_input(
                    f"[B-1 {cod}] {desc} ({grupo})",
                    value=val_init,
                    step=1000.0,
                    format="%.2f",
                    key=f"b1_{caso_activo}_{periodo_carga}_{cod}_{acumular_chk}",
                )

        btn_guardar_ir2 = st.form_submit_button("Guardar / Acumular IR-2 Completo en Histórico")

    if btn_guardar_ir2:
        crear_o_actualizar_caso(caso_activo, inp_rnc, inp_razon, inp_primer_anio, inp_notas)
        n_reg = guardar_entradas_periodo(
            caso_activo,
            periodo_carga.strip(),
            valores_a1_input,
            valores_b1_input,
            acumular_sobre_existente=acumular_chk,
        )
        st.success(f"Guardadas {n_reg} casillas de A-1 y B-1 junto con secciones IR-2 para el periodo {periodo_carga.strip()}.")
        st.rerun()

with tab_efectivo_anexos:
    st.subheader("Descomposición de Efectivo / Cajas Chicas y Anexos Complementarios IR-2")

    per_ef_an = st.text_input(
        "Periodo Fiscal para Efectivo y Anexos",
        value=periodos_existentes[-1] if periodos_existentes else "202609",
        key="per_ef_an_input",
    )

    st.markdown("### A. Detalle / Descomposición de Cajas, Cajas Chicas y Bancos (RD$)")
    with st.form("form_efectivo_detalle"):
        ec1, ec2, ec3 = st.columns(3)
        with ec1:
            tipo_cta = st.selectbox(
                "Tipo de Cuenta / Caja",
                [
                    "Caja Chica Administrativa",
                    "Caja Chica Transportación",
                    "Caja Chica Ventas",
                    "Caja Chica Recursos Humanos",
                    "Otra Caja Chica / Operativa",
                    "Cuenta Corriente / Ahorros Bancaria",
                ],
            )
            nombre_cta = st.text_input("Nombre o Identificador de Caja / Cuenta", value="Caja Chica Ventas 01")
        with ec2:
            banco_area = st.text_input("Banco / Departamento / Sucursal", value="Área Comercial")
            moneda_cta = st.selectbox("Moneda", ["RD$", "USD", "EUR"])
        with ec3:
            saldo_orig = st.number_input("Saldo en Moneda Original", value=0.0, step=500.0, format="%.2f")
            tasa_cb = st.number_input("Tasa de Cambio a RD$", value=1.0, step=0.1, format="%.4f")

        btn_add_ef = st.form_submit_button("Agregar Caja / Cuenta al Detalle")

    if btn_add_ef:
        crear_o_actualizar_caso(caso_activo, inp_rnc, inp_razon, inp_primer_anio, inp_notas)
        m_rd = agregar_cuenta_efectivo(caso_activo, per_ef_an, tipo_cta, nombre_cta, banco_area, moneda_cta, saldo_orig, tasa_cb)
        st.success(f"Registrada '{nombre_cta}' por RD$ {m_rd:,.2f}.")
        st.rerun()

    df_ef_det = obtener_descomposicion_efectivo(caso_activo, per_ef_an)
    if not df_ef_det.empty:
        st.dataframe(df_ef_det, use_container_width=True, hide_index=True)
        total_ef_det = round(float(df_ef_det["saldo_rd"].sum()), 2)
        st.info(f"Total Descomposición de Efectivo / Cajas Chicas ({per_ef_an}): RD$ {total_ef_det:,.2f}")
    else:
        st.caption("Sin cuentas o cajas chicas detalladas aún para este periodo.")

    st.divider()
    st.markdown("### B. Anexos Complementarios (Activos Fijos, CxC, CxP, D-1, H1/H2, I1/I2, J, K1/K2, etc.)")
    with st.form("form_anexo_comp"):
        ac1, ac2, ac3 = st.columns(3)
        with ac1:
            cod_anexo = st.selectbox(
                "Anexo / Control Complementario",
                [
                    "ANEXO_ACTIVOS_FIJOS",
                    "ANEXO_CUENTAS_POR_COBRAR",
                    "ANEXO_CUENTAS_POR_PAGAR",
                    "ANEXO_D1_PERDIDAS",
                    "ANEXO_H1_ACTIVOS_DEPRECIABLES",
                    "ANEXO_J_COSTO_VENTA",
                    "ANEXO_PERSONALIZADO",
                ],
            )
            titulo_anexo = st.text_input("Título o Descripción del Anexo", value="Control de Activos Fijos / Cartera")
        with ac2:
            ref_doc = st.text_input("Referencia / NCF / Factura / Código", value="REF-001")
            contraparte = st.text_input("Cliente / Suplidor / Activo / Concepto", value="Detalle de partida")
        with ac3:
            monto_anexo = st.number_input("Monto (RD$)", value=0.0, step=1000.0, format="%.2f")
            obs_anexo = st.text_input("Observación / Nota", value="")

        btn_add_an = st.form_submit_button("Guardar Partida en Anexo Complementario")

    if btn_add_an:
        crear_o_actualizar_caso(caso_activo, inp_rnc, inp_razon, inp_primer_anio, inp_notas)
        agregar_anexo_complementario(
            caso_activo,
            per_ef_an,
            cod_anexo,
            titulo_anexo,
            ref_doc,
            contraparte,
            monto_anexo,
            {"observacion": obs_anexo},
        )
        st.success(f"Partida agregada a {cod_anexo} (RD$ {monto_anexo:,.2f}).")
        st.rerun()

    df_an_comp = obtener_anexos_complementarios(caso_activo, per_ef_an)
    if not df_an_comp.empty:
        st.dataframe(df_an_comp, use_container_width=True, hide_index=True)

with tab_generar:
    st.subheader("Generación de Estados Financieros, Flujos de Capital y Efectivo")
    periodos_disp = obtener_periodos_caso(caso_activo)
    if not periodos_disp:
        st.warning("Aún no existen periodos guardados para este caso.")
    else:
        g_col1, g_col2, g_col3 = st.columns([2, 2, 2])
        with g_col1:
            periodo_actual_sel = st.selectbox(
                "Periodo Corriente / Actual",
                options=periodos_disp,
                index=len(periodos_disp) - 1,
            )
        with g_col2:
            otros_periodos = [p for p in periodos_disp if p != periodo_actual_sel]
            periodo_anterior_sel = st.selectbox(
                "Periodo Anterior para Comparativo (si fue cargado)",
                options=["-- Ninguno / Pendiente --"] + otros_periodos,
                index=1 if len(otros_periodos) >= 1 else 0,
            )
        with g_col3:
            btn_generar = st.button("Generar Estados Financieros")

        datos_act = reconstruir_periodo_desde_historico(caso_activo, periodo_actual_sel)
        if periodo_anterior_sel != "-- Ninguno / Pendiente --":
            datos_ant = reconstruir_periodo_desde_historico(caso_activo, periodo_anterior_sel)
            per_ant_label: Optional[str] = periodo_anterior_sel
        else:
            datos_ant = None
            per_ant_label = None

        df_ef_act = obtener_descomposicion_efectivo(caso_activo, periodo_actual_sel)
        ef_det_total = round(float(df_ef_act["saldo_rd"].sum()), 2) if not df_ef_act.empty else 0.0

        df_an_act = obtener_anexos_complementarios(caso_activo, periodo_actual_sel)
        comp_totals: Dict[str, float] = {}
        if not df_an_act.empty:
            for cod_a, grp in df_an_act.groupby("codigo_anexo"):
                comp_totals[str(cod_a)] = round(float(grp["monto_rd"].sum()), 2)

        ir2_vals_act = st.session_state.get(f"ir2_sec_{caso_activo}_{periodo_actual_sel}", {})

        paquete = calcular_paquete_ir2_completo(
            datos_actual=datos_act,
            datos_anterior=datos_ant,
            es_primer_anio=bool(inp_primer_anio),
            efectivo_detallado_rd=ef_det_total,
            complementos_por_anexo=comp_totals,
            ir2_secciones_valores=ir2_vals_act,
        )

        modo_str = "COMPARATIVO" if paquete["modo_comparativo"] else "CORRIENTE"
        if paquete["modo_comparativo"]:
            st.info(
                f"Modo COMPARATIVO activo: se detectó el periodo anterior '{per_ant_label}' en la base de datos."
            )
        else:
            st.info(
                "Modo CORRIENTE: el año anterior permanece en RD$ 0.00 hasta cargar un periodo previo."
            )

        if btn_generar:
            guardar_snapshot(caso_activo, periodo_actual_sel, per_ant_label, modo_str, paquete)
            st.success(f"Snapshot ({modo_str}) guardado para {periodo_actual_sel}.")

        st.markdown("### A. Estado de Resultados Conciliado (Base Anexo B-1 — RD$)")
        r = paquete["resultados"]
        filas_er = [
            ("Ingresos de Operaciones Netos (Casilla 1)", r["ingresos_operaciones_netos"][0], r["ingresos_operaciones_netos"][1]),
            ("Ingresos Financieros (Casilla 2)", r["ingresos_financieros"][0], r["ingresos_financieros"][1]),
            ("Ingresos Extraordinarios (Casilla 3)", r["ingresos_extraordinarios"][0], r["ingresos_extraordinarios"][1]),
            ("Total Ingresos (Casilla 4)", r["total_ingresos"][0], r["total_ingresos"][1]),
            ("Costo de Venta (Casilla 5)", r["costo_venta"][0], r["costo_venta"][1]),
            ("Utilidad Bruta", r["utilidad_bruta"][0], r["utilidad_bruta"][1]),
            ("Gastos Operativos", r["gastos_operativos"][0], r["gastos_operativos"][1]),
            ("Depreciación y Amortización (Casilla 9)", r["depreciacion_amortizacion"][0], r["depreciacion_amortizacion"][1]),
            ("Gastos Financieros (Casilla 12)", r["gastos_financieros"][0], r["gastos_financieros"][1]),
            ("Gastos Extraordinarios (Casilla 13)", r["gastos_extraordinarios"][0], r["gastos_extraordinarios"][1]),
            ("Total Costos y Gastos", r["total_costos_gastos"][0], r["total_costos_gastos"][1]),
            ("Beneficio (Pérdida) antes del Impuesto sobre la Renta (Casilla 14)", r["utilidad_antes_isr"][0], r["utilidad_antes_isr"][1]),
        ]
        st.dataframe(construir_tabla_estado(filas_er, paquete["modo_comparativo"], periodo_actual_sel, per_ant_label), use_container_width=True, hide_index=True)

        st.markdown("### B. Estado de Situación Financiera Conciliado (Base Anexo A-1 — RD$)")
        b = paquete["balance"]
        filas_bg = [
            ("Activos Corrientes (Casilla 1)", b["activo_corriente"][0], b["activo_corriente"][1]),
            ("Activos Fijos Bruto (Casilla 2)", b["activo_fijo"][0], b["activo_fijo"][1]),
            ("Inversiones (Casilla 3)", b["inversiones"][0], b["inversiones"][1]),
            ("Otros Activos (Casilla 4)", b["otros_activos"][0], b["otros_activos"][1]),
            ("Menos: Provisiones y Depreciación Acumulada (Casilla 5)", -b["provisiones_depreciacion"][0], -b["provisiones_depreciacion"][1]),
            ("TOTAL ACTIVOS (Casilla 6)", b["total_activos"][0], b["total_activos"][1]),
            ("Acreedores a Corto Plazo (Casilla 7)", b["pasivo_corriente"][0], b["pasivo_corriente"][1]),
            ("Acreedores a Largo Plazo (Casilla 8)", b["pasivo_no_corriente"][0], b["pasivo_no_corriente"][1]),
            ("TOTAL PASIVOS", b["total_pasivos"][0], b["total_pasivos"][1]),
            ("TOTAL PATRIMONIO (Casilla 10)", b["total_patrimonio"][0], b["total_patrimonio"][1]),
            ("TOTAL PASIVOS Y PATRIMONIO (Casilla 11)", b["total_pasivo_patrimonio"][0], b["total_pasivo_patrimonio"][1]),
        ]
        st.dataframe(construir_tabla_estado(filas_bg, paquete["modo_comparativo"], periodo_actual_sel, per_ant_label), use_container_width=True, hide_index=True)

        if abs(b["descuadre_actual"]) > 0.009:
            st.error(f"Diferencia de cuadre en Balance Actual ({periodo_actual_sel}): RD$ {b['descuadre_actual']:,.2f}.")
        else:
            st.success(f"Balance General del periodo {periodo_actual_sel} cuadrado.")

        st.markdown("### C. Estado de Flujos de Capital / Cambios en el Patrimonio (RD$)")
        cap = paquete["capital"]
        filas_cap = [
            ("Capital Suscrito y Pagado (10.1)", cap["capital_suscrito_pagado"][0], cap["capital_suscrito_pagado"][1]),
            ("Reserva Legal (10.2)", cap["reserva_legal"][0], cap["reserva_legal"][1]),
            ("Superávit Revaluación de Activos (10.3)", cap["superavit_revaluacion"][0], cap["superavit_revaluacion"][1]),
            ("Beneficios (Pérdidas) de Ejercicios Anteriores (10.4)", cap["utilidades_anteriores"][0], cap["utilidades_anteriores"][1]),
            ("Beneficio (Pérdida) del Ejercicio Actual (10.5)", cap["utilidad_periodo"][0], cap["utilidad_periodo"][1]),
            ("Otras Reservas (10.6)", cap["otras_reservas"][0], cap["otras_reservas"][1]),
        ]
        st.dataframe(construir_tabla_estado(filas_cap, paquete["modo_comparativo"], periodo_actual_sel, per_ant_label), use_container_width=True, hide_index=True)

        st.markdown("### D. Estado de Flujo de Efectivo y Determinación IR-2 (RD$)")
        ef = paquete["efectivo"]
        liq = paquete["ir2_liquidacion"]
        col_f1, col_f2 = st.columns(2)
        with col_f1:
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Flujo de Efectivo": "Actividades de Operación", "Monto (RD$)": ef["flujo_operacion"]},
                        {"Flujo de Efectivo": "Actividades de Inversión", "Monto (RD$)": ef["flujo_inversion"]},
                        {"Flujo de Efectivo": "Actividades de Financiamiento", "Monto (RD$)": ef["flujo_financiamiento"]},
                        {"Flujo de Efectivo": "Variación Neta de Efectivo", "Monto (RD$)": ef["variacion_neta"]},
                        {"Flujo de Efectivo": "Efectivo Inicial", "Monto (RD$)": ef["efectivo_inicial"]},
                        {"Flujo de Efectivo": "Efectivo Final (Casilla 1.1)", "Monto (RD$)": ef["efectivo_final"]},
                    ]
                ),
                use_container_width=True,
                hide_index=True,
            )
        with col_f2:
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Liquidación IR-2": "Renta Neta Imponible (D.6)", "Monto (RD$)": liq["renta_neta_imponible_d6"]},
                        {"Liquidación IR-2": "ISR Determinado (E.1)", "Monto (RD$)": liq["isr_determinado_e1"]},
                        {"Liquidación IR-2": "Créditos y Anticipos (E.2-E.4)", "Monto (RD$)": liq["creditos_anticipos_e2_e4"]},
                        {"Liquidación IR-2": "Impuesto a Pagar / Saldo a Favor (E.5)", "Monto (RD$)": liq["impuesto_a_pagar_e5"]},
                    ]
                ),
                use_container_width=True,
                hide_index=True,
            )

with tab_adjuntos:
    st.subheader("Adjuntar Formatos (PDF, Excel, CSV, TXT, DOCX, Imágenes/OCR) y Ver en Pantalla")
    per_adj = st.text_input("Periodo Fiscal del Adjunto", value=periodos_existentes[-1] if periodos_existentes else "202609", key="per_adj_input")
    archivos_subidos = st.file_uploader(
        "Seleccione uno o varios archivos soportados",
        type=["pdf", "xlsx", "xls", "csv", "tsv", "txt", "md", "json", "docx", "png", "jpg", "jpeg", "webp"],
        accept_multiple_files=True,
    )

    if archivos_subidos and st.button("Procesar y Guardar Adjuntos en Caso"):
        crear_o_actualizar_caso(caso_activo, inp_rnc, inp_razon, inp_primer_anio, inp_notas)
        for up in archivos_subidos:
            raw_bytes = up.getvalue()
            txt_ext, nums_ext = extraer_texto_y_montos_archivo(up.name, raw_bytes)
            resumen_str = f"Extraídos {len(nums_ext)} importes numéricos | Muestra: {nums_ext[:6]}"
            guardar_adjunto_archivo(caso_activo, per_adj, up.name, len(raw_bytes), txt_ext, resumen_str)
        st.success(f"Se procesaron y guardaron {len(archivos_subidos)} archivo(s).")
        st.rerun()

    df_adj = obtener_adjuntos(caso_activo)
    if not df_adj.empty:
        st.dataframe(df_adj[["adjunto_id", "periodo_fiscal", "nombre_archivo", "extension", "tamano_bytes", "resumen_ia", "cargado_en"]], use_container_width=True, hide_index=True)
        sel_adj_id = st.selectbox("Ver Contenido Extraído en Pantalla", options=df_adj["adjunto_id"].tolist())
        fila_sel = df_adj[df_adj["adjunto_id"] == sel_adj_id].iloc[0]
        st.markdown(f"**Archivo:** `{fila_sel['nombre_archivo']}` ({fila_sel['periodo_fiscal']})")
        st.text_area("Contenido / Texto Extraído en Pantalla", value=str(fila_sel["texto_extraido"]), height=260)
    else:
        st.caption("No hay archivos adjuntos guardados para este caso.")

with tab_historico:
    st.subheader("Búsqueda y Reconstrucción Histórica en Base de Datos")
    b_col1, b_col2 = st.columns([2, 3])
    with b_col1:
        filtro_caso = st.selectbox("Filtrar por Caso", options=["TODOS"] + listar_casos()["caso_id"].tolist())
    with b_col2:
        texto_b = st.text_input("Buscar por periodo, RNC, razón social o código de casilla (ej. 202609, 1.1, 202509)")

    df_hist = buscar_historico(caso_id=filtro_caso, texto_busqueda=texto_b)
    st.dataframe(df_hist, use_container_width=True, hide_index=True)

with tab_guardian:
    st.subheader("Guardián de Funciones Aprobadas, Respaldo IA y Adaptador de Módulos .PY")
    st.caption(
        "Verifica y retoma automáticamente funciones aprobadas ante cualquier actualización; "
        "además permite crear o subir un módulo independiente en Python (.py) para adaptarlo e integrarlo como complemento."
    )

    if st.button("Ejecutar Verificación y Auto-Retoma de Funciones Aprobadas"):
        verificar_y_retomar_funciones_aprobadas()
        st.success("Verificación completada.")
        st.rerun()

    rep_guard = verificar_y_retomar_funciones_aprobadas()
    if rep_guard:
        st.dataframe(pd.DataFrame(rep_guard), use_container_width=True, hide_index=True)

    st.divider()
    st.markdown("### Crear o Adaptar Módulo Independiente en Python (.py) como Complemento")
    plantilla_py = """def calcular_control_cartera_cxc(facturas_df: pd.DataFrame) -> Dict[str, Any]:
    if facturas_df is None or facturas_df.empty:
        return {"total_cxc": 0.0, "cantidad_partidas": 0}
    total = round(float(facturas_df["monto_rd"].sum()), 2) if "monto_rd" in facturas_df.columns else 0.0
    return {"total_cxc": total, "cantidad_partidas": int(len(facturas_df))}
"""
    with st.form("form_modulo_py"):
        nom_mod = st.text_input("Nombre del Módulo Independiente (.py)", value="modulo_control_cxc.py")
        tipo_comp = st.selectbox(
            "Clasificación del Complemento",
            ["ANEXO_COMPLEMENTARIO", "CONTROL_ACTIVOS", "CARTERA_CXC_CXP", "AUDITORIA_IR2"],
        )
        cod_mod = st.text_area("Código Python del Módulo Independiente", value=plantilla_py, height=200)
        btn_adaptar = st.form_submit_button("Analizar, Adaptar e Integrar Módulo .PY")

    if btn_adaptar:
        res_mod = adaptar_y_registrar_modulo_independiente(nom_mod, cod_mod, tipo_comp)
        if res_mod["ok"]:
            st.success(res_mod["mensaje"])
            st.info(res_mod["diagnostico"]["resumen"])
            st.rerun()
        else:
            st.error(res_mod["mensaje"])

    mods_act = listar_modulos_complementarios()
    if mods_act:
        st.markdown("### Módulos Complementarios Integrados")
        st.dataframe(pd.DataFrame(mods_act), use_container_width=True, hide_index=True)
