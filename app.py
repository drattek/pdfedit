"""
===============================================================================
INSTRUCCIONES PERMANENTES PARA IA / GEMINI (DIRECTIVAS DE EDICIÓN QUIRÚRGICA)
===============================================================================
1. PRESERVACIÓN DE ENDPOINTS:
   - Este script contiene MÚLTIPLES endpoints de FastAPI.
   - NUNCA omitas, resumas ni elimines endpoints existentes a menos que se solicite explícitamente.
   - NUNCA uses comentarios de omisión como "# ... resto del código permanece igual ...".

2. EDICIÓN AISLADA:
   - Modifica ÚNICAMENTE las funciones o endpoints indicados en la solicitud.
   - Mantén intactos los parámetros, lógica e importaciones de los demás endpoints.

3. REGLA DE RESPUESTA COMPLETA:
   - Devuelve SIEMPRE el archivo Python completo ejecutable sin cortes ni elisiones.
===============================================================================
"""

import os
import sys
from datetime import datetime, timedelta
from io import BytesIO
import base64
import time
import re
import unicodedata
from pathlib import Path
from typing import Optional, List

from fastapi import FastAPI, Response, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import pdfplumber
from playwright.sync_api import sync_playwright
from reportlab.pdfgen import canvas
from reportlab.lib.colors import white, black
from reportlab.pdfbase.pdfmetrics import stringWidth
from PyPDF2 import PdfReader, PdfWriter
from PIL import Image
from reportlab.lib.utils import ImageReader

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docxtpl import DocxTemplate

# --- CONTROL DE RUTAS Y DIRECTORIOS BASE ---
BASE_DIR = Path(__file__).resolve().parent
PLANTILLAS_DIR = BASE_DIR / "plantillas"

# --- CONTROL DE VERSIONES ---
VERSION = "2.20.7 - Firma Odoo + Motor PyPDF2"
print(f"\n{'='*40}")
print(f" INICIANDO SERVICIO VEGUSA - VERSIÓN: {VERSION}")
print(f" MODO: Producción n8n (Motor Ligero PyPDF2 + Cabeceras TCP Seguras)")
print(f" RUTA BASE: {BASE_DIR}")
print(f" RUTA PLANTILLAS: {PLANTILLAS_DIR}")
print(f"{'='*40}\n")

app = FastAPI(title=f"PDF Edit & Doosan Service v{VERSION} — Vegusa Enterprise")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# =========================================================
# CARGA DEL LOGO LOCAL
# =========================================================
LOGO_B64 = ""
LOGO_PATH = BASE_DIR / "logo_vegusa.png"

try:
    if LOGO_PATH.exists():
        with open(LOGO_PATH, "rb") as img_file:
            LOGO_B64 = base64.b64encode(img_file.read()).decode('utf-8')
        print(f"\n>>> [LOGO VEGUSA] ¡Éxito! Imagen cargada ({len(LOGO_B64)} caracteres Base64).")
    else:
        print(f"\n>>> [LOGO VEGUSA] Aviso: No se encontró 'logo_vegusa.png' en: {LOGO_PATH}")
except Exception as e:
    print(f"\n>>> [LOGO VEGUSA] Error al cargar la imagen: {str(e)}")


# ---------------------------------------------------------
# HELPER CENTRALIZADO PARA RESPUESTAS BINARIAS SEGURAS
# ---------------------------------------------------------
def pdf_response(pdf_bytes: bytes, filename: str = "documento.pdf") -> Response:
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Length": str(len(pdf_bytes)),
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition, Content-Length"
        }
    )

def docx_response(docx_bytes: bytes, filename: str = "documento.docx") -> Response:
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Length": str(len(docx_bytes)),
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition, Content-Length"
        }
    )


# ---------------------------------------------------------
# UTILIDAD GLOBAL DE LIMPIEZA DE NOMBRES
# ---------------------------------------------------------
def normalizar_nombre(texto: str) -> str:
    if not texto:
        return "Cliente"
    texto_norm = unicodedata.normalize('NFD', texto)
    texto_sin_acentos = ''.join(c for c in texto_norm if unicodedata.category(c) != 'Mn')
    texto_limpio = texto_sin_acentos.strip().replace(" ", "_")
    return re.sub(r'[^a-zA-Z0-9_\-]', '', texto_limpio)


# ---------------------------------------------------------
# MODELOS DE DATOS (Pydantic)
# ---------------------------------------------------------

class ScrapeRequest(BaseModel):
    user: str
    password: str

class DownloadRequest(BaseModel):
    user: str
    password: str
    shipment_ids: List[str]

class OptimizePDFReq(BaseModel):
    file_b64: str
    file_name: Optional[str] = "ine_optimizada.pdf"

class Rect(BaseModel):
    page: int = Field(0, description="0-based page index")
    x: float
    y: float
    w: float
    h: float

class CoordinateRequest(BaseModel):
    file_b64: str
    target_text: str

class IncotermReq(BaseModel):
    file_b64: str
    incoterm_change: bool = False
    incoterm_text: str = "DAP"
    area: Optional[Rect] = None
    font_size: Optional[float] = 9.0
    leading: Optional[float] = 11.0
    debug_outline: Optional[bool] = False

class BillShipReq(BaseModel):
    file_b64: str
    bill_to_text: Optional[str] = None
    ship_to_text: Optional[str] = None
    bill_to_area: Optional[Rect] = None
    ship_to_area: Optional[Rect] = None
    font_size: Optional[float] = 9.0
    leading: Optional[float] = 11.0
    debug_outline: Optional[bool] = False

class CustomTextOp(BaseModel):
    text: str
    area: Rect
    font_name: Optional[str] = "Helvetica"
    font_size: Optional[float] = 9.0
    leading: Optional[float] = 11.0
    debug_outline: Optional[bool] = False

class CustomBatchReq(BaseModel):
    file_b64: str
    ops: List[CustomTextOp]

class CutRangeReq(BaseModel):
    file_b64: str
    start_page: int
    final_page: int

