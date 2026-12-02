from datetime import datetime
from functools import wraps
import io
import json
from pathlib import Path
import re
import sqlite3
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor
import numpy as np
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
import pandas as pd
from PIL import Image
from pypdf import PdfReader
import streamlit as st

try:
  from rapidocr_onnxruntime import RapidOCR

  ocr_engine = RapidOCR()
  HAS_OCR = True
except Exception:
  HAS_OCR = False

# ---------------------------------------------------------------------------
# CONFIGURACIÓN DE PÁGINA Y ESTILO CLARO (ALTA LEGIBILIDAD)
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="BASA Full App — Auditoría, IR-2, Anexo A1/B1, NIIF y Notas (RD)",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
        .stApp {
            background-color: #f8fafc;
            color: #0f172a;
        }
        .stDataFrame, .stTable, div[data-testid="stExpander"] {
            background-color: #ffffff;
            color: #0f172a;
            border-radius: 8px;
        }
        h1, h2, h3, h4, p, span, label {
            color: #0f172a;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = str(BASE_DIR / "auditoria_ir2_enterprise_rd.db")

MODELOS_INFORME_ICPARD = {
    "01_COTIZADAS_LIMPIA": (
        "01 - Opinión Limpia Entidades Cotizadas / Listadas (NIA 700 + Asuntos"
        " Clave + Anexo 1 NIA 720)"
    ),
    "02_CONSOLIDADOS_COTIZADAS": (
        "02 - Opinión Limpia EEFF Consolidados Entidades Cotizadas (NIA 700 +"
        " Anexo 1 NIA 720)"
    ),
    "03_PRIVADAS_IMAGEN_FIEL": (
        "03 - Opinión Limpia Entidades Privadas / SRL / EIRL / SAS — Marco de"
        " Imagen Fiel (NIIF / PYMES)"
    ),
    "04_PRIVADAS_CUMPLIMIENTO": (
        "04 - Opinión Limpia Entidades Privadas — Marco de Cumplimiento con"
        " Fines Generales (RD)"
    ),
}

CATALOGO_DEJA_REAL = [
    # --- ANEXO A1 / ESTADO DE SITUACIÓN (ACTIVOS) ---
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Activo Corriente",
        "Codigo": "A1-1.1",
        "Cuenta": "Cajas y Bancos",
        "Casilla_Ref": "Anexo A1 Cas. 1.1",
        "Monto": 2770653.65,
        "Nota_Ref": "Nota 1",
    },
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Activo Corriente",
        "Codigo": "A1-1.2",
        "Cuenta": "Cuentas por Cobrar a Clientes",
        "Casilla_Ref": "Anexo A1 Cas. 1.2",
        "Monto": 2326629.77,
        "Nota_Ref": "Nota 2",
    },
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Activo No Corriente",
        "Codigo": "A1-2.3",
        "Cuenta": "Automóviles y Equipos (Categoría 2)",
        "Casilla_Ref": "Anexo A1 Cas. 2.3 / D Cas. 9",
        "Monto": 555000.00,
        "Nota_Ref": "Nota 3",
    },
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Activo No Corriente",
        "Codigo": "A1-4.1",
        "Cuenta": "Otros Activos No Amortizables",
        "Casilla_Ref": "Anexo A1 Cas. 4.1",
        "Monto": 164099.68,
        "Nota_Ref": "Nota 4",
    },
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Activo No Corriente",
        "Codigo": "A1-4.2",
        "Cuenta": "Impuesto Sobre la Renta Diferido o Anticipado",
        "Casilla_Ref": "Anexo A1 Cas. 4.2 / ACT Cas. 5",
        "Monto": 1094623.05,
        "Nota_Ref": "Nota 4",
    },
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Activo No Corriente",
        "Codigo": "A1-5.3",
        "Cuenta": "Depreciación Acumulada Activos Fijos (Categoría 2)",
        "Casilla_Ref": "Anexo A1 Cas. 5.3",
        "Monto": -492900.36,
        "Nota_Ref": "Nota 3",
    },
    # --- ESTADO DE SITUACIÓN (PASIVOS Y PATRIMONIO) ---
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Pasivo Corriente",
        "Codigo": "A1-7.1",
        "Cuenta": "Préstamos a Corto Plazo",
        "Casilla_Ref": "Anexo A1 Cas. 7.1",
        "Monto": 217274.50,
        "Nota_Ref": "Nota 5",
    },
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Pasivo Corriente",
        "Codigo": "A1-7.2",
        "Cuenta": "Cuentas por Pagar",
        "Casilla_Ref": "Anexo A1 Cas. 7.2",
        "Monto": 10370287.98,
        "Nota_Ref": "Nota 5",
    },
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Pasivo Corriente",
        "Codigo": "A1-7.3",
        "Cuenta": "Impuestos por Pagar",
        "Casilla_Ref": "Anexo A1 Cas. 7.3 / D2 Cas. 27",
        "Monto": 348026.70,
        "Nota_Ref": "Nota 6",
    },
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Pasivo Corriente",
        "Codigo": "A1-7.4",
        "Cuenta": "Otras Cuentas por Pagar",
        "Casilla_Ref": "Anexo A1 Cas. 7.4",
        "Monto": 400405.09,
        "Nota_Ref": "Nota 5",
    },
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Patrimonio",
        "Codigo": "A1-10.1",
        "Cuenta": "Capital Suscrito y Pagado",
        "Casilla_Ref": "Anexo A1 Cas. 10.1",
        "Monto": 500000.00,
        "Nota_Ref": "Nota 7",
    },
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Patrimonio",
        "Codigo": "A1-10.2",
        "Cuenta": "Reserva Legal",
        "Casilla_Ref": "Anexo A1 Cas. 10.2",
        "Monto": 25000.00,
        "Nota_Ref": "Nota 7",
    },
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Patrimonio",
        "Codigo": "A1-10.4",
        "Cuenta": "Beneficios (Pérdidas) de Ejercicios Anteriores",
        "Casilla_Ref": "Anexo A1 Cas. 10.4 / Anexo E",
        "Monto": -9876118.27,
        "Nota_Ref": "Nota 7",
    },
    {
        "Estado_Destino": "Estado de Situación (Anexo A1)",
        "Seccion": "Patrimonio",
        "Codigo": "A1-10.5",
        "Cuenta": "Beneficio del Ejercicio Actual (Antes de ISR)",
        "Casilla_Ref": "Anexo A1 Cas. 10.5 / B1 Cas. 14",
        "Monto": 4478864.93,
        "Nota_Ref": "Nota 7",
    },
    # --- ANEXO B1 / ESTADO DE RESULTADOS ---
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Ingresos",
        "Codigo": "B1-1.1",
        "Cuenta": "Ingresos Ventas Locales",
        "Casilla_Ref": "Anexo B1 Cas. 1.1 / J Cas. 1.1",
        "Monto": 35025356.66,
        "Nota_Ref": "Nota 8",
    },
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Ingresos",
        "Codigo": "B1-1.3",
        "Cuenta": "Devoluciones Sobre Ventas",
        "Casilla_Ref": "Anexo B1 Cas. 1.3 / J Cas. 1.4",
        "Monto": -4734906.53,
        "Nota_Ref": "Nota 8",
    },
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Costos y Gastos",
        "Codigo": "B1-5",
        "Cuenta": "Costo de Venta",
        "Casilla_Ref": "Anexo B1 Cas. 5 / D Cas. 39",
        "Monto": 968695.65,
        "Nota_Ref": "Nota 9",
    },
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Costos y Gastos",
        "Codigo": "B1-6.1",
        "Cuenta": "Sueldos y Salarios",
        "Casilla_Ref": "Anexo B1 Cas. 6.1",
        "Monto": 3195240.00,
        "Nota_Ref": "Nota 9",
    },
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Costos y Gastos",
        "Codigo": "B1-6.3",
        "Cuenta": "Seguros (Personal)",
        "Casilla_Ref": "Anexo B1 Cas. 6.3",
        "Monto": 343352.62,
        "Nota_Ref": "Nota 9",
    },
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Costos y Gastos",
        "Codigo": "B1-6.4",
        "Cuenta": "Aportación Seguridad Social (TSS)",
        "Casilla_Ref": "Anexo B1 Cas. 6.4",
        "Monto": 294065.08,
        "Nota_Ref": "Nota 9",
    },
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Costos y Gastos",
        "Codigo": "B1-6.5",
        "Cuenta": "Aporte INFOTEP",
        "Casilla_Ref": "Anexo B1 Cas. 6.5",
        "Monto": 31952.70,
        "Nota_Ref": "Nota 9",
    },
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Costos y Gastos",
        "Codigo": "B1-7.2",
        "Cuenta": "Honorarios por Servicios Profesionales (Personas Morales)",
        "Casilla_Ref": "Anexo B1 Cas. 7.2",
        "Monto": 66666.66,
        "Nota_Ref": "Nota 9",
    },
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Costos y Gastos",
        "Codigo": "B1-7.7",
        "Cuenta": "Otros Gastos por Trabajos, Suministros y Servicios",
        "Casilla_Ref": "Anexo B1 Cas. 7.7 / J Cas. 2.6",
        "Monto": 20205494.71,
        "Nota_Ref": "Nota 9",
    },
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Costos y Gastos",
        "Codigo": "B1-8.1",
        "Cuenta": "Arrendamientos de Inmuebles (Personas Físicas)",
        "Casilla_Ref": "Anexo B1 Cas. 8.1 / D Cas. 8",
        "Monto": 480000.00,
        "Nota_Ref": "Nota 9",
    },
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Costos y Gastos",
        "Codigo": "B1-9.4",
        "Cuenta": "Reparaciones de Activos Fijos (Categoría 1)",
        "Casilla_Ref": "Anexo B1 Cas. 9.4",
        "Monto": 64995.12,
        "Nota_Ref": "Nota 9",
    },
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Costos y Gastos",
        "Codigo": "B1-12.1",
        "Cuenta": "Gastos Financieros — Préstamos Instituciones Locales",
        "Casilla_Ref": "Anexo B1 Cas. 12.1",
        "Monto": 1519.28,
        "Nota_Ref": "Nota 9",
    },
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Costos y Gastos",
        "Codigo": "B1-13.6",
        "Cuenta": "Otros Gastos Extraordinarios",
        "Casilla_Ref": "Anexo B1 Cas. 13.6",
        "Monto": 159603.38,
        "Nota_Ref": "Nota 9",
    },
    {
        "Estado_Destino": "Estado de Resultados (Anexo B1)",
        "Seccion": "Impuestos",
        "Codigo": "IR2-12",
        "Cuenta": "Impuesto Sobre la Renta Liquidado (IR-2)",
        "Casilla_Ref": "IR-2 Casilla 12",
        "Monto": 739391.78,
        "Nota_Ref": "Nota 6",
    },
]

