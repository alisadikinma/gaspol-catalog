"""Slide spec (JSON) -> editable 16:9 PPTX: background picture or colour, an optional video that
starts by itself, text boxes, translucent panels, pictures and speaker notes.

``deckkit pptx`` turns finished page images into slides. This module is for decks whose text must
stay editable in PowerPoint and whose slides carry motion clips (rendered in Remotion, say).

Spec (all boxes are fractions of the slide: [left, top, width, height]):

    {"size": [13.333, 7.5], "font": "Inter", "transition": "fade",
     "notes_out": "ucapan.md",   # optional: notes to this file instead of the pptx (Keynote-safe)
     "slides": [
       {"bg": "plates/05.jpg" | "#0C2340",
        "id": "irn-solar", "hidden": false, "transition": "fade" | "none",   # all optional
        "video": {"src": "clips/05.mp4", "box": [0,0,1,1], "poster": "first" | "last" | "img.jpg",
                  "mute": false},
        "videos": [{"src": "clips/a.mp4", "box": [...], "poster": "first", "start": "auto" | "click",
                    "fullscreen": false, "loop": false, "mute": false}],
        "items": [
          {"type": "rect", "box": [...], "fill": "#071224", "alpha": 0.55},
          {"type": "gradient", "box": [...], "angle": 90, "stops": [[0, "#071224", 0.9], [1, "#071224", 0]]},
          {"type": "image", "src": "logo.png", "box": [...], "fit": "cover" | "contain"},
          {"type": "text", "box": [...], "text": "one paragraph" | ["p1", {"text": "p2", "size": 18}],
           "size": 28, "bold": false, "color": "#FFFFFF", "align": "l|c|r", "anchor": "t|m|b",
           "font": "Inter", "spacing": 1.0},
          {"type": "button", "box": [...], "text": "Solar", "link": "irn-solar", "fill": "#0E7C86",
           "color": "#FFFFFF", "size": 16, "bold": true, "radius": 0.3, "active": false}
        ],
        "notes": "speaker notes"}]}

Interactive slides (PowerPoint, Mac and Windows; run in slide show): ``id`` names a slide,
``hidden`` sets show="0" (skipped in the normal run, reachable by a button). A ``button`` is a
rounded rectangle whose click jumps to the slide with id ``link`` (``ppaction://hlinksldjump``);
``active`` draws it solid with a white outline, the others are 55% see-through with no outline. A
link to an unknown id is an error. ``videos`` holds several clips per slide; ``video`` (old form)
is one clip with start "auto". ``start: "click"`` plays the clip when the clip itself is clicked;
``fullscreen`` plays it full screen and returns to the slide; ``loop`` repeats it. The global
``transition`` ("fade" or "none") can be overridden per slide, so a jump to a clip slide can look
like the same slide ("none"). Hub pattern: one visible slide + N hidden slides with the same ``bg``
and the same buttons, each with one auto video.

Paths are relative to ``base`` (the spec file's folder on the CLI). Everything is checked before the
file is written. An "auto" video plays when the slide opens (PowerPoint "Start:
Automatically"); its poster frame is pulled with ffmpeg so the slide never shows a blank box.
"""
import json
import subprocess
import tempfile
from pathlib import Path

from lxml import etree

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
ITEM_TYPES = {"rect", "gradient", "image", "text", "button"}
TRANSITIONS = ("fade", "none")
STARTS = ("auto", "click")
ALIGN = {"l": "LEFT", "c": "CENTER", "r": "RIGHT"}
ANCHOR = {"t": "TOP", "m": "MIDDLE", "b": "BOTTOM"}


def _hex(s):
    s = str(s).lstrip("#")
    if len(s) != 6:
        raise ValueError(f"colour must be #RRGGBB, got {s!r}")
    int(s, 16)
    return s.upper()


def _is_colour(v):
    return isinstance(v, str) and v.startswith("#")


