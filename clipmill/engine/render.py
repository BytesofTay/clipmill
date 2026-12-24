"""Turn a clip definition into a finished 1080x1920 MP4 with ffmpeg."""
from __future__ import annotations

import math
import shutil
from pathlib import Path
from typing import Callable

from . import media
from .captions import build_ass, fonts_used
from .reframe import x_at
from .styles import FONT_FILES, FONTS

OUT_W, OUT_H = 1080, 1920


def _even(v: float) -> int:
    return max(2, int(round(v / 2.0)) * 2)


def crop_geometry(src_w: int, src_h: int) -> tuple[int, int, bool]:
    """(crop_w, crop_h, crop_is_horizontal)."""
    target = OUT_W / OUT_H
    if src_w / src_h > target:
        return min(src_w, _even(src_h * target)), src_h, True
    return src_w, min(src_h, _even(src_w / target)), False


def crop_x(cx: float, src_w: int, cw: int) -> int:
    return int(round(min(max(cx * src_w - cw / 2, 0), src_w - cw) / 2) * 2)


def _hex(c: str) -> str:
    c = (c or "#FFFFFF").lstrip("#")
    return "0x" + (c * 2 if len(c) == 3 else c)[:6]


def render_clip(src: str | Path, out: str | Path, start: float, end: float, words: list[dict],
                style: dict, hook: str, framing: dict, meta: dict, settings: dict, workdir: Path,
                logo: Path | None = None, progress: Callable[[float, str], None] | None = None) -> None:
    workdir.mkdir(parents=True, exist_ok=True)
    dur = max(0.2, end - start)
    fps = int(settings.get("fps", 30))
    src_w, src_h = int(meta["width"]), int(meta["height"])

    # subtitles + the fonts they use, all relative to workdir (no path escaping headaches)
    (workdir / "subs.ass").write_text(build_ass(words, start, end, style, hook), encoding="utf-8")
    fdir = workdir / "fonts"
    fdir.mkdir(exist_ok=True)
    for name in fonts_used(style):
        f = FONTS / FONT_FILES.get(name, "Montserrat-Black.ttf")
        if f.exists():
            shutil.copy(f, fdir / f.name)

    # sparse sources (screen recordings): seek back to the frame that is on screen at `start`
    pad = media.lead_in(src, start)
    vpre = f"fps={fps}:start_time=0,trim=start={pad:.3f},setpts=PTS-STARTPTS," if pad else f"fps={fps},"

    mode = framing.get("mode", "fill")
    chains: list[str] = []
    if mode == "fit":
        chains.append(
            f"[0:v]{vpre}split=2[a][b];"
            f"[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=12:2,"
            f"eq=brightness=-0.07:saturation=1.15,scale={OUT_W}:{OUT_H}[bg];"
            f"[b]scale={OUT_W}:-2:flags=lanczos[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[base]")
    else:
        cw, ch, horizontal = crop_geometry(src_w, src_h)
        if horizontal:
            path, cuts = framing.get("path") or [[0, 0.5]], framing.get("cuts") or []
            if not framing.get("track", True):
                path, cuts = [[start, float(framing.get("x", 0.5))]], []
            lines, last = [], None
            for i in range(int(math.ceil(dur * fps)) + 1):
                t = i / fps
                x = crop_x(x_at(path, start + t, cuts), src_w, cw)
                if x != last:
                    lines.append(f"{t:.4f} crop x {x};")
                    last = x
            x0 = crop_x(x_at(path, start, cuts), src_w, cw)
            if len(lines) > 1:
                (workdir / "crop.cmd").write_text("\n".join(lines) + "\n", encoding="utf-8")
                pre = "sendcmd=f=crop.cmd,"
            else:
                pre = ""
            chains.append(f"[0:v]{vpre}{pre}crop=w={cw}:h={ch}:x={x0}:y=0,"
                          f"scale={OUT_W}:{OUT_H}:flags=lanczos,setsar=1[base]")
        else:
            y0 = _even((src_h - ch) / 2) if ch < src_h else 0
            chains.append(f"[0:v]{vpre}crop=w={cw}:h={ch}:x=0:y={y0},"
                          f"scale={OUT_W}:{OUT_H}:flags=lanczos,setsar=1[base]")

    chains.append("[base]ass=subs.ass:fontsdir=fonts[cap]")
    last = "cap"
    br = style["brand"]
    if br.get("progress_bar"):
        ph = int(br.get("progress_height", 10))
        chains.append(f"color=c={_hex(br.get('progress_color'))}:s={OUT_W}x{ph}:r={fps}[bar];"
                      f"[{last}][bar]overlay=x='-w+w*t/{dur:.3f}':y=H-h:shortest=1[pb]")
        last = "pb"
    inputs = ["-ss", f"{start - pad:.3f}", "-t", f"{dur + pad:.3f}", "-i", str(Path(src).resolve())]
    if logo and Path(logo).exists():
        shutil.copy(logo, workdir / "logo.png")
        size = int(br.get("logo_size", 140))
        pos = {"top-right": "x=W-w-48:y=150", "top-left": "x=48:y=150",
               "bottom-right": "x=W-w-48:y=H-h-460", "bottom-left": "x=48:y=H-h-460"}.get(
            br.get("logo_position", "top-right"), "x=W-w-48:y=150")
        inputs += ["-i", "logo.png"]
        chains.append(f"[1:v]scale={size}:-1,format=rgba[lg];[{last}][lg]overlay={pos}[lo]")
        last = "lo"
    chains.append(f"[{last}]format=yuv420p[vout]")

    args = [*inputs, "-filter_complex", ";".join(chains), "-map", "[vout]"]
    if meta.get("has_audio", True):
        args += ["-map", "0:a:0?"]
        af = [f"atrim=start={pad:.3f}", "asetpts=PTS-STARTPTS"] if pad else []
        if settings.get("loudnorm", True):
            af += ["loudnorm=I=-14:TP=-1.5:LRA=11", "aresample=48000"]
        if af:
            args += ["-af", ",".join(af)]
        args += ["-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
    args += ["-c:v", "libx264", "-preset", str(settings.get("preset", "medium")),
             "-crf", str(settings.get("crf", 20)), "-profile:v", "high", "-r", str(fps),
             "-t", f"{dur:.3f}", "-movflags", "+faststart", str(Path(out).resolve())]
    media.run_ffmpeg(args, dur, progress, "Rendering", cwd=workdir)
