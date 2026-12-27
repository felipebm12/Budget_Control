"""Motor de geração de relatórios PDF corporativos (ReportLab) do BudgetControl SaaS."""
from __future__ import annotations

import base64
import io
import logging
import math
import re
import threading
from datetime import datetime
from xml.sax.saxutils import escape as xml_escape

from PIL import Image as PILImage
from PIL import ImageOps
from reportlab.graphics.shapes import Circle, Drawing, Line, Path as GPath, Polygon, PolyLine, Rect
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.platypus import (
    HRFlowable,
    Image as RLImage,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

import config
from pdf_fonts import FONT, FONT_BOLD, garantir_fontes

log = logging.getLogger(__name__)

# ── Paleta de cores (alinhada ao DESIGN-SYSTEM.md) ────────────────────────────
COR_PRIMARIA       = colors.HexColor("#D9642B")  # Terracota corporativo (--primaria)
COR_PRIMARIA_E     = colors.HexColor("#B8501F")  # Terracota escuro (--primaria-hover)
COR_PRIMARIA_CLARA = colors.HexColor("#FDF0E8")  # Destaque suave (--primaria-light)
COR_PRIMARIA_BORDA = colors.HexColor("#F0B899")  # Borda quente (--primaria-border)
COR_FUNDO_SUAVE    = colors.HexColor("#FAF7F5")  # Superfície de cards/faixas
COR_ZEBRA          = colors.HexColor("#FCFAF8")  # Zebrado sutil (--cinza-50)
COR_GRADE          = colors.HexColor("#E7DFD9")  # Grade neutra quente (--cinza-200)
COR_BORDA_FORTE    = colors.HexColor("#D5C9C1")  # Divisória neutra (--cinza-300)
COR_TEXTO          = colors.HexColor("#231E1B")  # Texto principal (--cinza-800)
COR_TEXTO_MEDIO    = colors.HexColor("#574E48")  # Subtítulos/rótulos (--cinza-600)
COR_TEXTO_SUAVE    = colors.HexColor("#786D66")  # Metadados/rodapé (--cinza-400)
COR_TOTAL_BG       = colors.HexColor("#FDF0E8")  # Fundo para linha de totais
COR_OK             = colors.HexColor("#E5F5ED")  # Verde claro (--verde-bg)
COR_OK_TXT         = colors.HexColor("#0F6B49")  # Verde escuro (--verde-hover)
COR_OK_ACENTO      = colors.HexColor("#16845B")  # Verde principal (--verde)
COR_PERTO          = colors.HexColor("#FEF3C7")  # Âmbar claro (--ambar-bg)
COR_PERTO_TXT      = colors.HexColor("#B45309")  # Âmbar escuro (--ambar)
COR_PERTO_ACENTO   = colors.HexColor("#D97706")  # Âmbar destaque
COR_ALERTA         = colors.HexColor("#FDECEC")  # Vermelho claro (--vermelho-bg)
COR_ALERTA_TXT     = colors.HexColor("#C53030")  # Vermelho escuro (--vermelho)
COR_AZUL_ACENTO    = colors.HexColor("#2563A6")  # Azul corporativo (--azul)
COR_NEUTRO_BG      = colors.HexColor("#F4EFEC")  # Fundo neutro (--cinza-100)

# ── Dimensões da página (landscape letter: 792 x 612 pt) ──────────────────────
PAGESIZE = landscape(letter)
MARGEM_ESQ = 28
MARGEM_DIR = 28
MARGEM_SUP = 22
MARGEM_INF = 40
LARGURA_UTIL = PAGESIZE[0] - MARGEM_ESQ - MARGEM_DIR  # 736 pt

# ── Limites e validação da logo enviada ───────────────────────────────────────
MAX_LOGO_W = 160.0
MAX_LOGO_H = 48.0
_MAX_LOGO_BYTES = 300 * 1024
_MAX_LOGO_CHARS = 420_000
_MAX_LOGO_PIXELS = 4096
_DATA_URL_IMAGEM_RE = re.compile(r"^data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$")

EMPRESA_CONFIG_PADRAO_PDF = {
    "nome_empresa": "Controle Corporativo de Despesas",
    "icone_tipo": "preset",
    "icone_preset": "cifrao",
    "icone_imagem": None,
}

ICONES_PRESET_SUPORTADOS = {
    "cifrao",
    "predio",
    "maleta",
    "grafico",
    "escudo",
    "estrela",
    "globo",
    "loja",
    "industria",
    "engrenagem",
}

_ESTILOS_CACHE: dict | None = None
_ESTILOS_LOCK = threading.Lock()


def _esc(valor) -> str:
    """Escapa caracteres especiais XML (<, >, &) para evitar falhas ou injeção no ReportLab Paragraph."""
    return xml_escape(str(valor if valor is not None else ""))


def _parse_moeda_br(valor) -> float:
    """Converte string monetária pt-BR (ex.: 'R$ 1.234,56' ou '-R$ 10,00') ou número para float."""
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor or "").strip()
    if not texto:
        return 0.0
    negativo = "-" in texto
    limpo = re.sub(r"[^0-9,.]", "", texto)
    if not limpo:
        return 0.0
    if "," in limpo and "." in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    elif "," in limpo:
        limpo = limpo.replace(",", ".")
    try:
        num = float(limpo)
        return -num if negativo else num
    except ValueError:
        return 0.0


def _fmt_moeda_br(valor: float) -> str:
    """Formata float em moeda brasileira (ex.: 'R$ 1.234,56' ou '-R$ 1.234,56')."""
    try:
        num = float(valor or 0)
    except (TypeError, ValueError):
        num = 0.0
    sinal = "-" if num < 0 else ""
    formatado = f"{abs(num):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {formatado}"


def _fmt_percentual_br(valor: float) -> str:
    """Formata float em percentual brasileiro (ex.: '78,75%')."""
    try:
        num = float(valor or 0)
    except (TypeError, ValueError):
        num = 0.0
    return f"{num:.2f}%".replace(".", ",")


def _calcular_status_resumo(pct: float, orcado: float, gasto: float) -> str:
    """Classifica o status orçamentário quando não fornecido externamente."""
    if orcado == 0 and gasto == 0:
        return "Sem orçamento"
    if orcado == 0 and gasto > 0:
        return "Acima do orçamento"
    if pct >= 100:
        return "Acima do orçamento"
    if pct >= 80:
        return "Perto do orçamento"
    return "Dentro do orçamento"