def _box(item, where):
    b = item.get("box", [0, 0, 1, 1])
    if len(b) != 4 or any(not isinstance(v, (int, float)) for v in b):
        raise ValueError(f"{where}: box must be 4 numbers, got {b!r}")
    x, y, w, h = b
    if w <= 0 or h <= 0 or x < -1e-6 or y < -1e-6 or x + w > 1 + 1e-6 or y + h > 1 + 1e-6:
        raise ValueError(f"{where}: box {b!r} is outside the slide (fractions 0..1)")
    return b


def _path(base, p, where):
    q = Path(p)
    q = q if q.is_absolute() else Path(base) / q
    if not q.exists():
        raise FileNotFoundError(f"{where}: {q}")
    return q


def _videos(slide):
    """Old ``video`` (one clip, starts by itself) first, then ``videos``."""
    out = []
    if slide.get("video"):
        out.append(dict(slide["video"], start=slide["video"].get("start", "auto")))
    return out + list(slide.get("videos") or [])


def validate(spec, base):
    """Raise on any missing file, bad box, bad colour or unknown item before anything is written."""
    slides = spec.get("slides") or []
    if not slides:
        raise ValueError("spec has no slides")
    if spec.get("transition") not in (None, *TRANSITIONS):
        raise ValueError(f"transition must be 'fade' or 'none' or absent, got {spec.get('transition')!r}")
    ids = {}
    for i, s in enumerate(slides, 1):
        if s.get("id") is not None:
            if not isinstance(s["id"], str) or not s["id"]:
                raise ValueError(f"slide {i}: id must be a non-empty string")
            if s["id"] in ids:
                raise ValueError(f"slide {i}: id {s['id']!r} already used by slide {ids[s['id']]}")
            ids[s["id"]] = i
    for i, s in enumerate(slides, 1):
        w = f"slide {i}"
        if s.get("transition") not in (None, *TRANSITIONS):
            raise ValueError(f"{w}: transition must be 'fade' or 'none', got {s.get('transition')!r}")
        bg = s.get("bg")
        if bg is not None:
            _hex(bg) if _is_colour(bg) else _path(base, bg, w + " bg")
        for k, v in enumerate(_videos(s), 1):
            vw = f"{w} video {k}"
            _path(base, v["src"], vw)
            _box(v, vw)
            if v.get("start", "auto") not in STARTS:
                raise ValueError(f"{vw}: start must be 'auto' or 'click', got {v.get('start')!r}")
            poster = v.get("poster", "first")
            if poster not in ("first", "last"):
                _path(base, poster, vw + " poster")
        for j, it in enumerate(s.get("items") or [], 1):
            iw = f"{w} item {j}"
            if it.get("type") not in ITEM_TYPES:
                raise ValueError(f"{iw}: type must be one of {sorted(ITEM_TYPES)}, got {it.get('type')!r}")
            _box(it, iw)
            if it["type"] == "image":
                _path(base, it["src"], iw)
                if it.get("fit", "cover") not in ("cover", "contain"):
                    raise ValueError(f"{iw}: fit must be cover or contain, got {it.get('fit')!r}")
            if it["type"] == "rect":
                _hex(it.get("fill", "#000000"))
            if it["type"] == "gradient":
                for st in it["stops"]:
                    _hex(st[1])
            if it["type"] == "button":
                if not it.get("text"):
                    raise ValueError(f"{iw}: button needs text")
                if it.get("link") not in ids:
                    raise ValueError(f"{iw}: link {it.get('link')!r} is not a slide id (known: {sorted(ids)})")
                _hex(it.get("fill", "#0E7C86"))
                _hex(it.get("color", "#FFFFFF"))
                if not 0 <= it.get("radius", 0.3) <= 0.5:
                    raise ValueError(f"{iw}: radius must be 0..0.5")
            if it["type"] == "text":
                if it.get("align", "l") not in ALIGN or it.get("anchor", "t") not in ANCHOR:
                    raise ValueError(f"{iw}: align l|c|r, anchor t|m|b")
                _hex(it.get("color", "#FFFFFF"))
    return len(slides)


