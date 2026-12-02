from functools import wraps
from pathlib import Path
import sqlite3
import pandas as pd
import streamlit as st

# ==============================================================================
# 1. BASE DE DATOS Y GUARDIÁN DE FUNCIONES (SIN ERRORES DE TABLA INEXISTENTE)
# ==============================================================================
BASE_DIR = Path(__file__).resolve().parent
DB_FILE = BASE_DIR / "basa_ir2_enterprise.db"

CUENTAS_CONTABLES_NOTAS_AUTO = {
    "1101": (
        "Efectivo y Equivalentes de Efectivo",
        "Nota de Efectivo y Equivalentes de Efectivo",
    ),
    "1102": (
        "Cuentas y Documentos por Cobrar",
        "Nota de Cuentas y Documentos por Cobrar",
    ),
    "1103": ("Inventarios", "Nota de Inventarios"),
    "1201": (
        "Propiedad, Planta y Equipo",
        "Nota de Propiedad, Planta y Equipo y Depreciación Acumulada",
    ),
    "1202": (
        "Depreciación Acumulada",
        "Nota de Propiedad, Planta y Equipo y Depreciación Acumulada",
    ),
    "2101": (
        "Cuentas por Pagar Proveedores",
        "Nota de Cuentas por Pagar y Obligaciones Corrientes",
    ),
    "2102": (
        "Impuestos y Retenciones por Pagar",
        "Nota de Obligaciones Fiscales y Retenciones por Pagar",
    ),
    "2201": (
        "Préstamos y Obligaciones Financieras",
        "Nota de Préstamos y Obligaciones Financieras",
    ),
    "3101": ("Capital Social", "Nota de Patrimonio y Capital Social"),
    "4101": ("Ingresos Operacionales", "Nota de Ingresos Operacionales"),
    "5101": ("Costos y Gastos Operativos", "Nota de Costos y Gastos Operativos"),
}


def conectar_bd(db_path: Path = DB_FILE) -> sqlite3.Connection:
  db_path.parent.mkdir(parents=True, exist_ok=True)
  conn = sqlite3.connect(str(db_path), timeout=30, check_same_thread=False)
  conn.row_factory = sqlite3.Row
  return conn