def _classificar_status(status_texto: str, s: dict) -> dict:
    """Retorna estilos, fundo e cor de acento associados a um rótulo de status."""
    st_up = str(status_texto or "").upper()
    if "ACIMA" in st_up or "ALERTA" in st_up:
        return {
            "estilo_celula": s["celula_alerta"],
            "estilo_kpi": s["kpi_valor_alerta"],
            "bg_linha": COR_ALERTA,
            "acento": COR_ALERTA_TXT,
        }
    if "PERTO" in st_up:
        return {
            "estilo_celula": s["celula_perto"],
            "estilo_kpi": s["kpi_valor_perto"],
            "bg_linha": COR_PERTO,
            "acento": COR_PERTO_ACENTO,
        }
    if "SEM ORÇAMENTO" in st_up or "SEM ORCAMENTO" in st_up:
        return {
            "estilo_celula": s["celula_neutro"],
            "estilo_kpi": s["kpi_valor"],
            "bg_linha": None,
            "acento": COR_TEXTO_SUAVE,
        }
    return {
        "estilo_celula": s["celula_ok"],
        "estilo_kpi": s["kpi_valor_ok"],
        "bg_linha": COR_OK,
        "acento": COR_OK_ACENTO,
    }


def _normalizar_empresa_config(empresa_config: dict | None) -> dict:
    """Aplica padrões seguros para nome e identidade visual da empresa."""
    base = dict(EMPRESA_CONFIG_PADRAO_PDF)
    if not isinstance(empresa_config, dict):
        return base

    nome = re.sub(r"\s+", " ", str(empresa_config.get("nome_empresa") or "").strip())
    if nome:
        base["nome_empresa"] = nome[:80]

    tipo = str(empresa_config.get("icone_tipo") or "preset").strip().lower()
    base["icone_tipo"] = tipo if tipo in ("preset", "upload") else "preset"

    preset = str(empresa_config.get("icone_preset") or "cifrao").strip().lower()
    base["icone_preset"] = preset if preset in ICONES_PRESET_SUPORTADOS else "cifrao"

    img = empresa_config.get("icone_imagem")
    if base["icone_tipo"] == "upload" and isinstance(img, str) and img.strip():
        base["icone_imagem"] = img.strip()
    else:
        base["icone_imagem"] = None

    return base


def _truncar_texto_canvas(c: pdf_canvas.Canvas, texto: str, font_name: str, font_size: float, max_width: float) -> str:
    """Trunca texto com reticências para não invadir outras áreas do rodapé."""
    limpo = re.sub(r"\s+", " ", str(texto or "")).strip()
    if c.stringWidth(limpo, font_name, font_size) <= max_width:
        return limpo
    reticencias = "..."
    disponivel = max_width - c.stringWidth(reticencias, font_name, font_size)
    if disponivel <= 0:
        return reticencias
    atual = limpo
    while atual and c.stringWidth(atual, font_name, font_size) > disponivel:
        atual = atual[:-1]
    return atual.rstrip() + reticencias


def _estilos() -> dict:
    """Cria (ou retorna do cache de forma thread-safe) todos os ParagraphStyles usados no PDF."""
    global _ESTILOS_CACHE
    if _ESTILOS_CACHE is not None:
        return _ESTILOS_CACHE

    with _ESTILOS_LOCK:
        if _ESTILOS_CACHE is not None:
            return _ESTILOS_CACHE

        garantir_fontes()
        base = getSampleStyleSheet()

        _ESTILOS_CACHE = {
            "empresa_eyebrow": ParagraphStyle(
                "EmpresaEyebrow", parent=base["Normal"],
                fontSize=8.5, leading=11, textColor=COR_PRIMARIA_E,
                alignment=1, fontName=FONT_BOLD, spaceAfter=2,
            ),
            "titulo": ParagraphStyle(
                "Titulo", parent=base["Heading1"],
                fontSize=15, leading=18.5, textColor=COR_TEXTO,
                spaceBefore=0, spaceAfter=3, alignment=1, fontName=FONT_BOLD,
            ),
            "subtitulo": ParagraphStyle(
                "Subtitulo", parent=base["Normal"],
                fontSize=8.5, leading=11.5, textColor=COR_TEXTO_MEDIO,
                spaceAfter=4, alignment=1, fontName=FONT,
            ),
            "filtros_faixa": ParagraphStyle(
                "FiltrosFaixa", parent=base["Normal"],
                fontSize=7.5, leading=10, textColor=COR_TEXTO_MEDIO,
                alignment=1, fontName=FONT,
            ),
            "kpi_rotulo": ParagraphStyle(
                "KpiRotulo", parent=base["Normal"],
                fontSize=6.8, leading=8.5, textColor=COR_TEXTO_MEDIO,
                fontName=FONT_BOLD, spaceAfter=2,
            ),
            "kpi_valor": ParagraphStyle(
                "KpiValor", parent=base["Normal"],
                fontSize=12.5, leading=15, textColor=COR_TEXTO,
                fontName=FONT_BOLD, spaceAfter=1.5,
            ),
            "kpi_valor_ok": ParagraphStyle(
                "KpiValorOK", parent=base["Normal"],
                fontSize=12.5, leading=15, textColor=COR_OK_TXT,
                fontName=FONT_BOLD, spaceAfter=1.5,
            ),
            "kpi_valor_perto": ParagraphStyle(
                "KpiValorPerto", parent=base["Normal"],
                fontSize=12.5, leading=15, textColor=COR_PERTO_TXT,
                fontName=FONT_BOLD, spaceAfter=1.5,
            ),
            "kpi_valor_alerta": ParagraphStyle(
                "KpiValorAlerta", parent=base["Normal"],
                fontSize=12.5, leading=15, textColor=COR_ALERTA_TXT,
                fontName=FONT_BOLD, spaceAfter=1.5,
            ),
            "kpi_detalhe": ParagraphStyle(
                "KpiDetalhe", parent=base["Normal"],
                fontSize=6.8, leading=8.5, textColor=COR_TEXTO_SUAVE,
                fontName=FONT,
            ),
            "celula": ParagraphStyle(
                "Celula", parent=base["Normal"],
                fontSize=7.5, leading=9.5, textColor=COR_TEXTO, fontName=FONT,
            ),
            "celula_centro": ParagraphStyle(
                "CelulaCentro", parent=base["Normal"],
                fontSize=7.5, leading=9.5, textColor=COR_TEXTO, alignment=1, fontName=FONT,
            ),
            "celula_direita": ParagraphStyle(
                "CelulaDireita", parent=base["Normal"],
                fontSize=7.5, leading=9.5, textColor=COR_TEXTO, alignment=2, fontName=FONT,
            ),
            "celula_bold": ParagraphStyle(
                "CelulaBold", parent=base["Normal"],
                fontSize=7.5, leading=9.5, textColor=COR_TEXTO, fontName=FONT_BOLD,
            ),
            "celula_bold_centro": ParagraphStyle(
                "CelulaBoldCentro", parent=base["Normal"],
                fontSize=7.5, leading=9.5, textColor=COR_TEXTO, alignment=1, fontName=FONT_BOLD,
            ),
            "celula_bold_direita": ParagraphStyle(
                "CelulaBoldDireita", parent=base["Normal"],
                fontSize=7.5, leading=9.5, textColor=COR_TEXTO, alignment=2, fontName=FONT_BOLD,
            ),
            "celula_alerta": ParagraphStyle(
                "CelulaAlerta", parent=base["Normal"],
                fontSize=7.5, leading=9.5, textColor=COR_ALERTA_TXT, fontName=FONT_BOLD,
            ),
            "celula_perto": ParagraphStyle(
                "CelulaPerto", parent=base["Normal"],
                fontSize=7.5, leading=9.5, textColor=COR_PERTO_TXT, fontName=FONT_BOLD,
            ),
            "celula_ok": ParagraphStyle(
                "CelulaOK", parent=base["Normal"],
                fontSize=7.5, leading=9.5, textColor=COR_OK_TXT, fontName=FONT_BOLD,
            ),
            "celula_neutro": ParagraphStyle(
                "CelulaNeutro", parent=base["Normal"],
                fontSize=7.5, leading=9.5, textColor=COR_TEXTO_SUAVE, fontName=FONT_BOLD,
            ),
            "cabecalho": ParagraphStyle(
                "Cabecalho", parent=base["Normal"],
                fontSize=7.8, leading=9.5, textColor=colors.white, fontName=FONT_BOLD,
            ),
            "cabecalho_centro": ParagraphStyle(
                "CabecalhoCentro", parent=base["Normal"],
                fontSize=7.8, leading=9.5, textColor=colors.white, fontName=FONT_BOLD, alignment=1,
            ),
            "cabecalho_direita": ParagraphStyle(
                "CabecalhoDireita", parent=base["Normal"],
                fontSize=7.8, leading=9.5, textColor=colors.white, fontName=FONT_BOLD, alignment=2,
            ),
            "vazio": ParagraphStyle(
                "Vazio", parent=base["Normal"],
                fontSize=9, leading=13, textColor=COR_TEXTO_MEDIO, alignment=1, fontName=FONT,
            ),
        }
        return _ESTILOS_CACHE