def _emu(prs, box):
    x, y, w, h = box
    W, H = prs.slide_width, prs.slide_height
    return int(x * W), int(y * H), int(w * W), int(h * H)


def _cover(pic, img_path, box_w, box_h):
    """Crop the picture so it fills its box without squashing (CSS object-fit: cover)."""
    from PIL import Image
    with Image.open(img_path) as im:
        ia = im.width / im.height
    ba = box_w / box_h
    if ia > ba:
        c = (1 - ba / ia) / 2
        pic.crop_left = pic.crop_right = c
    elif ia < ba:
        c = (1 - ia / ba) / 2
        pic.crop_top = pic.crop_bottom = c


def _image(slide, prs, path, it):
    """Picture in its box without squashing: ``fit`` "cover" crops to fill (photos, default),
    "contain" shrinks to fit and centres (logos)."""
    from PIL import Image
    x, y, w, h = _emu(prs, it["box"])
    if it.get("fit", "cover") == "contain":
        with Image.open(path) as im:
            ia = im.width / im.height
        if ia > w / h:
            nh = int(w / ia)
            return slide.shapes.add_picture(str(path), x, y + (h - nh) // 2, w, nh)
        nw = int(h * ia)
        return slide.shapes.add_picture(str(path), x + (w - nw) // 2, y, nw, h)
    pic = slide.shapes.add_picture(str(path), x, y, w, h)
    _cover(pic, path, w, h)
    return pic


def _set_alpha(shape_fill_xml_parent, alpha):
    """Add <a:alpha> to the solid fill colour (python-pptx has no API for it)."""
    clr = shape_fill_xml_parent.find(f".//{{{A_NS}}}srgbClr")
    for old in clr.findall(f"{{{A_NS}}}alpha"):
        clr.remove(old)
    etree.SubElement(clr, f"{{{A_NS}}}alpha", val=str(int(round(alpha * 100000))))


def _no_line(shape):
    shape.line.fill.background()


def _rect(slide, prs, it):
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, *_emu(prs, it["box"]))
    sh.fill.solid()
    sh.fill.fore_color.rgb = RGBColor.from_string(_hex(it.get("fill", "#000000")))
    if it.get("alpha", 1) < 1:
        _set_alpha(sh._element.spPr, it["alpha"])
    _no_line(sh)
    sh.shadow.inherit = False
    return sh


def _gradient(slide, prs, it):
    from pptx.enum.shapes import MSO_SHAPE
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, *_emu(prs, it["box"]))
    _no_line(sh)
    sh.shadow.inherit = False
    spPr = sh._element.spPr
    for tag in ("solidFill", "gradFill", "noFill"):
        for el in spPr.findall(f"{{{A_NS}}}{tag}"):
            spPr.remove(el)
    grad = etree.Element(f"{{{A_NS}}}gradFill", rotWithShape="1")
    lst = etree.SubElement(grad, f"{{{A_NS}}}gsLst")
    for pos, col, alpha in it["stops"]:
        gs = etree.SubElement(lst, f"{{{A_NS}}}gs", pos=str(int(round(pos * 100000))))
        c = etree.SubElement(gs, f"{{{A_NS}}}srgbClr", val=_hex(col))
        etree.SubElement(c, f"{{{A_NS}}}alpha", val=str(int(round(alpha * 100000))))
    etree.SubElement(grad, f"{{{A_NS}}}lin", ang=str(int(it.get("angle", 90) * 60000)), scaled="0")
    geom = spPr.find(f"{{{A_NS}}}prstGeom")
    geom.addnext(grad)
    return sh


