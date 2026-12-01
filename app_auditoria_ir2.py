import ast
import hashlib
import importlib
import io
import json
import math
import os
import re
import shutil
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import requests
import streamlit as st

# ==============================================================================
# 1. CONFIGURACIÓN GENERAL (HASTA 10 GB) Y ESTILO DE ALTA LEGIBILIDAD
# ==============================================================================
MAX_UPLOAD_MB = 10240  # 10 GB
BASE_DIR = Path(".")
CONFIG_DIR = BASE_DIR / ".streamlit"
CONFIG_FILE = CONFIG_DIR / "config.toml"
DATA_DIR = BASE_DIR / "data"
BACKUP_DIR = DATA_DIR / "backups"
PLANTILLAS_DIR = DATA_DIR / "plantillas_ir2"
DB_PATH = DATA_DIR / "auditoria_expedientes.db"
ESTADOS_EXPEDIENTE = ["BORRADOR", "EN_PROCESO", "EN_REVISION", "AUDITADO", "CERRADO"]

MODELOS_INFORME_ICPARD = [
    "Entidades Privadas No Cotizadas (Marco de Imagen Fiel · NIIF / NIIF para PYMES)",
    "Entidades No Cotizadas con Marco de Cumplimiento con Fines Generales",
    "Entidades Cotizadas / Listadas (Opinión Limpia + NIA 701 / NIA 720)",
    "Estados Financieros Consolidados (Entidades Cotizadas / Grupo + Anexo NIA 720)",
]


def asegurar_config_10gb() -> None:
    """Garantiza que .streamlit/config.toml tenga maxUploadSize = 10240 (10 GB)."""
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        if CONFIG_FILE.exists():
            contenido = CONFIG_FILE.read_text(encoding="utf-8")
            if "maxUploadSize" not in contenido:
                if "[server]" in contenido:
                    contenido = contenido.replace("[server]", f"[server]\nmaxUploadSize = {MAX_UPLOAD_MB}", 1)
                else:
                    contenido = f"{contenido.rstrip()}\n\n[server]\nmaxUploadSize = {MAX_UPLOAD_MB}\n"
                CONFIG_FILE.write_text(contenido, encoding="utf-8")
        else:
            CONFIG_FILE.write_text(
                f"[server]\nmaxUploadSize = {MAX_UPLOAD_MB}\nheadless = false\n",
                encoding="utf-8",
            )
    except Exception:
        pass


asegurar_config_10gb()

st.set_page_config(
    page_title="Sistema Integral de Auditoría, IR-2 y EEFF (NIIF / NIA / ICPARD - RD)",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

DGII_ZIP_URL = "https://dgii.gov.do/app/WebApps/Consultas/RNC/DGII_RNC.zip"

st.markdown(
    """
    <style>
        .stApp {
            background-color: #f8f9fa;
            color: #111827;
        }
        section[data-testid="stSidebar"] {
            background-color: #ffffff;
            border-right: 1px solid #d1d5db;
        }
        h1, h2, h3, h4, label, p, span, div {
            color: #111827;
        }
        .stTextInput input, .stTextArea textarea, .stSelectbox div[data-baseweb="select"] > div {
            background-color: #ffffff !important;
            color: #111827 !important;
        }
        .report-sheet {
            background-color: #ffffff;
            color: #111827;
            border: 1px solid #d1d5db;
            border-radius: 8px;
            padding: 20px;
            margin-bottom: 16px;
        }
        @media print {
            section[data-testid="stSidebar"], .stTabs [data-baseweb="tab-list"], .stButton, .stDownloadButton, header {
                display: none !important;
            }
            .stApp {
                background-color: #ffffff !important;
            }
        }
    </style>
    """,
    unsafe_allow_html=True,
)


# ==============================================================================
# 2. UTILIDADES NUMÉRICAS (FILTRO >= 0.01, REDONDEO SIN DECIMALES) Y SHA-256
# ==============================================================================
def normalizar_id_fiscal(valor: Any) -> str:
    return "".join(ch for ch in str(valor or "") if ch.isdigit())


def detectar_tipo_persona(id_fiscal: str) -> str:
    digitos = normalizar_id_fiscal(id_fiscal)
    if len(digitos) == 11:
        return "FISICA"
    if len(digitos) == 9:
        return "JURIDICA"
    return "OTRO"


def sanear_json(obj: Any) -> Any:
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    if isinstance(obj, dict):
        return {str(k): sanear_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [sanear_json(item) for item in obj]
    if isinstance(obj, (str, int, bool)) or obj is None:
        return obj
    return str(obj)


def calcular_hash_contenido(payload: dict[str, Any]) -> str:
    saneado = sanear_json(payload)
    canonico = json.dumps(saneado, ensure_ascii=False, sort_keys=True, allow_nan=False)
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


def parsear_monto_bruto(texto_num: Any) -> float:
    """Convierte montos con comas o puntos decimales/miles (ej. 2,716,156.18 o 5.555.00 o (293,830.62)) a float."""
    if texto_num is None:
        return 0.0
    if isinstance(texto_num, (int, float)):
        val = float(texto_num)
        return 0.0 if (math.isnan(val) or math.isinf(val)) else val

    limpio = (
        str(texto_num)
        .strip()
        .replace("RD$", "")
        .replace("US$", "")
        .replace("$", "")
        .replace("Α", "A")
        .replace("Ν", "N")
        .strip()
    )
    if not limpio:
        return 0.0

    negativo = False
    if limpio.startswith("(") and limpio.endswith(")"):
        negativo = True
        limpio = limpio[1:-1].strip()
    if limpio.startswith("-"):
        negativo = True
        limpio = limpio[1:].strip()

    # Caso estándar RD/US: 2,716,156.18
    if re.fullmatch(r"\d{1,3}(?:,\d{3})*(?:\.\d+)?", limpio):
        limpio = limpio.replace(",", "")
    # Caso con múltiples puntos (ej. 5.555.00 en algunos OCR/PDFs DGII)
    elif limpio.count(".") > 1 and "," not in limpio:
        partes = limpio.split(".")
        limpio = "".join(partes[:-1]) + "." + partes[-1]
    # Caso europeo/coma decimal: 2.716.156,18
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})*(?:,\d+)?", limpio):
        if "," in limpio:
            p_ent, p_dec = limpio.rsplit(",", 1)
            limpio = p_ent.replace(".", "") + "." + p_dec
        else:
            limpio = limpio.replace(".", "")
    else:
        limpio = limpio.replace(",", "")

    try:
        val = float(limpio)
        if math.isnan(val) or math.isinf(val):
            return 0.0
        return -val if negativo else val
    except ValueError:
        return 0.0


def filtrar_y_redondear_sin_decimales(
    df: pd.DataFrame,
    columnas_monto: list[str],
    umbral_minimo: float = 0.01,
) -> pd.DataFrame:
    """Excluye cuentas con valor absoluto < 0.01 y redondea montos a enteros sin decimales."""
    if not isinstance(df, pd.DataFrame) or df.empty:
        return df.copy() if isinstance(df, pd.DataFrame) else pd.DataFrame()

    out = df.copy()
    col_ref = None
    for cand in ["Monto_Ajustado", "Monto_Base", "Monto", "Saldo_En_Situacion", "Valor"]:
        if cand in out.columns:
            col_ref = cand
            break
    if col_ref is None and columnas_monto:
        col_ref = columnas_monto[0]

    if col_ref is not None:
        vals_ref = pd.to_numeric(out[col_ref], errors="coerce").fillna(0.0)
        out = out[vals_ref.abs() >= umbral_minimo].copy()

    for col in columnas_monto:
        if col in out.columns:
            serie = pd.to_numeric(out[col], errors="coerce").fillna(0.0)
            out[col] = serie.apply(lambda x: int(round(float(x))))

    return out.reset_index(drop=True)


def fmt_entero(val: Any) -> str:
    num = parsear_monto_bruto(val)
    return f"{int(round(num)):,}"


# ==============================================================================
# 3. PADRÓN OFICIAL DGII (CACHÉ CADA 20 MINUTOS + BÚSQUEDA BIDIRECCIONAL)
# ==============================================================================
@st.cache_data(ttl=1200, show_spinner="Sincronizando padrón oficial DGII (actualización cada 20 min)...")
def cargar_padron_dgii() -> pd.DataFrame:
    headers = {"User-Agent": "Mozilla/5.0"}
    resp = requests.get(DGII_ZIP_URL, headers=headers, timeout=35)
    resp.raise_for_status()

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        txt_files = [f for f in zf.namelist() if f.upper().endswith(".TXT")]
        if not txt_files:
            raise FileNotFoundError("No se encontró el archivo TXT dentro del ZIP de la DGII.")

        with zf.open(txt_files[0]) as f:
            df = pd.read_csv(
                f,
                sep="|",
                header=None,
                encoding="latin-1",
                usecols=[0, 1, 2, 9],
                names=["rnc", "razon_social", "nombre_comercial", "estado"],
                dtype=str,
                on_bad_lines="skip",
            )

    df["rnc"] = df["rnc"].fillna("").str.strip().str.replace("-", "", regex=False)
    df["razon_social"] = df["razon_social"].fillna("").str.strip()
    df["nombre_comercial"] = df["nombre_comercial"].fillna("").str.strip()
    df["estado"] = df["estado"].fillna("").str.strip()
    df = df[df["rnc"] != ""].drop_duplicates(subset=["rnc"], keep="first")
    return df


def buscar_dgii_por_rnc(rnc_input: str) -> dict[str, str] | None:
    limpio = normalizar_id_fiscal(rnc_input)
    if not limpio:
        return None
    df = cargar_padron_dgii()
    match = df[df["rnc"] == limpio]
    if match.empty:
        return None
    fila = match.iloc[0]
    return {
        "rnc": str(fila["rnc"]),
        "razon_social": str(fila["razon_social"]),
        "nombre_comercial": str(fila["nombre_comercial"]),
        "estado": str(fila["estado"]),
    }


def buscar_dgii_por_nombre(texto: str, limite: int = 30) -> pd.DataFrame:
    consulta = str(texto or "").strip().upper()
    if len(consulta) < 3:
        return pd.DataFrame(columns=["rnc", "razon_social", "nombre_comercial", "estado"])
    df = cargar_padron_dgii()
    mask = (
        df["razon_social"].str.upper().str.contains(consulta, na=False, regex=False)
        | df["nombre_comercial"].str.upper().str.contains(consulta, na=False, regex=False)
    )
    return df[mask].head(limite)