# ── Logo da Empresa (upload proporcional ou emblema vetorial) ─────────────────

def _construir_logo_imagem(data_url: str) -> RLImage | None:
    """
    Valida e converte uma data URL PNG/JPEG/WebP em Flowable Image proporcional e centralizado.
    Normaliza para PNG (RGBA/RGB) via Pillow para evitar incompatibilidades do ReportLab.
    Retorna None em caso de conteúdo inválido para acionamento seguro do fallback vetorial.
    """
    if not isinstance(data_url, str):
        return None
    img_str = data_url.strip()
    if not img_str or len(img_str) > _MAX_LOGO_CHARS:
        log.warning("Logo da empresa ignorada no PDF: payload ausente ou acima do limite permitido.")
        return None

    match = _DATA_URL_IMAGEM_RE.match(img_str)
    if not match:
        log.warning("Logo da empresa ignorada no PDF: formato data URL inválido.")
        return None

    mime_subtipo = match.group(1).lower()
    _, _, b64_payload = img_str.partition(",")
    try:
        raw_bytes = base64.b64decode(b64_payload, validate=True)
    except Exception:
        log.warning("Logo da empresa ignorada no PDF: Base64 inválido.")
        return None

    if not raw_bytes or len(raw_bytes) > _MAX_LOGO_BYTES:
        log.warning("Logo da empresa ignorada no PDF: tamanho binário fora do limite permitido.")
        return None

    if mime_subtipo == "png":
        assinatura_ok = raw_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    elif mime_subtipo == "jpeg":
        assinatura_ok = raw_bytes.startswith(b"\xff\xd8\xff")
    elif mime_subtipo == "webp":
        assinatura_ok = len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP"
    else:
        assinatura_ok = False

    if not assinatura_ok:
        log.warning("Logo da empresa ignorada no PDF: magic bytes incompatíveis com o MIME declarado.")
        return None

    try:
        with PILImage.open(io.BytesIO(raw_bytes)) as pil_raw:
            pil_img = ImageOps.exif_transpose(pil_raw)
            w, h = pil_img.size
            if w < 1 or h < 1 or w > _MAX_LOGO_PIXELS or h > _MAX_LOGO_PIXELS:
                log.warning("Logo da empresa ignorada no PDF: dimensões fora do intervalo permitido (%sx%s).", w, h)
                return None

            tem_alpha = (
                pil_img.mode in ("RGBA", "LA")
                or (pil_img.mode == "P" and "transparency" in pil_img.info)
                or "A" in pil_img.getbands()
            )
            pil_norm = pil_img.convert("RGBA" if tem_alpha else "RGB")

            png_buf = io.BytesIO()
            pil_norm.save(png_buf, format="PNG", optimize=True)
            png_buf.seek(0)
    except Exception as exc:
        log.warning("Falha ao decodificar logo da empresa para o PDF: %s", exc)
        return None

    escala = min(MAX_LOGO_W / w, MAX_LOGO_H / h)
    largura_pt = max(1.0, w * escala)
    altura_pt = max(1.0, h * escala)

    logo = RLImage(png_buf, width=largura_pt, height=altura_pt)
    logo.hAlign = "CENTER"
    return logo