def _text(slide, prs, it, default_font):
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Pt
    sh = slide.shapes.add_textbox(*_emu(prs, it["box"]))
    tf = sh.text_frame
    tf.word_wrap = True
    tf.auto_size = None
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = getattr(MSO_ANCHOR, ANCHOR[it.get("anchor", "t")])
    paras = it["text"] if isinstance(it["text"], list) else [it["text"]]
    for k, p in enumerate(paras):
        p = p if isinstance(p, dict) else {"text": p}
        para = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
        para.alignment = getattr(PP_ALIGN, ALIGN[p.get("align", it.get("align", "l"))])
        if p.get("space_before", it.get("space_before")):
            para.space_before = Pt(p.get("space_before", it.get("space_before")))
        if it.get("spacing"):
            para.line_spacing = it["spacing"]
        run = para.add_run()
        run.text = p["text"]
        f = run.font
        f.name = p.get("font", it.get("font", default_font))
        f.size = Pt(p.get("size", it.get("size", 24)))
        f.bold = bool(p.get("bold", it.get("bold", False)))
        f.italic = bool(p.get("italic", it.get("italic", False)))
        f.color.rgb = RGBColor.from_string(_hex(p.get("color", it.get("color", "#FFFFFF"))))
    return sh


def _poster(video, which, out_dir):
    """First or last frame of ``video`` as a JPEG, via ffmpeg."""
    out = Path(out_dir) / (Path(video).stem + f"-{which}.jpg")
    if which == "first":
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(out)]
    else:
        cmd = ["ffmpeg", "-v", "error", "-y", "-sseof", "-0.2", "-i", str(video), "-update", "1", "-q:v", "2", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(f"ffmpeg could not pull the {which} frame of {video}: {r.stderr.strip()[-300:]}")
    return out


def _duration_ms(video):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                       capture_output=True, text=True)
    try:
        return int(float(r.stdout.strip()) * 1000)
    except ValueError:
        raise RuntimeError(f"ffprobe could not read the duration of {video}: {r.stderr.strip()[-300:]}") from None


def _cn(el, tag, **attrs):
    return etree.SubElement(el, f"{{{P_NS}}}{tag}", **attrs)


def _cmd_par(parent, ids, node_type, spid, dur):
    """One "play this media" effect: par > cTn(mediacall) > cmd playFrom(0.0)."""
    par = _cn(parent, "par")
    ctn = _cn(par, "cTn", id=str(next(ids)), presetID="1", presetClass="mediacall", presetSubtype="0",
              fill="hold", nodeType=node_type)
    _cn(_cn(ctn, "stCondLst"), "cond", delay="0")
    cmd = _cn(_cn(ctn, "childTnLst"), "cmd", type="call", cmd="playFrom(0.0)")
    bh = _cn(cmd, "cBhvr")
    _cn(bh, "cTn", id=str(next(ids)), dur=str(dur), fill="hold")
    _cn(_cn(bh, "tgtEl"), "spTgt", spid=str(spid))
    return par


