"""``python3 -m tools.deckkit <command>`` from the plugin root."""
import argparse
import os
import re
import sys

from PIL import Image


def _alpha(pct):
    """Watermark opacity in percent (1-100) -> 0-255 alpha."""
    try:
        p = float(pct)
    except ValueError:
        raise ValueError(f"--opacity needs a percent 1-100, got {pct!r}") from None
    if not 1 <= p <= 100:
        raise ValueError(f"--opacity needs a percent 1-100, got {pct!r}")
    return round(p * 255 / 100)


def _grid(spec):
    try:
        c, r = (int(v) for v in spec.lower().split("x"))
    except ValueError:
        raise ValueError(f"--grid needs CxR like 3x4, got {spec!r}") from None
    return c, r


PATH_FLAGS = ("--house", "--out", "--raw")


def _abs(p):
    from . import house
    return os.path.abspath(str(house._expand(p, os.environ)))


def _absolutize(args, manifest):
    """Copy of ``args`` with the manifest and every --house/--out/--raw value made absolute,
    so the re-run in another interpreter does not depend on the caller's cwd."""
    out, want_value, seen = [], False, False
    for t in args:
        if want_value:
            out.append(_abs(t))
            want_value = False
        elif t in PATH_FLAGS:
            out.append(t)
            want_value = True
        elif t.partition("=")[0] in PATH_FLAGS and "=" in t:
            k, _, v = t.partition("=")
            out.append(f"{k}={_abs(v)}")
        elif not seen and t == manifest:
            out.append(_abs(t))
            seen = True
        else:
            out.append(t)
    return out


APPROVED_MSG = "page numbers are stamped only after the renders are approved: pass --approved"


