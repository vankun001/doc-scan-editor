import os
import uuid
from typing import Any, Dict, List, Tuple

import pymupdf as fitz  # PyMuPDF
import numpy as np
import pytesseract
from PIL import Image, ImageDraw, ImageFont

from .fonts import map_pdf_font_name, resolve_font_path
from .style_analyzer import analyze_text_style, rgb_to_hex, sample_background_rgb

RENDER_DPI = 180
PDF_SCALE = RENDER_DPI / 72.0


def _int_color_to_hex(color_int: int) -> str:
    r = (color_int >> 16) & 255
    g = (color_int >> 8) & 255
    b = color_int & 255
    return f"#{r:02x}{g:02x}{b:02x}"


def extract_pdf_native_blocks(
    pdf_page: fitz.Page, img_rgb: np.ndarray, page_index: int
) -> List[Dict[str, Any]]:
    """Extract exact text spans/lines with native font metadata from a digital PDF page."""
    data = pdf_page.get_text("dict")
    blocks_out: List[Dict[str, Any]] = []
    H, W = img_rgb.shape[:2]

    for b in data.get("blocks", []):
        if b.get("type") != 0:
            continue
        for line in b.get("lines", []):
            spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
            if not spans:
                continue

            # Group adjacent spans on the same line that share compatible style
            grouped: List[List[Dict[str, Any]]] = []
            for sp in spans:
                if not grouped:
                    grouped.append([sp])
                else:
                    prev = grouped[-1][-1]
                    same_size = abs(sp.get("size", 12) - prev.get("size", 12)) < 0.8
                    same_color = sp.get("color") == prev.get("color")
                    same_flags = (sp.get("flags", 0) & 18) == (prev.get("flags", 0) & 18)
                    gap = sp["bbox"][0] - prev["bbox"][2]
                    if same_size and same_color and same_flags and gap < sp.get("size", 12) * 1.8:
                        grouped[-1].append(sp)
                    else:
                        grouped.append([sp])

            for group in grouped:
                text = "".join(s.get("text", "") for s in group).strip()
                if not text:
                    continue

                x0 = min(s["bbox"][0] for s in group) * PDF_SCALE
                y0 = min(s["bbox"][1] for s in group) * PDF_SCALE
                x1 = max(s["bbox"][2] for s in group) * PDF_SCALE
                y1 = max(s["bbox"][3] for s in group) * PDF_SCALE

                x = max(0, int(round(x0)))
                y = max(0, int(round(y0)))
                w = max(4, min(W - x, int(round(x1 - x0))))
                h = max(4, min(H - y, int(round(y1 - y0))))

                # Pick dominant span (longest text)
                dom = max(group, key=lambda s: len(s.get("text", "")))
                flags = int(dom.get("flags", 0))
                font_name = str(dom.get("font", ""))
                is_italic = bool(flags & 2) or ("italic" in font_name.lower()) or ("oblique" in font_name.lower())
                is_serif = bool(flags & 4)
                is_mono = bool(flags & 8)
                is_bold = bool(flags & 16) or ("bold" in font_name.lower()) or ("black" in font_name.lower())

                mapped_family = map_pdf_font_name(font_name, is_serif=is_serif, is_mono=is_mono)
                font_size_px = max(8, int(round(float(dom.get("size", 12.0)) * PDF_SCALE)))
                text_hex = _int_color_to_hex(int(dom.get("color", 0)))
                bg_rgb = sample_background_rgb(img_rgb, x, y, w, h)

                blocks_out.append(
                    {
                        "id": f"p{page_index}_{uuid.uuid4().hex[:8]}",
                        "page": page_index,
                        "x": x,
                        "y": y,
                        "w": w,
                        "h": h,
                        "originalText": text,
                        "text": text,
                        "fontFamily": mapped_family,
                        "detectedFontName": font_name,
                        "fontSize": font_size_px,
                        "color": text_hex,
                        "bgColor": rgb_to_hex(bg_rgb),
                        "bgMode": "inpaint",
                        "bold": is_bold,
                        "italic": is_italic,
                        "underline": False,
                        "align": "left",
                        "letterSpacing": 0.0,
                        "lineHeight": 1.2,
                        "opacity": 1.0,
                        "offsetX": 0,
                        "offsetY": 0,
                        "rotation": 0.0,
                        "source": "pdf_native",
                        "confidence": 100,
                        "modified": False,
                        "deleted": False,
                        "isCustom": False,
                        "eraseOriginal": True,
                    }
                )
    return blocks_out