class CustomPagesReq(BaseModel):
    file_b64: str
    pages: List[int]

class ReferenceParseReq(BaseModel):
    subject: str
    body: Optional[str] = ""

class PDFRequest(BaseModel):
    html: str
    prefijo: Optional[str] = "Identificacion"
    razon_social: Optional[str] = "Cliente"
    agencia_sucursal: Optional[str] = ""

class WordRequest(BaseModel):
    datosExtraidos: dict
    remitente_name: Optional[str] = "Cliente"
    prefijo: Optional[str] = "Identificacion"

class ResponsivaReq(BaseModel):
    tipo_plantilla: str
    numero_ticket: Optional[str] = ""
    nombre_completo: Optional[str] = ""
    puesto: Optional[str] = ""
    departamento: Optional[str] = ""
    unidad_negocio: Optional[str] = ""
    sucursal: Optional[str] = ""
    correo: Optional[str] = ""
    fecha_ingreso: Optional[str] = ""
    extension: Optional[str] = ""
    marca: Optional[str] = ""
    modelo: Optional[str] = ""
    procesador: Optional[str] = ""
    serie: Optional[str] = ""
    marca_mov: Optional[str] = ""
    modelo_mov: Optional[str] = ""
    IMEI: Optional[str] = ""
    serie_mov: Optional[str] = ""
    numero_movil: Optional[str] = ""


# ---------------------------------------------------------
# UTILIDADES INTERNAS PDF (PyPDF2 + ReportLab)
# ---------------------------------------------------------

def _load_pdf_from_b64(file_b64: str) -> PdfReader:
    raw = base64.b64decode(file_b64)
    return PdfReader(BytesIO(raw))

def _export(writer: PdfWriter) -> bytes:
    out = BytesIO()
    writer.write(out)
    return out.getvalue()

def _make_overlay(page_width: float, page_height: float, draw_ops):
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(page_width, page_height))
    draw_ops(c)
    c.showPage()
    c.save()
    buf.seek(0)
    return buf

def _detect_dynamic_y(reader: PdfReader, page_index: int, rect: Rect, text: str) -> float:
    """
    Detecta la altura exacta (Y en coordenadas ReportLab) donde se encuentra el texto
    objetivo ('FCA' o 'Vegusa Maquinaria') para compensar variaciones de plantilla
    sin afectar otros formatos.
    """
    txt_upper = (text or "").strip().upper()
    target_keywords = []

    if txt_upper in ("DAP", "FCA", "EXW"):
        target_keywords = ["FCA"]
    elif "MSB LEON" in txt_upper:
        target_keywords = ["VEGUSA", "MSB"]
    else:
        return rect.y

    try:
        temp_writer = PdfWriter()
        temp_writer.add_page(reader.pages[page_index])
        buf = BytesIO()
        temp_writer.write(buf)
        buf.seek(0)

        with pdfplumber.open(buf) as pdf:
            p = pdf.pages[0]
            ph = float(p.height)
            words = p.extract_words()

            for kw in target_keywords:
                for w in words:
                    if kw in w["text"].upper():
                        # Convertimos de coordenadas pdfplumber (arriba->abajo) a ReportLab (abajo->arriba)
                        # Ajustamos un ligero margen de 2pt para cubrir limpiamente el texto original
                        detected_y = ph - float(w["bottom"]) - 2.0
                        # Validación de seguridad: solo ajustamos si está dentro de un rango razonable (±65pt)
                        if abs(detected_y - rect.y) <= 65.0:
                            return detected_y
    except Exception as e:
        print(f">>> [AVISO AUTO-COORDENADAS]: {str(e)}")

    return rect.y

def _overlay_rect_with_text(
    reader: PdfReader,
    writer: PdfWriter,
    rect: Rect,
    text: str,
    font_name: str = "Helvetica",
    font_size: float = 9.0,
    leading: float = 11.0,
    debug_outline: bool = False
):
    page_index = max(0, min(rect.page, len(reader.pages) - 1))
    page = reader.pages[page_index]
    media = page.mediabox
    pw, ph = float(media.width), float(media.height)

    # Calculamos la coordenada Y dinámica para 'DAP' (sobre 'FCA') y 'MSB LEON' (sobre 'Vegusa Maquinaria')
    adj_y = _detect_dynamic_y(reader, page_index, rect, text)

    def draw_ops(c):
        if debug_outline:
            c.setStrokeColorRGB(1, 0, 0)
            c.setLineWidth(1.2)
            c.rect(rect.x, adj_y, rect.w, rect.h, fill=False, stroke=True)
            return
        c.setFillColor(white)
        c.rect(rect.x, adj_y, rect.w, rect.h, fill=True, stroke=False)
        c.setFillColor(black)
        c.setFont(font_name, font_size)
        x, y = rect.x + 2, adj_y + rect.h - leading
        max_w = rect.w - 4
        
        for line in (text or '').split("\n"):
            words = line.split(" ")
            cur = ""
            for w in words:
                test = (cur + " " + w).strip() if cur else w
                if stringWidth(test, font_name, font_size) <= max_w:
                    cur = test
                else:
                    c.drawString(x, y, cur)
                    y -= leading
                    cur = w
                    if y < adj_y + 2: return
            if y >= adj_y + 2:
                c.drawString(x, y, cur)
                y -= leading

    overlay_reader = PdfReader(_make_overlay(pw, ph, draw_ops))
    page.merge_page(overlay_reader.pages[0])
    for i, p in enumerate(reader.pages):
        writer.add_page(page if i == page_index else p)


# ---------------------------------------------------------
# UTILIDADES DOOSAN (Navegación Playwright)
# ---------------------------------------------------------

class AuthException(Exception):
    pass

def find_frame_with_selector(page, selector):
    for f in page.frames:
        try:
            if f.locator(selector).count() > 0: return f
        except: continue
    return None