# ==============================================================================
# 4. MOTOR DE BASE DE DATOS SQLITE (MULTI-ENTIDAD, BANCO MULTI-PERÍODO Y LOG)
# ==============================================================================
def _get_conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    PLANTILLAS_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def inicializar_bd() -> None:
    with _get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS entidades (
                id_fiscal TEXT PRIMARY KEY,
                tipo_persona TEXT NOT NULL DEFAULT 'JURIDICA',
                razon_social TEXT NOT NULL DEFAULT '',
                nombre_comercial TEXT NOT NULL DEFAULT '',
                estado_dgii TEXT NOT NULL DEFAULT '',
                notas_generales TEXT NOT NULL DEFAULT '',
                creado_en TEXT NOT NULL,
                actualizado_en TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS periodos_expediente (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_fiscal TEXT NOT NULL,
                periodo_fiscal TEXT NOT NULL,
                estado_expediente TEXT NOT NULL DEFAULT 'EN_PROCESO',
                archivo_origen TEXT NOT NULL DEFAULT '',
                hash_contenido TEXT NOT NULL DEFAULT '',
                datos_json TEXT NOT NULL DEFAULT '{}',
                notas_periodo TEXT NOT NULL DEFAULT '',
                creado_en TEXT NOT NULL,
                actualizado_en TEXT NOT NULL,
                UNIQUE(id_fiscal, periodo_fiscal),
                FOREIGN KEY (id_fiscal) REFERENCES entidades(id_fiscal) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS bitacora_expediente (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_fiscal TEXT NOT NULL,
                periodo_fiscal TEXT NOT NULL,
                accion TEXT NOT NULL,
                detalle TEXT NOT NULL DEFAULT '',
                registrado_en TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS plantillas_ir2 (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre_plantilla TEXT UNIQUE NOT NULL,
                descripcion TEXT NOT NULL DEFAULT '',
                origen_archivo TEXT NOT NULL DEFAULT '',
                estructura_json TEXT NOT NULL DEFAULT '{}',
                actualizado_en TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_periodos_fiscal
                ON periodos_expediente(id_fiscal, actualizado_en DESC);

            CREATE INDEX IF NOT EXISTS idx_bitacora_fiscal_periodo
                ON bitacora_expediente(id_fiscal, periodo_fiscal, id DESC);
            """
        )


def registrar_entidad_o_actualizar(
    id_fiscal: str,
    razon_social: str = "",
    nombre_comercial: str = "",
    estado_dgii: str = "",
    notas_generales: str | None = None,
) -> str:
    inicializar_bd()
    limpio = normalizar_id_fiscal(id_fiscal)
    if not limpio:
        return ""

    ahora = datetime.now().isoformat(timespec="seconds")
    tipo = detectar_tipo_persona(limpio)
    razon_limpia = (razon_social or "").strip()
    comercial_limpio = (nombre_comercial or "").strip()
    estado_limpio = (estado_dgii or "").strip()

    with _get_conn() as conn:
        existente = conn.execute(
            "SELECT * FROM entidades WHERE id_fiscal = ?", (limpio,)
        ).fetchone()

        if existente is None:
            conn.execute(
                """
                INSERT INTO entidades (
                    id_fiscal, tipo_persona, razon_social, nombre_comercial,
                    estado_dgii, notas_generales, creado_en, actualizado_en
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    limpio,
                    tipo,
                    razon_limpia,
                    comercial_limpio,
                    estado_limpio,
                    (notas_generales or "").strip(),
                    ahora,
                    ahora,
                ),
            )
        else:
            nueva_razon = razon_limpia if razon_limpia else existente["razon_social"]
            nuevo_comercial = comercial_limpio if comercial_limpio else existente["nombre_comercial"]
            nuevo_estado = estado_limpio if estado_limpio else existente["estado_dgii"]
            nuevas_notas = (
                notas_generales.strip()
                if notas_generales is not None
                else existente["notas_generales"]
            )
            conn.execute(
                """
                UPDATE entidades
                SET tipo_persona = ?, razon_social = ?, nombre_comercial = ?,
                    estado_dgii = ?, notas_generales = ?, actualizado_en = ?
                WHERE id_fiscal = ?
                """,
                (
                    tipo,
                    nueva_razon,
                    nuevo_comercial,
                    nuevo_estado,
                    nuevas_notas,
                    ahora,
                    limpio,
                ),
            )
    return limpio


def listar_entidades(filtro: str = "") -> list[dict[str, Any]]:
    inicializar_bd()
    termino = f"%{(filtro or '').strip()}%"
    query = """
        SELECT
            e.id_fiscal,
            e.tipo_persona,
            e.razon_social,
            e.nombre_comercial,
            e.estado_dgii,
            e.actualizado_en,
            COUNT(p.id) AS total_periodos,
            MAX(p.periodo_fiscal) AS ultimo_periodo
        FROM entidades e
        LEFT JOIN periodos_expediente p ON p.id_fiscal = e.id_fiscal
        WHERE (? = '%%' OR e.id_fiscal LIKE ? OR e.razon_social LIKE ? OR e.nombre_comercial LIKE ?)
        GROUP BY e.id_fiscal
        ORDER BY e.actualizado_en DESC
    """
    with _get_conn() as conn:
        filas = conn.execute(query, (termino, termino, termino, termino)).fetchall()
    return [dict(r) for r in filas]


def listar_periodos_entidad(id_fiscal: str) -> list[dict[str, Any]]:
    inicializar_bd()
    limpio = normalizar_id_fiscal(id_fiscal)
    if not limpio:
        return []
    with _get_conn() as conn:
        filas = conn.execute(
            """
            SELECT
                id, id_fiscal, periodo_fiscal, estado_expediente,
                archivo_origen, hash_contenido, notas_periodo,
                creado_en, actualizado_en
            FROM periodos_expediente
            WHERE id_fiscal = ?
            ORDER BY periodo_fiscal DESC, actualizado_en DESC
            """,
            (limpio,),
        ).fetchall()
    return [dict(r) for r in filas]


def cargar_expediente_periodo(id_fiscal: str, periodo_fiscal: str) -> dict[str, Any] | None:
    inicializar_bd()
    limpio = normalizar_id_fiscal(id_fiscal)
    periodo = (periodo_fiscal or "").strip()
    if not limpio or not periodo:
        return None
    with _get_conn() as conn:
        fila = conn.execute(
            """
            SELECT * FROM periodos_expediente
            WHERE id_fiscal = ? AND periodo_fiscal = ?
            """,
            (limpio, periodo),
        ).fetchone()
    if fila is None:
        return None
    item = dict(fila)
    try:
        item["datos"] = json.loads(item.pop("datos_json") or "{}")
    except json.JSONDecodeError:
        item["datos"] = {}
    return item


def eliminar_periodo_expediente(id_fiscal: str, periodo_fiscal: str) -> bool:
    inicializar_bd()
    limpio = normalizar_id_fiscal(id_fiscal)
    periodo = (periodo_fiscal or "").strip()
    if not limpio or not periodo:
        return False

    ahora = datetime.now().isoformat(timespec="seconds")
    with _get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM periodos_expediente WHERE id_fiscal = ? AND periodo_fiscal = ?",
            (limpio, periodo),
        )
        if cur.rowcount > 0:
            conn.execute(
                """
                INSERT INTO bitacora_expediente (
                    id_fiscal, periodo_fiscal, accion, detalle, registrado_en
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    limpio,
                    periodo,
                    "BORRAR_PERIODO",
                    f"Período '{periodo}' borrado del banco histórico.",
                    ahora,
                ),
            )
            return True
    return False


def obtener_banco_acumulado_entidad(id_fiscal: str) -> list[dict[str, Any]]:
    limpio = normalizar_id_fiscal(id_fiscal)
    if not limpio:
        return []

    periodos = listar_periodos_entidad(limpio)
    banco: list[dict[str, Any]] = []
    for p in periodos:
        exp = cargar_expediente_periodo(limpio, p["periodo_fiscal"]) or {}
        datos = exp.get("datos", {})
        esf_rows = datos.get("estado_situacion", []) or []
        er_rows = datos.get("estado_resultados", []) or []
        tot_act = sum(
            parsear_monto_bruto(x.get("Monto_Ajustado") if x.get("Monto_Ajustado") is not None else x.get("Monto_Base", 0))
            for x in esf_rows
            if str(x.get("Tipo_Elemento", "")).upper().startswith("ACTIVO")
        )
        tot_ing = sum(
            parsear_monto_bruto(x.get("Monto_Ajustado") if x.get("Monto_Ajustado") is not None else x.get("Monto_Base", 0))
            for x in er_rows
            if str(x.get("Rubro", "")).upper() == "INGRESO"
        )
        tot_cos = sum(
            parsear_monto_bruto(x.get("Monto_Ajustado") if x.get("Monto_Ajustado") is not None else x.get("Monto_Base", 0))
            for x in er_rows
            if str(x.get("Rubro", "")).upper() == "COSTO"
        )
        tot_gas = sum(
            parsear_monto_bruto(x.get("Monto_Ajustado") if x.get("Monto_Ajustado") is not None else x.get("Monto_Base", 0))
            for x in er_rows
            if str(x.get("Rubro", "")).upper() == "GASTO"
        )
        resultado_neto = tot_ing - tot_cos - tot_gas

        banco.append(
            {
                "Periodo": p["periodo_fiscal"],
                "Estado": p["estado_expediente"],
                "Archivo_Origen": p["archivo_origen"] or "—",
                "Total_Activos": int(round(tot_act)),
                "Total_Ingresos": int(round(tot_ing)),
                "Resultado_Neto": int(round(resultado_neto)),
                "Notas": p["notas_periodo"] or "",
                "Actualizado_En": p["actualizado_en"],
            }
        )
    return banco


def autoguardar_expediente_bd(
    id_fiscal: str,
    periodo_fiscal: str,
    datos_expediente: dict[str, Any],
    razon_social: str = "",
    estado_dgii: str = "",
    estado_expediente: str = "EN_PROCESO",
    archivo_origen: str = "",
    notas_periodo: str | None = None,
    accion_log: str = "AUTOGUARDADO",
    detalle_log: str = "",
    ultimo_hash_conocido: str = "",
) -> dict[str, Any]:
    inicializar_bd()
    limpio = registrar_entidad_o_actualizar(
        id_fiscal=id_fiscal,
        razon_social=razon_social,
        estado_dgii=estado_dgii,
    )
    periodo = (periodo_fiscal or "").strip() or "30 de septiembre de 2026"
    ahora = datetime.now().isoformat(timespec="seconds")

    saneado = sanear_json(datos_expediente or {})
    nuevo_hash = calcular_hash_contenido(saneado)

    if ultimo_hash_conocido and nuevo_hash == ultimo_hash_conocido and accion_log == "AUTOGUARDADO":
        return {"guardado": False, "hash": nuevo_hash, "timestamp": ahora}

    datos_str = json.dumps(saneado, ensure_ascii=False, allow_nan=False)

    with _get_conn() as conn:
        existente = conn.execute(
            """
            SELECT id, archivo_origen, notas_periodo
            FROM periodos_expediente
            WHERE id_fiscal = ? AND periodo_fiscal = ?
            """,
            (limpio, periodo),
        ).fetchone()

        if existente is None:
            conn.execute(
                """
                INSERT INTO periodos_expediente (
                    id_fiscal, periodo_fiscal, estado_expediente,
                    archivo_origen, hash_contenido, datos_json, notas_periodo,
                    creado_en, actualizado_en
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    limpio,
                    periodo,
                    estado_expediente,
                    archivo_origen,
                    nuevo_hash,
                    datos_str,
                    (notas_periodo or "").strip(),
                    ahora,
                    ahora,
                ),
            )
        else:
            nuevo_archivo = archivo_origen if archivo_origen else existente["archivo_origen"]
            nuevas_notas = (
                notas_periodo.strip()
                if notas_periodo is not None
                else existente["notas_periodo"]
            )
            conn.execute(
                """
                UPDATE periodos_expediente
                SET estado_expediente = ?,
                    archivo_origen = ?,
                    hash_contenido = ?,
                    datos_json = ?,
                    notas_periodo = ?,
                    actualizado_en = ?
                WHERE id_fiscal = ? AND periodo_fiscal = ?
                """,
                (
                    estado_expediente,
                    nuevo_archivo,
                    nuevo_hash,
                    datos_str,
                    nuevas_notas,
                    ahora,
                    limpio,
                    periodo,
                ),
            )

        conn.execute(
            "UPDATE entidades SET actualizado_en = ? WHERE id_fiscal = ?",
            (ahora, limpio),
        )
        conn.execute(
            """
            INSERT INTO bitacora_expediente (
                id_fiscal, periodo_fiscal, accion, detalle, registrado_en
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                limpio,
                periodo,
                accion_log,
                detalle_log or f"Autoguardado {limpio} | {periodo}",
                ahora,
            ),
        )

    return {"guardado": True, "hash": nuevo_hash, "timestamp": ahora}


def obtener_bitacora(id_fiscal: str, periodo_fiscal: str = "", limite: int = 50) -> list[dict[str, Any]]:
    inicializar_bd()
    limpio = normalizar_id_fiscal(id_fiscal)
    if not limpio:
        return []
    with _get_conn() as conn:
        if periodo_fiscal:
            filas = conn.execute(
                """
                SELECT * FROM bitacora_expediente
                WHERE id_fiscal = ? AND periodo_fiscal = ?
                ORDER BY id DESC LIMIT ?
                """,
                (limpio, periodo_fiscal.strip(), limite),
            ).fetchall()
        else:
            filas = conn.execute(
                """
                SELECT * FROM bitacora_expediente
                WHERE id_fiscal = ?
                ORDER BY id DESC LIMIT ?
                """,
                (limpio, limite),
            ).fetchall()
    return [dict(r) for r in filas]


def guardar_plantilla_ir2_bd(
    nombre_plantilla: str,
    descripcion: str,
    origen_archivo: str,
    estructura: dict[str, Any],
) -> None:
    inicializar_bd()
    ahora = datetime.now().isoformat(timespec="seconds")
    nombre = (nombre_plantilla or "").strip() or "Plantilla_IR2_Estandar"
    saneado = sanear_json(estructura)
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT INTO plantillas_ir2 (nombre_plantilla, descripcion, origen_archivo, estructura_json, actualizado_en)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(nombre_plantilla) DO UPDATE SET
                descripcion = excluded.descripcion,
                origen_archivo = excluded.origen_archivo,
                estructura_json = excluded.estructura_json,
                actualizado_en = excluded.actualizado_en
            """,
            (nombre, descripcion.strip(), origen_archivo.strip(), json.dumps(saneado, ensure_ascii=False), ahora),
        )


def listar_plantillas_ir2_bd() -> list[dict[str, Any]]:
    inicializar_bd()
    with _get_conn() as conn:
        filas = conn.execute(
            "SELECT id, nombre_plantilla, descripcion, origen_archivo, actualizado_en FROM plantillas_ir2 ORDER BY actualizado_en DESC"
        ).fetchall()
    return [dict(r) for r in filas]


def cargar_plantilla_ir2_bd(nombre_plantilla: str) -> dict[str, Any] | None:
    inicializar_bd()
    with _get_conn() as conn:
        fila = conn.execute(
            "SELECT * FROM plantillas_ir2 WHERE nombre_plantilla = ?", (nombre_plantilla,)
        ).fetchone()
    if not fila:
        return None
    d = dict(fila)
    try:
        d["estructura"] = json.loads(d.pop("estructura_json") or "{}")
    except json.JSONDecodeError:
        d["estructura"] = {}
    return d


# ==============================================================================
# 5. CARGA MULTIFORMATO Y MULTIDOCUMENTO PÁGINA A PÁGINA CON % DE CARGA
# ==============================================================================
def _extraer_texto_docx(contenido_bytes: bytes) -> str:
    try:
        docx_mod = importlib.import_module("docx")
        doc = docx_mod.Document(io.BytesIO(contenido_bytes))
        partes = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for tbl in doc.tables:
            for row in tbl.rows:
                celdas = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(celdas):
                    partes.append(" | ".join(celdas))
        return "\n".join(partes)
    except Exception:
        with zipfile.ZipFile(io.BytesIO(contenido_bytes)) as zf:
            xml_data = zf.read("word/document.xml").decode("utf-8", errors="ignore")
            limpio = re.sub(r"<[^>]+>", " ", xml_data)
            return re.sub(r"\s+", " ", limpio).strip()


def extraer_multiples_documentos_pagina_a_pagina(
    archivos_subidos: list[Any],
    progress_bar: Any = None,
    status_placeholder: Any = None,
) -> dict[str, Any]:
    lista_archivos = archivos_subidos if isinstance(archivos_subidos, list) else [archivos_subidos]
    total_arch = max(len(lista_archivos), 1)

    paginas_totales: list[dict[str, Any]] = []
    registros_tabla: list[dict[str, Any]] = []
    nombres_archivos: list[str] = []
    hashes_archivos: list[str] = []
    tamano_total = 0

    for idx_arch, archivo in enumerate(lista_archivos):
        nombre = getattr(archivo, "name", f"documento_{idx_arch + 1}")
        nombres_archivos.append(nombre)
        contenido_bytes = archivo.getvalue()
        tamano_total += len(contenido_bytes)
        hashes_archivos.append(hashlib.sha256(contenido_bytes).hexdigest())
        extension = Path(nombre).suffix.lower()

        base_pct = int((idx_arch / total_arch) * 90) + 5
        if progress_bar is not None:
            progress_bar.progress(min(95, base_pct))
        if status_placeholder is not None:
            status_placeholder.caption(f"Procesando archivo {idx_arch + 1}/{total_arch}: '{nombre}'... {min(95, base_pct)}%")

        paginas_arch: list[dict[str, Any]] = []
        if extension == ".pdf":
            fitz_mod = None
            pdfplumber_mod = None
            try:
                fitz_mod = importlib.import_module("fitz")
            except Exception:
                fitz_mod = None
            if fitz_mod is None:
                try:
                    pdfplumber_mod = importlib.import_module("pdfplumber")
                except Exception:
                    pdfplumber_mod = None

            if fitz_mod is not None:
                doc = fitz_mod.open(stream=contenido_bytes, filetype="pdf")
                total_p = max(len(doc), 1)
                for p_i, page in enumerate(doc, start=1):
                    texto_p = page.get_text("text") or ""
                    pix = page.get_pixmap(dpi=125)
                    paginas_arch.append(
                        {
                            "archivo": nombre,
                            "pagina_archivo": p_i,
                            "total_paginas_archivo": total_p,
                            "texto": texto_p.strip(),
                            "imagen_png": pix.tobytes("png"),
                        }
                    )
                doc.close()
            elif pdfplumber_mod is not None:
                with pdfplumber_mod.open(io.BytesIO(contenido_bytes)) as pdf:
                    total_p = max(len(pdf.pages), 1)
                    for p_i, page in enumerate(pdf.pages, start=1):
                        paginas_arch.append(
                            {
                                "archivo": nombre,
                                "pagina_archivo": p_i,
                                "total_paginas_archivo": total_p,
                                "texto": (page.extract_text() or "").strip(),
                                "imagen_png": None,
                            }
                        )
            else:
                texto_raw = contenido_bytes.decode("latin-1", errors="ignore")
                bloques = texto_raw.split("Page ")
                total_p = max(len(bloques), 1)
                for p_i, blk in enumerate(bloques, start=1):
                    lineas_limpias = [
                        ln.strip()
                        for ln in re.findall(r"[A-Za-zÁÉÍÓÚáéíóúÑñ0-9,.\-$/():\s]{3,}", blk)
                        if ln.strip()
                    ]
                    paginas_arch.append(
                        {
                            "archivo": nombre,
                            "pagina_archivo": p_i,
                            "total_paginas_archivo": total_p,
                            "texto": "\n".join(lineas_limpias[:120]),
                            "imagen_png": None,
                        }
                    )

        elif extension in (".xlsx", ".xls"):
            xls = pd.ExcelFile(io.BytesIO(contenido_bytes))
            total_h = max(len(xls.sheet_names), 1)
            for h_i, hoja in enumerate(xls.sheet_names, start=1):
                df_h = xls.parse(hoja)
                registros_tabla.extend(sanear_json(df_h.head(250).to_dict(orient="records")))
                paginas_arch.append(
                    {
                        "archivo": nombre,
                        "pagina_archivo": h_i,
                        "total_paginas_archivo": total_h,
                        "texto": f"Archivo: {nombre} | Hoja: {hoja}\n\n{df_h.head(80).to_string(index=False)}",
                        "imagen_png": None,
                    }
                )

        elif extension == ".docx":
            txt_docx = _extraer_texto_docx(contenido_bytes)
            lineas = txt_docx.splitlines()
            bloques_d = [lineas[i : i + 70] for i in range(0, max(len(lineas), 1), 70)]
            total_d = max(len(bloques_d), 1)
            for d_i, b in enumerate(bloques_d, start=1):
                paginas_arch.append(
                    {
                        "archivo": nombre,
                        "pagina_archivo": d_i,
                        "total_paginas_archivo": total_d,
                        "texto": "\n".join(b),
                        "imagen_png": None,
                    }
                )

        elif extension in (".csv", ".txt"):
            texto = contenido_bytes.decode("utf-8", errors="replace")
            if extension == ".csv":
                df_csv = pd.read_csv(io.StringIO(texto))
                registros_tabla.extend(sanear_json(df_csv.head(250).to_dict(orient="records")))
            lineas = texto.splitlines()
            bloques_t = [lineas[i : i + 70] for i in range(0, max(len(lineas), 1), 70)]
            total_t = max(len(bloques_t), 1)
            for t_i, b in enumerate(bloques_t, start=1):
                paginas_arch.append(
                    {
                        "archivo": nombre,
                        "pagina_archivo": t_i,
                        "total_paginas_archivo": total_t,
                        "texto": "\n".join(b),
                        "imagen_png": None,
                    }
                )

        else:
            paginas_arch.append(
                {
                    "archivo": nombre,
                    "pagina_archivo": 1,
                    "total_paginas_archivo": 1,
                    "texto": f"Archivo '{nombre}' ({len(contenido_bytes):,} bytes) cargado para inspección.",
                    "imagen_png": contenido_bytes if extension in (".png", ".jpg", ".jpeg") else None,
                }
            )

        paginas_totales.extend(paginas_arch)

    for idx_global, p in enumerate(paginas_totales, start=1):
        p["pagina"] = idx_global
        p["total_paginas"] = len(paginas_totales)

    if progress_bar is not None:
        progress_bar.progress(100)
    if status_placeholder is not None:
        status_placeholder.caption(
            f"Carga completada al 100% · {len(nombres_archivos)} archivo(s) · {len(paginas_totales)} página(s)."
        )

    texto_completo = "\n\n".join(
        f"--- PÁGINA {p['pagina']} [{p.get('archivo', '')} pág. {p.get('pagina_archivo', 1)}] ---\n{p.get('texto', '')}"
        for p in paginas_totales
    )

    return {
        "archivo_nombre": " + ".join(nombres_archivos),
        "archivos_lista": nombres_archivos,
        "tamano_bytes": tamano_total,
        "sha256_archivo": hashlib.sha256("|".join(hashes_archivos).encode("utf-8")).hexdigest(),
        "procesado_en": datetime.now().isoformat(timespec="seconds"),
        "total_paginas": len(paginas_totales),
        "paginas": paginas_totales,
        "texto_completo": texto_completo,
        "filas_extraidas": registros_tabla,
    }


# ==============================================================================
# 6. EXTRACCIÓN, CONCILIACIÓN Y AJUSTE (SISTEMA vs. ANEXO A1 / B1 / IR-2)
# ==============================================================================
def _df_esf_vacio() -> pd.DataFrame:
    return pd.DataFrame(
        columns=["Codigo", "Cuenta", "Tipo_Elemento", "Seccion", "Norma_RD", "Monto_Base", "Ajuste_Auditoria", "Monto_Ajustado"]
    )


def _df_er_vacio() -> pd.DataFrame:
    return pd.DataFrame(
        columns=["Codigo", "Cuenta", "Rubro", "Norma_RD", "Monto_Base", "Ajuste_Auditoria", "Monto_Ajustado"]
    )


def _df_flujo_vacio() -> pd.DataFrame:
    return pd.DataFrame(columns=["Actividad", "Concepto", "Monto", "Norma_Referencia"])


def _df_capital_vacio() -> pd.DataFrame:
    return pd.DataFrame(columns=["Codigo", "Componente_Patrimonial", "Saldo_En_Situacion", "Cumplimiento_Legal"])


def extraer_datos_declaracion_dgii_y_eeff(datos_extraidos: dict[str, Any]) -> dict[str, Any]:
    """Extrae cifras clave de los formularios DGII (IR-2, Anexo A1, Anexo B1, Anexo D, E, G, J, ACT, RE1) y EEFF del sistema."""
    texto = str((datos_extraidos or {}).get("texto_completo", ""))
    resumen_dgii: dict[str, float] = {
        "ir2_ingresos": 0.0,
        "ir2_ingresos_anticipos": 0.0,
        "ir2_beneficio_antes_imp": 0.0,
        "ir2_perdidas_compensadas": 0.0,
        "ir2_renta_imponible": 0.0,
        "ir2_impuesto_liquidado": 0.0,
        "ir2_retenciones_estado": 0.0,
        "ir2_diferencia_pagar": 0.0,
        "a1_total_activos": 0.0,
        "a1_total_pasivos": 0.0,
        "a1_total_patrimonio": 0.0,
        "a1_total_pas_pat": 0.0,
        "b1_total_ingresos": 0.0,
        "b1_costo_venta": 0.0,
        "b1_beneficio_antes_isr": 0.0,
        "act_activos_imponibles": 0.0,
        "act_impuesto_1pct": 0.0,
        "re1_ingresos_brutos": 0.0,
        "re1_contribucion_liq": 0.0,
    }
    if not texto.strip():
        return resumen_dgii

    m_ing = re.search(r"A\s*INGRESOS[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_ing:
        resumen_dgii["ir2_ingresos"] = parsear_monto_bruto(m_ing.group(1))

    m_ant = re.search(r"B\s*INGRESOS BRUTOS SUJETOS[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_ant:
        resumen_dgii["ir2_ingresos_anticipos"] = parsear_monto_bruto(m_ant.group(1))

    m_ben = re.search(r"1\s*BENEFICIO O PÉRDIDA NETA ANTES DEL IMPUESTO[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_ben:
        resumen_dgii["ir2_beneficio_antes_imp"] = parsear_monto_bruto(m_ben.group(1))

    m_per = re.search(r"8\s*PÉRDIDAS AÑOS ANTERIORES QUE SE COMPENSAN[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_per:
        resumen_dgii["ir2_perdidas_compensadas"] = parsear_monto_bruto(m_per.group(1))

    m_rni = re.search(r"11\s*RENTA NETA IMPONIBLE DESPUÉS DE LA PERDIDA Y DE LA LEY[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_rni:
        resumen_dgii["ir2_renta_imponible"] = parsear_monto_bruto(m_rni.group(1))

    m_liq = re.search(r"12\s*IMPUESTO LIQUIDADO[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_liq:
        resumen_dgii["ir2_impuesto_liquidado"] = parsear_monto_bruto(m_liq.group(1))

    m_ret = re.search(r"14\s*RETENCIONES ENTIDADES DEL ESTADO[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_ret:
        resumen_dgii["ir2_retenciones_estado"] = parsear_monto_bruto(m_ret.group(1))

    m_pag = re.search(r"23\s*DIFERENCIA A PAGAR[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_pag:
        resumen_dgii["ir2_diferencia_pagar"] = parsear_monto_bruto(m_pag.group(1))

    m_a1_act = re.search(r"6\s*TOTAL ACTIVOS \(CASILLAS[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_a1_act:
        resumen_dgii["a1_total_activos"] = parsear_monto_bruto(m_a1_act.group(1))

    m_a1_pas = re.search(r"7\s*ACREEDORES A CORTO PLAZO[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_a1_pas:
        resumen_dgii["a1_total_pasivos"] = parsear_monto_bruto(m_a1_pas.group(1))

    m_a1_pat = re.search(r"10\s*PATRIMONIO[^\n]*\n\s*([\-]?\s*[\d,\.]+)", texto, re.IGNORECASE)
    if m_a1_pat:
        resumen_dgii["a1_total_patrimonio"] = parsear_monto_bruto(m_a1_pat.group(1))

    m_a1_pp = re.search(r"11\s*TOTAL PASIVOS Y PATRIMONIO[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_a1_pp:
        resumen_dgii["a1_total_pas_pat"] = parsear_monto_bruto(m_a1_pp.group(1))

    m_b1_ing = re.search(r"4\s*TOTAL INGRESOS \(CASILLAS[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_b1_ing:
        resumen_dgii["b1_total_ingresos"] = parsear_monto_bruto(m_b1_ing.group(1))

    m_b1_cos = re.search(r"5\s*COSTO DE VENTA[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_b1_cos:
        resumen_dgii["b1_costo_venta"] = parsear_monto_bruto(m_b1_cos.group(1))

    m_b1_ben = re.search(r"BENEFICIO \(PÉRDIDA\) DEL EJERCICIO ANTES DEL IMPUESTO SOBRE LA RENTA[^\n]*\n\s*[\+]?\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_b1_ben:
        resumen_dgii["b1_beneficio_antes_isr"] = parsear_monto_bruto(m_b1_ben.group(1))

    m_act_imp = re.search(r"38\.\s*BASE PARA EL CALCULO DEL IMPUESTO SOBRE LOS ACTIVOS[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_act_imp:
        resumen_dgii["act_activos_imponibles"] = parsear_monto_bruto(m_act_imp.group(1))

    m_act_1 = re.search(r"39\.\s*IMPUESTOS A LOS ACTIVOS[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_act_1:
        resumen_dgii["act_impuesto_1pct"] = parsear_monto_bruto(m_act_1.group(1))

    m_re1_ing = re.search(r"TOTAL DE INGRESOS BRUTOS \(Según declaración Jurada IR2[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_re1_ing:
        resumen_dgii["re1_ingresos_brutos"] = parsear_monto_bruto(m_re1_ing.group(1))

    m_re1_liq = re.search(r"3\s*TOTAL LIQUIDADO \(Ley 225-20\)[^\n]*\n\s*([\d,\.]+)", texto, re.IGNORECASE)
    if m_re1_liq:
        resumen_dgii["re1_contribucion_liq"] = parsear_monto_bruto(m_re1_liq.group(1))

    return resumen_dgii


def extraer_anexo_a1_y_b1_desde_documento(datos_extraidos: dict[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Extrae cuentas limpias del Estado de Situación y Estado de Resultados del sistema excluyendo totales y montos < 0.01."""
    texto = str((datos_extraidos or {}).get("texto_completo", ""))
    esf_cuentas: list[dict[str, Any]] = []
    er_cuentas: list[dict[str, Any]] = []

    if not texto.strip():
        return _df_esf_vacio(), _df_er_vacio()

    # Restringir la lectura principal a las páginas del Estado de Situación y Estado de Resultado del sistema
    paginas = (datos_extraidos or {}).get("paginas") or []
    bloques_eeff: list[str] = []
    for p in paginas:
        t_p = str(p.get("texto", ""))
        u_p = t_p.upper()
        if "ESTADO DE SITUACION" in u_p or "ESTADO DE RESULTADO" in u_p or "ESTADO FLUJO DE EFECTIVO" in u_p:
            if "CONSTANCIA DE RECEPCIÓN" not in u_p and "DECLARACIÓN JURADA ANUAL" not in u_p:
                bloques_eeff.append(t_p)

    texto_eeff = "\n\n".join(bloques_eeff) if bloques_eeff else texto

    seccion_activa = "INICIO"
    lineas = [ln.strip() for ln in texto_eeff.splitlines() if ln.strip()]
    patron_monto = re.compile(r"^[\(\-]?\$?\s*(?:RD\$|US\$)?\s*\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{1,2})?\)?$")
    patron_cuenta_codigo = re.compile(r"^(\d{4,8})\s+(.+)$")

    for i, ln in enumerate(lineas):
        up = ln.upper()
        if "ESTADO DE RESULTADO" in up:
            seccion_activa = "ESTADO_RESULTADOS"
            continue
        if "ESTADO DE SITUACION" in up or "ESTADO DE SITUACIÓN" in up:
            seccion_activa = "ESTADO_SITUACION"
            continue
        if "ESTADO FLUJO DE EFECTIVO" in up or "ESTADO DE FLUJO DE EFECTIVO" in up or "RELACION DE CUENTAS POR COBRAR" in up:
            seccion_activa = "FIN"
            continue

        if seccion_activa not in ("ESTADO_SITUACION", "ESTADO_RESULTADOS"):
            continue

        if any(
            up.startswith(pref)
            for pref in (
                "TOTAL ",
                "GROSS PROFIT",
                "NET ORDINARY INCOME",
                "NET INCOME",
                "NET OTHER INCOME",
                "ASSETS",
                "CURRENT ASSETS",
                "CHECKING/SAVINGS",
                "ACCOUNTS RECEIVABLE",
                "OTHER CURRENT ASSETS",
                "FIXED ASSETS",
                "LIABILITIES & EQUITY",
                "LIABILITIES",
                "CURRENT LIABILITIES",
                "OTHER CURRENT LIABILITIES",
                "EQUITY",
                "ORDINARY INCOME/EXPENSE",
                "INCOME",
                "COST OF GOODS SOLD",
                "EXPENSE",
                "OTHER INCOME/EXPENSE",
                "OTHER EXPENSE",
                "PAGE ",
                "AS OF ",
                "OCTOBER ",
                "ACCRUAL BASIS",
                "7:12 PM",
                "7:14 PM",
                "10/25/26",
                "OCT 25",
                "--- PÁGINA ",
            )
        ):
            continue

        monto_encontrado: float | None = None
        if i + 1 < len(lineas) and patron_monto.match(lineas[i + 1]):
            monto_encontrado = parsear_monto_bruto(lineas[i + 1])
        else:
            m_fin = re.search(
                r"(.+?)\s+([\(\-]?(?:RD\$|US\$|\$)?\s*\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{1,2})?\)?)$",
                ln,
            )
            if m_fin and not patron_monto.match(ln):
                ln = m_fin.group(1).strip()
                monto_encontrado = parsear_monto_bruto(m_fin.group(2))

        if monto_encontrado is None or abs(monto_encontrado) < 0.01:
            continue

        monto_int = int(round(monto_encontrado))
        m_cod = patron_cuenta_codigo.match(ln)
        codigo = m_cod.group(1) if m_cod else ("B1" if seccion_activa == "ESTADO_RESULTADOS" else "A1")
        nombre_cta = m_cod.group(2).strip() if m_cod else ln

        if seccion_activa == "ESTADO_SITUACION":
            if any(k in up for k in ("CAPITAL", "RESERVA", "UTILIDAD", "RETAINED", "PATRIMONIO")):
                tipo_el = "PATRIMONIO"
                sec_el = "Patrimonio"
            elif any(
                k in up
                for k in (
                    "PASIVO",
                    "PXP",
                    "POR PAGAR",
                    "RET",
                    "SFS",
                    "SVDS",
                    "SRL",
                    "INFOTEP",
                    "ITBIS COBRADO",
                    "RER",
                    "CXP",
                    "AVANCE",
                )
            ):
                tipo_el = "PASIVO"
                sec_el = "Pasivo Corriente / No Corriente"
            elif any(k in up for k in ("MOB", "EQUIPO", "DEP ACUM", "ACTIVO FIJO", "TERRENO", "EDIFICIO")):
                tipo_el = "ACTIVO_NO_CORRIENTE"
                sec_el = "Activo No Corriente"
            else:
                tipo_el = "ACTIVO_CORRIENTE"
                sec_el = "Activo Corriente"

            esf_cuentas.append(
                {
                    "Codigo": codigo,
                    "Cuenta": nombre_cta,
                    "Tipo_Elemento": tipo_el,
                    "Seccion": sec_el,
                    "Norma_RD": "NIIF / NIC 1 / Ley 11-92 / Ley 479-08",
                    "Monto_Base": monto_int,
                    "Ajuste_Auditoria": 0,
                    "Monto_Ajustado": monto_int,
                }
            )
        elif seccion_activa == "ESTADO_RESULTADOS":
            if codigo.startswith("40") or any(k in up for k in ("INGRESO", "SERVICIO", "VENTA", "FABRICACION", "FABRICACIÓN", "INSTALACION", "INSTALACIÓN")):
                rubro = "INGRESO"
            elif codigo.startswith("50") or any(k in up for k in ("COSTO", "COGS", "PIEZAS Y HERRAM")):
                rubro = "COSTO"
            else:
                rubro = "GASTO"

            er_cuentas.append(
                {
                    "Codigo": codigo,
                    "Cuenta": nombre_cta,
                    "Rubro": rubro,
                    "Norma_RD": "NIIF 15 / NIC 1 / Ley 11-92 Arts. 284-287",
                    "Monto_Base": monto_int,
                    "Ajuste_Auditoria": 0,
                    "Monto_Ajustado": monto_int,
                }
            )

    df_esf = filtrar_y_redondear_sin_decimales(
        pd.DataFrame(esf_cuentas) if esf_cuentas else _df_esf_vacio(),
        ["Monto_Base", "Ajuste_Auditoria", "Monto_Ajustado"],
    )
    df_er = filtrar_y_redondear_sin_decimales(
        pd.DataFrame(er_cuentas) if er_cuentas else _df_er_vacio(),
        ["Monto_Base", "Ajuste_Auditoria", "Monto_Ajustado"],
    )
    return df_esf, df_er


def normalizar_df_situacion(df_esf: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(df_esf, pd.DataFrame) or df_esf.empty:
        return _df_esf_vacio()
    c = df_esf.copy()
    for col in ("Monto_Base", "Ajuste_Auditoria"):
        if col not in c.columns:
            c[col] = 0
        c[col] = pd.to_numeric(c[col], errors="coerce").fillna(0.0)
    c["Monto_Ajustado"] = (c["Monto_Base"] + c["Ajuste_Auditoria"]).round(0)
    return filtrar_y_redondear_sin_decimales(c, ["Monto_Base", "Ajuste_Auditoria", "Monto_Ajustado"])


def normalizar_df_resultados(df_er: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(df_er, pd.DataFrame) or df_er.empty:
        return _df_er_vacio()
    c = df_er.copy()
    for col in ("Monto_Base", "Ajuste_Auditoria"):
        if col not in c.columns:
            c[col] = 0
        c[col] = pd.to_numeric(c[col], errors="coerce").fillna(0.0)
    c["Monto_Ajustado"] = (c["Monto_Base"] + c["Ajuste_Auditoria"]).round(0)
    return filtrar_y_redondear_sin_decimales(c, ["Monto_Base", "Ajuste_Auditoria", "Monto_Ajustado"])


def calcular_resumen_situacion_y_conciliacion(df_esf: pd.DataFrame) -> dict[str, int]:
    c = normalizar_df_situacion(df_esf)
    if c.empty:
        return {"activos": 0, "pasivos": 0, "patrimonio": 0, "pasivo_patrimonio": 0, "diferencia": 0}

    activos = int(round(float(c[c["Tipo_Elemento"].astype(str).str.upper().str.startswith("ACTIVO")]["Monto_Ajustado"].sum())))
    pasivos = int(round(float(c[c["Tipo_Elemento"].astype(str).str.upper().str.startswith("PASIVO")]["Monto_Ajustado"].sum())))
    patrimonio = int(round(float(c[c["Tipo_Elemento"].astype(str).str.upper() == "PATRIMONIO"]["Monto_Ajustado"].sum())))
    pas_pat = pasivos + patrimonio
    diferencia = activos - pas_pat
    return {
        "activos": activos,
        "pasivos": pasivos,
        "patrimonio": patrimonio,
        "pasivo_patrimonio": pas_pat,
        "diferencia": diferencia,
    }


def calcular_resumen_resultados(df_er: pd.DataFrame) -> dict[str, int]:
    c = normalizar_df_resultados(df_er)
    if c.empty:
        return {"ingresos": 0, "costos": 0, "utilidad_bruta": 0, "gastos": 0, "resultado_neto": 0}

    ingresos = int(round(float(c[c["Rubro"].astype(str).str.upper() == "INGRESO"]["Monto_Ajustado"].sum())))
    costos = int(round(float(c[c["Rubro"].astype(str).str.upper() == "COSTO"]["Monto_Ajustado"].sum())))
    gastos = int(round(float(c[c["Rubro"].astype(str).str.upper() == "GASTO"]["Monto_Ajustado"].sum())))
    utilidad_bruta = ingresos - costos
    resultado_neto = utilidad_bruta - gastos
    return {
        "ingresos": ingresos,
        "costos": costos,
        "utilidad_bruta": utilidad_bruta,
        "gastos": gastos,
        "resultado_neto": resultado_neto,
    }


def generar_flujo_efectivo_y_estado_capital(
    df_esf: pd.DataFrame,
    df_er: pd.DataFrame,
    id_fiscal: str,
    periodo_actual: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    esf_c = normalizar_df_situacion(df_esf)
    er_c = normalizar_df_resultados(df_er)
    res_esf = calcular_resumen_situacion_y_conciliacion(esf_c)
    res_er = calcular_resumen_resultados(er_c)

    periodos_bd = listar_periodos_entidad(id_fiscal)
    var_activos = 0
    var_pasivos = 0
    for p in periodos_bd:
        if p["periodo_fiscal"] != periodo_actual:
            exp_prev = cargar_expediente_periodo(id_fiscal, p["periodo_fiscal"]) or {}
            esf_prev = normalizar_df_situacion(pd.DataFrame((exp_prev.get("datos", {}) or {}).get("estado_situacion", [])))
            if not esf_prev.empty:
                prev_sum = calcular_resumen_situacion_y_conciliacion(esf_prev)
                var_activos = res_esf["activos"] - prev_sum["activos"]
                var_pasivos = res_esf["pasivos"] - prev_sum["pasivos"]
            break

    flujo_operacion = res_er["resultado_neto"] + var_pasivos - var_activos
    flujo_raw = [
        {"Actividad": "Operación", "Concepto": "Resultado Neto del Período (Estado de Resultados)", "Monto": res_er["resultado_neto"], "Norma_Referencia": "NIC 7 / NIIF PYMES Sec. 7"},
        {"Actividad": "Operación", "Concepto": "Variación Neta en Activos (vs. Período Previo en BD)", "Monto": -var_activos, "Norma_Referencia": "NIC 7 Párrafo 20"},
        {"Actividad": "Operación", "Concepto": "Variación Neta en Pasivos / Obligaciones (vs. Período Previo en BD)", "Monto": var_pasivos, "Norma_Referencia": "NIC 7 / Ley 11-92"},
        {"Actividad": "Operación", "Concepto": "Efectivo Neto Generado / (Usado) en Actividades de Operación", "Monto": flujo_operacion, "Norma_Referencia": "Subtotal Operación"},
        {"Actividad": "Inversión", "Concepto": "Flujo Neto de Actividades de Inversión (Propiedad, Planta y Equipo)", "Monto": 0, "Norma_Referencia": "NIC 16 / NIC 7"},
        {"Actividad": "Financiación", "Concepto": "Flujo Neto de Actividades de Financiación (Capital / Préstamos)", "Monto": 0, "Norma_Referencia": "Ley 479-08 / NIC 7"},
        {"Actividad": "Resumen", "Concepto": "Total Activos al Cierre (Estado de Situación)", "Monto": res_esf["activos"], "Norma_Referencia": "Estado de Situación"},
    ]
    df_fe = filtrar_y_redondear_sin_decimales(pd.DataFrame(flujo_raw), ["Monto"])

    capital_raw: list[dict[str, Any]] = []
    if not esf_c.empty:
        df_pat = esf_c[esf_c["Tipo_Elemento"].astype(str).str.upper() == "PATRIMONIO"]
        for _, r in df_pat.iterrows():
            saldo = int(round(parsear_monto_bruto(r.get("Monto_Ajustado", 0))))
            if abs(saldo) >= 0.01:
                capital_raw.append(
                    {
                        "Codigo": str(r.get("Codigo", "300")),
                        "Componente_Patrimonial": str(r.get("Cuenta", "Cuenta Patrimonial")),
                        "Saldo_En_Situacion": saldo,
                        "Cumplimiento_Legal": "NIC 1 / Ley 479-08 (Capital y Reserva Legal)",
                    }
                )
    if not capital_raw and abs(res_esf["patrimonio"]) >= 0.01:
        capital_raw.append(
            {
                "Codigo": "300",
                "Componente_Patrimonial": "Patrimonio Neto Consolidado",
                "Saldo_En_Situacion": res_esf["patrimonio"],
                "Cumplimiento_Legal": "NIC 1 / Ley 479-08",
            }
        )
    df_ec = filtrar_y_redondear_sin_decimales(
        pd.DataFrame(capital_raw) if capital_raw else _df_capital_vacio(),
        ["Saldo_En_Situacion"],
    )
    return df_fe, df_ec


def construir_estado_comparativo_multi_periodo(
    id_fiscal: str,
    periodos_seleccionados: list[str],
    tipo_estado: str = "SITUACION",
) -> pd.DataFrame:
    limpio = normalizar_id_fiscal(id_fiscal)
    if not limpio or not periodos_seleccionados:
        return pd.DataFrame()

    clave_lista = "estado_situacion" if tipo_estado == "SITUACION" else "estado_resultados"
    acumulado_por_cuenta: dict[str, dict[str, Any]] = {}

    for per in periodos_seleccionados:
        exp = cargar_expediente_periodo(limpio, per) or {}
        filas = (exp.get("datos", {}) or {}).get(clave_lista, []) or []
        for f in filas:
            cta = str(f.get("Cuenta") or f.get("Codigo") or "Cuenta").strip()
            monto = parsear_monto_bruto(f.get("Monto_Ajustado") if f.get("Monto_Ajustado") is not None else f.get("Monto_Base", 0))
            if abs(monto) < 0.01:
                continue
            if cta not in acumulado_por_cuenta:
                acumulado_por_cuenta[cta] = {"Codigo": f.get("Codigo", ""), "Cuenta": cta}
            acumulado_por_cuenta[cta][per] = int(round(acumulado_por_cuenta[cta].get(per, 0) + monto))

    df_comp = pd.DataFrame(list(acumulado_por_cuenta.values()))
    if df_comp.empty:
        return df_comp

    for per in periodos_seleccionados:
        if per not in df_comp.columns:
            df_comp[per] = 0
        df_comp[per] = pd.to_numeric(df_comp[per], errors="coerce").fillna(0.0).round(0).astype(int)

    if len(periodos_seleccionados) >= 2:
        p_reciente = periodos_seleccionados[0]
        p_anterior = periodos_seleccionados[1]
        df_comp["Variacion_Absoluta"] = (df_comp[p_reciente] - df_comp[p_anterior]).astype(int)
        df_comp["Variacion_Pct"] = df_comp.apply(
            lambda r: round(((r[p_reciente] - r[p_anterior]) / abs(r[p_anterior])) * 100, 1)
            if r[p_anterior] != 0
            else 0.0,
            axis=1,
        )

    mask_nonzero = df_comp[periodos_seleccionados].abs().sum(axis=1) >= 0.01
    return df_comp[mask_nonzero].reset_index(drop=True)


def conciliar_y_ajustar_estados_con_ir2(
    df_esf: pd.DataFrame,
    df_er: pd.DataFrame,
    df_flujo: pd.DataFrame,
    df_capital: pd.DataFrame,
    datos_extraidos: dict[str, Any],
    df_ir2: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Concilia Estados Financieros vs. Anexo A1, Anexo B1, IR-2 y Ecuación Contable."""
    esf_c = normalizar_df_situacion(df_esf)
    er_c = normalizar_df_resultados(df_er)
    res_esf = calcular_resumen_situacion_y_conciliacion(esf_c)
    res_er = calcular_resumen_resultados(er_c)
    dgii_ref = extraer_datos_declaracion_dgii_y_eeff(datos_extraidos)

    pat_estado_cap = 0
    if isinstance(df_capital, pd.DataFrame) and not df_capital.empty and "Saldo_En_Situacion" in df_capital.columns:
        pat_estado_cap = int(round(float(pd.to_numeric(df_capital["Saldo_En_Situacion"], errors="coerce").fillna(0.0).sum())))

    flujo_op = 0
    if isinstance(df_flujo, pd.DataFrame) and not df_flujo.empty and "Concepto" in df_flujo.columns and "Monto" in df_flujo.columns:
        m_op = df_flujo["Concepto"].astype(str).str.contains("Operación", case=False, na=False)
        if m_op.any():
            flujo_op = int(round(float(pd.to_numeric(df_flujo.loc[m_op, "Monto"], errors="coerce").fillna(0.0).iloc[-1])))

    a1_act = int(round(dgii_ref.get("a1_total_activos", 0.0)))
    a1_pp = int(round(dgii_ref.get("a1_total_pas_pat", 0.0)))
    b1_ing = int(round(dgii_ref.get("b1_total_ingresos", 0.0)))
    ir2_ben = int(round(dgii_ref.get("ir2_beneficio_antes_imp", 0.0)))

    filas_conciliacion: list[dict[str, Any]] = [
        {
            "Control": "Ecuación Contable (Activos vs. Pasivo + Patrimonio)",
            "Sistema_EEFF": res_esf["activos"],
            "IR2_Anexo_Ref": res_esf["pasivo_patrimonio"],
            "Diferencia": res_esf["diferencia"],
            "Estado": "CUADRADO (100/100)" if res_esf["diferencia"] == 0 else "DESCUADRADO — APLICAR AJUSTE",
        },
        {
            "Control": "Total Activos Sistema vs. Anexo A1 (Casilla 6)",
            "Sistema_EEFF": res_esf["activos"],
            "IR2_Anexo_Ref": a1_act if a1_act else res_esf["activos"],
            "Diferencia": res_esf["activos"] - (a1_act if a1_act else res_esf["activos"]),
            "Estado": "CONCILIADO" if (not a1_act or res_esf["activos"] == a1_act) else "DIFERENCIA ANEXO A1",
        },
        {
            "Control": "Total Pasivo + Patrimonio Sistema vs. Anexo A1 (Casilla 11)",
            "Sistema_EEFF": res_esf["pasivo_patrimonio"],
            "IR2_Anexo_Ref": a1_pp if a1_pp else res_esf["pasivo_patrimonio"],
            "Diferencia": res_esf["pasivo_patrimonio"] - (a1_pp if a1_pp else res_esf["pasivo_patrimonio"]),
            "Estado": "CONCILIADO" if (not a1_pp or res_esf["pasivo_patrimonio"] == a1_pp) else "DIFERENCIA ANEXO A1",
        },
        {
            "Control": "Ingresos Totales Sistema vs. Anexo B1 / IR-2 (Casilla A)",
            "Sistema_EEFF": res_er["ingresos"],
            "IR2_Anexo_Ref": b1_ing if b1_ing else res_er["ingresos"],
            "Diferencia": res_er["ingresos"] - (b1_ing if b1_ing else res_er["ingresos"]),
            "Estado": "CONCILIADO" if (not b1_ing or res_er["ingresos"] == b1_ing) else "DIFERENCIA INGRESOS",
        },
        {
            "Control": "Resultado Neto Sistema vs. Beneficio IR-2 (Casilla 1)",
            "Sistema_EEFF": res_er["resultado_neto"],
            "IR2_Anexo_Ref": ir2_ben if ir2_ben else res_er["resultado_neto"],
            "Diferencia": res_er["resultado_neto"] - (ir2_ben if ir2_ben else res_er["resultado_neto"]),
            "Estado": "CONCILIADO" if (not ir2_ben or res_er["resultado_neto"] == ir2_ben) else "AJUSTAR DIF. UTILIDAD",
        },
        {
            "Control": "Patrimonio Situación vs. Estado de Capital",
            "Sistema_EEFF": res_esf["patrimonio"],
            "IR2_Anexo_Ref": pat_estado_cap,
            "Diferencia": res_esf["patrimonio"] - pat_estado_cap,
            "Estado": "CONCILIADO" if res_esf["patrimonio"] == pat_estado_cap else "AJUSTAR CAPITAL",
        },
        {
            "Control": "Resultado Neto Sistema vs. Flujo Operación Base",
            "Sistema_EEFF": res_er["resultado_neto"],
            "IR2_Anexo_Ref": flujo_op,
            "Diferencia": res_er["resultado_neto"] - flujo_op,
            "Estado": "CONCILIADO" if res_er["resultado_neto"] == flujo_op else "VER VARIACIONES",
        },
    ]

    if isinstance(df_ir2, pd.DataFrame) and not df_ir2.empty and "Casilla_Concepto" in df_ir2.columns and "Valor" in df_ir2.columns:
        m_neto = df_ir2["Casilla_Concepto"].astype(str).str.contains("Resultado Contable Neto", case=False, na=False)
        if m_neto.any():
            val_ir2_neto = int(round(float(pd.to_numeric(df_ir2.loc[m_neto, "Valor"], errors="coerce").fillna(0.0).iloc[0])))
            filas_conciliacion.append(
                {
                    "Control": "Resultado Neto Sistema vs. Plantilla IR-2",
                    "Sistema_EEFF": res_er["resultado_neto"],
                    "IR2_Anexo_Ref": val_ir2_neto,
                    "Diferencia": res_er["resultado_neto"] - val_ir2_neto,
                    "Estado": "CONCILIADO" if res_er["resultado_neto"] == val_ir2_neto else "SINCRONIZAR IR-2",
                }
            )

    todo_cuadrado = all(
        f["Diferencia"] == 0
        for f in filas_conciliacion
        if f["Control"] != "Resultado Neto Sistema vs. Flujo Operación Base"
    )
    return {
        "todo_cuadrado": todo_cuadrado,
        "res_esf": res_esf,
        "res_er": res_er,
        "dgii_ref": dgii_ref,
        "filas": filas_conciliacion,
    }


def aplicar_ajuste_cuadre_automatico(
    df_esf: pd.DataFrame,
    df_er: pd.DataFrame,
    datos_extraidos: dict[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Ajusta partidas en Situación y Resultados para cuadrar Ecuación Contable y conciliar con IR-2/Anexos."""
    esf_c = normalizar_df_situacion(df_esf)
    er_c = normalizar_df_resultados(df_er)
    dgii_ref = extraer_datos_declaracion_dgii_y_eeff(datos_extraidos)

    # 1. Conciliar utilidad neta con IR-2 Casilla 1 si existe referencia en documento
    ir2_ben = int(round(dgii_ref.get("ir2_beneficio_antes_imp", 0.0)))
    res_er = calcular_resumen_resultados(er_c)
    if ir2_ben != 0 and res_er["resultado_neto"] != ir2_ben:
        dif_util = ir2_ben - res_er["resultado_neto"]
        if not er_c.empty:
            # Si hay gasto financiero/extraordinario o ajuste, ajustar en GASTO con signo opuesto para elevar utilidad
            idx_gasto = er_c[er_c["Rubro"].astype(str).str.upper() == "GASTO"].index
            if len(idx_gasto) > 0:
                er_c.loc[idx_gasto[-1], "Ajuste_Auditoria"] = int(round(er_c.loc[idx_gasto[-1], "Ajuste_Auditoria"])) - dif_util
            else:
                nueva_er = pd.DataFrame(
                    [
                        {
                            "Codigo": "AJ-IR2",
                            "Cuenta": "AJUSTE CONCILIACION BENEFICIO ANTES IMPUESTO IR-2",
                            "Rubro": "INGRESO" if dif_util > 0 else "GASTO",
                            "Norma_RD": "Conciliación IR-2 / Anexo B1",
                            "Monto_Base": 0,
                            "Ajuste_Auditoria": abs(dif_util),
                            "Monto_Ajustado": abs(dif_util),
                        }
                    ]
                )
                er_c = pd.concat([er_c, nueva_er], ignore_index=True)
        er_c = normalizar_df_resultados(er_c)

    # 2. Cuadrar Ecuación Contable Activos = Pasivos + Patrimonio
    res_esf = calcular_resumen_situacion_y_conciliacion(esf_c)
    if res_esf["diferencia"] != 0:
        dif_cuadre = res_esf["diferencia"]  # Activos - (Pasivos + Patrimonio)
        if not esf_c.empty:
            idx_pat = esf_c[esf_c["Tipo_Elemento"].astype(str).str.upper() == "PATRIMONIO"].index
            if len(idx_pat) > 0:
                esf_c.loc[idx_pat[-1], "Ajuste_Auditoria"] = int(round(esf_c.loc[idx_pat[-1], "Ajuste_Auditoria"])) + dif_cuadre
            else:
                nueva_pat = pd.DataFrame(
                    [
                        {
                            "Codigo": "39901",
                            "Cuenta": "AJUSTE DE CUADRE PATRIMONIAL CONCILIADO",
                            "Tipo_Elemento": "PATRIMONIO",
                            "Seccion": "Patrimonio",
                            "Norma_RD": "NIC 1 / Conciliación Anexo A1",
                            "Monto_Base": 0,
                            "Ajuste_Auditoria": dif_cuadre,
                            "Monto_Ajustado": dif_cuadre,
                        }
                    ]
                )
                esf_c = pd.concat([esf_c, nueva_pat], ignore_index=True)
        esf_c = normalizar_df_situacion(esf_c)

    return esf_c, er_c


# ==============================================================================
# 7. MÓDULO DE CREACIÓN DEL IR-2 (PLANTILLAS EDITABLES + LLENADO AUTOMÁTICO)
# ==============================================================================
PLANTILLAS_IR2_PREDEFINIDAS: dict[str, dict[str, Any]] = {
    "IR-2 Estándar Sociedades RD (Ley 11-92 / DGII)": {
        "tasa_isr_sociedades": 0.27,
        "tasa_impuesto_activos": 0.01,
    },
    "IR-2 Sector Industrial / Manufactura (Anexo A1 y B1)": {
        "tasa_isr_sociedades": 0.27,
        "tasa_impuesto_activos": 0.01,
    },
}


def construir_plantilla_ir2_desde_documento_y_eeff(
    nombre_plantilla: str,
    datos_extraidos: dict[str, Any],
    df_esf: pd.DataFrame,
    df_er: pd.DataFrame,
) -> dict[str, Any]:
    esf_c = normalizar_df_situacion(df_esf)
    er_c = normalizar_df_resultados(df_er)
    res_esf = calcular_resumen_situacion_y_conciliacion(esf_c)
    res_er = calcular_resumen_resultados(er_c)
    dgii_ref = extraer_datos_declaracion_dgii_y_eeff(datos_extraidos)

    efectivo = (
        int(round(float(esf_c[esf_c["Cuenta"].astype(str).str.upper().str.contains("CTA|BANCO|CAJA|EFECTIVO", regex=True)]["Monto_Ajustado"].sum())))
        if not esf_c.empty
        else 0
    )
    cxc = (
        int(round(float(esf_c[esf_c["Cuenta"].astype(str).str.upper().str.contains("COBRAR|CXC", regex=True)]["Monto_Ajustado"].sum())))
        if not esf_c.empty
        else 0
    )
    act_fijos = (
        int(round(float(esf_c[esf_c["Tipo_Elemento"].astype(str).str.upper() == "ACTIVO_NO_CORRIENTE"]["Monto_Ajustado"].sum())))
        if not esf_c.empty
        else 0
    )
    anticipos = (
        int(round(float(esf_c[esf_c["Cuenta"].astype(str).str.upper().str.contains("ANTICIPO|SALDO A FAVOR|RET\\.", regex=True)]["Monto_Ajustado"].sum())))
        if not esf_c.empty
        else 0
    )

    utilidad_contable = int(round(dgii_ref.get("ir2_beneficio_antes_imp", 0.0))) or res_er["resultado_neto"]
    perdidas_comp = int(round(dgii_ref.get("ir2_perdidas_compensadas", 0.0)))
    renta_imponible = int(round(dgii_ref.get("ir2_renta_imponible", 0.0))) or max(0, utilidad_contable - perdidas_comp)
    isr_27 = int(round(dgii_ref.get("ir2_impuesto_liquidado", 0.0))) or int(round(renta_imponible * 0.27))
    imp_activos = int(round(dgii_ref.get("act_impuesto_1pct", 0.0))) or int(round(res_esf["activos"] * 0.01))
    saldo_neto_isr = int(round(dgii_ref.get("ir2_diferencia_pagar", 0.0))) or (isr_27 - anticipos)

    texto_doc = str((datos_extraidos or {}).get("texto_completo", ""))
    campos_detectados_doc = [
        ln.strip()
        for ln in texto_doc.splitlines()
        if any(k in ln.upper() for k in ("RNC", "PERIODO", "PERIOD", "ANEXO", "SITUACION", "RESULTADO", "ISR", "ITBIS"))
    ][:25]

    return {
        "nombre_plantilla": nombre_plantilla,
        "generado_en": datetime.now().isoformat(timespec="seconds"),
        "campos_detectados_paso1": campos_detectados_doc,
        "casillas_ir2": [
            {"Seccion": "Anexo A1 - Situación", "Casilla_Concepto": "Efectivo y Equivalentes", "Valor": efectivo, "Fuente": "Anexo A1 / Sistema"},
            {"Seccion": "Anexo A1 - Situación", "Casilla_Concepto": "Cuentas por Cobrar", "Valor": cxc, "Fuente": "Anexo A1 / Sistema"},
            {"Seccion": "Anexo A1 - Situación", "Casilla_Concepto": "Activos Fijos Netos", "Valor": act_fijos, "Fuente": "Anexo A1 / Sistema"},
            {"Seccion": "Anexo A1 - Situación", "Casilla_Concepto": "Total Activos (Casilla 6 A1)", "Valor": res_esf["activos"], "Fuente": "Anexo A1"},
            {"Seccion": "Anexo A1 - Situación", "Casilla_Concepto": "Total Pasivos", "Valor": res_esf["pasivos"], "Fuente": "Anexo A1"},
            {"Seccion": "Anexo A1 - Situación", "Casilla_Concepto": "Total Patrimonio", "Valor": res_esf["patrimonio"], "Fuente": "Anexo A1"},
            {"Seccion": "Anexo B1 / IR-2 Cas. A", "Casilla_Concepto": "Ingresos Brutos / Operacionales", "Valor": res_er["ingresos"], "Fuente": "Anexo B1 / IR-2 Cas. A"},
            {"Seccion": "Anexo B1 - Resultados", "Casilla_Concepto": "Costos de Ventas / Servicios", "Valor": res_er["costos"], "Fuente": "Anexo B1"},
            {"Seccion": "Anexo B1 - Resultados", "Casilla_Concepto": "Utilidad Bruta", "Valor": res_er["utilidad_bruta"], "Fuente": "Anexo B1"},
            {"Seccion": "Anexo B1 - Resultados", "Casilla_Concepto": "Gastos Operacionales", "Valor": res_er["gastos"], "Fuente": "Anexo B1"},
            {"Seccion": "IR-2 Casilla 1 / B1", "Casilla_Concepto": "Resultado Contable Neto / Beneficio IR-2", "Valor": utilidad_contable, "Fuente": "IR-2 Cas. 1 / B1"},
            {"Seccion": "IR-2 Casilla 8 / Anexo E", "Casilla_Concepto": "Pérdidas Años Anteriores Compensadas", "Valor": perdidas_comp, "Fuente": "IR-2 Cas. 8 / Anexo E"},
            {"Seccion": "IR-2 Casilla 11", "Casilla_Concepto": "Renta Neta Imponible", "Valor": renta_imponible, "Fuente": "IR-2 Cas. 11"},
            {"Seccion": "IR-2 Casilla 12", "Casilla_Concepto": "ISR 27% Impuesto Liquidado", "Valor": isr_27, "Fuente": "IR-2 Cas. 12"},
            {"Seccion": "ACT Casilla 39", "Casilla_Concepto": "Impuesto 1% Activos Imponibles", "Valor": imp_activos, "Fuente": "ACT Cas. 39"},
            {"Seccion": "Anexo A1 / DGII", "Casilla_Concepto": "Anticipos y Créditos Acreditables", "Valor": anticipos, "Fuente": "Anexo A1 / DGII"},
            {"Seccion": "IR-2 Casilla 23", "Casilla_Concepto": "Diferencia a Pagar / Saldo IR-2", "Valor": saldo_neto_isr, "Fuente": "IR-2 Cas. 23"},
        ],
    }


# ==============================================================================
# 8. REPORTERÍA OFICIAL ICPARD / NIA (4 MODELOS) + EXPORTACIÓN DOCX, XLSX Y TXT
# ==============================================================================
def construir_informe_auditoria_icpard(
    tipo_modelo: str,
    razon_social: str,
    rnc: str,
    periodo: str,
    cpa_nombre: str,
    cpa_exequatur: str,
    cpa_icpard: str,
    notas: str,
    firma_auditoria: str = "Baldera Santos y Asociados, SRL",
    direccion_auditoria: str = "Brisas del Este, Santo Domingo Este, República Dominicana · licpedrobaldera@gmail.com",
    marco_cumplimiento_rd: str = "el Código Tributario de la República Dominicana (Ley 11-92), la Ley General de las Sociedades Comerciales y Empresas Individuales de Responsabilidad Limitada (Ley 479-08) y las normativas aplicables del ICPARD",
    marco_imagen_fiel: str = "las Normas Internacionales de Información Financiera para Pequeñas y Medianas Entidades (NIIF para PYMES) / Normas Internacionales de Información Financiera (NIIF) aplicables en la República Dominicana",
    modalidad_otra_info: str = "Recibida previo a la emisión del informe",
    detalle_otra_info: str = "el informe de gestión y demás anexos complementarios del período auditado",
    asuntos_clave_texto: str = "Descripción del asunto: Evaluaciones de ingresos, cuentas por cobrar/pagar y cierre fiscal al período auditado.\nExplicación de importancia: Materialidad y relevancia en la presentación razonable de los estados financieros.\nTratamiento en auditoría: Pruebas sustantivas, revisión documental y conciliación de saldos.",
) -> str:
    ent = (razon_social or "ENTIDAD AUDITADA").strip()
    per = (periodo or "período auditado").strip()
    aud = (cpa_nombre or "Lic. Pedro Aníbal Baldera Rondón").strip()
    exq = (cpa_exequatur or "260-02").strip()
    icp = (cpa_icpard or "9545").strip()
    firma = (firma_auditoria or aud).strip()
    dir_txt = (direccion_auditoria or "Santo Domingo, República Dominicana").strip()
    fecha_hoy = datetime.now().strftime("%Y-%m-%d")
    id_ref = f"RNC/Cédula: {rnc}" if rnc else "RNC/Cédula: No especificado"

    responsabilidades_comunes = (
        "Responsabilidades del auditor en relación con la auditoría de los estados financieros\n"
        "Nuestros objetivos son obtener una seguridad razonable de que los estados financieros en su conjunto están libres de errores materiales, debido a fraude o error, y emitir un informe de auditoría que contiene nuestra opinión. Una seguridad razonable es un alto grado de seguridad, pero no garantiza que una auditoría realizada de acuerdo con las Normas Internacionales de Auditoría siempre detecte un error material cuando existe. Los errores pueden deberse a fraude o error y se consideran materiales si, individualmente o de forma agregada, podría esperarse razonablemente que influyan en las decisiones económicas que los usuarios toman basándose en los estados financieros.\n"
        "Como parte de una auditoría de acuerdo con las Normas Internacionales de Auditoría, aplicamos nuestro juicio profesional y mantenemos una actitud de escepticismo profesional durante toda la auditoría. También:\n"
        "• Identificamos y evaluamos los riesgos de errores materiales en los estados financieros, debido a fraude o error, diseñamos y realizamos procedimientos de auditoría para responder a esos riesgos y obtenemos evidencia de auditoría suficiente y adecuada para proporcionar una base para nuestra opinión. El riesgo de no detectar un error material resultante de un fraude es más elevado que en el caso que resulte de un error, ya que el fraude puede implicar colusión, falsificación, omisiones deliberadas, manifestaciones intencionalmente erróneas o anulación del control interno.\n"
        "• Obtenemos un entendimiento del control interno relevante para la auditoría con el fin de diseñar procedimientos de auditoría que sean apropiados en las circunstancias, pero no con el propósito de expresar una opinión sobre la efectividad del control interno de la Entidad.\n"
        "• Evaluamos lo adecuado de las políticas contables utilizadas y la razonabilidad de las estimaciones contables y revelaciones relacionadas efectuadas por la administración.\n"
        "• Concluimos sobre el uso adecuado por la administración del principio contable de negocio en marcha y, en base a la evidencia de auditoría obtenida, concluimos sobre si existe o no una incertidumbre material relacionada con hechos o condiciones que puedan generar una duda significativa sobre la capacidad de la entidad para continuar como negocio en marcha. Si llegamos a la conclusión de que existe una incertidumbre material, se requiere que llamemos la atención en nuestro informe de auditoría sobre las correspondientes revelaciones en los estados financieros o, si tales revelaciones no son adecuadas, que expresemos una opinión modificada. Nuestras conclusiones se basan en la evidencia de auditoría obtenida hasta la fecha de nuestro informe de auditoría. Sin embargo, hechos o condiciones futuros pueden ser causa de que la Entidad no pueda continuar como un negocio en marcha.\n"
        "• Nos comunicamos con los responsables del gobierno corporativo de la Entidad en relación con, entre otros asuntos, el alcance y la oportunidad de la auditoría planificados y los hallazgos de auditoría significativos, así como cualquier deficiencia significativa en el control interno que identificamos durante nuestra auditoría."
    )

    if "Cumplimiento" in tipo_modelo:
        return (
            f"INFORME DE LOS AUDITORES INDEPENDIENTES\n"
            f"[Entidades No Cotizadas de Conformidad con un Marco de Cumplimiento con Fines Generales · Opinión Limpia / Sin Salvedades]\n"
            f"A los Accionistas y/o Consejo de Administración o denominación similar de “{ent}” ({id_ref})\n\n"
            f"Opinión\n"
            f"Hemos auditado los estados financieros de “{ent}” (Entidad), que comprenden el balance general / estado de situación financiera al {per}, y los estados de resultados, cambios en el patrimonio neto y flujos de efectivo correspondientes al período/año terminado en esa fecha, así como las notas explicativas a los estados financieros que incluyen un resumen de las políticas contables significativas.\n"
            f"En nuestra opinión, los estados financieros adjuntos presentan razonablemente, en todos los aspectos materiales, la situación financiera de “{ent}” al {per}, su desempeño financiero y sus flujos de efectivo por el período/año terminado en dicha fecha, de acuerdo con {marco_cumplimiento_rd}.\n\n"
            f"Fundamento de la opinión\n"
            f"Hemos llevado a cabo nuestra auditoría de acuerdo con las Normas Internacionales de Auditoría. Nuestras responsabilidades bajo estas normas se describen más adelante en la sección “Responsabilidades del auditor en relación con la auditoría de los estados financieros” de nuestro informe. Somos independientes de la entidad de conformidad con el Código de Ética Profesional del Contador Público emitido por el Instituto de Contadores Públicos Autorizados de la República Dominicana (ICPARD) aplicables a nuestra auditoría de los estados financieros y hemos cumplido con las demás responsabilidades éticas de conformidad con esos requerimientos. Consideramos que la evidencia de auditoría que hemos obtenido es suficiente y adecuada para proporcionar una base para nuestra opinión.\n\n"
            f"Responsabilidades de la administración y de los responsables de gobierno corporativo en relación con los estados financieros\n"
            f"La administración de la Entidad es responsable de la preparación y presentación razonable de los estados financieros de acuerdo con {marco_cumplimiento_rd}, y del control interno que la administración considere necesario para permitir la preparación de estados financieros libres de errores materiales debido a fraude o error.\n"
            f"En la preparación de los estados financieros, la administración es responsable de evaluar la capacidad de la entidad para continuar como un negocio en marcha revelando, según corresponda, los asuntos relacionados con negocio en marcha y utilizando la base contable de negocio en marcha, salvo que la administración tenga la intención de liquidar la entidad o cesar sus operaciones, o bien no exista otra alternativa más realista que hacerlo.\n"
            f"Los responsables del gobierno corporativo de la entidad son responsables de supervisar el proceso de presentación de los informes financieros de la Entidad.\n\n"
            f"{responsabilidades_comunes}\n\n"
            f"NOTAS Y OBSERVACIONES DEL EXPEDIENTE\n{notas or 'Sin observaciones adicionales registradas.'}\n\n"
            f"({firma}) | Auditor Encargado: {aud} (Exequátur: {exq} · ICPARD: {icp})\n"
            f"Fecha: {fecha_hoy}\n"
            f"Dirección: {dir_txt}"
        )

    if "Privadas No Cotizadas" in tipo_modelo:
        return (
            f"INFORME DE LOS AUDITORES INDEPENDIENTES\n"
            f"[Entidades No Cotizadas de Conformidad con un Marco de Imagen Fiel · Privadas S.A., S.A.S., S.R.L., E.I.R.L. · Opinión Limpia]\n"
            f"A los Accionistas y/o Consejo de Administración o denominación similar de “{ent}” ({id_ref})\n\n"
            f"Opinión\n"
            f"Hemos auditado los estados financieros de “{ent}” (Entidad), que comprenden el balance general / estado de situación financiera al {per}, y los estados de resultados, cambios en el patrimonio neto y flujos de efectivo correspondientes al período/año terminado en esa fecha, así como las notas explicativas a los estados financieros que incluyen un resumen de las políticas contables significativas.\n"
            f"En nuestra opinión, los estados financieros adjuntos presentan razonablemente, en todos los aspectos materiales, la situación financiera de “{ent}” al {per}, su desempeño financiero y sus flujos de efectivo por el período/año terminado en dicha fecha, de acuerdo con {marco_imagen_fiel}.\n\n"
            f"Fundamento de la opinión\n"
            f"Hemos llevado a cabo nuestra auditoría de acuerdo con las Normas Internacionales de Auditoría. Nuestras responsabilidades bajo estas normas se describen más adelante en la sección “Responsabilidades del auditor en relación con la auditoría de los estados financieros” de nuestro informe. Somos independientes de la Entidad de acuerdo con el Código de Ética para Profesionales de la Contabilidad del Consejo de Normas Internacionales de Ética para Contadores (Código de Ética del IESBA) y los requerimientos de ética que son aplicables a nuestra auditoría de los estados financieros en la República Dominicana emitidos por el Instituto de Contadores Públicos Autorizados de la República Dominicana (ICPARD). Hemos cumplido con las demás responsabilidades éticas de conformidad con el Código de Ética del ICPARD y los requerimientos de ética del IESBA. Consideramos que la evidencia de auditoría que hemos obtenido es suficiente y adecuada para proporcionar una base para nuestra opinión.\n\n"
            f"Responsabilidades de la administración y de los responsables de gobierno corporativo en relación con los estados financieros\n"
            f"La administración de la Entidad es responsable de la preparación y presentación razonable de los estados financieros de conformidad con {marco_imagen_fiel}, y del control interno que la administración considere necesario para permitir la preparación de estados financieros libres de errores materiales debido a fraude o error.\n"
            f"En la preparación de los estados financieros, la administración es responsable de evaluar la capacidad de la entidad para continuar como un negocio en marcha revelando, según corresponda, los asuntos relacionados con negocio en marcha y utilizando la base contable de negocio en marcha, salvo que la administración tenga la intención de liquidar la entidad o cesar sus operaciones, o bien no exista otra alternativa realista.\n"
            f"Los responsables del gobierno corporativo de la entidad son responsables de supervisar el proceso de presentación de los informes financieros de la Entidad.\n\n"
            f"{responsabilidades_comunes}\n\n"
            f"NOTAS Y OBSERVACIONES DEL EXPEDIENTE\n{notas or 'Sin observaciones adicionales registradas.'}\n\n"
            f"({firma}) | Auditor Encargado: {aud} (Exequátur: {exq} · ICPARD: {icp})\n"
            f"Fecha: {fecha_hoy}\n"
            f"Dirección: {dir_txt}"
        )

    if "Consolidados" in tipo_modelo:
        return (
            f"INFORME DE LOS AUDITORES INDEPENDIENTES\n"
            f"[Estados Financieros Consolidados de Entidades Cotizadas / Listadas / Sociedades S.A. · Opinión Limpia]\n"
            f"A los Accionistas y/o Consejo de Administración o denominación similar de “{ent}” ({id_ref})\n\n"
            f"Opinión\n"
            f"Hemos auditado los estados financieros consolidados de “{ent}” (Entidad) y sus dependientes (el Grupo), que comprenden el balance general consolidado al {per}, y los estados de resultados global consolidado, cambios en el patrimonio neto consolidado y flujos de efectivo consolidados correspondientes al período/año terminado en esa fecha, así como las notas explicativas a los estados financieros que incluyen un resumen de las políticas contables significativas.\n"
            f"En nuestra opinión, los estados financieros consolidados adjuntos presentan razonablemente, en todos los aspectos materiales, la situación financiera consolidada de “{ent}” y sus dependientes (el grupo) al {per}, su desempeño financiero consolidado y sus flujos de efectivo consolidados por el período/año terminado en dicha fecha, de acuerdo con las Normas Internacionales de Información Financiera.\n\n"
            f"Fundamento de la opinión\n"
            f"Hemos llevado a cabo nuestra auditoría de acuerdo con las Normas Internacionales de Auditoría modificadas por el Instituto de Contadores Públicos Autorizados de la República Dominicana (ICPARD). Nuestras responsabilidades bajo estas normas se describen más adelante en la sección “Responsabilidades del auditor en relación con la auditoría de los estados financieros Consolidados” de nuestro informe. Somos independientes del grupo de acuerdo con el Código de Ética para Profesionales de la Contabilidad del Consejo de Normas Internacionales de Ética para Contadores (Código de Ética del IESBA) junto con los requerimientos de ética que son aplicables a nuestra auditoría de los estados financieros en la República Dominicana emitidos por el ICPARD. Hemos cumplido con las demás responsabilidades éticas de conformidad con esos requerimientos y el Código de Ética del IESBA. Consideramos que la evidencia de auditoría que hemos obtenido es suficiente y adecuada para proporcionar una base para nuestra opinión.\n\n"
            f"Asuntos Clave de la Auditoría\n"
            f"(En los casos de entidades de intermediación financiera, véase Circular SIB 002-17)\n"
            f"Los asuntos clave de auditoría son aquellos asuntos que, a nuestro juicio profesional, fueron de mayor importancia en nuestra auditoría de los estados financieros consolidados del período actual. Estos asuntos han sido tratados en el contexto de la auditoría de los estados financieros en su conjunto, y en la formación de nuestra opinión de auditoría sobre estos, y no expresamos una opinión por separado sobre esos asuntos.\n"
            f"{asuntos_clave_texto}\n\n"
            f"Otra Información\n"
            f"Ver Anexo no. 1 relacionado a la Resolución 23-02-2017 Acta no. 12-2016-2018 “Aplicación de la NIA 720 (Revisada) Responsabilidades del Auditor con respecto a la Otra Información” del ICPARD.\n"
            f"La gerencia es responsable por la otra información. La otra información comprende {detalle_otra_info} (pero no incluye los estados financieros consolidados ni nuestro correspondiente informe de auditoría sobre los mismos).\n"
            f"Nuestra opinión sobre los estados financieros consolidados no abarca la otra información y no expresamos ninguna forma de conclusión que proporcione un grado de seguridad al respecto. En relación con nuestra auditoría, nuestra responsabilidad es leer la otra información identificada y considerar si es materialmente inconsistente con los estados financieros consolidados o nuestros conocimientos obtenidos en la auditoría ({modalidad_otra_info}).\n\n"
            f"Responsabilidades de la administración y de los responsables de gobierno corporativo en relación con los estados financieros Consolidados\n"
            f"La administración del grupo es responsable de la preparación y presentación razonable de los estados financieros consolidados de conformidad con las Normas Internacionales de Información Financiera, y del control interno que la administración considere necesario para permitir la preparación de estados financieros libres de errores materiales debido a fraude o error.\n"
            f"En la preparación de los estados financieros consolidados, la administración es responsable de evaluar la capacidad del grupo para continuar como un negocio en marcha revelando, según corresponda, los asuntos relacionados con negocio en marcha y utilizando la base contable de negocio en marcha, salvo que la administración tenga la intención de liquidar el grupo o cesar sus operaciones, o bien no exista otra alternativa realista.\n"
            f"Los responsables del gobierno corporativo de la entidad son responsables de supervisar el proceso de presentación de los informes financieros del grupo.\n\n"
            f"Responsabilidades del auditor en relación con la auditoría de los estados financieros Consolidados\n"
            f"Nuestros objetivos son obtener una seguridad razonable de que los estados financieros consolidados en su conjunto están libres de errores materiales, debido a fraude o error, y emitir un informe de auditoría que contiene nuestra opinión. Una seguridad razonable es un alto grado de seguridad, pero no garantiza que una auditoría realizada de acuerdo con las Normas Internacionales de Auditoría modificadas por el ICPARD siempre detecte un error material cuando existe.\n"
            f"Evaluamos la presentación general, la estructura y el contenido de los estados financieros consolidados, incluyendo las revelaciones, y obtenemos evidencia suficiente y adecuada en relación con la información financiera de las entidades o actividades empresariales dentro del grupo para expresar una opinión sobre los estados financieros consolidados. Somos los únicos responsables de nuestra opinión de auditoría.\n"
            f"El socio del encargo de la auditoría que origina este informe de auditoría emitido por un auditor independiente es {aud} (Exequátur: {exq} · Registro ICPARD: {icp}).\n\n"
            f"NOTAS Y OBSERVACIONES DEL EXPEDIENTE\n{notas or 'Sin observaciones adicionales registradas.'}\n\n"
            f"({firma}) | Fecha: {fecha_hoy}\n"
            f"Dirección: {dir_txt}"
        )

    return (
        f"INFORME DE LOS AUDITORES INDEPENDIENTES\n"
        f"[Entidades Cotizadas / Listadas / Sociedades S.A. · Opinión Limpia / Sin Salvedades]\n"
        f"A los Accionistas y/o Consejo de Administración o denominación similar de “{ent}” ({id_ref})\n\n"
        f"Opinión\n"
        f"Hemos auditado los estados financieros de “{ent}” (Entidad), que comprenden el balance general / estado de situación financiera al {per}, y los estados del resultado integral, cambios en el patrimonio neto y flujos de efectivo correspondientes al período/año terminado en esa fecha, así como las notas explicativas a los estados financieros que incluyen un resumen de las políticas contables significativas.\n"
        f"En nuestra opinión, los estados financieros adjuntos presentan razonablemente, en todos los aspectos materiales, la situación financiera de “{ent}” al {per}, su desempeño financiero y sus flujos de efectivo por el período/año terminado en dicha fecha, de acuerdo con las Normas Internacionales de Información Financiera.\n\n"
        f"Fundamento de la opinión\n"
        f"Hemos llevado a cabo nuestra auditoría de acuerdo con las Normas Internacionales de Auditoría modificadas por el Instituto de Contadores Públicos Autorizados de la República Dominicana (ICPARD). Nuestras responsabilidades bajo estas normas se describen más adelante en la sección “Responsabilidades del auditor en relación con la auditoría de los estados financieros” de nuestro informe. Somos independientes de la Entidad de acuerdo con el Código de Ética para Profesionales de la Contabilidad del Consejo de Normas Internacionales de Ética para Contadores (Código de Ética del IESBA) y los requerimientos de ética que son aplicables a nuestra auditoría de los estados financieros en la República Dominicana emitidos por el Instituto de Contadores Públicos Autorizados de la República Dominicana (ICPARD). Hemos cumplido con las demás responsabilidades éticas de conformidad con el Código de Ética del ICPARD y los requerimientos de ética del IESBA. Consideramos que la evidencia de auditoría que hemos obtenido es suficiente y adecuada para proporcionar una base para nuestra opinión.\n\n"
        f"Asuntos Clave de la Auditoría\n"
        f"(En los casos de entidades de intermediación financiera, véase Circular SIB 002-17)\n"
        f"Los asuntos clave de auditoría son aquellos asuntos que, a nuestro juicio profesional, fueron de mayor importancia en nuestra auditoría de los estados financieros del período actual. Estos asuntos han sido tratados en el contexto de la auditoría de los estados financieros en su conjunto, y en la formación de nuestra opinión de auditoría sobre estos, y no expresamos una opinión por separado sobre esos asuntos.\n"
        f"{asuntos_clave_texto}\n\n"
        f"Otra Información\n"
        f"Ver Anexo no. 1 relacionado a la Resolución 23-02-2017 Acta no. 12-2016-2018 “Aplicación de la NIA 720 (Revisada) Responsabilidades del Auditor con respecto a la Otra Información” del ICPARD.\n"
        f"La gerencia es responsable por la otra información. La otra información comprende {detalle_otra_info} (pero no incluye los estados financieros ni nuestro correspondiente informe de auditoría sobre los mismos) — Modalidad: {modalidad_otra_info}.\n\n"
        f"Responsabilidades de la administración y de los responsables de gobierno corporativo en relación con los estados financieros\n"
        f"La administración de la Entidad es responsable de la preparación y presentación razonable de los estados financieros de conformidad con las Normas Internacionales de Información Financiera, y del control interno que la administración considere necesario para permitir la preparación de estados financieros libres de errores materiales debido a fraude o error.\n"
        f"En la preparación de los estados financieros, la administración es responsable de evaluar la capacidad de la entidad para continuar como un negocio en marcha revelando, según corresponda, los asuntos relacionados con negocio en marcha y utilizando la base contable de negocio en marcha, salvo que la administración tenga la intención de liquidar la entidad o cesar sus operaciones, o bien no exista otra alternativa realista.\n"
        f"Los responsables del gobierno corporativo de la entidad son responsables de supervisar el proceso de presentación de los informes financieros de la Entidad.\n\n"
        f"{responsabilidades_comunes}\n\n"
        f"NOTAS Y OBSERVACIONES DEL EXPEDIENTE\n{notas or 'Sin observaciones adicionales registradas.'}\n\n"
        f"El socio del encargo de la auditoría que origina este informe de auditoría emitido por un auditor independiente es {aud} (Exequátur: {exq} · Registro ICPARD: {icp}).\n"
        f"({firma}) | Fecha: {fecha_hoy}\n"
        f"Dirección: {dir_txt}"
    )


def generar_docx_bytes(
    titulo: str,
    informe_texto: str,
    df_esf: pd.DataFrame,
    df_er: pd.DataFrame,
    df_flujo: pd.DataFrame,
    df_capital: pd.DataFrame,
    df_conciliacion: pd.DataFrame | None = None,
    df_ir2: pd.DataFrame | None = None,
) -> bytes:
    try:
        docx_mod = importlib.import_module("docx")
        doc = docx_mod.Document()
        doc.add_heading(titulo, level=1)
        for par in informe_texto.split("\n\n"):
            if par.strip():
                doc.add_paragraph(par.strip())

        for nombre_sec, df_sec in [
            ("Conciliación y Cuadre de Estados", df_conciliacion if isinstance(df_conciliacion, pd.DataFrame) else pd.DataFrame()),
            ("Estado de Situación Financiera (Anexo A1)", df_esf),
            ("Estado de Resultados (Anexo B1)", df_er),
            ("Estado de Flujo de Efectivo", df_flujo),
            ("Estado de Capital / Patrimonio", df_capital),
            ("Plantilla / Determinación IR-2", df_ir2 if isinstance(df_ir2, pd.DataFrame) else pd.DataFrame()),
        ]:
            if isinstance(df_sec, pd.DataFrame) and not df_sec.empty:
                doc.add_heading(nombre_sec, level=2)
                cols = list(df_sec.columns)
                tbl = doc.add_table(rows=1, cols=len(cols))
                for j, c in enumerate(cols):
                    tbl.rows[0].cells[j].text = str(c)
                for _, row in df_sec.iterrows():
                    cells = tbl.add_row().cells
                    for j, c in enumerate(cols):
                        cells[j].text = str(row[c])

        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()
    except Exception:
        bloques_xml: list[str] = [f"<w:p><w:r><w:t>{titulo}</w:t></w:r></w:p>"]
        for linea in informe_texto.splitlines():
            limpio = linea.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            bloques_xml.append(f"<w:p><w:r><w:t>{limpio}</w:t></w:r></w:p>")
        for nombre_sec, df_sec in [
            ("Estado de Situación", df_esf),
            ("Estado de Resultados", df_er),
            ("Flujo de Efectivo", df_flujo),
            ("Estado de Capital", df_capital),
        ]:
            if isinstance(df_sec, pd.DataFrame) and not df_sec.empty:
                bloques_xml.append(f"<w:p><w:r><w:t>=== {nombre_sec} ===</w:t></w:r></w:p>")
                for _, r in df_sec.iterrows():
                    txt_r = " | ".join(f"{k}: {v}" for k, v in r.items()).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                    bloques_xml.append(f"<w:p><w:r><w:t>{txt_r}</w:t></w:r></w:p>")

        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{''.join(bloques_xml)}</w:body></w:document>"
        )
        out_zip = io.BytesIO()
        with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "[Content_Types].xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                "</Types>",
            )
            zf.writestr(
                "_rels/.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                "</Relationships>",
            )
            zf.writestr("word/document.xml", doc_xml)
        return out_zip.getvalue()


def generar_excel_completo(
    id_fiscal: str,
    razon_social: str,
    periodo_actual: str,
    modo_comparativo: bool,
    df_esf: pd.DataFrame,
    df_er: pd.DataFrame,
    df_flujo: pd.DataFrame,
    df_capital: pd.DataFrame,
    df_conciliacion: pd.DataFrame | None = None,
    df_comp_esf: pd.DataFrame | None = None,
    df_comp_er: pd.DataFrame | None = None,
    df_ir2: pd.DataFrame | None = None,
) -> bytes:
    limpio = normalizar_id_fiscal(id_fiscal)
    banco = obtener_banco_acumulado_entidad(limpio)
    esf_limpio = normalizar_df_situacion(df_esf)
    er_limpio = normalizar_df_resultados(df_er)
    fe_limpio = filtrar_y_redondear_sin_decimales(df_flujo, ["Monto"]) if isinstance(df_flujo, pd.DataFrame) and not df_flujo.empty else _df_flujo_vacio()
    ec_limpio = filtrar_y_redondear_sin_decimales(df_capital, ["Saldo_En_Situacion"]) if isinstance(df_capital, pd.DataFrame) and not df_capital.empty else _df_capital_vacio()

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        if isinstance(df_conciliacion, pd.DataFrame) and not df_conciliacion.empty:
            df_conciliacion.to_excel(writer, sheet_name="Conciliacion_Cuadre", index=False)
        (esf_limpio if not esf_limpio.empty else _df_esf_vacio()).to_excel(writer, sheet_name="Situacion_Anexo_A1", index=False)
        (er_limpio if not er_limpio.empty else _df_er_vacio()).to_excel(writer, sheet_name="Resultados_Anexo_B1", index=False)
        fe_limpio.to_excel(writer, sheet_name="Flujo_Efectivo", index=False)
        ec_limpio.to_excel(writer, sheet_name="Estado_Capital", index=False)
        if modo_comparativo:
            if isinstance(df_comp_esf, pd.DataFrame) and not df_comp_esf.empty:
                df_comp_esf.to_excel(writer, sheet_name="Comp_Situacion", index=False)
            if isinstance(df_comp_er, pd.DataFrame) and not df_comp_er.empty:
                df_comp_er.to_excel(writer, sheet_name="Comp_Resultados", index=False)
        if isinstance(df_ir2, pd.DataFrame) and not df_ir2.empty:
            df_ir2.to_excel(writer, sheet_name="Creacion_IR2", index=False)
        (pd.DataFrame(banco) if banco else pd.DataFrame(columns=["Periodo", "Estado", "Total_Activos", "Total_Ingresos", "Resultado_Neto"])).to_excel(
            writer, sheet_name="Banco_Periodos", index=False
        )
    return output.getvalue()


# ==============================================================================
# 9. IA INTEGRADA PARA MANTENIMIENTO AUTÓNOMO Y ACTUALIZACIÓN DEL SISTEMA ONLINE
# ==============================================================================
def ejecutar_ia_mantenimiento(
    instruccion_usuario: str,
    codigo_actual: str,
    usar_gemini_api: bool = True,
) -> dict[str, Any]:
    prompt_limpio = (instruccion_usuario or "").strip()
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
    if not api_key and hasattr(st, "secrets"):
        try:
            api_key = str(st.secrets.get("GEMINI_API_KEY", "") or st.secrets.get("GOOGLE_API_KEY", ""))
        except Exception:
            api_key = ""

    prompt_enriquecido = (
        f"Eres un ingeniero senior de sistemas contables y de auditoría en Python/Streamlit para República Dominicana. "
        f"Analiza la solicitud de mantenimiento y responde con un diagnóstico claro y, si aplica, un bloque de código Python válido "
        f"sin decimales ni cuentas < 0.01.\n\nSolicitud: {prompt_limpio}\n\nLongitud del archivo actual: {len(codigo_actual)} caracteres."
    )

    if usar_gemini_api and api_key:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
            payload = {"contents": [{"parts": [{"text": prompt_enriquecido}]}]}
            resp = requests.post(url, json=payload, timeout=25)
            resp.raise_for_status()
            data = resp.json()
            texto_ia = (
                data.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
            )
            if texto_ia.strip():
                return {
                    "motor": "Gemini API (Integrado Online)",
                    "prompt_optimizado": prompt_enriquecido,
                    "respuesta": texto_ia.strip(),
                }
        except Exception:
            pass

    respuesta_local = (
        f"[Motor Autónomo Interno del Sistema · Sin dependencia externa]\n"
        f"Objetivo detectado: {prompt_limpio}\n"
        f"Verificación automática: el archivo '{Path(__file__).name}' tiene {len(codigo_actual.splitlines())} líneas.\n"
        f"Reglas activas aplicadas: (1) exclusión de cuentas con monto absoluto < 0.01, "
        f"(2) redondeo sin decimales en montos y estados, (3) separación de Flujo de Efectivo y Estado de Capital, "
        f"(4) conciliación y ajuste con IR-2/Anexo A1/Anexo B1 y reportería ICPARD/NIA, (5) autoguardado persistente en SQLite."
    )
    return {
        "motor": "Motor Autónomo Local del Sistema (100% Integrado)",
        "prompt_optimizado": prompt_enriquecido,
        "respuesta": respuesta_local,
    }


def validar_sintaxis_python(codigo: str) -> tuple[bool, str]:
    try:
        ast.parse(codigo)
        return True, "Sintaxis Python válida (AST verificado sin errores)."
    except SyntaxError as exc:
        return False, f"Error de sintaxis en línea {exc.lineno}: {exc.msg}"


# ==============================================================================
# 10. GESTIÓN DE ESTADO SEGURA (CERO STREAMLITWIDGETALREADYINSTANTIATEDERROR)
# ==============================================================================
def inicializar_estado() -> None:
    inicializar_bd()
    defaults: dict[str, Any] = {
        "rnc_empresa": "131224385",
        "razon_social_empresa": "DEJA INDUSTRIAL, EIRL",
        "estado_dgii": "ACTIVO",
        "periodo_fiscal": "30 de septiembre de 2026",
        "estado_expediente": "EN_PROCESO",
        "cpa_nombre": "Lic. Pedro Aníbal Baldera Rondón",
        "cpa_exequatur": "260-02",
        "cpa_icpard": "9545",
        "firma_auditoria": "Baldera Santos y Asociados, SRL",
        "direccion_auditoria": "Brisas del Este, Santo Domingo Este, República Dominicana · licpedrobaldera@gmail.com",
        "marco_cumplimiento_rd": "el Código Tributario de la República Dominicana (Ley 11-92), la Ley General de las Sociedades Comerciales y Empresas Individuales de Responsabilidad Limitada (Ley 479-08) y las normativas aplicables del ICPARD",
        "marco_imagen_fiel": "las Normas Internacionales de Información Financiera para Pequeñas y Medianas Entidades (NIIF para PYMES) / Normas Internacionales de Información Financiera (NIIF) aplicables en la República Dominicana",
        "modalidad_otra_info": "Recibida previo a la emisión del informe",
        "detalle_otra_info": "el informe de gestión y demás anexos complementarios del período auditado",
        "asuntos_clave_texto": "Descripción del asunto: Evaluaciones de ingresos, cuentas por cobrar/pagar y cierre fiscal al período auditado.\nExplicación de importancia: Materialidad y relevancia en la presentación razonable de los estados financieros.\nTratamiento en auditoría: Pruebas sustantivas, revisión documental y conciliación de saldos.",
        "notas_expediente": "",
        "archivo_origen_actual": "",
        "datos_extraidos": {},
        "pagina_actual_doc": 1,
        "porcentaje_carga_doc": 0,
        "estado_situacion": _df_esf_vacio(),
        "estado_resultados": _df_er_vacio(),
        "flujo_efectivo": _df_flujo_vacio(),
        "estado_capital": _df_capital_vacio(),
        "df_ir2_actual": pd.DataFrame(),
        "plantilla_ir2_nombre": "Plantilla_IR2_Activa",
        "tipo_informe_icpard": MODELOS_INFORME_ICPARD[0],
        "modo_comparativo_eeff": False,
        "periodos_comparar": [],
        "cambios_guardados_para_informe": False,
        "ultimo_hash_guardado": "",
        "ultimo_timestamp_guardado": "",
        "ia_prompt_borrador": "",
        "ia_respuesta_ultima": "",
        "ia_codigo_prueba": "",
        "_parches_widgets": {},
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _programar_parche_widget(clave_widget: str, valor: Any) -> None:
    parches = dict(st.session_state.get("_parches_widgets", {}))
    parches[clave_widget] = valor
    st.session_state["_parches_widgets"] = parches


def _aplicar_parches_widgets() -> None:
    parches = dict(st.session_state.get("_parches_widgets", {}))
    for clave, valor in parches.items():
        st.session_state[clave] = valor
    st.session_state["_parches_widgets"] = {}


def _df_a_records(df: Any) -> list[dict[str, Any]]:
    if isinstance(df, pd.DataFrame) and not df.empty:
        return sanear_json(df.to_dict(orient="records"))
    return []


def _construir_payload() -> dict[str, Any]:
    datos_ext = dict(st.session_state.get("datos_extraidos", {}) or {})
    paginas_sin_bytes = []
    for p in datos_ext.get("paginas", []) or []:
        paginas_sin_bytes.append(
            {
                "archivo": p.get("archivo", ""),
                "pagina": p.get("pagina"),
                "pagina_archivo": p.get("pagina_archivo"),
                "total_paginas": p.get("total_paginas"),
                "texto": p.get("texto", ""),
                "tiene_imagen": bool(p.get("imagen_png")),
            }
        )
    datos_ext_limpio = {**datos_ext, "paginas": paginas_sin_bytes}

    return {
        "rnc": normalizar_id_fiscal(st.session_state.get("rnc_empresa", "")),
        "razon_social": st.session_state.get("razon_social_empresa", ""),
        "estado_dgii": st.session_state.get("estado_dgii", ""),
        "periodo_fiscal": st.session_state.get("periodo_fiscal", ""),
        "estado_expediente": st.session_state.get("estado_expediente", "EN_PROCESO"),
        "cpa_nombre": st.session_state.get("cpa_nombre", ""),
        "cpa_exequatur": st.session_state.get("cpa_exequatur", ""),
        "cpa_icpard": st.session_state.get("cpa_icpard", ""),
        "firma_auditoria": st.session_state.get("firma_auditoria", ""),
        "direccion_auditoria": st.session_state.get("direccion_auditoria", ""),
        "marco_cumplimiento_rd": st.session_state.get("marco_cumplimiento_rd", ""),
        "marco_imagen_fiel": st.session_state.get("marco_imagen_fiel", ""),
        "modalidad_otra_info": st.session_state.get("modalidad_otra_info", ""),
        "detalle_otra_info": st.session_state.get("detalle_otra_info", ""),
        "asuntos_clave_texto": st.session_state.get("asuntos_clave_texto", ""),
        "notas_expediente": st.session_state.get("notas_expediente", ""),
        "archivo_origen": st.session_state.get("archivo_origen_actual", ""),
        "modo_comparativo_eeff": bool(st.session_state.get("modo_comparativo_eeff", False)),
        "tipo_informe_icpard": st.session_state.get("tipo_informe_icpard", ""),
        "datos_extraidos": datos_ext_limpio,
        "estado_situacion": _df_a_records(normalizar_df_situacion(st.session_state.get("estado_situacion"))),
        "estado_resultados": _df_a_records(normalizar_df_resultados(st.session_state.get("estado_resultados"))),
        "flujo_efectivo": _df_a_records(st.session_state.get("flujo_efectivo")),
        "estado_capital": _df_a_records(st.session_state.get("estado_capital")),
        "ir2_casillas": _df_a_records(st.session_state.get("df_ir2_actual")),
    }


def autoguardar_ahora(accion_log: str = "AUTOGUARDADO", detalle_log: str = "") -> bool:
    limpio = normalizar_id_fiscal(st.session_state.get("rnc_empresa", ""))
    periodo = (st.session_state.get("periodo_fiscal", "") or "").strip()
    if len(limpio) not in (9, 11) or not periodo:
        return False

    payload = _construir_payload()
    res = autoguardar_expediente_bd(
        id_fiscal=limpio,
        periodo_fiscal=periodo,
        datos_expediente=payload,
        razon_social=st.session_state.get("razon_social_empresa", ""),
        estado_dgii=st.session_state.get("estado_dgii", ""),
        estado_expediente=st.session_state.get("estado_expediente", "EN_PROCESO"),
        archivo_origen=st.session_state.get("archivo_origen_actual", ""),
        notas_periodo=st.session_state.get("notas_expediente", ""),
        accion_log=accion_log,
        detalle_log=detalle_log,
        ultimo_hash_conocido=st.session_state.get("ultimo_hash_guardado", ""),
    )
    st.session_state["ultimo_hash_guardado"] = res["hash"]
    if res.get("guardado"):
        st.session_state["ultimo_timestamp_guardado"] = res["timestamp"]
        st.session_state["cambios_guardados_para_informe"] = True
    return bool(res.get("guardado"))


def on_cambio_campo_o_tab() -> None:
    st.session_state["cambios_guardados_para_informe"] = False
    autoguardar_ahora(accion_log="CAMBIO_CLIC_TAB", detalle_log="Guardado automático en cambio de foco/campo.")


def cargar_entidad_y_periodo(id_fiscal: str, periodo_fiscal: str | None = None, programar_widgets: bool = True) -> None:
    limpio = normalizar_id_fiscal(id_fiscal)
    if not limpio:
        return

    periodos = listar_periodos_entidad(limpio)
    periodo_objetivo = (
        (periodo_fiscal or "").strip()
        or (periodos[0]["periodo_fiscal"] if periodos else st.session_state.get("periodo_fiscal", "30 de septiembre de 2026"))
    )

    exp = cargar_expediente_periodo(limpio, periodo_objetivo)
    if exp is not None:
        datos = exp.get("datos", {})
        razon_val = datos.get("razon_social", "") or st.session_state.get("razon_social_empresa", "")
        estado_dgii_val = datos.get("estado_dgii", "") or st.session_state.get("estado_dgii", "")
        estado_exp_val = exp.get("estado_expediente", "EN_PROCESO")
        cpa_nom_val = datos.get("cpa_nombre", st.session_state.get("cpa_nombre", ""))
        cpa_exeq_val = datos.get("cpa_exequatur", st.session_state.get("cpa_exequatur", "260-02"))
        cpa_icp_val = datos.get("cpa_icpard", st.session_state.get("cpa_icpard", "9545"))
        notas_val = exp.get("notas_periodo", "")
        st.session_state["archivo_origen_actual"] = exp.get("archivo_origen", "")
        st.session_state["datos_extraidos"] = datos.get("datos_extraidos", {})
        st.session_state["modo_comparativo_eeff"] = bool(datos.get("modo_comparativo_eeff", False))
        if datos.get("tipo_informe_icpard") in MODELOS_INFORME_ICPARD:
            st.session_state["tipo_informe_icpard"] = datos.get("tipo_informe_icpard")
        for campo_extra in (
            "firma_auditoria",
            "direccion_auditoria",
            "marco_cumplimiento_rd",
            "marco_imagen_fiel",
            "modalidad_otra_info",
            "detalle_otra_info",
            "asuntos_clave_texto",
        ):
            if datos.get(campo_extra) is not None:
                st.session_state[campo_extra] = datos.get(campo_extra)

        esf_rows = datos.get("estado_situacion", []) or []
        er_rows = datos.get("estado_resultados", []) or []
        fe_rows = datos.get("flujo_efectivo", []) or []
        ec_rows = datos.get("estado_capital", []) or []
        ir2_rows = datos.get("ir2_casillas", []) or []

        st.session_state["estado_situacion"] = normalizar_df_situacion(pd.DataFrame(esf_rows)) if esf_rows else _df_esf_vacio()
        st.session_state["estado_resultados"] = normalizar_df_resultados(pd.DataFrame(er_rows)) if er_rows else _df_er_vacio()
        st.session_state["flujo_efectivo"] = filtrar_y_redondear_sin_decimales(pd.DataFrame(fe_rows), ["Monto"]) if fe_rows else _df_flujo_vacio()
        st.session_state["estado_capital"] = filtrar_y_redondear_sin_decimales(pd.DataFrame(ec_rows), ["Saldo_En_Situacion"]) if ec_rows else _df_capital_vacio()
        st.session_state["df_ir2_actual"] = filtrar_y_redondear_sin_decimales(pd.DataFrame(ir2_rows), ["Valor"]) if ir2_rows else pd.DataFrame()
        st.session_state["ultimo_hash_guardado"] = exp.get("hash_contenido", "")
        st.session_state["ultimo_timestamp_guardado"] = exp.get("actualizado_en", "")
        st.session_state["cambios_guardados_para_informe"] = True
    else:
        razon_val = st.session_state.get("razon_social_empresa", "")
        estado_dgii_val = st.session_state.get("estado_dgii", "")
        estado_exp_val = "EN_PROCESO"
        cpa_nom_val = st.session_state.get("cpa_nombre", "")
        cpa_exeq_val = st.session_state.get("cpa_exequatur", "260-02")
        cpa_icp_val = st.session_state.get("cpa_icpard", "9545")
        notas_val = ""
        st.session_state["archivo_origen_actual"] = ""
        st.session_state["datos_extraidos"] = {}
        st.session_state["estado_situacion"] = _df_esf_vacio()
        st.session_state["estado_resultados"] = _df_er_vacio()
        st.session_state["flujo_efectivo"] = _df_flujo_vacio()
        st.session_state["estado_capital"] = _df_capital_vacio()
        st.session_state["df_ir2_actual"] = pd.DataFrame()
        st.session_state["ultimo_hash_guardado"] = ""
        st.session_state["cambios_guardados_para_informe"] = False

    if programar_widgets:
        _programar_parche_widget("rnc_empresa", limpio)
        _programar_parche_widget("razon_social_empresa", razon_val)
        _programar_parche_widget("estado_dgii", estado_dgii_val)
        _programar_parche_widget("periodo_fiscal", periodo_objetivo)
        _programar_parche_widget("estado_expediente", estado_exp_val)
        _programar_parche_widget("cpa_nombre", cpa_nom_val)
        _programar_parche_widget("cpa_exequatur", cpa_exeq_val)
        _programar_parche_widget("cpa_icpard", cpa_icp_val)
        _programar_parche_widget("notas_expediente", notas_val)
    else:
        st.session_state["rnc_empresa"] = limpio
        st.session_state["razon_social_empresa"] = razon_val
        st.session_state["estado_dgii"] = estado_dgii_val
        st.session_state["periodo_fiscal"] = periodo_objetivo
        st.session_state["estado_expediente"] = estado_exp_val
        st.session_state["cpa_nombre"] = cpa_nom_val
        st.session_state["cpa_exequatur"] = cpa_exeq_val
        st.session_state["cpa_icpard"] = cpa_icp_val
        st.session_state["notas_expediente"] = notas_val


def ejecutar_validacion_rnc(desde_callback_widget: bool = False) -> None:
    limpio = normalizar_id_fiscal(st.session_state.get("rnc_empresa", ""))
    if not limpio:
        return

    periodos_previos = listar_periodos_entidad(limpio)
    periodo_previo = periodos_previos[0]["periodo_fiscal"] if periodos_previos else None

    try:
        info_dgii = buscar_dgii_por_rnc(limpio)
    except Exception as exc:
        info_dgii = None
        estado_res = f"ERROR_DGII: {exc}"
    else:
        estado_res = info_dgii["estado"] if info_dgii else "NO_ENCONTRADO"

    razon_res = (
        info_dgii["razon_social"]
        if info_dgii
        else st.session_state.get("razon_social_empresa", "")
    )

    if info_dgii:
        registrar_entidad_o_actualizar(
            id_fiscal=limpio,
            razon_social=info_dgii["razon_social"],
            nombre_comercial=info_dgii["nombre_comercial"],
            estado_dgii=info_dgii["estado"],
        )

    if desde_callback_widget:
        if periodo_previo:
            cargar_entidad_y_periodo(limpio, periodo_previo, programar_widgets=False)
        st.session_state["rnc_empresa"] = limpio
        if info_dgii:
            st.session_state["razon_social_empresa"] = razon_res
        st.session_state["estado_dgii"] = estado_res
        autoguardar_ahora("VALIDAR_DGII", f"RNC {limpio} validado ({estado_res})")
    else:
        if periodo_previo:
            cargar_entidad_y_periodo(limpio, periodo_previo, programar_widgets=True)
        _programar_parche_widget("rnc_empresa", limpio)
        if info_dgii:
            _programar_parche_widget("razon_social_empresa", razon_res)
        _programar_parche_widget("estado_dgii", estado_res)
        autoguardar_ahora("VALIDAR_DGII", f"RNC {limpio} validado ({estado_res})")
        st.rerun()


def on_validar_rnc() -> None:
    ejecutar_validacion_rnc(desde_callback_widget=True)


def on_seleccionar_coincidencia_dgii() -> None:
    seleccion = st.session_state.get("selector_coincidencia_dgii", "")
    if " | " in seleccion:
        rnc_sel, razon_sel = seleccion.split(" | ", 1)
        limpio = normalizar_id_fiscal(rnc_sel)
        cargar_entidad_y_periodo(limpio, st.session_state.get("periodo_fiscal"), programar_widgets=False)
        st.session_state["rnc_empresa"] = limpio
        st.session_state["razon_social_empresa"] = razon_sel.strip()
        st.session_state["estado_dgii"] = "ACTIVO"
        autoguardar_ahora("SELECCION_DGII", f"Seleccionado {limpio} - {razon_sel.strip()}")


# ==============================================================================
# 11. INICIALIZACIÓN Y BARRA LATERAL
# ==============================================================================
inicializar_estado()
_aplicar_parches_widgets()

with st.sidebar:
    st.header("🏢 Entidad, Períodos y CPA")

    entidades_guardadas = listar_entidades()
    if entidades_guardadas:
        opciones_clientes = ["-- Escribir RNC/Cédula o buscar por nombre --"] + [
            f"{e['id_fiscal']} | {e['razon_social'] or 'Sin razón social'} ({e['total_periodos']} per.)"
            for e in entidades_guardadas
        ]
        elegido_cliente = st.selectbox(
            "Clientes / Expedientes en BD",
            options=opciones_clientes,
            key="sb_selector_cliente_bd",
        )
        if elegido_cliente != "-- Escribir RNC/Cédula o buscar por nombre --":
            rnc_bd = elegido_cliente.split(" | ", 1)[0].strip()
            if rnc_bd != normalizar_id_fiscal(st.session_state.get("rnc_empresa", "")):
                autoguardar_ahora("CAMBIO_CLIENTE", f"Guardado previo antes de abrir {rnc_bd}")
                cargar_entidad_y_periodo(rnc_bd, programar_widgets=True)
                st.rerun()

    st.text_input(
        "RNC de la Empresa / Cédula (DGII)",
        key="rnc_empresa",
        placeholder="Ej: 131224385",
        on_change=on_validar_rnc,
    )

    col_v1, col_v2 = st.columns([3, 1])
    with col_v1:
        if st.button("🔍 Validar RNC / DGII", use_container_width=True):
            ejecutar_validacion_rnc(desde_callback_widget=False)
    with col_v2:
        if st.button("🔄", help="Forzar actualización padrón DGII (automático cada 20 min)"):
            cargar_padron_dgii.clear()
            ejecutar_validacion_rnc(desde_callback_widget=False)
            st.toast("Padrón oficial DGII sincronizado.")

    rnc_digitos = normalizar_id_fiscal(st.session_state.get("rnc_empresa", ""))
    estado_dgii_actual = st.session_state.get("estado_dgii", "")
    if rnc_digitos:
        if len(rnc_digitos) in (9, 11):
            tipo_label = "Persona Jurídica (9 dígitos)" if len(rnc_digitos) == 9 else "Persona Física / Cédula (11 dígitos)"
            if estado_dgii_actual == "NO_ENCONTRADO":
                st.warning(f"{tipo_label}: no figura en el padrón público DGII.")
            elif estado_dgii_actual.startswith("ERROR_DGII"):
                st.warning(f"{tipo_label}: {estado_dgii_actual}")
            elif estado_dgii_actual:
                st.success(f"DGII Verificado ({tipo_label}) · Estado: **{estado_dgii_actual}**")
            else:
                st.info(f"{tipo_label} válida. Pulsa Validar o Enter para completar Razón Social.")
        else:
            st.error("El RNC debe tener 9 dígitos o la Cédula 11 dígitos.")

    razon_actual = st.text_input(
        "Razón Social (Según Registro DGII)",
        key="razon_social_empresa",
        placeholder="Escribe el nombre para buscar en DGII...",
        on_change=on_cambio_campo_o_tab,
    )

    if len((razon_actual or "").strip()) >= 3:
        try:
            coincidencias = buscar_dgii_por_nombre(razon_actual)
            if not coincidencias.empty:
                ya_exacto = (
                    len(coincidencias) == 1
                    and coincidencias.iloc[0]["rnc"] == rnc_digitos
                    and coincidencias.iloc[0]["razon_social"].upper() == razon_actual.strip().upper()
                )
                if not ya_exacto:
                    opciones_dgii = ["-- Seleccionar de lista oficial DGII --"] + [
                        f"{row['rnc']} | {row['razon_social']}"
                        for _, row in coincidencias.iterrows()
                    ]
                    st.selectbox(
                        f"Coincidencias DGII ({len(coincidencias)}):",
                        options=opciones_dgii,
                        key="selector_coincidencia_dgii",
                        on_change=on_seleccionar_coincidencia_dgii,
                    )
        except Exception as exc:
            st.caption(f"Búsqueda por nombre temporalmente no disponible: {exc}")

    st.text_input(
        "Período Fiscal / Alcance Auditado",
        key="periodo_fiscal",
        placeholder="Ej: 30 de septiembre de 2026",
        on_change=on_cambio_campo_o_tab,
    )

    if len(rnc_digitos) in (9, 11):
        periodos_ent = listar_periodos_entidad(rnc_digitos)
        lista_per = [p["periodo_fiscal"] for p in periodos_ent]
        per_actual = st.session_state.get("periodo_fiscal", "30 de septiembre de 2026")
        if per_actual and per_actual not in lista_per:
            lista_per = [per_actual] + lista_per
        if lista_per:
            per_elegido = st.selectbox(
                "Períodos / Años guardados del cliente",
                options=lista_per,
                index=lista_per.index(per_actual) if per_actual in lista_per else 0,
                key="sb_selector_periodo_entidad",
            )
            if per_elegido != per_actual:
                autoguardar_ahora("CAMBIO_PERIODO", f"Guardado previo antes de abrir {per_elegido}")
                cargar_entidad_y_periodo(rnc_digitos, per_elegido, programar_widgets=True)
                st.rerun()

        st.selectbox(
            "Estado del Expediente",
            options=ESTADOS_EXPEDIENTE,
            key="estado_expediente",
            on_change=on_cambio_campo_o_tab,
        )

    st.markdown("### ✒️ Credenciales del Auditor CPA")
    st.text_input("Nombre del Contador / Socio Encargo", key="cpa_nombre", on_change=on_cambio_campo_o_tab)
    st.text_input("Número de Exequátur", key="cpa_exequatur", on_change=on_cambio_campo_o_tab)
    st.text_input("Código Registro ICPARD", key="cpa_icpard", on_change=on_cambio_campo_o_tab)
    st.text_input("Firma de Auditoría", key="firma_auditoria", on_change=on_cambio_campo_o_tab)
    st.text_input("Dirección / Contacto del Informe", key="direccion_auditoria", on_change=on_cambio_campo_o_tab)

    if st.session_state.get("ultimo_timestamp_guardado"):
        st.caption(f"✅ Autoguardado activo · {st.session_state['ultimo_timestamp_guardado']}")


# ==============================================================================
# 12. CUERPO PRINCIPAL: PESTAÑAS DE PRODUCCIÓN 100/100
# ==============================================================================
st.title("📊 Sistema Integral de Auditoría, IR-2 y Estados Financieros (RD)")
st.caption(
    "Carga hasta 10 GB multiformato/multidocumento · Anexo A1/B1 (≥ 0.01 y sin decimales) · Flujo y Capital separados · Conciliación y Ajuste IR-2 · Reportería ICPARD/NIA e IA"
)

tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs(
    [
        "1️⃣ Carga Multiformato (10 GB) y Visor",
        "2️⃣ Anexo A1/B1 · Flujo, Capital y Cuadre",
        "3️⃣ Período vs. Comparativo y Banco",
        "4️⃣ Creación del IR-2 (Plantillas IA)",
        "5️⃣ Reportería ICPARD/NIA, Impresión y Exportación",
        "6️⃣ Mantenimiento IA y Bitácora",
    ]
)

with tab1:
    st.subheader("Paso 1 · Carga Multiformato y Multidocumento (Hasta 10 GB) con Visor en Línea")
    archivos_subidos = st.file_uploader(
        "Selecciona uno o varios archivos (PDF, Excel, Word .docx, CSV, TXT, imágenes) — Límite hasta 10 GB",
        type=["pdf", "png", "jpg", "jpeg", "xlsx", "xls", "docx", "csv", "txt"],
        accept_multiple_files=True,
    )

    pct_actual = int(st.session_state.get("porcentaje_carga_doc", 0))
    prog_bar = st.progress(pct_actual)
    prog_txt = st.empty()
    if pct_actual > 0:
        prog_txt.caption(f"Porcentaje de carga actual: {pct_actual}%")

    if st.button("⚡ Cargar y Procesar Documentos en Línea (%)", type="primary"):
        if not archivos_subidos:
            st.warning("Selecciona al menos un archivo para cargar.")
        elif len(normalizar_id_fiscal(st.session_state.get("rnc_empresa", ""))) not in (9, 11):
            st.warning("Ingresa o valida primero un RNC (9 dígitos) o Cédula/RNC (11 dígitos) en la barra lateral.")
        else:
            extraido = extraer_multiples_documentos_pagina_a_pagina(
                archivos_subidos,
                progress_bar=prog_bar,
                status_placeholder=prog_txt,
            )
            st.session_state["porcentaje_carga_doc"] = 100
            st.session_state["datos_extraidos"] = extraido
            st.session_state["archivo_origen_actual"] = extraido.get("archivo_nombre", "")
            st.session_state["pagina_actual_doc"] = 1
            st.session_state["cambios_guardados_para_informe"] = False

            df_esf_auto, df_er_auto = extraer_anexo_a1_y_b1_desde_documento(extraido)
            df_fe_auto, df_ec_auto = generar_flujo_efectivo_y_estado_capital(
                df_esf_auto,
                df_er_auto,
                normalizar_id_fiscal(st.session_state.get("rnc_empresa", "")),
                st.session_state.get("periodo_fiscal", "30 de septiembre de 2026"),
            )
            st.session_state["estado_situacion"] = df_esf_auto
            st.session_state["estado_resultados"] = df_er_auto
            st.session_state["flujo_efectivo"] = df_fe_auto
            st.session_state["estado_capital"] = df_ec_auto

            plantilla_auto = construir_plantilla_ir2_desde_documento_y_eeff(
                nombre_plantilla=f"Plantilla_IR2_{st.session_state.get('rnc_empresa', '')}",
                datos_extraidos=extraido,
                df_esf=df_esf_auto,
                df_er=df_er_auto,
            )
            st.session_state["df_ir2_actual"] = pd.DataFrame(plantilla_auto["casillas_ir2"])
            guardar_plantilla_ir2_bd(
                nombre_plantilla=plantilla_auto["nombre_plantilla"],
                descripcion="Plantilla generada automáticamente desde documentos cargados en Paso 1.",
                origen_archivo=extraido.get("archivo_nombre", ""),
                estructura=plantilla_auto,
            )

            autoguardar_ahora(
                accion_log="CARGA_MULTIDOCUMENTO",
                detalle_log=f"Cargados {len(archivos_subidos)} archivo(s) ({extraido.get('total_paginas', 1)} pág.) y extraídos A1/B1/IR-2.",
            )
            st.success("Documentos cargados al 100% y estados/plantilla IR-2 actualizados automáticamente.")
            st.rerun()

    doc_data = st.session_state.get("datos_extraidos") or {}
    paginas_doc = doc_data.get("paginas") or []

    if paginas_doc:
        total_p = len(paginas_doc)
        st.markdown("---")
        st.markdown(f"#### 📖 Visor en Línea — `{doc_data.get('archivo_nombre', 'Documento')}` ({total_p} página(s))")

        col_nav1, col_nav2, col_nav3 = st.columns([1, 2, 1])
        pag_idx_actual = min(max(int(st.session_state.get("pagina_actual_doc", 1)), 1), total_p)

        with col_nav1:
            if st.button("⬅️ Página Anterior", disabled=(pag_idx_actual <= 1), use_container_width=True):
                st.session_state["pagina_actual_doc"] = pag_idx_actual - 1
                st.rerun()
        with col_nav2:
            pag_sel = st.selectbox(
                "Ir directamente a la página",
                options=list(range(1, total_p + 1)),
                index=pag_idx_actual - 1,
                format_func=lambda p: f"Página {p} de {total_p}",
            )
            if pag_sel != pag_idx_actual:
                st.session_state["pagina_actual_doc"] = pag_sel
                st.rerun()
        with col_nav3:
            if st.button("Página Siguiente ➡️", disabled=(pag_idx_actual >= total_p), use_container_width=True):
                st.session_state["pagina_actual_doc"] = pag_idx_actual + 1
                st.rerun()

        pagina_activa = paginas_doc[pag_idx_actual - 1]
        st.markdown(
            f"**Página {pagina_activa.get('pagina', pag_idx_actual)} de {total_p}** "
            f"· Archivo: `{pagina_activa.get('archivo', '')}` (pág. {pagina_activa.get('pagina_archivo', 1)})"
        )

        col_vis1, col_vis2 = st.columns([1, 1])
        with col_vis1:
            if pagina_activa.get("imagen_png"):
                st.image(
                    pagina_activa["imagen_png"],
                    caption=f"Vista visual — Página {pagina_activa.get('pagina', pag_idx_actual)}",
                    use_container_width=True,
                )
            else:
                st.info("Vista visual no disponible para este formato; revisa el texto extraído a la derecha.")
        with col_vis2:
            st.text_area(
                f"Contenido extraído de la Página {pagina_activa.get('pagina', pag_idx_actual)}",
                value=pagina_activa.get("texto", ""),
                height=420,
                key=f"visor_texto_pag_{pag_idx_actual}",
            )


with tab2:
    st.subheader("Paso 2 · Anexo A1 (Situación), Anexo B1 (Resultados), Flujo de Efectivo, Estado de Capital y Conciliación")
    st.caption("Regla activa: se excluyen cuentas con monto < 0.01 y todas las cifras se presentan redondeadas sin decimales.")

    col_act1, col_act2, col_act3 = st.columns([2, 1.5, 1.5])
    with col_act1:
        if st.button("🏛️ Extraer Anexo A1 y A2/B1 y Construir Estados", type="primary", use_container_width=True):
            df_esf_ext, df_er_ext = extraer_anexo_a1_y_b1_desde_documento(st.session_state.get("datos_extraidos") or {})
            df_fe_gen, df_ec_gen = generar_flujo_efectivo_y_estado_capital(
                df_esf=df_esf_ext,
                df_er=df_er_ext,
                id_fiscal=normalizar_id_fiscal(st.session_state.get("rnc_empresa", "")),
                periodo_actual=st.session_state.get("periodo_fiscal", "30 de septiembre de 2026"),
            )
            st.session_state["estado_situacion"] = df_esf_ext
            st.session_state["estado_resultados"] = df_er_ext
            st.session_state["flujo_efectivo"] = df_fe_gen
            st.session_state["estado_capital"] = df_ec_gen
            st.session_state["cambios_guardados_para_informe"] = False
            autoguardar_ahora("EXTRAER_A1_B1", "Anexo A1, Anexo B1, Flujo y Capital extraídos (>= 0.01, sin decimales).")
            st.rerun()

    with col_act2:
        if st.button("⚖️ Conciliar y Cuadrar con IR-2 / Anexos", use_container_width=True):
            df_esf_aj, df_er_aj = aplicar_ajuste_cuadre_automatico(
                df_esf=st.session_state.get("estado_situacion", _df_esf_vacio()),
                df_er=st.session_state.get("estado_resultados", _df_er_vacio()),
                datos_extraidos=st.session_state.get("datos_extraidos") or {},
            )
            df_fe_aj, df_ec_aj = generar_flujo_efectivo_y_estado_capital(
                df_esf=df_esf_aj,
                df_er=df_er_aj,
                id_fiscal=normalizar_id_fiscal(st.session_state.get("rnc_empresa", "")),
                periodo_actual=st.session_state.get("periodo_fiscal", "30 de septiembre de 2026"),
            )
            pl_aj = construir_plantilla_ir2_desde_documento_y_eeff(
                nombre_plantilla=st.session_state.get("plantilla_ir2_nombre", "Plantilla_IR2_Activa"),
                datos_extraidos=st.session_state.get("datos_extraidos") or {},
                df_esf=df_esf_aj,
                df_er=df_er_aj,
            )
            st.session_state["estado_situacion"] = df_esf_aj
            st.session_state["estado_resultados"] = df_er_aj
            st.session_state["flujo_efectivo"] = df_fe_aj
            st.session_state["estado_capital"] = df_ec_aj
            st.session_state["df_ir2_actual"] = pd.DataFrame(pl_aj["casillas_ir2"])
            autoguardar_ahora("CONCILIAR_CUADRAR_IR2", "Estados conciliados y cuadrados con IR-2 / Anexo A1 / Anexo B1.")
            st.success("Estados conciliados y cuadrados con el IR-2 y Anexos A1/B1.")
            st.rerun()

    with col_act3:
        if st.button("💾 Guardar Cambios Antes de Matrices e Informe", use_container_width=True):
            df_esf_n = normalizar_df_situacion(st.session_state.get("estado_situacion", _df_esf_vacio()))
            df_er_n = normalizar_df_resultados(st.session_state.get("estado_resultados", _df_er_vacio()))
            df_fe_n, df_ec_n = generar_flujo_efectivo_y_estado_capital(
                df_esf_n,
                df_er_n,
                normalizar_id_fiscal(st.session_state.get("rnc_empresa", "")),
                st.session_state.get("periodo_fiscal", "30 de septiembre de 2026"),
            )
            st.session_state["estado_situacion"] = df_esf_n
            st.session_state["estado_resultados"] = df_er_n
            st.session_state["flujo_efectivo"] = df_fe_n
            st.session_state["estado_capital"] = df_ec_n
            autoguardar_ahora("GUARDAR_PRE_INFORME", "Estados guardados y confirmados.")
            st.session_state["cambios_guardados_para_informe"] = True
            st.success("Estados guardados y sincronizados en la base de datos.")

    st.text_area(
        "Notas y observaciones de auditoría del período (editable)",
        key="notas_expediente",
        height=70,
        on_change=on_cambio_campo_o_tab,
    )

    st.markdown("### 1. Estado de Situación Financiera (Anexo A1 · Cuentas ≥ 0.01 · Sin Decimales)")
    df_esf_act = normalizar_df_situacion(st.session_state.get("estado_situacion", _df_esf_vacio()))

    if not df_esf_act.empty:
        c_del1, c_del2 = st.columns([3, 1])
        with c_del1:
            ops_esf = [
                f"#{i+1} [{r.get('Codigo','')}] {r.get('Cuenta','')} ({fmt_entero(r.get('Monto_Ajustado', 0))})"
                for i, r in df_esf_act.iterrows()
            ]
            sel_del_esf = st.selectbox("Borrar cuenta del Estado de Situación", options=ops_esf, key="sel_del_esf")
        with c_del2:
            st.write("")
            st.write("")
            if st.button("🗑️ Borrar Cuenta ESF", use_container_width=True):
                idx_d = ops_esf.index(sel_del_esf)
                st.session_state["estado_situacion"] = df_esf_act.drop(index=df_esf_act.index[idx_d]).reset_index(drop=True)
                st.session_state["cambios_guardados_para_informe"] = False
                autoguardar_ahora("BORRAR_CUENTA_ESF", f"Eliminada {sel_del_esf}")
                st.rerun()

    df_esf_edit = st.data_editor(df_esf_act, use_container_width=True, num_rows="dynamic", key="editor_esf_a1")
    df_esf_calc = normalizar_df_situacion(df_esf_edit)
    st.session_state["estado_situacion"] = df_esf_calc

    res_esf = calcular_resumen_situacion_y_conciliacion(df_esf_calc)
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total Activos", f"{res_esf['activos']:,}")
    m2.metric("Total Pasivos", f"{res_esf['pasivos']:,}")
    m3.metric("Total Patrimonio", f"{res_esf['patrimonio']:,}")
    m4.metric("Diferencia Cuadre ESF", f"{res_esf['diferencia']:,}")

    st.markdown("### 2. Estado de Resultados / Ganancias o Pérdidas (Anexo B1 · Cuentas ≥ 0.01 · Sin Decimales)")
    df_er_act = normalizar_df_resultados(st.session_state.get("estado_resultados", _df_er_vacio()))
    df_er_edit = st.data_editor(df_er_act, use_container_width=True, num_rows="dynamic", key="editor_er_b1")
    df_er_calc = normalizar_df_resultados(df_er_edit)
    st.session_state["estado_resultados"] = df_er_calc

    res_er = calcular_resumen_resultados(df_er_calc)
    r1, r2, r3, r4 = st.columns(4)
    r1.metric("Total Ingresos", f"{res_er['ingresos']:,}")
    r2.metric("Total Costos", f"{res_er['costos']:,}")
    r3.metric("Total Gastos", f"{res_er['gastos']:,}")
    r4.metric("Resultado Neto", f"{res_er['resultado_neto']:,}")

    st.markdown("### 3. Estado de Flujo de Efectivo (Separado · Datos Reales en BD · Sin Decimales)")
    df_fe_act = filtrar_y_redondear_sin_decimales(st.session_state.get("flujo_efectivo", _df_flujo_vacio()), ["Monto"])
    if df_fe_act.empty:
        df_fe_act, df_ec_tmp = generar_flujo_efectivo_y_estado_capital(
            df_esf_calc,
            df_er_calc,
            normalizar_id_fiscal(st.session_state.get("rnc_empresa", "")),
            st.session_state.get("periodo_fiscal", "30 de septiembre de 2026"),
        )
        st.session_state["flujo_efectivo"] = df_fe_act
        st.session_state["estado_capital"] = df_ec_tmp
    st.dataframe(df_fe_act, use_container_width=True, hide_index=True)

    st.markdown("### 4. Estado de Capital / Patrimonio (Separado · Datos Reales en BD · Sin Decimales)")
    df_ec_act = filtrar_y_redondear_sin_decimales(
        st.session_state.get("estado_capital", _df_capital_vacio()),
        ["Saldo_En_Situacion"],
    )
    st.dataframe(df_ec_act, use_container_width=True, hide_index=True)

    st.markdown("### 5. Conciliación y Cuadre Integral (Sistema vs. Anexo A1, Anexo B1 e IR-2)")
    conc_res = conciliar_y_ajustar_estados_con_ir2(
        df_esf_calc,
        df_er_calc,
        df_fe_act,
        df_ec_act,
        st.session_state.get("datos_extraidos") or {},
        st.session_state.get("df_ir2_actual"),
    )
    st.dataframe(pd.DataFrame(conc_res["filas"]), use_container_width=True, hide_index=True)


with tab3:
    st.subheader("Paso 3 · Modo Período Actual vs. Comparativo Multi-Año y Banco Histórico")
    rnc_banco = normalizar_id_fiscal(st.session_state.get("rnc_empresa", ""))
    razon_banco = st.session_state.get("razon_social_empresa", "") or "Entidad sin razón social"
    periodo_act = st.session_state.get("periodo_fiscal", "30 de septiembre de 2026")

    if len(rnc_banco) not in (9, 11):
        st.info("Selecciona o valida un RNC (9 dígitos) o Cédula/RNC (11 dígitos) en la barra lateral.")
    else:
        modo_sel = st.radio(
            "Decisión de presentación de Estados Financieros",
            options=["Solo Período Actual", "Comparativo Multi-Período (Varios Años/Períodos)"],
            index=1 if st.session_state.get("modo_comparativo_eeff", False) else 0,
            horizontal=True,
        )
        st.session_state["modo_comparativo_eeff"] = (modo_sel == "Comparativo Multi-Período (Varios Años/Períodos)")

        periodos_disp = [p["periodo_fiscal"] for p in listar_periodos_entidad(rnc_banco)]
        if periodo_act and periodo_act not in periodos_disp:
            periodos_disp = [periodo_act] + periodos_disp

        if st.session_state["modo_comparativo_eeff"]:
            per_comp_sel = st.multiselect(
                "Selecciona los años / períodos a comparar (de más reciente a anterior)",
                options=periodos_disp,
                default=periodos_disp[:2] if len(periodos_disp) >= 2 else periodos_disp,
            )
            if per_comp_sel:
                df_comp_esf = construir_estado_comparativo_multi_periodo(rnc_banco, per_comp_sel, "SITUACION")
                df_comp_er = construir_estado_comparativo_multi_periodo(rnc_banco, per_comp_sel, "RESULTADOS")
                st.markdown("#### 📊 Estado de Situación Comparativo (Sin Decimales)")
                st.dataframe(df_comp_esf, use_container_width=True, hide_index=True)
                st.markdown("#### 📈 Estado de Resultados Comparativo (Sin Decimales)")
                st.dataframe(df_comp_er, use_container_width=True, hide_index=True)
            else:
                st.info("Selecciona al menos un período para armar el comparativo.")
        else:
            st.markdown(f"#### 📄 Estados del Período Actual (`{periodo_act}`) — Limpio sin Decimales")
            st.markdown("**Anexo A1 — Estado de Situación**")
            st.dataframe(normalizar_df_situacion(st.session_state.get("estado_situacion", _df_esf_vacio())), use_container_width=True, hide_index=True)
            st.markdown("**Anexo B1 — Estado de Resultados**")
            st.dataframe(normalizar_df_resultados(st.session_state.get("estado_resultados", _df_er_vacio())), use_container_width=True, hide_index=True)

        st.markdown("---")
        st.markdown(f"#### 🏦 Banco Histórico Acumulado — `{razon_banco}` (`{rnc_banco}`)")
        col_n1, col_n2 = st.columns([3, 1])
        with col_n1:
            nuevo_per = st.text_input(
                "Acumular o crear nuevo período/año en el banco (ej. 31 de diciembre de 2025, 2026)",
                key="input_nuevo_periodo_banco",
                on_change=on_cambio_campo_o_tab,
            )
        with col_n2:
            st.write("")
            st.write("")
            if st.button("➕ Acumular Período", use_container_width=True):
                per_limpio = (nuevo_per or "").strip()
                if per_limpio:
                    autoguardar_ahora("GUARDAR_PREVIO", f"Guardado antes de acumular {per_limpio}")
                    cargar_entidad_y_periodo(rnc_banco, per_limpio, programar_widgets=True)
                    autoguardar_ahora("ACUMULAR_PERIODO", f"Período '{per_limpio}' agregado al banco.")
                    st.rerun()

        banco_filas = obtener_banco_acumulado_entidad(rnc_banco)
        if banco_filas:
            st.dataframe(pd.DataFrame(banco_filas), use_container_width=True, hide_index=True)

            lista_per_banco = [f["Periodo"] for f in banco_filas]
            per_gestion = st.selectbox(
                "Seleccionar período del banco para editar, clonar o borrar",
                options=lista_per_banco,
                key="sel_periodo_gestion_banco",
                on_change=on_cambio_campo_o_tab,
            )

            col_b1, col_b2, col_b3, col_b4 = st.columns([1.2, 1.3, 1.0, 1.5])
            with col_b1:
                if st.button("✏️ Cargar y Editar", use_container_width=True):
                    autoguardar_ahora("GUARDAR_PREVIO", f"Guardado antes de editar {per_gestion}")
                    cargar_entidad_y_periodo(rnc_banco, per_gestion, programar_widgets=True)
                    st.rerun()
            with col_b2:
                if st.button("🧬 Clonar a Período Actual", use_container_width=True):
                    exp_base = cargar_expediente_periodo(rnc_banco, per_gestion)
                    if exp_base:
                        datos_base = exp_base.get("datos", {})
                        st.session_state["datos_extraidos"] = sanear_json(datos_base.get("datos_extraidos", {}))
                        st.session_state["estado_situacion"] = normalizar_df_situacion(pd.DataFrame(datos_base.get("estado_situacion", []))) if datos_base.get("estado_situacion") else _df_esf_vacio()
                        st.session_state["estado_resultados"] = normalizar_df_resultados(pd.DataFrame(datos_base.get("estado_resultados", []))) if datos_base.get("estado_resultados") else _df_er_vacio()
                        st.session_state["flujo_efectivo"] = filtrar_y_redondear_sin_decimales(pd.DataFrame(datos_base.get("flujo_efectivo", [])), ["Monto"]) if datos_base.get("flujo_efectivo") else _df_flujo_vacio()
                        st.session_state["estado_capital"] = filtrar_y_redondear_sin_decimales(pd.DataFrame(datos_base.get("estado_capital", [])), ["Saldo_En_Situacion"]) if datos_base.get("estado_capital") else _df_capital_vacio()
                        _programar_parche_widget("notas_expediente", datos_base.get("notas_expediente", ""))
                        autoguardar_ahora("CLONAR_PERIODO", f"Clonado desde '{per_gestion}' hacia '{periodo_act}'.")
                        st.rerun()
            with col_b3:
                confirmar_borrado = st.checkbox("Confirmar", key="chk_confirmar_borrado_periodo")
            with col_b4:
                if st.button("🗑️ Borrar Período", type="secondary", disabled=not confirmar_borrado, use_container_width=True):
                    if eliminar_periodo_expediente(rnc_banco, per_gestion):
                        _programar_parche_widget("chk_confirmar_borrado_periodo", False)
                        restantes = listar_periodos_entidad(rnc_banco)
                        if restantes:
                            cargar_entidad_y_periodo(rnc_banco, restantes[0]["periodo_fiscal"], programar_widgets=True)
                        else:
                            st.session_state["estado_situacion"] = _df_esf_vacio()
                            st.session_state["estado_resultados"] = _df_er_vacio()
                            st.session_state["flujo_efectivo"] = _df_flujo_vacio()
                            st.session_state["estado_capital"] = _df_capital_vacio()
                        st.rerun()


with tab4:
    st.subheader("Creación del IR-2 · Plantillas Editables Online y Llenado Automático con IA")
    st.caption("Convierte los documentos cargados en Paso 1 y los Estados Financieros en plantillas editables conciliadas con el IR-2.")

    col_ir1, col_ir2, col_ir3 = st.columns([2, 1.5, 1.5])
    with col_ir1:
        nombre_pl = st.text_input(
            "Nombre de la Plantilla IR-2",
            value=st.session_state.get("plantilla_ir2_nombre", "Plantilla_IR2_Activa"),
            key="input_nombre_plantilla_ir2",
        )
    with col_ir2:
        modelo_base_ir2 = st.selectbox(
            "Modelo base de requisitos",
            options=list(PLANTILLAS_IR2_PREDEFINIDAS.keys()),
            key="sel_modelo_base_ir2",
        )
    with col_ir3:
        st.write("")
        st.write("")
        if st.button("🤖 Generar y Llenar IR-2 con IA", type="primary", use_container_width=True):
            pl_creada = construir_plantilla_ir2_desde_documento_y_eeff(
                nombre_plantilla=nombre_pl,
                datos_extraidos=st.session_state.get("datos_extraidos") or {},
                df_esf=st.session_state.get("estado_situacion", _df_esf_vacio()),
                df_er=st.session_state.get("estado_resultados", _df_er_vacio()),
            )
            df_ir2_nuevo = filtrar_y_redondear_sin_decimales(pd.DataFrame(pl_creada["casillas_ir2"]), ["Valor"])
            st.session_state["df_ir2_actual"] = df_ir2_nuevo
            st.session_state["plantilla_ir2_nombre"] = nombre_pl
            guardar_plantilla_ir2_bd(
                nombre_plantilla=nombre_pl,
                descripcion=f"Basada en {modelo_base_ir2} y documentos cargados en Paso 1.",
                origen_archivo=st.session_state.get("archivo_origen_actual", ""),
                estructura=pl_creada,
            )
            autoguardar_ahora("CREAR_IR2_IA", f"Plantilla '{nombre_pl}' generada y llenada automáticamente.")
            st.success(f"Plantilla '{nombre_pl}' creada y llenada automáticamente desde los estados financieros y documentos del Paso 1.")
            st.rerun()

    plantillas_guardadas = listar_plantillas_ir2_bd()
    if plantillas_guardadas:
        cols_pl = st.columns([3, 1])
        with cols_pl[0]:
            elegida_pl = st.selectbox(
                "Plantillas IR-2 guardadas en el sistema",
                options=[p["nombre_plantilla"] for p in plantillas_guardadas],
                key="sel_plantilla_ir2_bd",
            )
        with cols_pl[1]:
            st.write("")
            st.write("")
            if st.button("📂 Cargar Plantilla", use_container_width=True):
                rec = cargar_plantilla_ir2_bd(elegida_pl)
                if rec and isinstance(rec.get("estructura"), dict):
                    cas = rec["estructura"].get("casillas_ir2", [])
                    if cas:
                        st.session_state["df_ir2_actual"] = filtrar_y_redondear_sin_decimales(pd.DataFrame(cas), ["Valor"])
                        st.session_state["plantilla_ir2_nombre"] = elegida_pl
                        st.rerun()

    df_ir2_act = st.session_state.get("df_ir2_actual")
    if not isinstance(df_ir2_act, pd.DataFrame) or df_ir2_act.empty:
        pl_init = construir_plantilla_ir2_desde_documento_y_eeff(
            nombre_plantilla=nombre_pl,
            datos_extraidos=st.session_state.get("datos_extraidos") or {},
            df_esf=st.session_state.get("estado_situacion", _df_esf_vacio()),
            df_er=st.session_state.get("estado_resultados", _df_er_vacio()),
        )
        df_ir2_act = filtrar_y_redondear_sin_decimales(pd.DataFrame(pl_init["casillas_ir2"]), ["Valor"])
        st.session_state["df_ir2_actual"] = df_ir2_act

    st.markdown("#### ✏️ Interfaz Dinámica Editable — Requisitos y Casillas del IR-2")
    df_ir2_edit = st.data_editor(df_ir2_act, use_container_width=True, num_rows="dynamic", key="editor_ir2_dinamico")
    df_ir2_limpio = filtrar_y_redondear_sin_decimales(df_ir2_edit, ["Valor"])
    st.session_state["df_ir2_actual"] = df_ir2_limpio

    if st.button("💾 Guardar Plantilla IR-2 Editable"):
        guardar_plantilla_ir2_bd(
            nombre_plantilla=nombre_pl,
            descripcion="Plantilla editada manualmente en interfaz dinámica.",
            origen_archivo=st.session_state.get("archivo_origen_actual", ""),
            estructura={
                "nombre_plantilla": nombre_pl,
                "casillas_ir2": _df_a_records(df_ir2_limpio),
            },
        )
        autoguardar_ahora("GUARDAR_PLANTILLA_IR2", f"Guardada plantilla '{nombre_pl}'.")
        st.success(f"Plantilla '{nombre_pl}' guardada en la base de datos.")


with tab5:
    st.subheader("Módulo de Reportería · Modelos Oficiales ICPARD / NIA · Conciliación, Impresión y Exportación")
    rnc_rep = normalizar_id_fiscal(st.session_state.get("rnc_empresa", ""))
    razon_rep = st.session_state.get("razon_social_empresa", "") or "Entidad Auditada"
    per_rep = st.session_state.get("periodo_fiscal", "30 de septiembre de 2026")

    tipo_inf_sel = st.selectbox(
        "Seleccionar modelo oficial de informe de auditoría (ICPARD / NIA)",
        options=MODELOS_INFORME_ICPARD,
        index=MODELOS_INFORME_ICPARD.index(st.session_state["tipo_informe_icpard"])
        if st.session_state.get("tipo_informe_icpard") in MODELOS_INFORME_ICPARD
        else 0,
        key="sel_modelo_informe_icpard",
        on_change=on_cambio_campo_o_tab,
    )
    st.session_state["tipo_informe_icpard"] = tipo_inf_sel

    with st.expander("⚙️ Parámetros normativos del modelo seleccionado (Marco / NIA 701 / NIA 720)", expanded=False):
        if "Cumplimiento" in tipo_inf_sel:
            st.text_input("Marco de cumplimiento / Legislación RD", key="marco_cumplimiento_rd", on_change=on_cambio_campo_o_tab)
        elif "Privadas No Cotizadas" in tipo_inf_sel:
            st.text_input("Marco de imagen fiel (NIIF / NIIF para PYMES)", key="marco_imagen_fiel", on_change=on_cambio_campo_o_tab)
        else:
            st.text_area("Asuntos Clave de la Auditoría (NIA 701)", key="asuntos_clave_texto", height=85, on_change=on_cambio_campo_o_tab)
            st.selectbox(
                "Otra Información — NIA 720 / Resolución ICPARD 23-02-2017",
                options=[
                    "Recibida previo a la emisión del informe",
                    "Recibida parcialmente previo a la emisión del informe",
                    "No recibida previo a la emisión del informe",
                    "No aplica / No existe Otra Información",
                ],
                key="modalidad_otra_info",
                on_change=on_cambio_campo_o_tab,
            )
            st.text_input("Descripción de Otra Información", key="detalle_otra_info", on_change=on_cambio_campo_o_tab)

    texto_informe_base = construir_informe_auditoria_icpard(
        tipo_modelo=tipo_inf_sel,
        razon_social=razon_rep,
        rnc=rnc_rep,
        periodo=per_rep,
        cpa_nombre=st.session_state.get("cpa_nombre", ""),
        cpa_exequatur=st.session_state.get("cpa_exequatur", ""),
        cpa_icpard=st.session_state.get("cpa_icpard", ""),
        notas=st.session_state.get("notas_expediente", ""),
        firma_auditoria=st.session_state.get("firma_auditoria", ""),
        direccion_auditoria=st.session_state.get("direccion_auditoria", ""),
        marco_cumplimiento_rd=st.session_state.get("marco_cumplimiento_rd", ""),
        marco_imagen_fiel=st.session_state.get("marco_imagen_fiel", ""),
        modalidad_otra_info=st.session_state.get("modalidad_otra_info", ""),
        detalle_otra_info=st.session_state.get("detalle_otra_info", ""),
        asuntos_clave_texto=st.session_state.get("asuntos_clave_texto", ""),
    )

    informe_editado = st.text_area(
        "Transcribir / Editar Informe de Auditoría y Notas en Línea",
        value=texto_informe_base,
        height=280,
        key="editor_informe_auditoria_online",
    )

    st.markdown("#### 🖨️ Vista Previa en Pantalla e Impresión Directa")
    col_pr1, col_pr2 = st.columns([3, 1])
    with col_pr2:
        if st.button("🖨️ Imprimir / Seleccionar Impresora", type="primary", use_container_width=True):
            st.components.v1.html("<script>window.print();</script>", height=0)

    esf_rep = normalizar_df_situacion(st.session_state.get("estado_situacion", _df_esf_vacio()))
    er_rep = normalizar_df_resultados(st.session_state.get("estado_resultados", _df_er_vacio()))
    fe_rep = filtrar_y_redondear_sin_decimales(st.session_state.get("flujo_efectivo", _df_flujo_vacio()), ["Monto"])
    ec_rep = filtrar_y_redondear_sin_decimales(st.session_state.get("estado_capital", _df_capital_vacio()), ["Saldo_En_Situacion"])
    ir2_rep = st.session_state.get("df_ir2_actual")
    conc_rep = conciliar_y_ajustar_estados_con_ir2(
        esf_rep,
        er_rep,
        fe_rep,
        ec_rep,
        st.session_state.get("datos_extraidos") or {},
        ir2_rep if isinstance(ir2_rep, pd.DataFrame) else None,
    )
    df_conc_rep = pd.DataFrame(conc_rep["filas"])

    if not conc_rep["todo_cuadrado"]:
        st.warning("⚠️ Se detectó diferencia en alguno de los controles de conciliación; pulsa 'Conciliar y Cuadrar con IR-2 / Anexos' en la pestaña 2 antes de emitir.")

    with st.container():
        st.markdown('<div class="report-sheet">', unsafe_allow_html=True)
        st.markdown(f"### {razon_rep} — RNC/Cédula: `{rnc_rep or '—'}` · Período: `{per_rep}`")
        st.text(informe_editado)
        st.markdown("**Verificación de Cuadre y Conciliación (Sin Decimales)**")
        st.dataframe(df_conc_rep, use_container_width=True, hide_index=True)
        st.markdown("**Anexo A1 — Estado de Situación Financiera (Sin Decimales)**")
        st.dataframe(esf_rep, use_container_width=True, hide_index=True)
        st.markdown("**Anexo B1 — Estado de Resultados (Sin Decimales)**")
        st.dataframe(er_rep, use_container_width=True, hide_index=True)
        st.markdown("**Estado de Flujo de Efectivo (Sin Decimales)**")
        st.dataframe(fe_rep, use_container_width=True, hide_index=True)
        st.markdown("**Estado de Capital / Patrimonio (Sin Decimales)**")
        st.dataframe(ec_rep, use_container_width=True, hide_index=True)
        st.markdown("</div>", unsafe_allow_html=True)

    st.markdown("#### 📤 Exportar Reporte y Matrices")
    c_ex1, c_ex2, c_ex3 = st.columns(3)
    with c_ex1:
        docx_bytes = generar_docx_bytes(
            titulo=f"Estados Financieros e Informe de Auditoría - {razon_rep}",
            informe_texto=informe_editado,
            df_esf=esf_rep,
            df_er=er_rep,
            df_flujo=fe_rep,
            df_capital=ec_rep,
            df_conciliacion=df_conc_rep,
            df_ir2=ir2_rep if isinstance(ir2_rep, pd.DataFrame) else None,
        )
        st.download_button(
            label="📘 Descargar en Word (.docx)",
            data=docx_bytes,
            file_name=f"reporte_eeff_{rnc_rep or 'entidad'}.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            use_container_width=True,
        )
    with c_ex2:
        xlsx_bytes = generar_excel_completo(
            id_fiscal=rnc_rep,
            razon_social=razon_rep,
            periodo_actual=per_rep,
            modo_comparativo=bool(st.session_state.get("modo_comparativo_eeff", False)),
            df_esf=esf_rep,
            df_er=er_rep,
            df_flujo=fe_rep,
            df_capital=ec_rep,
            df_conciliacion=df_conc_rep,
            df_ir2=ir2_rep if isinstance(ir2_rep, pd.DataFrame) else None,
        )
        st.download_button(
            label="📊 Descargar en Excel (.xlsx)",
            data=xlsx_bytes,
            file_name=f"matrices_eeff_{rnc_rep or 'entidad'}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
    with c_ex3:
        txt_reporte = (
            f"{informe_editado}\n\n"
            f"=== CONCILIACION Y CUADRE ===\n{df_conc_rep.to_string(index=False)}\n\n"
            f"=== ESTADO DE SITUACION (ANEXO A1) ===\n{esf_rep.to_string(index=False)}\n\n"
            f"=== ESTADO DE RESULTADOS (ANEXO B1) ===\n{er_rep.to_string(index=False)}\n\n"
            f"=== FLUJO DE EFECTIVO ===\n{fe_rep.to_string(index=False)}\n\n"
            f"=== ESTADO DE CAPITAL ===\n{ec_rep.to_string(index=False)}\n"
        )
        st.download_button(
            label="📄 Descargar en TXT (.txt)",
            data=txt_reporte.encode("utf-8"),
            file_name=f"reporte_eeff_{rnc_rep or 'entidad'}.txt",
            mime="text/plain",
            use_container_width=True,
        )


with tab6:
    st.subheader("Mantenimiento Autónomo con IA · Crear Prompt, Probar y Actualizar Archivos Online")
    st.caption("Actualiza el sistema desde la propia interfaz sin depender de herramientas externas, con respaldo automático previo.")

    codigo_archivo_actual = Path(__file__).read_text(encoding="utf-8") if Path(__file__).exists() else ""

    prompt_ia_in = st.text_area(
        "Describe la mejora, función o corrección que deseas crear o aplicar al sistema",
        value=st.session_state.get("ia_prompt_borrador", ""),
        height=95,
        key="input_prompt_mantenimiento_ia",
    )
    usar_api_ext = st.checkbox(
        "Usar Gemini API si hay clave configurada (si no, ejecuta motor autónomo local integrado)",
        value=True,
        key="chk_usar_gemini_api",
    )

    if st.button("🧠 Generar Prompt y Diagnóstico con IA", type="primary"):
        st.session_state["ia_prompt_borrador"] = prompt_ia_in
        res_ia = ejecutar_ia_mantenimiento(prompt_ia_in, codigo_archivo_actual, usar_gemini_api=usar_api_ext)
        st.session_state["ia_respuesta_ultima"] = f"[{res_ia['motor']}]\n\n{res_ia['respuesta']}"
        autoguardar_ahora("IA_MANTENIMIENTO_PROMPT", f"Prompt procesado: {prompt_ia_in[:80]}")

    if st.session_state.get("ia_respuesta_ultima"):
        st.text_area(
            "Resultado de la IA y Prompt Enriquecido",
            value=st.session_state["ia_respuesta_ultima"],
            height=190,
        )

    st.markdown("#### 🧪 Probar y Aplicar Cambios Directamente en los Archivos del Sistema")
    archivos_proyecto = sorted(
        [str(p) for p in BASE_DIR.glob("*.py")] + [str(p) for p in BASE_DIR.glob("*.toml")]
    )
    archivo_objetivo_str = st.selectbox(
        "Seleccionar archivo del proyecto para inspeccionar / probar / actualizar",
        options=archivos_proyecto if archivos_proyecto else [str(Path(__file__))],
        key="sel_archivo_mantenimiento_sistema",
    )

    contenido_objetivo = Path(archivo_objetivo_str).read_text(encoding="utf-8") if Path(archivo_objetivo_str).exists() else ""
    codigo_prueba_edit = st.text_area(
        "Editor de prueba en línea (puedes pegar o editar código o configuración antes de aplicar)",
        value=st.session_state.get("ia_codigo_prueba") or contenido_objetivo,
        height=260,
        key="editor_codigo_prueba_sistema",
    )
    st.session_state["ia_codigo_prueba"] = codigo_prueba_edit

    col_m1, col_m2 = st.columns(2)
    with col_m1:
        if st.button("🔍 Probar Sintaxis / Validar en Línea", use_container_width=True):
            if archivo_objetivo_str.endswith(".py"):
                ok_s, msg_s = validar_sintaxis_python(codigo_prueba_edit)
                if ok_s:
                    st.success(msg_s)
                else:
                    st.error(msg_s)
            else:
                st.success("Archivo de configuración listo para revisión y guardado.")

    with col_m2:
        if st.button("🚀 Aplicar Actualización al Sistema (Con Respaldo)", use_container_width=True):
            if archivo_objetivo_str.endswith(".py"):
                ok_s, msg_s = validar_sintaxis_python(codigo_prueba_edit)
                if not ok_s:
                    st.error(f"No se aplicó por error de sintaxis: {msg_s}")
                    st.stop()

            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            ts_bk = datetime.now().strftime("%Y%m%d_%H%M%S")
            nombre_bk = f"{Path(archivo_objetivo_str).name}.{ts_bk}.bak"
            if Path(archivo_objetivo_str).exists():
                shutil.copy2(archivo_objetivo_str, BACKUP_DIR / nombre_bk)

            Path(archivo_objetivo_str).write_text(codigo_prueba_edit, encoding="utf-8")
            autoguardar_ahora(
                "APLICAR_ACTUALIZACION_SISTEMA",
                f"Actualizado '{archivo_objetivo_str}' (respaldo: {nombre_bk}).",
            )
            st.success(f"Archivo '{archivo_objetivo_str}' actualizado. Respaldo guardado en '{BACKUP_DIR / nombre_bk}'.")
            st.rerun()

    st.markdown("---")
    st.markdown("#### 📋 Clientes en Base de Datos y Bitácora Cronológica")
    filtro_cli = st.text_input(
        "Buscar cliente en base de datos por RNC, Cédula o Razón Social",
        key="input_filtro_clientes_bd",
        on_change=on_cambio_campo_o_tab,
    )
    lista_cli = listar_entidades(filtro_cli)
    if lista_cli:
        st.dataframe(
            [
                {
                    "RNC / Cédula": c["id_fiscal"],
                    "Tipo": c["tipo_persona"],
                    "Razón Social": c["razon_social"] or "—",
                    "Estado DGII": c["estado_dgii"] or "—",
                    "Períodos Acumulados": c["total_periodos"],
                    "Último Período": c["ultimo_periodo"] or "—",
                    "Actualizado": c["actualizado_en"],
                }
                for c in lista_cli
            ],
            use_container_width=True,
            hide_index=True,
        )

    rnc_bit = normalizar_id_fiscal(st.session_state.get("rnc_empresa", ""))
    if len(rnc_bit) in (9, 11):
        eventos = obtener_bitacora(rnc_bit, st.session_state.get("periodo_fiscal", ""), limite=40)
        if eventos:
            st.dataframe(
                [
                    {
                        "Fecha / Hora": ev["registrado_en"],
                        "Período": ev["periodo_fiscal"],
                        "Acción": ev["accion"],
                        "Detalle": ev["detalle"],
                    }
                    for ev in eventos
                ],
                use_container_width=True,
                hide_index=True,
            )


# ==============================================================================
# 13. AUTOGUARDADO AL FINAL DE CADA CICLO DE RENDERIZADO
# ==============================================================================
autoguardar_ahora()