def _construir_emblema_preset(icone_preset: str) -> Drawing:
    """
    Desenha um emblema quadrado arredondado terracota com ícone vetorial branco
    correspondente aos 10 presets de templates/partials/empresa_icone.html.
    """
    chave = (icone_preset or "cifrao").strip().lower()
    if chave not in ICONES_PRESET_SUPORTADOS:
        chave = "cifrao"

    d = Drawing(44, 44)
    d.hAlign = "CENTER"

    # Fundo arredondado corporativo
    d.add(Rect(
        1, 1, 42, 42, rx=10, ry=10,
        fillColor=COR_PRIMARIA,
        strokeColor=COR_PRIMARIA_E,
        strokeWidth=0.6,
    ))

    # Espaço de coordenadas SVG 24x24 centralizado em 44x44 (ox=10, oy=10), eixo Y invertido
    ox = 10.0
    oy = 10.0

    def pt(x: float, y: float) -> tuple[float, float]:
        return (ox + x, oy + (24.0 - y))

    stroke_kw = {
        "strokeColor": colors.white,
        "strokeWidth": 1.85,
        "strokeLineCap": 1,
        "strokeLineJoin": 1,
    }

    def add_line(x1: float, y1: float, x2: float, y2: float) -> None:
        px1, py1 = pt(x1, y1)
        px2, py2 = pt(x2, y2)
        d.add(Line(px1, py1, px2, py2, **stroke_kw))

    def add_polyline(pontos: list[tuple[float, float]]) -> None:
        coords: list[float] = []
        for x, y in pontos:
            px, py = pt(x, y)
            coords.extend([px, py])
        d.add(PolyLine(coords, **stroke_kw))

    def add_polygon(pontos: list[tuple[float, float]]) -> None:
        coords: list[float] = []
        for x, y in pontos:
            px, py = pt(x, y)
            coords.extend([px, py])
        d.add(Polygon(coords, fillColor=None, **stroke_kw))

    def add_circle(cx: float, cy: float, r: float, fill=None) -> None:
        px, py = pt(cx, cy)
        d.add(Circle(px, py, r, fillColor=fill, **stroke_kw))

    if chave == "cifrao":
        add_line(12, 2.5, 12, 21.5)
        p = GPath(fillColor=None, **stroke_kw)
        p.moveTo(*pt(16.5, 6))
        p.lineTo(*pt(9.8, 6))
        p.curveTo(*pt(6.2, 6), *pt(6.2, 12), *pt(9.8, 12))
        p.lineTo(*pt(14.2, 12))
        p.curveTo(*pt(17.8, 12), *pt(17.8, 18), *pt(14.2, 18))
        p.lineTo(*pt(6.8, 18))
        d.add(p)

    elif chave == "predio":
        add_line(3, 21, 21, 21)
        add_polyline([(5, 21), (5, 7), (13, 3), (13, 21)])
        add_polyline([(19, 21), (19, 11), (13, 7)])
        for wy in (9, 12.2, 15.4):
            add_line(9, wy, 9.01, wy)

    elif chave == "maleta":
        px, py = pt(2, 21)
        d.add(Rect(px, py, 20, 13.5, rx=2, ry=2, fillColor=None, **stroke_kw))
        add_polyline([(16, 21), (16, 5), (14.5, 3.8), (9.5, 3.8), (8, 5), (8, 21)])

    elif chave == "grafico":
        add_polyline([(2, 18), (9, 11), (14, 15.5), (22, 6)])
        add_polyline([(16.5, 6), (22, 6), (22, 11.5)])

    elif chave == "escudo":
        p = GPath(fillColor=None, **stroke_kw)
        p.moveTo(*pt(12, 21.5))
        p.curveTo(*pt(18.5, 18.2), *pt(19.8, 13.5), *pt(19.8, 6))
        p.lineTo(*pt(12, 3))
        p.lineTo(*pt(4.2, 6))
        p.curveTo(*pt(4.2, 13.5), *pt(5.5, 18.2), *pt(12, 21.5))
        p.closePath()
        d.add(p)

    elif chave == "estrela":
        pts_estrela = []
        for idx in range(10):
            ang = math.radians(-90 + idx * 36)
            raio = 9.5 if idx % 2 == 0 else 4.2
            pts_estrela.append((12 + math.cos(ang) * raio, 12 + math.sin(ang) * raio))
        add_polygon(pts_estrela)

    elif chave == "globo":
        add_circle(12, 12, 9.2)
        add_line(2.8, 12, 21.2, 12)
        p_esq = GPath(fillColor=None, **stroke_kw)
        p_esq.moveTo(*pt(12, 2.8))
        p_esq.curveTo(*pt(7.2, 7.2), *pt(7.2, 16.8), *pt(12, 21.2))
        d.add(p_esq)
        p_dir = GPath(fillColor=None, **stroke_kw)
        p_dir.moveTo(*pt(12, 2.8))
        p_dir.curveTo(*pt(16.8, 7.2), *pt(16.8, 16.8), *pt(12, 21.2))
        d.add(p_dir)

    elif chave == "loja":
        add_polygon([(3, 9), (5, 4), (19, 4), (21, 9)])
        add_polyline([(3.5, 9), (3.5, 20.5), (20.5, 20.5), (20.5, 9)])
        add_polyline([(9, 20.5), (9, 13), (15, 13), (15, 20.5)])

    elif chave == "industria":
        add_line(2.5, 20.5, 21.5, 20.5)
        add_polyline([(4, 20.5), (4, 9), (9.5, 12.5), (9.5, 9), (15, 12.5), (15, 4), (20, 4), (20, 20.5)])

    elif chave == "engrenagem":
        add_circle(12, 12, 3.0)
        add_circle(12, 12, 6.2)
        for idx in range(8):
            ang = math.radians(idx * 45)
            x1 = 12 + math.cos(ang) * 6.3
            y1 = 12 + math.sin(ang) * 6.3
            x2 = 12 + math.cos(ang) * 9.0
            y2 = 12 + math.sin(ang) * 9.0
            add_line(x1, y1, x2, y2)

    return d


def _construir_elemento_logo(empresa_cfg: dict):
    """Retorna a imagem enviada proporcional (se válida) ou o emblema vetorial do preset."""
    if empresa_cfg.get("icone_tipo") == "upload" and empresa_cfg.get("icone_imagem"):
        logo_img = _construir_logo_imagem(empresa_cfg["icone_imagem"])
        if logo_img is not None:
            return logo_img
    return _construir_emblema_preset(empresa_cfg.get("icone_preset", "cifrao"))


# ── Cabeçalho, Filtros, KPIs e Rodapé Paginado ────────────────────────────────

def _construir_cabecalho(
    story: list,
    s: dict,
    titulo_relatorio: str,
    subtitulo_html: str,
    empresa_cfg: dict,
    filtros_ativos: list[tuple[str, str]] | None = None,
) -> None:
    """Adiciona logo centralizada no topo, nome da empresa, título, divisória e filtros ativos."""
    story.append(_construir_elemento_logo(empresa_cfg))
    story.append(Spacer(1, 5))
    story.append(Paragraph(_esc(empresa_cfg["nome_empresa"].upper()), s["empresa_eyebrow"]))
    story.append(Paragraph(_esc(titulo_relatorio), s["titulo"]))
    story.append(Paragraph(subtitulo_html, s["subtitulo"]))
    story.append(HRFlowable(
        width="100%",
        thickness=1.2,
        color=COR_PRIMARIA,
        spaceBefore=2,
        spaceAfter=7,
    ))

    filtros_validos = [
        (str(rotulo).strip(), str(valor).strip())
        for rotulo, valor in (filtros_ativos or [])
        if str(rotulo).strip() and str(valor).strip()
    ]
    if filtros_validos:
        trechos = [f"<b>{_esc(rotulo)}:</b> {_esc(valor)}" for rotulo, valor in filtros_validos]
        texto_filtros = "<b>Filtros aplicados:</b> " + " &nbsp;&bull;&nbsp; ".join(trechos)
        faixa = Table([[Paragraph(texto_filtros, s["filtros_faixa"])]], colWidths=[LARGURA_UTIL])
        faixa.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, -1), COR_FUNDO_SUAVE),
            ("BOX",           (0, 0), (-1, -1), 0.5, COR_GRADE),
            ("TOPPADDING",    (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING",   (0, 0), (-1, -1), 8),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 8),
            ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ]))
        story.append(faixa)
        story.append(Spacer(1, 7))


