import io
import json
import os
import re
import shutil
import traceback
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import numpy as np
import pymupdf as fitz  # PyMuPDF
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from pydantic import BaseModel

from .fonts import list_available_fonts, resolve_font_path
from .scanner import (
    RENDER_DPI,
    analyze_custom_region,
    extract_ocr_blocks,
    extract_pdf_native_blocks,
    generate_sample_document,
)
from .style_analyzer import detect_skew_angle, render_edited_page, rotate_image_clean

import sys
import tempfile

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    BASE_DIR = Path(sys._MEIPASS)
    DATA_DIR = Path(tempfile.gettempdir()) / "DocCraft_data"
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    DATA_DIR = BASE_DIR / "data"
STATIC_DIR = BASE_DIR / "frontend"
DATA_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="DocCraft — Quét & Chỉnh Sửa Văn Bản Đúng Mẫu Chữ")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _doc_dir(doc_id: str) -> Path:
    # Basic sanitization to prevent path traversal
    safe_id = "".join(c for c in doc_id if c.isalnum() or c in ("-", "_"))
    if not safe_id:
        raise HTTPException(status_code=400, detail="Invalid document ID")
    return DATA_DIR / safe_id


def _load_meta(doc_id: str) -> Dict[str, Any]:
    meta_path = _doc_dir(doc_id) / "meta.json"
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail="Document not found")
    return json.loads(meta_path.read_text(encoding="utf-8"))


def _save_meta(doc_id: str, meta: Dict[str, Any]) -> None:
    meta_path = _doc_dir(doc_id) / "meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def _build_download_info(original_filename: str, fmt: str, page_idx: int) -> Tuple[str, str, str]:
    """Return (utf8_filename, ascii_filename, rfc5987_content_disposition) safe for HTTP latin-1 headers."""
    raw_stem = Path(Path(original_filename or "document").name).stem
    # Remove control chars and Windows forbidden filename chars
    utf8_stem = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]+', "_", raw_stem).strip(" ._") or "document"

    # Build strict ASCII fallback stem (transliterate Vietnamese đ/Đ first)
    ascii_src = utf8_stem.replace("đ", "d").replace("Đ", "D")
    ascii_norm = unicodedata.normalize("NFKD", ascii_src).encode("ascii", "ignore").decode("ascii")
    ascii_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_norm).strip(" ._") or "document"

    fmt_l = (fmt or "png").lower()
    if fmt_l == "pdf":
        suffix = "_edited.pdf"
    elif fmt_l in ("jpg", "jpeg"):
        suffix = f"_edited_p{page_idx + 1}.jpg"
    else:
        suffix = f"_edited_p{page_idx + 1}.png"

    utf8_filename = f"{utf8_stem}{suffix}"
    ascii_filename = f"{ascii_stem}{suffix}"
    content_disposition = (
        f'attachment; filename="{ascii_filename}"; '
        f"filename*=UTF-8''{quote(utf8_filename, safe='')}"
    )
    return utf8_filename, ascii_filename, content_disposition


def _ingest_file(filepath: Path, original_filename: str, lang: str = "vie+eng", force_ocr: bool = False) -> Dict[str, Any]:
    doc_id = uuid.uuid4().hex[:12]
    d_dir = _doc_dir(doc_id)
    d_dir.mkdir(parents=True, exist_ok=True)

    ext = filepath.suffix.lower()
    pages_meta: List[Dict[str, Any]] = []
    all_blocks: List[Dict[str, Any]] = []

    if ext == ".pdf":
        pdf_doc = fitz.open(str(filepath))
        try:
            page_count = min(len(pdf_doc), 30)  # Cap at 30 pages for responsiveness
            for idx in range(page_count):
                page = pdf_doc[idx]
                pix = page.get_pixmap(dpi=RENDER_DPI, alpha=False)
                page_img_path = d_dir / f"page_{idx}.png"
                pix.save(str(page_img_path))

                with Image.open(page_img_path) as im:
                    img_rgb = np.array(im.convert("RGB"))
                H, W = img_rgb.shape[:2]

                native_blocks = [] if force_ocr else extract_pdf_native_blocks(page, img_rgb, idx)
                if native_blocks:
                    mode_used = "pdf_native"
                    page_blocks = native_blocks
                else:
                    mode_used = "ocr"
                    page_blocks = extract_ocr_blocks(img_rgb, idx, lang=lang)

                pages_meta.append(
                    {
                        "index": idx,
                        "width": W,
                        "height": H,
                        "imageUrl": f"/api/documents/{doc_id}/pages/{idx}",
                        "scanMode": mode_used,
                    }
                )
                all_blocks.extend(page_blocks)
        finally:
            pdf_doc.close()
        doc_type = "pdf"
    else:
        with Image.open(str(filepath)) as im:
            img = ImageOps.exif_transpose(im).convert("RGB")
        # Cap giant camera photos at 2400px max dimension for snappy OCR & editing
        max_dim = 2400
        if max(img.width, img.height) > max_dim:
            img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        page_img_path = d_dir / "page_0.png"
        img.save(str(page_img_path), "PNG")

        img_rgb = np.array(img)
        page_blocks = extract_ocr_blocks(img_rgb, 0, lang=lang)
        pages_meta.append(
            {
                "index": 0,
                "width": img.width,
                "height": img.height,
                "imageUrl": f"/api/documents/{doc_id}/pages/0",
                "scanMode": "ocr",
            }
        )
        all_blocks.extend(page_blocks)
        doc_type = "image"

    meta = {
        "docId": doc_id,
        "filename": original_filename,
        "docType": doc_type,
        "lang": lang,
        "pages": pages_meta,
        "blocks": all_blocks,
    }
    _save_meta(doc_id, meta)
    return meta


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/fonts")
def get_fonts():
    return {"fonts": list_available_fonts()}


