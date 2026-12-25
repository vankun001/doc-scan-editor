from typing import Any, Dict, List, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .fonts import resolve_font_path


def rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    r, g, b = [max(0, min(255, int(round(c)))) for c in rgb]
    return f"#{r:02x}{g:02x}{b:02x}"


def hex_to_rgb(hex_str: str) -> Tuple[int, int, int]:
    h = (hex_str or "#111111").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except Exception:
        return (17, 17, 17)


def _safe_float(d: Dict[str, Any], key: str, default: float) -> float:
    val = d.get(key, default)
    if val is None or val == "":
        return float(default)
    try:
        return float(val)
    except (TypeError, ValueError):
        return float(default)


def _safe_int(d: Dict[str, Any], key: str, default: int) -> int:
    return int(round(_safe_float(d, key, float(default))))


def sample_background_rgb(img_rgb: np.ndarray, x: int, y: int, w: int, h: int) -> Tuple[int, int, int]:
    """Sample a 3px border ring around a bounding box to estimate the local paper/background color."""
    H, W = img_rgb.shape[:2]
    pad = 4
    x0 = max(0, x - pad)
    y0 = max(0, y - pad)
    x1 = min(W, x + w + pad)
    y1 = min(H, y + h + pad)

    patch = img_rgb[y0:y1, x0:x1]
    if patch.size == 0:
        return (255, 255, 255)

    # Collect border pixels
    ring_pixels = []
    if y0 < y:
        ring_pixels.append(img_rgb[y0:y, x0:x1].reshape(-1, 3))
    if y + h < y1:
        ring_pixels.append(img_rgb[y + h : y1, x0:x1].reshape(-1, 3))
    if x0 < x:
        ring_pixels.append(img_rgb[y0:y1, x0:x].reshape(-1, 3))
    if x + w < x1:
        ring_pixels.append(img_rgb[y0:y1, x + w : x1].reshape(-1, 3))

    if ring_pixels:
        border = np.concatenate(ring_pixels, axis=0)
    else:
        border = patch.reshape(-1, 3)

    if border.shape[0] == 0:
        return (255, 255, 255)

    med = np.median(border, axis=0)
    return (int(med[0]), int(med[1]), int(med[2]))


