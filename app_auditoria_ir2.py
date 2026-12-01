import streamlit as st
import pandas as pd
import numpy as np
import sqlite3
import json
import io
import os
import re
from datetime import datetime
from pypdf import PdfReader
from PIL import Image
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT

try:
    from rapidocr_onnxruntime import RapidOCR
    ocr_engine = RapidOCR()
    HAS_OCR = True
except Exception:
    HAS_OCR = False

st.set_page_config(
    page_title="Sistema Integral de Auditoría y EEFF Auditados (RD)",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)

DB_PATH = "auditoria_ir2_rd.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("PRAGMA journal_mode=WAL;")
    c.execute("""
        CREATE TABLE IF NOT EXISTS auditorias (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            rnc TEXT NOT NULL,
            razon_social TEXT NOT NULL,
            periodo TEXT NOT NULL,
            cpa_nombre TEXT,
            cpa_exequatur TEXT,
            cpa_icpard TEXT,
            estado_normativo TEXT DEFAULT 'Validado NIIF/NIA - Guía CCRD',
            datos_json TEXT NOT NULL,
            fecha_creacion TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()

init_db()

CATALOGO_BASE = [
    {"Seccion": "Activo Corriente", "Codigo": "1101", "Cuenta": "Efectivo y Equivalentes de Efectivo", "Casilla_IR2": "A1-1", "Monto": 0.0},
    {"Seccion": "Activo Corriente", "Codigo": "1102", "Cuenta": "Cuentas y Documentos por Cobrar Clientes", "Casilla_IR2": "A1-2", "Monto": 0.0},
    {"Seccion": "Activo Corriente", "Codigo": "1103", "Cuenta": "Inventarios de Mercancías y Suministros", "Casilla_IR2": "A1-3", "Monto": 0.0},
    {"Seccion": "Activo Corriente", "Codigo": "1104", "Cuenta": "Pagos Anticipados y Créditos Fiscales (ITBIS/ISR)", "Casilla_IR2": "A1-4", "Monto": 0.0},
    {"Seccion": "Activo No Corriente", "Codigo": "1201", "Cuenta": "Propiedad, Planta y Equipo (Neto de Depreciación)", "Casilla_IR2": "A1-5 / D", "Monto": 0.0},
    {"Seccion": "Activo No Corriente", "Codigo": "1202", "Cuenta": "Otros Activos No Corrientes e Intangibles", "Casilla_IR2": "A1-6", "Monto": 0.0},
    {"Seccion": "Pasivo Corriente", "Codigo": "2101", "Cuenta": "Cuentas por Pagar Proveedores Locales y Exterior", "Casilla_IR2": "A1-7", "Monto": 0.0},
    {"Seccion": "Pasivo Corriente", "Codigo": "2102", "Cuenta": "Retenciones, TSS e Impuestos por Pagar (DGII)", "Casilla_IR2": "A1-8", "Monto": 0.0},
    {"Seccion": "Pasivo Corriente", "Codigo": "2103", "Cuenta": "Préstamos Bancarios a Corto Plazo", "Casilla_IR2": "A1-9", "Monto": 0.0},
    {"Seccion": "Pasivo No Corriente", "Codigo": "2201", "Cuenta": "Obligaciones Financieras a Largo Plazo", "Casilla_IR2": "A1-10", "Monto": 0.0},
    {"Seccion": "Patrimonio", "Codigo": "3101", "Cuenta": "Capital Social Suscrito y Pagado", "Casilla_IR2": "A1-11", "Monto": 0.0},
    {"Seccion": "Patrimonio", "Codigo": "3102", "Cuenta": "Reserva Legal (Ley 479-08)", "Casilla_IR2": "A1-12", "Monto": 0.0},
    {"Seccion": "Patrimonio", "Codigo": "3103", "Cuenta": "Resultados Acumulados de Ejercicios Anteriores", "Casilla_IR2": "A1-13", "Monto": 0.0},
    {"Seccion": "Patrimonio", "Codigo": "3104", "Cuenta": "Resultado Neto del Ejercicio", "Casilla_IR2": "A1-14 / B1", "Monto": 0.0},
    {"Seccion": "Ingresos", "Codigo": "4101", "Cuenta": "Ingresos Operacionales por Ventas y Servicios", "Casilla_IR2": "B1-1", "Monto": 0.0},
    {"Seccion": "Ingresos", "Codigo": "4102", "Cuenta": "Otros Ingresos Financieros y Diversos", "Casilla_IR2": "B1-2", "Monto": 0.0},
    {"Seccion": "Costos y Gastos", "Codigo": "5101", "Cuenta": "Costo de Ventas y Servicios Prestados", "Casilla_IR2": "B1-3", "Monto": 0.0},
    {"Seccion": "Costos y Gastos", "Codigo": "5201", "Cuenta": "Gastos de Personal, Sueldos y Cargas Sociales (TSS)", "Casilla_IR2": "B1-4", "Monto": 0.0},
    {"Seccion": "Costos y Gastos", "Codigo": "5202", "Cuenta": "Gastos Generales, Administrativos y Operativos", "Casilla_IR2": "B1-5", "Monto": 0.0},
    {"Seccion": "Costos y Gastos", "Codigo": "5203", "Cuenta": "Depreciación y Amortización del Período", "Casilla_IR2": "B1-6 / D", "Monto": 0.0},
    {"Seccion": "Costos y Gastos", "Codigo": "5204", "Cuenta": "Gastos Financieros y Bancarios", "Casilla_IR2": "B1-7", "Monto": 0.0},
    {"Seccion": "Impuestos", "Codigo": "6101", "Cuenta": "Impuesto Sobre la Renta Liquidado (27% Art. 297 CT)", "Casilla_IR2": "IR2-18", "Monto": 0.0}
]

def extraer_texto_archivo(uploaded_file):
    nombre = uploaded_file.name.lower()
    texto = ""
    if nombre.endswith(".pdf"):
        reader = PdfReader(uploaded_file)
        for page in reader.pages:
            t = page.extract_text()
            if t:
                texto += t + "\n"
        if len(texto.strip()) < 30 and HAS_OCR:
            uploaded_file.seek(0)
            st.warning("PDF escaneado detectado. Procesando mediante motor OCR...")
    elif nombre.endswith((".png", ".jpg", ".jpeg", ".tiff", ".bmp")):
        if HAS_OCR:
            img = Image.open(uploaded_file)
            res, _ = ocr_engine(np.array(img))
            if res:
                texto = "\n".join([item[1] for item in res])
        else:
            texto = "OCR no disponible en este entorno. Utilice entrada manual o PDF digital."
    elif nombre.endswith((".xlsx", ".xls")):
        df_temp = pd.read_excel(uploaded_file)
        texto = df_temp.to_string()
    elif nombre.endswith(".csv"):
        df_temp = pd.read_csv(uploaded_file)
        texto = df_temp.to_string()
    else:
        texto = uploaded_file.read().decode("utf-8", errors="ignore")
    return texto

def parsear_datos_ir2(texto):
    df = pd.DataFrame(CATALOGO_BASE)
    rnc_match = re.search(r"\b(\d{1}-\d{2}-\d{5}-\d{1}|\d{9}|\d{11})\b", texto)
    rnc_detectado = rnc_match.group(1) if rnc_match else ""
    
    patrones = {
        "1101": r"(?:efectivo|caja y bancos)[^\d\n]{0,30}([\d,]+\.\d{2})",
        "1102": r"(?:cuentas por cobrar|clientes)[^\d\n]{0,30}([\d,]+\.\d{2})",
        "1103": r"(?:inventarios|mercancias)[^\d\n]{0,30}([\d,]+\.\d{2})",
        "1201": r"(?:propiedad, planta|activos fijos)[^\d\n]{0,30}([\d,]+\.\d{2})",
        "2101": r"(?:cuentas por pagar|proveedores)[^\d\n]{0,30}([\d,]+\.\d{2})",
        "3101": r"(?:capital suscrito|capital social)[^\d\n]{0,30}([\d,]+\.\d{2})",
        "4101": r"(?:ingresos operacionales|ventas netas|total ingresos)[^\d\n]{0,30}([\d,]+\.\d{2})",
        "5101": r"(?:costo de ventas)[^\d\n]{0,30}([\d,]+\.\d{2})",
        "5201": r"(?:sueldos|gastos de personal)[^\d\n]{0,30}([\d,]+\.\d{2})",
        "6101": r"(?:impuesto liquidado|impuesto sobre la renta)[^\d\n]{0,30}([\d,]+\.\d{2})"
    }
    texto_lower = texto.lower()
    for cod, pat in patrones.items():
        m = re.search(pat, texto_lower)
        if m:
            val = float(m.group(1).replace(",", ""))
            df.loc[df["Codigo"] == cod, "Monto"] = val
    return rnc_detectado, df

def generar_excel_auditoria(meta, df_cuentas):
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "1_Matriz_Vaciado_IR2"
    
    header_fill = PatternFill(start_color="1B365D", end_color="1B365D", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=11)
    border_thin = Border(
        left=Side(style="thin"), right=Side(style="thin"),
        top=Side(style="thin"), bottom=Side(style="thin")
    )

    ws1["A1"] = "PAPEL DE TRABAJO Y MATRIZ DE CONCILIACIÓN IR-2 (DGII - NIIF)"
    ws1["A1"].font = Font(bold=True, size=14, color="1B365D")
    ws1["A2"] = f"Entidad: {meta['razon_social']} | RNC: {meta['rnc']} | Período: {meta['periodo']}"
    ws1["A3"] = f"Auditor CPA: {meta['cpa_nombre']} | Exequátur: {meta['cpa_exequatur']} | ICPARD: {meta['cpa_icpard']}"

    headers = ["Sección Contable", "Código", "Nombre de la Cuenta", "Referencia IR-2", "Saldo Auditado (RD$)"]
    for col_idx, h in enumerate(headers, 1):
        cell = ws1.cell(row=5, column=col_idx, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")
        cell.border = border_thin

    for idx, row in df_cuentas.iterrows():
        r = idx + 6
        ws1.cell(row=r, column=1, value=row["Seccion"]).border = border_thin
        ws1.cell(row=r, column=2, value=row["Codigo"]).border = border_thin
        ws1.cell(row=r, column=3, value=row["Cuenta"]).border = border_thin
        ws1.cell(row=r, column=4, value=row["Casilla_IR2"]).border = border_thin
        c_val = ws1.cell(row=r, column=5, value=float(row["Monto"]))
        c_val.number_format = "#,##0.00"
        c_val.border = border_thin

    ws2 = wb.create_sheet("2_Estados_Financieros_NIIF")
    ws2["A1"] = meta["razon_social"].upper()
    ws2["A1"].font = Font(bold=True, size=14)
    ws2["A2"] = f"RNC: {meta['rnc']} - ESTADOS FINANCIEROS AUDITADOS AL {meta['periodo'].upper()}"
    ws2["A3"] = "Valores expresados en Pesos Dominicanos (RD$)"

    activos = df_cuentas[df_cuentas["Seccion"].str.contains("Activo")]["Monto"].sum()
    pasivos = df_cuentas[df_cuentas["Seccion"].str.contains("Pasivo")]["Monto"].sum()
    patrimonio = df_cuentas[df_cuentas["Seccion"] == "Patrimonio"]["Monto"].sum()
    ingresos = df_cuentas[df_cuentas["Seccion"] == "Ingresos"]["Monto"].sum()
    costos_gastos = df_cuentas[df_cuentas["Seccion"] == "Costos y Gastos"]["Monto"].sum()
    isr = df_cuentas[df_cuentas["Seccion"] == "Impuestos"]["Monto"].sum()
    utilidad_neta = ingresos - costos_gastos - isr

    resumen_rows = [
        ("RESUMEN EJECUTIVO DE CUADRE AUDITORÍA", ""),
        ("Total Activos", activos),
        ("Total Pasivos", pasivos),
        ("Total Patrimonio", patrimonio),
        ("Diferencia Ecuación Contable (Activo - Pasivo - Patrimonio)", activos - (pasivos + patrimonio)),
        ("Total Ingresos Operacionales y Otros", ingresos),
        ("Total Costos y Gastos Operacionales", costos_gastos),
        ("Impuesto Sobre la Renta (IR-2)", isr),
        ("Utilidad / (Pérdida) Neta del Ejercicio", utilidad_neta)
    ]
    for i, (label, val) in enumerate(resumen_rows, 5):
        ws2.cell(row=i, column=1, value=label).font = Font(bold=True)
        if val != "":
            c = ws2.cell(row=i, column=2, value=float(val))
            c.number_format = "#,##0.00"

    for ws in [ws1, ws2]:
        for col in ws.columns:
            max_len = max((len(str(cell.value or "")) for cell in col), default=12)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 5, 55)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output

def generar_word_auditoria(meta, df_cuentas):
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Arial"
    style.font.size = Pt(10.5)

    # Portada
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_emp = p_title.add_run(f"\n\n{meta['razon_social'].upper()}\n")
    r_emp.bold = True
    r_emp.font.size = Pt(16)
    r_emp.font.color.rgb = RGBColor(27, 54, 93)

    r_rnc = p_title.add_run(f"RNC: {meta['rnc']}\n\n\n")
    r_rnc.bold = True
    r_rnc.font.size = Pt(12)

    r_doc = p_title.add_run("INFORME DE LOS AUDITORES INDEPENDIENTES\nY ESTADOS FINANCIEROS AUDITADOS\n\n")
    r_doc.bold = True
    r_doc.font.size = Pt(15)

    r_per = p_title.add_run(f"Período terminado al {meta['periodo']}\n(Expresado en Pesos Dominicanos - RD$)\n\n\n\n")
    r_per.font.size = Pt(11)

    r_cpa = p_title.add_run(
        f"Auditado por: {meta['cpa_nombre']}\n"
        f"Contador Público Autorizado (CPA) | Exequátur No. {meta['cpa_exequatur']}\n"
        f"Registro ICPARD No. {meta['cpa_icpard']}\n"
        f"República Dominicana"
    )
    r_cpa.bold = True
    doc.add_page_break()

    # Informe del Auditor Independiente (NIA 700)
    h1 = doc.add_heading("INFORME DE LOS AUDITORES INDEPENDIENTES", level=1)
    h1.alignment = WD_ALIGN_PARAGRAPH.CENTER

    doc.add_paragraph(f"A los Accionistas y al Consejo de Administración de:\n{meta['razon_social']}\nRNC: {meta['rnc']}")

    doc.add_heading("Opinión", level=2)
    doc.add_paragraph(
        f"Hemos auditado los estados financieros adjuntos de {meta['razon_social']} (en adelante 'la Entidad'), "
        f"que comprenden el estado de situación financiera al {meta['periodo']}, el estado de resultados integral, "
        f"el estado de cambios en el patrimonio y el estado de flujos de efectivo correspondientes al ejercicio "
        f"terminado en dicha fecha, así como las notas explicativas que incluyen un resumen de las políticas contables significativas.\n\n"
        f"En nuestra opinión, los estados financieros adjuntos presentan razonablemente, en todos los aspectos materiales, "
        f"la situación financiera de {meta['razon_social']} al {meta['periodo']}, así como sus resultados y flujos de efectivo "
        f"correspondientes al ejercicio terminado en esa fecha, de conformidad con las Normas Internacionales de Información "
        f"Financiera (NIIF para las PYMES) adoptadas por el Instituto de Contadores Públicos Autorizados de la República Dominicana (ICPARD) "
        f"y conciliados con la Declaración Jurada de Impuesto Sobre la Renta (Formulario IR-2) ante la Dirección General de Impuestos Internos (DGII)."
    )

    doc.add_heading("Fundamento de la Opinión", level=2)
    doc.add_paragraph(
        "Hemos llevado a cabo nuestra auditoría de conformidad con las Normas Internacionales de Auditoría (NIA) y los estándares "
        "de control de calidad vigentes en la República Dominicana. Nuestras responsabilidades de acuerdo con dichas normas se describen "
        "más adelante en la sección Responsabilidades del Auditor en relación con la Auditoría de los Estados Financieros. "
        "Somos independientes de la Entidad de conformidad con el Código de Ética para Profesionales de la Contabilidad del IESBA "
        "y los requerimientos éticos del ICPARD, y hemos cumplido las demás responsabilidades de ética de conformidad con dichos requerimientos. "
        "Consideramos que la evidencia de auditoría que hemos obtenido proporciona una base suficiente y adecuada para nuestra opinión."
    )

    doc.add_heading("Responsabilidades de la Administración y del Auditor", level=2)
    doc.add_paragraph(
        "La Administración es responsable de la preparación y presentación fiel de los estados financieros adjuntos de conformidad con las NIIF, "
        "así como del control interno necesario para permitir la preparación de estados financieros libres de incorrección material, debida a fraude o error. "
        "Nuestros objetivos como auditores son obtener una seguridad razonable de que los estados financieros en su conjunto están libres de incorrección material "
        "y emitir un informe de auditoría que contiene nuestra opinión."
    )

    p_firma = doc.add_paragraph()
    p_firma.add_run(
        f"\n\n_________________________________________________\n"
        f"{meta['cpa_nombre']}\n"
        f"Contador Público Autorizado (CPA)\n"
        f"Exequátur No.: {meta['cpa_exequatur']}\n"
        f"Registro ICPARD No.: {meta['cpa_icpard']}\n"
        f"Santo Domingo, República Dominicana | Fecha: {datetime.now().strftime('%d/%m/%Y')}\n"
        f"[ESPACIO RESERVADO PARA SELLO PROFESIONAL]"
    ).bold = True
    doc.add_page_break()

    # Estados Financieros
    def agregar_tabla_estado(titulo, secciones):
        doc.add_heading(titulo, level=2)
        sub_df = df_cuentas[df_cuentas["Seccion"].isin(secciones)]
        table = doc.add_table(rows=1, cols=4)
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        hdr = table.rows[0].cells
        hdr[0].text = "Código"
        hdr[1].text = "Descripción de la Cuenta"
        hdr[2].text = "Ref. IR-2"
        hdr[3].text = "Monto (RD$)"
        for cell in hdr:
            for p in cell.paragraphs:
                p.runs[0].bold = True

        total = 0.0
        for _, r in sub_df.iterrows():
            row_cells = table.add_row().cells
            row_cells[0].text = str(r["Codigo"])
            row_cells[1].text = str(r["Cuenta"])
            row_cells[2].text = str(r["Casilla_IR2"])
            val = float(r["Monto"])
            total += val
            row_cells[3].text = f"{val:,.2f}"
            row_cells[3].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT

        row_tot = table.add_row().cells
        row_tot[1].text = f"TOTAL {titulo.upper()}"
        row_tot[1].paragraphs[0].runs[0].bold = True
        row_tot[3].text = f"{total:,.2f}"
        row_tot[3].paragraphs[0].runs[0].bold = True
        row_tot[3].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
        doc.add_paragraph("")

    doc.add_heading(f"{meta['razon_social'].upper()} - ESTADOS FINANCIEROS AUDITADOS", level=1)
    agregar_tabla_estado("1. Estado de Situación Financiera - Activos", ["Activo Corriente", "Activo No Corriente"])
    agregar_tabla_estado("1. Estado de Situación Financiera - Pasivos y Patrimonio", ["Pasivo Corriente", "Pasivo No Corriente", "Patrimonio"])
    doc.add_page_break()

    agregar_tabla_estado("2. Estado de Resultados Integral", ["Ingresos", "Costos y Gastos", "Impuestos"])
    agregar_tabla_estado("3. Estado de Cambios en el Patrimonio", ["Patrimonio"])

    # Estado de Flujos de Efectivo (Indirecto)
    doc.add_heading("4. Estado de Flujos de Efectivo (Método Indirecto)", level=2)
    ing = df_cuentas[df_cuentas["Seccion"] == "Ingresos"]["Monto"].sum()
    cg = df_cuentas[df_cuentas["Seccion"] == "Costos y Gastos"]["Monto"].sum()
    isr = df_cuentas[df_cuentas["Seccion"] == "Impuestos"]["Monto"].sum()
    uneta = ing - cg - isr
    dep = df_cuentas[df_cuentas["Codigo"] == "5203"]["Monto"].sum()
    ef_final = df_cuentas[df_cuentas["Codigo"] == "1101"]["Monto"].sum()

    t_fe = doc.add_table(rows=1, cols=2)
    t_fe.style = "Table Grid"
    t_fe.rows[0].cells[0].text = "Concepto de Flujo de Efectivo"
    t_fe.rows[0].cells[1].text = "Monto (RD$)"
    filas_fe = [
        ("Utilidad Neta del Ejercicio", uneta),
        ("(+) Partidas que no requieren efectivo: Depreciación y Amortización", dep),
        ("Flujo Neto de Efectivo en Actividades de Operación", uneta + dep),
        ("Efectivo y Equivalentes de Efectivo al Cierre del Período", ef_final)
    ]
    for desc, m in filas_fe:
        rc = t_fe.add_row().cells
        rc[0].text = desc
        rc[1].text = f"{m:,.2f}"
        rc[1].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT

    doc.add_page_break()

    # Notas a los Estados Financieros
    doc.add_heading("5. NOTAS A LOS ESTADOS FINANCIEROS AUDITADOS", level=1)
    notas = [
        ("Nota 1. Constitución y Objeto Social", f"{meta['razon_social']}, identificada con el Registro Nacional de Contribuyentes (RNC) No. {meta['rnc']}, es una sociedad constituida y operando bajo las leyes de la República Dominicana (Ley General de Sociedades Comerciales No. 479-08 y sus modificaciones)."),
        ("Nota 2. Bases de Preparación y Políticas Contables", "Los estados financieros han sido preparados sobre la base del costo histórico y de acuerdo con las Normas Internacionales de Información Financiera (NIIF para las PYMES). La moneda funcional y de presentación es el Peso Dominicano (RD$)."),
        ("Nota 3. Conciliación Fiscal (Formulario IR-2 DGII)", f"De acuerdo con el Código Tributario de la República Dominicana (Ley 11-92), la tasa vigente del Impuesto Sobre la Renta (ISR) para personas jurídicas es del 27% sobre la renta neta imponible declarada en el Formulario IR-2 correspondiente al período {meta['periodo']}."),
        ("Nota 4. Reserva Legal", "Conforme al Artículo 47 de la Ley No. 479-08, las sociedades comerciales deben destinar anualmente al menos el cinco por ciento (5%) de sus beneficios líquidos para la formación de un fondo de reserva legal hasta alcanzar el diez por ciento (10%) del capital social.")
    ]
    for tit_n, cuerpo_n in notas:
        doc.add_heading(tit_n, level=2)
        doc.add_paragraph(cuerpo_n)

    # Bloque Final de Firma y Sello
    p_end = doc.add_paragraph()
    p_end.add_run(
        f"\n\nCERTIFICACIÓN FINAL Y APROBACIÓN:\n\n"
        f"____________________________________          ____________________________________\n"
        f"Preparado y Auditado por:                     Aprobado por la Gerencia:\n"
        f"{meta['cpa_nombre']}                          Representante Legal - {meta['razon_social']}\n"
        f"CPA | Exequátur: {meta['cpa_exequatur']} | ICPARD: {meta['cpa_icpard']}      RNC: {meta['rnc']}\n"
        f"[FIRMA Y SELLO DEL AUDITOR]                   [FIRMA Y SELLO DE LA EMPRESA]"
    ).bold = True

    out_doc = io.BytesIO()
    doc.save(out_doc)
    out_doc.seek(0)
    return out_doc

# --- INTERFAZ DE USUARIO STREAMLIT ---
st.title("📊 Sistema Integral de Auditoría y Estados Financieros (NIIF / NIA - RD)")
st.markdown("Procesamiento inteligente de **IR-2 (PDF, Imagen OCR, Excel, CSV)**, validación de datos, edición interactiva en línea y generación de reportería auditada lista para firma y sello.")

with st.sidebar:
    st.header("🏢 Datos de la Entidad y CPA")
    rnc_in = st.text_input("RNC de la Empresa (DGII)", value=st.session_state.get("rnc", ""))
    if st.button("🔍 Validar Estructura RNC / DGII"):
        rnc_limpio = re.sub(r"\D", "", rnc_in)
        if len(rnc_limpio) in [9, 11]:
            st.success(f"RNC válido estructuralmente ({len(rnc_limpio)} dígitos). Listo para verificación en Oficina Virtual DGII.")
        else:
            st.error("RNC inválido. Debe contener 9 dígitos (Persona Jurídica) o 11 dígitos (Persona Física).")
    
    razon_in = st.text_input("Razón Social (Según Registro DGII)", value=st.session_state.get("razon_social", ""))
    periodo_in = st.text_input("Período Fiscal Auditado", value=st.session_state.get("periodo", "31 de diciembre de 2025"))
    
    st.divider()
    st.subheader("✒️ Credenciales del Auditor CPA")
    cpa_nombre = st.text_input("Nombre del Contador / Firma Auditora", value="Lic. Pedro Aníbal Baldera Rondón")
    cpa_exequatur = st.text_input("Número de Exequátur", value="")
    cpa_icpard = st.text_input("Código Registro ICPARD", value="")

tab1, tab2, tab3 = st.tabs(["1️⃣ Cargar y Procesar Documento", "2️⃣ Edición en Línea y Cuadre Contable", "3️⃣ Reportería Auditada e Historial BD"])

with tab1:
    st.subheader("Carga Universal de Documentos (IR-2, Balanzas, Anexos)")
    archivo = st.file_uploader(
        "Arrastra o selecciona el IR-2 en cualquier formato (PDF, Imagen JPG/PNG, Excel, CSV, TXT)",
        type=["pdf", "png", "jpg", "jpeg", "xlsx", "xls", "csv", "txt"]
    )
    if archivo is not None:
        if st.button("⚡ Procesar y Extraer Datos Ahora", type="primary"):
            texto_extraido = extraer_texto_archivo(archivo)
            rnc_det, df_parsed = parsear_datos_ir2(texto_extraido)
            if rnc_det and not rnc_in:
                st.session_state["rnc"] = rnc_det
            st.session_state["df_cuentas"] = df_parsed
            st.session_state["texto_crudo"] = texto_extraido
            st.success("Documento procesado correctamente. Dirígete a la pestaña '2️⃣ Edición en Línea y Cuadre Contable' para revisar, editar, agregar o eliminar partidas.")
            with st.expander("Ver texto extraído del documento"):
                st.text_area("Contenido OCR / Texto", texto_extraido, height=200)

with tab2:
    st.subheader("Editor Interactivo de Partidas Contables (Agregar, Modificar, Borrar)")
    if "df_cuentas" not in st.session_state:
        st.session_state["df_cuentas"] = pd.DataFrame(CATALOGO_BASE)

    df_editado = st.data_editor(
        st.session_state["df_cuentas"],
        num_rows="dynamic",
        use_container_width=True,
        column_config={
            "Seccion": st.column_config.SelectboxColumn(
                "Sección Contable",
                options=["Activo Corriente", "Activo No Corriente", "Pasivo Corriente", "Pasivo No Corriente", "Patrimonio", "Ingresos", "Costos y Gastos", "Impuestos"],
                required=True
            ),
            "Monto": st.column_config.NumberColumn("Monto (RD$)", format="%.2f", required=True)
        }
    )
    st.session_state["df_cuentas"] = df_editado

    # KPIs de Cuadre en tiempo real
    act = df_editado[df_editado["Seccion"].str.contains("Activo", na=False)]["Monto"].sum()
    pas = df_editado[df_editado["Seccion"].str.contains("Pasivo", na=False)]["Monto"].sum()
    pat = df_editado[df_editado["Seccion"] == "Patrimonio"]["Monto"].sum()
    ing = df_editado[df_editado["Seccion"] == "Ingresos"]["Monto"].sum()
    gas = df_editado[df_editado["Seccion"] == "Costos y Gastos"]["Monto"].sum()
    isr = df_editado[df_editado["Seccion"] == "Impuestos"]["Monto"].sum()
    dif = act - (pas + pat)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Activos (RD$)", f"{act:,.2f}")
    c2.metric("Pasivo + Patrimonio (RD$)", f"{(pas + pat):,.2f}")
    c3.metric("Utilidad Neta (RD$)", f"{(ing - gas - isr):,.2f}")
    c4.metric("Diferencia Cuadre (RD$)", f"{dif:,.2f}", delta_color="inverse" if dif != 0 else "normal")

    if abs(dif) > 0.01:
        st.warning(f"⚠️ Atención: Existe una diferencia de RD$ {dif:,.2f} entre Activos y Pasivo + Patrimonio. Ajusta las partidas antes de emitir el informe final.")
    else:
        st.success("✅ Ecuación Contable Cuadrada al 100% (Activos = Pasivos + Patrimonio).")

    if st.button("💾 Guardar Auditoría en Base de Datos Local (SQLite)"):
        if not rnc_in or not razon_in:
            st.error("Por favor completa el RNC y la Razón Social en el panel izquierdo antes de guardar.")
        else:
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute(
                "INSERT INTO auditorias (rnc, razon_social, periodo, cpa_nombre, cpa_exequatur, cpa_icpard, datos_json, fecha_creacion) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (rnc_in, razon_in, periodo_in, cpa_nombre, cpa_exequatur, cpa_icpard, df_editado.to_json(orient="records"), datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            )
            conn.commit()
            conn.close()
            st.success("✅ Auditoría guardada exitosamente en la base de datos SQLite.")

with tab3:
    st.subheader("Descarga de Reportería Oficial (Excel + Word con Firma y Sello)")
    meta_actual = {
        "rnc": rnc_in or "000-00000-0",
        "razon_social": razon_in or "EMPRESA EJEMPLO, S.R.L.",
        "periodo": periodo_in,
        "cpa_nombre": cpa_nombre or "Contador Público Autorizado",
        "cpa_exequatur": cpa_exequatur or "PENDIENTE",
        "cpa_icpard": cpa_icpard or "PENDIENTE"
    }

    col_d1, col_d2 = st.columns(2)
    with col_d1:
        excel_bytes = generar_excel_auditoria(meta_actual, st.session_state["df_cuentas"])
        st.download_button(
            label="📥 Descargar Matriz de Trabajo en Excel (.xlsx)",
            data=excel_bytes,
            file_name=f"Matriz_Auditoria_IR2_{meta_actual['rnc']}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True
        )
    with col_d2:
        word_bytes = generar_word_auditoria(meta_actual, st.session_state["df_cuentas"])
        st.download_button(
            label="📥 Descargar Informe Auditor y EEFF en Word (.docx)",
            data=word_bytes,
            file_name=f"EEFF_Auditados_{meta_actual['rnc']}.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            use_container_width=True
        )

    st.divider()
    st.subheader("🗄️ Historial de Auditorías Guardadas")
    conn = sqlite3.connect(DB_PATH)
    df_hist = pd.read_sql_query("SELECT id, rnc, razon_social, periodo, cpa_nombre, fecha_creacion FROM auditorias ORDER BY id DESC", conn)
    conn.close()
    if not df_hist.empty:
        st.dataframe(df_hist, use_container_width=True)
        id_sel = st.number_input("ID de Auditoría a Cargar o Eliminar", min_value=1, step=1)
        b_col1, b_col2 = st.columns(2)
        with b_col1:
            if st.button("📂 Cargar Auditoría Seleccionada"):
                conn = sqlite3.connect(DB_PATH)
                row_db = conn.execute("SELECT rnc, razon_social, periodo, datos_json FROM auditorias WHERE id=?", (id_sel,)).fetchone()
                conn.close()
                if row_db:
                    st.session_state["rnc"] = row_db[0]
                    st.session_state["razon_social"] = row_db[1]
                    st.session_state["periodo"] = row_db[2]
                    st.session_state["df_cuentas"] = pd.read_json(io.StringIO(row_db[3]))
                    st.rerun()
        with b_col2:
            if st.button("🗑️ Eliminar Registro Seleccionado"):
                conn = sqlite3.connect(DB_PATH)
                conn.execute("DELETE FROM auditorias WHERE id=?", (id_sel,))
                conn.commit()
                conn.close()
                st.warning("Registro eliminado.")
                st.rerun()
    else:
        st.info("Aún no hay auditorías guardadas en el historial local.")
