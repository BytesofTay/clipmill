"""Animated captions as an ASS subtitle file (burned in by ffmpeg/libass).

The chunking rules here are mirrored in web/app.js (captionModel) so the editor preview matches the render.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache

from .styles import font_metrics

W, H = 1080, 1920
SAFE_W = W - 2 * 70
POS_Y = {"top": 0.22, "middle": 0.56, "bottom": 0.72}
HOOK_Y = {"top": 0.155, "middle": 0.40, "bottom": 0.80}


# ---------------------------------------------------------------- helpers

def ass_color(hex_color: str, alpha: float = 0.0) -> str:
    h = (hex_color or "#FFFFFF").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = h[0:2], h[2:4], h[4:6]
    a = max(0, min(255, int(round(alpha * 255))))
    return f"&H{a:02X}{b}{g}{r}".upper()


def _c(hex_color: str) -> str:  # inline colour override form
    h = ass_color(hex_color)[4:]
    return f"&H{h}&"


def ass_time(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def esc(t: str) -> str:
    return t.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def disp(word: str, cap: dict) -> str:
    t = word
    if cap.get("strip_punct"):
        t = re.sub(r"[.,;:]+$", "", t)
        t = re.sub(r"^[,;:]+", "", t)
    if cap.get("uppercase"):
        t = t.upper()
    return t or word


@lru_cache(maxsize=64)
def _pil_font(name: str, em: int):
    from PIL import ImageFont

    return ImageFont.truetype(font_metrics(name)["path"], em)


def text_width(text: str, font: str, size: float) -> float:
    em = max(4, int(round(size * font_metrics(font)["css_scale"])))
    try:
        return float(_pil_font(font, em).getlength(text))
    except Exception:
        return len(text) * em * 0.6


# ---------------------------------------------------------------- chunking (mirrored in app.js)

def chunk_words(words: list[dict], cap: dict, start: float, end: float) -> list[list[dict]]:
    vis = [w for w in words if not w.get("hide") and w["e"] > start and w["s"] < end and w["w"].strip()]
    single = cap.get("animation") == "single"
    maxw = 1 if single else max(1, int(cap.get("words_per_line", 3))) * max(1, int(cap.get("max_lines", 1)))
    chunks: list[list[dict]] = []
    cur: list[dict] = []
    for w in vis:
        if cur:
            prev = cur[-1]
            if (len(cur) >= maxw or w["s"] - prev["e"] > 0.6 or prev["w"].endswith((".", "?", "!"))
                    or (prev["w"].endswith(",") and len(cur) >= 2) or w["e"] - cur[0]["s"] > 3.2):
                chunks.append(cur)
                cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def chunk_times(chunks: list[list[dict]], start: float, end: float) -> list[tuple[float, float]]:
    out = []
    for k, ch in enumerate(chunks):
        cs = max(ch[0]["s"], start)
        ce = ch[-1]["e"] + 0.25
        if k + 1 < len(chunks):
            nxt = chunks[k + 1][0]["s"]
            ce = nxt if nxt - ch[-1]["e"] < 0.5 else min(ce, nxt)
        ce = min(ce, end)
        out.append((cs, max(ce, cs + 0.05)))
    return out


def split_lines(chunk: list[dict], cap: dict) -> list[list[dict]]:
    n = len(chunk)
    wpl = max(1, int(cap.get("words_per_line", 3)))
    nlines = max(1, min(int(cap.get("max_lines", 1)), math.ceil(n / wpl)))
    per = math.ceil(n / nlines)
    return [chunk[i:i + per] for i in range(0, n, per)]


# ---------------------------------------------------------------- ASS

def _fit_scale(lines: list[list[dict]], cap: dict) -> float:
    widest = 0.0
    for line in lines:
        txt = " ".join(disp(w["w"], cap) for w in line)
        widest = max(widest, text_width(txt, cap["font"], cap["size"]) * cap.get("active_scale", 1.0)
                     + 2 * cap.get("outline_width", 0))
    return min(1.0, SAFE_W / widest) if widest > 0 else 1.0


def _greedy(words: list[str], font: str, size: float, max_w: float) -> list[str]:
    lines, cur = [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if cur and text_width(trial, font, size) > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def _wrap(text: str, font: str, size: float, max_w: float) -> list[str]:
    """Wrap to the fewest lines, then balance their widths (no lonely last word)."""
    words = text.split()
    lines = _greedy(words, font, size, max_w)
    if len(lines) < 2:
        return lines
    lo, hi = text_width(text, font, size) / len(lines), max_w
    best = lines
    for _ in range(12):
        mid = (lo + hi) / 2
        trial = _greedy(words, font, size, mid)
        if len(trial) <= len(lines):
            best, hi = trial, mid
        else:
            lo = mid
    return best


def build_ass(words: list[dict], start: float, end: float, style: dict, hook: str = "") -> str:
    cap, hk, br = style["caption"], style["hook"], style["brand"]
    dur = max(0.1, end - start)
    shadow_col = "&H80000000"
    styles = [
        f"Style: Cap,{cap['font']},{cap['size']},{ass_color(cap['color'])},{ass_color(cap['color'])},"
        f"{ass_color(cap['outline'])},{shadow_col},0,0,0,0,100,100,0,0,1,{cap['outline_width']},"
        f"{cap['shadow']},5,40,40,40,1",
        f"Style: CapBox,{cap['font']},{cap['size']},&HFF000000,&HFF000000,{ass_color(cap['box_color'])},"
        f"&HFF000000,0,0,0,0,100,100,0,0,3,{max(4, int(cap['size'] * 0.07))},0,5,40,40,40,1",
        f"Style: Hook,{hk['font']},{hk['size']},{ass_color(hk['color'])},{ass_color(hk['color'])},"
        f"{ass_color(hk['bg'])},&H00000000,0,0,0,0,100,100,0,0,3,{max(10, int(hk['size'] * 0.3))},0,5,60,60,40,1",
        f"Style: Mark,Inter ExtraBold,40,{ass_color('#FFFFFF', 1 - br['watermark_opacity'])},"
        f"{ass_color('#FFFFFF', 1 - br['watermark_opacity'])},{ass_color('#000000', 1 - br['watermark_opacity'] * 0.8)},"
        f"&HFF000000,0,0,0,0,100,100,0,0,1,2,0,2,40,40,40,1",
    ]
    ev: list[str] = []

    def add(layer: int, a: float, b: float, sty: str, text: str):
        ev.append(f"Dialogue: {layer},{ass_time(a)},{ass_time(b)},{sty},,0,0,0,,{text}")

    # ---- captions
    if cap.get("enabled", True):
        anim = cap.get("animation", "pop")
        chunks = chunk_words(words, cap, start, end)
        times = chunk_times(chunks, start, end)
        y = int(H * POS_Y.get(cap.get("position", "middle"), 0.56) + H * float(cap.get("y_offset", 0)) / 100)
        base_c, hl_c, em_c = _c(cap["color"]), _c(cap["highlight"]), _c(cap["emphasis"])
        for chunk, (cs, ce) in zip(chunks, times):
            lines = split_lines(chunk, cap) if anim != "single" else [[w] for w in chunk]
            if anim == "single":
                for i, w in enumerate(chunk):
                    ws = max(w["s"], cs)
                    we = chunk[i + 1]["s"] if i + 1 < len(chunk) else ce
                    fit = _fit_scale([[w]], cap) * 100
                    col = em_c if w.get("emph") else base_c
                    add(1, ws - start, we - start, "Cap",
                        f"{{\\an5\\pos(540,{y})\\fscx{fit * 0.7:.0f}\\fscy{fit * 0.7:.0f}"
                        f"\\t(0,90,\\fscx{fit:.0f}\\fscy{fit:.0f})\\c{col}}}{esc(disp(w['w'], cap))}")
                continue
            fit = _fit_scale(lines, cap) * 100
            pre = f"\\an5\\pos(540,{y})\\fscx{fit:.0f}\\fscy{fit:.0f}"
            if anim == "karaoke":
                parts, cursor = [], cs
                for li, line in enumerate(lines):
                    seg = []
                    for w in line:
                        idx = chunk.index(w)
                        nxt = chunk[idx + 1]["s"] if idx + 1 < len(chunk) else ce
                        lead = max(0.0, w["s"] - cursor)
                        k_dur = max(1, int(round((nxt - max(w["s"], cursor)) * 100)))
                        col = f"\\1c{em_c}" if w.get("emph") else f"\\1c{hl_c}"
                        lead_tag = f"\\k{int(round(lead * 100))}" if lead >= 0.01 else ""
                        seg.append(f"{{{lead_tag}\\kf{k_dur}{col}}}{esc(disp(w['w'], cap))}")
                        cursor = max(nxt, cursor)
                    parts.append(" ".join(seg))
                add(1, cs - start, ce - start, "Cap", f"{{{pre}\\2c{base_c}}}" + "\\N".join(parts))
                continue
            if anim == "none":
                txt = "\\N".join(" ".join(
                    (f"{{\\c{em_c}}}{esc(disp(w['w'], cap))}{{\\c{base_c}}}" if w.get("emph")
                     else esc(disp(w["w"], cap))) for w in line) for line in lines)
                add(1, cs - start, ce - start, "Cap", f"{{{pre}}}{txt}")
                continue
            # word / pop: one event per active word
            act = float(cap.get("active_scale", 1.0) or 1.0)
            for i, w in enumerate(chunk):
                ws = cs if i == 0 else max(w["s"], cs)
                we = chunk[i + 1]["s"] if i + 1 < len(chunk) else ce
                if we - ws < 0.01:
                    continue
                main_lines, box_lines = [], []
                for line in lines:
                    mparts, bparts = [], []
                    for x in line:
                        t = esc(disp(x["w"], cap))
                        if x is w:
                            sc = f"\\fscx{fit * act:.0f}\\fscy{fit * act:.0f}" if act != 1.0 else ""
                            rs = f"\\fscx{fit:.0f}\\fscy{fit:.0f}" if act != 1.0 else ""
                            mparts.append(f"{{\\c{hl_c}{sc}}}{t}{{\\c{base_c}{rs}}}")
                            bparts.append(f"{{\\3a&H00&{sc}}}{t}{{\\3a&HFF&{rs}}}")
                        else:
                            mparts.append(f"{{\\c{em_c}}}{t}{{\\c{base_c}}}" if x.get("emph") else t)
                            bparts.append(t)
                    main_lines.append(" ".join(mparts))
                    box_lines.append(" ".join(bparts))
                pop = ""
                if anim == "pop" and i == 0:
                    pop = (f"\\fscx{fit * 0.82:.0f}\\fscy{fit * 0.82:.0f}"
                           f"\\t(0,100,\\fscx{fit:.0f}\\fscy{fit:.0f})")
                add(1, ws - start, we - start, "Cap", f"{{{pre}{pop}}}" + "\\N".join(main_lines))
                if cap.get("box"):
                    add(0, ws - start, we - start, "CapBox",
                        f"{{{pre}{pop}\\1a&HFF&\\3a&HFF&\\4a&HFF&}}" + "\\N".join(box_lines))

    # ---- hook
    hook = (hook or "").strip()
    if hk.get("enabled", True) and hook:
        text = hook.upper() if hk.get("uppercase") else hook
        lines = _wrap(text, hk["font"], hk["size"], 800)
        y = int(H * HOOK_Y.get(hk.get("position", "top"), 0.155))
        hd = min(float(hk.get("duration", 3.0)), dur)
        add(2, 0, hd, "Hook",
            f"{{\\an5\\pos(540,{y})\\fad(80,200)\\fscx85\\fscy85\\t(0,120,\\fscx100\\fscy100)}}"
            + "\\N".join(esc(l) for l in lines))

    # ---- watermark
    mark = (br.get("watermark") or "").strip()
    if mark:
        pos = br.get("watermark_position", "bottom")
        tag = {"top": "\\an8\\pos(540,110)", "bottom": "\\an2\\pos(540,1560)",
               "top-left": "\\an7\\pos(60,110)", "top-right": "\\an9\\pos(1020,110)"}.get(pos, "\\an2\\pos(540,1560)")
        add(3, 0, dur, "Mark", f"{{{tag}}}{esc(mark)}")

    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 2\n"
            "ScaledBorderAndShadow: yes\nYCbCr Matrix: TV.709\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
            "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n")
    return (head + "\n".join(styles) + "\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, "
            "MarginR, MarginV, Effect, Text\n" + "\n".join(ev) + "\n")


def fonts_used(style: dict) -> set[str]:
    out = {style["caption"]["font"], style["hook"]["font"]}
    if (style["brand"].get("watermark") or "").strip():
        out.add("Inter ExtraBold")
    return out