def _doosan_navigate_to_results(context, user, password, f_start, f_end):
    page = context.new_page()
    page.set_default_timeout(90000)
    
    print(f">>> [{VERSION}] Accediendo a Bobcat Login...")
    page.goto('https://dealer.bobcat.com/', wait_until="networkidle", timeout=120000)
    page.wait_for_selector('input[name="identifier"]', timeout=60000)
    page.fill('input[name="identifier"]', user)
    pass_field = page.locator('input[name="credentials.passcode"]')
    pass_field.fill(password)
    time.sleep(1)
    pass_field.press("Enter")
    
    time.sleep(3)
    error_selector = ".infobox-error, .okta-form-infobox-error, .o-form-has-errors"
    if page.locator(error_selector).first.is_visible():
        raise AuthException("usuario o contraseña erróneos")

    page.wait_for_load_state('networkidle', timeout=60000)
    page.wait_for_selector('a:has-text("Doobiz")', timeout=45000)
    with context.expect_page(timeout=90000) as new_page_info:
        page.click('a:has-text("Doobiz")', force=True)
    doobiz_page = new_page_info.value
    doobiz_page.wait_for_load_state('networkidle', timeout=90000)
    
    doobiz_page.evaluate("tlnMoveMenu('ROLES://portal_content/cbt/common/roles/parts/com.di.cbt.cbt_parts_dealer/parts_2/status/shipment_status',0,'width=500,height=750','');")
    time.sleep(15) 
    
    content_frame = None
    for _ in range(15):
        content_frame = doobiz_page.frame(name="isolatedWorkArea")
        if content_frame:
            try:
                if content_frame.locator("#fromPeriod").count() > 0: break
            except: pass
        time.sleep(1)

    if not content_frame:
        content_frame = find_frame_with_selector(doobiz_page, '#fromPeriod')

    if not content_frame:
        raise Exception("No se localizó el frame de trabajo")

    content_frame.locator('#fromPeriod').wait_for(state="visible", timeout=60000)
    content_frame.locator('#fromPeriod').fill(f_start)
    content_frame.locator('#toPeriod').fill(f_end)
    content_frame.locator('button:has-text("Search")').click()
    
    time.sleep(25)
    results_frame = find_frame_with_selector(doobiz_page, 'input[type="radio"]') or content_frame
    return doobiz_page, content_frame, results_frame


# ---------------------------------------------------------
# ENDPOINTS DE LA API
# ---------------------------------------------------------

# --- ENDPOINT 1: GENERAR PDF ---
@app.post("/generate-pdf", response_class=Response)
def generate_pdf(req: PDFRequest):
    try:
        html_final = req.html
        if LOGO_B64:
            html_final = html_final.replace("{{LOGO_VEGUSA}}", LOGO_B64)

        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage"
                ]
            )
            context = browser.new_context()
            page = context.new_page()
            page.set_default_timeout(30000)
            page.set_content(html_final, wait_until="domcontentloaded", timeout=30000)
            
            pdf_bytes = page.pdf(
                format="Letter",
                print_background=True,
                margin={"top": "15mm", "bottom": "15mm", "left": "12mm", "right": "12mm"}
            )
            context.close()
            browser.close()
            
        prefijo_limpio = normalizar_nombre(req.prefijo or "Identificacion")
        razon_limpia = normalizar_nombre(req.razon_social or "Cliente")
        
        if req.agencia_sucursal and req.agencia_sucursal.lower() != "general":
            sucursal_limpia = normalizar_nombre(req.agencia_sucursal)
            filename_final = f"{prefijo_limpio}_{razon_limpia}_{sucursal_limpia}.pdf"
        else:
            filename_final = f"{prefijo_limpio}_{razon_limpia}.pdf"
            
        return pdf_response(pdf_bytes, filename_final)
    except Exception as e:
        print(f">>> [ERROR GENERATE-PDF]: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"Error al renderizar el PDF: {str(e)}"
        )


# --- ENDPOINT 2: GENERAR WORD ---
@app.post("/generate-word", response_class=Response)
def generate_word(req: WordRequest):
    try:
        doc = Document()

        for section in doc.sections:
            section.top_margin = Inches(0.6)
            section.bottom_margin = Inches(0.6)
            section.left_margin = Inches(0.7)
            section.right_margin = Inches(0.7)

        if LOGO_PATH.exists():
            p_logo = doc.add_paragraph()
            p_logo.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p_logo.add_run().add_picture(str(LOGO_PATH), width=Inches(1.8))

        p_title = doc.add_paragraph()
        p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run_title = p_title.add_run("REPORTE DE VALIDACIÓN DE IDENTIFICACIÓN (INE)")
        run_title.bold = True
        run_title.font.size = Pt(15)
        run_title.font.color.rgb = RGBColor(15, 23, 42)

        datos = req.datosExtraidos or {}
        dir_data = datos.get("direccion", {})

        tabla = doc.add_table(rows=0, cols=2)
        tabla.style = 'Table Grid'

        filas = [
            ("Nombre Completo:", f"{datos.get('nombre', '')} {datos.get('apellidos', '')}".strip()),
            ("Fecha de Nacimiento:", datos.get("fechaNacimiento", "N/D")),
            ("Sexo:", datos.get("sexo", "N/D")),
            ("CURP:", datos.get("curp", "N/D")),
            ("Clave de Elector:", datos.get("claveElector", "N/D")),
            ("CIC / IDMEX:", datos.get("cicIdmex", "N/D")),
            ("ID Ciudadano:", datos.get("idCiudadano", "N/D")),
            ("Estado de Vigencia:", f"{'✔️ VIGENTE' if datos.get('vigente') else '❌ NO VIGENTE'} (Hasta {datos.get('añoVigencia', 'N/D')})"),
            ("Calle y Número:", dir_data.get("calleNumero", "N/D")),
            ("Colonia:", dir_data.get("colonia", "N/D")),
            ("Ciudad / Municipio:", dir_data.get("ciudad", "N/D")),
            ("Estado:", dir_data.get("estado", "Guanajuato")),
            ("Código Postal:", dir_data.get("cp", "N/D"))
        ]

        for etiqueta, valor in filas:
            row_cells = tabla.add_row().cells
            p0 = row_cells[0].paragraphs[0]
            r0 = p0.add_run(etiqueta)
            r0.bold = True
            r0.font.size = Pt(10)
            
            p1 = row_cells[1].paragraphs[0]
            r1 = p1.add_run(str(valor))
            r1.font.size = Pt(10)

        p_disc = doc.add_paragraph()
        p_disc.paragraph_format.space_before = Pt(25)
        p_disc.alignment = WD_ALIGN_PARAGRAPH.CENTER
        
        run_disc = p_disc.add_run("🔒 Documento para uso interno exclusivo de Grupo Vegusa. Queda estrictamente prohibida la divulgación o difusión de este archivo fuera de la empresa.")
        run_disc.font.size = Pt(8.5)
        run_disc.font.italic = True
        run_disc.font.bold = True
        run_disc.font.color.rgb = RGBColor(220, 38, 38)

        out_buf = BytesIO()
        doc.save(out_buf)
        docx_bytes = out_buf.getvalue()

        nombre_persona_extraido = f"{datos.get('nombre', '')} {datos.get('apellidos', '')}".strip()
        nombre_base = nombre_persona_extraido if nombre_persona_extraido else (req.remitente_name or "Cliente")
        
        nombre_limpio = normalizar_nombre(nombre_base)
        prefijo_limpio = normalizar_nombre(req.prefijo or "Identificacion")
        filename_final = f"{prefijo_limpio}_{nombre_limpio}.docx"

        return docx_response(docx_bytes, filename_final)
    except Exception as e:
        print(f">>> [ERROR GENERATE-WORD]: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error al generar documento Word: {str(e)}")