@app.get("/api/fonts/file")
def get_font_file(family: str, bold: bool = False, italic: bool = False):
    path = resolve_font_path(family, bold=bold, italic=italic)
    if not path or not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Font file not found")
    return FileResponse(path, media_type="font/ttf")


@app.post("/api/documents/upload")
async def upload_document(
    file: UploadFile = File(...),
    lang: str = Form("vie+eng"),
    force_ocr: bool = Form(False),
):
    filename = Path(file.filename or "document.png").name
    ext = Path(filename).suffix.lower()
    if ext not in {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}:
        raise HTTPException(
            status_code=400,
            detail="Định dạng không được hỗ trợ. Vui lòng chọn ảnh (PNG, JPG, WebP) hoặc PDF.",
        )

    tmp_path = DATA_DIR / f"upload_{uuid.uuid4().hex}{ext}"
    try:
        with tmp_path.open("wb") as f:
            shutil.copyfileobj(file.file, f)
        meta = _ingest_file(tmp_path, filename, lang=lang, force_ocr=force_ocr)
        return JSONResponse(meta)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


@app.api_route("/api/documents/sample", methods=["GET", "POST"])
def create_sample(kind: str = "image", lang: str = "vie+eng"):
    ext = ".pdf" if kind == "pdf" else ".png"
    filename = "Bien_Ban_Nghiem_Thu_Mau.pdf" if kind == "pdf" else "Bien_Ban_Nghiem_Thu_Scan.png"
    tmp_path = DATA_DIR / f"sample_{uuid.uuid4().hex}{ext}"
    try:
        generate_sample_document(str(tmp_path), kind=kind)
        meta = _ingest_file(tmp_path, filename, lang=lang, force_ocr=False)
        return JSONResponse(meta)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


@app.get("/api/documents/{doc_id}/pages/{page_index}")
def get_page_image(doc_id: str, page_index: int):
    img_path = _doc_dir(doc_id) / f"page_{page_index}.png"
    if not img_path.exists():
        raise HTTPException(status_code=404, detail="Page image not found")
    return FileResponse(str(img_path), media_type="image/png")


class RescanRequest(BaseModel):
    page: int = 0
    lang: str = "vie+eng"


@app.post("/api/documents/{doc_id}/rescan")
def rescan_page_ocr(doc_id: str, req: RescanRequest):
    _load_meta(doc_id)
    img_path = _doc_dir(doc_id) / f"page_{req.page}.png"
    if not img_path.exists():
        raise HTTPException(status_code=404, detail="Page not found")

    with Image.open(img_path) as im:
        img_rgb = np.array(im.convert("RGB"))
    new_blocks = extract_ocr_blocks(img_rgb, req.page, lang=req.lang)
    return {"page": req.page, "blocks": new_blocks}


class RotateRequest(BaseModel):
    page: int = 0
    angle: float = 0.0   # degrees clockwise; ignored when auto=True
    auto: bool = False   # auto-detect skew angle and straighten
    lang: str = "vie+eng"