def _timing(slide, clips):
    """Replace python-pptx's click-to-play timing. ``clips`` = [{spid, dur, start, mute, fullscreen,
    loop}]. "auto" clips go in the main sequence ("Start: Automatically"); "click" clips get their own
    interactive sequence triggered by a click on the clip itself."""
    sld = slide._element
    for old in sld.findall(f"{{{P_NS}}}timing"):
        sld.remove(old)
    ids = iter(range(1, 10000))
    timing = etree.Element(f"{{{P_NS}}}timing", nsmap={"p": P_NS})
    root = _cn(_cn(_cn(timing, "tnLst"), "par"), "cTn", id=str(next(ids)), dur="indefinite", restart="never",
               nodeType="tmRoot")
    kids = _cn(root, "childTnLst")
    seq = _cn(kids, "seq", concurrent="1", nextAc="seek")
    main = _cn(seq, "cTn", id=str(next(ids)), dur="indefinite", nodeType="mainSeq")
    main_kids = _cn(main, "childTnLst")
    autos = [c for c in clips if c["start"] == "auto"]
    if autos:
        outer = _cn(main_kids, "par")
        octn = _cn(outer, "cTn", id=str(next(ids)), fill="hold")
        conds = _cn(octn, "stCondLst")
        _cn(conds, "cond", delay="indefinite")
        _cn(_cn(conds, "cond", evt="onBegin", delay="0"), "tn", val="2")
        inner = _cn(_cn(octn, "childTnLst"), "par")
        ictn = _cn(inner, "cTn", id=str(next(ids)), fill="hold")
        _cn(_cn(ictn, "stCondLst"), "cond", delay="0")
        ikids = _cn(ictn, "childTnLst")
        for n, c in enumerate(autos):
            _cmd_par(ikids, ids, "afterEffect" if n == 0 else "withEffect", c["spid"], c["dur"])
    prev = _cn(seq, "prevCondLst")
    _cn(_cn(_cn(prev, "cond", evt="onPrev", delay="0"), "tgtEl"), "sldTgt")
    nxt = _cn(seq, "nextCondLst")
    _cn(_cn(_cn(nxt, "cond", evt="onNext", delay="0"), "tgtEl"), "sldTgt")
    for c in [c for c in clips if c["start"] == "click"]:
        iseq = _cn(kids, "seq", concurrent="1", nextAc="seek")
        ictn = _cn(iseq, "cTn", id=str(next(ids)), restart="whenNotActive", fill="hold",
                   evtFilter="cancelBubble", nodeType="interactiveSeq")
        trig = _cn(_cn(ictn, "stCondLst"), "cond", evt="onClick", delay="0")
        _cn(_cn(trig, "tgtEl"), "spTgt", spid=str(c["spid"]))
        _cn(_cn(ictn, "endSync", evt="end", delay="0"), "rtn", val="all")
        outer = _cn(_cn(ictn, "childTnLst"), "par")
        octn = _cn(outer, "cTn", id=str(next(ids)), fill="hold")
        _cn(_cn(octn, "stCondLst"), "cond", delay="indefinite")
        mid = _cn(_cn(octn, "childTnLst"), "par")
        mctn = _cn(mid, "cTn", id=str(next(ids)), fill="hold")
        _cn(_cn(mctn, "stCondLst"), "cond", delay="0")
        _cmd_par(_cn(mctn, "childTnLst"), ids, "clickEffect", c["spid"], c["dur"])
        nx = _cn(iseq, "nextCondLst")
        _cn(_cn(_cn(nx, "cond", evt="onNext", delay="0"), "tgtEl"), "spTgt", spid=str(c["spid"]))
    for c in clips:
        vattrs = {"fullScrn": "1"} if c.get("fullscreen") else {}
        vid = _cn(kids, "video", **vattrs)
        mattrs = {"vol": "0" if c.get("mute") else "80000"}
        if c.get("mute"):
            mattrs["mute"] = "1"
        node = _cn(vid, "cMediaNode", **mattrs)
        cattrs = {"repeatCount": "indefinite"} if c.get("loop") else {}
        ctn = _cn(node, "cTn", id=str(next(ids)), fill="hold", display="0", **cattrs)
        _cn(_cn(ctn, "stCondLst"), "cond", delay="indefinite")
        _cn(_cn(node, "tgtEl"), "spTgt", spid=str(c["spid"]))
    after = sld.find(f"{{{P_NS}}}transition")
    if after is None:
        after = sld.find(f"{{{P_NS}}}clrMapOvr")
    if after is not None:
        after.addnext(timing)
    else:
        sld.append(timing)


def _button(slide, prs, it, target, default_font):
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Pt
    sh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, *_emu(prs, it["box"]))
    sh.adjustments[0] = it.get("radius", 0.3)
    sh.fill.solid()
    sh.fill.fore_color.rgb = RGBColor.from_string(_hex(it.get("fill", "#0E7C86")))
    if it.get("active"):
        sh.line.color.rgb = RGBColor(255, 255, 255)
        sh.line.width = Pt(2)
    else:
        _set_alpha(sh._element.spPr, 0.55)
        _no_line(sh)
    sh.shadow.inherit = False
    tf = sh.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    para = tf.paragraphs[0]
    para.alignment = PP_ALIGN.CENTER
    run = para.add_run()
    run.text = it["text"]
    f = run.font
    f.name = it.get("font", default_font)
    f.size = Pt(it.get("size", 16))
    f.bold = bool(it.get("bold", True))
    f.color.rgb = RGBColor.from_string(_hex(it.get("color", "#FFFFFF")))
    sh.click_action.target_slide = target
    return sh