# --- ENDPOINT 3: OPTIMIZAR PDF ---
@app.post("/optimizar_pdf", response_class=Response)
def optimizar_pdf(req: OptimizePDFReq):
    try:
        raw_bytes = base64.b64decode(req.file_b64)
        reader = PdfReader(BytesIO(raw_bytes))
        writer = PdfWriter()

        for page in reader.pages:
            page_optimized = False
            if page.images:
                for image_file_object in page.images:
                    try:
                        image_bytes = image_file_object.data
                        img = Image.open(BytesIO(image_bytes))
                        
                        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                            background = Image.new("RGB", img.size, (255, 255, 255))
                            if img.mode == "P": img = img.convert("RGBA")
                            background.paste(img, mask=img.split()[-1])
                            img = background
                        else:
                            img = img.convert("RGB")
                        
                        max_pixel_dim = 1200
                        if img.width > max_pixel_dim or img.height > max_pixel_dim:
                            img.thumbnail((max_pixel_dim, max_pixel_dim), Image.Resampling.LANCZOS)
                        
                        compressed_img_buffer = BytesIO()
                        img.save(compressed_img_buffer, format="JPEG", quality=50, optimize=True)
                        compressed_img_buffer.seek(0)
                        
                        page_buffer = BytesIO()
                        canvas_page = canvas.Canvas(page_buffer, pagesize=(612, 792))
                        img_reader = ImageReader(compressed_img_buffer)
                        canvas_page.drawImage(img_reader, 0, 0, width=612, height=792, preserveAspectRatio=True)
                        canvas_page.showPage()
                        canvas_page.save()
                        page_buffer.seek(0)
                        
                        pdf_page_reader = PdfReader(page_buffer)
                        writer.add_page(pdf_page_reader.pages[0])
                        page_optimized = True
                        break  
                    except Exception: continue
            
            if not page_optimized:
                page.scale_to(612, 792)
                writer.add_page(page)

        pdf_data = _export(writer)
        nombre_original = req.file_name or "ine_optimizada.pdf"
        nombre_seguro = normalizar_nombre(nombre_original)
        if not nombre_seguro.endswith(".pdf"): nombre_seguro += ".pdf"

        return pdf_response(pdf_data, nombre_seguro)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al procesar el PDF: {str(e)}")


# --- ENDPOINT 4: BUSCA INVOICE DOOSAN ---
@app.post("/buscaInvoice")
def busca_invoice(req: ScrapeRequest):
    today_dt = datetime.now()
    yesterday_dt = today_dt - timedelta(days=1)
    f_start, f_end = yesterday_dt.strftime("%Y.%m.%d"), today_dt.strftime("%Y.%m.%d")
    shipments = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': 1920, 'height': 1080})
        try:
            _, _, res_frame = _doosan_navigate_to_results(context, req.user, req.password, f_start, f_end)
            rows = res_frame.locator('tr').filter(has=res_frame.locator('input[type="radio"]')).all()
            for row in rows:
                cells = row.locator('td').all()
                if len(cells) > 1:
                    val = cells[1].inner_text().strip().lstrip('0')
                    if val and val != "...": shipments.append(val)
            return {"status": "success", "version": VERSION, "shipments": list(set(shipments))}
        except AuthException as ae:
            return {"status": "auth_error", "user": req.user, "message": str(ae)}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
        finally: browser.close()


# --- ENDPOINT 5: DESCARGA INVOICE DOOSAN ---
@app.post("/descargaInvoice")
def descarga_invoice(req: DownloadRequest):
    today_dt = datetime.now()
    f_start, f_end = (today_dt - timedelta(days=7)).strftime("%Y.%m.%d"), today_dt.strftime("%Y.%m.%d")
    files = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': 1920, 'height': 1080})
        try:
            db_page, c_frame, res_frame = _doosan_navigate_to_results(context, req.user, req.password, f_start, f_end)
            rows = res_frame.locator('tr').filter(has=res_frame.locator('input[type="radio"]')).all()
            for row in rows:
                cells = row.locator('td').all()
                if len(cells) > 1:
                    ship_id = cells[1].inner_text().strip().lstrip('0')
                    if ship_id in req.shipment_ids:
                        cells[0].click(force=True)
                        time.sleep(2)
                        with db_page.expect_download(timeout=90000) as download_info:
                            c_frame.locator('button:has-text("Commercial Invoice")').click(force=True)
                        download = download_info.value
                        with open(download.path(), "rb") as f:
                            b64 = base64.b64encode(f.read()).decode('utf-8')
                        files.append({"shipment_no": ship_id, "filename": f"{ship_id.zfill(10)}.pdf", "base64": b64})
            return {"status": "success", "files": files}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
        finally: browser.close()