def _need_approved(a):
    if not a.approved:
        raise ValueError(APPROVED_MSG)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="deckkit", description="Post-render deck tooling.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("pdf", help="pages dir -> PDF, optional watermark")
    s.add_argument("src")
    s.add_argument("out")
    s.add_argument("--watermark", help="tile text (enables the watermark)")
    s.add_argument("--corner", default="", help="corner text, e.g. CONFIDENTIAL")
    s.add_argument("--watermark-logo", help="logo image tiled diagonally as the watermark (enables it; not reversible)")
    s.add_argument("--grid", help="CxR: put the watermark text at the centre of each grid cell, e.g. 3x4")
    s.add_argument("--page-size", help="WxH every page is scaled to, e.g. 2752x1536")
    s.add_argument("--opacity", help="watermark tile opacity in percent, 1-100 (default 10 for text, 12 for a logo)")
    s.add_argument("--skip", nargs="*", default=[], help="page filenames to leave out")
    s.add_argument("--pattern", default=r"\d{2}\.png|slide-\d+\.png")

    s = sub.add_parser("sign", help="signature / company stamp onto a PDF letter, anchored to text")
    s.add_argument("plan", help='JSON: {"src","dst","items":[{"image","anchor","dx","dy","width","opacity"}]}')

    s = sub.add_parser("repage", help="re-pack a PDF letter onto N pages line by line, with page numbers")
    s.add_argument("plan", help='JSON: {"src","dst","pages","first_top","top","bottom","keep":[[first,last]],"footer"}')

    s = sub.add_parser("letterhead", help="kop surat onto a PDF letter; moves page content down to clear it")
    s.add_argument("plan", help='JSON: {"src","dst","pages","logo","logo_height","lines":[{"text","size","bold","colour"}],"rules"}')

    s = sub.add_parser("pptx", help="images -> 16:9 pptx")
    s.add_argument("out")
    s.add_argument("images", nargs="+")
    s.add_argument("--transition", choices=["fade"], help="slide transition (default none)")
    s.add_argument("--jpeg-quality", type=int, help="store pictures as JPEG at this quality, e.g. 92")
    s.add_argument("--fit-image", action="store_true",
                   help="slide height from the pages' aspect ratio instead of 16:9 (pages with a footer band)")

    s = sub.add_parser("stamp", help="stamp page numbers from filenames")
    s.add_argument("src")
    s.add_argument("dst")
    s.add_argument("--wordmark", help="dark-on-transparent logo png, drawn white")
    s.add_argument("--approved", action="store_true",
                   help="the human approved the renders (page numbers are stamped only after that)")

    s = sub.add_parser("html-build", help="slide spec JSON (pptx-build format) -> offline HTML5 deck folder")
    s.add_argument("spec", help="JSON spec, same format as pptx-build (tools/deckkit/pptxdeck.py)")
    s.add_argument("out", help="output folder: index.html + assets/")

    s = sub.add_parser("pptx-build", help="slide spec JSON -> editable pptx (bg, autoplay video, text, panels, notes)")
    s.add_argument("spec", help="JSON spec, see tools/deckkit/pptxdeck.py; paths relative to its folder")
    s.add_argument("out")

    s = sub.add_parser("corner", help="paste one real logo into the same corner of every page (auto dark/white)")
    s.add_argument("src")
    s.add_argument("dst")
    s.add_argument("--logo", required=True)
    s.add_argument("--pos", default="tr", choices=["tr", "tl", "br", "bl"])
    s.add_argument("--height-frac", type=float, default=0.042, help="logo height as a fraction of page height")
    s.add_argument("--margin-frac", type=float, default=0.035, help="margin as a fraction of page width")
    s.add_argument("--shift-x-frac", type=float, default=0.0, help="move the logo toward the centre (page whose corner holds a portrait)")

    s = sub.add_parser("band", help="add a footer band to each page")
    s.add_argument("src_dir", help="folder of pages, or a JSON map {\"01\": \"renders/01-r28.png\", ...} (paths relative to it)")
    s.add_argument("dst_dir")
    s.add_argument("--prefix", default="", help="output name prefix for a map, e.g. slide- -> slide-01.png")
    s.add_argument("--font", help="band font file (default: first system font found, a bold face)")
    s.add_argument("--text", required=True)
    s.add_argument("--logos", nargs="*", default=[], help="left-to-right logo files")
    s.add_argument("--url", help="small line under the logos, e.g. a web address")
    s.add_argument("--numbers", action="store_true",
                   help="draw page numbers from filename digits (only after the renders are approved)")
    s.add_argument("--approved", action="store_true",
                   help="the human approved the renders; required with --numbers")
    s.add_argument("--number-fmt", default="{n} / {total}", help="number text, uses {n} and {total}")
    s.add_argument("--fit-canvas", help="WxH: letterbox each page to this size before banding")
    s.add_argument("--url-colour", help="R,G,B of the url line, e.g. 35,133,127 (default: the band text grey)")
    s.add_argument("--sub", help="second, smaller text line under --text (a short description)")
    s.add_argument("--sub-colour", help="R,G,B of the --sub line (default: the band text grey)")
    s.add_argument("--band-frac", type=float, default=0.055,
                   help="band height as a share of the page width (default 0.055; Google Business Profile allows <= 0.10)")
    s.add_argument("--primary-frac", type=float, default=0.78,
                   help="height of the first logo as a share of the band (default 0.78)")
    s.add_argument("--secondary-frac", type=float, default=0.34,
                   help="height of every logo after the first, as a share of the band (default 0.34; ~0.6 for an equal lockup)")

    s = sub.add_parser("review", help="deck.md -> HTML review page")
    s.add_argument("deck")
    s.add_argument("out")
    s.add_argument("--title", default="Deck review")

    s = sub.add_parser("deckmd", help="prompts dir -> deck.md text")
    s.add_argument("prompts_dir")
    s.add_argument("out")

    s = sub.add_parser("unmark", help="invert a previous watermark (same text/options)")
    s.add_argument("src")
    s.add_argument("dst")
    s.add_argument("--watermark", required=True)
    s.add_argument("--corner", default="")
    s.add_argument("--grid", help="CxR, if the mark was applied with --grid")
    s.add_argument("--dark", choices=["yes", "no"], help="ink was light (dark page) or dark")

    s = sub.add_parser("erase-footer", help="OCR + inpaint away a footer tag, e.g. 'ACME'")
    s.add_argument("image")
    s.add_argument("needle")

    s = sub.add_parser("logo-slots", help="paste logos into blank white boxes, left to right")
    s.add_argument("image")
    s.add_argument("logos", nargs="+")
    s.add_argument("--key", choices=["white", "magenta"], default="white", help="slot colour (default white)")
    s.add_argument("--mode", choices=["flat", "quad", "pixel"], default="flat", help="flat paste; quad = perspective warp onto a tilted slot; pixel = quad, but objects drawn in front of a magenta slot stay in front (needs --key magenta)")
    s.add_argument("--min-area", type=float, default=0.01, help="smallest slot as a share of the page (default 0.01; card-header logo slots need ~0.002)")
    s.add_argument("--pad", type=int, default=0, help="flat + magenta: also paint N px around the slot with the sampled ground colour (covers a soft pink glow, try 12)")
    s.add_argument("--fit", type=float, nargs=2, metavar=("W", "H"), default=(0.78, 0.7), help="largest logo size as a share of the slot width and height (default 0.78 0.7; 0.95 0.95 for bigger logos)")

    s = sub.add_parser("logo-quads", help="spec JSON -> paste a logo onto hand-measured panels (no slot in the render)")
    s.add_argument("spec")

    s = sub.add_parser("compose", help="plan JSON -> logos, photos, badges, flags pasted into magenta slots")
    s.add_argument("plans", nargs="+", help="plan files: one page, or {\"pages\": [...]}")
    s.add_argument("--only", nargs="*", help="run only pages whose dst contains one of these strings")

    s = sub.add_parser("photo", help="cover-crop a real photo into a box or circle")
    s.add_argument("image")
    s.add_argument("photo")
    s.add_argument("--box", required=True, help="x,y,w,h (with --circle: its centre and min(w,h)/2 are used)")
    s.add_argument("--radius", type=int, default=0, help="corner radius in px (clamped to half the short side)")
    s.add_argument("--circle", action="store_true", help="circular mask instead of a rounded box")
    s.add_argument("--out", help="output path (default: overwrite IMAGE)")

    s = sub.add_parser("lockup", help="two logos -> one transparent 'A x B' lockup PNG (trimmed, equal height)")
    s.add_argument("out", help="output PNG")
    s.add_argument("logos", nargs=2, metavar="LOGO", help="first (full height) and second logo")
    s.add_argument("--height", type=int, default=300, help="lockup height in px")
    s.add_argument("--sep", default="\u00d7", help="mark between the logos")
    s.add_argument("--gap", type=int, help="px each side of the mark (default 0.233*height)")
    s.add_argument("--second-scale", type=float, default=0.78, help="second logo height / first")
    s.add_argument("--font", help=".ttf for the mark (default: system font search)")
    s.add_argument("--trim-out", metavar="DIR", help="also save each trimmed, scaled logo here (for band --logos)")

    s = sub.add_parser("refstrip", help="several reference photos -> one side-by-side strip (fits the per-request ref cap)")
    s.add_argument("out")
    s.add_argument("images", nargs="+")
    s.add_argument("--height", type=int, default=768)
    s.add_argument("--gap", type=int, default=24)
    s = sub.add_parser("logo-square", help="logo centred on a square canvas, inside the circle a profile crops to")
    s.add_argument("logo")
    s.add_argument("out", help="output PNG or JPG")
    s.add_argument("--size", type=int, default=720, help="square side in px (Google Business Profile: 720)")
    s.add_argument("--safe", type=float, default=0.8, help="logo box diagonal as a share of the side (default 0.8)")
    s.add_argument("--bg", default="255,255,255", help="R,G,B background (default white)")

    s = sub.add_parser("recolour", help="recolour the accent bars beside text points, top to bottom")
    s.add_argument("image")
    s.add_argument("--colours", nargs="+", required=True, help="hex colours, top bar first")
    s.add_argument("--x-from", type=float, default=0.55, help="only look right of this page fraction")
    s.add_argument("--source", default="#23857f", help="current bar colour")
    s.add_argument("--out", help="output path (default: overwrite IMAGE)")

    s = sub.add_parser("retype", help="spec JSON -> retype text paragraphs in rendered pages")
    s.add_argument("spec")

    s = sub.add_parser("reflow", help="spec JSON -> move or remove words of rendered text (reuses the real ink)")
    s.add_argument("spec")

    s = sub.add_parser("table", help="spec JSON -> drawn comparison table page (exact numbers)")
    s.add_argument("spec", help="spec JSON; with --from-md, a JSON of extra keys (highlight, mark_rule, widths) or '-'")
    s.add_argument("out")
    s.add_argument("--from-md", help="deck.md to read the section from (Kicker, Headline, Sub, table, notes, Pita)")
    s.add_argument("--section", help="section number in deck.md, e.g. 25")
    s.add_argument("--size", default="2752x1536", help="WxH of the page (default 2752x1536)")
    s.add_argument("--font", help="font file (.ttf/.ttc); default: first system font found")

    s = sub.add_parser("shot", help="HTML page -> PNG at an exact size (headless Chrome)")
    s.add_argument("html")
    s.add_argument("out")
    s.add_argument("--size", default="2752x1536", help="WxH of the PNG (default 2752x1536)")

    s = sub.add_parser("jdpage", help="JD data JSON -> one-page A4 'How I would build your system' PDF")
    s.add_argument("data", help="JSON: title, problem, flow, phases, risks, proof, cta, brand")
    s.add_argument("out", help="output PDF")

    s = sub.add_parser("jobdeck", help="HTML deck + slots JSON -> PDF with the cover/CTA text swapped")
    s.add_argument("deck", help="deck HTML with data-job slots and div.slide[id] slides")
    s.add_argument("slots", help='JSON {"<slot>": "text, *word* = emphasis"}')
    s.add_argument("out", help="output PDF")
    s.add_argument("--timeout", type=float, default=50, help="seconds for the whole render (default 50)")

    s = sub.add_parser("prompts", help="slide spec -> prompt files + manifest")
    s.add_argument("spec")
    s.add_argument("--house", help="house standard file (else $GASPOL_CATALOG_HOUSE or .gaspol/context-sources.md)")
    s.add_argument("--preset", help="style preset name (default: the house standard's preset)")
    s.add_argument("--out", help="output dir (default: <spec dir>/prompts)")
    s.add_argument("--only", nargs="*", type=int, default=[], help="write only these slide numbers")

    s = sub.add_parser("gen", help="prompt manifest -> slide images (image MCP)")
    s.add_argument("manifest")
    s.add_argument("--house", help="house standard file (image_client, image_model, image_mode)")
    s.add_argument("--ver", help="version tag: output <out>/<ver>/NN.png (default <out>/slide-NN.png)")
    s.add_argument("--only", nargs="*", type=int, default=[], help="render only these slide numbers")
    s.add_argument("--model", help="image model (default: house image_model)")
    s.add_argument("--mode", help="generator mode (default: house image_mode)")
    s.add_argument("--workers", type=int, default=4)
    s.add_argument("--tries", type=int, default=3)
    s.add_argument("--no-webhook", action="store_true",
                   help="poll the History API even when the webhook receiver runs")
    s.add_argument("--out", help="output dir (default: <project>/renders)")
    s.add_argument("--raw", help="raw generator dir (default: <project>/.tmp/mentah)")
    s.add_argument("--resolution", default="2K")
    s.add_argument("--no-refgate", metavar="REASON",
                   help="skip the real-place/object photo check (say why; e.g. Ali approved a drawn stand-in)")

    s = sub.add_parser("refgate", help="slides that name a registered real place/object without its photo ref")
    s.add_argument("manifest")

    from . import vidbridge
    s = sub.add_parser("vidkit", help="run a gaspol-video photo tool (paste, erase, retint, inpaint) on a still")
    s.add_argument("tool", choices=vidbridge.COMMANDS)
    s.add_argument("rest", nargs=argparse.REMAINDER, help="arguments of the vidkit tool (see its --help)")

    a = ap.parse_args(argv)
    if a.cmd == "vidkit":
        try:
            return vidbridge.run(a.tool, a.rest)
        except FileNotFoundError as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1
    if a.cmd == "jdpage":
        import json
        from . import jdpage
        try:
            with open(a.data, encoding="utf-8") as fh:
                data = json.load(fh)
            jdpage.validate(data)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"data: not valid json: {exc}", file=sys.stderr)
            return 2
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        try:
            print(jdpage.render(data, a.out))
        except (FileNotFoundError, RuntimeError) as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1
        return 0
    if a.cmd == "jobdeck":
        import json
        from . import jobdeck
        try:
            with open(a.slots, encoding="utf-8") as fh:
                slots = json.load(fh)
            if not isinstance(slots, dict):
                raise ValueError("slots: must be a JSON object")
            if not os.path.isfile(a.deck):
                raise ValueError(f"deck: file not found: {a.deck}")
            with open(a.deck, encoding="utf-8") as fh:
                jobdeck.fill(fh.read(), slots)
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            print(f"input: {exc}", file=sys.stderr)
            return 2
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        try:
            print(jobdeck.render(a.deck, slots, a.out, timeout=a.timeout))
        except ValueError as exc:      # e.g. a deck with no slides
            print(str(exc), file=sys.stderr)
            return 2
        except Exception as exc:       # Chrome, PIL, disk: anything the render itself raised
            print(f"FAIL: {exc}", file=sys.stderr)
            return 3
        return 0
    try:
        if a.cmd == "repage":
            from . import repage
            r = repage.repage(a.plan)
            print(f"{r['rows']} rows -> {r['pages']} pages at scale {r['scale']}")
            return 0
        if a.cmd == "letterhead":
            from . import letterhead
            for pg, hb, dy, sc in letterhead.letterhead(a.plan):
                print(f"page {pg}: header ends {hb}pt, content moved {dy}pt, scale {sc}")
            return 0
        if a.cmd == "sign":
            from . import sign
            for pg, rect in sign.sign(a.plan):
                print(f"page {pg}: {rect}")
            return 0
        if a.cmd == "pdf":
            from . import pdf
            size = tuple(int(v) for v in a.page_size.split("x")) if a.page_size else None
            pages = pdf.list_pages(a.src, a.pattern, a.skip)
            opts = None
            if a.grid and not a.watermark:
                raise ValueError("--grid needs --watermark text (grid places that text at cell centres)")
            if a.watermark_logo and a.watermark:
                raise ValueError("logo watermark cannot be combined with text/grid: use --watermark-logo or --watermark")
            if a.watermark or a.corner or a.watermark_logo:
                opts = {"text": a.watermark or "", "corner_text": a.corner}
                if a.watermark_logo:
                    opts["logo"] = a.watermark_logo
                if a.grid:
                    opts["grid"] = _grid(a.grid)
            if a.opacity is not None:
                if not (a.watermark or a.watermark_logo):
                    raise ValueError("--opacity needs --watermark or --watermark-logo")
                opts["logo_opacity" if a.watermark_logo else "opacity"] = _alpha(a.opacity)
            print(f"{pdf.build_pdf(pages, a.out, size, mark_opts=opts)} pages -> {a.out}")
        elif a.cmd == "pptx":
            from . import pptx
            print(f"{pptx.build_pptx(a.images, a.out, transition=a.transition, jpeg_quality=a.jpeg_quality, fit_image=a.fit_image)} slides -> {a.out}")
        elif a.cmd == "html-build":
            from . import htmldeck
            print(f"{htmldeck.build_file(a.spec, a.out)} slides -> {a.out}/index.html")
        elif a.cmd == "pptx-build":
            from . import pptxdeck
            print(f"{pptxdeck.build_file(a.spec, a.out)} slides -> {a.out}")
        elif a.cmd == "corner":
            from . import corner
            print(f"logo on {len(corner.paste_dir(a.src, a.dst, a.logo, pos=a.pos, height_frac=a.height_frac, margin_frac=a.margin_frac, shift_x_frac=a.shift_x_frac))} pages")
        elif a.cmd == "stamp":
            from . import stamp
            _need_approved(a)
            print(f"stamped {len(stamp.stamp_dir(a.src, a.dst, a.wordmark))} pages")
        elif a.cmd == "band":
            from . import band
            if a.numbers:
                _need_approved(a)
            logos = [Image.open(p) for p in a.logos]
            os.makedirs(a.dst_dir, exist_ok=True)
            if os.path.isfile(a.src_dir) and a.src_dir.lower().endswith(".json"):
                import json
                with open(a.src_dir, encoding="utf-8") as fh:
                    mapping = json.load(fh)
                base = os.path.dirname(os.path.abspath(a.src_dir))
                # the map's own folder may be a tools/ dir: try it, then its parent
                def _src(p):
                    for root in (base, os.path.dirname(base)):
                        q = p if os.path.isabs(p) else os.path.join(root, p)
                        if os.path.exists(q):
                            return q
                    raise FileNotFoundError(f"map entry not found: {p}")
                srcs = {f"{a.prefix}{k}.png": _src(v) for k, v in mapping.items()}
            else:
                srcs = {f: os.path.join(a.src_dir, f) for f in os.listdir(a.src_dir) if f.lower().endswith(".png")}
            names = sorted(srcs)
            fit = None
            if a.fit_canvas:
                try:
                    fit = tuple(int(v) for v in a.fit_canvas.lower().split("x"))
                    assert len(fit) == 2
                except (ValueError, AssertionError):
                    raise ValueError(f"--fit-canvas needs WxH like 2752x1536, got {a.fit_canvas!r}") from None
            pages = {}
            if a.numbers:
                for n in names:
                    digits = re.search(r"\d+", n)
                    if not digits:
                        raise ValueError(f"--numbers needs digits in the filename, got {n!r}")
                    num = int(digits.group(0))
                    if num in pages:
                        raise ValueError(f"--numbers: {pages[num]!r} and {n!r} are the same page number {num}")
                    pages[num] = n
            for n in names:
                digits = re.search(r"\d+", n) if a.numbers else None
                band.add_band(Image.open(srcs[n]), a.text, logos, url=a.url,
                              number=int(digits.group(0)) if digits else None,
                              total=len(names) if a.numbers else None,
                              number_fmt=a.number_fmt, fit_canvas=fit, font_path=a.font,
                              url_colour=tuple(int(v) for v in a.url_colour.split(",")) if a.url_colour else None,
                              sub=a.sub, band_frac=a.band_frac, secondary_frac=a.secondary_frac, primary_frac=a.primary_frac,
                              sub_colour=tuple(int(v) for v in a.sub_colour.split(",")) if a.sub_colour else None
                              ).save(os.path.join(a.dst_dir, n))
            print(f"{len(names)} pages banded")
        elif a.cmd == "unmark":
            from . import watermark
            if a.grid and not a.watermark:
                raise ValueError("--grid needs --watermark text (grid places that text at cell centres)")
            dark = None if a.dark is None else a.dark == "yes"
            watermark.unmark(Image.open(a.src), dark=dark, text=a.watermark, corner_text=a.corner,
                             grid=_grid(a.grid) if a.grid else None).save(a.dst)
            print(a.dst)
        elif a.cmd == "review":
            from pathlib import Path
            from . import deckmd
            md = Path(a.deck).read_text(encoding="utf-8")
            Path(a.out).write_text(deckmd.review_html(md, a.title), encoding="utf-8")
            print(a.out)
        elif a.cmd == "deckmd":
            from pathlib import Path
            from . import deckmd
            Path(a.out).write_text(deckmd.from_prompts(a.prompts_dir), encoding="utf-8")
            print(a.out)
        elif a.cmd == "erase-footer":
            from . import erase
            r = erase.erase_footer(a.image, a.needle)
            print("not found" if r is None else f"erased x {r[0]}..{r[1]}")
            return 1 if r is None else 0
        elif a.cmd == "logo-slots":
            from . import slots
            if not all(0 < v <= 1 for v in a.fit):
                raise ValueError(f"--fit values must be in (0, 1], got {a.fit[0]} {a.fit[1]}")
            img, used = slots.fill_slots(Image.open(a.image), a.logos, min_area=a.min_area, key=a.key, mode=a.mode,
                                         pad=a.pad, fit=tuple(a.fit))
            img.save(a.image)
            print(f"{len(used)} logos placed")
        elif a.cmd == "logo-quads":
            import json
            from . import slots
            with open(a.spec, encoding="utf-8") as fh:
                spec = json.load(fh)
            print(slots.paste_quads(spec, base_dir=os.path.dirname(os.path.abspath(a.spec))))
        elif a.cmd == "compose":
            import json
            from . import compose
            for pf in a.plans:
                with open(pf, encoding="utf-8") as fh:
                    spec = json.load(fh)
                base = os.path.dirname(os.path.abspath(pf))
                for page in spec.get("pages", [spec]):
                    if a.only and not any(k in page["dst"] for k in a.only):
                        continue
                    dst, n, left = compose.run(page, base)
                    print(f"{os.path.basename(dst)}: {n} slot(s), leftover magenta {left}")
        elif a.cmd == "photo":
            from . import photo
            try:
                x, y, w, h = (int(v) for v in a.box.split(","))
            except ValueError:
                raise ValueError(f"--box needs four integers x,y,w,h, got {a.box!r}") from None
            with Image.open(a.image) as page, Image.open(a.photo) as pic:
                if a.circle:
                    res = photo.circle(page, pic, (x + w // 2, y + h // 2), min(w, h) // 2)
                else:
                    res = photo.place(page, pic, (x, y, w, h), radius=a.radius)
            out = a.out or a.image
            res.save(out)
            print(out)
        elif a.cmd == "logo-square":
            from . import lockup
            lockup.square(a.logo, size=a.size, safe=a.safe, bg=tuple(int(v) for v in a.bg.split(","))).save(a.out)
            print(a.out)
        elif a.cmd == "refstrip":
            from . import refstrip
            im = refstrip.strip(a.images, height=a.height, gap=a.gap)
            im.save(a.out)
            print(f"{a.out} {im.width}x{im.height}")
        elif a.cmd == "lockup":
            from . import lockup
            parts = []
            res = lockup.lockup(a.logos, height=a.height, sep=a.sep, gap=a.gap,
                                second_scale=a.second_scale, font=a.font, parts=parts)
            res.save(a.out)
            if a.trim_out:
                os.makedirs(a.trim_out, exist_ok=True)
                names = [os.path.splitext(os.path.basename(p))[0] + ".png" for p in a.logos]
                if names[0] == names[1]:
                    raise ValueError("the two logos share a file name; --trim-out would overwrite one")
                for name, im in zip(names, parts):
                    im.save(os.path.join(a.trim_out, name))
            print(f"{a.out} {res.width}x{res.height}")
        elif a.cmd == "recolour":
            from . import recolour
            with Image.open(a.image) as page:
                res = recolour.bars(page, a.colours, x_from=a.x_from, source=a.source)
            out = a.out or a.image
            res.save(out)
            print(out)
        elif a.cmd == "retype":
            import json
            from . import patch
            with open(a.spec, encoding="utf-8") as fh:
                spec = json.load(fh)
            for p in patch.retype(spec, base_dir=os.path.dirname(os.path.abspath(a.spec))):
                print(p)
        elif a.cmd == "reflow":
            import json
            from . import patch
            with open(a.spec, encoding="utf-8") as fh:
                spec = json.load(fh)
            paths, words = patch.reflow(spec, base_dir=os.path.dirname(os.path.abspath(a.spec)))
            for w in words:
                print(json.dumps(w))
            for p in paths:
                print(p)
        elif a.cmd == "table":
            import json
            from . import table
            try:
                size = tuple(int(v) for v in a.size.lower().split("x"))
                assert len(size) == 2
            except (ValueError, AssertionError):
                raise ValueError(f"--size needs WxH like 2752x1536, got {a.size!r}") from None
            extra = {}
            if a.spec != "-":
                with open(a.spec, encoding="utf-8") as fh:
                    extra = json.load(fh)
            if a.from_md:
                if not a.section:
                    raise ValueError("--from-md needs --section")
                with open(a.from_md, encoding="utf-8") as fh:
                    spec = table.spec_from_md(fh.read(), a.section)
                spec.update(extra)
            else:
                spec = extra
            table.render(spec, size=size, font_path=a.font).save(a.out)
            print(a.out)
        elif a.cmd == "shot":
            from . import chrome
            try:
                size = tuple(int(v) for v in a.size.lower().split("x"))
                assert len(size) == 2
            except (ValueError, AssertionError):
                raise ValueError(f"--size needs WxH like 2752x1536, got {a.size!r}") from None
            print(chrome.shot(a.html, a.out, size=size))
        elif a.cmd == "prompts":
            from pathlib import Path
            from . import house, prompts
            hp = house.resolve(explicit=a.house, start=Path(a.spec).resolve().parent)
            h = house.load(hp) if hp else None
            out = Path(a.out) if a.out else Path(a.spec).resolve().parent / "prompts"
            n = prompts.build(a.spec, house=h, preset=a.preset, out_dir=out, only=a.only or None, house_path=hp)
            print(f"{n} prompt -> {out}")
        elif a.cmd == "refgate":
            from . import refgate
            rows = refgate.check(a.manifest)
            if rows:
                print(refgate.format_rows(rows))
                return 1
            print("refgate: every named real place/object has its photo ref")
            return 0
        elif a.cmd == "gen":
            from pathlib import Path
            from . import gen, house, refgate
            mp = Path(a.manifest).resolve()
            if not a.no_refgate:
                rows = refgate.check(mp)
                if rows:
                    raise refgate.Refused("refgate: add the photo ref (or pass --no-refgate REASON):\n"
                                          + refgate.format_rows(rows))
            elif not a.no_refgate.strip():
                raise ValueError("--no-refgate needs a reason")
            hp = house.resolve(explicit=a.house, start=mp.parent)
            h = house.load(hp) if hp else {}
            model = a.model or h.get("image_model")
            if not model:
                raise ValueError(gen.NO_MODEL)
            client = h.get("image_client") or os.environ.get(gen.ENV_CLIENT)
            try:
                generator = gen.load_generator(client)
            except RuntimeError:
                py = gen.client_python(client)
                if not py or os.environ.get(gen.ENV_REEXEC) or os.path.realpath(py) == os.path.realpath(sys.executable):
                    raise
                # the client's packages live in its own venv: run this same command there, once
                print(f"image client needs its own environment, re-running with {py}", file=sys.stderr)
                root = str(Path(__file__).resolve().parents[2])
                args = _absolutize(list(sys.argv[1:] if argv is None else argv), a.manifest)
                env = {**os.environ, gen.ENV_REEXEC: "1",
                       "PYTHONPATH": os.pathsep.join([root, *filter(None, [os.environ.get("PYTHONPATH")])])}
                os.execve(py, [py, "-m", "tools.deckkit", *args], env)
                return 1
            notifier = None if a.no_webhook else gen.load_notifier(client)
            try:
                res = gen.run(mp, generator, out_dir=a.out, raw_dir=a.raw, ver=a.ver, only=a.only or None,
                              workers=a.workers, tries=a.tries, model=model,
                              mode=a.mode or h.get("image_mode"), resolution=a.resolution,
                              fetcher=gen.load_fetcher(client), notifier=notifier)
            finally:
                if notifier is not None:
                    notifier.close()
            for n, status in res:
                print(f"{n:02d} {status}")
            return 1 if any(st not in ("OK", "exists") for _, st in res) else 0
    except (OSError, ValueError, RuntimeError) as exc:  # OSError: also shutil.Error, PermissionError
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
