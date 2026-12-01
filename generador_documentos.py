import io
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT

def formato_moneda(valor):
    try:
        return f"RD$ {float(valor):,.2f}"
    except (ValueError, TypeError):
        return "RD$ 0.00"

def generar_excel_matriz(datos_json, info_empresa):
    wb = Workbook()
    
    # Estilos
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=11)
    bold_font = Font(bold=True, size=10)
    thin_border = Border(
        left=Side(style='thin'), right=Side(style='thin'),
        top=Side(style='thin'), bottom=Side(style='thin')
    )

    # --- PESTAÑA 1: RESUMEN Y DATOS GENERALES ---
    ws_info = wb.active
    ws_info.title = "1_Datos_Generales"
    ws_info.append(["MATRIZ DE AUDITORÍA Y CONVERSIÓN IR-2 A NIIF"])
    ws_info["A1"].font = Font(bold=True, size=14, color="1F4E78")
    
    meta = [
        ["Razón Social (DGII):", info_empresa["razon_social"]],
        ["RNC:", info_empresa["rnc"]],
        ["Período Auditado:", info_empresa["periodo"]],
        ["CPA / Auditor:", info_empresa["cpa_nombre"]],
        ["Exequátur No.:", info_empresa["exequatur"]],
        ["Registro ICPARD:", info_empresa["icpard"]],
    ]
    for row in meta:
        ws_info.append(row)
        ws_info[f"A{ws_info.max_row}"].font = bold_font

    # --- PESTAÑA 2: ESTADO DE SITUACIÓN (ANEXO A1) ---
    ws_esf = wb.create_sheet(title="2_Estado_Situacion")
    ws_esf.append(["Rubro / Cuenta Contable (NIIF)", "Casilla IR-2", "Saldo Fiscal (RD$)", "Ajustes NIIF (RD$)", "Saldo Auditado (RD$)"])
    for col in range(1, 6):
        cell = ws_esf.cell(row=1, column=col)
        cell.fill = header_fill
        cell.font = header_font

    for item in datos_json.get("estado_situacion", []):
        row_idx = ws_esf.max_row + 1
        ws_esf.append([
            item.get("cuenta", ""),
            item.get("casilla", ""),
            float(item.get("monto", 0)),
            0.0,
            f"=C{row_idx}+D{row_idx}"
        ])
        ws_esf[f"C{row_idx}"].number_format = '#,##0.00'
        ws_esf[f"D{row_idx}"].number_format = '#,##0.00'
        ws_esf[f"E{row_idx}"].number_format = '#,##0.00'

    # --- PESTAÑA 3: ESTADO DE RESULTADOS (ANEXO B1) ---
    ws_er = wb.create_sheet(title="3_Estado_Resultados")
    ws_er.append(["Rubro / Cuenta Contable (NIIF)", "Casilla IR-2", "Saldo Fiscal (RD$)", "Reclasificación (RD$)", "Saldo Auditado (RD$)"])
    for col in range(1, 6):
        cell = ws_er.cell(row=1, column=col)
        cell.fill = header_fill
        cell.font = header_font

    for item in datos_json.get("estado_resultados", []):
        row_idx = ws_er.max_row + 1
        ws_er.append([
            item.get("cuenta", ""),
            item.get("casilla", ""),
            float(item.get("monto", 0)),
            0.0,
            f"=C{row_idx}+D{row_idx}"
        ])
        ws_er[f"C{row_idx}"].number_format = '#,##0.00'
        ws_er[f"D{row_idx}"].number_format = '#,##0.00'
        ws_er[f"E{row_idx}"].number_format = '#,##0.00'

    # --- PESTAÑA 4: FLUJO DE EFECTIVO Y CAMBIOS PATRIMONIO ---
    ws_fe = wb.create_sheet(title="4_Flujo_y_Patrimonio")
    ws_fe.append(["Concepto Flujo de Efectivo (Método Indirecto)", "Monto (RD$)"])
    ws_fe["A1"].fill = header_fill
    ws_fe["A1"].font = header_font
    ws_fe["B1"].fill = header_fill
    ws_fe["B1"].font = header_font

    for item in datos_json.get("flujo_efectivo", []):
        row_idx = ws_fe.max_row + 1
        ws_fe.append([item.get("concepto", ""), float(item.get("monto", 0))])
        ws_fe[f"B{row_idx}"].number_format = '#,##0.00'

    # Ajustar ancho de columnas
    for sheet in wb.worksheets:
        for col in sheet.columns:
            max_length = max(len(str(cell.value or "")) for cell in col)
            sheet.column_dimensions[col[0].column_letter].width = max(max_length + 4, 15)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output