def _construir_cards_kpi(cards: list[dict], s: dict, largura_total: float = LARGURA_UTIL) -> Table:
    """Constrói faixa horizontal com 4 cards executivos de resumo somando largura_total."""
    qtd = len(cards)
    gap = 8.0
    largura_card = (largura_total - gap * (qtd - 1)) / qtd

    linha = []
    col_widths = []
    comandos = [
        ("VALIGN",        (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING",    (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING",   (0, 0), (-1, -1), 0),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 0),
    ]

    for idx, card in enumerate(cards):
        col = idx * 2
        if idx > 0:
            linha.append("")
            col_widths.append(gap)

        estilo_val = card.get("estilo_valor", s["kpi_valor"])
        conteudo = [
            Paragraph(_esc(card["rotulo"].upper()), s["kpi_rotulo"]),
            Paragraph(_esc(card["valor"]), estilo_val),
            Paragraph(_esc(card.get("detalhe", "")), s["kpi_detalhe"]),
        ]
        linha.append(conteudo)
        col_widths.append(largura_card)

        bg = card.get("cor_fundo", COR_FUNDO_SUAVE)
        acento = card.get("cor_acento", COR_PRIMARIA)
        comandos.extend([
            ("BACKGROUND",   (col, 0), (col, 0), bg),
            ("BOX",          (col, 0), (col, 0), 0.5, COR_GRADE),
            ("LINEABOVE",    (col, 0), (col, 0), 2.2, acento),
            ("LEFTPADDING",  (col, 0), (col, 0), 9),
            ("RIGHTPADDING", (col, 0), (col, 0), 9),
        ])

    tabela_kpis = Table([linha], colWidths=col_widths)
    tabela_kpis.setStyle(TableStyle(comandos))
    return tabela_kpis


def _construir_estado_vazio(mensagem: str, s: dict) -> Table:
    """Bloco centralizado para relatórios sem registros no período selecionado."""
    box = Table([[Paragraph(_esc(mensagem), s["vazio"])]], colWidths=[LARGURA_UTIL])
    box.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, -1), COR_FUNDO_SUAVE),
        ("BOX",           (0, 0), (-1, -1), 0.6, COR_GRADE),
        ("TOPPADDING",    (0, 0), (-1, -1), 22),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 22),
        ("LEFTPADDING",   (0, 0), (-1, -1), 16),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 16),
        ("ALIGN",         (0, 0), (-1, -1), "CENTER"),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return box