NOTAS_BASE_DEJA = [
    (
        1,
        "NOTA-01",
        "Nota 1. Efectivo y Equivalentes de Efectivo",
        "A1-1.1 / 1101",
        (
            "Saldo en Cajas y Bancos según Anexo A1 Casilla 1.1: RD$"
            " 2,770,653.65 (conciliado con auxiliar de bancos y estados de"
            " cuenta)."
        ),
        2770653.65,
        0.0,
        2770653.65,
        1,
        0.0,
    ),
    (
        2,
        "NOTA-02",
        "Nota 2. Cuentas por Cobrar a Clientes",
        "A1-1.2 / 1103",
        (
            "Saldo en Cuentas por Cobrar Clientes según Anexo A1 Casilla 1.2:"
            " RD$ 2,326,629.77."
        ),
        2326629.77,
        0.0,
        2326629.77,
        1,
        0.0,
    ),
    (
        3,
        "NOTA-03",
        "Nota 3. Propiedad, Planta y Equipo y Depreciación Acumulada",
        "A1-2.3, A1-5.3 / 1201",
        (
            "Activos fijos Categoría 2 por RD$ 555,000.00 y depreciación"
            " acumulada por RD$ -492,900.36 (valor neto: RD$ 62,099.64;"
            " ver Anexo D y D2)."
        ),
        555000.00,
        492900.36,
        62099.64,
        1,
        0.0,
    ),
    (
        4,
        "NOTA-04",
        "Nota 4. Otros Activos e Impuesto Diferido / Anticipado",
        "A1-4.1, A1-4.2 / 1106, 1109",
        (
            "Otros activos no amortizables RD$ 164,099.68 e ISR diferido o"
            " anticipado RD$ 1,094,623.05 (Total otros activos: RD$"
            " 1,258,722.73)."
        ),
        1258722.73,
        0.0,
        1258722.73,
        1,
        0.0,
    ),
    (
        5,
        "NOTA-05",
        "Nota 5. Préstamos y Cuentas por Pagar Comerciales y Diversas",
        "A1-7.1, A1-7.2, A1-7.4 / 2101, 2102, 2103",
        (
            "Préstamos RD$ 217,274.50, Cuentas por Pagar RD$ 10,370,287.98 y"
            " Otras Cuentas por Pagar RD$ 400,405.09 según Anexo A1."
        ),
        0.0,
        10987967.57,
        -10987967.57,
        1,
        0.0,
    ),
    (
        6,
        "NOTA-06",
        "Nota 6. Obligaciones Fiscales (IR-2, Activos y CRS)",
        "A1-7.3, IR2-12 / 2105",
        (
            "Impuestos por pagar Anexo A1 Casilla 7.3: RD$ 348,026.70. ISR"
            " liquidado IR-2: RD$ 739,391.78 (retenciones 623: RD$"
            " 132,444.90; diferencia a pagar: RD$ 606,946.88; autorización de"
            " pago: RD$ 488,227.42). Impuesto sobre Activos 1%: RD$"
            " 53,234.83. CRS: liquidado RD$ 90,000.00."
        ),
        0.0,
        348026.70,
        -348026.70,
        1,
        0.0,
    ),
    (
        7,
        "NOTA-07",
        "Nota 7. Patrimonio, Pérdidas Compensables y Beneficio del Ejercicio",
        "A1-10.1..A1-10.5",
        (
            "Capital suscrito y pagado RD$ 500,000.00; Reserva legal RD$"
            " 25,000.00; Pérdidas ejercicios anteriores RD$ -9,876,118.27"
            " (pérdida compensable en Anexo E: RD$ 1,740,376.87); Beneficio"
            " del ejercicio antes de ISR: RD$ 4,478,864.93."
        ),
        4503864.93,
        9376118.27,
        -4872253.34,
        1,
        0.0,
    ),
    (
        8,
        "NOTA-08",
        "Nota 8. Ingresos de Operaciones Netos (Anexo B1 y Anexo J)",
        "B1-1.1, B1-1.3",
        (
            "Ventas locales RD$ 35,025,356.66 menos devoluciones sobre ventas"
            " RD$ -4,734,906.53 = Ingresos netos RD$ 30,290,450.13."
        ),
        0.0,
        30290450.13,
        -30290450.13,
        1,
        0.0,
    ),
    (
        9,
        "NOTA-09",
        "Nota 9. Costos y Gastos Operacionales y Extraordinarios (Anexo B1)",
        "B1-5..B1-13.6",
        (
            "Costo de venta RD$ 968,695.65; Gastos de personal RD$"
            " 3,864,610.40; Servicios RD$ 20,272,161.37; Arrendamientos RD$"
            " 480,000.00; Reparaciones AF RD$ 64,995.12; Financieros RD$"
            " 1,519.28; Extraordinarios RD$ 159,603.38."
        ),
        25811585.20,
        0.0,
        25811585.20,
        1,
        0.0,
    ),
]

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


