import os
import subprocess
from functools import lru_cache
from typing import Dict, List, Optional

# Curated Vietnamese-compatible font families available on Linux
PREFERRED_FAMILIES = [
    ("Liberation Sans", "Liberation Sans (Arial)", "sans"),
    ("Liberation Serif", "Liberation Serif (Times New Roman)", "serif"),
    ("Liberation Mono", "Liberation Mono (Courier)", "mono"),
    ("DejaVu Sans", "DejaVu Sans", "sans"),
    ("DejaVu Serif", "DejaVu Serif", "serif"),
    ("DejaVu Sans Mono", "DejaVu Sans Mono", "mono"),
    ("FreeSans", "FreeSans", "sans"),
    ("FreeSerif", "FreeSerif", "serif"),
    ("FreeMono", "FreeMono", "mono"),
]


def _classify_style(style_str: str) -> str:
    s = style_str.lower()
    is_bold = any(k in s for k in ("bold", "heavy", "black", "demi", "semibold"))
    is_italic = any(k in s for k in ("italic", "oblique", "slanted"))
    if is_bold and is_italic:
        return "bold_italic"
    if is_bold:
        return "bold"
    if is_italic:
        return "italic"
    return "regular"


@lru_cache(maxsize=1)
def discover_fonts() -> Dict[str, Dict[str, str]]:
    """Discover installed TrueType font paths for our curated families (Linux & Windows)."""
    found: Dict[str, Dict[str, str]] = {}

    # Windows native font discovery (when running packaged DocCraft.exe on Windows)
    if os.name == "nt":
        win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        win_map = {
            "Liberation Sans": {
                "regular": "arial.ttf",
                "bold": "arialbd.ttf",
                "italic": "ariali.ttf",
                "bold_italic": "arialbi.ttf",
            },
            "Liberation Serif": {
                "regular": "times.ttf",
                "bold": "timesbd.ttf",
                "italic": "timesi.ttf",
                "bold_italic": "timesbi.ttf",
            },
            "Liberation Mono": {
                "regular": "cour.ttf",
                "bold": "courbd.ttf",
                "italic": "couri.ttf",
                "bold_italic": "courbi.ttf",
            },
            "DejaVu Sans": {
                "regular": "segoeui.ttf",
                "bold": "segoeuib.ttf",
                "italic": "segoeuii.ttf",
                "bold_italic": "segoeuiz.ttf",
            },
            "FreeSans": {
                "regular": "tahoma.ttf",
                "bold": "tahomabd.ttf",
            },
            "Liberation Sans Alt": {
                "regular": "calibri.ttf",
                "bold": "calibrib.ttf",
                "italic": "calibrii.ttf",
                "bold_italic": "calibriz.ttf",
            },
            "DejaVu Sans Alt": {
                "regular": "verdana.ttf",
                "bold": "verdanab.ttf",
                "italic": "verdanai.ttf",
                "bold_italic": "verdanaz.ttf",
            },
        }
        for fam, variants in win_map.items():
            target_fam = "Liberation Sans" if fam == "Liberation Sans Alt" else "DejaVu Sans" if fam == "DejaVu Sans Alt" else fam
            if target_fam in found and found[target_fam]:
                continue
            for var_key, fname in variants.items():
                full = os.path.join(win_fonts, fname)
                if os.path.exists(full):
                    found.setdefault(target_fam, {})[var_key] = full
        if not found and os.path.isdir(win_fonts):
            for entry in os.listdir(win_fonts):
                if entry.lower().endswith(".ttf"):
                    full = os.path.join(win_fonts, entry)
                    if os.path.isfile(full):
                        found.setdefault("Liberation Sans", {})["regular"] = full
                        break
        if found:
            return found

    try:
        out = subprocess.check_output(
            ["fc-list", "--format=%{family}|%{style}|%{file}\n"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return found

    preferred_names = {fam for fam, _, _ in PREFERRED_FAMILIES}
    for line in out.splitlines():
        parts = line.split("|")
        if len(parts) < 3:
            continue
        families_raw, style_raw, filepath = parts[0], parts[1], parts[2].strip()
        if not filepath.lower().endswith((".ttf", ".otf")) or not os.path.exists(filepath):
            continue
        for fam in [f.strip() for f in families_raw.split(",")]:
            if fam in preferred_names:
                variant = _classify_style(style_raw)
                found.setdefault(fam, {})
                # Prefer first match (or Regular over Condensed)
                if variant not in found[fam] or (
                    "condensed" in found[fam][variant].lower()
                    and "condensed" not in filepath.lower()
                ):
                    found[fam][variant] = filepath
    return found


def list_available_fonts() -> List[Dict[str, object]]:
    fonts = discover_fonts()
    result = []
    for fam, label, category in PREFERRED_FAMILIES:
        if fam in fonts and fonts[fam]:
            result.append(
                {
                    "id": fam,
                    "label": label,
                    "category": category,
                    "variants": list(fonts[fam].keys()),
                }
            )
    return result


def resolve_font_path(family: str, bold: bool = False, italic: bool = False) -> Optional[str]:
    fonts = discover_fonts()
    fam_map = fonts.get(family) or fonts.get("Liberation Sans") or fonts.get("DejaVu Sans")
    if not fam_map:
        # Return any available font
        for m in fonts.values():
            if m:
                fam_map = m
                break
    if not fam_map:
        return None

    desired = (
        "bold_italic"
        if (bold and italic)
        else "bold"
        if bold
        else "italic"
        if italic
        else "regular"
    )
    fallback_order = {
        "bold_italic": ["bold_italic", "bold", "italic", "regular"],
        "bold": ["bold", "regular", "bold_italic", "italic"],
        "italic": ["italic", "regular", "bold_italic", "bold"],
        "regular": ["regular", "bold", "italic", "bold_italic"],
    }[desired]

    for key in fallback_order:
        if key in fam_map:
            return fam_map[key]
    return next(iter(fam_map.values()), None)


def map_pdf_font_name(pdf_font_name: str, is_serif: bool = False, is_mono: bool = False) -> str:
    """Map an embedded PDF font name to the closest installed Vietnamese-capable font."""
    name = (pdf_font_name or "").lower()
    if any(k in name for k in ("mono", "courier", "consolas", "menlo", "code")):
        return "Liberation Mono"
    if any(k in name for k in ("times", "serif", "georgia", "garamond", "cambria", "palatino", "charter")):
        return "Liberation Serif"
    if any(k in name for k in ("dejavu",)):
        if "serif" in name:
            return "DejaVu Serif"
        if "mono" in name:
            return "DejaVu Sans Mono"
        return "DejaVu Sans"
    if any(k in name for k in ("arial", "helvetica", "sans", "calibri", "roboto", "inter", "segoe", "tahoma", "verdana")):
        return "Liberation Sans"
    if is_mono:
        return "Liberation Mono"
    if is_serif:
        return "Liberation Serif"
    return "Liberation Sans"
