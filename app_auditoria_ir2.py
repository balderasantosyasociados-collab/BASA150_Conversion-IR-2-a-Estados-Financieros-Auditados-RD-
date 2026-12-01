import hashlib
import importlib
import io
import json
import math
import re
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
        esf_rows = datos.get("estado_situacion", []) or []
        er_rows = datos.get("estado_resultados", []) or []
        tot_act = sum(
            float(x.get("Monto_Ajustado") or x.get("Monto_Base") or 0.0)
            for x in esf_rows
            if str(x.get("Tipo_Elemento", "")).upper().startswith("ACTIVO")
        )
        tot_ing = sum(
            float(x.get("Monto_Ajustado") or x.get("Monto_Base") or 0.0)
            for x in er_rows
            if str(x.get("Rubro", "")).upper() == "INGRESO"
        )
        tot_cos_gas = sum(
            float(x.get("Monto_Ajustado") or x.get("Monto_Base") or 0.0)
            for x in er_rows
            if str(x.get("Rubro", "")).upper() in ("COSTO", "GASTO")
        )
        resultado_neto = tot_ing - tot_cos_gas

        banco.append(
            {
                "Periodo": p["periodo_fiscal"],
                "Estado": p["estado_expediente"],
                "Archivo_Origen": p["archivo_origen"] or "—",
                "Total_Activos": round(tot_act, 2),
                "Total_Ingresos": round(tot_ing, 2),
                "Resultado_Neto": round(resultado_neto, 2),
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


def obtener_bitacora(id_fiscal: str, periodo_fiscal: str = "", limite: int = 40) -> list[dict[str, Any]]:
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
# 5. EXTRACCIÓN PÁGINA POR PÁGINA CON % DE CARGA
# ==============================================================================
def _parsear_monto_es(texto_num: str) -> float:
    limpio = texto_num.strip().replace("RD$", "").replace("US$", "").replace("$", "").strip()
    if not limpio:
        return 0.0
    negativo = False
    if limpio.startswith("(") and limpio.endswith(")"):
        negativo = True
        limpio = limpio[1:-1].strip()
    if limpio.startswith("-"):
        negativo = True
        limpio = limpio[1:].strip()
    if re.fullmatch(r"\d{1,3}(?:,\d{3})*\.\d{2}", limpio):
        limpio = limpio.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})*\.\d{2}", limpio):
        partes = limpio.rsplit(".", 1)
        limpio = partes[0].replace(".", "") + "." + partes[1]
    else:
        limpio = limpio.replace(",", "")
    try:
        val = float(limpio)
        return -val if negativo else val
    except ValueError:
        return 0.0


def extraer_documento_pagina_a_pagina(
    archivo_subido: Any,
    progress_bar: Any = None,
    status_placeholder: Any = None,
) -> dict[str, Any]:
    nombre = getattr(archivo_subido, "name", "documento_cargado")
    contenido_bytes = archivo_subido.getvalue()
    extension = Path(nombre).suffix.lower()
    sha256_doc = hashlib.sha256(contenido_bytes).hexdigest()

    paginas: list[dict[str, Any]] = []
    registros_tabla: list[dict[str, Any]] = []

    if progress_bar is not None:
        progress_bar.progress(10)
    if status_placeholder is not None:
        status_placeholder.caption(f"Cargando archivo '{nombre}'... 10%")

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
            for idx, page in enumerate(doc, start=1):
                texto_p = page.get_text("text") or ""
                pix = page.get_pixmap(dpi=130)
                img_bytes = pix.tobytes("png")
                paginas.append(
                    {
                        "pagina": idx,
                        "total_paginas": total_p,
                        "texto": texto_p.strip(),
                        "imagen_png": img_bytes,
                    }
                )
                pct = min(95, 10 + int((idx / total_p) * 85))
                if progress_bar is not None:
                    progress_bar.progress(pct)
                if status_placeholder is not None:
                    status_placeholder.caption(f"Procesando página {idx} de {total_p}... {pct}%")
            doc.close()
        elif pdfplumber_mod is not None:
            with pdfplumber_mod.open(io.BytesIO(contenido_bytes)) as pdf:
                total_p = max(len(pdf.pages), 1)
                for idx, page in enumerate(pdf.pages, start=1):
                    texto_p = page.extract_text() or ""
                    paginas.append(
                        {
                            "pagina": idx,
                            "total_paginas": total_p,
                            "texto": texto_p.strip(),
                            "imagen_png": None,
                        }
                    )
                    pct = min(95, 10 + int((idx / total_p) * 85))
                    if progress_bar is not None:
                        progress_bar.progress(pct)
                    if status_placeholder is not None:
                        status_placeholder.caption(f"Procesando página {idx} de {total_p}... {pct}%")
        else:
            texto_raw = contenido_bytes.decode("latin-1", errors="ignore")
            bloques = texto_raw.split("Page ")
            total_p = max(len(bloques), 1)
            for idx, blk in enumerate(bloques, start=1):
                lineas_limpias = [
                    ln.strip()
                    for ln in re.findall(r"[A-Za-zÁÉÍÓÚáéíóúÑñ0-9,.\-$/():\s]{3,}", blk)
                    if ln.strip()
                ]
                paginas.append(
                    {
                        "pagina": idx,
                        "total_paginas": total_p,
                        "texto": "\n".join(lineas_limpias[:90]),
                        "imagen_png": None,
                    }
                )
                pct = min(95, 10 + int((idx / total_p) * 85))
                if progress_bar is not None:
                    progress_bar.progress(pct)
                if status_placeholder is not None:
                    status_placeholder.caption(f"Extrayendo bloque {idx} de {total_p}... {pct}%")

    elif extension in (".xlsx", ".xls"):
        xls = pd.ExcelFile(io.BytesIO(contenido_bytes))
        total_h = max(len(xls.sheet_names), 1)
        for idx, hoja in enumerate(xls.sheet_names, start=1):
            df_h = xls.parse(hoja)
            registros_tabla.extend(sanear_json(df_h.head(200).to_dict(orient="records")))
            paginas.append(
                {
                    "pagina": idx,
                    "total_paginas": total_h,
                    "texto": f"Hoja: {hoja}\n\n{df_h.head(60).to_string(index=False)}",
                    "imagen_png": None,
                }
            )
            pct = min(95, 10 + int((idx / total_h) * 85))
            if progress_bar is not None:
                progress_bar.progress(pct)
            if status_placeholder is not None:
                status_placeholder.caption(f"Cargando hoja '{hoja}' ({idx}/{total_h})... {pct}%")

    elif extension in (".csv", ".txt"):
        texto = contenido_bytes.decode("utf-8", errors="replace")
        if extension == ".csv":
            df_csv = pd.read_csv(io.StringIO(texto))
            registros_tabla = sanear_json(df_csv.head(200).to_dict(orient="records"))
        lineas = texto.splitlines()
        tam_bloque = 60
        bloques_txt = [lineas[i : i + tam_bloque] for i in range(0, max(len(lineas), 1), tam_bloque)]
        total_b = max(len(bloques_txt), 1)
        for idx, b in enumerate(bloques_txt, start=1):
            paginas.append(
                {
                    "pagina": idx,
                    "total_paginas": total_b,
                    "texto": "\n".join(b),
                    "imagen_png": None,
                }
            )
            pct = min(95, 10 + int((idx / total_b) * 85))
            if progress_bar is not None:
                progress_bar.progress(pct)
            if status_placeholder is not None:
                status_placeholder.caption(f"Cargando segmento {idx} de {total_b}... {pct}%")

    else:
        paginas.append(
            {
                "pagina": 1,
                "total_paginas": 1,
                "texto": f"Archivo '{nombre}' ({len(contenido_bytes):,} bytes) cargado para revisión.",
                "imagen_png": contenido_bytes if extension in (".png", ".jpg", ".jpeg") else None,
            }
        )

    if progress_bar is not None:
        progress_bar.progress(100)
    if status_placeholder is not None:
        status_placeholder.caption(f"Carga completada al 100% · {len(paginas)} página(s) disponible(s).")

    texto_completo = "\n\n".join(
        f"--- PÁGINA {p['pagina']} ---\n{p.get('texto', '')}" for p in paginas
    )

    return {
        "archivo_nombre": nombre,
        "extension": extension,
        "tamano_bytes": len(contenido_bytes),
        "sha256_archivo": sha256_doc,
        "procesado_en": datetime.now().isoformat(timespec="seconds"),
        "total_paginas": len(paginas),
        "paginas": paginas,
        "texto_completo": texto_completo,
        "filas_extraidas": registros_tabla,
    }