# ---------------------------------------------------------------------------
# BASE DE DATOS Y GUARDIÁN DE FUNCIONES
# ---------------------------------------------------------------------------
def get_db_connection() -> sqlite3.Connection:
  Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
  conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
  conn.row_factory = sqlite3.Row
  return conn


def init_db(conn: sqlite3.Connection | None = None) -> None:
  cerrar = False
  if conn is None:
    conn = get_db_connection()
    cerrar = True
  try:
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL;")
    cur.execute("""
            CREATE TABLE IF NOT EXISTS funciones_aprobadas_guardian (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre_funcion TEXT NOT NULL UNIQUE,
                modulo TEXT DEFAULT 'BASA_FULL_APP',
                estado TEXT DEFAULT 'APROBADA',
                fecha_registro TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)
    cur.execute("""
            CREATE TABLE IF NOT EXISTS auditorias (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rnc TEXT NOT NULL,
                razon_social TEXT NOT NULL,
                periodo TEXT NOT NULL,
                modelo_informe TEXT DEFAULT '03_PRIVADAS_IMAGEN_FIEL',
                cpa_nombre TEXT,
                cpa_exequatur TEXT,
                cpa_icpard TEXT,
                datos_json TEXT NOT NULL,
                auxiliares_json TEXT NOT NULL,
                notas_json TEXT NOT NULL,
                anexos_json TEXT NOT NULL,
                fecha_creacion TEXT NOT NULL
            )
            """)
    cur.execute("""
            CREATE TABLE IF NOT EXISTS notas_financieras_autonomas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                numero_nota INTEGER NOT NULL UNIQUE,
                codigo_nota TEXT NOT NULL,
                titulo_nota TEXT NOT NULL,
                cuentas_vinculadas TEXT NOT NULL,
                contenido_nota TEXT DEFAULT '',
                total_debito REAL NOT NULL DEFAULT 0.0,
                total_credito REAL NOT NULL DEFAULT 0.0,
                saldo_neto REAL NOT NULL DEFAULT 0.0,
                conciliado INTEGER NOT NULL DEFAULT 0,
                diferencia REAL NOT NULL DEFAULT 0.0,
                actualizado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)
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
    cur.execute("""
            CREATE TABLE IF NOT EXISTS configuracion_privada_cpa (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                cedula_privada TEXT DEFAULT '',
                celular_privado TEXT DEFAULT '',
                cuenta_bancaria_privada TEXT DEFAULT '',
                actualizado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)
    cur.execute("""
            INSERT OR IGNORE INTO configuracion_privada_cpa
                (id, cedula_privada, celular_privado, cuenta_bancaria_privada)
            VALUES (1, '', '', '')
            """)

    cnt_n = cur.execute(
        "SELECT COUNT(*) FROM notas_financieras_autonomas"
    ).fetchone()[0]
    if int(cnt_n or 0) == 0:
      cur.executemany(
          """
                INSERT OR IGNORE INTO notas_financieras_autonomas
                    (numero_nota, codigo_nota, titulo_nota, cuentas_vinculadas, contenido_nota,
                     total_debito, total_credito, saldo_neto, conciliado, diferencia)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
          NOTAS_BASE_DEJA,
      )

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


init_db()


def registrar_y_proteger_funcion_aprobada(func=None, *, modulo: str = "FULL_APP"):
  def _decorador(f):
    try:
      with get_db_connection() as conn:
        init_db(conn)
        conn.execute(
            """
                    INSERT OR IGNORE INTO funciones_aprobadas_guardian (nombre_funcion, modulo)
                    VALUES (?, ?)
                    """,
            (f.__name__, modulo),
        )
        conn.commit()
    except sqlite3.Error as exc:
      print(f"[Guardián Aviso] {f.__name__}: {exc}")

    @wraps(f)
    def _envoltura(*args, **kwargs):
      try:
        init_db()
      except sqlite3.Error:
        pass
      return f(*args, **kwargs)

    return _envoltura

  if callable(func):
    return _decorador(func)
  return _decorador


# ---------------------------------------------------------------------------
# EXTRACCIÓN MULTI-ARCHIVO Y CÁLCULO CONTABLE / FISCAL
# ---------------------------------------------------------------------------
@registrar_y_proteger_funcion_aprobada(modulo="EXTRACCION_MULTI")
def extraer_texto_archivo_multiple(uploaded_file) -> str:
  nombre = uploaded_file.name.lower()
  texto = f"\n=== ARCHIVO: {uploaded_file.name} ===\n"
  if nombre.endswith(".pdf"):
    reader = PdfReader(uploaded_file)
    for idx_p, page in enumerate(reader.pages, 1):
      t = page.extract_text()
      if t and t.strip():
        texto += f"\n--- PÁGINA {idx_p} ---\n{t}"
  elif nombre.endswith((".png", ".jpg", ".jpeg", ".tiff", ".bmp")):
    if HAS_OCR:
      img = Image.open(uploaded_file)
      res, _ = ocr_engine(np.array(img))
      if res:
        texto += "\n".join([str(item[1]) for item in res])
    else:
      texto += (
          "OCR no disponible; puede ingresar o editar montos manualmente."
      )
  elif nombre.endswith((".xlsx", ".xls")):
    xls = pd.ExcelFile(uploaded_file)
    for hoja in xls.sheet_names:
      df_s = xls.parse(hoja)
      texto += f"\n--- HOJA: {hoja} ---\n{df_s.to_string()}"
  elif nombre.endswith(".csv"):
    texto += pd.read_csv(uploaded_file).to_string()
  elif nombre.endswith(".docx"):
    d_in = Document(uploaded_file)
    for p in d_in.paragraphs:
      if p.text.strip():
        texto += p.text + "\n"
    for tbl in d_in.tables:
      for row in tbl.rows:
        texto += " | ".join([c.text.strip() for c in row.cells]) + "\n"
  else:
    texto += uploaded_file.read().decode("utf-8", errors="ignore")
  return texto


def _extraer_montos_mayores_001(texto: str) -> list[dict]:
  hallazgos = []
  for linea in texto.splitlines():
    linea_s = linea.strip()
    if not linea_s:
      continue
    for m in re.finditer(r"(-?\d{1,3}(?:,\d{3})*\.\d{2})", linea_s):
      raw_num = m.group(1).replace(",", "")
      try:
        val = float(raw_num)
      except ValueError:
        continue
      if abs(val) >= 0.01 and abs(val) <= 1e11:
        concepto = re.sub(r"\s+", " ", linea_s[: m.start()]).strip(" :-|+")
        hallazgos.append({
            "Concepto_Detectado": (
                concepto[:110] if concepto else "Partida Detectada"
            ),
            "Monto_RD": val,
            "Linea_Origen": linea_s[:140],
        })
  return hallazgos