@app.post("/api/documents/{doc_id}/rotate")
def rotate_page(doc_id: str, req: RotateRequest):
    """Auto-deskew or manually rotate a page image, save it, and re-run OCR."""
    meta = _load_meta(doc_id)
    img_path = _doc_dir(doc_id) / f"page_{req.page}.png"
    if not img_path.exists():
        raise HTTPException(status_code=404, detail="Page not found")

    with Image.open(img_path) as im:
        img_rgb = np.array(im.convert("RGB"))
    if req.auto:
        skew = detect_skew_angle(img_rgb)
        # Rotate opposite to detected skew to straighten
        applied_angle = -skew
    else:
        applied_angle = float(req.angle)

    if abs(applied_angle) >= 0.05:
        rotated_rgb = rotate_image_clean(img_rgb, applied_angle)
        Image.fromarray(rotated_rgb).save(str(img_path), "PNG")
    else:
        rotated_rgb = img_rgb

    H, W = rotated_rgb.shape[:2]
    for p in meta["pages"]:
        if p["index"] == req.page:
            p["width"] = W
            p["height"] = H
            p["scanMode"] = "ocr"

    new_blocks = extract_ocr_blocks(rotated_rgb, req.page, lang=req.lang)
    meta["blocks"] = [b for b in meta["blocks"] if b.get("page") != req.page] + new_blocks
    _save_meta(doc_id, meta)

    return {
        "page": req.page,
        "appliedAngle": round(applied_angle, 2),
        "width": W,
        "height": H,
        "blocks": new_blocks,
    }


class RegionRequest(BaseModel):
    page: int = 0
    x: float
    y: float
    w: float
    h: float
    lang: str = "vie+eng"


@app.post("/api/documents/{doc_id}/analyze-region")
def analyze_region(doc_id: str, req: RegionRequest):
    _load_meta(doc_id)
    img_path = _doc_dir(doc_id) / f"page_{req.page}.png"
    if not img_path.exists():
        raise HTTPException(status_code=404, detail="Page not found")

    with Image.open(img_path) as im:
        img_rgb = np.array(im.convert("RGB"))
    block = analyze_custom_region(
        img_rgb, req.page, int(req.x), int(req.y), int(req.w), int(req.h), lang=req.lang
    )
    return {"block": block}


class ExportRequest(BaseModel):
    format: str = "png"  # png, jpg, pdf
    page: Optional[int] = None
    blocks: List[Dict[str, Any]] = []


def _render_export_bytes(
    doc_id: str, req: ExportRequest
) -> Tuple[bytes, str, str, str, str, str]:
    """Render edited document to PNG/JPG/PDF bytes with RFC 5987 download headers."""
    meta = _load_meta(doc_id)
    fmt = (req.format or "png").lower()
    if fmt not in ("png", "jpg", "jpeg", "pdf"):
        raise HTTPException(status_code=400, detail="Định dạng xuất không được hỗ trợ.")

    page_idx = req.page if req.page is not None else 0
    utf8_filename, ascii_filename, content_disposition = _build_download_info(
        meta.get("filename", "document"), fmt, page_idx
    )

    try:
        if fmt in ("png", "jpg", "jpeg"):
            img_path = _doc_dir(doc_id) / f"page_{page_idx}.png"
            if not img_path.exists():
                raise HTTPException(status_code=404, detail="Không tìm thấy trang tài liệu để xuất.")

            page_blocks = [b for b in req.blocks if int(b.get("page") or 0) == page_idx]
            rendered = render_edited_page(str(img_path), page_blocks)
            buf = io.BytesIO()
            if fmt == "png":
                rendered.save(buf, format="PNG")
                media = "image/png"
                out_ext = "png"
            else:
                rendered.save(buf, format="JPEG", quality=95)
                media = "image/jpeg"
                out_ext = "jpg"
            return (
                buf.getvalue(),
                media,
                out_ext,
                utf8_filename,
                ascii_filename,
                content_disposition,
            )

        # PDF export
        pages = meta.get("pages") or []
        if not pages:
            raise HTTPException(status_code=400, detail="Tài liệu không có trang nào để xuất PDF.")

        out_pdf = fitz.open()
        try:
            for p in pages:
                idx = int(p.get("index") or 0)
                img_path = _doc_dir(doc_id) / f"page_{idx}.png"
                if not img_path.exists():
                    raise HTTPException(
                        status_code=404,
                        detail=f"Không tìm thấy dữ liệu trang {idx + 1} để xuất PDF.",
                    )
                page_blocks = [b for b in req.blocks if int(b.get("page") or 0) == idx]
                rendered = render_edited_page(str(img_path), page_blocks)

                buf = io.BytesIO()
                rendered.save(buf, format="PNG")
                img_bytes = buf.getvalue()

                w_pt = max(1.0, rendered.width * 72.0 / RENDER_DPI)
                h_pt = max(1.0, rendered.height * 72.0 / RENDER_DPI)
                pdf_page = out_pdf.new_page(width=w_pt, height=h_pt)
                pdf_page.insert_image(fitz.Rect(0, 0, w_pt, h_pt), stream=img_bytes)

            pdf_bytes = out_pdf.tobytes(deflate=True)
        finally:
            out_pdf.close()

        return (
            pdf_bytes,
            "application/pdf",
            "pdf",
            utf8_filename,
            ascii_filename,
            content_disposition,
        )
    except HTTPException:
        raise
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Lỗi xuất file: {type(exc).__name__}: {exc}",
        )