def generar_word_auditado(datos_json, info_empresa):
    doc = Document()
    
    # Configurar márgenes estándar
    for section in doc.sections:
        section.top_margin = Inches(1)
        section.bottom_margin = Inches(1)
        section.left_margin = Inches(1)
        section.right_margin = Inches(1)

    style = doc.styles['Normal']
    style.font.name = 'Arial'
    style.font.size = Pt(10.5)

    # ================= PORTADA =================
    p_titulo = doc.add_paragraph()
    p_titulo.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_titulo.paragraph_format.space_before = Pt(80)
    run_emp = p_titulo.add_run(f"{info_empresa['razon_social'].upper()}\n")
    run_emp.bold = True
    run_emp.font.size = Pt(16)
    run_emp.font.color.rgb = RGBColor(31, 78, 120)

    run_rnc = p_titulo.add_run(f"RNC: {info_empresa['rnc']}\n\n\n")
    run_rnc.bold = True
    run_rnc.font.size = Pt(12)

    run_doc = p_titulo.add_run("ESTADOS FINANCIEROS AUDITADOS E INFORME DE LOS AUDITORES INDEPENDIENTES\n\n")
    run_doc.bold = True
    run_doc.font.size = Pt(14)

    run_per = p_titulo.add_run(f"Período terminado al {info_empresa['periodo']}\n(Expresados en Pesos Dominicanos - RD$)")
    run_per.font.size = Pt(11)

    p_firma_portada = doc.add_paragraph()
    p_firma_portada.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_firma_portada.paragraph_format.space_before = Pt(180)
    p_firma_portada.add_run(f"Auditado por:\n{info_empresa['cpa_nombre']}\nContador Público Autorizado (CPA)\nExequátur No. {info_empresa['exequatur']} | Registro ICPARD No. {info_empresa['icpard']}\nSanto Domingo, República Dominicana")

    doc.add_page_break()

    # ================= INFORME DEL AUDITOR INDEPENDIENTE =================
    h1 = doc.add_heading("INFORME DE LOS AUDITORES INDEPENDIENTES", level=1)
    h1.alignment = WD_ALIGN_PARAGRAPH.CENTER

    doc.add_paragraph(f"A los Accionistas y al Consejo de Administración de:\n{info_empresa['razon_social']}\nRNC: {info_empresa['rnc']}").runs[0].bold = True

    doc.add_heading("Opinión", level=2)
    doc.add_paragraph(
        f"Hemos auditado los estados financieros adjuntos de {info_empresa['razon_social']} (en adelante 'la Compañía'), "
        f"que comprenden el estado de situación financiera al {info_empresa['periodo']}, el estado de resultados integral, "
        f"el estado de cambios en el patrimonio y el estado de flujos de efectivo correspondientes al ejercicio terminado en dicha fecha, "
        f"así como las notas explicativas de los estados financieros que incluyen un resumen de las políticas contables significativas.\n\n"
        f"En nuestra opinión, los estados financieros adjuntos presentan razonablemente, en todos los aspectos materiales, "
        f"la situación financiera de la Compañía al {info_empresa['periodo']}, así como sus resultados y sus flujos de efectivo "
        f"correspondientes al ejercicio terminado en dicha fecha, de conformidad con las Normas Internacionales de Información Financiera (NIIF)."
    )

    doc.add_heading("Fundamento de la Opinión", level=2)
    doc.add_paragraph(
        "Hemos llevado a cabo nuestra auditoría de conformidad con las Normas Internacionales de Auditoría (NIA) adoptadas por el "
        "Instituto de Contadores Públicos Autorizados de la República Dominicana (ICPARD). Nuestras responsabilidades de acuerdo con dichas "
        "normas se describen más adelante en la sección Responsabilidades del Auditor en relación con la Auditoría de los Estados Financieros "
        "de nuestro informe. Somos independientes de la Compañía de conformidad con el Código de Ética para Profesionales de la Contabilidad "
        "del Consejo de Normas Internacionales de Ética para Contadores (Código de Ética del IESBA) junto con los requerimientos de ética "
        "aplicables en la República Dominicana, y hemos cumplido las demás responsabilidades de ética de conformidad con esos requerimientos. "
        "Consideramos que la evidencia de auditoría que hemos obtenido proporciona una base suficiente y adecuada para nuestra opinión."
    )

    doc.add_heading("Responsabilidades de la Administración en relación con los Estados Financieros", level=2)
    doc.add_paragraph(
        "La Administración es responsable de la preparación y presentación fiel de los estados financieros adjuntos de conformidad con las NIIF, "
        "y del control interno que la Administración considere necesario para permitir la preparación de estados financieros libres de incorrección "
        "material, debida a fraude o error."
    )

    doc.add_heading("Responsabilidades del Auditor en relación con la Auditoría de los Estados Financieros", level=2)
    doc.add_paragraph(
        "Nuestros objetivos son obtener una seguridad razonable de que los estados financieros en su conjunto están libres de incorrección material, "
        "debida a fraude o error, y emitir un informe de auditoría que contiene nuestra opinión. Seguridad razonable es un alto grado de seguridad, "
        "pero no garantiza que una auditoría realizada de conformidad con las NIA siempre detecte una incorrección material cuando existe."
    )

    # Bloque de Firma y Sello del Dictamen
    tabla_firma = doc.add_table(rows=1, cols=2)
    tabla_firma.alignment = WD_TABLE_ALIGNMENT.CENTER
    c0, c1 = tabla_firma.rows[0].cells
    c0.text = (
        f"\n\n_________________________________________\n"
        f"{info_empresa['cpa_nombre']}\n"
        f"Contador Público Autorizado (CPA)\n"
        f"Exequátur No.: {info_empresa['exequatur']}\n"
        f"Registro ICPARD No.: {info_empresa['icpard']}\n"
        f"Santo Domingo, República Dominicana"
    )
    c1.text = "\n\n[ ESPACIO RESERVADO PARA SELLO DEL AUDITOR / CPA ]"
