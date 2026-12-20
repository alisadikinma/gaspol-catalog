"""Join several reference photos into one side-by-side strip image.

Image generators cap the number of reference images per request (GeminiGen: 5, house
style refs included). A strip carries several real objects (product boxes, an oven, a
shop front) in one ref slot. Every image is scaled to the same height; transparent
areas become white; a white gap separates them. No text is added.
"""
from pathlib import Path

from PIL import Image, ImageOps


def open_rgb(path, bg=(255, 255, 255)):
    """Open an image the way it is shown: EXIF rotation applied (a phone photo is stored sideways
    with a "rotate" tag), transparency flattened onto ``bg`` (a plain RGB convert turns it black)."""
    im = Image.open(path)
    im.load()
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P", "PA"):
        im = im.convert("RGBA")
        flat = Image.new("RGB", im.size, bg)
        flat.paste(im, mask=im.split()[-1])
        return flat
    return im.convert("RGB")


def strip(paths, height=768, gap=24, bg=(255, 255, 255)):
    paths = [Path(p) for p in paths]
    if len(paths) < 2:
        raise ValueError("refstrip needs at least 2 images")
    for p in paths:
        if not p.is_file():
            raise FileNotFoundError(f"refstrip: no such image: {p}")
    tiles = []
    for p in paths:
        im = open_rgb(p, bg)
        w = max(1, round(im.width * height / im.height))
        tiles.append(im.resize((w, height), Image.LANCZOS))
    out = Image.new("RGB", (sum(t.width for t in tiles) + gap * (len(tiles) - 1), height), bg)
    x = 0
    for t in tiles:
        out.paste(t, (x, 0))
        x += t.width + gap
    return out
