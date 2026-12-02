from datetime import datetime
from pathlib import Path
import sqlite3
import pandas as pd
import streamlit as st

BASE_DIR = Path(__file__).resolve().parent
DB_PATH_NIIF = str(BASE_DIR / "auditoria_ir2_enterprise_rd.db")

CUENTAS_NIIF_CATALOGO = [
    # --- ACTIVO CORRIENTE ---
    (
        "1101",
        "Efectivo y Equivalentes al Efectivo",
        "Estado de Situación Financiera",
        "Activo Corriente",
        True,
        "NIC 7 / NIIF 7",
        True,
        "Auxiliar de Bancos, Cajas Chicas y Conciliaciones Bancarias",
        (
            "Desglose por moneda, bancos, restricciones de uso y equivalentes a"
            " corto plazo (< 3 meses)."
        ),
        2770653.65,
    ),
    (
        "1102",
        "Inversiones Financieras a Corto Plazo",
        "Estado de Situación Financiera",
        "Activo Corriente",
        True,
        "NIIF 9 / NIIF 7 / NIIF 13",
        True,
        "Auxiliar de Portafolio de Inversiones y Títulos Valores",
        (
            "Clasificación (costo amortizado, valor razonable), tasas de"
            " interés, vencimientos y jerarquía de valor razonable."
        ),
        0.00,
    ),
    (
        "1103",
        "Cuentas por Cobrar Comerciales (Clientes)",
        "Estado de Situación Financiera",
        "Activo Corriente",
        True,
        "NIIF 9 / NIIF 15 / NIIF 7",
        True,
        "Auxiliar de Clientes y Antigüedad de Saldos (Aging)",
        (
            "Desglose por cliente, análisis de vencimiento, deterioro acumulado"
            " (pérdidas crediticias esperadas) y riesgo de crédito."
        ),
        2326629.77,
    ),
    (
        "1104",
        "Cuentas por Cobrar a Partes Relacionadas",
        "Estado de Situación Financiera",
        "Activo Corriente",
        True,
        "NIC 24",
        True,
        "Auxiliar por Empresa Relacionada / Accionista",
        (
            "Naturaleza de la relación, montos de transacciones, plazos, tasas de"
            " interés y garantías."
        ),
        0.00,
    ),
    (
        "1105",
        "Otras Cuentas por Cobrar (Empleados, Deudores Varios)",
        "Estado de Situación Financiera",
        "Activo Corriente",
        True,
        "NIIF 9 / NIC 1",
        True,
        "Auxiliar de Deudores Diversos y Préstamos a Empleados",
        (
            "Detalle de conceptos significativos, anticipos a proveedores y"
            " provisiones por incobrabilidad."
        ),
        0.00,
    ),
    (
        "1106",
        "Impuestos por Recuperar / Saldos a Favor",
        "Estado de Situación Financiera",
        "Activo Corriente",
        True,
        "NIC 12 / NIC 1",
        True,
        "Auxiliar Fiscal de IVA, Retenciones y Pagos a Cuenta",
        (
            "Desglose por tipo de impuesto (IVA, ISR, aranceles) y periodos"
            " fiscales pendientes de compensación o devolución."
        ),
        1094623.05,
    ),
    (
        "1107",
        "Inventarios (Materia Prima, En Proceso, Terminado)",
        "Estado de Situación Financiera",
        "Activo Corriente",
        True,
        "NIC 2",
        True,
        "Kardex / Auxiliar de Almacén por Ítem y Lote",
        (
            "Políticas de valuación (PEPS, Promedio Ponderado), desglose por"
            " categoría, deterioro por obsolescencia e inventarios pignorados."
        ),
        0.00,
    ),
    (
        "1108",
        "Activos Biológicos Corrientes",
        "Estado de Situación Financiera",
        "Activo Corriente",
        True,
        "NIC 41",
        True,
        "Auxiliar Agropecuario / Inventario Biológico",
        (
            "Descripción física, métodos de valoración a valor razonable menos"
            " costos de venta y conciliación de cambios."
        ),
        0.00,
    ),
    (
        "1109",
        "Gastos Pagados por Anticipado",
        "Estado de Situación Financiera",
        "Activo Corriente",
        True,
        "NIC 1",
        True,
        "Auxiliar de Amortización de Seguros y Suscripciones",
        (
            "Detalle de pólizas de seguros, alquileres anticipados y calendario"
            " de devengo a resultados."
        ),
        164099.68,
    ),
    (
        "1110",
        "Activos No Corrientes Mantenidos para la Venta",
        "Estado de Situación Financiera",
        "Activo Corriente",
        True,
        "NIIF 5",
        True,
        "Auxiliar de Activos en Proceso de Desapropiación",
        (
            "Descripción del activo, hechos y circunstancias de la venta"
            " esperada, y pérdidas por deterioro reconocidas."
        ),
        0.00,
    ),
    # --- ACTIVO NO CORRIENTE ---
    (
        "1201",
        "Propiedades, Planta y Equipo (Activos Fijos)",
        "Estado de Situación Financiera",
        "Activo No Corriente",
        True,
        "NIC 16 / NIC 36",
        True,
        "Auxiliar de Activos Fijos (Placa, Costo, Depreciación)",
        (
            "Cuadro de movimiento (adiciones, bajas, depreciación, deterioro),"
            " vidas útiles, métodos de depreciación y activos en garantía."
        ),
        62099.64,
    ),
    (
        "1202",
        "Propiedades de Inversión",
        "Estado de Situación Financiera",
        "Activo No Corriente",
        True,
        "NIC 40",
        True,
        "Auxiliar de Inmuebles en Arrendamiento / Plusvalía",
        (
            "Modelo aplicado (costo o valor razonable), ingresos por alquileres,"
            " gastos operativos directos y tasaciones."
        ),
        0.00,
    ),
    (
        "1203",
        "Activos Intangibles y Plusvalía (Goodwill)",
        "Estado de Situación Financiera",
        "Activo No Corriente",
        True,
        "NIC 38 / NIIF 3 / NIC 36",
        True,
        "Auxiliar de Licencias, Software, Marcas y Amortización",
        (
            "Vidas útiles (finitas o indefinidas), cuadro de movimientos,"
            " pruebas de deterioro del Goodwill y gastos de I+D."
        ),
        0.00,
    ),
    (
        "1204",
        "Activos por Derecho de Uso (Arrendamientos)",
        "Estado de Situación Financiera",
        "Activo No Corriente",
        True,
        "NIIF 16",
        True,
        "Auxiliar de Contratos de Arrendamiento (Leasing)",
        (
            "Desglose por clase de activo subyacente, depreciación del derecho"
            " de uso y adiciones del periodo."
        ),
        0.00,
    ),
    (
        "1205",
        "Inversiones en Asociadas y Negocios Conjuntos",
        "Estado de Situación Financiera",
        "Activo No Corriente",
        True,
        "NIC 28 / NIIF 12",
        True,
        "Auxiliar de Participaciones Patrimoniales",
        (
            "Nombre de la entidad, porcentaje de participación, país,"
            " información financiera resumida y método de participación."
        ),
        0.00,
    ),
    (
        "1206",
        "Activos por Impuestos Diferidos",
        "Estado de Situación Financiera",
        "Activo No Corriente",
        True,
        "NIC 12",
        True,
        "Auxiliar de Diferencias Temporarias Deducibles",
        (
            "Origen de las diferencias temporarias, pérdidas fiscales"
            " arrastrables y evidencia de recuperación futura."
        ),
        0.00,
    ),
    (
        "1207",
        "Instrumentos Financieros Derivados (Activo)",
        "Estado de Situación Financiera",
        "Activo No Corriente",
        True,
        "NIIF 9 / NIIF 7",
        True,
        "Auxiliar de Contratos Forward, Swaps y Opciones",
        (
            "Naturaleza de los derivados, contabilidad de coberturas, valor"
            " nocional y valor razonable."
        ),
        0.00,
    ),
    # --- PASIVO CORRIENTE ---
    (
        "2101",
        "Obligaciones Financieras y Préstamos a Corto Plazo",
        "Estado de Situación Financiera",
        "Pasivo Corriente",
        True,
        "NIIF 9 / NIIF 7 / NIC 7",
        True,
        "Auxiliar de Préstamos Bancarios y Tablas de Amortización",
        (
            "Entidad financiera, tasas de interés, vencimientos, garantías"
            " otorgadas y conciliación de flujos de financiamiento."
        ),
        217274.50,
    ),
    (
        "2102",
        "Cuentas por Pagar Comerciales (Proveedores)",
        "Estado de Situación Financiera",
        "Pasivo Corriente",
        True,
        "NIIF 9 / NIIF 7",
        True,
        "Auxiliar de Proveedores y Antigüedad de Saldos",
        (
            "Desglose de proveedores locales y del exterior, plazos promedio de"
            " pago y riesgo de liquidez."
        ),
        34386.37,
    ),
    (
        "2103",
        "Cuentas por Pagar a Partes Relacionadas",
        "Estado de Situación Financiera",
        "Pasivo Corriente",
        True,
        "NIC 24",
        True,
        "Auxiliar por Empresa Relacionada / Casa Matriz",
        (
            "Saldos pendientes, términos, condiciones y naturaleza de las"
            " operaciones intercompañía."
        ),
        10335901.61,
    ),
    (
        "2104",
        "Beneficios a los Empleados por Pagar (Nómina)",
        "Estado de Situación Financiera",
        "Pasivo Corriente",
        True,
        "NIC 19",
        True,
        "Auxiliar de Nómina, Vacaciones, Bonos y Cargas Sociales",
        (
            "Desglose de sueldos, aguinaldos, vacaciones acumuladas y aportes"
            " patronales pendientes."
        ),
        0.00,
    ),
    (
        "2105",
        "Impuestos por Pagar (Corrientes)",
        "Estado de Situación Financiera",
        "Pasivo Corriente",
        True,
        "NIC 12 / NIC 1",
        True,
        "Auxiliar de Impuestos por Pagar y Retenciones",
        (
            "Desglose de Impuesto sobre la Renta, IVA por pagar, retenciones en"
            " la fuente e impuestos municipales."
        ),
        348026.70,
    ),
    (
        "2106",
        "Pasivos por Contratos (Ingresos Diferidos / Anticipos)",
        "Estado de Situación Financiera",
        "Pasivo Corriente",
        True,
        "NIIF 15",
        True,
        "Auxiliar de Anticipos de Clientes y Obligaciones de Desempeño",
        (
            "Saldo inicial y final de pasivos de contratos, e ingresos"
            " reconocidos en el periodo provenientes de saldos iniciales."
        ),
        0.00,
    ),
    (
        "2107",
        "Provisiones a Corto Plazo",
        "Estado de Situación Financiera",
        "Pasivo Corriente",
        True,
        "NIC 37",
        True,
        "Auxiliar de Provisiones (Garantías, Litigios, Reestructuración)",
        (
            "Movimiento de la provisión (saldo inicial, adiciones, usos,"
            " reversiones), naturaleza de la obligación e incertidumbres."
        ),
        0.00,
    ),
    # --- PASIVO NO CORRIENTE ---
    (
        "2201",
        "Préstamos y Bonos Emitidos a Largo Plazo",
        "Estado de Situación Financiera",
        "Pasivo No Corriente",
        True,
        "NIIF 9 / NIIF 7 / NIC 7",
        True,
        "Auxiliar de Deuda a Largo Plazo y Covenants",
        (
            "Cronograma de vencimientos futuros, tasas efectivas, cumplimiento"
            " de covenants financieros y garantías."
        ),
        0.00,
    ),
    (
        "2202",
        "Pasivos por Arrendamientos a Largo Plazo",
        "Estado de Situación Financiera",
        "Pasivo No Corriente",
        True,
        "NIIF 16",
        True,
        "Auxiliar de Pasivos por Leasing (Valor Presente)",
        (
            "Análisis de vencimientos de pagos futuros mínimos, tasa"
            " incremental de endeudamiento y salidas de efectivo totales."
        ),
        0.00,
    ),
    (
        "2203",
        "Beneficios Post-Empleo y Pensiones (Largo Plazo)",
        "Estado de Situación Financiera",
        "Pasivo No Corriente",
        True,
        "NIC 19",
        True,
        "Auxiliar de Cálculo Actuarial (Indemnizaciones / Pensiones)",
        (
            "Supuestos actuariales (tasa de descuento, incremento salarial),"
            " conciliación del valor presente de la obligación."
        ),
        0.00,
    ),
    (
        "2204",
        "Pasivos por Impuestos Diferidos",
        "Estado de Situación Financiera",
        "Pasivo No Corriente",
        True,
        "NIC 12",
        True,
        "Auxiliar de Diferencias Temporarias Imponibles",
        (
            "Desglose por tipo de diferencia temporaria (ej. depreciación"
            " acelerada, revaluaciones) y movimiento del periodo."
        ),
        0.00,
    ),
]