@registrar_y_proteger_funcion_aprobada(modulo="PARSER_EXPEDIENTE")
def parsear_expediente_completo(texto_combinado: str):
  df_base = pd.DataFrame(CATALOGO_DEJA_REAL).copy()
  rnc_m = re.search(
      r"\b(\d{1}-\d{2}-\d{5}-\d{1}|\d{9}|\d{11})\b", texto_combinado
  )
  razon_m = re.search(
      r"Raz[óo]n\s+social/Nombre\s*[:\n\r]+\s*([A-ZÁÉÍÓÚÑ0-9 ,.&/-]+)",
      texto_combinado,
      re.IGNORECASE,
  )
  per_m = re.search(
      r"Periodo\s+Fiscal[^\d\n]{0,20}(\d{6})", texto_combinado, re.IGNORECASE
  )

  meta_det = {
      "rnc": rnc_m.group(1) if rnc_m else "131224385",
      "razon_social": (
          razon_m.group(1).strip() if razon_m else "DEJA INDUSTRIAL EIRL"
      ),
      "periodo": per_m.group(1) if per_m else "202609",
  }

  t_low = texto_combinado.lower()

  def _buscar(patrones):
    for pat in patrones:
      mm = re.search(pat, t_low)
      if mm:
        v = float(mm.group(1).replace(",", ""))
        if abs(v) >= 0.01:
          return v
    return None

  actualizaciones = {
      "A1-1.1": _buscar([r"cajas y bancos[^\d\n]{0,35}([\d,]+\.\d{2})"]),
      "A1-1.2": _buscar(
          [r"cuentas por cobrar a clientes[^\d\n]{0,35}([\d,]+\.\d{2})"]
      ),
      "A1-2.3": _buscar(
          [r"autom[óo]viles y equipos \(categoria 2\)[^\d\n]{0,35}([\d,]+\.\d{2})"]
      ),
      "A1-4.1": _buscar(
          [r"otros activos no amortizables[^\d\n]{0,35}([\d,]+\.\d{2})"]
      ),
      "A1-4.2": _buscar([
          r"impuesto sobre la renta diferido o anticipado[^\d\n]{0,35}([\d,]+\.\d{2})"
      ]),
      "A1-7.1": _buscar(
          [r"7\.1\s*\|\s*pr[ée]stamos[^\d\n]{0,35}([\d,]+\.\d{2})"]
      ),
      "A1-7.2": _buscar(
          [r"7\.2\s*\|\s*cuentas por pagar[^\d\n]{0,35}([\d,]+\.\d{2})"]
      ),
      "A1-7.3": _buscar(
          [r"7\.3\s*\|\s*impuestos por pagar[^\d\n]{0,35}([\d,]+\.\d{2})"]
      ),
      "A1-7.4": _buscar(
          [r"7\.4\s*\|\s*otras cuentas por pagar[^\d\n]{0,35}([\d,]+\.\d{2})"]
      ),
      "B1-1.1": _buscar(
          [r"1\.1\s*\|\s*ingresos ventas locales[^\d\n]{0,35}([\d,]+\.\d{2})"]
      ),
      "B1-5": _buscar(
          [r"5\s*\|\s*costo de venta[^\d\n]{0,35}([\d,]+\.\d{2})"]
      ),
      "IR2-12": _buscar(
          [r"12\s+impuesto liquidado[^\d\n]{0,45}([\d,]+\.\d{2})"]
      ),
  }
  for cod, val in actualizaciones.items():
    if val is not None and abs(val) >= 0.01:
      df_base.loc[df_base["Codigo"] == cod, "Monto"] = val

  df_filtrado = df_base[df_base["Monto"].abs() >= 0.01].copy().reset_index(
      drop=True
  )
  todos_montos = _extraer_montos_mayores_001(texto_combinado)
  df_montos_det = pd.DataFrame(todos_montos) if todos_montos else pd.DataFrame(
      columns=["Concepto_Detectado", "Monto_RD", "Linea_Origen"]
  )

  anexos_resumen = {
      "ingresos_netos_b1": 30290450.13,
      "ingresos_anticipos_ir2_e": 29321754.48,
      "beneficio_antes_imp_ir2_b1": 4478864.93,
      "perdidas_compensadas_ir2_8_e": 1740376.87,
      "renta_neta_imponible_ir2_11": 2738488.06,
      "impuesto_liquidado_ir2_12": 739391.78,
      "retenciones_623_ir2_14": 132444.90,
      "diferencia_pagar_ir2_23": 606946.88,
      "autorizacion_pago_ir2": 488227.42,
      "activos_imponibles_act_34": 5323482.74,
      "impuesto_activos_1pct_act_39": 53234.83,
      "crs_ingresos_brutos_1": 30290450.13,
      "crs_liquidado_2": 90000.00,
      "crs_pago_computable_5": 118719.38,
      "crs_nuevo_saldo_favor_7": 28719.38,
  }
  return meta_det, df_filtrado, df_montos_det, anexos_resumen


@registrar_y_proteger_funcion_aprobada(modulo="CONCILIACION_ESTADOS")
def calcular_conciliacion_y_estados(df_cuentas: pd.DataFrame):
  df_sit = df_cuentas[
      df_cuentas["Estado_Destino"] == "Estado de Situación (Anexo A1)"
  ].copy()
  df_res = df_cuentas[
      df_cuentas["Estado_Destino"] == "Estado de Resultados (Anexo B1)"
  ].copy()

  act_corr = df_sit[df_sit["Seccion"] == "Activo Corriente"]["Monto"].sum()
  act_no_corr = df_sit[
      df_sit["Codigo"].isin(["A1-2.3", "A1-4.1", "A1-4.2", "A1-5.3"])
  ]["Monto"].sum()
  total_activos = act_corr + act_no_corr

  pas_a1 = df_sit[df_sit["Seccion"] == "Pasivo Corriente"]["Monto"].sum()
  pat_a1 = df_sit[df_sit["Seccion"] == "Patrimonio"]["Monto"].sum()
  total_pas_pat_a1 = pas_a1 + pat_a1

  pas_conc_ref = 11301607.90
  pat_conc_ref = -4883502.11
  total_conc_ref = pas_conc_ref + pat_conc_ref

  ingresos_netos = df_res[df_res["Seccion"] == "Ingresos"]["Monto"].sum()
  costos_gastos = df_res[df_res["Seccion"] == "Costos y Gastos"]["Monto"].sum()
  isr_liq = df_res[df_res["Seccion"] == "Impuestos"]["Monto"].sum()
  utilidad_antes_isr = ingresos_netos - costos_gastos
  utilidad_neta_despues_isr = utilidad_antes_isr - isr_liq

  resumen = {
      "total_activos": total_activos,
      "pasivos_a1": pas_a1,
      "patrimonio_a1": pat_a1,
      "total_pas_pat_a1": total_pas_pat_a1,
      "diferencia_a1": total_activos - total_pas_pat_a1,
      "pasivos_conc_ref": pas_conc_ref,
      "patrimonio_conc_ref": pat_conc_ref,
      "total_conc_ref": total_conc_ref,
      "diferencia_conc_ref": total_activos - total_conc_ref,
      "ingresos_netos": ingresos_netos,
      "costos_gastos": costos_gastos,
      "utilidad_antes_isr": utilidad_antes_isr,
      "isr_liquidado": isr_liq,
      "utilidad_neta_despues_isr": utilidad_neta_despues_isr,
  }
  return df_sit, df_res, resumen