def _criar_canvas_factory(nome_empresa: str, titulo_curto: str, gerado_em: str):
    """Retorna uma subclasse de Canvas thread-safe (via closure) com barra superior e rodapé 'Página X de Y'."""
    class _CanvasRodapeNumerado(pdf_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states: list[dict] = []

        def showPage(self):
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            garantir_fontes()
            total_paginas = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self._desenhar_moldura_pagina(total_paginas)
                super().showPage()
            super().save()

        def _desenhar_moldura_pagina(self, total_paginas: int) -> None:
            page_w, page_h = self._pagesize
            self.saveState()

            # Faixa superior institucional
            self.setFillColor(COR_PRIMARIA)
            self.rect(0, page_h - 3, page_w, 3, stroke=0, fill=1)

            # Linha divisória do rodapé
            self.setStrokeColor(COR_GRADE)
            self.setLineWidth(0.6)
            self.line(MARGEM_ESQ, 28, page_w - MARGEM_DIR, 28)

            # Texto esquerdo (empresa + título curto)
            self.setFillColor(COR_TEXTO_SUAVE)
            self.setFont(FONT, 7)
            texto_esq = _truncar_texto_canvas(
                self,
                f"{nome_empresa}  •  {titulo_curto}",
                FONT,
                7,
                280,
            )
            self.drawString(MARGEM_ESQ, 15, texto_esq)

            # Texto central (data/hora de geração)
            self.drawCentredString(page_w / 2.0, 15, f"Gerado em {gerado_em}")

            # Texto direito (paginação)
            self.setFillColor(COR_TEXTO_MEDIO)
            self.setFont(FONT_BOLD, 7.5)
            self.drawRightString(
                page_w - MARGEM_DIR,
                15,
                f"Página {self._pageNumber} de {total_paginas}",
            )

            self.restoreState()

    return _CanvasRodapeNumerado


def _criar_documento(destino) -> SimpleDocTemplate:
    """Cria SimpleDocTemplate padronizado para todos os 3 relatórios PDF."""
    return SimpleDocTemplate(
        destino,
        pagesize=PAGESIZE,
        rightMargin=MARGEM_DIR,
        leftMargin=MARGEM_ESQ,
        topMargin=MARGEM_SUP,
        bottomMargin=MARGEM_INF,
    )


# ── Geradores de Relatórios ───────────────────────────────────────────────────

def gerar_pdf_resumo(
    dados: list,
    periodo_texto: str = "Geral",
    arquivo_destino=None,
    empresa_config: dict | None = None,
    filtros_ativos: list[tuple[str, str]] | None = None,
    resumo_kpis: dict | None = None,
):
    """
    Gera o PDF com a visão resumida mensal de orçamentos, gastos e saldos no intervalo de datas.
    Aceita linhas com 5 itens [mes, orcado, gasto, pct, status] (legado/CLI) ou
    6 itens [mes, orcado, gasto, saldo, pct, status].
    Aceita caminho em disco (str) ou buffer em memória (io.BytesIO).
    """
    destino = arquivo_destino or config.ARQUIVO_PDF
    doc = _criar_documento(destino)
    s = _estilos()
    empresa_cfg = _normalizar_empresa_config(empresa_config)
    agora = datetime.now().strftime("%d/%m/%Y às %H:%M")
    canvas_cls = _criar_canvas_factory(empresa_cfg["nome_empresa"], "Visão Resumida", agora)

    story: list = []
    subtitulo_html = (
        f"<b>Período:</b> {_esc(periodo_texto)} &nbsp;&bull;&nbsp; "
        f"<b>{len(dados)}</b> período(s) exibido(s)"
    )
    _construir_cabecalho(
        story,
        s,
        titulo_relatorio="Relatório Orçamentário — Visão Resumida",
        subtitulo_html=subtitulo_html,
        empresa_cfg=empresa_cfg,
        filtros_ativos=filtros_ativos,
    )

    if not dados:
        story.append(Spacer(1, 10))
        story.append(_construir_estado_vazio("Nenhum dado encontrado para o período selecionado.", s))
        doc.build(story, canvasmaker=canvas_cls)
        return destino

    # Normaliza linhas (5 ou 6 colunas) e acumula totais para KPIs e linha TOTAL GERAL
    linhas_norm = []
    soma_orcado = 0.0
    soma_gasto = 0.0
    for linha in dados:
        if len(linha) >= 6:
            mes_txt, orc_fmt, gas_fmt, sal_fmt, pct_fmt, status_txt = linha[:6]
            orc_val = _parse_moeda_br(orc_fmt)
            gas_val = _parse_moeda_br(gas_fmt)
        else:
            mes_txt, orc_fmt, gas_fmt, pct_fmt, status_txt = linha[:5]
            orc_val = _parse_moeda_br(orc_fmt)
            gas_val = _parse_moeda_br(gas_fmt)
            sal_fmt = _fmt_moeda_br(orc_val - gas_val)

        soma_orcado += orc_val
        soma_gasto += gas_val
        linhas_norm.append((mes_txt, orc_fmt, gas_fmt, sal_fmt, pct_fmt, str(status_txt)))

    if isinstance(resumo_kpis, dict):
        tot_orc_val = float(resumo_kpis.get("total_orcado", soma_orcado))
        tot_gas_val = float(resumo_kpis.get("total_gasto", soma_gasto))
        tot_sal_val = float(resumo_kpis.get("saldo", tot_orc_val - tot_gas_val))
        pct_geral_val = float(
            resumo_kpis.get(
                "percentual",
                round((tot_gas_val / tot_orc_val * 100), 2) if tot_orc_val > 0 else 0.0,
            )
        )
        tot_orc_fmt = resumo_kpis.get("total_orcado_fmt") or _fmt_moeda_br(tot_orc_val)
        tot_gas_fmt = resumo_kpis.get("total_gasto_fmt") or _fmt_moeda_br(tot_gas_val)
        tot_sal_fmt = resumo_kpis.get("saldo_fmt") or _fmt_moeda_br(tot_sal_val)
        pct_geral_fmt = resumo_kpis.get("percentual_fmt") or _fmt_percentual_br(pct_geral_val)
        status_geral = str(
            resumo_kpis.get("status")
            or _calcular_status_resumo(pct_geral_val, tot_orc_val, tot_gas_val)
        )
    else:
        tot_orc_val = soma_orcado
        tot_gas_val = soma_gasto
        tot_sal_val = soma_orcado - soma_gasto
        pct_geral_val = round((tot_gas_val / tot_orc_val * 100), 2) if tot_orc_val > 0 else 0.0
        tot_orc_fmt = _fmt_moeda_br(tot_orc_val)
        tot_gas_fmt = _fmt_moeda_br(tot_gas_val)
        tot_sal_fmt = _fmt_moeda_br(tot_sal_val)
        pct_geral_fmt = _fmt_percentual_br(pct_geral_val)
        status_geral = _calcular_status_resumo(pct_geral_val, tot_orc_val, tot_gas_val)

    info_st_geral = _classificar_status(status_geral, s)
    cards = [
        {
            "rotulo": "Total Orçado",
            "valor": tot_orc_fmt,
            "detalhe": f"{len(linhas_norm)} período(s)",
            "cor_acento": COR_AZUL_ACENTO,
        },
        {
            "rotulo": "Total Gasto",
            "valor": tot_gas_fmt,
            "detalhe": "Despesas realizadas",
            "cor_acento": COR_PRIMARIA,
        },
        {
            "rotulo": "Saldo do Período",
            "valor": tot_sal_fmt,
            "detalhe": "Saldo disponível" if tot_sal_val >= 0 else "Acima do previsto",
            "cor_acento": COR_OK_ACENTO if tot_sal_val >= 0 else COR_ALERTA_TXT,
            "estilo_valor": s["kpi_valor_ok"] if tot_sal_val >= 0 else s["kpi_valor_alerta"],
        },
        {
            "rotulo": "Utilização Geral",
            "valor": pct_geral_fmt,
            "detalhe": status_geral,
            "cor_acento": info_st_geral["acento"],
            "cor_fundo": info_st_geral["bg_linha"] or COR_FUNDO_SUAVE,
            "estilo_valor": info_st_geral["estilo_kpi"],
        },
    ]
    story.append(_construir_cards_kpi(cards, s))
    story.append(Spacer(1, 10))

    cabecalhos = ["Mês / Período", "Orçado (R$)", "Gasto (R$)", "Saldo (R$)", "% Utilizado", "Status"]
    table_data = [[
        Paragraph(cabecalhos[0], s["cabecalho"]),
        Paragraph(cabecalhos[1], s["cabecalho_direita"]),
        Paragraph(cabecalhos[2], s["cabecalho_direita"]),
        Paragraph(cabecalhos[3], s["cabecalho_direita"]),
        Paragraph(cabecalhos[4], s["cabecalho_centro"]),
        Paragraph(cabecalhos[5], s["cabecalho"]),
    ]]

    comandos = [
        ("BACKGROUND",    (0, 0), (-1, 0),  COR_PRIMARIA),
        ("ALIGN",         (0, 0), (-1, -1), "LEFT"),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING",    (0, 0), (-1, 0),  6),
        ("BOTTOMPADDING", (0, 0), (-1, 0),  6),
        ("TOPPADDING",    (0, 1), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 5),
        ("LEFTPADDING",   (0, 0), (-1, -1), 6),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 6),
        ("LINEBELOW",     (0, 0), (-1, 0),  1.0, COR_PRIMARIA_E),
        ("GRID",          (0, 0), (-1, -1), 0.45, COR_GRADE),
        ("BOX",           (0, 0), (-1, -1), 0.7, COR_BORDA_FORTE),
    ]

    for i, (mes_txt, orc_fmt, gas_fmt, sal_fmt, pct_fmt, status_txt) in enumerate(linhas_norm, start=1):
        info_st = _classificar_status(status_txt, s)
        table_data.append([
            Paragraph(_esc(mes_txt), s["celula_bold"]),
            Paragraph(_esc(orc_fmt), s["celula_direita"]),
            Paragraph(_esc(gas_fmt), s["celula_direita"]),
            Paragraph(_esc(sal_fmt), s["celula_direita"]),
            Paragraph(_esc(pct_fmt), s["celula_centro"]),
            Paragraph(_esc(status_txt), info_st["estilo_celula"]),
        ])
        st_up = status_txt.upper()
        if "ACIMA" in st_up or "ALERTA" in st_up:
            comandos.append(("BACKGROUND", (0, i), (-1, i), COR_ALERTA))
        elif "PERTO" in st_up:
            comandos.append(("BACKGROUND", (0, i), (-1, i), COR_PERTO))
        elif i % 2 == 0:
            comandos.append(("BACKGROUND", (0, i), (-1, i), COR_ZEBRA))

    table_data.append([
        Paragraph("TOTAL GERAL", s["celula_bold"]),
        Paragraph(_esc(tot_orc_fmt), s["celula_bold_direita"]),
        Paragraph(_esc(tot_gas_fmt), s["celula_bold_direita"]),
        Paragraph(_esc(tot_sal_fmt), s["celula_bold_direita"]),
        Paragraph(_esc(pct_geral_fmt), s["celula_bold_centro"]),
        Paragraph(_esc(status_geral), info_st_geral["estilo_celula"]),
    ])
    comandos.extend([
        ("BACKGROUND", (0, -1), (-1, -1), COR_TOTAL_BG),
        ("LINEABOVE",  (0, -1), (-1, -1), 1.2, COR_PRIMARIA_E),
    ])

    tabela = Table(table_data, colWidths=[140, 128, 128, 128, 86, 126], repeatRows=1)
    tabela.setStyle(TableStyle(comandos))

    story.append(tabela)
    doc.build(story, canvasmaker=canvas_cls)
    log.info("PDF Resumo gerado com sucesso.")
    return destino