# ==============================================================================
# 6. EXTRACCIÓN ANEXO A1 (ESTADO DE SITUACIÓN CONCILIADO 100/100), ANEXO B1
#    (ESTADO DE RESULTADOS), FLUJO DE EFECTIVO Y ESTADO DE CAPITAL
# ==============================================================================
def _df_esf_vacio() -> pd.DataFrame:
    return pd.DataFrame(
        columns=["Codigo", "Cuenta", "Tipo_Elemento", "Seccion", "Norma_RD", "Monto_Base", "Ajuste_Auditoria", "Monto_Ajustado"]
    )


def _df_er_vacio() -> pd.DataFrame:
    return pd.DataFrame(
        columns=["Codigo", "Cuenta", "Rubro", "Norma_RD", "Monto_Base", "Ajuste_Auditoria", "Monto_Ajustado"]
    )


def extraer_anexo_a1_y_b1_desde_documento(datos_extraidos: dict[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Extrae cuentas con montos del Anexo A1 / Estado de Situación para construir
    el Estado de Situación conciliado, y del Anexo B1 / Estado de Resultados para
    construir el Estado de Resultados (Ganancias o Pérdidas).
    """
    texto = str((datos_extraidos or {}).get("texto_completo", ""))
    filas_extraidas = (datos_extraidos or {}).get("filas_extraidas") or []

    esf_cuentas: list[dict[str, Any]] = []
    er_cuentas: list[dict[str, Any]] = []

    # 1. Si viene de tabla estructurada (Excel/CSV)
    for idx, row in enumerate(filas_extraidas, start=1):
        if not isinstance(row, dict):
            continue
        vals = list(row.values())
        etiqueta = str(vals[0] if len(vals) >= 1 else f"Cuenta_{idx}").strip()
        monto_raw = vals[-1] if len(vals) >= 2 else 0.0
        monto = _parsear_monto_es(str(monto_raw))
        if not etiqueta or monto == 0.0:
            continue
        up = etiqueta.upper()
        if any(k in up for k in ("INGRESO", "VENTA", "COSTO", "GASTO", "UTILIDAD", "PERDIDA", "PÉRDIDA")):
            rubro = "INGRESO" if any(k in up for k in ("INGRESO", "VENTA")) else ("COSTO" if "COSTO" in up else "GASTO")
            er_cuentas.append(
                {
                    "Codigo": f"B1-{idx:02d}",
                    "Cuenta": etiqueta,
                    "Rubro": rubro,
                    "Norma_RD": "NIIF 15 / NIC 1 / Ley 11-92",
                    "Monto_Base": round(monto, 2),
                    "Ajuste_Auditoria": 0.0,
                    "Monto_Ajustado": round(monto, 2),
                }
            )
        else:
            tipo_el = "PASIVO" if "PASIVO" in up or "PXP" in up or "POR PAGAR" in up else ("PATRIMONIO" if any(k in up for k in ("CAPITAL", "RESERVA", "PATRIMONIO", "RETAINED")) else "ACTIVO")
            esf_cuentas.append(
                {
                    "Codigo": f"A1-{idx:02d}",
                    "Cuenta": etiqueta,
                    "Tipo_Elemento": tipo_el,
                    "Seccion": "Anexo A1 / Estado de Situación",
                    "Norma_RD": "NIC 1 / Ley 11-92 / Ley 479-08",
                    "Monto_Base": round(monto, 2),
                    "Ajuste_Auditoria": 0.0,
                    "Monto_Ajustado": round(monto, 2),
                }
            )

    # 2. Parseo por secciones desde el texto completo del documento (PDF / IR-2 / EEFF)
    if texto.strip():
        seccion_activa = "GENERAL"
        lineas = [ln.strip() for ln in texto.splitlines() if ln.strip()]
        patron_monto = re.compile(r"^[\(\-]?\$?\s*(?:RD\$|US\$)?\s*\d{1,3}(?:[.,]\d{3})*(?:\.\d{2})\)?$")
        patron_cuenta_codigo = re.compile(r"^(\d{3,8})\s+(.+)$")

        for i, ln in enumerate(lineas):
            up = ln.upper()
            if "ESTADO DE RESULTADO" in up or "ANEXO B1" in up or "B1" == up:
                seccion_activa = "ESTADO_RESULTADOS"
                continue
            if "ESTADO DE SITUACION" in up or "ESTADO DE SITUACIÓN" in up or "ANEXO A1" in up or "A1" == up:
                seccion_activa = "ESTADO_SITUACION"
                continue
            if "ESTADO FLUJO DE EFECTIVO" in up or "RELACION DE CUENTAS POR COBRAR" in up or "DETALLE DE CUENTAS POR COBRAR" in up:
                seccion_activa = "OTRA_SECCION"
                continue

            if seccion_activa not in ("ESTADO_SITUACION", "ESTADO_RESULTADOS"):
                continue

            # Ignorar líneas de totales o encabezados de columna
            if any(
                up.startswith(pref)
                for pref in (
                    "TOTAL ",
                    "GROSS PROFIT",
                    "NET ORDINARY INCOME",
                    "NET INCOME",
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
                    "--- PÁGINA ",
                )
            ):
                continue

            # Busca si la línea siguiente o final tiene monto
            monto_encontrado: float | None = None
            if i + 1 < len(lineas) and patron_monto.match(lineas[i + 1]):
                monto_encontrado = _parsear_monto_es(lineas[i + 1])
            else:
                m_fin = re.search(r"(.+?)\s+([\(\-]?(?:RD\$|US\$|\$)?\s*\d{1,3}(?:[.,]\d{3})*(?:\.\d{2})\)?)$", ln)
                if m_fin and not patron_monto.match(ln):
                    ln = m_fin.group(1).strip()
                    monto_encontrado = _parsear_monto_es(m_fin.group(2))

            if monto_encontrado is None or monto_encontrado == 0.0:
                continue

            m_cod = patron_cuenta_codigo.match(ln)
            codigo = m_cod.group(1) if m_cod else ("B1" if seccion_activa == "ESTADO_RESULTADOS" else "A1")
            nombre_cta = m_cod.group(2).strip() if m_cod else ln

            if seccion_activa == "ESTADO_SITUACION":
                if any(k in up for k in ("CAPITAL", "RESERVA", "UTILIDAD", "RETAINED")):
                    tipo_el = "PATRIMONIO"
                    sec_el = "Patrimonio"
                elif any(k in up for k in ("PASIVO", "PXP", "POR PAGAR", "RET", "SFS", "SVDS", "SRL", "INFOTEP", "ITBIS COBRADO", "RER 10%", "CXP", "AVANCE")):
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
                        "Monto_Base": round(monto_encontrado, 2),
                        "Ajuste_Auditoria": 0.0,
                        "Monto_Ajustado": round(monto_encontrado, 2),
                    }
                )
            elif seccion_activa == "ESTADO_RESULTADOS":
                if any(k in up for k in ("INGRESO", "SERVICIO", "VENTA", "FABRICACION", "FABRICACIÓN", "INSTALACION", "INSTALACIÓN")):
                    rubro = "INGRESO"
                elif any(k in up for k in ("COSTO", "COGS", "PIEZAS Y HERRAM")):
                    rubro = "COSTO"
                else:
                    rubro = "GASTO"

                er_cuentas.append(
                    {
                        "Codigo": codigo,
                        "Cuenta": nombre_cta,
                        "Rubro": rubro,
                        "Norma_RD": "NIIF 15 / NIC 1 / Ley 11-92 Arts. 284-287",
                        "Monto_Base": round(monto_encontrado, 2),
                        "Ajuste_Auditoria": 0.0,
                        "Monto_Ajustado": round(monto_encontrado, 2),
                    }
                )

    df_esf = pd.DataFrame(esf_cuentas) if esf_cuentas else _df_esf_vacio()
    df_er = pd.DataFrame(er_cuentas) if er_cuentas else _df_er_vacio()
    return df_esf, df_er


def calcular_resumen_situacion_y_conciliacion(df_esf: pd.DataFrame) -> dict[str, float]:
    if not isinstance(df_esf, pd.DataFrame) or df_esf.empty:
        return {"activos": 0.0, "pasivos": 0.0, "patrimonio": 0.0, "pasivo_patrimonio": 0.0, "diferencia": 0.0}

    df_c = df_esf.copy()
    df_c["Monto_Base"] = pd.to_numeric(df_c["Monto_Base"], errors="coerce").fillna(0.0)
    df_c["Ajuste_Auditoria"] = pd.to_numeric(df_c["Ajuste_Auditoria"], errors="coerce").fillna(0.0)
    df_c["Monto_Ajustado"] = df_c["Monto_Base"] + df_c["Ajuste_Auditoria"]

    activos = float(
        df_c[df_c["Tipo_Elemento"].astype(str).str.upper().str.startswith("ACTIVO")]["Monto_Ajustado"].sum()
    )
    pasivos = float(
        df_c[df_c["Tipo_Elemento"].astype(str).str.upper().str.startswith("PASIVO")]["Monto_Ajustado"].sum()
    )
    patrimonio = float(
        df_c[df_c["Tipo_Elemento"].astype(str).str.upper() == "PATRIMONIO"]["Monto_Ajustado"].sum()
    )
    pas_pat = pasivos + patrimonio
    diferencia = round(activos - pas_pat, 2)
    return {
        "activos": round(activos, 2),
        "pasivos": round(pasivos, 2),
        "patrimonio": round(patrimonio, 2),
        "pasivo_patrimonio": round(pas_pat, 2),
        "diferencia": diferencia,
    }


def calcular_resumen_resultados(df_er: pd.DataFrame) -> dict[str, float]:
    if not isinstance(df_er, pd.DataFrame) or df_er.empty:
        return {"ingresos": 0.0, "costos": 0.0, "utilidad_bruta": 0.0, "gastos": 0.0, "resultado_neto": 0.0}

    df_c = df_er.copy()
    df_c["Monto_Base"] = pd.to_numeric(df_c["Monto_Base"], errors="coerce").fillna(0.0)
    df_c["Ajuste_Auditoria"] = pd.to_numeric(df_c["Ajuste_Auditoria"], errors="coerce").fillna(0.0)
    df_c["Monto_Ajustado"] = df_c["Monto_Base"] + df_c["Ajuste_Auditoria"]

    ingresos = float(df_c[df_c["Rubro"].astype(str).str.upper() == "INGRESO"]["Monto_Ajustado"].sum())
    costos = float(df_c[df_c["Rubro"].astype(str).str.upper() == "COSTO"]["Monto_Ajustado"].sum())
    gastos = float(df_c[df_c["Rubro"].astype(str).str.upper() == "GASTO"]["Monto_Ajustado"].sum())
    utilidad_bruta = ingresos - costos
    resultado_neto = utilidad_bruta - gastos
    return {
        "ingresos": round(ingresos, 2),
        "costos": round(costos, 2),
        "utilidad_bruta": round(utilidad_bruta, 2),
        "gastos": round(gastos, 2),
        "resultado_neto": round(resultado_neto, 2),
    }


def generar_flujo_efectivo_y_estado_capital(
    df_esf: pd.DataFrame,
    df_er: pd.DataFrame,
    id_fiscal: str,
    periodo_actual: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Toma automáticamente los datos del Estado de Situación Financiera (y del Estado de Resultados)
    y construye el Estado de Flujo de Efectivo y el Estado de Capital / Patrimonio.
    """
    res_esf = calcular_resumen_situacion_y_conciliacion(df_esf)
    res_er = calcular_resumen_resultados(df_er)

    # Busca período anterior en la BD para calcular variaciones de activo/pasivo si existe
    periodos_bd = listar_periodos_entidad(id_fiscal)
    var_act_no_efectivo = 0.0
    var_pasivos = 0.0
    for p in periodos_bd:
        if p["periodo_fiscal"] != periodo_actual:
            exp_prev = cargar_expediente_periodo(id_fiscal, p["periodo_fiscal"]) or {}
            esf_prev = pd.DataFrame((exp_prev.get("datos", {}) or {}).get("estado_situacion", []))
            if not esf_prev.empty:
                prev_sum = calcular_resumen_situacion_y_conciliacion(esf_prev)
                var_act_no_efectivo = round((res_esf["activos"] - prev_sum["activos"]), 2)
                var_pasivos = round((res_esf["pasivos"] - prev_sum["pasivos"]), 2)
            break

    flujo_operacion = round(res_er["resultado_neto"] + var_pasivos - var_act_no_efectivo, 2)
    flujo_filas = [
        {"Actividad": "Operación", "Concepto": "Resultado Neto del Período (Base Estado de Resultados)", "Monto": res_er["resultado_neto"], "Norma_Referencia": "NIC 7 / NIIF PYMES Sec. 7"},
        {"Actividad": "Operación", "Concepto": "Variación Neta en Activos Operativos (vs. Período Previo)", "Monto": round(-var_act_no_efectivo, 2), "Norma_Referencia": "NIC 7 Párrafo 20"},
        {"Actividad": "Operación", "Concepto": "Variación Neta en Pasivos / Obligaciones (vs. Período Previo)", "Monto": var_pasivos, "Norma_Referencia": "NIC 7 / Ley 11-92"},
        {"Actividad": "Operación", "Concepto": "Efectivo Neto Generado / (Usado) en Actividades de Operación", "Monto": flujo_operacion, "Norma_Referencia": "Total Operación"},
        {"Actividad": "Inversión", "Concepto": "Flujo Neto de Actividades de Inversión (Propiedad, Planta y Equipo)", "Monto": 0.0, "Norma_Referencia": "NIC 16 / NIC 7"},
        {"Actividad": "Financiación", "Concepto": "Flujo Neto de Actividades de Financiación (Aportes / Préstamos / Dividendos)", "Monto": 0.0, "Norma_Referencia": "Ley 479-08 / NIC 7"},
        {"Actividad": "Resumen", "Concepto": "Saldo de Activos Totales al Cierre (Base Situación Financiera)", "Monto": res_esf["activos"], "Norma_Referencia": "Estado de Situación"},
    ]

    # Estado de Capital / Patrimonio desglosado desde cuentas patrimoniales del Estado de Situación
    capital_filas: list[dict[str, Any]] = []
    if isinstance(df_esf, pd.DataFrame) and not df_esf.empty:
        df_pat = df_esf[df_esf["Tipo_Elemento"].astype(str).str.upper() == "PATRIMONIO"]
        for _, r in df_pat.iterrows():
            m_aj = round(float(r.get("Monto_Base") or 0.0) + float(r.get("Ajuste_Auditoria") or 0.0), 2)
            capital_filas.append(
                {
                    "Codigo": r.get("Codigo", "300"),
                    "Componente_Patrimonial": r.get("Cuenta", "Cuenta Patrimonial"),
                    "Saldo_En_Situacion": m_aj,
                    "Cumplimiento_Legal": "NIC 1 / Ley 479-08 (Reserva Legal y Capital)",
                }
            )
    if not capital_filas:
        capital_filas.append(
            {
                "Codigo": "300",
                "Componente_Patrimonial": "Patrimonio Neto Consolidado (Estado de Situación)",
                "Saldo_En_Situacion": res_esf["patrimonio"],
                "Cumplimiento_Legal": "NIC 1 / Ley 479-08",
            }
        )

    return pd.DataFrame(flujo_filas), pd.DataFrame(capital_filas)


def construir_estado_comparativo_multi_periodo(
    id_fiscal: str,
    periodos_seleccionados: list[str],
    tipo_estado: str = "SITUACION",
) -> pd.DataFrame:
    """Construye tabla comparativa entre múltiples períodos/años guardados en el banco."""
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
            monto = round(float(f.get("Monto_Base") or 0.0) + float(f.get("Ajuste_Auditoria") or 0.0), 2)
            if cta not in acumulado_por_cuenta:
                acumulado_por_cuenta[cta] = {"Codigo": f.get("Codigo", ""), "Cuenta": cta}
            acumulado_por_cuenta[cta][per] = round(acumulado_por_cuenta[cta].get(per, 0.0) + monto, 2)

    df_comp = pd.DataFrame(list(acumulado_por_cuenta.values()))
    if df_comp.empty:
        return df_comp

    for per in periodos_seleccionados:
        if per not in df_comp.columns:
            df_comp[per] = 0.0
        df_comp[per] = pd.to_numeric(df_comp[per], errors="coerce").fillna(0.0)

    if len(periodos_seleccionados) >= 2:
        p_reciente = periodos_seleccionados[0]
        p_anterior = periodos_seleccionados[1]
        df_comp["Variacion_Absoluta"] = (df_comp[p_reciente] - df_comp[p_anterior]).round(2)
        df_comp["Variacion_Pct"] = df_comp.apply(
            lambda r: round(((r[p_reciente] - r[p_anterior]) / abs(r[p_anterior])) * 100, 2)
            if r[p_anterior] != 0
            else None,
            axis=1,
        )
    return df_comp


def generar_excel_completo(
    id_fiscal: str,
    razon_social: str,
    periodo_actual: str,
    modo_comparativo: bool,
    df_esf: pd.DataFrame,
    df_er: pd.DataFrame,
    df_flujo: pd.DataFrame,
    df_capital: pd.DataFrame,
    df_comp_esf: pd.DataFrame | None = None,
    df_comp_er: pd.DataFrame | None = None,
) -> bytes:
    limpio = normalizar_id_fiscal(id_fiscal)
    banco = obtener_banco_acumulado_entidad(limpio)
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        (df_esf if not df_esf.empty else _df_esf_vacio()).to_excel(writer, sheet_name="Estado_Situacion", index=False)
        (df_er if not df_er.empty else _df_er_vacio()).to_excel(writer, sheet_name="Estado_Resultados", index=False)
        (df_flujo if not df_flujo.empty else pd.DataFrame(columns=["Actividad", "Concepto", "Monto"])).to_excel(writer, sheet_name="Flujo_Efectivo", index=False)
        (df_capital if not df_capital.empty else pd.DataFrame(columns=["Componente_Patrimonial", "Saldo_En_Situacion"])).to_excel(writer, sheet_name="Estado_Capital", index=False)
        if modo_comparativo:
            if isinstance(df_comp_esf, pd.DataFrame) and not df_comp_esf.empty:
                df_comp_esf.to_excel(writer, sheet_name="Comp_Situacion", index=False)
            if isinstance(df_comp_er, pd.DataFrame) and not df_comp_er.empty:
                df_comp_er.to_excel(writer, sheet_name="Comp_Resultados", index=False)
        (pd.DataFrame(banco) if banco else pd.DataFrame(columns=["Periodo", "Estado", "Total_Activos", "Total_Ingresos", "Resultado_Neto"])).to_excel(writer, sheet_name="Banco_Periodos", index=False)
    return output.getvalue()


# ==============================================================================
# 7. GESTIÓN DE ESTADO SEGURA (CERO STREAMLITWIDGETALREADYINSTANTIATEDERROR)
# ==============================================================================
def inicializar_estado() -> None:
    inicializar_bd()
    defaults: dict[str, Any] = {
        "rnc_empresa": "",
        "razon_social_empresa": "",
        "estado_dgii": "",
        "periodo_fiscal": "30 de septiembre de 2026",
        "estado_expediente": "EN_PROCESO",
        "cpa_nombre": "Lic. Pedro Aníbal Baldera Rondón",
        "cpa_exequatur": "260-02",
        "cpa_icpard": "9545",
        "notas_expediente": "",
        "archivo_origen_actual": "",
        "datos_extraidos": {},
        "pagina_actual_doc": 1,
        "porcentaje_carga_doc": 0,
        "estado_situacion": _df_esf_vacio(),
        "estado_resultados": _df_er_vacio(),
        "flujo_efectivo": pd.DataFrame(),
        "estado_capital": pd.DataFrame(),
        "modo_comparativo_eeff": False,
        "periodos_comparar": [],
        "cambios_guardados_para_informe": False,
        "ultimo_hash_guardado": "",
        "ultimo_timestamp_guardado": "",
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
                "pagina": p.get("pagina"),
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
        "notas_expediente": st.session_state.get("notas_expediente", ""),
        "archivo_origen": st.session_state.get("archivo_origen_actual", ""),
        "modo_comparativo_eeff": bool(st.session_state.get("modo_comparativo_eeff", False)),
        "datos_extraidos": datos_ext_limpio,
        "estado_situacion": _df_a_records(st.session_state.get("estado_situacion")),
        "estado_resultados": _df_a_records(st.session_state.get("estado_resultados")),
        "flujo_efectivo": _df_a_records(st.session_state.get("flujo_efectivo")),
        "estado_capital": _df_a_records(st.session_state.get("estado_capital")),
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
        cpa_exeq_val = datos.get("cpa_exequatur", "")
        cpa_icp_val = datos.get("cpa_icpard", "")
        notas_val = exp.get("notas_periodo", "")
        st.session_state["archivo_origen_actual"] = exp.get("archivo_origen", "")
        st.session_state["datos_extraidos"] = datos.get("datos_extraidos", {})
        st.session_state["modo_comparativo_eeff"] = bool(datos.get("modo_comparativo_eeff", False))

        esf_rows = datos.get("estado_situacion", []) or []
        er_rows = datos.get("estado_resultados", []) or []
        fe_rows = datos.get("flujo_efectivo", []) or []
        ec_rows = datos.get("estado_capital", []) or []

        st.session_state["estado_situacion"] = pd.DataFrame(esf_rows) if esf_rows else _df_esf_vacio()
        st.session_state["estado_resultados"] = pd.DataFrame(er_rows) if er_rows else _df_er_vacio()
        st.session_state["flujo_efectivo"] = pd.DataFrame(fe_rows) if fe_rows else pd.DataFrame()
        st.session_state["estado_capital"] = pd.DataFrame(ec_rows) if ec_rows else pd.DataFrame()
        st.session_state["ultimo_hash_guardado"] = exp.get("hash_contenido", "")
        st.session_state["ultimo_timestamp_guardado"] = exp.get("actualizado_en", "")
        st.session_state["cambios_guardados_para_informe"] = True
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
        st.session_state["estado_situacion"] = _df_esf_vacio()
        st.session_state["estado_resultados"] = _df_er_vacio()
        st.session_state["flujo_efectivo"] = pd.DataFrame()
        st.session_state["estado_capital"] = pd.DataFrame()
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
# 8. INICIALIZACIÓN Y BARRA LATERAL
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
    st.text_input("Nombre del Contador / Firma Auditora", key="cpa_nombre", on_change=on_cambio_campo_o_tab)
    st.text_input("Número de Exequátur", key="cpa_exequatur", on_change=on_cambio_campo_o_tab)
    st.text_input("Código Registro ICPARD", key="cpa_icpard", on_change=on_cambio_campo_o_tab)

    if st.session_state.get("ultimo_timestamp_guardado"):
        st.caption(f"✅ Autoguardado activo · {st.session_state['ultimo_timestamp_guardado']}")


# ==============================================================================
# 9. CUERPO PRINCIPAL: PASO 1 (VISOR + % CARGA), PASO 2 (A1/B1/EEFF/FLUJO/CAP),
#    PASO 3 (BANCO MULTI-AÑO, COMPARATIVO VS PERÍODO ACTUAL, MATRICES E INFORME)
# ==============================================================================
st.title("📊 Sistema Integral de Auditoría y Estados Financieros (NIIF / NIA - RD)")
st.caption(
    "Autoguardado en cada clic/Tab · Padrón DGII cada 20 min · Anexo A1/B1 · Flujo de Efectivo y Capital · Período o Comparativo"
)

tab1, tab2, tab3, tab4 = st.tabs(
    [
        "1️⃣ Cargar y Ver Documento Online (% y Páginas)",
        "2️⃣ Anexo A1/B1 · EEFF · Flujo y Capital",
        "3️⃣ Período vs. Comparativo · Banco · Matrices",
        "4️⃣ Clientes en BD y Bitácora",
    ]
)

with tab1:
    st.subheader("Paso 1 · Importar Documento y Visualizar en Línea Página por Página")
    archivo_subido = st.file_uploader(
        "Selecciona el documento (ej. ESTADOS FINANCIEROS DEL SISTEMA DEJA.pdf, IR-2, Excel, CSV, TXT, imagen)",
        type=["pdf", "png", "jpg", "jpeg", "xlsx", "xls", "csv", "txt"],
    )

    pct_actual = int(st.session_state.get("porcentaje_carga_doc", 0))
    prog_bar = st.progress(pct_actual)
    prog_txt = st.empty()
    if pct_actual > 0:
        prog_txt.caption(f"Porcentaje de carga actual: {pct_actual}%")

    if st.button("⚡ Cargar y Procesar Documento Online (%)", type="primary"):
        if archivo_subido is None:
            st.warning("Selecciona primero un archivo para cargar.")
        elif len(normalizar_id_fiscal(st.session_state.get("rnc_empresa", ""))) not in (9, 11):
            st.warning("Ingresa o valida primero un RNC (9 dígitos) o Cédula/RNC (11 dígitos) en la barra lateral.")
        else:
            extraido = extraer_documento_pagina_a_pagina(
                archivo_subido,
                progress_bar=prog_bar,
                status_placeholder=prog_txt,
            )
            st.session_state["porcentaje_carga_doc"] = 100
            st.session_state["datos_extraidos"] = extraido
            st.session_state["archivo_origen_actual"] = archivo_subido.name
            st.session_state["pagina_actual_doc"] = 1
            st.session_state["cambios_guardados_para_informe"] = False
            autoguardar_ahora(
                accion_log="CARGA_DOCUMENTO_PAGINA",
                detalle_log=f"Cargado '{archivo_subido.name}' ({extraido.get('total_paginas', 1)} pág.) al 100%.",
            )
            st.success(f"Documento '{archivo_subido.name}' cargado al 100% y listo para ver página por página.")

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
        st.markdown(f"**Mostrando Página {pagina_activa.get('pagina', pag_idx_actual)} de {total_p}**")

        col_vis1, col_vis2 = st.columns([1, 1])
        with col_vis1:
            if pagina_activa.get("imagen_png"):
                st.image(
                    pagina_activa["imagen_png"],
                    caption=f"Vista visual — Página {pagina_activa.get('pagina', pag_idx_actual)}",
                    use_container_width=True,
                )
            else:
                st.info("Vista visual no disponible para este formato; revisa el contenido extraído a la derecha.")
        with col_vis2:
            st.text_area(
                f"Contenido extraído de la Página {pagina_activa.get('pagina', pag_idx_actual)}",
                value=pagina_activa.get("texto", ""),
                height=420,
                key=f"visor_texto_pag_{pag_idx_actual}",
            )


with tab2:
    st.subheader("Paso 2 · Anexo A1 (Situación Conciliada), Anexo B1 (Resultados), Flujo y Capital")

    col_act1, col_act2, col_act3 = st.columns([2, 1.5, 1.5])
    with col_act1:
        if st.button("🏛️ Ejecutar y Llenar EEFF desde Anexo A1 y B1 (NIIF / NIA / Leyes RD)", type="primary", use_container_width=True):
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
            autoguardar_ahora(
                accion_log="GENERAR_EEFF_A1_B1",
                detalle_log="Estado de Situación (Anexo A1), Resultados (Anexo B1), Flujo y Capital generados.",
            )
            st.success("Estados generados desde Anexo A1 y Anexo B1. Revisa, edita o borra líneas y guarda antes de emitir matrices e informe.")
            st.rerun()

    with col_act2:
        if st.button("🔄 Recalcular Flujo y Capital desde Situación", use_container_width=True):
            df_fe_gen, df_ec_gen = generar_flujo_efectivo_y_estado_capital(
                df_esf=st.session_state.get("estado_situacion", _df_esf_vacio()),
                df_er=st.session_state.get("estado_resultados", _df_er_vacio()),
                id_fiscal=normalizar_id_fiscal(st.session_state.get("rnc_empresa", "")),
                periodo_actual=st.session_state.get("periodo_fiscal", "30 de septiembre de 2026"),
            )
            st.session_state["flujo_efectivo"] = df_fe_gen
            st.session_state["estado_capital"] = df_ec_gen
            st.session_state["cambios_guardados_para_informe"] = False
            autoguardar_ahora("RECALCULAR_FLUJO_CAPITAL", "Flujo de Efectivo y Estado de Capital actualizados.")
            st.rerun()

    with col_act3:
        if st.button("💾 Guardar Cambios Antes de Matrices e Informe", use_container_width=True):
            df_fe_gen, df_ec_gen = generar_flujo_efectivo_y_estado_capital(
                df_esf=st.session_state.get("estado_situacion", _df_esf_vacio()),
                df_er=st.session_state.get("estado_resultados", _df_er_vacio()),
                id_fiscal=normalizar_id_fiscal(st.session_state.get("rnc_empresa", "")),
                periodo_actual=st.session_state.get("periodo_fiscal", "30 de septiembre de 2026"),
            )
            st.session_state["flujo_efectivo"] = df_fe_gen
            st.session_state["estado_capital"] = df_ec_gen
            autoguardar_ahora("GUARDAR_PRE_INFORME", "Cambios guardados y confirmados antes de matrices e informe.")
            st.session_state["cambios_guardados_para_informe"] = True
            st.success("Cambios guardados en la base de datos. Ya puedes generar matrices e informe.")

    st.text_area(
        "Notas y observaciones de auditoría del período (editable)",
        key="notas_expediente",
        height=75,
        on_change=on_cambio_campo_o_tab,
    )

    # --- 2A. ESTADO DE SITUACIÓN FINANCIERA (ANEXO A1 CONCILIADO 100/100) ---
    st.markdown("### 1. Estado de Situación Financiera (Anexo A1 · Conciliado NIIF / Ley 11-92 / Ley 479-08)")
    df_esf_act = st.session_state.get("estado_situacion")
    if not isinstance(df_esf_act, pd.DataFrame):
        df_esf_act = _df_esf_vacio()

    if not df_esf_act.empty:
        c_del1, c_del2 = st.columns([3, 1])
        with c_del1:
            ops_esf = [
                f"#{i+1} [{r.get('Codigo','')}] {r.get('Cuenta','')} (RD$ {float(r.get('Monto_Base') or 0):,.2f})"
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
    if isinstance(df_esf_edit, pd.DataFrame) and not df_esf_edit.empty:
        df_esf_calc = df_esf_edit.copy()
        df_esf_calc["Monto_Base"] = pd.to_numeric(df_esf_calc["Monto_Base"], errors="coerce").fillna(0.0)
        df_esf_calc["Ajuste_Auditoria"] = pd.to_numeric(df_esf_calc["Ajuste_Auditoria"], errors="coerce").fillna(0.0)
        df_esf_calc["Monto_Ajustado"] = (df_esf_calc["Monto_Base"] + df_esf_calc["Ajuste_Auditoria"]).round(2)
        st.session_state["estado_situacion"] = df_esf_calc

    res_esf = calcular_resumen_situacion_y_conciliacion(st.session_state["estado_situacion"])
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total Activos", f"RD$ {res_esf['activos']:,.2f}")
    m2.metric("Total Pasivos", f"RD$ {res_esf['pasivos']:,.2f}")
    m3.metric("Total Patrimonio", f"RD$ {res_esf['patrimonio']:,.2f}")
    if abs(res_esf["diferencia"]) < 0.01:
        m4.metric("Conciliación ESF", "100/100 (RD$ 0.00)")
    else:
        m4.metric("Diferencia Cuadre ESF", f"RD$ {res_esf['diferencia']:,.2f}")

    # --- 2B. ESTADO DE RESULTADOS (ANEXO B1) ---
    st.markdown("### 2. Estado de Resultados / Ganancias o Pérdidas (Anexo B1 · NIIF 15 / Ley 11-92)")
    df_er_act = st.session_state.get("estado_resultados")
    if not isinstance(df_er_act, pd.DataFrame):
        df_er_act = _df_er_vacio()

    df_er_edit = st.data_editor(df_er_act, use_container_width=True, num_rows="dynamic", key="editor_er_b1")
    if isinstance(df_er_edit, pd.DataFrame) and not df_er_edit.empty:
        df_er_calc = df_er_edit.copy()
        df_er_calc["Monto_Base"] = pd.to_numeric(df_er_calc["Monto_Base"], errors="coerce").fillna(0.0)
        df_er_calc["Ajuste_Auditoria"] = pd.to_numeric(df_er_calc["Ajuste_Auditoria"], errors="coerce").fillna(0.0)
        df_er_calc["Monto_Ajustado"] = (df_er_calc["Monto_Base"] + df_er_calc["Ajuste_Auditoria"]).round(2)
        st.session_state["estado_resultados"] = df_er_calc

    res_er = calcular_resumen_resultados(st.session_state["estado_resultados"])
    r1, r2, r3, r4 = st.columns(4)
    r1.metric("Total Ingresos", f"RD$ {res_er['ingresos']:,.2f}")
    r2.metric("Total Costos", f"RD$ {res_er['costos']:,.2f}")
    r3.metric("Total Gastos", f"RD$ {res_er['gastos']:,.2f}")
    r4.metric("Resultado Neto", f"RD$ {res_er['resultado_neto']:,.2f}")

    # --- 2C. FLUJO DE EFECTIVO Y ESTADO DE CAPITAL DESDE SITUACIÓN ---
    st.markdown("### 3. Estado de Flujo de Efectivo y Estado de Capital (Derivados Automáticamente de Situación)")
    df_fe_act = st.session_state.get("flujo_efectivo")
    df_ec_act = st.session_state.get("estado_capital")
    if not isinstance(df_fe_act, pd.DataFrame) or df_fe_act.empty or not isinstance(df_ec_act, pd.DataFrame) or df_ec_act.empty:
        df_fe_act, df_ec_act = generar_flujo_efectivo_y_estado_capital(
            st.session_state["estado_situacion"],
            st.session_state["estado_resultados"],
            normalizar_id_fiscal(st.session_state.get("rnc_empresa", "")),
            st.session_state.get("periodo_fiscal", "30 de septiembre de 2026"),
        )
        st.session_state["flujo_efectivo"] = df_fe_act
        st.session_state["estado_capital"] = df_ec_act

    col_fc1, col_fc2 = st.columns(2)
    with col_fc1:
        st.markdown("**Estado de Flujo de Efectivo**")
        st.dataframe(df_fe_act, use_container_width=True, hide_index=True)
    with col_fc2:
        st.markdown("**Estado de Capital / Patrimonio**")
        st.dataframe(df_ec_act, use_container_width=True, hide_index=True)


with tab3:
    st.subheader("Paso 3 · Modo Período Actual vs. Comparativo Multi-Año · Banco · Matrices e Informe")
    rnc_banco = normalizar_id_fiscal(st.session_state.get("rnc_empresa", ""))
    razon_banco = st.session_state.get("razon_social_empresa", "") or "Entidad sin razón social"
    periodo_act = st.session_state.get("periodo_fiscal", "30 de septiembre de 2026")

    if len(rnc_banco) not in (9, 11):
        st.info("Selecciona o valida un RNC (9 dígitos) o Cédula/RNC (11 dígitos) en la barra lateral para administrar el banco y los estados.")
    else:
        if not st.session_state.get("cambios_guardados_para_informe", False):
            st.warning("Hay ediciones o cambios pendientes de guardar antes de emitir matrices e informe.")
            if st.button("✅ Guardar y Confirmar Expediente Ahora", type="primary"):
                autoguardar_ahora("CONFIRMAR_PRE_MATRIZ", "Expediente guardado y confirmado para matrices e informe.")
                st.session_state["cambios_guardados_para_informe"] = True
                st.rerun()
        else:
            st.success("✅ Expediente guardado y sincronizado en BD. Matrices e informe listos para generar.")

        # Selector explícito: Solo Período Actual vs. Comparativo Multi-Período
        modo_sel = st.radio(
            "Tipo de presentación de Estados Financieros",
            options=["Solo Período Actual", "Comparativo Multi-Período (Varios Años/Períodos)"],
            index=1 if st.session_state.get("modo_comparativo_eeff", False) else 0,
            horizontal=True,
        )
        st.session_state["modo_comparativo_eeff"] = (modo_sel == "Comparativo Multi-Período (Varios Años/Períodos)")

        periodos_disp = [p["periodo_fiscal"] for p in listar_periodos_entidad(rnc_banco)]
        if periodo_act and periodo_act not in periodos_disp:
            periodos_disp = [periodo_act] + periodos_disp

        df_comp_esf = pd.DataFrame()
        df_comp_er = pd.DataFrame()

        if st.session_state["modo_comparativo_eeff"]:
            per_comp_sel = st.multiselect(
                "Selecciona los años / períodos a comparar (de más reciente a anterior)",
                options=periodos_disp,
                default=periodos_disp[:2] if len(periodos_disp) >= 2 else periodos_disp,
            )
            if per_comp_sel:
                df_comp_esf = construir_estado_comparativo_multi_periodo(rnc_banco, per_comp_sel, "SITUACION")
                df_comp_er = construir_estado_comparativo_multi_periodo(rnc_banco, per_comp_sel, "RESULTADOS")
                st.markdown("#### 📊 Estado de Situación Comparativo")
                st.dataframe(df_comp_esf, use_container_width=True, hide_index=True)
                st.markdown("#### 📈 Estado de Resultados Comparativo")
                st.dataframe(df_comp_er, use_container_width=True, hide_index=True)
            else:
                st.info("Selecciona al menos un período para armar el comparativo.")
        else:
            st.markdown(f"#### 📄 Estados del Período Actual (`{periodo_act}`)")
            st.dataframe(st.session_state.get("estado_situacion", _df_esf_vacio()), use_container_width=True, hide_index=True)
            st.dataframe(st.session_state.get("estado_resultados", _df_er_vacio()), use_container_width=True, hide_index=True)

        # Banco histórico multi-período por empresa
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
                        st.session_state["estado_situacion"] = pd.DataFrame(datos_base.get("estado_situacion", [])) if datos_base.get("estado_situacion") else _df_esf_vacio()
                        st.session_state["estado_resultados"] = pd.DataFrame(datos_base.get("estado_resultados", [])) if datos_base.get("estado_resultados") else _df_er_vacio()
                        st.session_state["flujo_efectivo"] = pd.DataFrame(datos_base.get("flujo_efectivo", []))
                        st.session_state["estado_capital"] = pd.DataFrame(datos_base.get("estado_capital", []))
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
                            st.session_state["flujo_efectivo"] = pd.DataFrame()
                            st.session_state["estado_capital"] = pd.DataFrame()
                        st.rerun()

        informe_texto = (
            f"INFORME FINANCIERO / AUDITORÍA (NIIF / NIA - REPÚBLICA DOMINICANA)\n"
            f"Modalidad: {modo_sel}\n"
            f"Entidad: {razon_banco} | RNC/Cédula: {rnc_banco} | Período Actual: {periodo_act}\n"
            f"Auditor CPA: {st.session_state.get('cpa_nombre', '')} | Exequátur: {st.session_state.get('cpa_exequatur', '')} | ICPARD: {st.session_state.get('cpa_icpard', '')}\n"
            f"Observaciones: {st.session_state.get('notas_expediente', '') or 'Sin observaciones adicionales.'}"
        )
        st.text_area("Vista previa del informe consolidado", value=informe_texto, height=120)

        col_exp1, col_exp2 = st.columns(2)
        with col_exp1:
            excel_bytes = generar_excel_completo(
                id_fiscal=rnc_banco,
                razon_social=razon_banco,
                periodo_actual=periodo_act,
                modo_comparativo=st.session_state["modo_comparativo_eeff"],
                df_esf=st.session_state.get("estado_situacion", _df_esf_vacio()),
                df_er=st.session_state.get("estado_resultados", _df_er_vacio()),
                df_flujo=st.session_state.get("flujo_efectivo", pd.DataFrame()),
                df_capital=st.session_state.get("estado_capital", pd.DataFrame()),
                df_comp_esf=df_comp_esf,
                df_comp_er=df_comp_er,
            )
            st.download_button(
                label="📥 Descargar Matrices + Banco (.xlsx)",
                data=excel_bytes,
                file_name=f"eeff_matrices_{rnc_banco}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
        with col_exp2:
            st.download_button(
                label="📄 Descargar Informe (.txt)",
                data=informe_texto.encode("utf-8"),
                file_name=f"informe_{rnc_banco}_{periodo_act}.txt",
                mime="text/plain",
                use_container_width=True,
            )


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
# 10. AUTOGUARDADO AL FINAL DE CADA CICLO DE RENDERIZADO
# ==============================================================================
autoguardar_ahora()