def inicializar_todas_las_tablas(conn: sqlite3.Connection | None = None) -> None:
  cerrar_local = False
  if conn is None:
    conn = conectar_bd()
    cerrar_local = True
  try:
    cur = conn.cursor()
    cur.execute("""
            CREATE TABLE IF NOT EXISTS funciones_aprobadas_guardian (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre_funcion TEXT NOT NULL UNIQUE,
                modulo TEXT DEFAULT 'IR2_ENTERPRISE',
                estado TEXT DEFAULT 'APROBADA',
                fecha_registro TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
    cur.execute("""
            CREATE TABLE IF NOT EXISTS auxiliares_detalle (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                codigo_cuenta TEXT NOT NULL,
                nombre_cuenta TEXT NOT NULL,
                modulo_origen TEXT NOT NULL DEFAULT 'AUX_GENERAL',
                referencia_doc TEXT DEFAULT '',
                descripcion TEXT DEFAULT '',
                debito REAL NOT NULL DEFAULT 0.0,
                credito REAL NOT NULL DEFAULT 0.0,
                saldo REAL NOT NULL DEFAULT 0.0,
                incluir_en_impresion INTEGER NOT NULL DEFAULT 1,
                convertir_en_nota INTEGER NOT NULL DEFAULT 0,
                numero_nota_asignada TEXT DEFAULT '',
                titulo_nota_asignada TEXT DEFAULT '',
                actualizado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
    cur.execute("""
            CREATE TABLE IF NOT EXISTS notas_financieras_autonomas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                numero_nota INTEGER NOT NULL UNIQUE,
                codigo_nota TEXT NOT NULL,
                titulo_nota TEXT NOT NULL,
                cuentas_vinculadas TEXT NOT NULL,
                total_debito REAL NOT NULL DEFAULT 0.0,
                total_credito REAL NOT NULL DEFAULT 0.0,
                saldo_neto REAL NOT NULL DEFAULT 0.0,
                conciliado INTEGER NOT NULL DEFAULT 0,
                diferencia REAL NOT NULL DEFAULT 0.0,
                actualizado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
    conn.commit()
  finally:
    if cerrar_local:
      conn.close()


# Inicializa de inmediato al importar/cargar el archivo
inicializar_todas_las_tablas()


def registrar_y_proteger_funcion_aprobada(func=None, *, modulo: str = "IR2"):
  """Decorador seguro: crea la tabla si no existe y registra la función sin bloquear."""

  def _decorador(f):
    try:
      with conectar_bd() as conn:
        inicializar_todas_las_tablas(conn)
        conn.execute(
            """
                    INSERT OR IGNORE INTO funciones_aprobadas_guardian (nombre_funcion, modulo)
                    VALUES (?, ?)
                    """,
            (f.__name__, modulo),
        )
        conn.commit()
    except sqlite3.Error as exc:
      print(
          f"[Guardián Aviso] No se pudo registrar '{f.__name__}' en"
          f" funciones_aprobadas_guardian: {exc}"
      )

    @wraps(f)
    def _envoltura(*args, **kwargs):
      try:
        inicializar_todas_las_tablas()
      except sqlite3.Error:
        pass
      return f(*args, **kwargs)

    return _envoltura

  if callable(func):
    return _decorador(func)
  return _decorador


# ==============================================================================
# 2. MOTOR DE VALIDACIÓN, CONCILIACIÓN Y NOTAS AUTÓNOMAS EN TIEMPO REAL
# ==============================================================================
def _obtener_siguiente_numero_nota(cur: sqlite3.Cursor) -> int:
  fila = cur.execute(
      "SELECT COALESCE(MAX(numero_nota), 0) + 1 FROM notas_financieras_autonomas"
  ).fetchone()
  return int(fila[0]) if fila and fila[0] is not None else 1


def _construir_titulo_nota(
    codigo_cuenta: str, nombre_cuenta: str, modulo_origen: str
) -> str:
  pref4 = str(codigo_cuenta or "").strip()[:4]
  if pref4 in CUENTAS_CONTABLES_NOTAS_AUTO:
    return CUENTAS_CONTABLES_NOTAS_AUTO[pref4][1]
  base = (nombre_cuenta or modulo_origen or "Detalle Contable").strip()
  return f"Nota de {base}"


@registrar_y_proteger_funcion_aprobada(modulo="IR2_CONCILIACION_NOTAS")
def ejecutar_validacion_y_notas_en_tiempo_real(
    df_control: pd.DataFrame | None = None,
    habilitar_notas_auto: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
  """
    Valida y concilia auxiliares en tiempo real, asigna números y títulos de notas
    de forma autónoma y construye las líneas del estado financiero con referencias.
    """
  with conectar_bd() as conn:
    inicializar_todas_las_tablas(conn)
    cur = conn.cursor()

    df_aux = pd.read_sql_query(
        "SELECT * FROM auxiliares_detalle ORDER BY codigo_cuenta, id", conn
    )
    df_notas_prev = pd.read_sql_query(
        "SELECT * FROM notas_financieras_autonomas ORDER BY numero_nota", conn
    )

    if df_aux.empty:
      return df_aux, df_notas_prev, pd.DataFrame()

    df_aux["debito"] = pd.to_numeric(df_aux["debito"], errors="coerce").fillna(
        0.0
    )
    df_aux["credito"] = pd.to_numeric(df_aux["credito"], errors="coerce").fillna(
        0.0
    )
    df_aux["saldo"] = df_aux["debito"] - df_aux["credito"]

    mapa_notas = {
        str(r["titulo_nota"]): int(r["numero_nota"])
        for _, r in df_notas_prev.iterrows()
    }

    for idx, fila in df_aux.iterrows():
      cod = str(fila["codigo_cuenta"] or "").strip()
      pref4 = cod[:4]
      conv = int(fila["convertir_en_nota"] or 0)

      if conv == 0 and habilitar_notas_auto and pref4 in CUENTAS_CONTABLES_NOTAS_AUTO:
        conv = 1

      if conv == 1:
        titulo = (str(fila["titulo_nota_asignada"] or "")).strip()
        if not titulo:
          titulo = _construir_titulo_nota(
              cod,
              str(fila["nombre_cuenta"] or ""),
              str(fila["modulo_origen"] or ""),
          )
        if titulo not in mapa_notas:
          num_nota = _obtener_siguiente_numero_nota(cur)
          mapa_notas[titulo] = num_nota
          cur.execute(
              """
                        INSERT INTO notas_financieras_autonomas
                            (numero_nota, codigo_nota, titulo_nota, cuentas_vinculadas)
                        VALUES (?, ?, ?, ?)
                        """,
              (num_nota, f"NOTA-{num_nota:02d}", titulo, cod),
          )
        else:
          num_nota = mapa_notas[titulo]
          # Actualiza cuentas vinculadas si se suma una cuenta nueva a la misma nota
          actual_vin = cur.execute(
              "SELECT cuentas_vinculadas FROM notas_financieras_autonomas WHERE"
              " numero_nota = ?",
              (num_nota,),
          ).fetchone()
          if actual_vin:
            cuentas_set = {
                c.strip()
                for c in str(actual_vin["cuentas_vinculadas"]).split(",")
                if c.strip()
            }
            if cod and cod not in cuentas_set:
              cuentas_set.add(cod)
              cur.execute(
                  """
                                UPDATE notas_financieras_autonomas
                                SET cuentas_vinculadas = ?, actualizado_en = CURRENT_TIMESTAMP
                                WHERE numero_nota = ?
                                """,
                  (", ".join(sorted(cuentas_set)), num_nota),
              )

        etiqueta_nota = f"Nota {num_nota}"
      else:
        etiqueta_nota = ""
        titulo = ""

      cur.execute(
          """
                UPDATE auxiliares_detalle
                SET saldo = ?, convertir_en_nota = ?, numero_nota_asignada = ?,
                    titulo_nota_asignada = ?, actualizado_en = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
          (
              float(df_aux.at[idx, "saldo"]),
              int(conv),
              etiqueta_nota,
              titulo,
              int(fila["id"]),
          ),
      )

    conn.commit()

    df_aux_actual = pd.read_sql_query(
        "SELECT * FROM auxiliares_detalle ORDER BY codigo_cuenta, id", conn
    )

    resumen = df_aux_actual.groupby(
        ["codigo_cuenta", "nombre_cuenta"], as_index=False
    ).agg(
        total_debito=("debito", "sum"),
        total_credito=("credito", "sum"),
        saldo_auxiliar=("saldo", "sum"),
        notas_asignadas=(
            "numero_nota_asignada",
            lambda s: ", ".join(sorted({str(x) for x in s if str(x).strip()})),
        ),
        incluir_impresion=("incluir_en_impresion", "max"),
    )

    if (
        df_control is not None
        and not df_control.empty
        and {"codigo_cuenta", "saldo_control"}.issubset(df_control.columns)
    ):
      resumen = resumen.merge(
          df_control[["codigo_cuenta", "saldo_control"]],
          on="codigo_cuenta",
          how="left",
      )
      resumen["saldo_control"] = resumen["saldo_control"].fillna(
          resumen["saldo_auxiliar"]
      )
    else:
      resumen["saldo_control"] = resumen["saldo_auxiliar"]

    resumen["diferencia"] = resumen["saldo_auxiliar"] - resumen["saldo_control"]
    resumen["estado_conciliacion"] = resumen["diferencia"].apply(
        lambda d: "CONCILIADO" if abs(float(d)) < 0.01 else "PENDIENTE CONCILIAR"
    )
    resumen["linea_estado_financiero"] = resumen.apply(
        lambda r: (
            f"{r['nombre_cuenta']} ({r['notas_asignadas']})"
            if r["notas_asignadas"]
            else r["nombre_cuenta"]
        ),
        axis=1,
    )

    # Sincronizar totales de cada nota
    for _, r in resumen[resumen["notas_asignadas"] != ""].iterrows():
      conc_flag = 1 if r["estado_conciliacion"] == "CONCILIADO" else 0
      for etiqueta in [
          x.strip() for x in str(r["notas_asignadas"]).split(",") if x.strip()
      ]:
        num_txt = etiqueta.replace("Nota", "").strip()
        if num_txt.isdigit():
          n_int = int(num_txt)
          sub = df_aux_actual[
              df_aux_actual["numero_nota_asignada"] == etiqueta
          ]
          cur.execute(
              """
                        UPDATE notas_financieras_autonomas
                        SET total_debito = ?, total_credito = ?, saldo_neto = ?,
                            conciliado = ?, diferencia = ?, actualizado_en = CURRENT_TIMESTAMP
                        WHERE numero_nota = ?
                        """,
              (
                  float(sub["debito"].sum()),
                  float(sub["credito"].sum()),
                  float(sub["saldo"].sum()),
                  conc_flag,
                  float(r["diferencia"]),
                  n_int,
              ),
          )
    conn.commit()

    df_notas_final = pd.read_sql_query(
        "SELECT * FROM notas_financieras_autonomas ORDER BY numero_nota", conn
    )
    return df_aux_actual, df_notas_final, resumen


# ==============================================================================
# 3. INTERFAZ COMPLETA EN STREAMLIT (MODO CLARO / ENTERPRISE)
# ==============================================================================
@registrar_y_proteger_funcion_aprobada(modulo="IR2_UI")
def render_sistema_ir2_completo(df_control_externo: pd.DataFrame | None = None):
  st.markdown(
      """
        <style>
        .stApp { background-color: #f8fafc; color: #0f172a; }
        .block-container { padding-top: 1.5rem; }
        </style>
        """,
      unsafe_allow_html=True,
  )

  st.subheader(
      "BASA Enterprise — Auxiliares, Conciliación en Línea y Notas a los"
      " Estados Financieros"
  )

  col1, col2, col3 = st.columns([2, 2, 1])
  with col1:
    notas_auto = st.toggle(
        "Habilitar notas automáticas a cuentas contables elegibles",
        value=True,
    )
  with col2:
    vista_salida = st.selectbox(
        "Presentación / Impresión",
        [
            "Estado General + Notas Autónomas",
            "Auxiliares Independientes / Impresión",
            "Solo Notas a los Estados Financieros",
        ],
    )
  with col3:
    if st.button("Refrescar y Validar", use_container_width=True):
      st.rerun()

  # Alta individual de auxiliar
  with st.expander("Agregar nuevo registro auxiliar", expanded=False):
    with st.form("form_alta_auxiliar_ir2", clear_on_submit=True):
      c1, c2, c3 = st.columns(3)
      with c1:
        codigo = st.text_input("Código de cuenta", placeholder="Ej. 1102.01")
        nombre = st.text_input(
            "Nombre de cuenta", placeholder="Ej. Cuentas por Cobrar"
        )
      with c2:
        modulo_aux = st.text_input("Módulo auxiliar", value="AUX_GENERAL")
        ref_doc = st.text_input(
            "Referencia / Documento", placeholder="Ej. FAC-001"
        )
      with c3:
        debito = st.number_input("Débito", min_value=0.0, step=100.0)
        credito = st.number_input("Crédito", min_value=0.0, step=100.0)

      d1, d2, d3 = st.columns(3)
      with d1:
        detalle = st.text_input("Descripción", placeholder="Detalle de partida")
      with d2:
        chk_imp = st.checkbox("Incluir en presentación / impresión", value=True)
      with d3:
        chk_nota = st.checkbox("Convertir en Nota Autónoma", value=False)

      if st.form_submit_button("Guardar y Validar"):
        if codigo.strip() and nombre.strip():
          with conectar_bd() as conn:
            inicializar_todas_las_tablas(conn)
            conn.execute(
                """
                            INSERT INTO auxiliares_detalle
                                (codigo_cuenta, nombre_cuenta, modulo_origen, referencia_doc,
                                 descripcion, debito, credito, saldo, incluir_en_impresion, convertir_en_nota)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                (
                    codigo.strip(),
                    nombre.strip(),
                    modulo_aux.strip(),
                    ref_doc.strip(),
                    detalle.strip(),
                    float(debito),
                    float(credito),
                    float(debito) - float(credito),
                    1 if chk_imp else 0,
                    1 if chk_nota else 0,
                ),
            )
            conn.commit()
          st.success("Registro guardado y revalidado.")
          st.rerun()
        else:
          st.warning("Completa el código y el nombre de la cuenta.")

  df_aux, df_notas, df_resumen = ejecutar_validacion_y_notas_en_tiempo_real(
      df_control=df_control_externo,
      habilitar_notas_auto=notas_auto,
  )

  if df_aux.empty:
    st.info(
        "No hay auxiliares registrados todavía. Agrega un registro para iniciar"
        " la conciliación en línea."
    )
    return

  # Edición, agregación o borrado en línea cuando se requiera ajustar
  st.markdown("#### 1. Validación y Edición en Línea de Auxiliares")
  df_edit = df_aux.copy()
  df_edit["borrar"] = False
  df_edit["incluir_en_impresion"] = df_edit["incluir_en_impresion"].astype(bool)
  df_edit["convertir_en_nota"] = df_edit["convertir_en_nota"].astype(bool)

  tabla_editada = st.data_editor(
      df_edit,
      use_container_width=True,
      hide_index=True,
      column_config={
          "id": st.column_config.NumberColumn("ID", disabled=True),
          "saldo": st.column_config.NumberColumn(
              "Saldo", format="%.2f", disabled=True
          ),
          "numero_nota_asignada": st.column_config.TextColumn(
              "Nota", disabled=True
          ),
          "titulo_nota_asignada": st.column_config.TextColumn(
              "Título Nota", disabled=True
          ),
          "incluir_en_impresion": st.column_config.CheckboxColumn("Imprimir"),
          "convertir_en_nota": st.column_config.CheckboxColumn("Nota"),
          "borrar": st.column_config.CheckboxColumn("Borrar"),
      },
      key="editor_auxiliares_ir2_full",
  )

  if st.button("Guardar Cambios y Conciliar", type="primary"):
    with conectar_bd() as conn:
      inicializar_todas_las_tablas(conn)
      cur = conn.cursor()
      for _, r in tabla_editada.iterrows():
        rid = int(r["id"])
        if bool(r["borrar"]):
          cur.execute("DELETE FROM auxiliares_detalle WHERE id = ?", (rid,))
        else:
          nuevo_saldo = float(r["debito"]) - float(r["credito"])
          cur.execute(
              """
                        UPDATE auxiliares_detalle
                        SET codigo_cuenta = ?, nombre_cuenta = ?, modulo_origen = ?,
                            referencia_doc = ?, descripcion = ?, debito = ?, credito = ?,
                            saldo = ?, incluir_en_impresion = ?, convertir_en_nota = ?,
                            actualizado_en = CURRENT_TIMESTAMP
                        WHERE id = ?
                        """,
              (
                  str(r["codigo_cuenta"]).strip(),
                  str(r["nombre_cuenta"]).strip(),
                  str(r["modulo_origen"]).strip(),
                  str(r["referencia_doc"] or "").strip(),
                  str(r["descripcion"] or "").strip(),
                  float(r["debito"]),
                  float(r["credito"]),
                  nuevo_saldo,
                  1 if bool(r["incluir_en_impresion"]) else 0,
                  1 if bool(r["convertir_en_nota"]) else 0,
                  rid,
              ),
          )
      conn.commit()
    st.success("Cambios guardados y validados en tiempo real.")
    st.rerun()

  # Conciliación por cuenta
  st.markdown("#### 2. Conciliación en Línea por Cuenta")
  st.dataframe(df_resumen, use_container_width=True, hide_index=True)

  # Salida según modo elegido
  if vista_salida in (
      "Estado General + Notas Autónomas",
      "Auxiliares Independientes / Impresión",
  ):
    st.markdown("#### 3. Estado / Auxiliares para Presentación e Impresión")
    df_imp = df_resumen[df_resumen["incluir_impresion"] == 1][
        [
            "codigo_cuenta",
            "linea_estado_financiero",
            "total_debito",
            "total_credito",
            "saldo_auxiliar",
            "saldo_control",
            "diferencia",
            "estado_conciliacion",
        ]
    ]
    st.dataframe(df_imp, use_container_width=True, hide_index=True)

  if vista_salida in (
      "Estado General + Notas Autónomas",
      "Solo Notas a los Estados Financieros",
  ):
    st.markdown("#### 4. Notas Asignadas Automáticamente a los Estados")
    if not df_notas.empty:
      st.dataframe(df_notas, use_container_width=True, hide_index=True)
      for _, nota in df_notas.iterrows():
        with st.expander(
            f"{nota['codigo_nota']} — {nota['titulo_nota']} | Saldo Neto:"
            f" {float(nota['saldo_neto']):,.2f}"
        ):
          etiqueta = f"Nota {int(nota['numero_nota'])}"
          sub_det = df_aux[df_aux["numero_nota_asignada"] == etiqueta][
              [
                  "codigo_cuenta",
                  "nombre_cuenta",
                  "referencia_doc",
                  "descripcion",
                  "debito",
                  "credito",
                  "saldo",
              ]
          ]
          st.dataframe(sub_det, use_container_width=True, hide_index=True)
    else:
      st.info("No hay notas asignadas bajo la configuración actual.")


if __name__ == "__main__":
  render_sistema_ir2_completo()