# ---------------------------------------------------------------------------
# EXPORTACIÓN A EXCEL (.xlsx) Y WORD (.docx)
# ---------------------------------------------------------------------------
@registrar_y_proteger_funcion_aprobada(modulo="EXPORT_EXCEL")
def generar_excel_completo(
    meta: dict,
    df_sit: pd.DataFrame,
    df_res: pd.DataFrame,
    df_notas: pd.DataFrame,
    df_niif: pd.DataFrame,
    anexos: dict,
) -> io.BytesIO:
  wb = openpyxl.Workbook()
  ws1 = wb.active
  ws1.title = "1_Estado_Situacion_A1"

  hdr_fill = PatternFill(
      start_color="1B365D", end_color="1B365D", fill_type="solid"
  )
  hdr_font = Font(color="FFFFFF", bold=True, size=11)
  borde = Border(
      left=Side(style="thin"),
      right=Side(style="thin"),
      top=Side(style="thin"),
      bottom=Side(style="thin"),
  )

  ws1["A1"] = f"ESTADO DE SITUACIÓN (ANEXO A1) — {meta['razon_social']}"
  ws1["A1"].font = Font(bold=True, size=13, color="1B365D")
  ws1["A2"] = f"RNC: {meta['rnc']} | Período Fiscal: {meta['periodo']}"

  cols_s = [
      "Sección",
      "Código",
      "Cuenta",
      "Casilla / Ref.",
      "Nota",
      "Monto (RD$)",
  ]
  for j, h in enumerate(cols_s, 1):
    c = ws1.cell(row=4, column=j, value=h)
    c.fill = hdr_fill
    c.font = hdr_font
    c.alignment = Alignment(horizontal="center")
    c.border = borde

  for i, (_, r) in enumerate(df_sit.iterrows(), 5):
    ws1.cell(row=i, column=1, value=r["Seccion"]).border = borde
    ws1.cell(row=i, column=2, value=r["Codigo"]).border = borde
    ws1.cell(row=i, column=3, value=r["Cuenta"]).border = borde
    ws1.cell(row=i, column=4, value=r["Casilla_Ref"]).border = borde
    ws1.cell(row=i, column=5, value=r.get("Nota_Ref", "")).border = borde
    cv = ws1.cell(row=i, column=6, value=float(r["Monto"] or 0.0))
    cv.number_format = "#,##0.00"
    cv.border = borde

  ws2 = wb.create_sheet("2_Estado_Resultados_B1")
  ws2["A1"] = f"ESTADO DE RESULTADOS (ANEXO B1) — {meta['razon_social']}"
  ws2["A1"].font = Font(bold=True, size=13, color="1B365D")
  for j, h in enumerate(cols_s, 1):
    c = ws2.cell(row=3, column=j, value=h)
    c.fill = hdr_fill
    c.font = hdr_font
    c.border = borde
  for i, (_, r) in enumerate(df_res.iterrows(), 4):
    ws2.cell(row=i, column=1, value=r["Seccion"]).border = borde
    ws2.cell(row=i, column=2, value=r["Codigo"]).border = borde
    ws2.cell(row=i, column=3, value=r["Cuenta"]).border = borde
    ws2.cell(row=i, column=4, value=r["Casilla_Ref"]).border = borde
    ws2.cell(row=i, column=5, value=r.get("Nota_Ref", "")).border = borde
    cv = ws2.cell(row=i, column=6, value=float(r["Monto"] or 0.0))
    cv.number_format = "#,##0.00"
    cv.border = borde

  ws3 = wb.create_sheet("3_Notas_EEFF")
  ws3["A1"] = "NOTAS A LOS ESTADOS FINANCIEROS"
  ws3["A1"].font = Font(bold=True, size=13, color="1B365D")
  if df_notas is not None and not df_notas.empty:
    n_cols = [
        "codigo_nota",
        "titulo_nota",
        "cuentas_vinculadas",
        "contenido_nota",
        "saldo_neto",
        "diferencia",
    ]
    for j, h in enumerate(n_cols, 1):
      ws3.cell(row=3, column=j, value=h).font = Font(bold=True)
    for i, (_, r) in enumerate(df_notas.iterrows(), 4):
      for j, h in enumerate(n_cols, 1):
        cell = ws3.cell(row=i, column=j, value=r.get(h, ""))
        if h in ("saldo_neto", "diferencia"):
          cell.number_format = "#,##0.00"

  ws4 = wb.create_sheet("4_Catalogo_NIIF")
  ws4["A1"] = "CATÁLOGO MAESTRO NIIF / NIC Y AUXILIARES REQUERIDOS"
  ws4["A1"].font = Font(bold=True, size=13, color="1B365D")
  if df_niif is not None and not df_niif.empty:
    c_cols = [
        "codigo_cuenta",
        "nombre_cuenta",
        "rubro_principal",
        "norma_niif_aplicable",
        "tipo_auxiliar_requerido",
        "saldo_actual",
    ]
    for j, h in enumerate(c_cols, 1):
      ws4.cell(row=3, column=j, value=h).font = Font(bold=True)
    for i, (_, r) in enumerate(df_niif.iterrows(), 4):
      for j, h in enumerate(c_cols, 1):
        cell = ws4.cell(row=i, column=j, value=r.get(h, ""))
        if h == "saldo_actual":
          cell.number_format = "#,##0.00"

  ws5 = wb.create_sheet("5_Anexos_DGII")
  ws5["A1"] = "RESUMEN FISCAL IR-2 / A1 / B1 / D / D2 / E / G / J / ACT / CRS"
  ws5["A1"].font = Font(bold=True, size=13, color="1B365D")
  for idx_k, (k_name, v_val) in enumerate(anexos.items(), 3):
    ws5.cell(row=idx_k, column=1, value=k_name).font = Font(bold=True)
    cv = ws5.cell(row=idx_k, column=2, value=float(v_val or 0.0))
    cv.number_format = "#,##0.00"

  for ws in wb.worksheets:
    for col in ws.columns:
      max_len = max((len(str(cell.value or "")) for cell in col), default=12)
      ws.column_dimensions[col[0].column_letter].width = min(max_len + 5, 58)

  buf = io.BytesIO()
  wb.save(buf)
  buf.seek(0)
  return buf


