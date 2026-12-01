import hashlib
import importlib
import io
import json
import math
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import requests
import streamlit as st

# ==============================================================================
# 1. CONFIGURACIÓN GENERAL Y ESTILO DE ALTA LEGIBILIDAD
# ==============================================================================
st.set_page_config(
    page_title="Sistema Integral de Auditoría y EEFF Auditados (IR-2 / NIIF / NIA - RD)",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

DGII_ZIP_URL = "https://dgii.gov.do/app/WebApps/Consultas/RNC/DGII_RNC.zip"
DB_PATH = Path("data/auditoria_expedientes.db")
ESTADOS_EXPEDIENTE = ["BORRADOR", "EN_PROCESO", "EN_REVISION", "AUDITADO", "CERRADO"]

st.markdown(
    """
    <style>
        .stApp {
            background-color: #f8f9fa;
            color: #111827;
        }
        section[data-testid="stSidebar"] {
            background-color: #ffffff;
            border-right: 1px solid #e5e7eb;
        }
        h1, h2, h3, h4, label, p, span, div {
            color: #111827;
        }
        .stTextInput input, .stTextArea textarea, .stSelectbox div[data-baseweb="select"] > div {
            background-color: #ffffff !important;
            color: #111827 !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


# ==============================================================================
# 2. SANEAMIENTO, NORMALIZACIÓN FISCAL Y HUELLA SHA-256
# ==============================================================================
def normalizar_id_fiscal(valor: Any) -> str:
    """Devuelve solo dígitos (9 para RNC jurídico, 11 para Cédula o RNC persona física)."""
    return "".join(ch for ch in str(valor or "") if ch.isdigit())


def detectar_tipo_persona(id_fiscal: str) -> str:
    digitos = normalizar_id_fiscal(id_fiscal)
    if len(digitos) == 11:
        return "FISICA"
    if len(digitos) == 9:
        return "JURIDICA"
    return "OTRO"


def sanear_json(obj: Any) -> Any:
    """Convierte NaN, Inf, sets, tuplas y tipos complejos en estructuras JSON-seguras."""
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
    """Huella SHA-256 canónica para detectar cambios reales y evitar escrituras redundantes."""
    saneado = sanear_json(payload)
    canonico = json.dumps(saneado, ensure_ascii=False, sort_keys=True, allow_nan=False)
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


# ==============================================================================
# 3. PADRÓN OFICIAL DGII (CACHÉ CADA 20 MINUTOS + BÚSQUEDA BIDIRECCIONAL)
# ==============================================================================
@st.cache_data(ttl=1200, show_spinner="Sincronizando padrón oficial DGII (actualización cada 20 min)...")
def cargar_padron_dgii() -> pd.DataFrame:
    """
    Descarga y parsea la lista oficial de contribuyentes de la DGII.
    Se actualiza automáticamente cada 20 minutos (1200 segundos).
    """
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
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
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
        cuadre = datos.get("cuadre_contable", []) or []
        tot_decl = sum(float(x.get("Saldo_Declarado") or 0.0) for x in cuadre)
        tot_ajus = sum(float(x.get("Ajuste_Auditoria") or 0.0) for x in cuadre)
        tot_audit = sum(float(x.get("Saldo_Auditado") or 0.0) for x in cuadre)

        banco.append(
            {
                "Periodo": p["periodo_fiscal"],
                "Estado": p["estado_expediente"],
                "Archivo_Origen": p["archivo_origen"] or "—",
                "Total_Declarado": round(tot_decl, 2),
                "Total_Ajustes": round(tot_ajus, 2),
                "Total_Auditado": round(tot_audit, 2),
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
    periodo = (periodo_fiscal or "").strip() or "31 de diciembre de 2025"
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


def obtener_bitacora(id_fiscal: str, periodo_fiscal: str = "", limite: int = 35) -> list[dict[str, Any]]:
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


# ==============================================================================
# 5. PROCESADOR UNIVERSAL DE DOCUMENTOS IR-2 / ANEXOS
# ==============================================================================
def _df_cuadre_inicial() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"Codigo": "100", "Cuenta": "Efectivo y Equivalentes", "Saldo_Declarado": 0.0, "Ajuste_Auditoria": 0.0, "Saldo_Auditado": 0.0},
            {"Codigo": "120", "Cuenta": "Cuentas por Cobrar Comerciales", "Saldo_Declarado": 0.0, "Ajuste_Auditoria": 0.0, "Saldo_Auditado": 0.0},
            {"Codigo": "200", "Cuenta": "Cuentas por Pagar y Proveedores", "Saldo_Declarado": 0.0, "Ajuste_Auditoria": 0.0, "Saldo_Auditado": 0.0},
            {"Codigo": "400", "Cuenta": "Ingresos Operacionales Declarados", "Saldo_Declarado": 0.0, "Ajuste_Auditoria": 0.0, "Saldo_Auditado": 0.0},
            {"Codigo": "500", "Cuenta": "Costos y Gastos Operativos", "Saldo_Declarado": 0.0, "Ajuste_Auditoria": 0.0, "Saldo_Auditado": 0.0},
        ]
    )


def extraer_datos_archivo(archivo_subido: Any) -> dict[str, Any]:
    nombre = getattr(archivo_subido, "name", "documento_ir2")
    contenido_bytes = archivo_subido.getvalue()
    extension = Path(nombre).suffix.lower()
    sha256_doc = hashlib.sha256(contenido_bytes).hexdigest()

    for mod_name in ("extractor_ir2", "parser_ir2", "procesador_documentos"):
        try:
            mod = importlib.import_module(mod_name)
            for fn_name in ("procesar_archivo", "extraer_datos_ir2", "procesar_documento"):
                if hasattr(mod, fn_name):
                    res = getattr(mod, fn_name)(archivo_subido)
                    if isinstance(res, dict):
                        res.setdefault("archivo_nombre", nombre)
                        res.setdefault("sha256_archivo", sha256_doc)
                        return sanear_json(res)
        except Exception:
            pass

    registros_tabla: list[dict[str, Any]] = []
    resumen_texto = ""

    if extension in (".csv", ".txt"):
        try:
            texto = contenido_bytes.decode("utf-8", errors="replace")
            if extension == ".csv":
                df_tmp = pd.read_csv(io.StringIO(texto))
                registros_tabla = sanear_json(df_tmp.head(200).to_dict(orient="records"))
            resumen_texto = texto[:2000]
        except Exception as exc:
            resumen_texto = f"Lectura parcial ({exc})"
    elif extension in (".xlsx", ".xls"):
        try:
            df_tmp = pd.read_excel(io.BytesIO(contenido_bytes))
            registros_tabla = sanear_json(df_tmp.head(200).to_dict(orient="records"))
            resumen_texto = f"Hoja cargada con {len(df_tmp)} filas y {len(df_tmp.columns)} columnas."
        except Exception as exc:
            resumen_texto = f"Error leyendo Excel: {exc}"
    else:
        resumen_texto = (
            f"Documento '{nombre}' ({len(contenido_bytes):,} bytes) registrado y vinculado "
            "al expediente del período fiscal."
        )

    return sanear_json(
        {
            "archivo_nombre": nombre,
            "extension": extension,
            "tamano_bytes": len(contenido_bytes),
            "sha256_archivo": sha256_doc,
            "procesado_en": datetime.now().isoformat(timespec="seconds"),
            "resumen": resumen_texto,
            "filas_extraidas": registros_tabla,
        }
    )


def generar_excel_banco_entidad(id_fiscal: str, razon_social: str) -> bytes:
    limpio = normalizar_id_fiscal(id_fiscal)
    banco = obtener_banco_acumulado_entidad(limpio)
    periodos = listar_periodos_entidad(limpio)

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df_banco = (
            pd.DataFrame(banco)
            if banco
            else pd.DataFrame(
                columns=["Periodo", "Estado", "Total_Declarado", "Total_Ajustes", "Total_Auditado"]
            )
        )
        df_banco.to_excel(writer, sheet_name="Banco_Periodos", index=False)

        filas_detalle = []
        for p in periodos:
            exp = cargar_expediente_periodo(limpio, p["periodo_fiscal"]) or {}
            cuadre = (exp.get("datos", {}) or {}).get("cuadre_contable", []) or []
            for fila in cuadre:
                filas_detalle.append(
                    {
                        "RNC_Cedula": limpio,
                        "Razon_Social": razon_social,
                        "Periodo": p["periodo_fiscal"],
                        "Codigo": fila.get("Codigo", ""),
                        "Cuenta": fila.get("Cuenta", ""),
                        "Saldo_Declarado": fila.get("Saldo_Declarado", 0.0),
                        "Ajuste_Auditoria": fila.get("Ajuste_Auditoria", 0.0),
                        "Saldo_Auditado": fila.get("Saldo_Auditado", 0.0),
                    }
                )
        df_det = (
            pd.DataFrame(filas_detalle)
            if filas_detalle
            else pd.DataFrame(
                columns=["RNC_Cedula", "Periodo", "Cuenta", "Saldo_Declarado", "Ajuste_Auditoria", "Saldo_Auditado"]
            )
        )
        df_det.to_excel(writer, sheet_name="Detalle_Cuentas", index=False)

    return output.getvalue()


# ==============================================================================
# 6. GESTIÓN DE ESTADO SEGURA (CERO STREAMLITWIDGETALREADYINSTANTIATEDERROR)
# ==============================================================================
def inicializar_estado() -> None:
    inicializar_bd()
    defaults: dict[str, Any] = {
        "rnc_empresa": "",
        "razon_social_empresa": "",
        "estado_dgii": "",
        "periodo_fiscal": "31 de diciembre de 2025",
        "estado_expediente": "EN_PROCESO",
        "cpa_nombre": "Lic. Pedro Aníbal Baldera Rondón",
        "cpa_exequatur": "",
        "cpa_icpard": "",
        "notas_expediente": "",
        "archivo_origen_actual": "",
        "datos_extraidos": {},
        "df_cuadre": _df_cuadre_inicial(),
        "ultimo_hash_guardado": "",
        "ultimo_timestamp_guardado": "",
        "_parches_widgets": {},
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _programar_parche_widget(clave_widget: str, valor: Any) -> None:
    """Agenda un cambio de valor para aplicarse ANTES de instanciar el widget."""
    parches = dict(st.session_state.get("_parches_widgets", {}))
    parches[clave_widget] = valor
    st.session_state["_parches_widgets"] = parches


def _aplicar_parches_widgets() -> None:
    """Aplica todos los valores programados a claves de widgets antes de crearlos."""
    parches = dict(st.session_state.get("_parches_widgets", {}))
    for clave, valor in parches.items():
        st.session_state[clave] = valor
    st.session_state["_parches_widgets"] = {}


def _construir_payload() -> dict[str, Any]:
    df_c = st.session_state.get("df_cuadre")
    cuadre_records = sanear_json(df_c.to_dict(orient="records")) if isinstance(df_c, pd.DataFrame) else []
    return {
        "rnc": normalizar_id_fiscal(st.session_state.get("rnc_empresa", "")),
        "razon_social": st.session_state.get("razon_social_empresa", ""),
        "estado_dgii": st.session_state.get("estado_dgii", ""),
        "periodo_fiscal": st.session_state.get("periodo_fiscal", ""),
        "estado_expediente": st.session_state.get("estado_expediente", "EN_PROCESO"),
        "cpa_nombre": st.session_state.get("cpa_nombre", ""),
        "cpa_exequatur": st.session_state.get("cpa_exequatur", ""),
        "cpa_icpard": st.session_state.get("cpa_icpard", ""),
        "notas_expediente": st.session_state.get("notas_expediente", ""),
        "archivo_origen": st.session_state.get("archivo_origen_actual", ""),
        "datos_extraidos": st.session_state.get("datos_extraidos", {}),
        "cuadre_contable": cuadre_records,
    }


def autoguardar_ahora(accion_log: str = "AUTOGUARDADO", detalle_log: str = "") -> None:
    limpio = normalizar_id_fiscal(st.session_state.get("rnc_empresa", ""))
    periodo = (st.session_state.get("periodo_fiscal", "") or "").strip()
    if len(limpio) not in (9, 11) or not periodo:
        return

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


def on_cambio_campo_o_tab() -> None:
    """Disparado al moverse con Tab, clic fuera o cambiar de campo."""
    autoguardar_ahora(accion_log="CAMBIO_CLIC_TAB", detalle_log="Guardado automático en cambio de foco/campo.")


def cargar_entidad_y_periodo(id_fiscal: str, periodo_fiscal: str | None = None, programar_widgets: bool = True) -> None:
    limpio = normalizar_id_fiscal(id_fiscal)
    if not limpio:
        return

    periodos = listar_periodos_entidad(limpio)
    periodo_objetivo = (
        (periodo_fiscal or "").strip()
        or (periodos[0]["periodo_fiscal"] if periodos else st.session_state.get("periodo_fiscal", "31 de diciembre de 2025"))
    )

    exp = cargar_expediente_periodo(limpio, periodo_objetivo)
    if exp is not None:
        datos = exp.get("datos", {})
        razon_val = datos.get("razon_social", "") or st.session_state.get("razon_social_empresa", "")
        estado_dgii_val = datos.get("estado_dgii", "") or st.session_state.get("estado_dgii", "")
        estado_exp_val = exp.get("estado_expediente", "EN_PROCESO")
        cpa_nom_val = datos.get("cpa_nombre", st.session_state.get("cpa_nombre", ""))
        cpa_exeq_val = datos.get("cpa_exequatur", "")
        cpa_icp_val = datos.get("cpa_icpard", "")
        notas_val = exp.get("notas_periodo", "")
        st.session_state["archivo_origen_actual"] = exp.get("archivo_origen", "")
        st.session_state["datos_extraidos"] = datos.get("datos_extraidos", {})
        cuadre = datos.get("cuadre_contable", [])
        st.session_state["df_cuadre"] = pd.DataFrame(cuadre) if cuadre else _df_cuadre_inicial()
        st.session_state["ultimo_hash_guardado"] = exp.get("hash_contenido", "")
        st.session_state["ultimo_timestamp_guardado"] = exp.get("actualizado_en", "")
    else:
        razon_val = st.session_state.get("razon_social_empresa", "")
        estado_dgii_val = st.session_state.get("estado_dgii", "")
        estado_exp_val = "EN_PROCESO"
        cpa_nom_val = st.session_state.get("cpa_nombre", "")
        cpa_exeq_val = st.session_state.get("cpa_exequatur", "")
        cpa_icp_val = st.session_state.get("cpa_icpard", "")
        notas_val = ""
        st.session_state["archivo_origen_actual"] = ""
        st.session_state["datos_extraidos"] = {}
        st.session_state["df_cuadre"] = _df_cuadre_inicial()
        st.session_state["ultimo_hash_guardado"] = ""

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
    """
    Valida RNC/Cédula contra padrón DGII y completa Razón Social sin modificar
    claves de widgets ya instanciados en el ciclo actual.
    """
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
    """Completa RNC y Razón Social al elegir de la lista oficial DGII por nombre."""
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
# 7. INICIALIZACIÓN Y BARRA LATERAL: ENTIDAD, DGII, PERÍODOS Y CPA
# ==============================================================================
inicializar_estado()
_aplicar_parches_widgets()

with st.sidebar:
    st.header("🏢 Datos de la Entidad y CPA")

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
        "Período Fiscal Auditado",
        key="periodo_fiscal",
        placeholder="Ej: 31 de diciembre de 2025",
        on_change=on_cambio_campo_o_tab,
    )

    if len(rnc_digitos) in (9, 11):
        periodos_ent = listar_periodos_entidad(rnc_digitos)
        lista_per = [p["periodo_fiscal"] for p in periodos_ent]
        per_actual = st.session_state.get("periodo_fiscal", "31 de diciembre de 2025")
        if per_actual and per_actual not in lista_per:
            lista_per = [per_actual] + lista_per
        if lista_per:
            per_elegido = st.selectbox(
                "Períodos guardados del cliente",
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
    st.text_input("Nombre del Contador / Firma Auditora", key="cpa_nombre", on_change=on_cambio_campo_o_tab)
    st.text_input("Número de Exequátur", key="cpa_exequatur", on_change=on_cambio_campo_o_tab)
    st.text_input("Código Registro ICPARD", key="cpa_icpard", on_change=on_cambio_campo_o_tab)

    if st.session_state.get("ultimo_timestamp_guardado"):
        st.caption(f"✅ Autoguardado activo · {st.session_state['ultimo_timestamp_guardado']}")


# ==============================================================================
# 8. CUERPO PRINCIPAL: OPERACIÓN IR-2, CUADRE, BANCO MULTI-PERÍODO Y BITÁCORA
# ==============================================================================
st.title("📊 Sistema Integral de Auditoría y Estados Financieros (NIIF / NIA - RD)")
st.caption(
    "Autoguardado en cada clic/Tab · Padrón DGII cada 20 min · Banco multi-período por empresa o persona física"
)

tab1, tab2, tab3, tab4 = st.tabs(
    [
        "1️⃣ Cargar y Procesar IR-2",
        "2️⃣ Edición en Línea y Cuadre Contable",
        "3️⃣ Banco Histórico Multi-Período",
        "4️⃣ Clientes en BD y Bitácora",
    ]
)

with tab1:
    st.subheader("Carga Universal de Documentos (IR-2, Balanzas, Anexos)")
    archivo_subido = st.file_uploader(
        "Arrastra o selecciona el IR-2 o documento contable (PDF, Imagen JPG/PNG, Excel, CSV, TXT)",
        type=["pdf", "png", "jpg", "jpeg", "xlsx", "xls", "csv", "txt"],
    )

    if st.button("⚡ Procesar y Extraer Datos Ahora", type="primary"):
        if archivo_subido is None:
            st.warning("Selecciona primero un archivo para procesar.")
        elif len(normalizar_id_fiscal(st.session_state.get("rnc_empresa", ""))) not in (9, 11):
            st.warning("Ingresa un RNC (9 dígitos) o Cédula/RNC (11 dígitos) válido en la barra lateral.")
        else:
            extraido = extraer_datos_archivo(archivo_subido)
            st.session_state["datos_extraidos"] = extraido
            st.session_state["archivo_origen_actual"] = archivo_subido.name
            autoguardar_ahora(
                accion_log="CARGA_DOCUMENTO",
                detalle_log=f"Archivo '{archivo_subido.name}' procesado y guardado.",
            )
            st.success(f"Documento '{archivo_subido.name}' procesado y autoguardado en el expediente.")

    if st.session_state.get("datos_extraidos"):
        st.markdown("#### 📄 Datos Extraídos del Período Actual")
        st.json(st.session_state["datos_extraidos"])

with tab2:
    st.subheader("Edición en Línea y Cuadre Contable (Autoguardado en Cada Cambio)")
    st.text_area(
        "Notas y observaciones de auditoría del período",
        key="notas_expediente",
        height=85,
        on_change=on_cambio_campo_o_tab,
    )

    df_actual = st.session_state.get("df_cuadre")
    if not isinstance(df_actual, pd.DataFrame) or df_actual.empty:
        df_actual = _df_cuadre_inicial()

    df_editado = st.data_editor(
        df_actual,
        use_container_width=True,
        num_rows="dynamic",
        key="editor_cuadre_contable",
    )

    if isinstance(df_editado, pd.DataFrame) and not df_editado.empty:
        df_calc = df_editado.copy()
        for col in ("Saldo_Declarado", "Ajuste_Auditoria"):
            if col in df_calc.columns:
                df_calc[col] = pd.to_numeric(df_calc[col], errors="coerce").fillna(0.0)
            else:
                df_calc[col] = 0.0
        df_calc["Saldo_Auditado"] = df_calc["Saldo_Declarado"] + df_calc["Ajuste_Auditoria"]
        st.session_state["df_cuadre"] = df_calc

        c1, c2, c3 = st.columns(3)
        c1.metric("Total Declarado", f"RD$ {df_calc['Saldo_Declarado'].sum():,.2f}")
        c2.metric("Total Ajustes", f"RD$ {df_calc['Ajuste_Auditoria'].sum():,.2f}")
        c3.metric("Total Auditado", f"RD$ {df_calc['Saldo_Auditado'].sum():,.2f}")

with tab3:
    st.subheader("🏦 Banco Histórico Multi-Período (Acumular, Cargar, Editar, Clonar y Borrar)")
    rnc_banco = normalizar_id_fiscal(st.session_state.get("rnc_empresa", ""))
    razon_banco = st.session_state.get("razon_social_empresa", "") or "Entidad sin razón social"

    if len(rnc_banco) not in (9, 11):
        st.info("Selecciona o valida un RNC (9 dígitos) o Cédula/RNC (11 dígitos) en la barra lateral para abrir su banco histórico.")
    else:
        st.markdown(f"**Banco activo:** `{razon_banco}` (`{rnc_banco}`)")

        col_n1, col_n2 = st.columns([3, 1])
        with col_n1:
            nuevo_per = st.text_input(
                "Acumular o crear nuevo período en el banco (ej. 31 de diciembre de 2024, 2026-Q1)",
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
            st.markdown("#### 📊 Períodos Acumulados en el Banco")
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
                        cuadre_base = datos_base.get("cuadre_contable", [])
                        st.session_state["df_cuadre"] = pd.DataFrame(cuadre_base) if cuadre_base else _df_cuadre_inicial()
                        _programar_parche_widget("notas_expediente", datos_base.get("notas_expediente", ""))
                        autoguardar_ahora(
                            "CLONAR_PERIODO",
                            f"Clonado contenido desde período '{per_gestion}' hacia '{st.session_state.get('periodo_fiscal')}'.",
                        )
                        st.success(f"Datos clonados desde '{per_gestion}' hacia '{st.session_state.get('periodo_fiscal')}'.")
                        st.rerun()

            with col_b3:
                confirmar_borrado = st.checkbox("Confirmar", key="chk_confirmar_borrado_periodo")

            with col_b4:
                if st.button(
                    "🗑️ Borrar Período del Banco",
                    type="secondary",
                    disabled=not confirmar_borrado,
                    use_container_width=True,
                ):
                    if eliminar_periodo_expediente(rnc_banco, per_gestion):
                        _programar_parche_widget("chk_confirmar_borrado_periodo", False)
                        restantes = listar_periodos_entidad(rnc_banco)
                        if restantes:
                            cargar_entidad_y_periodo(rnc_banco, restantes[0]["periodo_fiscal"], programar_widgets=True)
                        else:
                            st.session_state["datos_extraidos"] = {}
                            st.session_state["df_cuadre"] = _df_cuadre_inicial()
                            st.session_state["archivo_origen_actual"] = ""
                            _programar_parche_widget("notas_expediente", "")
                        st.success(f"Período '{per_gestion}' eliminado del banco.")
                        st.rerun()

            col_exp1, col_exp2 = st.columns(2)
            with col_exp1:
                excel_bytes = generar_excel_banco_entidad(rnc_banco, razon_banco)
                st.download_button(
                    label="📥 Exportar Todo el Banco a Excel (.xlsx)",
                    data=excel_bytes,
                    file_name=f"banco_historico_{rnc_banco}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True,
                )
            with col_exp2:
                payload_export = sanear_json(_construir_payload())
                st.download_button(
                    label="⬇️ Descargar Expediente Actual (JSON)",
                    data=json.dumps(payload_export, ensure_ascii=False, indent=2),
                    file_name=f"expediente_{rnc_banco}_{st.session_state.get('periodo_fiscal', 'periodo')}.json",
                    mime="application/json",
                    use_container_width=True,
                )
        else:
            st.info("Aún no hay períodos acumulados en el banco para esta entidad.")

with tab4:
    st.subheader("Catálogo de Empresas / Personas Físicas y Bitácora de Autoguardado")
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
        st.markdown("#### 🕒 Bitácora Cronológica del Expediente")
        eventos = obtener_bitacora(rnc_bit, st.session_state.get("periodo_fiscal", ""), limite=35)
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
# 9. AUTOGUARDADO AL FINAL DE CADA CICLO DE RENDERIZADO
# ==============================================================================
autoguardar_ahora()