def extract_ocr_blocks(
    img_rgb: np.ndarray, page_index: int, lang: str = "vie+eng"
) -> List[Dict[str, Any]]:
    """Run Tesseract OCR on an image and match exact visual style for each detected text line."""
    pil_img = Image.fromarray(img_rgb)
    data = pytesseract.image_to_data(
        pil_img, lang=lang, config="--psm 6", output_type=pytesseract.Output.DICT
    )

    lines: Dict[Tuple[int, int, int], List[int]] = {}
    n = len(data["text"])
    for i in range(n):
        word = (data["text"][i] or "").strip()
        try:
            conf = float(data["conf"][i])
        except Exception:
            conf = -1.0
        if not word or conf < 20:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(i)

    blocks_out: List[Dict[str, Any]] = []
    for key, indices in lines.items():
        # Split line into segments if there is a wide horizontal gap (e.g., table columns)
        indices.sort(key=lambda idx: data["left"][idx])
        segments: List[List[int]] = []
        for idx in indices:
            if not segments:
                segments.append([idx])
            else:
                prev_idx = segments[-1][-1]
                prev_right = data["left"][prev_idx] + data["width"][prev_idx]
                cur_left = data["left"][idx]
                avg_h = max(data["height"][prev_idx], data["height"][idx], 12)
                if cur_left - prev_right > avg_h * 2.4:
                    segments.append([idx])
                else:
                    segments[-1].append(idx)

        for seg in segments:
            text = " ".join(data["text"][i].strip() for i in seg)
            if not text:
                continue
            x0 = min(data["left"][i] for i in seg)
            y0 = min(data["top"][i] for i in seg)
            x1 = max(data["left"][i] + data["width"][i] for i in seg)
            y1 = max(data["top"][i] + data["height"][i] for i in seg)
            w = max(4, x1 - x0)
            h = max(4, y1 - y0)
            confs = [float(data["conf"][i]) for i in seg if float(data["conf"][i]) >= 0]
            avg_conf = int(round(sum(confs) / len(confs))) if confs else 75

            style = analyze_text_style(img_rgb, (x0, y0, w, h))
            blocks_out.append(
                {
                    "id": f"p{page_index}_{uuid.uuid4().hex[:8]}",
                    "page": page_index,
                    "x": int(x0),
                    "y": int(y0),
                    "w": int(w),
                    "h": int(h),
                    "originalText": text,
                    "text": text,
                    "fontFamily": style["fontFamily"],
                    "detectedFontName": f"{style['fontFamily']} (OCR)",
                    "fontSize": style["fontSize"],
                    "color": style["color"],
                    "bgColor": style["bgColor"],
                    "bgMode": "inpaint",
                    "bold": style["bold"],
                    "italic": style["italic"],
                    "underline": False,
                    "align": "left",
                    "letterSpacing": 0.0,
                    "lineHeight": 1.2,
                    "opacity": 1.0,
                    "offsetX": 0,
                    "offsetY": 0,
                    "rotation": 0.0,
                    "source": "ocr",
                    "confidence": avg_conf,
                    "modified": False,
                    "deleted": False,
                    "isCustom": False,
                    "eraseOriginal": True,
                }
            )

    # Sort top-to-bottom, left-to-right
    blocks_out.sort(key=lambda b: (b["y"], b["x"]))
    return blocks_out