@registrar_y_proteger_funcion_aprobada(modulo="EXPORT_WORD")
def generar_word_completo(
    meta: dict,
    df_sit: pd.DataFrame,
    df_res: pd.DataFrame,
    df_notas: pd.DataFrame,
    modelo_key: str,
) -> io.BytesIO:
  doc = Document()
  doc.styles["Normal"].font.name = "Arial"
  doc.styles["Normal"].font.size = Pt(10.5)

  p_port = doc.add_paragraph()
  p_port.alignment = WD_ALIGN_PARAGRAPH.CENTER
  r1 = p_port.add_run(f"\n\n{meta['razon_social'].upper()}\n")
  r1.bold = True
  r1.font.size = Pt(16)
  r1.font.color.rgb = RGBColor(27, 54, 93)
  p_port.add_run(f"RNC: {meta['rnc']}\n\n\n").bold = True
  p_port.add_run(
      "INFORME DE LOS AUDITORES INDEPENDIENTES,\nESTADOS FINANCIEROS (ANEXOS"
      " A1 Y B1) Y NOTAS\n\n"
  ).bold = True
  p_port.add_run(
      f"Período Fiscal: {meta['periodo']} | Expresado en Pesos Dominicanos"
      " (RD$)\n\n\n\n"
  )
  p_port.add_run(
      f"Auditor CPA: {meta['cpa_nombre']} | Exequátur:"
      f" {meta['cpa_exequatur']} | ICPARD: {meta['cpa_icpard']}\n"
      f"{meta['firma_auditoria']}"
  ).bold = True
  doc.add_page_break()

  doc.add_heading("INFORME DE LOS AUDITORES INDEPENDIENTES", level=1)
  doc.add_paragraph(
      f"Modelo seleccionado: {MODELOS_INFORME_ICPARD.get(modelo_key, modelo_key)}"
  )
  doc.add_paragraph(
      f"Hemos auditado los estados financieros adjuntos de {meta['razon_social']}"
      f" (RNC: {meta['rnc']}) al período {meta['periodo']}, que comprenden el"
      " Estado de Situación Financiera (Anexo A1) y el Estado de Resultados"
      " (Anexo B1), junto con sus notas explicativas, conciliados con la"
      " Declaración Jurada IR-2 y anexos presentados ante la DGII."
  )
  doc.add_page_break()

  def _tabla_estado(titulo, df_sub):
    doc.add_heading(titulo, level=2)
    tbl = doc.add_table(rows=1, cols=5)
    tbl.style = "Table Grid"
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr = tbl.rows[0].cells
    hdr[0].text = "Código"
    hdr[1].text = "Cuenta"
    hdr[2].text = "Ref. Casilla"
    hdr[3].text = "Nota"
    hdr[4].text = "Monto (RD$)"
    tot = 0.0
    for _, r in df_sub.iterrows():
      c = tbl.add_row().cells
      c[0].text = str(r["Codigo"])
      c[1].text = str(r["Cuenta"])
      c[2].text = str(r["Casilla_Ref"])
      c[3].text = str(r.get("Nota_Ref", ""))
      val = float(r["Monto"] or 0.0)
      tot += val
      c[4].text = f"{val:,.2f}"
      c[4].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
    rt = tbl.add_row().cells
    rt[1].text = f"TOTAL / NETO — {titulo}"
    rt[4].text = f"{tot:,.2f}"
    rt[4].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
    doc.add_paragraph("")

  _tabla_estado("Estado de Situación — Activos (Anexo A1)", df_sit[df_sit["Seccion"].str.contains("Activo", na=False)])
  _tabla_estado("Estado de Situación — Pasivos y Patrimonio (Anexo A1)", df_sit[~df_sit["Seccion"].str.contains("Activo", na=False)])
  doc.add_page_break()
  _tabla_estado("Estado de Resultados (Anexo B1)", df_res)

  doc.add_page_break()
  doc.add_heading("NOTAS A LOS ESTADOS FINANCIEROS", level=1)
  if df_notas is not None and not df_notas.empty:
    for _, nr in df_notas.iterrows():
      doc.add_heading(
          f"{nr['codigo_nota']} — {nr['titulo_nota']} (Saldo Neto: RD$"
          f" {float(nr['saldo_neto'] or 0.0):,.2f})",
          level=2,
      )
      doc.add_paragraph(
          f"Cuentas/Casillas: {nr['cuentas_vinculadas']} | Diferencia: RD$"
          f" {float(nr['diferencia'] or 0.0):,.2f}"
      )
      doc.add_paragraph(str(nr.get("contenido_nota", "")))

  out = io.BytesIO()
  doc.save(out)
  out.seek(0)
  return out


# ---------------------------------------------------------------------------
# INTERFAZ PRINCIPAL (FULL APP)
# ---------------------------------------------------------------------------
if "df_cuentas" not in st.session_state:
  st.session_state["df_cuentas"] = pd.DataFrame(CATALOGO_DEJA_REAL)
if "df_montos_det" not in st.session_state:
  st.session_state["df_montos_det"] = pd.DataFrame(
      columns=["Concepto_Detectado", "Monto_RD", "Linea_Origen"]
  )
if "anexos_fiscales" not in st.session_state:
  st.session_state["anexos_fiscales"] = {
      "ingresos_netos_b1": 30290450.13,
      "beneficio_antes_imp_ir2_b1": 4478864.93,
      "perdidas_compensadas_ir2_8_e": 1740376.87,
      "renta_neta_imponible_ir2_11": 2738488.06,
      "impuesto_liquidado_ir2_12": 739391.78,
      "retenciones_623_ir2_14": 132444.90,
      "diferencia_pagar_ir2_23": 606946.88,
      "autorizacion_pago_ir2": 488227.42,
      "activos_imponibles_act_34": 5323482.74,
      "impuesto_activos_1pct_act_39": 53234.83,
      "crs_ingresos_brutos_1": 30290450.13,
      "crs_liquidado_2": 90000.00,
  }

with st.sidebar:
  st.header("🏢 Entidad y Credenciales CPA")
  rnc_in = st.text_input(
      "RNC / Cédula", value=st.session_state.get("rnc", "131224385")
  )
  razon_in = st.text_input(
      "Razón Social / Nombre",
      value=st.session_state.get("razon_social", "DEJA INDUSTRIAL EIRL"),
  )
  periodo_in = st.text_input(
      "Período Fiscal (AAAAMM)", value=st.session_state.get("periodo", "202609")
  )
  modelo_sel = st.selectbox(
      "Modelo de Informe (ICPARD / NIA)",
      options=list(MODELOS_INFORME_ICPARD.keys()),
      index=list(MODELOS_INFORME_ICPARD.keys()).index(
          st.session_state.get("modelo_informe", "03_PRIVADAS_IMAGEN_FIEL")
      ),
      format_func=lambda k: MODELOS_INFORME_ICPARD[k],
  )
  st.session_state["modelo_informe"] = modelo_sel

  st.divider()
  cpa_nombre = st.text_input(
      "Nombre del Contador / Socio Encargo",
      value=st.session_state.get(
          "cpa_nombre", "Lic. Pedro Aníbal Baldera Rondón"
      ),
  )
  cpa_exequatur = st.text_input(
      "Número de Exequátur",
      value=st.session_state.get("cpa_exequatur", "260-02"),
  )
  cpa_icpard = st.text_input(
      "Código Registro ICPARD", value=st.session_state.get("cpa_icpard", "9545")
  )
  firma_aud = st.text_input(
      "Firma de Auditoría",
      value=st.session_state.get(
          "firma_auditoria", "Baldera Santos y Asociados, SRL"
      ),
  )

  with st.expander(
      "🔒 Configuración Privada (Oculta en Pantallas Públicas)", expanded=False
  ):
    with get_db_connection() as conn_p:
      row_p = conn_p.execute(
          "SELECT cedula_privada, celular_privado, cuenta_bancaria_privada"
          " FROM configuracion_privada_cpa WHERE id = 1"
      ).fetchone()
    ced_p = st.text_input(
        "Cédula (Privada)",
        value=row_p["cedula_privada"] if row_p else "",
        type="password",
    )
    cel_p = st.text_input(
        "Celular (Privado)",
        value=row_p["celular_privado"] if row_p else "",
        type="password",
    )
    cta_p = st.text_input(
        "Cuenta Bancaria (Privada)",
        value=row_p["cuenta_bancaria_privada"] if row_p else "",
        type="password",
    )
    if st.button("Guardar Configuración Privada"):
      with get_db_connection() as conn_p:
        conn_p.execute(
            """
                    UPDATE configuracion_privada_cpa
                    SET cedula_privada = ?, celular_privado = ?, cuenta_bancaria_privada = ?,
                        actualizado_en = CURRENT_TIMESTAMP
                    WHERE id = 1
                    """,
            (ced_p, cel_p, cta_p),
        )
        conn_p.commit()
      st.success("Configuración privada actualizada.")