def gerar_pdf_detalhado(
    despesas: list,
    periodo_texto: str = "Geral",
    total_gasto: str = "R$ 0,00",
    arquivo_destino=None,
    empresa_config: dict | None = None,
    filtros_ativos: list[tuple[str, str]] | None = None,
):
    """
    Gera o PDF com a visão detalhada de despesas individuais da empresa,
    discriminando Setor Responsável, Setor Destino, Fornecedor, Categoria e Destino.
    Aceita caminho em disco (str) ou buffer em memória (io.BytesIO).
    """
    destino = arquivo_destino or config.ARQUIVO_PDF
    doc = _criar_documento(destino)
    s = _estilos()
    empresa_cfg = _normalizar_empresa_config(empresa_config)
    agora = datetime.now().strftime("%d/%m/%Y às %H:%M")
    canvas_cls = _criar_canvas_factory(empresa_cfg["nome_empresa"], "Relatório Detalhado", agora)

    story: list = []
    subtitulo_html = (
        f"<b>Período:</b> {_esc(periodo_texto)} &nbsp;&bull;&nbsp; "
        f"<b>{len(despesas)}</b> lançamento(s) registrado(s)"
    )
    _construir_cabecalho(
        story,
        s,
        titulo_relatorio="Relatório Detalhado de Despesas",
        subtitulo_html=subtitulo_html,
        empresa_cfg=empresa_cfg,
        filtros_ativos=filtros_ativos,
    )

    if not despesas:
        story.append(Spacer(1, 10))
        story.append(_construir_estado_vazio("Nenhuma despesa encontrada para o período selecionado.", s))
        doc.build(story, canvasmaker=canvas_cls)
        return destino

    valores = []
    for d in despesas:
        if d.get("valor") is not None:
            valores.append(float(d.get("valor") or 0))
        else:
            valores.append(_parse_moeda_br(d.get("valor_fmt")))
    soma_valores = sum(valores)
    ticket_medio = soma_valores / len(valores) if valores else 0.0
    maior_despesa = max(valores) if valores else 0.0

    cards = [
        {
            "rotulo": "Total Gasto",
            "valor": total_gasto,
            "detalhe": "Soma do período filtrado",
            "cor_acento": COR_PRIMARIA,
        },
        {
            "rotulo": "Lançamentos",
            "valor": str(len(despesas)),
            "detalhe": "Despesas registradas",
            "cor_acento": COR_AZUL_ACENTO,
        },
        {
            "rotulo": "Ticket Médio",
            "valor": _fmt_moeda_br(ticket_medio),
            "detalhe": "Média por lançamento",
            "cor_acento": COR_OK_ACENTO,
        },
        {
            "rotulo": "Maior Despesa",
            "valor": _fmt_moeda_br(maior_despesa),
            "detalhe": "Maior valor individual",
            "cor_acento": COR_PERTO_ACENTO,
        },
    ]
    story.append(_construir_cards_kpi(cards, s))
    story.append(Spacer(1, 10))

    cabecalhos = [
        "Data",
        "Descrição",
        "Setor Resp.",
        "Setor Dest.",
        "Fornecedor",
        "Categoria",
        "Destino",
        "Valor (R$)",
    ]
    table_data = [[
        Paragraph(cabecalhos[0], s["cabecalho_centro"]),
        Paragraph(cabecalhos[1], s["cabecalho"]),
        Paragraph(cabecalhos[2], s["cabecalho"]),
        Paragraph(cabecalhos[3], s["cabecalho"]),
        Paragraph(cabecalhos[4], s["cabecalho"]),
        Paragraph(cabecalhos[5], s["cabecalho"]),
        Paragraph(cabecalhos[6], s["cabecalho"]),
        Paragraph(cabecalhos[7], s["cabecalho_direita"]),
    ]]

    comandos = [
        ("BACKGROUND",    (0, 0), (-1, 0),  COR_PRIMARIA),
        ("ALIGN",         (0, 0), (-1, -1), "LEFT"),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING",    (0, 0), (-1, 0),  5.5),
        ("BOTTOMPADDING", (0, 0), (-1, 0),  5.5),
        ("TOPPADDING",    (0, 1), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 4),
        ("LEFTPADDING",   (0, 0), (-1, -1), 5),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 5),
        ("LINEBELOW",     (0, 0), (-1, 0),  1.0, COR_PRIMARIA_E),
        ("GRID",          (0, 0), (-1, -1), 0.45, COR_GRADE),
        ("BOX",           (0, 0), (-1, -1), 0.7, COR_BORDA_FORTE),
    ]

    for i, d in enumerate(despesas, start=1):
        table_data.append([
            Paragraph(_esc(d.get("data", "")), s["celula_centro"]),
            Paragraph(_esc(d.get("descricao", "")), s["celula"]),
            Paragraph(_esc(d.get("setor", "-")), s["celula"]),
            Paragraph(_esc(d.get("setor_destino", d.get("setor", "-"))), s["celula"]),
            Paragraph(_esc(d.get("fornecedor", "-")), s["celula"]),
            Paragraph(_esc(d.get("categoria", "-")), s["celula"]),
            Paragraph(_esc(d.get("destino", "-")), s["celula"]),
            Paragraph(_esc(d.get("valor_fmt", "")), s["celula_bold_direita"]),
        ])
        if i % 2 == 0:
            comandos.append(("BACKGROUND", (0, i), (-1, i), COR_ZEBRA))

    table_data.append([
        Paragraph("TOTAL", s["celula_bold"]),
        Paragraph(f"{len(despesas)} despesa(s)", s["celula_bold"]),
        Paragraph("", s["celula"]),
        Paragraph("", s["celula"]),
        Paragraph("", s["celula"]),
        Paragraph("", s["celula"]),
        Paragraph("", s["celula"]),
        Paragraph(_esc(total_gasto), s["celula_bold_direita"]),
    ])
    comandos.extend([
        ("BACKGROUND", (0, -1), (-1, -1), COR_TOTAL_BG),
        ("LINEABOVE",  (0, -1), (-1, -1), 1.2, COR_PRIMARIA_E),
    ])

    tabela = Table(table_data, colWidths=[56, 152, 82, 82, 96, 86, 94, 88], repeatRows=1)
    tabela.setStyle(TableStyle(comandos))

    story.append(tabela)
    doc.build(story, canvasmaker=canvas_cls)
    log.info("PDF Detalhado gerado com sucesso.")
    return destino


