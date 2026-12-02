import json
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

import pandas as pd
import streamlit as st

# ==============================================================================
# CONFIGURACIÓN GENERAL Y ESTILO CLARO / GRIS SUAVE / NEGRO
# Autor: Lic. Pedro Baldera | Baldera Santos y Asociados, SRL (BASA)
# ==============================================================================
st.set_page_config(
    page_title="BASA | Estados Financieros y Flujos (A-1 / B-1)",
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
            margin-bottom: 10px;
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

DB_PATH = "basa_estados_financieros_historico.db"

# Referencia normativa / cumplimiento RD (cadena cerrada correctamente)
marco_cumplimiento_rd: str = (
    "Normativa contable y fiscal RD: Ley 11-92 (Código Tributario), "
    "Anexos A-1 (Balance General) y B-1 (Estado de Resultados) DGII, "
    "y NIIF / NIIF para PYMES."
)

# ==============================================================================
# ESTRUCTURA BASE ANEXO A-1 (BALANCE GENERAL RD$) Y ANEXO B-1 (RESULTADOS RD$)
# ==============================================================================
A1_LINEAS = [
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

B1_LINEAS = [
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

DEFAULTS_202609 = {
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


# ==============================================================================
# PERSISTENCIA HISTÓRICA (SQLITE) — CARGA EN CUALQUIER ORDEN Y RECONSTRUCCIÓN
# ==============================================================================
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
            UNIQUE(caso_id, periodo_fiscal, anexo, codigo_casilla),
            FOREIGN KEY (caso_id) REFERENCES casos_proyectos(caso_id)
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
            generado_en TEXT NOT NULL,
            FOREIGN KEY (caso_id) REFERENCES casos_proyectos(caso_id)
        )
        """
    )
    conn.commit()
    conn.close()


def crear_o_actualizar_caso(
    caso_id: str, rnc: str, razon_social: str, es_primer_anio: bool, notas: str = ""
) -> None:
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
        (
            caso_id.strip(),
            rnc.strip(),
            razon_social.strip(),
            int(es_primer_anio),
            notas.strip(),
            datetime.now().isoformat(),
        ),
    )
    conn.commit()
    conn.close()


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
                    """
                    SELECT monto_rd FROM entradas_periodo
                    WHERE caso_id = ? AND periodo_fiscal = ? AND anexo = ? AND codigo_casilla = ?
                    """,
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
    cur.execute(
        "SELECT DISTINCT periodo_fiscal FROM entradas_periodo WHERE caso_id = ? ORDER BY periodo_fiscal ASC",
        (caso_id,),
    )
    rows = [r[0] for r in cur.fetchall()]
    conn.close()
    return rows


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
        anexo = row["anexo"]
        cod = row["codigo_casilla"]
        monto = float(row["monto_rd"] or 0.0)
        res.setdefault(anexo, {})[cod] = monto
    return res


def guardar_snapshot(
    caso_id: str, periodo_actual: str, periodo_anterior: Optional[str], modo: str, payload: Dict[str, Any]
) -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO snapshots_generados (caso_id, periodo_actual, periodo_anterior, modo_generacion, payload_json, generado_en)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (caso_id, periodo_actual, periodo_anterior, modo, json.dumps(payload, ensure_ascii=False), datetime.now().isoformat()),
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


# ==============================================================================
# MOTOR FINANCIERO: ESTADOS FINANCIEROS, FLUJOS DE CAPITAL Y EFECTIVO
# ==============================================================================
def _calc_variacion(actual: float, anterior: Optional[float], tiene_comparativo: bool):
    if not tiene_comparativo or anterior is None:
        return 0.0, None
    variacion = round(actual - anterior, 2)
    pct = None if anterior == 0 else round((variacion / abs(anterior)) * 100.0, 2)
    return variacion, pct


def calcular_paquete_financiero(
    datos_actual: Dict[str, Dict[str, float]],
    datos_anterior: Optional[Dict[str, Dict[str, float]]],
    es_primer_anio: bool,
) -> Dict[str, Any]:
    tiene_anterior = bool(
        datos_anterior is not None
        and (len(datos_anterior.get("A1", {})) > 0 or len(datos_anterior.get("B1", {})) > 0)
    )
    modo_comparativo = tiene_anterior

    a1_act = datos_actual.get("A1", {})
    b1_act = datos_actual.get("B1", {})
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
        var_cxc = var_inv = var_cxp = 0.0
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
        },
    }


def construir_tabla_estado(
    filas: List[tuple], modo_comparativo: bool, per_act: str, per_ant: Optional[str]
) -> pd.DataFrame:
    records = []
    for etiqueta, val_act, val_ant in filas:
        val_act_r = round(float(val_act or 0.0), 2)
        if modo_comparativo:
            val_ant_r = round(float(val_ant or 0.0), 2)
            var_rd, var_pct = _calc_variacion(val_act_r, val_ant_r, True)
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


# ==============================================================================
# INTERFAZ PRINCIPAL DE LA APLICACIÓN
# ==============================================================================
init_db()

if listar_casos().empty:
    crear_o_actualizar_caso(
        caso_id="CASO-DEJA-202609",
        rnc="131224385",
        razon_social="DEJA INDUSTRIAL EIRL",
        es_primer_anio=False,
        notas="Caso inicial conciliado Periodo Fiscal 202609 (Anexos A-1 y B-1).",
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
        <div class="basa-title">Sistema de Estados Financieros, Flujos de Capital y Efectivo (Anexos A-1 y B-1 — RD$)</div>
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

tab_carga, tab_generar, tab_historico = st.tabs(
    [
        "1. Carga Libre de Periodos (A-1 y B-1)",
        "2. Generar Estados, Capital y Efectivo",
        "3. Histórico, Reconstrucción y Búsqueda",
    ]
)

with tab_carga:
    st.subheader("Registro y Acumulación de Periodos en Cualquier Orden")
    st.caption(
        "Puede cargar primero el año actual y después el año anterior (o en cualquier orden). "
        "Si activa sumar sobre existente, acumula encima del saldo guardado para ese periodo."
    )

    col_p1, col_p2, col_p3 = st.columns([2, 2, 2])
    with col_p1:
        periodo_carga = st.text_input(
            "Periodo Fiscal a Cargar / Actualizar (AAAAMM, ej. 202609 o 202509)",
            value="202609" if caso_activo == "CASO-DEJA-202609" else "202612",
        )
    with col_p2:
        acumular_chk = st.checkbox("Sumar / acumular sobre lo ya guardado en este periodo", value=False)
    with col_p3:
        st.write("Periodos ya registrados en este caso:")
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

    with st.form("form_montos_anexos"):
        c_a1, c_b1 = st.columns(2)
        valores_a1_input: Dict[str, float] = {}
        valores_b1_input: Dict[str, float] = {}

        with c_a1:
            st.markdown("### Anexo A-1 — Balance General (Monto RD$)")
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
            st.markdown("### Anexo B-1 — Estado de Resultados (Monto RD$)")
            for _, cod, grupo, desc, _, _ in B1_LINEAS:
                val_init = 0.0 if acumular_chk else float(base_b1.get(cod, 0.0))
                valores_b1_input[cod] = st.number_input(
                    f"[B-1 {cod}] {desc} ({grupo})",
                    value=val_init,
                    step=1000.0,
                    format="%.2f",
                    key=f"b1_{caso_activo}_{periodo_carga}_{cod}_{acumular_chk}",
                )

        btn_guardar_periodo = st.form_submit_button("Guardar / Acumular Montos (RD$) en Histórico")

    if btn_guardar_periodo:
        crear_o_actualizar_caso(caso_activo, inp_rnc, inp_razon, inp_primer_anio, inp_notas)
        n_reg = guardar_entradas_periodo(
            caso_activo,
            periodo_carga.strip(),
            valores_a1_input,
            valores_b1_input,
            acumular_sobre_existente=acumular_chk,
        )
        st.success(
            f"Se guardaron {n_reg} casillas (Anexo A-1 y B-1) para el caso '{caso_activo}', "
            f"periodo '{periodo_carga.strip()}'."
        )
        st.rerun()

with tab_generar:
    st.subheader("Generación de Estados Financieros, Flujos de Capital y Efectivo")

    periodos_disp = obtener_periodos_caso(caso_activo)
    if not periodos_disp:
        st.warning("Aún no existen periodos guardados para este caso. Registre montos en la pestaña '1. Carga Libre de Periodos'.")
    else:
        g_col1, g_col2, g_col3 = st.columns([2, 2, 2])
        with g_col1:
            periodo_actual_sel = st.selectbox(
                "Periodo Corriente / Actual a Generar",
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

        paquete = calcular_paquete_financiero(
            datos_actual=datos_act,
            datos_anterior=datos_ant,
            es_primer_anio=bool(inp_primer_anio),
        )

        if paquete["modo_comparativo"]:
            st.info(
                f"Modo COMPARATIVO activo: se detectó el periodo anterior '{per_ant_label}' cargado en la base de datos. "
                f"Se muestran montos actuales vs. anteriores, Variación del Periodo (RD$) y % Variación."
            )
            modo_str = "COMPARATIVO"
        else:
            if inp_primer_anio:
                st.info(
                    "Modo CORRIENTE (Primer año de operaciones): los balances anteriores se mantienen en RD$ 0.00. "
                    "Cuando cargue el año anterior posteriormente y vuelva a generar, el comparativo se completará."
                )
            else:
                st.warning(
                    "Modo CORRIENTE (Año anterior pendiente): no hay un periodo anterior cargado/seleccionado. "
                    "El año anterior queda en RD$ 0.00 hasta que se registre y se genere nuevamente."
                )
            modo_str = "CORRIENTE"

        if btn_generar:
            guardar_snapshot(caso_activo, periodo_actual_sel, per_ant_label, modo_str, paquete)
            st.success(f"Generación guardada en histórico ({modo_str}) para el periodo {periodo_actual_sel}.")

        st.markdown("### A. Estado de Resultados Conciliado (Base Anexo B-1 — RD$)")
        r = paquete["resultados"]
        filas_er = [
            ("Ingresos de Operaciones Netos (Casilla 1)", r["ingresos_operaciones_netos"][0], r["ingresos_operaciones_netos"][1]),
            ("Ingresos Financieros (Casilla 2)", r["ingresos_financieros"][0], r["ingresos_financieros"][1]),
            ("Ingresos Extraordinarios (Casilla 3)", r["ingresos_extraordinarios"][0], r["ingresos_extraordinarios"][1]),
            ("Total Ingresos (Casilla 4)", r["total_ingresos"][0], r["total_ingresos"][1]),
            ("Costo de Venta (Casilla 5)", r["costo_venta"][0], r["costo_venta"][1]),
            ("Utilidad Bruta", r["utilidad_bruta"][0], r["utilidad_bruta"][1]),
            ("Gastos Operativos (Personal, Servicios, Arrend., Repres., Otros)", r["gastos_operativos"][0], r["gastos_operativos"][1]),
            ("Depreciación y Amortización (Casilla 9)", r["depreciacion_amortizacion"][0], r["depreciacion_amortizacion"][1]),
            ("Gastos Financieros (Casilla 12)", r["gastos_financieros"][0], r["gastos_financieros"][1]),
            ("Gastos Extraordinarios (Casilla 13)", r["gastos_extraordinarios"][0], r["gastos_extraordinarios"][1]),
            ("Total Costos y Gastos", r["total_costos_gastos"][0], r["total_costos_gastos"][1]),
            ("Beneficio (Pérdida) antes del Impuesto sobre la Renta (Casilla 14)", r["utilidad_antes_isr"][0], r["utilidad_antes_isr"][1]),
        ]
        df_er = construir_tabla_estado(filas_er, paquete["modo_comparativo"], periodo_actual_sel, per_ant_label)
        st.dataframe(df_er, use_container_width=True, hide_index=True)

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
        df_bg = construir_tabla_estado(filas_bg, paquete["modo_comparativo"], periodo_actual_sel, per_ant_label)
        st.dataframe(df_bg, use_container_width=True, hide_index=True)

        if abs(b["descuadre_actual"]) > 0.009:
            st.error(
                f"Diferencia de cuadre en Balance Actual ({periodo_actual_sel}): "
                f"Total Activos RD$ {b['total_activos'][0]:,.2f} vs. Total Pasivos y Patrimonio RD$ {b['total_pasivo_patrimonio'][0]:,.2f} "
                f"(Diferencia: RD$ {b['descuadre_actual']:,.2f})."
            )
        else:
            st.success(f"Balance General del periodo {periodo_actual_sel} cuadrado (Total Activos = Total Pasivos y Patrimonio).")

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
        df_cap = construir_tabla_estado(filas_cap, paquete["modo_comparativo"], periodo_actual_sel, per_ant_label)
        st.dataframe(df_cap, use_container_width=True, hide_index=True)

        st.markdown("### D. Estado de Flujo de Efectivo (RD$)")
        ef = paquete["efectivo"]
        df_ef = pd.DataFrame(
            [
                {"Componente del Flujo de Efectivo": "Efectivo Neto en Actividades de Operación", "Monto (RD$)": ef["flujo_operacion"]},
                {"Componente del Flujo de Efectivo": "Efectivo Neto en Actividades de Inversión", "Monto (RD$)": ef["flujo_inversion"]},
                {"Componente del Flujo de Efectivo": "Efectivo Neto en Actividades de Financiamiento", "Monto (RD$)": ef["flujo_financiamiento"]},
                {"Componente del Flujo de Efectivo": "Variación Neta de Efectivo del Periodo", "Monto (RD$)": ef["variacion_neta"]},
                {"Componente del Flujo de Efectivo": "Efectivo al Inicio del Periodo", "Monto (RD$)": ef["efectivo_inicial"]},
                {"Componente del Flujo de Efectivo": "Efectivo al Final del Periodo (Cajas y Bancos 1.1)", "Monto (RD$)": ef["efectivo_final"]},
            ]
        )
        st.dataframe(df_ef, use_container_width=True, hide_index=True)

with tab_historico:
    st.subheader("Búsqueda y Reconstrucción Histórica en Base de Datos")
    b_col1, b_col2 = st.columns([2, 3])
    with b_col1:
        filtro_caso = st.selectbox("Filtrar por Caso", options=["TODOS"] + listar_casos()["caso_id"].tolist())
    with b_col2:
        texto_b = st.text_input("Buscar por periodo, RNC, razón social o código de casilla (ej. 202609, 1.1, 202509)")

    df_hist = buscar_historico(caso_id=filtro_caso, texto_busqueda=texto_b)
    st.dataframe(df_hist, use_container_width=True, hide_index=True)