def _fade(slide):
    sld = slide._element
    tr = etree.Element(f"{{{P_NS}}}transition", spd="med")
    etree.SubElement(tr, f"{{{P_NS}}}fade")
    clr = sld.find(f"{{{P_NS}}}clrMapOvr")
    if clr is not None:  # schema order: cSld, clrMapOvr, transition, timing
        clr.addnext(tr)
    else:
        sld.append(tr)


def build(spec, out, base="."):
    """Write ``out`` from ``spec``; returns the slide count. Raises before writing on a bad spec."""
    try:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.util import Inches
    except ImportError as exc:
        raise RuntimeError("pptxdeck needs python-pptx: pip install python-pptx") from exc
    n = validate(spec, base)
    w_in, h_in = spec.get("size", [13.333, 7.5])
    font = spec.get("font", "Arial")
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(w_in), Inches(h_in)
    blank = prs.slide_layouts[6]
    with tempfile.TemporaryDirectory() as tmp:
        made = [prs.slides.add_slide(blank) for _ in spec["slides"]]  # all exist before buttons link to them
        by_id = {s["id"]: sl for s, sl in zip(spec["slides"], made) if s.get("id")}
        for s, slide in zip(spec["slides"], made):
            if s.get("hidden"):
                slide._element.set("show", "0")
            if s.get("transition", spec.get("transition")) == "fade":
                _fade(slide)  # before the video: schema order is transition, then timing
            bg = s.get("bg")
            if bg is not None and _is_colour(bg):
                fill = slide.background.fill
                fill.solid()
                fill.fore_color.rgb = RGBColor.from_string(_hex(bg))
            elif bg is not None:
                p = _path(base, bg, "bg")
                pic = slide.shapes.add_picture(str(p), 0, 0, width=prs.slide_width, height=prs.slide_height)
                _cover(pic, p, prs.slide_width, prs.slide_height)
            clips = []
            for v in _videos(s):
                src = _path(base, v["src"], "video")
                poster = v.get("poster", "first")
                poster = _poster(src, poster, tmp) if poster in ("first", "last") else _path(base, poster, "poster")
                x, y, w, h = _emu(prs, _box(v, "video"))
                mv = slide.shapes.add_movie(str(src), x, y, w, h, poster_frame_image=str(poster), mime_type="video/mp4")
                clips.append({"spid": mv.shape_id, "dur": _duration_ms(src), "start": v.get("start", "auto"),
                              "mute": bool(v.get("mute")), "fullscreen": bool(v.get("fullscreen")),
                              "loop": bool(v.get("loop"))})
            if clips:
                _timing(slide, clips)
            for it in s.get("items") or []:
                t = it["type"]
                if t == "rect":
                    _rect(slide, prs, it)
                elif t == "gradient":
                    _gradient(slide, prs, it)
                elif t == "image":
                    _image(slide, prs, _path(base, it["src"], "image"), it)
                elif t == "button":
                    _button(slide, prs, it, by_id[it["link"]], font)
                else:
                    _text(slide, prs, it, font)
            if s.get("notes") and not spec.get("notes_out"):
                slide.notes_slide.notes_text_frame.text = s["notes"]
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out))
    if spec.get("notes_out"):
        _write_notes(spec, Path(base) / spec["notes_out"])
    return n


def _write_notes(spec, path):
    """Speaker notes as a Markdown file beside the deck. Keynote refuses ("file format is invalid")
    a pptx whose slides carry python-pptx notes pages, so a deck that must open in Keynote keeps
    its notes here instead."""
    lines = ["# Catatan pembicara", ""]
    for i, s in enumerate(spec["slides"], 1):
        if s.get("notes"):
            lines += [f"## Slide {i}", "", s["notes"], ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))


def build_file(spec_path, out):
    spec_path = Path(spec_path)
    return build(json.loads(spec_path.read_text()), out, base=spec_path.parent)