def gerar_pdf_resumo_setores(
    setores: list,
    ano: int,
    total_orcado_fmt: str = "R$ 0,00",
    total_gasto_fmt: str = "R$ 0,00",
    saldo_geral_fmt: str = "R$ 0,00",
    percentual_geral_fmt: str = "0,00%",
    status_geral: str = "Dentro do orçamento",
    arquivo_destino=None,
    empresa_config: dict | None = None,
):
    """
    Gera o PDF com o resumo anual de orçamento versus gasto real por setor.
    Aceita caminho em disco (str) ou buffer em memória (io.BytesIO).
    """
    destino = arquivo_destino or config.ARQUIVO_PDF
    doc = _criar_documento(destino)
    s = _estilos()
    empresa_cfg = _normalizar_empresa_config(empresa_config)
    agora = datetime.now().strftime("%d/%m/%Y às %H:%M")
    canvas_cls = _criar_canvas_factory(empresa_cfg["nome_empresa"], "Resumo por Setor", agora)

    story: list = []
    subtitulo_html = (
        f"<b>Ano de Referência:</b> {_esc(ano)} &nbsp;&bull;&nbsp; "
        f"<b>{len(setores)}</b> setor(es) consolidado(s)"
    )
    _construir_cabecalho(
        story,
        s,
        titulo_relatorio="Resumo Anual de Orçamento por Setor",
        subtitulo_html=subtitulo_html,
        empresa_cfg=empresa_cfg,
    )

    if not setores:
        story.append(Spacer(1, 10))
        story.append(_construir_estado_vazio("Nenhum setor encontrado para o ano selecionado.", s))
        doc.build(story, canvasmaker=canvas_cls)
        return destino

    saldo_val = _parse_moeda_br(saldo_geral_fmt)
    info_st_geral = _classificar_status(status_geral, s)
    cards = [
        {
            "rotulo": "Total Orçado",
            "valor": total_orcado_fmt,
            "detalhe": f"Ano {ano}",
            "cor_acento": COR_AZUL_ACENTO,
        },
        {
            "rotulo": "Total Gasto",
            "valor": total_gasto_fmt,
            "detalhe": f"{len(setores)} setor(es)",
            "cor_acento": COR_PRIMARIA,
        },
        {
            "rotulo": "Saldo Geral",
            "valor": saldo_geral_fmt,
            "detalhe": "Saldo disponível" if saldo_val >= 0 else "Acima do previsto",
            "cor_acento": COR_OK_ACENTO if saldo_val >= 0 else COR_ALERTA_TXT,
            "estilo_valor": s["kpi_valor_ok"] if saldo_val >= 0 else s["kpi_valor_alerta"],
        },
        {
            "rotulo": "Utilização Anual",
            "valor": percentual_geral_fmt,
            "detalhe": status_geral,
            "cor_acento": info_st_geral["acento"],
            "cor_fundo": info_st_geral["bg_linha"] or COR_FUNDO_SUAVE,
            "estilo_valor": info_st_geral["estilo_kpi"],
        },
    ]
    story.append(_construir_cards_kpi(cards, s))
    story.append(Spacer(1, 10))

    cabecalhos = ["Setor / Departamento", "Orçado (R$)", "Gasto (R$)", "Saldo (R$)", "% Utilizado", "Status"]
    table_data = [[
        Paragraph(cabecalhos[0], s["cabecalho"]),
        Paragraph(cabecalhos[1], s["cabecalho_direita"]),
        Paragraph(cabecalhos[2], s["cabecalho_direita"]),
        Paragraph(cabecalhos[3], s["cabecalho_direita"]),
        Paragraph(cabecalhos[4], s["cabecalho_centro"]),
        Paragraph(cabecalhos[5], s["cabecalho"]),
    ]]

    comandos = [
        ("BACKGROUND",    (0, 0), (-1, 0),  COR_PRIMARIA),
        ("ALIGN",         (0, 0), (-1, -1), "LEFT"),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING",    (0, 0), (-1, 0),  6),
        ("BOTTOMPADDING", (0, 0), (-1, 0),  6),
        ("TOPPADDING",    (0, 1), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 5),
        ("LEFTPADDING",   (0, 0), (-1, -1), 6),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 6),
        ("LINEBELOW",     (0, 0), (-1, 0),  1.0, COR_PRIMARIA_E),
        ("GRID",          (0, 0), (-1, -1), 0.45, COR_GRADE),
        ("BOX",           (0, 0), (-1, -1), 0.7, COR_BORDA_FORTE),
    ]

    for i, item in enumerate(setores, start=1):
        sem_orcamento = (item.get("total_orcado", 0) == 0 and item.get("total_gasto", 0) == 0)
        status_texto = "Sem orçamento" if sem_orcamento else str(item.get("status", "Dentro do orçamento"))
        info_st = _classificar_status(status_texto, s)

        table_data.append([
            Paragraph(_esc(item.get("setor_nome", "-")), s["celula_bold"]),
            Paragraph(_esc(item.get("total_orcado_fmt", "R$ 0,00")), s["celula_direita"]),
            Paragraph(_esc(item.get("total_gasto_fmt", "R$ 0,00")), s["celula_direita"]),
            Paragraph(_esc(item.get("saldo_fmt", "R$ 0,00")), s["celula_direita"]),
            Paragraph(_esc(item.get("percentual_fmt", "0,00%")), s["celula_centro"]),
            Paragraph(_esc(status_texto), info_st["estilo_celula"]),
        ])

        st_up = status_texto.upper()
        if "ACIMA" in st_up or "ALERTA" in st_up:
            comandos.append(("BACKGROUND", (0, i), (-1, i), COR_ALERTA))
        elif "PERTO" in st_up:
            comandos.append(("BACKGROUND", (0, i), (-1, i), COR_PERTO))
        elif i % 2 == 0:
            comandos.append(("BACKGROUND", (0, i), (-1, i), COR_ZEBRA))

    table_data.append([
        Paragraph("TOTAL GERAL", s["celula_bold"]),
        Paragraph(_esc(total_orcado_fmt), s["celula_bold_direita"]),
        Paragraph(_esc(total_gasto_fmt), s["celula_bold_direita"]),
        Paragraph(_esc(saldo_geral_fmt), s["celula_bold_direita"]),
        Paragraph(_esc(percentual_geral_fmt), s["celula_bold_centro"]),
        Paragraph(_esc(status_geral), info_st_geral["estilo_celula"]),
    ])
    comandos.extend([
        ("BACKGROUND", (0, -1), (-1, -1), COR_TOTAL_BG),
        ("LINEABOVE",  (0, -1), (-1, -1), 1.2, COR_PRIMARIA_E),
    ])

    tabela = Table(table_data, colWidths=[186, 112, 112, 112, 84, 130], repeatRows=1)
    tabela.setStyle(TableStyle(comandos))

    story.append(tabela)
    doc.build(story, canvasmaker=canvas_cls)
    log.info("PDF Resumo por Setor gerado com sucesso.")
    return destino


def criar_pdf(dados: list, empresa_config: dict | None = None) -> None:
    """Compatibilidade reversa com o main.py CLI."""
    gerar_pdf_resumo(
        dados,
        periodo_texto=f"Ano {config.ANO_FILTRO}",
        empresa_config=empresa_config,
    )