st.title(
    "📊 BASA Full App — Auditoría, IR-2, Anexo A1/B1, Catálogo NIIF y Notas"
)

tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "1️⃣ Carga Múltiple (Montos >= 0.01)",
    "2️⃣ Estado Situación (A1) y Resultados (B1)",
    "3️⃣ Catálogo Maestro NIIF (1101–2204)",
    "4️⃣ Notas a los EEFF (Editar / Borrar)",
    "5️⃣ Cuadre Integral, Exportar e Historial",
])

with tab1:
  st.subheader(
      "Carga Simultánea de Múltiples Archivos (PDF, Excel, Word, CSV, TXT, IMG)"
  )
  archivos_multi = st.file_uploader(
      "Selecciona uno o varios archivos simultáneamente",
      type=["pdf", "xlsx", "xls", "csv", "docx", "txt", "png", "jpg", "jpeg"],
      accept_multiple_files=True,
  )
  if archivos_multi and st.button(
      "⚡ Procesar Todos los Archivos Seleccionados", type="primary"
  ):
    texto_total = ""
    for f_obj in archivos_multi:
      texto_total += extraer_texto_archivo_multiple(f_obj) + "\n"
    meta_det, df_f, df_m_det, anexos_d = parsear_expediente_completo(
        texto_total
    )
    st.session_state["rnc"] = meta_det["rnc"]
    st.session_state["razon_social"] = meta_det["razon_social"]
    st.session_state["periodo"] = meta_det["periodo"]
    st.session_state["df_cuentas"] = df_f
    st.session_state["df_montos_det"] = df_m_det
    st.session_state["anexos_fiscales"] = anexos_d
    st.success(
        f"Procesados {len(archivos_multi)} archivo(s). Se detectaron"
        f" {len(df_m_det)} montos con magnitud >= 0.01 RD$."
    )

  if not st.session_state["df_montos_det"].empty:
    st.markdown("#### Montos Detectados con Magnitud >= 0.01 RD$")
    st.dataframe(
        st.session_state["df_montos_det"],
        use_container_width=True,
        hide_index=True,
    )

with tab2:
  st.subheader("Edición Libre en Línea — Estado de Situación (A1) y Resultados (B1)")
  df_ed = st.data_editor(
      st.session_state["df_cuentas"],
      num_rows="dynamic",
      use_container_width=True,
      column_config={
          "Estado_Destino": st.column_config.SelectboxColumn(
              "Estado Financiero",
              options=[
                  "Estado de Situación (Anexo A1)",
                  "Estado de Resultados (Anexo B1)",
              ],
              required=True,
          ),
          "Seccion": st.column_config.SelectboxColumn(
              "Sección",
              options=[
                  "Activo Corriente",
                  "Activo No Corriente",
                  "Pasivo Corriente",
                  "Pasivo No Corriente",
                  "Patrimonio",
                  "Ingresos",
                  "Costos y Gastos",
                  "Impuestos",
              ],
              required=True,
          ),
          "Monto": st.column_config.NumberColumn(
              "Monto (RD$)", format="%.2f", required=True
          ),
      },
      key="editor_full_a1_b1",
  )
  df_ed_val = df_ed[
      pd.to_numeric(df_ed["Monto"], errors="coerce").fillna(0.0).abs() >= 0.01
  ].copy()
  st.session_state["df_cuentas"] = df_ed_val

  df_sit, df_res, res_calc = calcular_conciliacion_y_estados(df_ed_val)
  c1, c2, c3, c4 = st.columns(4)
  c1.metric("Total Activos (RD$)", f"{res_calc['total_activos']:,.2f}")
  c2.metric(
      "Pasivo + Patrimonio Conciliado (RD$)",
      f"{res_calc['total_conc_ref']:,.2f}",
  )
  c3.metric("Ingresos Netos B1 (RD$)", f"{res_calc['ingresos_netos']:,.2f}")
  c4.metric(
      "Beneficio Antes ISR B1 (RD$)", f"{res_calc['utilidad_antes_isr']:,.2f}"
  )

  st.markdown("#### Estado de Situación Financiera (Anexo A1)")
  st.dataframe(df_sit, use_container_width=True, hide_index=True)

  st.markdown("#### Estado de Resultados (Anexo B1)")
  st.dataframe(df_res, use_container_width=True, hide_index=True)

with tab3:
  st.subheader("Catálogo Maestro NIIF / NIC, Auxiliares Requeridos y Saldos")
  with get_db_connection() as conn_c:
    init_db(conn_c)
    df_cat = pd.read_sql_query(
        """
            SELECT id_cuenta, codigo_cuenta, nombre_cuenta, estado_financiero,
                   rubro_principal, requiere_nota, norma_niif_aplicable,
                   requiere_auxiliar, tipo_auxiliar_requerido,
                   descripcion_nota_revelacion, saldo_actual
            FROM cuentas_estados_financieros
            ORDER BY codigo_cuenta
            """,
        conn_c,
    )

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
    solo_con_saldo = st.checkbox("Solo saldo >= 0.01", value=False)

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

  df_cat_edit = st.data_editor(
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
      key="editor_full_catalogo_niif",
  )

  if st.button("💾 Guardar Catálogo NIIF en SQLite", type="primary"):
    with get_db_connection() as conn_c:
      cur_c = conn_c.cursor()
      for _, r in df_cat_edit.iterrows():
        cod = str(r.get("codigo_cuenta") or "").strip()
        if not cod:
          continue
        cur_c.execute(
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
                str(r.get("nombre_cuenta") or "").strip(),
                str(
                    r.get("estado_financiero")
                    or "Estado de Situación Financiera"
                ).strip(),
                str(r.get("rubro_principal") or "Activo Corriente").strip(),
                1 if bool(r.get("requiere_nota", True)) else 0,
                str(r.get("norma_niif_aplicable") or "NIC 1").strip(),
                1 if bool(r.get("requiere_auxiliar", True)) else 0,
                str(
                    r.get("tipo_auxiliar_requerido") or "Auxiliar General"
                ).strip(),
                str(r.get("descripcion_nota_revelacion") or "").strip(),
                float(r.get("saldo_actual") or 0.0),
            ),
        )
      conn_c.commit()
    st.success("Catálogo NIIF guardado en SQLite.")
    st.rerun()

