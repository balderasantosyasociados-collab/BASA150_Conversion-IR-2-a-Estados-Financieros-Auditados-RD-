import streamlit as st
import pandas as pd
import numpy as np
import io
import os
import re
from datetime import datetime

# Librerías opcionales para lectura de PDF e Imágenes (OCR)
try:
    import fitz  # PyMuPDF
    HAS_FITZ = True
except ImportError:
    HAS_FITZ = False

try:
    import pdfplumber
    HAS_PDFPLUMBER = True
except ImportError:
    HAS_PDFPLUMBER = False

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import pytesseract
    HAS_TESSERACT = True
except ImportError:
    HAS_TESSERACT = False

# ==============================================================================
# CONFIGURACIÓN DE PÁGINA Y ESTILO (BASA - BALDERA SANTOS Y ASOCIADOS, SRL)
# ==============================================================================
st.set_page_config(
    page_title="BASA IR2 Audit Suite | Estados Financieros e IR-2 (Multi-Período)",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Estilo limpio en modo claro: fondo gris muy suave / blanco y tipografía negra
st.markdown("""
<style>
    .stApp {
        background-color: #F8F9FA;
        color: #111111;
    }
    h1, h2, h3, h4, p, span, label, div {
        color: #111111;
    }
    .stMetric {
        background-color: #FFFFFF;
        border: 1px solid #DCDFE4;
        padding: 12px 16px;
        border-radius: 6px;
    }
    .basa-header {
        background-color: #FFFFFF;
        border-left: 5px solid #111111;
        border-top: 1px solid #DCDFE4;
        border-right: 1px solid #DCDFE4;
        border-bottom: 1px solid #DCDFE4;
        padding: 16px 20px;
        border-radius: 6px;
        margin-bottom: 20px;
    }
</style>
""", unsafe_allow_html=True)

# ==============================================================================
# CATÁLOGO DE CUENTAS BASE (ESTRUCTURA CONTABLE Y CASILLAS IR-2 DGII)
# ==============================================================================
cuentas_base = [
    {"codigo": "1101", "cuenta": "Efectivo en Caja y Bancos", "categoria": "Activo Corriente", "naturaleza": "Deudora", "anexo_ir2": "A1-1"},
    {"codigo": "1102", "cuenta": "Inversiones a Corto Plazo", "categoria": "Activo Corriente", "naturaleza": "Deudora", "anexo_ir2": "A1-2"},
    {"codigo": "1201", "cuenta": "Cuentas por Cobrar Clientes", "categoria": "Activo Corriente", "naturaleza": "Deudora", "anexo_ir2": "A1-3"},
    {"codigo": "1202", "cuenta": "Otras Cuentas por Cobrar", "categoria": "Activo Corriente", "naturaleza": "Deudora", "anexo_ir2": "A1-4"},
    {"codigo": "1301", "cuenta": "Inventarios de Mercancías", "categoria": "Activo Corriente", "naturaleza": "Deudora", "anexo_ir2": "A1-5"},
    {"codigo": "1401", "cuenta": "Gastos Pagados por Anticipado", "categoria": "Activo Corriente", "naturaleza": "Deudora", "anexo_ir2": "A1-6"},
    {"codigo": "1501", "cuenta": "Propiedad, Planta y Equipo (Neto)", "categoria": "Activo No Corriente", "naturaleza": "Deudora", "anexo_ir2": "A1-7"},
    {"codigo": "1601", "cuenta": "Activos Intangibles y Otros Activos", "categoria": "Activo No Corriente", "naturaleza": "Deudora", "anexo_ir2": "A1-8"},
    {"codigo": "2101", "cuenta": "Cuentas por Pagar Proveedores", "categoria": "Pasivo Corriente", "naturaleza": "Acreedora", "anexo_ir2": "A1-9"},
    {"codigo": "2102", "cuenta": "Retenciones y Acumulaciones por Pagar", "categoria": "Pasivo Corriente", "naturaleza": "Acreedora", "anexo_ir2": "A1-10"},
    {"codigo": "2103", "cuenta": "Impuesto Sobre la Renta por Pagar", "categoria": "Pasivo Corriente", "naturaleza": "Acreedora", "anexo_ir2": "A1-11"},
    {"codigo": "2201", "cuenta": "Préstamos Bancarios a Largo Plazo", "categoria": "Pasivo No Corriente", "naturaleza": "Acreedora", "anexo_ir2": "A1-12"},
    {"codigo": "3101", "cuenta": "Capital Social Suscrito y Pagado", "categoria": "Patrimonio", "naturaleza": "Acreedora", "anexo_ir2": "A1-13"},
    {"codigo": "3102", "cuenta": "Reserva Legal", "categoria": "Patrimonio", "naturaleza": "Acreedora", "anexo_ir2": "A1-14"},
    {"codigo": "3103", "cuenta": "Resultados Acumulados de Ejercicios Anteriores", "categoria": "Patrimonio", "naturaleza": "Acreedora", "anexo_ir2": "A1-15"},
    {"codigo": "4101", "cuenta": "Ingresos por Ventas y Servicios Gravados", "categoria": "Ingresos", "naturaleza": "Acreedora", "anexo_ir2": "B1-1"},
    {"codigo": "4102", "cuenta": "Otros Ingresos Operativos y Financieros", "categoria": "Ingresos", "naturaleza": "Acreedora", "anexo_ir2": "B1-2"},
    {"codigo": "5101", "cuenta": "Costo de Ventas y Servicios", "categoria": "Costos", "naturaleza": "Deudora", "anexo_ir2": "B1-3"},
    {"codigo": "6101", "cuenta": "Sueldos, Salarios y Cargas Sociales", "categoria": "Gastos Operativos", "naturaleza": "Deudora", "anexo_ir2": "B1-4"},
    {"codigo": "6102", "cuenta": "Honorarios Profesionales", "categoria": "Gastos Operativos", "naturaleza": "Deudora", "anexo_ir2": "B1-5"},
    {"codigo": "6103", "cuenta": "Alquileres, Energía y Comunicaciones", "categoria": "Gastos Operativos", "naturaleza": "Deudora", "anexo_ir2": "B1-6"},
    {"codigo": "6104", "cuenta": "Depreciación y Amortización (Cat. I, II y III)", "categoria": "Gastos Operativos", "naturaleza": "Deudora", "anexo_ir2": "B1-7"},
    {"codigo": "6105", "cuenta": "Gastos Financieros y Comisiones Bancarias", "categoria": "Gastos Financieros", "naturaleza": "Deudora", "anexo_ir2": "B1-8"},
    {"codigo": "6106", "cuenta": "Gastos No Deducibles Fiscalmente (Art. 288 CT)", "categoria": "Gastos No Deducibles", "naturaleza": "Deudora", "anexo_ir2": "G-Ajuste"}
]

# ==============================================================================
# FUNCIONES DE EXTRACCIÓN MULTIFORMATO (PDF, IMAGEN OCR, EXCEL, CSV)
# ==============================================================================
def inicializar_balanza():
    df = pd.DataFrame(cuentas_base)
    df["saldo_inicial"] = 0.0
    df["debitos"] = 0.0
    df["creditos"] = 0.0
    df["saldo_final"] = 0.0
    return df

def calcular_saldos(df):
    df = df.copy()
    for idx, row in df.iterrows():
        if row["naturaleza"] == "Deudora":
            df.at[idx, "saldo_final"] = float(row["saldo_inicial"]) + float(row["debitos"]) - float(row["creditos"])
        else:
            df.at[idx, "saldo_final"] = float(row["saldo_inicial"]) + float(row["creditos"]) - float(row["debitos"])
    return df

def extraer_texto_archivo(uploaded_file):
    """Extrae texto desde PDF nativo, PDF escaneado (OCR), Imagen o Excel/CSV."""
    nombre = uploaded_file.name.lower()
    raw_bytes = uploaded_file.read()
    uploaded_file.seek(0)
    texto_extraido = ""
    metodo = "Lectura directa"

    if nombre.endswith(".pdf"):
        if HAS_FITZ:
            doc = fitz.open(stream=raw_bytes, filetype="pdf")
            for page in doc:
                txt = page.get_text("text")
                if txt.strip():
                    texto_extraido += txt + "\n"
                elif HAS_PIL and HAS_TESSERACT:
                    pix = page.get_pixmap(dpi=200)
                    img = Image.open(io.BytesIO(pix.tobytes("png")))
                    texto_extraido += pytesseract.image_to_string(img, lang="spa+eng") + "\n"
                    metodo = "PDF Escaneado (OCR Tesseract)"
            if metodo == "Lectura directa":
                metodo = "PDF Digital (PyMuPDF)"
        elif HAS_PDFPLUMBER:
            with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
                for p in pdf.pages:
                    texto_extraido += (p.extract_text() or "") + "\n"
            metodo = "PDF Digital (pdfplumber)"
        else:
            texto_extraido = raw_bytes.decode("latin-1", errors="ignore")
            metodo = "Lectura binaria básica (instale pymupdf/pytesseract para OCR completo)"

    elif nombre.endswith((".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".webp")):
        if HAS_PIL and HAS_TESSERACT:
            img = Image.open(io.BytesIO(raw_bytes))
            texto_extraido = pytesseract.image_to_string(img, lang="spa+eng")
            metodo = "Imagen OCR (Tesseract)"
        else:
            metodo = "Imagen cargada (instale pillow + pytesseract para extracción automática OCR)"

    elif nombre.endswith(".csv"):
        df_tmp = pd.read_csv(io.BytesIO(raw_bytes))
        texto_extraido = df_tmp.to_string()
        metodo = "CSV Tabular"

    elif nombre.endswith((".xlsx", ".xls")):
        df_tmp = pd.read_excel(io.BytesIO(raw_bytes))
        texto_extraido = df_tmp.to_string()
        metodo = "Excel Tabular"

    return texto_extraido, metodo

def parsear_montos_desde_texto(texto, modo="balanza"):
    """
    Intenta mapear líneas de texto extraído (de Estados Auditados o Declaración Jurada IR-2)
    hacia el catálogo de cuentas base.
    """
    df_res = inicializar_balanza()
    if not texto.strip():
        return df_res, 0

    palabras_clave = {
        "1101": ["efectivo", "caja y bancos", "disponibilidades", "a1-1"],
        "1102": ["inversiones a corto", "inversiones temporales", "a1-2"],
        "1201": ["cuentas por cobrar clientes", "cuentas y documentos por cobrar", "a1-3"],
        "1202": ["otras cuentas por cobrar", "cuentas por cobrar relacionadas", "a1-4"],
        "1301": ["inventario", "mercancias", "existencias", "a1-5"],
        "1401": ["pagados por anticipado", "anticipos", "a1-6"],
        "1501": ["propiedad, planta", "activos fijos", "inmuebles", "maquinarias", "a1-7"],
        "1601": ["intangibles", "otros activos", "a1-8"],
        "2101": ["cuentas por pagar proveedores", "suplidores", "a1-9"],
        "2102": ["retenciones", "acumulaciones por pagar", "itbis por pagar", "a1-10"],
        "2103": ["impuesto sobre la renta por pagar", "isr por pagar", "a1-11"],
        "2201": ["prestamos a largo plazo", "deuda a largo plazo", "a1-12"],
        "3101": ["capital social", "capital suscrito", "a1-13"],
        "3102": ["reserva legal", "a1-14"],
        "3103": ["resultados acumulados", "utilidades retenidas", "beneficios acumulados", "a1-15"],
        "4101": ["ingresos por ventas", "ingresos operacionales", "ventas netas", "ingresos brutos", "b1-1"],
        "4102": ["otros ingresos", "ingresos financieros", "b1-2"],
        "5101": ["costo de venta", "costo de los servicios", "b1-3"],
        "6101": ["sueldos", "salarios", "gastos de personal", "b1-4"],
        "6102": ["honorarios", "servicios profesionales", "b1-5"],
        "6103": ["alquileres", "arrendamientos", "energia", "comunicaciones", "b1-6"],
        "6104": ["depreciacion", "amortizacion", "b1-7"],
        "6105": ["gastos financieros", "intereses bancarios", "b1-8"],
        "6106": ["no deducibles", "gastos no admitidos", "art. 288", "anexo g"]
    }

    lineas = texto.lower().splitlines()
    coincidencias = 0
    patron_numero = re.compile(r"[-+]?\d{1,3}(?:,\d{3})*(?:\.\d+)?")

    for linea in lineas:
        nums = patron_numero.findall(linea)
        if not nums:
            continue
        try:
            valor = float(nums[-1].replace(",", ""))
        except ValueError:
            continue

        for codigo, kws in palabras_clave.items():
            if codigo in linea or any(kw in linea for kw in kws):
                idx = df_res.index[df_res["codigo"] == codigo][0]
                nat = df_res.at[idx, "naturaleza"]
                if nat == "Deudora":
                    df_res.at[idx, "debitos"] = abs(valor)
                else:
                    df_res.at[idx, "creditos"] = abs(valor)
                coincidencias += 1
                break

    return calcular_saldos(df_res), coincidencias

# ==============================================================================
# FUNCIONES DE AUDITORÍA, MULTI-PERÍODO Y CÁLCULO FISCAL (DGII)
# ==============================================================================
def calcular_metricas_periodo(df_calc, tasa_isr, tasa_activos, anticipos, retenciones):
    activo_cte = df_calc[df_calc["categoria"] == "Activo Corriente"]["saldo_final"].sum()
    activo_no_cte = df_calc[df_calc["categoria"] == "Activo No Corriente"]["saldo_final"].sum()
    total_activos = activo_cte + activo_no_cte

    pasivo_cte = df_calc[df_calc["categoria"] == "Pasivo Corriente"]["saldo_final"].sum()
    pasivo_no_cte = df_calc[df_calc["categoria"] == "Pasivo No Corriente"]["saldo_final"].sum()
    total_pasivos = pasivo_cte + pasivo_no_cte

    patrimonio_base = df_calc[df_calc["categoria"] == "Patrimonio"]["saldo_final"].sum()

    ingresos = df_calc[df_calc["categoria"] == "Ingresos"]["saldo_final"].sum()
    costos = df_calc[df_calc["categoria"] == "Costos"]["saldo_final"].sum()
    utilidad_bruta = ingresos - costos

    gastos_op = df_calc[df_calc["categoria"] == "Gastos Operativos"]["saldo_final"].sum()
    gastos_fin = df_calc[df_calc["categoria"] == "Gastos Financieros"]["saldo_final"].sum()
    gastos_no_ded = df_calc[df_calc["categoria"] == "Gastos No Deducibles"]["saldo_final"].sum()

    utilidad_contable = utilidad_bruta - (gastos_op + gastos_fin + gastos_no_ded)
    renta_neta_imponible = max(0.0, utilidad_contable + gastos_no_ded)

    isr_liquidado = renta_neta_imponible * (tasa_isr / 100.0)
    impuesto_activos = max(0.0, total_activos * (tasa_activos / 100.0))
    impuesto_determinado = max(isr_liquidado, impuesto_activos)
    saldo_pagar_favor = impuesto_determinado - anticipos - retenciones

    return {
        "activo_cte": activo_cte,
        "activo_no_cte": activo_no_cte,
        "total_activos": total_activos,
        "pasivo_cte": pasivo_cte,
        "pasivo_no_cte": pasivo_no_cte,
        "total_pasivos": total_pasivos,
        "patrimonio_base": patrimonio_base,
        "ingresos": ingresos,
        "costos": costos,
        "utilidad_bruta": utilidad_bruta,
        "gastos_op": gastos_op,
        "gastos_fin": gastos_fin,
        "gastos_no_ded": gastos_no_ded,
        "utilidad_contable": utilidad_contable,
        "renta_neta_imponible": renta_neta_imponible,
        "isr_liquidado": isr_liquidado,
        "impuesto_activos": impuesto_activos,
        "impuesto_determinado": impuesto_determinado,
        "saldo_pagar_favor": saldo_pagar_favor,
        "anticipos": anticipos,
        "retenciones": retenciones
    }

def construir_tabla_ir2(m, tasa_isr, tasa_activos):
    return {
        "1. Ingresos Brutos Totales (Anexo B1)": m["ingresos"],
        "2. Costos de Venta y Servicios": m["costos"],
        "3. Utilidad Bruta": m["utilidad_bruta"],
        "4. Gastos Operativos y Financieros Deducibles": m["gastos_op"] + m["gastos_fin"],
        "5. Gastos Contables No Deducibles": m["gastos_no_ded"],
        "6. Utilidad Neta Contable": m["utilidad_contable"],
        "7. (+) Adiciones por Gastos No Deducibles (Anexo G)": m["gastos_no_ded"],
        "8. Renta Neta Imponible": m["renta_neta_imponible"],
        f"9. Impuesto Sobre la Renta Liquidado ({tasa_isr}%)": m["isr_liquidado"],
        f"10. Impuesto a los Activos ({tasa_activos}%)": m["impuesto_activos"],
        "11. Impuesto Determinado (Mayor entre ISR e Imp. Activos)": m["impuesto_determinado"],
        "12. (-) Anticipos Pagados": m["anticipos"],
        "13. (-) Retenciones Acreditables (2%)": m["retenciones"],
        "14. Diferencia a Pagar / (Saldo a Favor)": m["saldo_pagar_favor"]
    }

# ==============================================================================
# REPORTE DE DICTAMEN FINAL ICPARD (MODELO 02 CONSOLIDADO COTIZADAS + ANEXO 1)
# ==============================================================================
def construir_dictamen_02_completo(
    empresa,
    rnc,
    periodo_actual,
    fecha_cierre_texto,
    m_act,
    socio_encargo="Lic. Pedro Baldera Rondón, CPA, AFA",
    registro_icpard="Pendiente de completar",
    direccion_firma="Brisas del Este, Santo Domingo Este, República Dominicana",
    asunto_desc="[Descripción del asunto incluyendo la referencia a la revelación hecha en los estados financieros, de existir]",
    asunto_just="[Explicación del por qué el auditor consideró el asunto como de mayor importancia en la auditoría]",
    asunto_trat="[Descripción de cómo este asunto fue tratado en la auditoría, procedimientos relevantes y observaciones clave]",
    escenario_nia720="Recibidas previamente a la emisión del informe"
):
    patrimonio_total_calc = m_act["patrimonio_base"] + m_act["utilidad_contable"]

    if escenario_nia720 == "Recibidas previamente a la emisión del informe":
        bloque_nia720 = (
            "OTRA INFORMACION\n"
            "La gerencia es responsable por la otra información. La otra información comprende [describa la otra información recibida] "
            "(pero no incluye los estados financieros ni nuestro correspondiente informe de auditoría sobre los mismos).\n"
            "Nuestra opinión sobre los estados financieros no abarca la otra información y no expresamos ninguna forma de conclusión que "
            "proporcione un grado de seguridad al respecto. En relación con nuestra auditoría de los estados financieros, nuestra responsabilidad "
            "es leer la otra información identificada anteriormente y, al hacerlo, considerar si la otra información es materialmente inconsistente "
            "con los estados financieros o nuestros conocimientos obtenidos en la auditoría, o pareciera ser que existe un error material. Si, basados "
            "en el trabajo que hemos realizado, concluimos que existe un error material en esa otra información, estamos obligados a informar ese hecho. "
            "No tenemos nada que informar al respecto."
        )
    elif escenario_nia720 == "Recibidas parcialmente previo a la emisión":
        bloque_nia720 = (
            "OTRA INFORMACION\n"
            "La gerencia es responsable por la otra información. La otra información comprende [describa la otra información recibida] "
            "(pero no incluye los estados financieros ni nuestro correspondiente informe de auditoría sobre los mismos), que obtuvimos antes de la "
            "fecha de este informe del auditor, y [describa la otra información no recibida aún], que se espera que se ponga a nuestra disposición "
            "después de esa fecha.\n"
            "Nuestra opinión sobre los estados financieros no abarca la otra información y no expresamos ninguna forma de conclusión que proporcione "
            "un grado de seguridad al respecto. En relación con nuestra auditoría de los estados financieros, nuestra responsabilidad es leer la otra "
            "información identificada anteriormente y, al hacerlo, considerar si la otra información es materialmente inconsistente con los estados "
            "financieros o nuestros conocimientos obtenidos en la auditoría, o pareciera ser que existe un error material. Si, basados en el trabajo que "
            "hemos realizado, concluimos que existe un error material en esa otra información, estamos obligados a informar ese hecho. No tenemos nada "
            "que informar a este respecto.\n"
            "Cuando leamos [describir la otra información no recibida aún], si concluimos que existe un error material en la misma, estamos obligados "
            "a comunicar el asunto a los encargados del gobierno corporativo y [describir acciones aplicables en la jurisdicción]."
        )
    elif escenario_nia720 == "No recibidas previo a la emisión":
        bloque_nia720 = (
            "OTRA INFORMACION\n"
            "La gerencia es responsable por la otra información. La otra información comprende [describa la otra información no recibida aún] "
            "(pero no incluye los estados financieros ni nuestro correspondiente informe de auditoría sobre los mismos), que se espera que se ponga a "
            "nuestra disposición después de la fecha de este informe del auditor.\n"
            "Nuestra opinión sobre los estados financieros no abarca la otra información y no expresamos ninguna forma de conclusión que proporcione "
            "un grado de seguridad al respecto. En relación con nuestra auditoría de los estados financieros, nuestra responsabilidad es leer la otra "
            "información identificada anteriormente y, al hacerlo, considerar si la otra información es materialmente inconsistente con los estados "
            "financieros o nuestros conocimientos obtenidos en la auditoría, o pareciera ser que existe un error material.\n"
            "Cuando leamos [describir la otra información no recibida aún], si concluimos que existe un error material en la misma, estamos obligados "
            "a comunicar el asunto a los encargados del gobierno corporativo y [describir acciones aplicables en la jurisdicción]."
        )
    else:
        bloque_nia720 = (
            "Para los casos en donde la entidad no exista Otra información que acompañe los estados financieros, "
            "la sección de Otra Información no será requerida en el informe del auditor externo."
        )

    fecha_hoy = datetime.now().strftime("%d/%m/%Y")

    return f"""REPORTE DE DICTAMEN FINAL
Modelo de Informe de los Auditores Independientes
[para Estados Financieros Consolidados de Entidades Cotizadas / Listadas / Por el momento Sociedades S. A.]
(Opinión no modificada / Sin Salvedades / Limpia)

Informe de los Auditores Independientes

A los Accionistas y/o [Consejo de Administración o denominación similar] de “{empresa}” (RNC: {rnc})

Opinión
Hemos auditado los estados financieros consolidados de “{empresa}”(Entidad) y sus dependientes (el Grupo), que comprenden el balance general consolidado al {fecha_cierre_texto} (Período {periodo_actual}), y los estados de resultados global consolidado, cambios en el patrimonio neto consolidado y flujos de efectivo consolidados correspondientes al año terminado en esa fecha, así como las notas explicativas a los estados financieros que incluyen un resumen de las políticas contables significativas.
En nuestra opinión, los estados financieros consolidados adjuntos presentan razonablemente, en todos los aspectos materiales, la situación financiera consolidada de “{empresa}” y sus dependientes (el grupo) al {fecha_cierre_texto} (Total Activos: RD$ {m_act['total_activos']:,.2f}; Total Pasivos: RD$ {m_act['total_pasivos']:,.2f}; Patrimonio Neto: RD$ {patrimonio_total_calc:,.2f}), su desempeño financiero consolidados (Ingresos Operacionales: RD$ {m_act['ingresos']:,.2f}; Utilidad Contable: RD$ {m_act['utilidad_contable']:,.2f}; Renta Neta Imponible IR-2: RD$ {m_act['renta_neta_imponible']:,.2f}) y sus flujos de efectivo consolidados por el año terminado en dicha fecha, de acuerdo con las [Normas Internacionales de Información Financiera].

Fundamento de la opinión
Hemos llevado a cabo nuestra auditoría de acuerdo con las Normas Internacionales de Auditoría modificadas por el Instituto de Contadores Públicos Autorizados de la República Dominicana (ICPARD). Nuestras responsabilidades bajo estas normas se describen más adelante en la sección ”Responsabilidades del auditor en relación con la auditoría de los estados financieros Consolidados” de nuestro informe. Somos independientes del grupo de acuerdo con el Código de Ética para Profesionales de la Contabilidad del Consejo de Normas Internacionales de Ética para Contadores (Código de Ética del IESBA) junto con los requerimientos de ética que son aplicables a nuestra auditoría de los estados financieros en la República Dominicana emitidos por el ICPARD. Hemos cumplido con las demás responsabilidades éticas de conformidad con esos requerimientos y el Código de Ética del IESBA. Consideramos que la evidencia de auditoría que hemos obtenido es suficiente y adecuada para proporcionar una base para nuestra opinión.

Asuntos Claves de la Auditoria
(En los casos de entidades de intermediación financiera, véase Circular SIB 002-17)
Los asuntos clave de auditoría son aquellos asuntos que, a nuestro juicio profesional, fueron de mayor importancia en nuestra auditoría de los estados financieros del período actual. Estos asuntos han sido tratados en el contexto de la auditoría de los estados financieros en su conjunto, y en la formación de nuestra opinión de auditoría sobre estos, y no expresamos una opinión por separado sobre esos asuntos.
Descripción del asunto: {asunto_desc}
Explicación del por qué el auditor consideró el asunto como de mayor importancia en la auditoría: {asunto_just}
Descripción de como este asunto fue tratado en la auditoría: {asunto_trat}

Otra Información
Ver Anexo no. 1 relacionado a la Resolución 23-02-2017 Acta no. 12-2016-2018 “Aplicación de la NIA 720 (Revisada) Responsabilidades del Auditor con respecto a la Otra Información”

Responsabilidades de la administración y de los responsables de gobierno corporativo en relación con los estados financieros Consolidados
La administración del grupo es responsable de la preparación y presentación razonable de los estados financieros consolidados de conformidad con las Normas Internacionales de Información Financiera, y del control interno que la administración considere necesario para permitir la preparación de estados financieros libres de errores materiales debido a fraude o error.
En la preparación de los estados financieros consolidados, la administración es responsable de evaluar la capacidad del grupo para continuar como un negocio en marcha revelando, según corresponda, los asuntos relacionados con negocio en marcha y utilizando la base contable de negocio en marcha, salvo que la administración tenga la intención de liquidar el grupo o cesar sus operaciones, o bien no exista otra alternativa más realista que hacerlo.
Los responsables del gobierno corporativo de la entidad son responsables de supervisar el proceso de presentación de los informes financieros consolidados del grupo.

Responsabilidades del auditor en relación con la auditoría de los estados financieros Consolidados
Nuestros objetivos son obtener una seguridad razonable de que los estados financieros consolidados en su conjunto están libres de errores materiales, debido a fraude o error, y emitir un informe de auditoría que contiene nuestra opinión. Una seguridad razonable es un alto grado de seguridad, pero no garantiza que una auditoría realizada de acuerdo con las Normas Internacionales de Auditoría modificadas por el ICPARD siempre detecte un error material cuando existe. Los errores pueden deberse a fraude o error y se consideran materiales si, individualmente o de forma agregada, podría esperarse razonablemente que influyan en las decisiones económicas que los usuarios toman basándose en los estados financieros consolidados.
Como parte de una auditoría de acuerdo con las Normas Internacionales de Auditoría modificadas por el ICPARD, aplicamos nuestro juicio profesional y mantenemos una actitud de escepticismo profesional durante toda la auditoría. También:
Identificamos y evaluamos los riesgos de errores materiales en los estados financieros consolidados, debido a fraude o error, diseñamos y realizamos procedimientos de auditoría para responder a esos riesgos y obtenemos evidencia de auditoría suficiente y adecuada para proporcionar una base para nuestra opinión. El riesgo de no detectar un error material resultante de un fraude es más elevado que en el caso que resulte de un error, ya que el fraude puede implicar colusión, falsificación, omisiones deliberadas, manifestaciones intencionalmente erróneas o anulación del control interno.
Obtenemos un entendimiento del control interno relevante para la auditoría con el fin de diseñar procedimientos de auditoría que sean apropiados en las circunstancias, pero no con el propósito de expresar una opinión sobre la efectividad del control interno del grupo.
Evaluamos lo adecuado de las políticas contables utilizadas y la razonabilidad de las estimaciones contables y revelaciones relacionadas efectuadas por la administración.
Concluimos sobre el uso adecuado por la administración del principio contable de negocio en marcha y, en base a la evidencia de auditoría obtenida, concluimos sobre si existe o no una incertidumbre material relacionada con hechos o condiciones que puedan generar una duda significativa sobre la capacidad del grupo para continuar como negocio en marcha. Si llegamos a la conclusión de que existe una incertidumbre material, se requiere que llamemos la atención en nuestro informe de auditoría sobre las correspondientes revelaciones en los estados financieros consolidados o, si tales revelaciones no son adecuadas, que expresemos una opinión modificada. Nuestras conclusiones se basan en la evidencia de auditoría obtenida hasta la fecha de nuestro informe de auditoría. Sin embargo, hechos o condiciones futuras pueden ser causa de que el Grupo no pueda continuar como un negocio en marcha.
Evaluamos la presentación general, la estructura y el contenido de los estados financieros consolidados, incluyendo las revelaciones, y si los estados financieros consolidados representan las transacciones y los hechos subyacentes de una forma que logren una presentación razonable.
Obtenemos evidencia suficiente y adecuada en relación con la información financiera de las entidades o actividades empresariales dentro del grupo para expresar una opinión sobre los estados financieros consolidados. Somos responsables de la dirección, supervisión y realización de la auditoría del grupo. Somos los únicos responsables de nuestra opinión de auditoría.
Nos comunicamos con los responsables del gobierno corporativo de la Entidad en relación con, entre otros asuntos, el alcance y la oportunidad de la auditoría planificados y los hallazgos de auditoría significativos, así como cualquier deficiencia significativa en el control interno que identificamos durante nuestra auditoría.
También proporcionamos a los responsables del gobierno de la entidad una declaración de que hemos cumplido con los requerimientos de ética aplicables en relación con la independencia, y hemos comunicado todas las relaciones y demás asuntos de los que se puede razonablemente esperar que puedan afectar nuestra independencia y, cuando sea aplicable, las salvaguardas correspondientes.
De los asuntos comunicados a los responsables del gobierno de la entidad, determinamos aquellos asuntos que eran de mayor importancia en la auditoría de los estados financieros del período actual y que, por lo tanto, son los asuntos clave de auditoría. Describimos esos asuntos en nuestro informe de auditoría a menos que las disposiciones legales o reglamentarias prohíban la divulgación pública del asunto, o cuando, en circunstancias extremadamente poco frecuentes, determinemos que un asunto no debería ser comunicado en nuestro informe porque cabe razonablemente esperar que las consecuencias adversas de hacerlo superarían los beneficios de interés público de dicha comunicación.

El socio del encargo de la auditoría que origina este informe de auditoría emitido por un auditor independiente es {socio_encargo} (Registro ICPARD: {registro_icpard}).

BALDERA SANTOS Y ASOCIADOS, SRL (BASA)
Fecha: {fecha_hoy}
Dirección: {direccion_firma}

ANEXO 1:
De acuerdo con la resolución 23-02-2017 Acta no. 12-2016-2018 “Aplicación de la NIA 720 (Revisada) Responsabilidades del Auditor con respecto a Otra Información” del ICPARD que resuelve diferir la aplicación de esta NIA para las auditorias de estados financieros correspondientes a periodos terminados a partir del 31 de diciembre de 2017 y cuya aplicación según su artículo segundo es considerada impostergable, tenemos a bien comunicarle a esta superintendencia que los informes presentados por los auditores externos de las entidades de intermediación financiera estar en consonancia con las Normas Internacionales de Auditoría deberán contener en su contenido los siguientes párrafos según sea el caso.

{bloque_nia720}

Obsérvese que, el auditor para dar cumplimiento a las Normas Internacionales de Auditoria NIA 720, en los casos de determinar una incorrección material (error en la otra información vs los estados financieros) deberá describir sus conclusiones al respecto.
"""

def generar_informe_texto(empresa, rnc, periodo_actual, periodo_previo, m_act, m_prev=None, dictamen_final_txt=None):
    fecha_hoy = datetime.now().strftime("%d/%m/%Y")
    lineas = [
        "================================================================================",
        "BALDERA SANTOS Y ASOCIADOS, SRL (BASA)",
        "REPORTE DE DICTAMEN FINAL, AUDITORÍA FINANCIERA Y CUMPLIMIENTO TRIBUTARIO (IR-2)",
        "================================================================================",
        f"Fecha de Emisión: {fecha_hoy}",
        f"Entidad Auditada: {empresa} | RNC: {rnc}",
        f"Período Principal Evaluado: {periodo_actual}" + (f" vs. Período Comparativo: {periodo_previo}" if m_prev else " (Informe Individual)"),
        "Firma Responsable: Lic. Pedro Baldera Rondón, CPA, AFA",
        "--------------------------------------------------------------------------------",
        "",
        "1. RESUMEN EJECUTIVO DE SITUACIÓN FINANCIERA Y RESULTADOS:",
        f"   - Total Activos ({periodo_actual}): RD$ {m_act['total_activos']:,.2f}" + (f" | ({periodo_previo}): RD$ {m_prev['total_activos']:,.2f}" if m_prev else ""),
        f"   - Total Pasivos ({periodo_actual}): RD$ {m_act['total_pasivos']:,.2f}" + (f" | ({periodo_previo}): RD$ {m_prev['total_pasivos']:,.2f}" if m_prev else ""),
        f"   - Patrimonio Base ({periodo_actual}): RD$ {m_act['patrimonio_base']:,.2f}" + (f" | ({periodo_previo}): RD$ {m_prev['patrimonio_base']:,.2f}" if m_prev else ""),
        f"   - Ingresos Brutos ({periodo_actual}): RD$ {m_act['ingresos']:,.2f}" + (f" | ({periodo_previo}): RD$ {m_prev['ingresos']:,.2f}" if m_prev else ""),
        f"   - Utilidad Neta Contable ({periodo_actual}): RD$ {m_act['utilidad_contable']:,.2f}" + (f" | ({periodo_previo}): RD$ {m_prev['utilidad_contable']:,.2f}" if m_prev else ""),
        "",
        "2. DETERMINACIÓN FISCAL DECLARACIÓN JURADA IR-2:",
        f"   - Renta Neta Imponible: RD$ {m_act['renta_neta_imponible']:,.2f}",
        f"   - Impuesto Sobre la Renta (ISR) Liquidado: RD$ {m_act['isr_liquidado']:,.2f}",
        f"   - Impuesto a los Activos Liquidado: RD$ {m_act['impuesto_activos']:,.2f}",
        f"   - Impuesto Determinado: RD$ {m_act['impuesto_determinado']:,.2f}",
        f"   - Diferencia a Pagar / (Saldo a Favor): RD$ {m_act['saldo_pagar_favor']:,.2f}",
        ""
    ]
    if m_prev:
        var_ing = m_act["ingresos"] - m_prev["ingresos"]
        pct_ing = ((var_ing / m_prev["ingresos"]) * 100) if m_prev["ingresos"] != 0 else 100.0
        var_act = m_act["total_activos"] - m_prev["total_activos"]
        pct_act = ((var_act / m_prev["total_activos"]) * 100) if m_prev["total_activos"] != 0 else 100.0
        lineas.extend([
            f"3. ANÁLISIS DE VARIACIONES INTERANUALES ({periodo_previo} vs {periodo_actual}):",
            f"   - Variación en Ingresos: RD$ {var_ing:,.2f} ({pct_ing:+.2f}%)",
            f"   - Variación en Activos Totales: RD$ {var_act:,.2f} ({pct_act:+.2f}%)",
            ""
        ])
    if dictamen_final_txt:
        lineas.extend([
            "================================================================================",
            dictamen_final_txt,
            ""
        ])
    lineas.append("================================================================================")
    return "\n".join(lineas)

def generar_excel_multiperiodo(periodos_dict, empresa, rnc, periodo_act, periodo_prev, tasa_isr, tasa_activos, params_dict, informe_txt):
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        for anio, df_p in sorted(periodos_dict.items()):
            df_p.to_excel(writer, sheet_name=f"Balanza_{anio}", index=False)
            p_cfg = params_dict.get(anio, {"anticipos": 0.0, "retenciones": 0.0})
            m_p = calcular_metricas_periodo(df_p, tasa_isr, tasa_activos, p_cfg["anticipos"], p_cfg["retenciones"])
            ir2_p = construir_tabla_ir2(m_p, tasa_isr, tasa_activos)
            df_ir2_p = pd.DataFrame(list(ir2_p.items()), columns=["Concepto IR-2", f"Monto {anio} (RD$)"])
            df_ir2_p.to_excel(writer, sheet_name=f"IR2_{anio}", index=False)

        if periodo_prev in periodos_dict and periodo_act in periodos_dict:
            df_a = periodos_dict[periodo_act][["codigo", "cuenta", "categoria", "anexo_ir2", "saldo_final"]].rename(
                columns={"saldo_final": f"Saldo_{periodo_act}"}
            )
            df_b = periodos_dict[periodo_prev][["codigo", "saldo_final"]].rename(
                columns={"saldo_final": f"Saldo_{periodo_prev}"}
            )
            df_comp = pd.merge(df_a, df_b, on="codigo")
            df_comp["Variacion_RD$"] = df_comp[f"Saldo_{periodo_act}"] - df_comp[f"Saldo_{periodo_prev}"]
            df_comp["Variacion_%"] = np.where(
                df_comp[f"Saldo_{periodo_prev}"] != 0,
                (df_comp["Variacion_RD$"] / df_comp[f"Saldo_{periodo_prev}"]) * 100.0,
                np.where(df_comp[f"Saldo_{periodo_act}"] != 0, 100.0, 0.0)
            )
            df_comp.to_excel(writer, sheet_name=f"Comparativo_{periodo_prev}_vs_{periodo_act}", index=False)

        df_inf = pd.DataFrame({"Reporte_Dictamen_Final_BASA": informe_txt.splitlines()})
        df_inf.to_excel(writer, sheet_name="Reporte_Dictamen_Final", index=False)

    return output.getvalue()

# ==============================================================================
# INICIALIZACIÓN DE ESTADO MULTI-PERÍODO EN SESIÓN
# ==============================================================================
if "periodos_data" not in st.session_state:
    st.session_state.periodos_data = {
        "2026": inicializar_balanza(),
        "2025": inicializar_balanza(),
        "2024": inicializar_balanza()
    }

if "periodos_params" not in st.session_state:
    st.session_state.periodos_params = {
        "2026": {"anticipos": 0.0, "retenciones": 0.0},
        "2025": {"anticipos": 0.0, "retenciones": 0.0},
        "2024": {"anticipos": 0.0, "retenciones": 0.0}
    }

if "historial_cargas" not in st.session_state:
    st.session_state.historial_cargas = []

# ==============================================================================
# ENCABEZADO INSTITUCIONAL
# ==============================================================================
st.markdown("""
<div class="basa-header">
    <h2 style="margin:0;">BASA IR2 AUDIT SUITE | Estados Financieros, IR-2 y Reporte de Dictamen Final</h2>
    <p style="margin:4px 0 0 0; font-size:14px;">
        <strong>Baldera Santos y Asociados, SRL (BASA)</strong> &bull; Auditoría Forense, Contabilidad y Cumplimiento Tributario (Capacidad de Carga hasta 10 GB)<br>
        <strong>Autor:</strong> Lic. Pedro Baldera Rondón, CPA, AFA &bull; <strong>Correo:</strong> licpedrobaldera@gmail.com
    </p>
</div>
""", unsafe_allow_html=True)

# ==============================================================================
# BARRA LATERAL: CONFIGURACIÓN MULTI-PERÍODO Y PARÁMETROS FISCALES
# ==============================================================================
with st.sidebar:
    st.header("1. Datos del Contribuyente")
    empresa = st.text_input("Razón Social", value="Empresa Auditada, SRL")
    rnc = st.text_input("RNC", value="1-30-00000-0")

    st.divider()
    st.header("2. Gestión de Múltiples Períodos")
    nuevo_anio = st.text_input("Agregar nuevo año fiscal (ej. 2023, 2027)", value="")
    if st.button("Crear / Inicializar Año en Cero"):
        anio_limpio = nuevo_anio.strip()
        if anio_limpio.isdigit() and len(anio_limpio) == 4:
            if anio_limpio not in st.session_state.periodos_data:
                st.session_state.periodos_data[anio_limpio] = inicializar_balanza()
                st.session_state.periodos_params[anio_limpio] = {"anticipos": 0.0, "retenciones": 0.0}
                st.success(f"Período {anio_limpio} creado con saldos en 0.00.")
            else:
                st.info(f"El período {anio_limpio} ya existe en el sistema.")
        else:
            st.warning("Ingrese un año válido de 4 dígitos (ej. 2023).")

    anios_disponibles = sorted(list(st.session_state.periodos_data.keys()), reverse=True)
    periodo_activo = st.selectbox("Período Principal de Trabajo", anios_disponibles, index=0)

    anio_previo_sugerido = str(int(periodo_activo) - 1)
    if anio_previo_sugerido not in st.session_state.periodos_data:
        st.session_state.periodos_data[anio_previo_sugerido] = inicializar_balanza()
        st.session_state.periodos_params[anio_previo_sugerido] = {"anticipos": 0.0, "retenciones": 0.0}
        anios_disponibles = sorted(list(st.session_state.periodos_data.keys()), reverse=True)

    opciones_comparacion = [a for a in anios_disponibles if a != periodo_activo]
    idx_prev = opciones_comparacion.index(anio_previo_sugerido) if anio_previo_sugerido in opciones_comparacion else 0
    periodo_comparativo = st.selectbox("Período Comparativo (Año Previo)", opciones_comparacion, index=idx_prev)

    st.divider()
    st.header(f"3. Parámetros Fiscales ({periodo_activo})")
    tasa_isr = st.number_input("Tasa ISR Personas Jurídicas (%)", min_value=0.0, max_value=50.0, value=27.0, step=0.5)
    tasa_activos = st.number_input("Tasa Impuesto a los Activos (%)", min_value=0.0, max_value=10.0, value=1.0, step=0.1)

    ant_actual = st.number_input(
        f"Anticipos ISR Pagados {periodo_activo} (RD$)",
        min_value=0.0,
        value=float(st.session_state.periodos_params[periodo_activo]["anticipos"]),
        step=1000.0
    )
    ret_actual = st.number_input(
        f"Retenciones 2% {periodo_activo} (RD$)",
        min_value=0.0,
        value=float(st.session_state.periodos_params[periodo_activo]["retenciones"]),
        step=1000.0
    )
    st.session_state.periodos_params[periodo_activo] = {"anticipos": ant_actual, "retenciones": ret_actual}

# ==============================================================================
# PESTAÑAS PRINCIPALES DEL SISTEMA
# ==============================================================================
tab_carga, tab_balanza, tab_eeff, tab_ir2, tab_comp, tab_forense = st.tabs([
    "0. Carga Digital (10 GB) / IR-2 ↔ EEFF",
    f"1. Balanza ({periodo_activo})",
    f"2. Estados Financieros ({periodo_activo})",
    f"3. Liquidación IR-2 ({periodo_activo})",
    f"4. Comparativo ({periodo_comparativo} vs {periodo_activo})",
    "5. Reporte de Dictamen Final y Forense"
])

# ==============================================================================
# TAB 0: CENTRO DE CARGA UNIVERSAL (HASTA 10 GB) Y CONVERSIÓN BIDIRECCIONAL
# ==============================================================================
with tab_carga:
    st.subheader("Centro de Carga Universal (Capacidad hasta 10 GB / 10,240 MB)")
    st.info(
        "Soporta carga múltiple de **PDF digital, PDF escaneado (imagen), Imágenes (PNG, JPG, TIFF, BMP, WEBP), "
        "Excel (.xlsx/.xls) y CSV**. Permite alimentar el sistema desde **Estados Financieros Auditados** para llenar "
        "el **IR-2** automáticamente, o cargar la **Declaración Jurada IR-2** para reconstruir los **Estados Auditados e Informe**."
    )

    col_up1, col_up2 = st.columns(2)

    with col_up1:
        st.markdown("### A. Cargar Estados Financieros / Balanza Auditada")
        anio_destino_eeff = st.selectbox("Asignar Estados Auditados al Año:", anios_disponibles, index=anios_disponibles.index(periodo_activo), key="sel_eeff")
        archivos_eeff = st.file_uploader(
            "Subir Estados Auditados o Balanza (PDF, Imagen PDF, PNG, JPG, TIFF, XLSX, CSV)",
            type=["pdf", "png", "jpg", "jpeg", "tiff", "tif", "bmp", "webp", "xlsx", "xls", "csv"],
            accept_multiple_files=True,
            key="up_eeff"
        )
        if archivos_eeff and st.button("Procesar Estados Auditados -> Generar IR-2"):
            df_acumulado = st.session_state.periodos_data[anio_destino_eeff].copy()
            total_matches = 0
            for arch in archivos_eeff:
                if arch.name.lower().endswith((".xlsx", ".xls", ".csv")):
                    df_up = pd.read_csv(arch) if arch.name.lower().endswith(".csv") else pd.read_excel(arch)
                    req_cols = {"codigo", "saldo_inicial", "debitos", "creditos"}
                    if req_cols.issubset(set(df_up.columns)):
                        df_up["codigo"] = df_up["codigo"].astype(str)
                        base = inicializar_balanza().drop(columns=["saldo_inicial", "debitos", "creditos"])
                        df_acumulado = pd.merge(base, df_up[["codigo", "saldo_inicial", "debitos", "creditos"]], on="codigo", how="left").fillna(0.0)
                        df_acumulado = calcular_saldos(df_acumulado)
                        total_matches += len(df_up)
                        metodo_usado = "Tabla Estructurada Exacta"
                    else:
                        txt, metodo_usado = extraer_texto_archivo(arch)
                        df_parsed, m_cnt = parsear_montos_desde_texto(txt, modo="balanza")
                        df_acumulado["debitos"] += df_parsed["debitos"]
                        df_acumulado["creditos"] += df_parsed["creditos"]
                        df_acumulado = calcular_saldos(df_acumulado)
                        total_matches += m_cnt
                else:
                    txt, metodo_usado = extraer_texto_archivo(arch)
                    df_parsed, m_cnt = parsear_montos_desde_texto(txt, modo="balanza")
                    df_acumulado["debitos"] += df_parsed["debitos"]
                    df_acumulado["creditos"] += df_parsed["creditos"]
                    df_acumulado = calcular_saldos(df_acumulado)
                    total_matches += m_cnt

                st.session_state.historial_cargas.append({
                    "Fecha": datetime.now().strftime("%Y-%m-%d %H:%M"),
                    "Tipo Documento": "Estados Financieros Auditados",
                    "Año": anio_destino_eeff,
                    "Archivo": arch.name,
                    "Tamaño (MB)": round(arch.size / (1024 * 1024), 2),
                    "Motor": metodo_usado
                })

            st.session_state.periodos_data[anio_destino_eeff] = df_acumulado
            st.success(f"Estados Auditados procesados para {anio_destino_eeff} ({total_matches} partidas mapeadas). El formulario IR-2 ha sido llenado automáticamente.")

    with col_up2:
        st.markdown("### B. Cargar Declaración Jurada IR-2 (DGII)")
        anio_destino_ir2 = st.selectbox("Asignar Declaración IR-2 al Año:", anios_disponibles, index=anios_disponibles.index(periodo_activo), key="sel_ir2")
        archivos_ir2 = st.file_uploader(
            "Subir Declaración Jurada IR-2 y Anexos A1/B1/G (PDF, Imagen PDF, PNG, JPG, TIFF, XLSX, CSV)",
            type=["pdf", "png", "jpg", "jpeg", "tiff", "tif", "bmp", "webp", "xlsx", "xls", "csv"],
            accept_multiple_files=True,
            key="up_ir2"
        )
        if archivos_ir2 and st.button("Procesar Declaración IR-2 -> Generar EEFF e Informe"):
            df_acumulado = st.session_state.periodos_data[anio_destino_ir2].copy()
            total_matches = 0
            for arch in archivos_ir2:
                txt, metodo_usado = extraer_texto_archivo(arch)
                df_parsed, m_cnt = parsear_montos_desde_texto(txt, modo="ir2")
                df_acumulado["debitos"] += df_parsed["debitos"]
                df_acumulado["creditos"] += df_parsed["creditos"]
                df_acumulado = calcular_saldos(df_acumulado)
                total_matches += m_cnt

                st.session_state.historial_cargas.append({
                    "Fecha": datetime.now().strftime("%Y-%m-%d %H:%M"),
                    "Tipo Documento": "Declaración Jurada IR-2",
                    "Año": anio_destino_ir2,
                    "Archivo": arch.name,
                    "Tamaño (MB)": round(arch.size / (1024 * 1024), 2),
                    "Motor": metodo_usado
                })

            st.session_state.periodos_data[anio_destino_ir2] = df_acumulado
            st.success(f"Declaración IR-2 procesada para {anio_destino_ir2} ({total_matches} casillas mapeadas). Estados Financieros e Informe listos.")

    st.divider()
    st.markdown("#### Bitácora de Documentos Digitales Cargados")
    if st.session_state.historial_cargas:
        st.dataframe(pd.DataFrame(st.session_state.historial_cargas), use_container_width=True, hide_index=True)
    else:
        st.caption("Aún no se han cargado archivos en esta sesión. También puede editar los saldos directamente en la pestaña '1. Balanza'.")

# ==============================================================================
# TAB 1: BALANZA DE COMPROBACIÓN EDITABLE DEL PERÍODO ACTIVO
# ==============================================================================
with tab_balanza:
    st.subheader(f"Balanza de Comprobación Ajustada — Período {periodo_activo}")
    st.caption("Si un año previo no tenía datos cargados, el sistema lo inicializa en 0.00 y lo actualiza al instante al editar o cargar archivos.")

    edited_df = st.data_editor(
        st.session_state.periodos_data[periodo_activo],
        use_container_width=True,
        num_rows="fixed",
        disabled=["codigo", "cuenta", "categoria", "naturaleza", "anexo_ir2", "saldo_final"],
        column_config={
            "codigo": st.column_config.TextColumn("Código"),
            "cuenta": st.column_config.TextColumn("Nombre de Cuenta"),
            "categoria": st.column_config.TextColumn("Grupo Financiero"),
            "naturaleza": st.column_config.TextColumn("Naturaleza"),
            "anexo_ir2": st.column_config.TextColumn("Ref. IR-2"),
            "saldo_inicial": st.column_config.NumberColumn("Saldo Inicial (RD$)", format="%.2f"),
            "debitos": st.column_config.NumberColumn("Débitos (RD$)", format="%.2f"),
            "creditos": st.column_config.NumberColumn("Créditos (RD$)", format="%.2f"),
            "saldo_final": st.column_config.NumberColumn("Saldo Final (RD$)", format="%.2f"),
        },
        key=f"editor_{periodo_activo}"
    )

    df_calc = calcular_saldos(edited_df)
    st.session_state.periodos_data[periodo_activo] = df_calc

    total_debitos = df_calc["debitos"].sum()
    total_creditos = df_calc["creditos"].sum()
    diferencia_balanza = round(total_debitos - total_creditos, 2)

    col_m1, col_m2, col_m3 = st.columns(3)
    col_m1.metric("Total Débitos (RD$)", f"{total_debitos:,.2f}")
    col_m2.metric("Total Créditos (RD$)", f"{total_creditos:,.2f}")
    col_m3.metric("Diferencia Cuadre (RD$)", f"{diferencia_balanza:,.2f}")

    if abs(diferencia_balanza) > 0.01:
        st.error(f"Alerta de Auditoría ({periodo_activo}): Descuadre de RD$ {diferencia_balanza:,.2f} entre débitos y créditos.")
    else:
        st.success(f"Balanza {periodo_activo} cuadrada correctamente (Débitos = Créditos).")

# ==============================================================================
# CÁLCULOS CENTRALIZADOS PARA EL PERÍODO ACTIVO Y EL PERÍODO COMPARATIVO
# ==============================================================================
m_actual = calcular_metricas_periodo(df_calc, tasa_isr, tasa_activos, ant_actual, ret_actual)

df_prev = st.session_state.periodos_data[periodo_comparativo]
params_prev = st.session_state.periodos_params[periodo_comparativo]
m_previo = calcular_metricas_periodo(df_prev, tasa_isr, tasa_activos, params_prev["anticipos"], params_prev["retenciones"])

# ==============================================================================
# TAB 2: ESTADOS FINANCIEROS (ANEXO A1 Y ANEXO B1)
# ==============================================================================
with tab_eeff:
    col_esf, col_er = st.columns(2)

    with col_esf:
        st.subheader(f"Anexo A1: Estado de Situación Financiera ({periodo_activo})")
        df_a1 = df_calc[df_calc["categoria"].isin([
            "Activo Corriente", "Activo No Corriente",
            "Pasivo Corriente", "Pasivo No Corriente", "Patrimonio"
        ])][["anexo_ir2", "cuenta", "categoria", "saldo_final"]]
        st.dataframe(df_a1, use_container_width=True, hide_index=True)

        ecuacion_patrimonial = round(m_actual["total_activos"] - (m_actual["total_pasivos"] + m_actual["patrimonio_base"] + m_actual["utilidad_contable"]), 2)
        st.metric("Total Activos (RD$)", f"{m_actual['total_activos']:,.2f}")
        st.metric("Total Pasivos + Patrimonio + Resultado (RD$)", f"{(m_actual['total_pasivos'] + m_actual['patrimonio_base'] + m_actual['utilidad_contable']):,.2f}")
        if abs(ecuacion_patrimonial) > 0.01:
            st.warning(f"Diferencia en Ecuación Contable: RD$ {ecuacion_patrimonial:,.2f}")

    with col_er:
        st.subheader(f"Anexo B1: Estado de Resultados ({periodo_activo})")
        df_b1 = df_calc[df_calc["categoria"].isin([
            "Ingresos", "Costos", "Gastos Operativos", "Gastos Financieros", "Gastos No Deducibles"
        ])][["anexo_ir2", "cuenta", "categoria", "saldo_final"]]
        st.dataframe(df_b1, use_container_width=True, hide_index=True)

        st.metric("Utilidad Bruta (RD$)", f"{m_actual['utilidad_bruta']:,.2f}")
        st.metric("Utilidad Neta Contable Antes de ISR (RD$)", f"{m_actual['utilidad_contable']:,.2f}")

# ==============================================================================
# TAB 3: LIQUIDACIÓN DECLARACIÓN JURADA IR-2
# ==============================================================================
with tab_ir2:
    st.subheader(f"Declaración Jurada Anual IR-2 | Período {periodo_activo}")
    resumen_ir2_actual = construir_tabla_ir2(m_actual, tasa_isr, tasa_activos)
    df_resumen_ir2 = pd.DataFrame(list(resumen_ir2_actual.items()), columns=["Casilla / Concepto IR-2", f"Valor {periodo_activo} (RD$)"])
    st.table(df_resumen_ir2.style.format({f"Valor {periodo_activo} (RD$)": "{:,.2f}"}))

# ==============================================================================
# TAB 4: COMPARATIVO INTERANUAL (AÑO PREVIO VS AÑO ACTUAL)
# ==============================================================================
with tab_comp:
    st.subheader(f"Análisis Comparativo Interanual: {periodo_comparativo} vs {periodo_activo}")

    if df_prev["saldo_final"].abs().sum() == 0:
        st.info(
            f"El año previo **{periodo_comparativo}** se encuentra actualmente en **0.00** porque no se han cargado datos previos. "
            f"En cuanto cargue el archivo del {periodo_comparativo} (o lo edite en la pestaña Balanza), las variaciones se recalcularán automáticamente."
        )

    df_comp_view = pd.merge(
        df_calc[["codigo", "anexo_ir2", "cuenta", "categoria", "saldo_final"]].rename(columns={"saldo_final": f"Saldo {periodo_activo} (RD$)"}),
        df_prev[["codigo", "saldo_final"]].rename(columns={"saldo_final": f"Saldo {periodo_comparativo} (RD$)"}),
        on="codigo"
    )
    df_comp_view = df_comp_view[["codigo", "anexo_ir2", "cuenta", "categoria", f"Saldo {periodo_comparativo} (RD$)", f"Saldo {periodo_activo} (RD$)"]]
    df_comp_view["Variación Absoluta (RD$)"] = df_comp_view[f"Saldo {periodo_activo} (RD$)"] - df_comp_view[f"Saldo {periodo_comparativo} (RD$)"]
    df_comp_view["Variación (%)"] = np.where(
        df_comp_view[f"Saldo {periodo_comparativo} (RD$)"] != 0,
        (df_comp_view["Variación Absoluta (RD$)"] / df_comp_view[f"Saldo {periodo_comparativo} (RD$)"]) * 100.0,
        np.where(df_comp_view[f"Saldo {periodo_activo} (RD$)"] != 0, 100.0, 0.0)
    )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric(f"Activos {periodo_comparativo}", f"RD$ {m_previo['total_activos']:,.2f}")
    c2.metric(f"Activos {periodo_activo}", f"RD$ {m_actual['total_activos']:,.2f}", delta=f"{m_actual['total_activos'] - m_previo['total_activos']:,.2f}")
    c3.metric(f"Ingresos {periodo_comparativo}", f"RD$ {m_previo['ingresos']:,.2f}")
    c4.metric(f"Ingresos {periodo_activo}", f"RD$ {m_actual['ingresos']:,.2f}", delta=f"{m_actual['ingresos'] - m_previo['ingresos']:,.2f}")

    st.dataframe(
        df_comp_view.style.format({
            f"Saldo {periodo_comparativo} (RD$)": "{:,.2f}",
            f"Saldo {periodo_activo} (RD$)": "{:,.2f}",
            "Variación Absoluta (RD$)": "{:,.2f}",
            "Variación (%)": "{:+.2f}%"
        }),
        use_container_width=True,
        hide_index=True
    )

# ==============================================================================
# TAB 5: REPORTE DE DICTAMEN FINAL, PRUEBAS FORENSES Y EXPORTACIÓN
# ==============================================================================
with tab_forense:
    st.subheader("Hallazgos Automáticos de Auditoría Fiscal y Forense")

    hallazgos = []
    if abs(diferencia_balanza) > 0.01:
        hallazgos.append(("ALTA", f"Descuadre en Balanza {periodo_activo}", f"Diferencia de RD$ {diferencia_balanza:,.2f} entre débitos y créditos."))
    if m_actual["ingresos"] > 0 and (m_actual["gastos_no_ded"] / m_actual["ingresos"]) > 0.05:
        hallazgos.append(("MEDIA", "Proporción elevada de Gastos No Deducibles", f"Los gastos no admitidos representan el {(m_actual['gastos_no_ded']/m_actual['ingresos'])*100:.2f}% de los ingresos."))
    if m_actual["impuesto_activos"] > m_actual["isr_liquidado"] and m_actual["ingresos"] > 0:
        hallazgos.append(("MEDIA", "Tributación por Impuesto a los Activos", "El 1% de activos supera el ISR liquidado; verificar activos exentos o pérdidas trasladables."))
    if m_actual["activo_cte"] < m_actual["pasivo_cte"] and m_actual["pasivo_cte"] > 0:
        hallazgos.append(("INFORMATIVA", "Razón Corriente menor a 1.0", "Los pasivos corrientes superan los activos corrientes (riesgo de liquidez)."))

    if not hallazgos:
        st.success("No se detectaron alertas críticas de cuadre o inconsistencias fiscales en los saldos actuales.")
    else:
        st.dataframe(pd.DataFrame(hallazgos, columns=["Severidad", "Hallazgo", "Detalle Técnico"]), use_container_width=True, hide_index=True)

    st.divider()
    st.subheader("Reporte de Dictamen Final Oficial ICPARD")

    col_d1, col_d2, col_d3 = st.columns(3)
    with col_d1:
        fecha_cierre_txt = st.text_input("Fecha de Cierre del Balance:", value=f"31 de diciembre de {periodo_activo}")
        registro_icpard_txt = st.text_input("Número de Registro en el ICPARD:", value="")
    with col_d2:
        socio_encargo_txt = st.text_input("Socio del Encargo:", value="Lic. Pedro Baldera Rondón, CPA, AFA")
        escenario_720 = st.selectbox(
            "Anexo 1 — NIA 720 (Otra Información):",
            [
                "Recibidas previamente a la emisión del informe",
                "Recibidas parcialmente previo a la emisión",
                "No recibidas previo a la emisión",
                "No existe Otra Información"
            ]
        )
    with col_d3:
        asunto_desc_in = st.text_input("Asunto Clave — Descripción del asunto:", value="Conciliación contable-fiscal (Anexo B1 / IR-2) y reconocimiento de ingresos y activos.")
        asunto_just_in = st.text_input("Asunto Clave — Por qué fue de mayor importancia:", value="Materialidad y efecto potencial en la determinación de la renta neta imponible e impuesto determinado.")
        asunto_trat_in = st.text_input("Asunto Clave — Cómo fue tratado en la auditoría:", value="Pruebas sustantivas sobre registros, verificación de partidas y conciliación con las bases fiscales vigentes.")

    dictamen_final_texto = construir_dictamen_02_completo(
        empresa=empresa,
        rnc=rnc,
        periodo_actual=periodo_activo,
        fecha_cierre_texto=fecha_cierre_txt,
        m_act=m_actual,
        socio_encargo=socio_encargo_txt,
        registro_icpard=registro_icpard_txt if registro_icpard_txt.strip() else "[número de registro en el ICPARD]",
        asunto_desc=asunto_desc_in,
        asunto_just=asunto_just_in,
        asunto_trat=asunto_trat_in,
        escenario_nia720=escenario_720
    )

    st.text_area("Vista Previa — Reporte de Dictamen Final:", value=dictamen_final_texto, height=340)

    st.divider()
    st.subheader("Generación de Informe Integral (Período Individual o Comparativo)")
    tipo_informe = st.radio(
        "Seleccione el alcance del informe:",
        [f"Informe Individual ({periodo_activo})", f"Informe Comparativo ({periodo_comparativo} vs {periodo_activo})"],
        horizontal=True
    )

    incluir_comparativo = "Comparativo" in tipo_informe
    texto_informe = generar_informe_texto(
        empresa,
        rnc,
        periodo_activo,
        periodo_comparativo,
        m_actual,
        m_previo if incluir_comparativo else None,
        dictamen_final_txt=dictamen_final_texto
    )

    st.text_area("Vista Previa del Informe Ejecutivo + Dictamen Final:", value=texto_informe, height=280)

    col_dl1, col_dl2, col_dl3 = st.columns(3)
    with col_dl1:
        st.download_button(
            label="Descargar Reporte de Dictamen Final (.txt)",
            data=dictamen_final_texto.encode("utf-8"),
            file_name=f"Reporte_Dictamen_Final_BASA_{rnc}_{periodo_activo}.txt",
            mime="text/plain"
        )
    with col_dl2:
        st.download_button(
            label="Descargar Informe Integral (.txt)",
            data=texto_informe.encode("utf-8"),
            file_name=f"Informe_Auditoria_BASA_{rnc}_{periodo_activo}.txt",
            mime="text/plain"
        )
    with col_dl3:
        excel_bytes = generar_excel_multiperiodo(
            st.session_state.periodos_data,
            empresa,
            rnc,
            periodo_activo,
            periodo_comparativo,
            tasa_isr,
            tasa_activos,
            st.session_state.periodos_params,
            texto_informe
        )
        st.download_button(
            label="Descargar Papel de Trabajo Multi-Período (.xlsx)",
            data=excel_bytes,
            file_name=f"BASA_IR2_Multiperiodo_{rnc}_{periodo_comparativo}_vs_{periodo_activo}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
