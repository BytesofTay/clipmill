"""Caption fonts, built-in templates and style helpers."""
from __future__ import annotations

import copy
from functools import lru_cache

from ..config import FONTS

# name used in ASS / CSS -> file in assets/fonts
FONT_FILES = {
    "Montserrat Black": "Montserrat-Black.ttf",
    "Montserrat ExtraBold": "Montserrat-ExtraBold.ttf",
    "Poppins Black": "Poppins-Black.ttf",
    "Poppins ExtraBold": "Poppins-ExtraBold.ttf",
    "Anton": "Anton-Regular.ttf",
    "Bebas Neue": "BebasNeue-Regular.ttf",
    "Archivo Black": "ArchivoBlack-Regular.ttf",
    "Luckiest Guy": "LuckiestGuy-Regular.ttf",
    "Bangers": "Bangers-Regular.ttf",
    "Inter ExtraBold": "Inter-ExtraBold.ttf",
}


@lru_cache(maxsize=None)
def font_metrics(name: str) -> dict:
    """libass sizes text so that winAscent+winDescent == font size.
    css_scale converts an ASS size into a CSS/PIL em size."""
    from fontTools.ttLib import TTFont

    path = FONTS / FONT_FILES.get(name, FONT_FILES["Montserrat Black"])
    f = TTFont(path, lazy=True)
    os2 = f["OS/2"]
    upem = f["head"].unitsPerEm
    height = os2.usWinAscent + os2.usWinDescent
    return {
        "file": path.name,
        "path": str(path),
        "css_scale": upem / height,
        "ascent": os2.usWinAscent / height,
    }


def font_list() -> list[dict]:
    out = []
    for name in FONT_FILES:
        m = font_metrics(name)
        out.append({"name": name, "file": m["file"], "css_scale": round(m["css_scale"], 5),
                    "ascent": round(m["ascent"], 5)})
    return out


BASE_STYLE = {
    "caption": {
        "enabled": True,
        "font": "Montserrat Black",
        "size": 92,
        "uppercase": True,
        "strip_punct": True,
        "color": "#FFFFFF",
        "highlight": "#FFE81F",
        "emphasis": "#4BFF6B",
        "outline": "#000000",
        "outline_width": 7,
        "shadow": 3,
        "box": False,
        "box_color": "#7C3AED",
        "position": "middle",          # top | middle | bottom
        "y_offset": 0,                 # percent of height, + moves down
        "animation": "pop",            # pop | word | karaoke | single | none
        "active_scale": 1.1,
        "words_per_line": 3,
        "max_lines": 1,
    },
    "hook": {
        "enabled": True,
        "duration": 3.0,
        "font": "Montserrat Black",
        "size": 72,
        "uppercase": False,
        "color": "#000000",
        "bg": "#FFFFFF",
        "position": "top",
    },
    "brand": {
        "watermark": "",
        "watermark_position": "bottom",   # top | bottom | top-left | top-right
        "watermark_opacity": 0.55,
        "logo": "",                       # file name inside data/uploads
        "logo_position": "top-right",
        "logo_size": 140,
        "progress_bar": True,
        "progress_color": "#FFE81F",
        "progress_height": 10,
    },
    "framing": {"mode": "auto"},          # auto | fill | fit
}


def _style(**over) -> dict:
    s = copy.deepcopy(BASE_STYLE)
    for section, vals in over.items():
        s[section].update(vals)
    return s


BUILTIN_TEMPLATES = [
    {"id": "punch", "name": "Punch", "data": _style()},
    {"id": "highlighter", "name": "Highlighter", "data": _style(
        caption={"font": "Poppins Black", "size": 84, "box": True, "box_color": "#7C3AED",
                 "highlight": "#FFFFFF", "emphasis": "#FFE81F", "animation": "word",
                 "active_scale": 1.0, "words_per_line": 3, "max_lines": 2, "outline_width": 6,
                 "shadow": 0, "position": "bottom"},
        brand={"progress_color": "#7C3AED"})},
    {"id": "clean", "name": "Clean", "data": _style(
        caption={"font": "Inter ExtraBold", "size": 74, "uppercase": False, "strip_punct": False,
                 "highlight": "#38BDF8", "emphasis": "#38BDF8", "animation": "word",
                 "active_scale": 1.0, "words_per_line": 4, "max_lines": 2, "outline_width": 5,
                 "shadow": 2, "position": "bottom"},
        hook={"font": "Inter ExtraBold", "size": 64},
        brand={"progress_color": "#38BDF8"})},
    {"id": "sweep", "name": "Sweep", "data": _style(
        caption={"font": "Archivo Black", "size": 80, "highlight": "#FF3B5C", "emphasis": "#FF3B5C",
                 "animation": "karaoke", "active_scale": 1.0, "words_per_line": 4, "max_lines": 2,
                 "outline_width": 6, "shadow": 2},
        hook={"font": "Archivo Black", "size": 64, "bg": "#FF3B5C", "color": "#FFFFFF"},
        brand={"progress_color": "#FF3B5C"})},
    {"id": "one-word", "name": "One Word", "data": _style(
        caption={"font": "Luckiest Guy", "size": 132, "animation": "single", "color": "#FFFFFF",
                 "highlight": "#FFFFFF", "emphasis": "#FFE81F", "outline_width": 9, "shadow": 5,
                 "words_per_line": 1, "max_lines": 1, "active_scale": 1.0},
        hook={"font": "Luckiest Guy", "size": 76})},
    {"id": "tall", "name": "Tall", "data": _style(
        caption={"font": "Anton", "size": 112, "highlight": "#00E5FF", "emphasis": "#FFE81F",
                 "animation": "pop", "words_per_line": 2, "max_lines": 2, "outline_width": 7,
                 "shadow": 3, "active_scale": 1.08},
        hook={"font": "Anton", "size": 84},
        brand={"progress_color": "#00E5FF"})},
]


def merge_style(base: dict, override: dict | None) -> dict:
    """Deep-merge a partial style over a full one, keeping unknown keys out."""
    out = copy.deepcopy(base)
    for section, vals in (override or {}).items():
        if section in out and isinstance(vals, dict):
            out[section].update({k: v for k, v in vals.items() if k in BASE_STYLE[section]})
    return out


def normalize_style(style: dict | None) -> dict:
    return merge_style(BASE_STYLE, style or {})


def ensure_builtin_templates() -> None:
    from .. import db
    from ..config import now

    for t in BUILTIN_TEMPLATES:
        row = db.get("templates", t["id"])
        if row is None:
            db.insert("templates", {"id": t["id"], "name": t["name"], "data": t["data"],
                                    "builtin": 1, "updated_at": now()})


def get_template(tid: str | None) -> dict:
    from .. import db

    row = db.get("templates", tid) if tid else None
    if row is None:
        row = db.get("templates", "punch") or {"id": "punch", "data": BASE_STYLE}
    return normalize_style(row["data"])
