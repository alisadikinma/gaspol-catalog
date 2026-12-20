"""One real logo pasted into the same corner of every page, AFTER rendering.

Added 2026-11-13: a deck mixed model renders and HTML slides, each with its own (or no) logo in a
different place. Pasting the real file at one fixed spot is the only way every page matches. The
logo keeps its own colours on light pages and turns white on dark ones (luminance under it)."""
import os
import re

from PIL import Image

POSITIONS = {"tr", "tl", "br", "bl"}


def _area_luma(im, box):
    crop = im.crop(box).convert("L").resize((16, 16))
    px = list(crop.getdata())
    return sum(px) / len(px)


def _recolour(logo, rgb):
    r, g, b, a = logo.split()
    solid = Image.new("RGBA", logo.size, rgb + (255,))
    solid.putalpha(a)
    return solid


def paste(src, dst, logo_path, height_frac=0.042, margin_frac=0.035, pos="tr",
          dark=(21, 33, 43), light=(255, 255, 255), threshold=110, shift_x_frac=0.0):
    """shift_x_frac moves the logo toward the page centre by that fraction of the page width, for a
    page whose own corner holds something that must stay visible (a portrait, a badge)."""
    if pos not in POSITIONS:
        raise ValueError(f"pos must be one of {sorted(POSITIONS)}, got {pos!r}")
    im = Image.open(src).convert("RGB")
    w, h = im.size
    lg = Image.open(logo_path).convert("RGBA")
    bbox = lg.getbbox()
    if bbox is None:
        raise ValueError(f"logo is empty: {logo_path}")
    lg = lg.crop(bbox)
    th = max(1, int(h * height_frac))
    lg = lg.resize((max(1, int(lg.width * th / lg.height)), th), Image.LANCZOS)
    m = int(w * margin_frac)
    x = w - m - lg.width if pos in ("tr", "br") else m
    x += int(w * shift_x_frac) * (-1 if pos in ("tr", "br") else 1)
    y = m if pos in ("tr", "tl") else h - m - lg.height
    luma = _area_luma(im, (x, y, x + lg.width, y + lg.height))
    # light page: the logo's own colours (keeps any accent); dark page: the whole mark in white
    ink = light if luma < threshold else None
    mark = _recolour(lg, ink) if ink else lg
    im.paste(mark, (x, y), mark)
    im.save(dst)
    return ink


def paste_dir(src, dst, logo_path, pattern=r"\d{2}\.png", **kw):
    names = sorted(f for f in os.listdir(src) if re.fullmatch(pattern, f))
    if not names:
        raise FileNotFoundError(f"no pages matching {pattern!r} in {src}")
    os.makedirs(dst, exist_ok=True)
    for n in names:
        paste(os.path.join(src, n), os.path.join(dst, n), logo_path, **kw)
    return names