@app.post("/api/documents/{doc_id}/preview")
def preview_page(doc_id: str, req: ExportRequest):
    """Render a single page with exact server-side inpainting + font matching for crisp preview."""
    _load_meta(doc_id)
    page_idx = req.page if req.page is not None else 0
    img_path = _doc_dir(doc_id) / f"page_{page_idx}.png"
    if not img_path.exists():
        raise HTTPException(status_code=404, detail="Page not found")

    try:
        page_blocks = [b for b in req.blocks if int(b.get("page") or 0) == page_idx]
        rendered = render_edited_page(str(img_path), page_blocks)
        buf = io.BytesIO()
        rendered.save(buf, format="PNG")
        return Response(
            content=buf.getvalue(),
            media_type="image/png",
            headers={"Cache-Control": "no-store"},
        )
    except HTTPException:
        raise
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Lỗi kết xuất xem trước: {type(exc).__name__}: {exc}",
        )


@app.post("/api/documents/{doc_id}/export")
def export_document(doc_id: str, req: ExportRequest):
    payload, media_type, _out_ext, _utf8_name, _ascii_name, content_disposition = (
        _render_export_bytes(doc_id, req)
    )
    return Response(
        content=payload,
        media_type=media_type,
        headers={
            "Content-Disposition": content_disposition,
            "Cache-Control": "no-store",
        },
    )


@app.post("/api/documents/{doc_id}/prepare-export")
def prepare_export(doc_id: str, req: ExportRequest):
    """Render export to disk and return a direct GET download URL for reliable browser saving."""
    payload, media_type, out_ext, utf8_filename, _ascii_name, content_disposition = (
        _render_export_bytes(doc_id, req)
    )
    exports_dir = _doc_dir(doc_id) / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)

    token = uuid.uuid4().hex
    file_path = exports_dir / f"{token}.{out_ext}"
    meta_path = exports_dir / f"{token}.json"
    file_path.write_bytes(payload)
    meta_path.write_text(
        json.dumps(
            {
                "mediaType": media_type,
                "contentDisposition": content_disposition,
                "filename": utf8_filename,
                "ext": out_ext,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return {
        "downloadUrl": f"/api/documents/{doc_id}/downloads/{token}",
        "filename": utf8_filename,
        "sizeBytes": len(payload),
    }


@app.get("/api/documents/{doc_id}/downloads/{token}")
def download_export(doc_id: str, token: str):
    safe_token = "".join(c for c in token if c.isalnum())
    if not safe_token or safe_token != token:
        raise HTTPException(status_code=400, detail="Mã tải file không hợp lệ.")
    exports_dir = _doc_dir(doc_id) / "exports"
    meta_path = exports_dir / f"{safe_token}.json"
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail="File xuất không tồn tại hoặc đã hết hạn.")

    info = json.loads(meta_path.read_text(encoding="utf-8"))
    ext = "".join(c for c in str(info.get("ext", "")) if c.isalnum())
    file_path = exports_dir / f"{safe_token}.{ext}"
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy dữ liệu file đã xuất.")

    return Response(
        content=file_path.read_bytes(),
        media_type=info.get("mediaType", "application/octet-stream"),
        headers={
            "Content-Disposition": info["contentDisposition"],
            "Cache-Control": "no-store",
        },
    )


# Serve static frontend
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_index():
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend not built yet")
    return FileResponse(str(index_path))