def analyze_custom_region(
    img_rgb: np.ndarray, page_index: int, x: int, y: int, w: int, h: int, lang: str = "vie+eng"
) -> Dict[str, Any]:
    """Run OCR + visual style analysis on a user-selected rectangle."""
    H, W = img_rgb.shape[:2]
    x = max(0, min(W - 2, int(round(x))))
    y = max(0, min(H - 2, int(round(y))))
    w = max(4, min(W - x, int(round(w))))
    h = max(4, min(H - y, int(round(h))))

    style = analyze_text_style(img_rgb, (x, y, w, h))

    # Pad slightly for cleaner Tesseract crop recognition
    pad = 6
    cx0, cy0 = max(0, x - pad), max(0, y - pad)
    cx1, cy1 = min(W, x + w + pad), min(H, y + h + pad)
    crop_pil = Image.fromarray(img_rgb[cy0:cy1, cx0:cx1])
    try:
        ocr_text = pytesseract.image_to_string(crop_pil, lang=lang, config="--psm 6").strip()
    except Exception:
        ocr_text = ""

    return {
        "id": f"p{page_index}_{uuid.uuid4().hex[:8]}",
        "page": page_index,
        "x": x,
        "y": y,
        "w": w,
        "h": h,
        "originalText": ocr_text,
        "text": ocr_text or "Văn bản mới",
        "fontFamily": style["fontFamily"],
        "detectedFontName": f"{style['fontFamily']} (Chọn vùng)",
        "fontSize": style["fontSize"],
        "color": style["color"],
        "bgColor": style["bgColor"],
        "bgMode": "inpaint",
        "bold": style["bold"],
        "italic": style["italic"],
        "underline": False,
        "align": "left",
        "letterSpacing": 0.0,
        "lineHeight": 1.2,
        "opacity": 1.0,
        "offsetX": 0,
        "offsetY": 0,
        "rotation": 0.0,
        "source": "custom_region",
        "confidence": 90 if ocr_text else 100,
        "modified": True,
        "deleted": False,
        "isCustom": True,
        "eraseOriginal": bool(ocr_text),
    }