def _conn_niif() -> sqlite3.Connection:
  Path(DB_PATH_NIIF).parent.mkdir(parents=True, exist_ok=True)
  conn = sqlite3.connect(DB_PATH_NIIF, timeout=30, check_same_thread=False)
  conn.row_factory = sqlite3.Row
  return conn


def init_tabla_maestra_niif(conn: sqlite3.Connection | None = None) -> None:
  cerrar = False
  if conn is None:
    conn = _conn_niif()
    cerrar = True
  try:
    cur = conn.cursor()
    cur.execute("""
            CREATE TABLE IF NOT EXISTS cuentas_estados_financieros (
                id_cuenta INTEGER PRIMARY KEY AUTOINCREMENT,
                codigo_cuenta VARCHAR(20) NOT NULL UNIQUE,
                nombre_cuenta VARCHAR(150) NOT NULL,
                estado_financiero VARCHAR(50) NOT NULL,
                rubro_principal VARCHAR(50) NOT NULL,
                requiere_nota INTEGER DEFAULT 1,
                norma_niif_aplicable VARCHAR(100) NOT NULL,
                requiere_auxiliar INTEGER DEFAULT 1,
                tipo_auxiliar_requerido VARCHAR(150) NOT NULL,
                descripcion_nota_revelacion TEXT NOT NULL,
                saldo_actual REAL NOT NULL DEFAULT 0.0,
                actualizado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)
    cur.execute("""
            CREATE TABLE IF NOT EXISTS notas_dinamicas_niif (
                codigo_cuenta VARCHAR(20) PRIMARY KEY,
                titulo_nota VARCHAR(200) NOT NULL,
                norma_niif VARCHAR(100) NOT NULL,
                auxiliar_requerido VARCHAR(150) NOT NULL,
                revelacion_requerida TEXT NOT NULL,
                nota_redaccion_cpa TEXT DEFAULT '',
                saldo_cuenta REAL NOT NULL DEFAULT 0.0,
                actualizado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)
    for row in CUENTAS_NIIF_CATALOGO:
      (
          cod,
          nom,
          ef,
          rub,
          req_n,
          norma,
          req_a,
          aux,
          desc_n,
          saldo_ini,
      ) = row
      cur.execute(
          """
                INSERT OR IGNORE INTO cuentas_estados_financieros
                    (codigo_cuenta, nombre_cuenta, estado_financiero, rubro_principal,
                     requiere_nota, norma_niif_aplicable, requiere_auxiliar,
                     tipo_auxiliar_requerido, descripcion_nota_revelacion, saldo_actual)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
          (
              cod,
              nom,
              ef,
              rub,
              1 if req_n else 0,
              norma,
              1 if req_a else 0,
              aux,
              desc_n,
              saldo_ini,
          ),
      )
      cur.execute(
          """
                INSERT OR IGNORE INTO notas_dinamicas_niif
                    (codigo_cuenta, titulo_nota, norma_niif, auxiliar_requerido,
                     revelacion_requerida, nota_redaccion_cpa, saldo_cuenta)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
          (
              cod,
              f"Nota {cod} — {nom}",
              norma,
              aux,
              desc_n,
              (
                  f"Política contable y revelación para {nom} ({norma})."
                  f" Auxiliar requerido: {aux}."
              ),
              saldo_ini,
          ),
      )
    conn.commit()
  finally:
    if cerrar:
      conn.close()


def render_modulo_maestro_niif_y_notas():
  """Módulo dinámico e interactivo de Cuentas NIIF, Auxiliares y Notas."""
  with _conn_niif() as conn:
    init_tabla_maestra_niif(conn)
    df_cat = pd.read_sql_query(
        """
            SELECT id_cuenta, codigo_cuenta, nombre_cuenta, estado_financiero,
                   rubro_principal, requiere_nota, norma_niif_aplicable,
                   requiere_auxiliar, tipo_auxiliar_requerido,
                   descripcion_nota_revelacion, saldo_actual
            FROM cuentas_estados_financieros
            ORDER BY codigo_cuenta
            """,
        conn,
    )
    df_notas = pd.read_sql_query(
        "SELECT * FROM notas_dinamicas_niif ORDER BY codigo_cuenta",
        conn,
    )

  st.header(
      "📘 Catálogo Maestro NIIF / NIC, Auxiliares y Notas Dinámicas (1101–2204)"
  )

  # Filtros interactivos
  col_f1, col_f2, col_f3 = st.columns([2, 2, 1])
  with col_f1:
    rubro_sel = st.selectbox(
        "Filtrar por Rubro Principal",
        options=[
            "Todos",
            "Activo Corriente",
            "Activo No Corriente",
            "Pasivo Corriente",
            "Pasivo No Corriente",
        ],
    )
  with col_f2:
    filtro_txt = st.text_input(
        "Buscar por código, cuenta o norma (ej. NIC 16, NIIF 9, 2103)"
    )
  with col_f3:
    solo_con_saldo = st.checkbox("Solo con saldo <> 0", value=False)

  df_view = df_cat.copy()
  if rubro_sel != "Todos":
    df_view = df_view[df_view["rubro_principal"] == rubro_sel]
  if filtro_txt.strip():
    q = filtro_txt.strip().lower()
    mask = (
        df_view["codigo_cuenta"].str.lower().str.contains(q, na=False)
        | df_view["nombre_cuenta"].str.lower().str.contains(q, na=False)
        | df_view["norma_niif_aplicable"].str.lower().str.contains(q, na=False)
    )
    df_view = df_view[mask]
  if solo_con_saldo:
    df_view = df_view[df_view["saldo_actual"].abs() >= 0.01]

  df_view["requiere_nota"] = df_view["requiere_nota"].astype(bool)
  df_view["requiere_auxiliar"] = df_view["requiere_auxiliar"].astype(bool)

  st.subheader("1. Cuentas y Requisitos Normativos (Editable en Línea)")
  df_edit = st.data_editor(
      df_view,
      num_rows="dynamic",
      use_container_width=True,
      hide_index=True,
      column_config={
          "id_cuenta": st.column_config.NumberColumn("ID", disabled=True),
          "codigo_cuenta": st.column_config.TextColumn("Código"),
          "nombre_cuenta": st.column_config.TextColumn("Nombre de Cuenta"),
          "estado_financiero": st.column_config.TextColumn(
              "Estado Financiero"
          ),
          "rubro_principal": st.column_config.SelectboxColumn(
              "Rubro",
              options=[
                  "Activo Corriente",
                  "Activo No Corriente",
                  "Pasivo Corriente",
                  "Pasivo No Corriente",
              ],
          ),
          "requiere_nota": st.column_config.CheckboxColumn("Req. Nota"),
          "norma_niif_aplicable": st.column_config.TextColumn("Norma NIIF/NIC"),
          "requiere_auxiliar": st.column_config.CheckboxColumn("Req. Auxiliar"),
          "tipo_auxiliar_requerido": st.column_config.TextColumn(
              "Auxiliar Requerido"
          ),
          "descripcion_nota_revelacion": st.column_config.TextColumn(
              "Guía Revelación Nota"
          ),
          "saldo_actual": st.column_config.NumberColumn(
              "Saldo (RD$)", format="%.2f"
          ),
      },
      key="editor_maestro_niif",
  )

  if st.button(
      "💾 Guardar Cambios en Catálogo NIIF y Sincronizar Notas", type="primary"
  ):
    with _conn_niif() as conn:
      cur = conn.cursor()
      for _, r in df_edit.iterrows():
        cod = str(r.get("codigo_cuenta") or "").strip()
        if not cod:
          continue
        nom = str(r.get("nombre_cuenta") or "").strip()
        ef = str(
            r.get("estado_financiero") or "Estado de Situación Financiera"
        ).strip()
        rub = str(r.get("rubro_principal") or "Activo Corriente").strip()
        req_n = 1 if bool(r.get("requiere_nota", True)) else 0
        norma = str(r.get("norma_niif_aplicable") or "NIC 1").strip()
        req_a = 1 if bool(r.get("requiere_auxiliar", True)) else 0
        aux = str(r.get("tipo_auxiliar_requerido") or "Auxiliar General").strip()
        desc_n = str(r.get("descripcion_nota_revelacion") or "").strip()
        saldo_v = float(r.get("saldo_actual") or 0.0)

        cur.execute(
            """
                    INSERT INTO cuentas_estados_financieros
                        (codigo_cuenta, nombre_cuenta, estado_financiero, rubro_principal,
                         requiere_nota, norma_niif_aplicable, requiere_auxiliar,
                         tipo_auxiliar_requerido, descripcion_nota_revelacion, saldo_actual, actualizado_en)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(codigo_cuenta) DO UPDATE SET
                        nombre_cuenta = excluded.nombre_cuenta,
                        estado_financiero = excluded.estado_financiero,
                        rubro_principal = excluded.rubro_principal,
                        requiere_nota = excluded.requiere_nota,
                        norma_niif_aplicable = excluded.norma_niif_aplicable,
                        requiere_auxiliar = excluded.requiere_auxiliar,
                        tipo_auxiliar_requerido = excluded.tipo_auxiliar_requerido,
                        descripcion_nota_revelacion = excluded.descripcion_nota_revelacion,
                        saldo_actual = excluded.saldo_actual,
                        actualizado_en = CURRENT_TIMESTAMP
                    """,
            (
                cod,
                nom,
                ef,
                rub,
                req_n,
                norma,
                req_a,
                aux,
                desc_n,
                saldo_v,
            ),
        )
        cur.execute(
            """
                    INSERT INTO notas_dinamicas_niif
                        (codigo_cuenta, titulo_nota, norma_niif, auxiliar_requerido,
                         revelacion_requerida, nota_redaccion_cpa, saldo_cuenta, actualizado_en)
                    VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(codigo_cuenta) DO UPDATE SET
                        norma_niif = excluded.norma_niif,
                        auxiliar_requerido = excluded.auxiliar_requerido,
                        revelacion_requerida = excluded.revelacion_requerida,
                        saldo_cuenta = excluded.saldo_cuenta,
                        actualizado_en = CURRENT_TIMESTAMP
                    """,
            (
                cod,
                f"Nota {cod} — {nom}",
                norma,
                aux,
                desc_n,
                f"Revelación de {nom} ({norma}) al {datetime.now().strftime('%Y-%m-%d')}.",
                saldo_v,
            ),
        )
      conn.commit()
    st.success("Catálogo normativo y notas sincronizados en SQLite.")
    st.rerun()

  st.divider()
  st.subheader("2. Editor Interactivo de Notas y Auxiliares por Cuenta")
  opciones_cta = [
      f"{r['codigo_cuenta']} | {r['nombre_cuenta']} (RD$ {float(r['saldo_actual']):,.2f})"
      for _, r in df_cat.iterrows()
  ]
  sel_str = st.selectbox("Selecciona una cuenta para editar su Nota", opciones_cta)
  cod_sel = sel_str.split(" | ")[0].strip()

  row_n = df_notas[df_notas["codigo_cuenta"] == cod_sel]
  if not row_n.empty:
    rn = row_n.iloc[0]
    st.info(
        f"**Norma:** {rn['norma_niif']} | **Auxiliar Requerido:**"
        f" {rn['auxiliar_requerido']}"
    )
    st.caption(f"Requerimiento normativo: {rn['revelacion_requerida']}")

    tit_edit = st.text_input(
        "Título de la Nota", value=str(rn["titulo_nota"]), key=f"tit_{cod_sel}"
    )
    red_edit = st.text_area(
        "Redacción / Revelación del Auditor CPA",
        value=str(rn["nota_redaccion_cpa"] or ""),
        height=140,
        key=f"red_{cod_sel}",
    )
    sld_edit = st.number_input(
        "Saldo Vinculado (RD$)",
        value=float(rn["saldo_cuenta"] or 0.0),
        format="%.2f",
        key=f"sld_{cod_sel}",
    )

    if st.button("Guardar Nota Seleccionada", key=f"btn_save_{cod_sel}"):
      with _conn_niif() as conn:
        conn.execute(
            """
                    UPDATE notas_dinamicas_niif
                    SET titulo_nota = ?, nota_redaccion_cpa = ?, saldo_cuenta = ?,
                        actualizado_en = CURRENT_TIMESTAMP
                    WHERE codigo_cuenta = ?
                    """,
            (tit_edit, red_edit, float(sld_edit), cod_sel),
        )
        conn.execute(
            """
                    UPDATE cuentas_estados_financieros
                    SET saldo_actual = ?, actualizado_en = CURRENT_TIMESTAMP
                    WHERE codigo_cuenta = ?
                    """,
            (float(sld_edit), cod_sel),
        )
        conn.commit()
      st.success(f"Nota de la cuenta {cod_sel} guardada.")
      st.rerun()


if __name__ == "__main__":
  st.set_page_config(
      page_title="Catálogo NIIF, Auxiliares y Notas", layout="wide"
  )
  render_modulo_maestro_niif_y_notas()