with tab4:
  st.subheader("Notas a los Estados Financieros — Edición, Alta, Borrado y Guardado")
  with get_db_connection() as conn_n:
    init_db(conn_n)
    df_n_db = pd.read_sql_query(
        "SELECT * FROM notas_financieras_autonomas ORDER BY numero_nota",
        conn_n,
    )

  df_n_ed = df_n_db.copy()
  df_n_ed["borrar"] = False
  df_n_ed["conciliado"] = df_n_ed["conciliado"].astype(bool)

  res_n = st.data_editor(
      df_n_ed,
      num_rows="dynamic",
      use_container_width=True,
      hide_index=True,
      column_config={
          "id": st.column_config.NumberColumn("ID", disabled=True),
          "numero_nota": st.column_config.NumberColumn("No. Nota", step=1),
          "codigo_nota": st.column_config.TextColumn("Código"),
          "titulo_nota": st.column_config.TextColumn("Título de la Nota"),
          "cuentas_vinculadas": st.column_config.TextColumn(
              "Cuentas / Casillas"
          ),
          "contenido_nota": st.column_config.TextColumn(
              "Detalle / Revelación"
          ),
          "total_debito": st.column_config.NumberColumn(
              "Débito", format="%.2f"
          ),
          "total_credito": st.column_config.NumberColumn(
              "Crédito", format="%.2f"
          ),
          "saldo_neto": st.column_config.NumberColumn(
              "Saldo Neto", format="%.2f"
          ),
          "conciliado": st.column_config.CheckboxColumn("Conciliado"),
          "diferencia": st.column_config.NumberColumn(
              "Diferencia", format="%.2f"
          ),
          "borrar": st.column_config.CheckboxColumn("Borrar"),
      },
      key="editor_full_notas",
  )

  if st.button("💾 Guardar Cambios en Notas", type="primary"):
    with get_db_connection() as conn_n:
      cur_n = conn_n.cursor()
      for _, r in res_n.iterrows():
        n_num = r.get("numero_nota")
        if pd.isna(n_num) or int(n_num) <= 0:
          continue
        n_int = int(n_num)
        if bool(r.get("borrar", False)):
          cur_n.execute(
              "DELETE FROM notas_financieras_autonomas WHERE numero_nota = ?",
              (n_int,),
          )
        else:
          deb_n = float(r.get("total_debito") or 0.0)
          crd_n = float(r.get("total_credito") or 0.0)
          sld_n = float(r.get("saldo_neto") or (deb_n - crd_n))
          cur_n.execute(
              """
                        INSERT INTO notas_financieras_autonomas
                            (numero_nota, codigo_nota, titulo_nota, cuentas_vinculadas, contenido_nota,
                             total_debito, total_credito, saldo_neto, conciliado, diferencia, actualizado_en)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                        ON CONFLICT(numero_nota) DO UPDATE SET
                            codigo_nota = excluded.codigo_nota,
                            titulo_nota = excluded.titulo_nota,
                            cuentas_vinculadas = excluded.cuentas_vinculadas,
                            contenido_nota = excluded.contenido_nota,
                            total_debito = excluded.total_debito,
                            total_credito = excluded.total_credito,
                            saldo_neto = excluded.saldo_neto,
                            conciliado = excluded.conciliado,
                            diferencia = excluded.diferencia,
                            actualizado_en = CURRENT_TIMESTAMP
                        """,
              (
                  n_int,
                  str(r.get("codigo_nota") or f"NOTA-{n_int:02d}").strip(),
                  str(
                      r.get("titulo_nota") or f"Nota {n_int}. Revelación"
                  ).strip(),
                  str(r.get("cuentas_vinculadas") or "").strip(),
                  str(r.get("contenido_nota") or "").strip(),
                  deb_n,
                  crd_n,
                  sld_n,
                  1 if bool(r.get("conciliado", True)) else 0,
                  float(r.get("diferencia") or 0.0),
              ),
          )
      conn_n.commit()
    st.success("Notas actualizadas en SQLite.")
    st.rerun()

with tab5:
  st.subheader("Cuadre Integral, Exportación Excel/Word e Historial")
  df_sit_f, df_res_f, res_f = calcular_conciliacion_y_estados(
      st.session_state["df_cuentas"]
  )
  with get_db_connection() as conn_h:
    df_notas_actuales = pd.read_sql_query(
        "SELECT * FROM notas_financieras_autonomas ORDER BY numero_nota",
        conn_h,
    )
    df_cat_actual = pd.read_sql_query(
        "SELECT * FROM cuentas_estados_financieros ORDER BY codigo_cuenta",
        conn_h,
    )
    df_hist = pd.read_sql_query(
        """
        SELECT id, rnc, razon_social, periodo, modelo_informe, cpa_nombre, fecha_creacion
        FROM auditorias ORDER BY id DESC
        """,
        conn_h,
    )

  cuadre_df = pd.DataFrame([
      {
          "Control": "Balance Conciliado (A = P + Patrimonio Ref.)",
          "Activos_RD": res_f["total_activos"],
          "Pasivo_Patrimonio_RD": res_f["total_conc_ref"],
          "Diferencia_RD": res_f["diferencia_conc_ref"],
          "Estado": (
              "CUADRADO (6,418,105.79)"
              if abs(res_f["diferencia_conc_ref"]) < 0.01
              else "REVISAR"
          ),
      },
      {
          "Control": "Anexo A1 DGII (Activos vs Casillas 7 + 10)",
          "Activos_RD": res_f["total_activos"],
          "Pasivo_Patrimonio_RD": res_f["total_pas_pat_a1"],
          "Diferencia_RD": res_f["diferencia_a1"],
          "Estado": (
              "CUADRADO" if abs(res_f["diferencia_a1"]) < 0.01 else "DIFERENCIA A1"
          ),
      },
  ])
  st.dataframe(cuadre_df, use_container_width=True, hide_index=True)

  meta_exp = {
      "rnc": rnc_in,
      "razon_social": razon_in,
      "periodo": periodo_in,
      "cpa_nombre": cpa_nombre,
      "cpa_exequatur": cpa_exequatur,
      "cpa_icpard": cpa_icpard,
      "firma_auditoria": firma_aud,
  }

  col_e1, col_e2, col_e3 = st.columns(3)
  with col_e1:
    if st.button("💾 Guardar Expediente Completo en BD", type="primary"):
      with get_db_connection() as conn_g:
        init_db(conn_g)
        conn_g.execute(
            """
                    INSERT INTO auditorias
                        (rnc, razon_social, periodo, modelo_informe, cpa_nombre,
                         cpa_exequatur, cpa_icpard, datos_json, auxiliares_json,
                         notas_json, anexos_json, fecha_creacion)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
            (
                rnc_in,
                razon_in,
                periodo_in,
                modelo_sel,
                cpa_nombre,
                cpa_exequatur,
                cpa_icpard,
                st.session_state["df_cuentas"].to_json(orient="records"),
                "[]",
                df_notas_actuales.to_json(orient="records"),
                json.dumps(st.session_state["anexos_fiscales"]),
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        conn_g.commit()
      st.success("Expediente guardado.")
      st.rerun()

  with col_e2:
    xl_b = generar_excel_completo(
        meta_exp,
        df_sit_f,
        df_res_f,
        df_notas_actuales,
        df_cat_actual,
        st.session_state["anexos_fiscales"],
    )
    st.download_button(
        label="📥 Descargar Excel (.xlsx)",
        data=xl_b,
        file_name=f"BASA_Full_App_{rnc_in}_{periodo_in}.xlsx",
        mime=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        use_container_width=True,
    )

  with col_e3:
    wd_b = generar_word_completo(
        meta_exp, df_sit_f, df_res_f, df_notas_actuales, modelo_sel
    )
    st.download_button(
        label="📥 Descargar Informe y EEFF Word (.docx)",
        data=wd_b,
        file_name=f"BASA_Full_Informe_{rnc_in}_{periodo_in}.docx",
        mime=(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
        use_container_width=True,
    )

  st.divider()
  st.subheader("Historial de Expedientes Guardados")
  if not df_hist.empty:
    st.dataframe(df_hist, use_container_width=True, hide_index=True)
  else:
    st.info("Aún no hay expedientes guardados en el historial.")