def _load_font(family: str, size: int, bold: bool = False, italic: bool = False):
    path = resolve_font_path(family, bold=bold, italic=italic)
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def generate_sample_document(output_path: str, kind: str = "image") -> str:
    """
    Generate a crisp, realistic Vietnamese invoice/document sample (PNG or PDF)
    featuring multiple font families, weights, colors, and tinted boxes so users
    can immediately test scanning and style-matched editing.
    """
    W, H = 1240, 1754  # A4 at ~150 DPI
    img = Image.new("RGB", (W, H), (252, 251, 248))
    draw = ImageDraw.Draw(img)

    f_serif_b = lambda sz: _load_font("Liberation Serif", sz, bold=True)
    f_serif_i = lambda sz: _load_font("Liberation Serif", sz, italic=True)
    f_sans = lambda sz: _load_font("Liberation Sans", sz)
    f_sans_b = lambda sz: _load_font("Liberation Sans", sz, bold=True)
    f_mono = lambda sz: _load_font("Liberation Mono", sz, bold=True)

    # Top accent bar
    draw.rectangle([0, 0, W, 18], fill=(22, 78, 99))

    # Header section
    draw.text((90, 72), "CÔNG TY TNHH GIẢI PHÁP CÔNG NGHỆ MINH ANH", font=f_sans_b(30), fill=(22, 78, 99))
    draw.text((90, 118), "Địa chỉ: 128 Nguyễn Thị Minh Khai, Quận 3, TP. Hồ Chí Minh", font=f_sans(21), fill=(71, 85, 105))
    draw.text((90, 150), "Mã số thuế: 0316849201  •  Hotline: 028 3910 8866", font=f_sans(21), fill=(71, 85, 105))

    # Document code badge
    draw.rounded_rectangle([850, 72, 1150, 168], radius=10, fill=(241, 245, 249), outline=(203, 213, 225), width=2)
    draw.text((878, 86), "MÃ CHỨNG TỪ", font=f_sans_b(17), fill=(100, 116, 139))
    draw.text((878, 114), "HD-2026-0842", font=f_mono(30), fill=(15, 23, 42))

    # Divider
    draw.line([(90, 210), (1150, 210)], fill=(203, 213, 225), width=2)

    # Document Title (Serif Bold + Italic subtitle)
    draw.text((290, 250), "BIÊN BẢN BÀN GIAO & NGHIỆM THU", font=f_serif_b(40), fill=(15, 23, 42))
    draw.text((405, 308), "Ngày 22 tháng 12 năm 2026 — TP. Hồ Chí Minh", font=f_serif_i(24), fill=(71, 85, 105))

    # Client info box (warm cream tint)
    draw.rounded_rectangle([90, 380, 1150, 560], radius=10, fill=(248, 246, 240), outline=(226, 221, 210), width=2)
    draw.text((120, 404), "THÔNG TIN KHÁCH HÀNG", font=f_sans_b(20), fill=(180, 83, 9))
    draw.text((120, 444), "Đơn vị nhận: Công ty Cổ phần Thương mại Đại Phát", font=f_sans_b(24), fill=(24, 24, 27))
    draw.text((120, 482), "Người đại diện: Ông Nguyễn Hoàng Nam — Giám đốc vận hành", font=f_sans(22), fill=(39, 39, 42))
    draw.text((120, 516), "Email: hoangnam@daiphat.vn   |   Điện thoại: 0909 456 789", font=f_sans(22), fill=(39, 39, 42))

    # Table header
    ty = 615
    draw.rectangle([90, ty, 1150, ty + 54], fill=(22, 78, 99))
    draw.text((114, ty + 14), "STT", font=f_sans_b(21), fill=(255, 255, 255))
    draw.text((200, ty + 14), "Hạng mục bàn giao", font=f_sans_b(21), fill=(255, 255, 255))
    draw.text((730, ty + 14), "Số lượng", font=f_sans_b(21), fill=(255, 255, 255))
    draw.text((920, ty + 14), "Thành tiền (VNĐ)", font=f_sans_b(21), fill=(255, 255, 255))

    rows = [
        ("01", "Thiết kế hệ thống nhận diện thương hiệu", "01 gói", "18.500.000"),
        ("02", "Xây dựng ứng dụng quản lý hồ sơ PDF", "01 bộ", "32.000.000"),
        ("03", "Đào tạo hướng dẫn sử dụng & bảo trì", "12 tháng", "6.500.000"),
    ]
    ry = ty + 54
    for idx, (stt, item, qty, price) in enumerate(rows):
        row_bg = (255, 255, 255) if idx % 2 == 0 else (248, 250, 252)
        draw.rectangle([90, ry, 1150, ry + 66], fill=row_bg, outline=(226, 232, 240), width=1)
        draw.text((118, ry + 20), stt, font=f_sans_b(21), fill=(51, 65, 85))
        draw.text((200, ry + 20), item, font=f_sans(22), fill=(15, 23, 42))
        draw.text((735, ry + 20), qty, font=f_sans(22), fill=(51, 65, 85))
        draw.text((935, ry + 20), price, font=f_mono(22), fill=(15, 23, 42))
        ry += 66

    # Total highlight box
    draw.rounded_rectangle([680, ry + 28, 1150, ry + 110], radius=8, fill=(236, 253, 245), outline=(167, 243, 208), width=2)
    draw.text((710, ry + 52), "TỔNG CỘNG:", font=f_sans_b(24), fill=(6, 95, 70))
    draw.text((905, ry + 48), "57.000.000 đ", font=f_sans_b(28), fill=(4, 120, 87))

    # Notes & Signatures
    ny = ry + 165
    draw.text((90, ny), "Ghi chú: Hai bên xác nhận các hạng mục trên đã được bàn giao đầy đủ, đúng tiến độ.", font=f_serif_i(22), fill=(63, 63, 70))

    sy = ny + 120
    draw.text((170, sy), "ĐẠI DIỆN BÊN GIAO", font=f_sans_b(22), fill=(15, 23, 42))
    draw.text((195, sy + 36), "(Ký và ghi rõ họ tên)", font=f_serif_i(19), fill=(100, 116, 139))
    draw.text((175, sy + 160), "Trần Minh Quân", font=f_serif_b(26), fill=(22, 78, 99))

    draw.text((810, sy), "ĐẠI DIỆN BÊN NHẬN", font=f_sans_b(22), fill=(15, 23, 42))
    draw.text((835, sy + 36), "(Ký và ghi rõ họ tên)", font=f_serif_i(19), fill=(100, 116, 139))
    draw.text((795, sy + 160), "Nguyễn Hoàng Nam", font=f_serif_b(26), fill=(22, 78, 99))

    if kind == "pdf":
        # Create a real vector PDF with embedded Unicode text using PyMuPDF
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)  # A4 pt
        # Insert the background template shapes (by drawing vector elements or image)
        # Better yet: draw clean vector PDF with native selectable Vietnamese text!
        s_sans = resolve_font_path("Liberation Sans")
        s_sans_b = resolve_font_path("Liberation Sans", bold=True)
        s_serif_b = resolve_font_path("Liberation Serif", bold=True)
        s_serif_i = resolve_font_path("Liberation Serif", italic=True)
        s_mono_b = resolve_font_path("Liberation Mono", bold=True)

        # Background paper
        page.draw_rect(fitz.Rect(0, 0, 595, 842), fill=(0.988, 0.984, 0.972), color=None)
        page.draw_rect(fitz.Rect(0, 0, 595, 10), fill=(22 / 255, 78 / 255, 99 / 255), color=None)

        page.insert_text((44, 52), "CÔNG TY TNHH GIẢI PHÁP CÔNG NGHỆ MINH ANH", fontname="sb", fontfile=s_sans_b, fontsize=14, color=(22 / 255, 78 / 255, 99 / 255))
        page.insert_text((44, 72), "Địa chỉ: 128 Nguyễn Thị Minh Khai, Quận 3, TP. Hồ Chí Minh", fontname="sr", fontfile=s_sans, fontsize=10, color=(0.28, 0.33, 0.41))
        page.insert_text((44, 88), "Mã số thuế: 0316849201  •  Hotline: 028 3910 8866", fontname="sr", fontfile=s_sans, fontsize=10, color=(0.28, 0.33, 0.41))

        page.draw_rect(fitz.Rect(410, 36, 552, 84), fill=(0.945, 0.96, 0.976), color=(0.8, 0.835, 0.88))
        page.insert_text((424, 52), "MÃ CHỨNG TỪ", fontname="sb", fontfile=s_sans_b, fontsize=8.5, color=(0.39, 0.45, 0.54))
        page.insert_text((424, 72), "HD-2026-0842", fontname="mb", fontfile=s_mono_b, fontsize=14, color=(0.06, 0.09, 0.16))

        page.draw_line((44, 108), (552, 108), color=(0.8, 0.835, 0.88), width=1)

        page.insert_text((135, 146), "BIÊN BẢN BÀN GIAO & NGHIỆM THU", fontname="fb", fontfile=s_serif_b, fontsize=19, color=(0.06, 0.09, 0.16))
        page.insert_text((192, 170), "Ngày 22 tháng 12 năm 2026 — TP. Hồ Chí Minh", fontname="fi", fontfile=s_serif_i, fontsize=11.5, color=(0.28, 0.33, 0.41))

        page.draw_rect(fitz.Rect(44, 192, 552, 282), fill=(0.972, 0.965, 0.941), color=(0.886, 0.866, 0.823))
        page.insert_text((60, 212), "THÔNG TIN KHÁCH HÀNG", fontname="sb", fontfile=s_sans_b, fontsize=9.5, color=(180 / 255, 83 / 255, 9 / 255))
        page.insert_text((60, 232), "Đơn vị nhận: Công ty Cổ phần Thương mại Đại Phát", fontname="sb", fontfile=s_sans_b, fontsize=11.5, color=(0.09, 0.09, 0.11))
        page.insert_text((60, 250), "Người đại diện: Ông Nguyễn Hoàng Nam — Giám đốc vận hành", fontname="sr", fontfile=s_sans, fontsize=10.5, color=(0.15, 0.15, 0.17))
        page.insert_text((60, 268), "Email: hoangnam@daiphat.vn   |   Điện thoại: 0909 456 789", fontname="sr", fontfile=s_sans, fontsize=10.5, color=(0.15, 0.15, 0.17))

        # Table
        ty_pt = 308
        page.draw_rect(fitz.Rect(44, ty_pt, 552, ty_pt + 26), fill=(22 / 255, 78 / 255, 99 / 255), color=None)
        page.insert_text((56, ty_pt + 17), "STT", fontname="sb", fontfile=s_sans_b, fontsize=10, color=(1, 1, 1))
        page.insert_text((98, ty_pt + 17), "Hạng mục bàn giao", fontname="sb", fontfile=s_sans_b, fontsize=10, color=(1, 1, 1))
        page.insert_text((352, ty_pt + 17), "Số lượng", fontname="sb", fontfile=s_sans_b, fontsize=10, color=(1, 1, 1))
        page.insert_text((442, ty_pt + 17), "Thành tiền (VNĐ)", fontname="sb", fontfile=s_sans_b, fontsize=10, color=(1, 1, 1))

        ry_pt = ty_pt + 26
        for idx, (stt, item, qty, price) in enumerate(rows):
            bg = (1, 1, 1) if idx % 2 == 0 else (0.972, 0.98, 0.988)
            page.draw_rect(fitz.Rect(44, ry_pt, 552, ry_pt + 32), fill=bg, color=(0.886, 0.91, 0.94))
            page.insert_text((58, ry_pt + 20), stt, fontname="sb", fontfile=s_sans_b, fontsize=10, color=(0.2, 0.25, 0.33))
            page.insert_text((98, ry_pt + 20), item, fontname="sr", fontfile=s_sans, fontsize=10.5, color=(0.06, 0.09, 0.16))
            page.insert_text((354, ry_pt + 20), qty, fontname="sr", fontfile=s_sans, fontsize=10.5, color=(0.2, 0.25, 0.33))
            page.insert_text((452, ry_pt + 20), price, fontname="mb", fontfile=s_mono_b, fontsize=10.5, color=(0.06, 0.09, 0.16))
            ry_pt += 32

        page.draw_rect(fitz.Rect(326, ry_pt + 16, 552, ry_pt + 56), fill=(0.925, 0.992, 0.96), color=(0.655, 0.953, 0.816))
        page.insert_text((342, ry_pt + 40), "TỔNG CỘNG:", fontname="sb", fontfile=s_sans_b, fontsize=11.5, color=(6 / 255, 95 / 255, 70 / 255))
        page.insert_text((435, ry_pt + 40), "57.000.000 đ", fontname="sb", fontfile=s_sans_b, fontsize=13.5, color=(4 / 255, 120 / 255, 87 / 255))

        ny_pt = ry_pt + 88
        page.insert_text((44, ny_pt), "Ghi chú: Hai bên xác nhận các hạng mục trên đã được bàn giao đầy đủ, đúng tiến độ.", fontname="fi", fontfile=s_serif_i, fontsize=10.5, color=(0.25, 0.25, 0.27))

        sy_pt = ny_pt + 60
        page.insert_text((84, sy_pt), "ĐẠI DIỆN BÊN GIAO", fontname="sb", fontfile=s_sans_b, fontsize=10.5, color=(0.06, 0.09, 0.16))
        page.insert_text((94, sy_pt + 18), "(Ký và ghi rõ họ tên)", fontname="fi", fontfile=s_serif_i, fontsize=9.5, color=(0.39, 0.45, 0.54))
        page.insert_text((88, sy_pt + 78), "Trần Minh Quân", fontname="fb", fontfile=s_serif_b, fontsize=12.5, color=(22 / 255, 78 / 255, 99 / 255))

        page.insert_text((390, sy_pt), "ĐẠI DIỆN BÊN NHẬN", fontname="sb", fontfile=s_sans_b, fontsize=10.5, color=(0.06, 0.09, 0.16))
        page.insert_text((400, sy_pt + 18), "(Ký và ghi rõ họ tên)", fontname="fi", fontfile=s_serif_i, fontsize=9.5, color=(0.39, 0.45, 0.54))
        page.insert_text((384, sy_pt + 78), "Nguyễn Hoàng Nam", fontname="fb", fontfile=s_serif_b, fontsize=12.5, color=(22 / 255, 78 / 255, 99 / 255))

        doc.save(output_path)
        doc.close()
        return output_path

    img.save(output_path, "PNG")
    return output_path