# --- ENDPOINT 6: EXTRACT COORDINATES ---
@app.post("/extract_coordinates")
def get_coordinates(req: CoordinateRequest):
    try:
        raw = base64.b64decode(req.file_b64)
        with pdfplumber.open(BytesIO(raw)) as pdf:
            for idx, page in enumerate(pdf.pages):
                text_instances = page.extract_words()
                for word in text_instances:
                    if req.target_text.lower() in word['text'].lower():
                        return {"status": "found", "page": idx, "x": word['x0'], "y": word['top'], "w": word['x1'] - word['x0'], "h": word['bottom'] - word['top']}
        return {"status": "not_found"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# --- ENDPOINT 7: FIND TEXT COORDS ---
@app.post("/find_text_coords")
def find_text_coords(req: CoordinateRequest):
    try:
        pdf_bytes = base64.b64decode(req.file_b64)
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            page_index = len(pdf.pages) - 1
            page = pdf.pages[page_index]
            ph = float(page.height)
            target = req.target_text.upper()
            for word in page.extract_words():
                if target in word['text'].upper():
                    y_coords = ph - float(word['top']) - (float(word['bottom']) - float(word['top']))
                    return {"x": word['x0'], "y": y_coords, "w": 75, "h": 12, "page": page_index, "text_found": word['text']}
        return {"status": "not_found"}
    except Exception as e: raise HTTPException(status_code=500, detail=str(e))


# --- ENDPOINT 8: EDIT INCOTERM ---
@app.post("/edit_incoterm", response_class=Response)
def edit_incoterm(req: IncotermReq):
    try:
        reader = _load_pdf_from_b64(req.file_b64)
        writer = PdfWriter()
        if req.incoterm_change and req.area:
            _overlay_rect_with_text(reader, writer, req.area, req.incoterm_text, font_size=req.font_size, leading=req.leading, debug_outline=req.debug_outline)
        else:
            for p in reader.pages: writer.add_page(p)
        return pdf_response(_export(writer), "incoterm.pdf")
    except Exception as e:
        print(f">>> [ERROR EDIT_INCOTERM]: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error en edit_incoterm: {str(e)}")


# --- ENDPOINT 9: EDIT BILLSHIP ---
@app.post("/edit_billship", response_class=Response)
def edit_billship(req: BillShipReq):
    try:
        reader = _load_pdf_from_b64(req.file_b64)
        writer = PdfWriter()
        bill_area = req.bill_to_area or Rect(page=0, x=72, y=560, w=220, h=80)
        ship_area = req.ship_to_area or Rect(page=0, x=300, y=560, w=250, h=80)
        
        if req.bill_to_text and req.bill_to_area:
            _overlay_rect_with_text(reader, writer, bill_area, req.bill_to_text, font_size=req.font_size, leading=req.leading, debug_outline=req.debug_outline)
        if req.ship_to_text and req.ship_to_area:
            _overlay_rect_with_text(reader, writer, ship_area, req.ship_to_text, font_size=req.font_size, leading=req.leading, debug_outline=req.debug_outline)
            
        if not writer.pages:
            for p in reader.pages: writer.add_page(p)
            
        return pdf_response(_export(writer), "billship.pdf")
    except Exception as e:
        print(f">>> [ERROR EDIT_BILLSHIP]: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error en edit_billship: {str(e)}")


# --- ENDPOINT 10: OVERLAY TEXT BATCH ---
@app.post("/overlay_text_batch", response_class=Response)
def overlay_text_batch(req: CustomBatchReq):
    try:
        reader = _load_pdf_from_b64(req.file_b64)
        if not req.ops:
            w = PdfWriter()
            for p in reader.pages: w.add_page(p)
            return pdf_response(_export(w), "overlay.pdf")
        for op in req.ops:
            w = PdfWriter()
            _overlay_rect_with_text(reader, w, op.area, op.text, font_name=(op.font_name or "Helvetica"), font_size=op.font_size or 9.0, leading=op.leading or 11.0, debug_outline=op.debug_outline or False)
            reader = PdfReader(BytesIO(_export(w)))
        final_writer = PdfWriter()
        for p in reader.pages: final_writer.add_page(p)
        return pdf_response(_export(final_writer), "overlay.pdf")
    except Exception as e:
        print(f">>> [ERROR OVERLAY_TEXT_BATCH]: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error en overlay_text_batch: {str(e)}")


# --- ENDPOINT 11: CUT RANGE ---
@app.post("/cut_range", response_class=Response)
def cut_range(req: CutRangeReq):
    try:
        reader = _load_pdf_from_b64(req.file_b64)
        writer = PdfWriter()
        total = len(reader.pages)
        start = max(0, min(req.start_page, total - 1))
        end = max(start, min(req.final_page, total - 1))
        for i in range(start, end + 1):
            writer.add_page(reader.pages[i])
        return pdf_response(_export(writer), "recorte.pdf")
    except Exception as e:
        print(f">>> [ERROR CUT_RANGE]: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error en cut_range: {str(e)}")


# --- ENDPOINT 12: EXTRACT CUSTOM PAGES ---
@app.post("/extract_custom_pages", response_class=Response)
def extract_custom_pages(req: CustomPagesReq):
    try:
        reader = _load_pdf_from_b64(req.file_b64)
        writer = PdfWriter()
        total = len(reader.pages)
        for p_num in req.pages:
            if 0 <= p_num < total:
                writer.add_page(reader.pages[p_num])
        return pdf_response(_export(writer), "paginas_extraidas.pdf")
    except Exception as e:
        print(f">>> [ERROR EXTRACT_CUSTOM_PAGES]: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error en extract_custom_pages: {str(e)}")


# --- ENDPOINT 13: VALIDATE REFERENCE REQUEST ---
@app.post("/validate_reference_request")
def validate_reference_request(req: ReferenceParseReq):
    def normalizar_texto(texto: str) -> str:
        if not texto:
            return ""
        texto_norm = unicodedata.normalize('NFD', texto)
        texto_sin_acentos = ''.join(c for c in texto_norm if unicodedata.category(c) != 'Mn')
        return texto_sin_acentos.upper().strip()

    asunto = normalizar_texto(req.subject)
    cuerpo = normalizar_texto(req.body)
    texto_completo = f"{asunto} {cuerpo}"

    # 1. BÚSQUEDA DE SUCURSAL / AGENCIA
    mapeo_sucursales = {
        "Villas": [r"\bVILLAS?\b", r"\b331\b"],
        "San Miguel de Allende": [r"\bSAN\s+MIGUEL\b", r"\bSAN\s+MIGUEL\s+DE\s+ALLENDE\b", r"\b135\b", r"\bSMA\b"],
        "Guanajuato": [r"\b184\b", r"\bGUANAJUATO\b", r"\bGTO\b"],
        "Solidaridad": [r"\bSOLI\b", r"\bSOLIDARIDAD\b", r"\b192\b", r"\bIRAPUATO\b(?!\s*(?:VILLAS?|331)\b)"],
        "Silao": [r"\bSILAO\b", r"\b217\b"],
        "Salamanca": [r"\bSALAMANCA\b", r"\b175\b"]
    }

    def obtener_primera_coincidencia(texto: str) -> Optional[str]:
        if not texto:
            return None
        matches = []
        for sucursal, patrones in mapeo_sucursales.items():
            for patron in patrones:
                m = re.search(patron, texto)
                if m:
                    matches.append({"pos": m.start(), "sucursal": sucursal})
                    break
        if not matches:
            return None
        matches.sort(key=lambda x: x["pos"])
        return matches[0]["sucursal"]

    sucursal_encontrada = obtener_primera_coincidencia(asunto)

    if not sucursal_encontrada and cuerpo:
        cuerpo_limpio = re.split(r'_{3,}|={3,}|-{3,}|(?:\r?\n){2,}--\s*', cuerpo)[0]

        for sucursal, patrones in mapeo_sucursales.items():
            for patron in patrones:
                if re.search(r'\b(SUCURSAL|SUC|AGENCIA|PLAZA)\b.{0,15}?' + patron, cuerpo_limpio):
                    sucursal_encontrada = sucursal
                    break
            if sucursal_encontrada:
                break

        if not sucursal_encontrada:
            sucursal_encontrada = obtener_primera_coincidencia(cuerpo_limpio)

    if not sucursal_encontrada and cuerpo:
        sucursal_encontrada = obtener_primera_coincidencia(cuerpo)

    branch_result = sucursal_encontrada if sucursal_encontrada else "GENERAL"

    # 2. BÚSQUEDA DE IDENTIFICADOR
    id_tipo = None
    id_valor = None

    cliente_match = re.search(
        r'(?:\b(?:NO\.?|NUM\.?|NUMERO|N0\.?|N[°º]\.?|CLAVE|CVE|CODIGO|COD|ID)?\s*(?:DE\s*)?(?:CLIENTE|CTE|CLIE|IDCLIENTE)\b'
        r'|'
        r'\b(?:CLIENTE|CTE|CLIE|IDCLIENTE)\s*(?:DE\s*)?(?:NO\.?|NUM\.?|NUMERO|N0\.?|N[°º]\.?|CLAVE|CVE|CODIGO|COD|ID)?\b'
        r'|'
        r'#\s*(?:DE\s*)?(?:CLIENTE|CTE|CLIE)\b'
        r')'
        r'[\s:#\.-]*([0-9]{1,6})\b',
        texto_completo
    )

    rfc_prefix = re.search(r'\bRFC\s*[:\-\s]\s*([A-Z0-9\-\s]{10,16})\b', texto_completo)
    curp_prefix = re.search(r'\bCURP\s*[:\-\s]\s*([A-Z0-9\-\s]{18,22})\b', texto_completo)

    if cliente_match:
        id_tipo = "NUMERO_CLIENTE"
        id_valor = cliente_match.group(1).strip()
    elif rfc_prefix:
        id_tipo = "RFC"
        id_valor = re.sub(r'[\s\-]', '', rfc_prefix.group(1))
    elif curp_prefix:
        id_tipo = "CURP"
        id_valor = re.sub(r'[\s\-]', '', curp_prefix.group(1))
    else:
        curp_strict_search = re.search(r'\b[A-Z][AEIOUX][A-Z]{2}[0-9]{2}(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])[HM][A-Z]{2}[B-DF-HJ-NP-TV-XYZ]{3}[0-9A-Z][0-9]\b', texto_completo)
        rfc_strict_search = re.search(r'\b[A-Z&Ñ]{3,4}[0-9]{2}(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])[A-Z0-9]{3}\b', texto_completo)

        if rfc_strict_search:
            id_tipo = "RFC"
            id_valor = rfc_strict_search.group(0)
        elif curp_strict_search:
            id_tipo = "CURP"
            id_valor = curp_strict_search.group(0)
        else:
            EXCLUDED_NUMBERS = {"175", "135", "217", "184", "331", "192", "36130", "36540", "36250", "36000", "36500"}

            standalone_numbers = re.finditer(r'\b([0-9]{4,6})\b', texto_completo)
            for num_m in standalone_numbers:
                val = num_m.group(1)
                start_pos = num_m.start()
                pre_text = texto_completo[max(0, start_pos - 15):start_pos]
                if re.search(r'\b(C\.?P\.?|TEL|TELS|EXT|DISTR\.?|KM|AGENCIA|SUCURSAL|PLAZA)\b', pre_text):
                    continue
                if val in EXCLUDED_NUMBERS:
                    continue
                id_tipo = "NUMERO_CLIENTE"
                id_valor = val
                break

    # 3. VALIDACIÓN DE ESTRUCTURA
    if id_tipo:
        RFC_STRICT = r'^[A-Z&Ñ]{3,4}[0-9]{2}(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])[A-Z0-9]{3}$'
        CURP_STRICT = r'^[A-Z][AEIOUX][A-Z]{2}[0-9]{2}(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])[HM][A-Z]{2}[B-DF-HJ-NP-TV-XYZ]{3}[0-9A-Z][0-9]$'
        CLIENTE_STRICT = r'^[0-9]{1,6}$'

        is_valid = False
        if id_tipo == "NUMERO_CLIENTE":
            is_valid = bool(re.match(CLIENTE_STRICT, id_valor))
        elif id_tipo == "RFC":
            is_valid = bool(re.match(RFC_STRICT, id_valor))
        elif id_tipo == "CURP":
            is_valid = bool(re.match(CURP_STRICT, id_valor))

        structure_status = "Válida" if is_valid else "Estructura no válida"
    else:
        structure_status = "No encontrado"

    # 4. DEVOLUCIÓN DE RESULTADOS
    if not id_tipo:
        return {
            "status": "rejected",
            "search_by": None,
            "search_value": None,
            "branch": branch_result,
            "structure_status": structure_status,
            "reason": "No se localizó un identificador legible. Asegúrese de escribir de forma clara su Número de Cliente, RFC o CURP."
        }

    if not sucursal_encontrada:
        return {
            "status": "IDCliente",
            "search_by": id_tipo,
            "search_value": id_valor,
            "branch": "GENERAL",
            "structure_status": structure_status,
            "reason": "No se introdujo Sucursal, te muestro las referencias que tiene activas el cliente."
        }

    return {
        "status": "approved",
        "search_by": id_tipo,
        "search_value": id_valor,
        "branch": branch_result,
        "structure_status": structure_status
    }


# --- ENDPOINT 14: DESCARGAR ARCHIVO LOCAL/ALMACENAMIENTO ---
@app.get("/descargar_archivo/{filepath:path}")
def descargar_archivo(filepath: str):
    try:
        target_path = (BASE_DIR / filepath).resolve()

        if not str(target_path).startswith(str(BASE_DIR)):
            raise HTTPException(
                status_code=400, 
                detail="Acceso denegado: Intento de acceso a una ruta fuera del directorio permitido."
            )

        if not target_path.exists() or not target_path.is_file():
            raise HTTPException(
                status_code=404, 
                detail=f"El archivo '{filepath}' no existe o no se encuentra disponible."
            )

        return FileResponse(
            path=str(target_path), 
            filename=target_path.name
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al descargar archivo: {str(e)}")


# --- ENDPOINT 15: GENERAR CARTA RESPONSIVA (PDF 1 PAGINA EQUILIBRADA PARA CUENTA / DOCX PARA LAPTOP Y CELULAR) ---
@app.post("/generar-responsiva", response_class=Response)
def generar_responsiva(req: ResponsivaReq):
    try:
        tipo = req.tipo_plantilla.lower().strip()
        ahora = datetime.now()
        fecha_actual = ahora.strftime("%Y-%m-%d")
        meses_es = {
            1: "Ene", 2: "Feb", 3: "Mar", 4: "Abr",
            5: "May", 6: "Jun", 7: "Jul", 8: "Ago",
            9: "Sep", 10: "Oct", 11: "Nov", 12: "Dic"
        }
        fecha_legible = f"{ahora.day:02d} {meses_es[ahora.month]} {ahora.year}"
        nombre_persona_limpio = normalizar_nombre(req.nombre_completo or "Empleado")

        if tipo == "cuenta":
            logo_html = f'<img src="data:image/png;base64,{LOGO_B64}" style="max-height: 46px; width: auto;" />' if LOGO_B64 else '<b>GRUPO VEGUSA</b>'
            html_responsiva = f"""
            <!DOCTYPE html>
            <html lang="es">
            <head>
              <meta charset="UTF-8">
              <style>
                @page {{ size: Letter; margin: 12mm 15mm 12mm 15mm; }}
                body {{ font-family: Arial, Helvetica, sans-serif; color: #111827; font-size: 9.8pt; line-height: 1.35; margin: 0; padding: 0; }}
                .header {{ text-align: left; margin-bottom: 6px; }}
                h1 {{ font-size: 12pt; text-align: center; margin: 4px 0 12px 0; text-transform: uppercase; line-height: 1.25; }}
                h2 {{ font-size: 10.3pt; margin: 10px 0 5px 0; }}
                table {{ width: 100%; border-collapse: collapse; margin-bottom: 10px; font-size: 9.4pt; }}
                td {{ border: 1px solid #374151; padding: 4.5px 8px; }}
                .label {{ font-weight: bold; background-color: #f3f4f6; width: 21%; }}
                p {{ margin: 5.5px 0; text-align: justify; }}
                ol {{ margin: 5.5px 0 10px 20px; padding: 0; }}
                li {{ margin-bottom: 3.5px; text-align: justify; }}
                .firmas {{ margin-top: 24px; width: 100%; border: none; page-break-inside: avoid; }}
                .firmas td {{ border: none; padding: 13px 2px 3px 2px; font-size: 9.8pt; }}
              </style>
            </head>
            <body>
              <div class="header">{logo_html}</div>
              <h1>Carta Responsiva<br>Uso de Cuentas, Credenciales de Acceso y Sistemas de Información</h1>

              <h2>Datos del colaborador</h2>
              <table>
                <tr>
                  <td class="label">Nombre:</td>
                  <td colspan="3">{req.nombre_completo or ''}</td>
                </tr>
                <tr>
                  <td class="label">Unidad de negocio:</td>
                  <td>{req.unidad_negocio or ''}</td>
                  <td class="label">Departamento:</td>
                  <td>{req.departamento or ''}</td>
                </tr>
                <tr>
                  <td class="label">Puesto:</td>
                  <td colspan="3">{req.puesto or ''}</td>
                </tr>
                <tr>
                  <td class="label">Correo:</td>
                  <td>{req.correo or ''}</td>
                  <td class="label">Fecha:</td>
                  <td>{fecha_legible}</td>
                </tr>
              </table>

              <p>Declaro haber recibido acceso a los sistemas, plataformas tecnológicas y servicios digitales de Grupo VEGUSA y me comprometo a cumplir las siguientes disposiciones:</p>
              <p>Las cuentas de usuario, correos electrónicos, accesos a sistemas, aplicaciones, portales web y servicios tecnológicos asignados para mis funciones labores dentro de Grupo Vegusa son de uso personal e intransferible.</p>
              <p>Queda estrictamente prohibido compartir usuarios, contraseñas, códigos MFA, tokens, PIN, enlaces de autenticación o cualquier otro mecanismo de acceso.</p>
              <p>No utilizaré credenciales de otro colaborador ni permitiré que terceros utilicen las mías.</p>
              <p>Mantendré la confidencialidad de mis credenciales y notificaré inmediatamente cualquier sospecha de uso indebido, robo o compromiso de estas.</p>
              <p>Toda actividad realizada con mis credenciales será asociada a mi cuenta y será considerada efectuada bajo mi responsabilidad, salvo evidencia técnica que demuestre lo contrario.</p>

              <h2>SANCIONES POR INCUMPLIMIENTO</h2>
              <p>El incumplimiento de cualquiera de las obligaciones establecidas en esta carta constituye una falta grave a las disposiciones de seguridad, confidencialidad y disciplina interna de Grupo VEGUSA y traerá como consecuencia las siguientes medidas:</p>
              <ol type="a">
                <li>Suspensión preventiva o definitiva de los accesos y privilegios tecnológicos, cuando resulte necesario para proteger los sistemas y la información de la empresa.</li>
                <li>Aplicación de medidas disciplinarias conforme al Reglamento Interior de Trabajo y a las disposiciones laborales aplicables, respetando el procedimiento correspondiente.</li>
                <li>Rescisión de la relación laboral sin responsabilidad para el patrón, cuando los hechos acreditados actualicen alguna de las causales previstas en el artículo 47 de la Ley Federal del Trabajo, cumpliendo las formalidades legales correspondientes.</li>
                <li>Ejercicio de las acciones legales que resulten procedentes cuando la conducta pudiera constituir una infracción administrativa, un daño patrimonial o un ilícito, conforme a la legislación aplicable.</li>
              </ol>

              <p>Manifiesto que he leído, comprendido y aceptado el contenido de esta carta responsiva; que conozco las obligaciones y restricciones aquí establecidas y que asumo el compromiso de cumplirlas.</p>

              <table class="firmas">
                <tr><td><b>Nombre:</b> {req.nombre_completo or ''}</td></tr>
                <tr><td><b>Firma:</b> ____________________________________________________</td></tr>
                <tr><td><b>Fecha:</b> {fecha_legible}</td></tr>
              </table>
            </body>
            </html>
            """

            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=[
                        "--no-sandbox",
                        "--disable-setuid-sandbox",
                        "--disable-dev-shm-usage"
                    ]
                )
                context = browser.new_context()
                page = context.new_page()
                page.set_default_timeout(30000)
                page.set_content(html_responsiva, wait_until="domcontentloaded", timeout=30000)
                
                pdf_bytes = page.pdf(
                    format="Letter",
                    print_background=True,
                    margin={"top": "12mm", "bottom": "12mm", "left": "15mm", "right": "15mm"}
                )
                context.close()
                browser.close()

            nombre_archivo = f"Responsiva_Cuenta_{nombre_persona_limpio}.pdf"
            return pdf_response(pdf_bytes, nombre_archivo)

        filename_template = f"formato_{tipo}.docx" if tipo in ["laptop", "celular"] else "formato_laptop.docx"
        
        template_path = PLANTILLAS_DIR / filename_template
        if not template_path.exists():
            template_path = BASE_DIR / filename_template
            
        if not template_path.exists():
            disponibles_plantillas = [f.name for f in PLANTILLAS_DIR.glob("*.docx")] if PLANTILLAS_DIR.exists() else []
            disponibles_raiz = [f.name for f in BASE_DIR.glob("*.docx")] if BASE_DIR.exists() else []
            raise HTTPException(
                status_code=404, 
                detail=f"No se encontró la plantilla '{filename_template}' en '{PLANTILLAS_DIR}' ni en '{BASE_DIR}'. Disponibles en plantillas: {disponibles_plantillas}, en raíz: {disponibles_raiz}"
            )
            
        doc = DocxTemplate(str(template_path))
        
        context = {
            "unidad": req.unidad_negocio or "",
            "Unidad": req.unidad_negocio or "",
            "sucursal": req.sucursal or "",
            "extension": req.extension or "",
            "nombre_completo": req.nombre_completo or "",
            "correo": req.correo or "",
            "puesto": req.puesto or "",
            "departamento": req.departamento or "",
            "fecha_documento": fecha_legible,
            "fecha_ingreso": req.fecha_ingreso or "",
            "fecha ingreso": req.fecha_ingreso or "",
            "marca": req.marca or "",
            "modelo": req.modelo or "",
            "procesador": req.procesador or "",
            "serie": req.serie or "",
            "marca_mov": req.marca_mov or "",
            "modelo_mov": req.modelo_mov or "",
            "IMEI": req.IMEI or "",
            "serie_mov": req.serie_mov or "",
            "numero_movil": req.numero_movil or ""
        }
        
        doc.render(context)
        out_buf = BytesIO()
        doc.save(out_buf)
        docx_bytes = out_buf.getvalue()
        
        nombre_archivo = f"Responsiva_{tipo.capitalize()}_{nombre_persona_limpio}.docx"

        return docx_response(docx_bytes, nombre_archivo)
    except HTTPException:
        raise
    except Exception as e:
        print(f">>> [ERROR GENERAR-RESPONSIVA]: {str(e)}")
        raise HTTPException(
            status_code=500, 
            detail=f"Error al procesar la carta responsiva: {str(e)}"
        )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)