def analyze_text_style(img_rgb: np.ndarray, bbox: Tuple[int, int, int, int]) -> Dict[str, Any]:
    """
    Analyze an image crop around detected text to extract:
    - bgColor (sampled border median)
    - color (foreground ink color)
    - fontSize (estimated pixel size)
    - bold (boolean)
    - italic (boolean)
    - fontFamily (Liberation Sans / Liberation Serif / Liberation Mono)
    """
    H, W = img_rgb.shape[:2]
    x, y, w, h = [int(round(v)) for v in bbox]
    x = max(0, min(W - 1, x))
    y = max(0, min(H - 1, y))
    w = max(2, min(W - x, w))
    h = max(2, min(H - y, h))

    bg_rgb = sample_background_rgb(img_rgb, x, y, w, h)
    bg_arr = np.array(bg_rgb, dtype=np.float32)

    crop = img_rgb[y : y + h, x : x + w].astype(np.float32)
    dist = np.linalg.norm(crop - bg_arr[None, None, :], axis=2)

    # Adaptive foreground threshold via Otsu on distance map
    max_d = float(dist.max()) if dist.size else 0.0
    if max_d < 15.0:
        # Very low contrast region — return safe defaults
        return {
            "color": "#18181b",
            "bgColor": rgb_to_hex(bg_rgb),
            "fontSize": max(10, int(round(h * 0.85))),
            "bold": False,
            "italic": False,
            "fontFamily": "Liberation Sans",
        }

    dist_u8 = np.clip((dist / max(max_d, 1.0)) * 255.0, 0, 255).astype(np.uint8)
    otsu_val, mask = cv2.threshold(dist_u8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    fg_mask = mask > 0

    fg_pixels = crop[fg_mask]
    if fg_pixels.shape[0] < 4:
        fg_rgb = (24, 24, 27)
    else:
        # Use top 40% strongest-contrast foreground pixels to avoid anti-aliasing bleed
        fg_dists = dist[fg_mask]
        thresh = np.percentile(fg_dists, 60)
        core_pixels = fg_pixels[fg_dists >= thresh]
        if core_pixels.shape[0] == 0:
            core_pixels = fg_pixels
        med_fg = np.median(core_pixels, axis=0)
        fg_rgb = (int(med_fg[0]), int(med_fg[1]), int(med_fg[2]))

    # Tight vertical ink span for accurate font size
    row_sums = fg_mask.sum(axis=1)
    active_rows = np.where(row_sums > 0)[0]
    if active_rows.size >= 2:
        ink_h = int(active_rows[-1] - active_rows[0] + 1)
    else:
        ink_h = h

    # Heuristic: Vietnamese text often has diacritics/ascenders/descenders
    # Standard Pillow font size ~ ink_h * 0.92..1.05 depending on accents
    est_font_size = max(9, min(180, int(round(max(ink_h * 0.92, h * 0.78)))))

    # Bold detection: measure stroke thickness using distance transform on foreground mask
    mask_u8 = (fg_mask.astype(np.uint8)) * 255
    dist_transform = cv2.distanceTransform(mask_u8, cv2.DIST_L2, 3)
    nonzero_dt = dist_transform[dist_transform > 0]
    if nonzero_dt.size > 0:
        # Stroke half-width relative to font size
        p80_half_stroke = float(np.percentile(nonzero_dt, 80))
        stroke_ratio = (p80_half_stroke * 2.0) / max(est_font_size, 10.0)
        is_bold = stroke_ratio > 0.135
    else:
        is_bold = False

    # Italic detection: compare horizontal centroid of upper vs lower half of ink per connected component
    is_italic = False
    if ink_h >= 12:
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mask_u8, connectivity=8)
        slants = []
        for idx in range(1, num_labels):
            cw = stats[idx, cv2.CC_STAT_WIDTH]
            ch = stats[idx, cv2.CC_STAT_HEIGHT]
            if ch >= max(8, ink_h * 0.45) and cw <= ch * 1.4:
                cy = stats[idx, cv2.CC_STAT_TOP]
                cx = stats[idx, cv2.CC_STAT_LEFT]
                comp = labels[cy : cy + ch, cx : cx + cw] == idx
                top_xs = np.where(comp[: ch // 2, :])[1]
                bot_xs = np.where(comp[ch // 2 :, :])[1]
                if top_xs.size > 2 and bot_xs.size > 2:
                    slant = (float(top_xs.mean()) - float(bot_xs.mean())) / max(ch * 0.5, 1.0)
                    slants.append(slant)
        if len(slants) >= 3:
            med_slant = float(np.median(slants))
            is_italic = med_slant > 0.14

    # Serif vs Sans heuristic: check stroke width variation (serif fonts have higher contrast between thin & thick strokes)
    font_family = "Liberation Sans"
    if nonzero_dt.size > 20 and est_font_size >= 16:
        p90 = float(np.percentile(nonzero_dt, 90))
        p30 = float(np.percentile(nonzero_dt, 30))
        if p30 > 0 and (p90 / p30) > 2.35:
            font_family = "Liberation Serif"

    return {
        "color": rgb_to_hex(fg_rgb),
        "bgColor": rgb_to_hex(bg_rgb),
        "fontSize": est_font_size,
        "bold": bool(is_bold),
        "italic": bool(is_italic),
        "fontFamily": font_family,
    }


def detect_skew_angle(img_rgb: np.ndarray) -> float:
    """Estimate document skew angle in degrees (range roughly -25..+25) using text line orientation."""
    gray = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY)
    # Enhance text strokes via adaptive threshold / Otsu inverted
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    _, thresh = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    # Connect characters horizontally into text-line blobs
    h_img, w_img = gray.shape
    kx = max(15, int(w_img * 0.025))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kx, 3))
    dilated = cv2.dilate(thresh, kernel, iterations=1)

    contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    angles: List[float] = []
    weights: List[float] = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 250:
            continue
        rect = cv2.minAreaRect(cnt)
        (cx, cy), (rw, rh), angle = rect
        if rw < 20 and rh < 20:
            continue
        # Normalize angle to [-45, 45] representing horizontal text-line tilt
        if rw < rh:
            angle = angle + 90.0
        if angle > 45.0:
            angle -= 90.0
        elif angle < -45.0:
            angle += 90.0
        if -30.0 <= angle <= 30.0:
            angles.append(angle)
            weights.append(float(max(rw, rh)))

    if not angles:
        return 0.0

    # Weighted median angle
    order = np.argsort(angles)
    sorted_angles = np.array(angles)[order]
    sorted_weights = np.array(weights)[order]
    cum_w = np.cumsum(sorted_weights)
    median_idx = int(np.searchsorted(cum_w, cum_w[-1] * 0.5))
    detected = float(sorted_angles[min(median_idx, len(sorted_angles) - 1)])
    # Ignore negligible noise < 0.3 deg
    return 0.0 if abs(detected) < 0.3 else round(detected, 2)


def rotate_image_clean(img_rgb: np.ndarray, angle_deg: float) -> np.ndarray:
    """
    Rotate an image counter-clockwise by angle_deg (or clockwise if negative).
    Positive angle_deg corrects a clockwise-tilted scan when using cv2.getRotationMatrix2D.
    Uses border replication so paper edges stay clean without black triangles.
    """
    if abs(angle_deg) < 0.05:
        return img_rgb.copy()

    # Exact 90-degree multiples without interpolation loss
    norm = angle_deg % 360
    if abs(norm - 90) < 0.05:
        return cv2.rotate(img_rgb, cv2.ROTATE_90_CLOCKWISE)
    if abs(norm - 180) < 0.05:
        return cv2.rotate(img_rgb, cv2.ROTATE_180)
    if abs(norm - 270) < 0.05:
        return cv2.rotate(img_rgb, cv2.ROTATE_90_COUNTERCLOCKWISE)

    H, W = img_rgb.shape[:2]
    center = (W / 2.0, H / 2.0)
    # Note: In OpenCV positive angle rotates counter-clockwise; negate so positive UI angle = clockwise
    M = cv2.getRotationMatrix2D(center, -angle_deg, 1.0)
    cos_v = abs(M[0, 0])
    sin_v = abs(M[0, 1])
    new_w = int(round(H * sin_v + W * cos_v))
    new_h = int(round(H * cos_v + W * sin_v))
    M[0, 2] += (new_w / 2.0) - center[0]
    M[1, 2] += (new_h / 2.0) - center[1]

    rotated = cv2.warpAffine(
        img_rgb,
        M,
        (new_w, new_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return rotated


def _inpaint_region(
    img_rgb: np.ndarray,
    x: int,
    y: int,
    w: int,
    h: int,
    bg_rgb: Tuple[int, int, int],
    rotation: float = 0.0,
) -> None:
    """Erase original text inside (x, y, w, h) (optionally rotated) using OpenCV Telea inpainting."""
    H, W = img_rgb.shape[:2]
    # Expand ROI if rotated so rotated corners are covered
    extra_pad = int(round(max(w, h) * abs(np.sin(np.deg2rad(rotation))) * 0.6)) if abs(rotation) > 0.2 else 0
    pad = 4 + extra_pad
    x0 = max(0, x - pad)
    y0 = max(0, y - pad)
    x1 = min(W, x + w + pad)
    y1 = min(H, y + h + pad)
    if x1 <= x0 or y1 <= y0:
        return

    roi = img_rgb[y0:y1, x0:x1]
    bg_arr = np.array(bg_rgb, dtype=np.float32)
    dist = np.linalg.norm(roi.astype(np.float32) - bg_arr[None, None, :], axis=2)

    # Build polygon mask for the (possibly rotated) box inside ROI
    poly_mask = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
    cx = (x - x0) + w / 2.0
    cy = (y - y0) + h / 2.0
    if abs(rotation) > 0.2:
        box_pts = cv2.boxPoints(((cx, cy), (float(w + 4), float(h + 4)), float(rotation)))
        cv2.fillConvexPoly(poly_mask, np.int32(box_pts), 255)
    else:
        ix0, iy0 = max(0, x - x0), max(0, y - y0)
        ix1, iy1 = min(x1 - x0, ix0 + w), min(y1 - y0, iy0 + h)
        poly_mask[iy0:iy1, ix0:ix1] = 255

    inside_vals = dist[poly_mask > 0]
    if inside_vals.size == 0:
        return

    max_d = float(inside_vals.max())
    if max_d < 12.0:
        return

    thresh = max(16.0, max_d * 0.18)
    fg_mask = ((dist > thresh) & (poly_mask > 0)).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    fg_mask = cv2.dilate(fg_mask, kernel, iterations=1)

    roi_bgr = cv2.cvtColor(roi, cv2.COLOR_RGB2BGR)
    inpainted_bgr = cv2.inpaint(roi_bgr, fg_mask, inpaintRadius=4, flags=cv2.INPAINT_TELEA)
    img_rgb[y0:y1, x0:x1] = cv2.cvtColor(inpainted_bgr, cv2.COLOR_BGR2RGB)


def _draw_text_with_spacing(
    draw: ImageDraw.ImageDraw,
    pos: Tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: Tuple[int, int, int, int],
    letter_spacing: float = 0.0,
    underline: bool = False,
) -> float:
    x, y = pos
    if abs(letter_spacing) < 0.05:
        draw.text((x, y), text, font=font, fill=fill)
        bbox = draw.textbbox((x, y), text, font=font)
        width = bbox[2] - bbox[0]
    else:
        cursor = x
        for ch in text:
            draw.text((cursor, y), ch, font=font, fill=fill)
            adv = draw.textlength(ch, font=font)
            cursor += adv + letter_spacing
        width = max(0.0, cursor - x - letter_spacing)

    if underline and width > 0:
        if hasattr(font, "getmetrics"):
            ascent, descent = font.getmetrics()
        else:
            ascent, descent = getattr(font, "size", 16), 2
        fsize = getattr(font, "size", 16)
        uy = y + ascent + max(1, int(round(descent * 0.25)))
        thickness = max(1, int(round(fsize / 14.0)))
        draw.line([(x, uy), (x + width, uy)], fill=fill, width=thickness)

    return width


def render_edited_page(base_image_path: str, blocks: List[Dict[str, Any]]) -> Image.Image:
    """Apply all edited/added text blocks (including rotated blocks) onto the base page image."""
    with Image.open(base_image_path) as im:
        base_img = im.convert("RGB")
    img_np = np.array(base_img)

    # Pass 1: Erase backgrounds for all edited/deleted blocks
    for blk in blocks:
        if not blk.get("modified") and not blk.get("deleted") and not blk.get("isCustom"):
            continue
        if blk.get("isCustom") and not blk.get("eraseOriginal"):
            continue

        x = _safe_int(blk, "x", 0)
        y = _safe_int(blk, "y", 0)
        w = max(1, _safe_int(blk, "w", 10))
        h = max(1, _safe_int(blk, "h", 10))
        rotation = _safe_float(blk, "rotation", 0.0)
        bg_mode = blk.get("bgMode") or "inpaint"
        bg_rgb = hex_to_rgb(blk.get("bgColor") or "#ffffff")

        if bg_mode == "inpaint":
            _inpaint_region(img_np, x, y, w, h, bg_rgb, rotation=rotation)
        elif bg_mode == "solid":
            if abs(rotation) > 0.2:
                cx, cy = x + w / 2.0, y + h / 2.0
                box_pts = cv2.boxPoints(((cx, cy), (float(w + 4), float(h + 4)), float(rotation)))
                cv2.fillConvexPoly(img_np, np.int32(box_pts), bg_rgb)
            else:
                H, W = img_np.shape[:2]
                pad = 2
                x0, y0 = max(0, x - pad), max(0, y - pad)
                x1, y1 = min(W, x + w + pad), min(H, y + h + pad)
                img_np[y0:y1, x0:x1] = bg_rgb

    composed = Image.fromarray(img_np).convert("RGBA")
    overlay = Image.new("RGBA", composed.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Pass 2: Draw new text with exact matched fonts (supports rotation)
    for blk in blocks:
        if blk.get("deleted"):
            continue
        if not blk.get("modified") and not blk.get("isCustom"):
            continue

        text = blk.get("text") or ""
        if not text:
            continue

        x = _safe_float(blk, "x", 0.0) + _safe_float(blk, "offsetX", 0.0)
        y = _safe_float(blk, "y", 0.0) + _safe_float(blk, "offsetY", 0.0)
        w = max(1.0, _safe_float(blk, "w", 100.0))
        h = max(1.0, _safe_float(blk, "h", 20.0))
        rotation = _safe_float(blk, "rotation", 0.0)

        font_family = blk.get("fontFamily") or "Liberation Sans"
        font_size = max(6, int(round(_safe_float(blk, "fontSize", 16.0))))
        bold = bool(blk.get("bold", False))
        italic = bool(blk.get("italic", False))
        underline = bool(blk.get("underline", False))
        align = blk.get("align") or "left"
        letter_spacing = _safe_float(blk, "letterSpacing", 0.0)
        line_height = max(0.5, _safe_float(blk, "lineHeight", 1.2))
        opacity = max(0.0, min(1.0, _safe_float(blk, "opacity", 1.0)))
        r, g, b = hex_to_rgb(blk.get("color") or "#111111")
        fill = (r, g, b, int(round(opacity * 255)))

        font_path = resolve_font_path(font_family, bold=bold, italic=italic)
        try:
            if font_path:
                font = ImageFont.truetype(font_path, font_size)
            else:
                font = ImageFont.load_default(size=font_size)
        except Exception:
            try:
                font = ImageFont.load_default(size=font_size)
            except Exception:
                font = ImageFont.load_default()

        lines = text.split("\n")

        if abs(rotation) < 0.1:
            cur_y = y
            for line in lines:
                if not line:
                    cur_y += font_size * line_height
                    continue
                if abs(letter_spacing) < 0.05:
                    line_w = draw.textlength(line, font=font)
                else:
                    line_w = sum(draw.textlength(ch, font=font) + letter_spacing for ch in line) - letter_spacing

                if align == "center":
                    draw_x = x + (w - line_w) / 2.0
                elif align == "right":
                    draw_x = x + (w - line_w)
                else:
                    draw_x = x

                _draw_text_with_spacing(
                    draw,
                    (draw_x, cur_y),
                    line,
                    font=font,
                    fill=fill,
                    letter_spacing=letter_spacing,
                    underline=underline,
                )
                cur_y += font_size * line_height
        else:
            # Render text onto a padded local RGBA canvas, rotate around block center, and paste
            max_line_w = max(
                [
                    (
                        draw.textlength(ln, font=font)
                        if abs(letter_spacing) < 0.05
                        else sum(draw.textlength(ch, font=font) + letter_spacing for ch in ln) - letter_spacing
                    )
                    for ln in lines
                    if ln
                ]
                or [w]
            )
            local_w = int(round(max(w, max_line_w))) + 40
            local_h = int(round(max(h, len(lines) * font_size * line_height + font_size))) + 40
            txt_layer = Image.new("RGBA", (local_w, local_h), (0, 0, 0, 0))
            t_draw = ImageDraw.Draw(txt_layer)

            pad_x, pad_y = 20.0, 20.0
            cur_y = pad_y
            for line in lines:
                if not line:
                    cur_y += font_size * line_height
                    continue
                if abs(letter_spacing) < 0.05:
                    line_w = t_draw.textlength(line, font=font)
                else:
                    line_w = sum(t_draw.textlength(ch, font=font) + letter_spacing for ch in line) - letter_spacing

                if align == "center":
                    draw_x = pad_x + (w - line_w) / 2.0
                elif align == "right":
                    draw_x = pad_x + (w - line_w)
                else:
                    draw_x = pad_x

                _draw_text_with_spacing(
                    t_draw,
                    (draw_x, cur_y),
                    line,
                    font=font,
                    fill=fill,
                    letter_spacing=letter_spacing,
                    underline=underline,
                )
                cur_y += font_size * line_height

            # PIL rotate is counter-clockwise; negate so positive rotation matches CSS/Canvas clockwise degrees
            rot_layer = txt_layer.rotate(-rotation, resample=Image.Resampling.BICUBIC, expand=True)
            orig_cx_in_page = x + (local_w / 2.0) - pad_x
            orig_cy_in_page = y + (local_h / 2.0) - pad_y
            paste_x = int(round(orig_cx_in_page - rot_layer.width / 2.0))
            paste_y = int(round(orig_cy_in_page - rot_layer.height / 2.0))

            src_x = max(0, -paste_x)
            src_y = max(0, -paste_y)
            dst_x = max(0, paste_x)
            dst_y = max(0, paste_y)
            if (
                dst_x < overlay.width
                and dst_y < overlay.height
                and src_x < rot_layer.width
                and src_y < rot_layer.height
            ):
                overlay.alpha_composite(rot_layer, dest=(dst_x, dst_y), source=(src_x, src_y))

    result = Image.alpha_composite(composed, overlay).convert("RGB")
    return result
