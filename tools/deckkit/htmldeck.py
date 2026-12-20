"""Slide spec (JSON, the same format as ``pptxdeck``) -> a self-contained HTML5 deck folder.

Why: PowerPoint is not always installed, and Keynote drops slide-jump links and click/full-screen
video timing when it imports a pptx. A browser plays all of it the same way everywhere, offline.

    deckkit html-build spec.json OUT_DIR   ->  OUT_DIR/index.html + OUT_DIR/assets/*

Behaviour mirrors the pptx:
- Arrow right / space / page down / click on empty slide area -> next slide that is not ``hidden``.
  Arrow left / page up -> previous visible slide. From a hidden slide, "next" is the first visible
  slide after it, exactly like a slide show skipping hidden slides.
- ``button`` items jump to the slide with that ``id`` (hidden slides included).
  Arrow down / up -> the next / previous jump button on the current slide (the one marked
  ``active`` is the starting point; on a hub with none active, down = first, up = last).
- ``videos`` with ``start: auto`` play when their slide opens; ``start: click`` play on click;
  ``loop_from: SECONDS`` (HTML only) plays once, then repeats only from that second (intro once,
  seamless tail forever);
  ``fullscreen: true`` plays full screen and leaves full screen when the clip ends.
- ``F`` toggles full screen for the whole deck. ``Home`` goes to the first slide.

HTML-only items (``pptx-build`` does not know them; they are checked here and left out of the
shared ``pptxdeck.validate`` pass):
- ``{"type": "embed", "src": URL-or-local-html, "box": [...]}`` -> an iframe that loads only when
  its slide opens (a live app should not log in or poll while the audience is on slide 1). A local
  ``src`` copies the file's whole folder into ``assets/`` so its own relative links keep working.
- ``button`` with ``url`` instead of ``link`` -> opens the URL in a new browser tab, for an app that
  refuses to be framed (``X-Frame-Options: DENY``/``SAMEORIGIN``).
  ``"passive": true`` makes it a decorative animated layer (e.g. an animated cover): clicks and
  keys pass through to the deck, and it restarts every time its slide opens.
Keys pressed inside an embedded app go to that app; click the deck outside the frame to page on.
- Spec ``"favicon": "path.png"`` -> copied into ``assets/`` and set as the browser tab icon.
Speaker notes are not shown (use ``notes_out`` for a notes file).
"""
import html
import json
import shutil
import tempfile
from pathlib import Path

from . import pptxdeck

PT_PER_SLIDE_H = 540  # 7.5 in * 72 pt: text "size" in pt becomes a fraction of the slide height


def _asset(base, src, assets, out_dir, used):
    """Copy a file into OUT/assets once; return its relative URL."""
    p = pptxdeck._path(base, src, "asset")
    key = str(p.resolve())
    if key not in used:
        name = p.name
        stem, suf, n = p.stem, p.suffix, 1
        while (assets / name).exists():
            n += 1
            name = f"{stem}-{n}{suf}"
        shutil.copy2(p, assets / name)
        used[key] = f"assets/{name}"
    return used[key]


def _pct(box):
    x, y, w, h = box
    return f"left:{x * 100:.4f}%;top:{y * 100:.4f}%;width:{w * 100:.4f}%;height:{h * 100:.4f}%"


def _rgba(hexcol, alpha=1.0):
    h = pptxdeck._hex(hexcol)
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{alpha})"


def _text(it, font):
    paras = it["text"] if isinstance(it["text"], list) else [it["text"]]
    size = it.get("size", 28)
    out = []
    for p in paras:
        p = p if isinstance(p, dict) else {"text": p}
        st = f"font-size:{p.get('size', size) / PT_PER_SLIDE_H:.5f}em"
        out.append(f'<p style="{st}">{html.escape(p["text"])}</p>')
    just = {"t": "flex-start", "m": "center", "b": "flex-end"}[it.get("anchor", "t")]
    style = (f"{_pct(it['box'])};color:{_rgba(it.get('color', '#FFFFFF'))};"
             f"font-family:'{it.get('font', font)}',sans-serif;font-weight:{700 if it.get('bold') else 400};"
             f"text-align:{ {'l': 'left', 'c': 'center', 'r': 'right'}[it.get('align', 'l')]};"
             f"justify-content:{just};line-height:{it.get('spacing', 1.0) * 1.15}")
    return f'<div class="tx" style="{style}">{"".join(out)}</div>'


def _is_url(src):
    return isinstance(src, str) and src.startswith(("http://", "https://"))


def _split_html_only(spec):
    """Check the HTML-only items; return a copy of the spec without them for ``pptxdeck.validate``."""
    clean = json.loads(json.dumps(spec))
    for i, s in enumerate(clean.get("slides") or [], 1):
        keep = []
        for j, it in enumerate(s.get("items") or [], 1):
            w = f"slide {i} item {j}"
            if it.get("type") == "embed":
                if not isinstance(it.get("src"), str) or not it["src"]:
                    raise ValueError(f"{w}: embed needs src (an http(s) URL or a local html file)")
                pptxdeck._box(it, w)
                continue
            if it.get("type") == "button" and "url" in it:
                if not _is_url(it["url"]):
                    raise ValueError(f"{w}: button url must start with http:// or https://, got {it['url']!r}")
                if "link" in it:
                    raise ValueError(f"{w}: button takes link OR url, not both")
                if not it.get("text"):
                    raise ValueError(f"{w}: button needs text")
                continue
            keep.append(it)
        if "items" in s:
            s["items"] = keep
    return clean


def _skip_deck_output(out_dir, assets):
    """copytree ``ignore``: never copy OUT_DIR, its assets/ or the build folder into an embed.

    A local embed copies its whole folder. When that folder holds OUT_DIR (mockup.html beside
    spec.json, OUT_DIR next to them) the copy would land inside its own source and recurse until
    the path is too long; when it IS OUT_DIR it would drag the deck's previous assets along.
    """
    skip = {Path(out_dir).resolve(), (Path(out_dir) / "assets").resolve(), Path(assets).resolve()}

    def ignore(folder, names):
        return [n for n in names if (Path(folder) / n).resolve() in skip]
    return ignore


def _embed(it, base, assets, used, out_dir):
    if _is_url(it["src"]):
        url = it["src"]
    else:
        f = pptxdeck._path(base, it["src"], "embed")
        used[str(f.parent.resolve())] = None  # a source folder too: build() checks it is not in OUT/assets
        dest = assets / f"embed-{f.parent.name}"
        n = 1
        while dest.exists():
            n += 1
            dest = assets / f"embed-{f.parent.name}-{n}"
        shutil.copytree(f.parent, dest, ignore=_skip_deck_output(out_dir, assets))
        url = f"assets/{dest.name}/{f.name}"
    passive = (' tabindex="-1" data-replay="1"', ";pointer-events:none") if it.get("passive") else ("", "")
    return (f'<iframe class="ab em" data-src="{html.escape(url)}" style="{_pct(it["box"])}{passive[1]}"{passive[0]} '
            f'title="{html.escape(it.get("title", "aplikasi"))}" '
            f'allow="fullscreen; geolocation; clipboard-write" loading="eager"></iframe>')


def _items(s, base, assets, out_dir, used, font):
    out = []
    for it in s.get("items") or []:
        t = it["type"]
        if t == "rect":
            out.append(f'<div class="ab" style="{_pct(it["box"])};background:'
                       f'{_rgba(it.get("fill", "#000000"), it.get("alpha", 1.0))}"></div>')
        elif t == "gradient":
            stops = ",".join(f"{_rgba(c, a)} {o * 100:.1f}%" for o, c, a in it["stops"])
            out.append(f'<div class="ab" style="{_pct(it["box"])};background:linear-gradient('
                       f'{it.get("angle", 90)}deg,{stops})"></div>')
        elif t == "image":
            url = _asset(base, it["src"], assets, out_dir, used)
            out.append(f'<img class="ab" src="{url}" style="{_pct(it["box"])};object-fit:'
                       f'{it.get("fit", "cover")}" alt="">')
        elif t == "text":
            out.append(_text(it, font))
        elif t == "embed":
            out.append(_embed(it, base, assets, used, out_dir))
        elif t == "button":
            active = it.get("active", False)
            bg = _rgba(it.get("fill", "#0E7C86"))  # the fill as given, as in the pptx (no fade)
            style = (f"{_pct(it['box'])};background:{bg};color:{_rgba(it.get('color', '#FFFFFF'))};"
                     f"font-size:{it.get('size', 16) / PT_PER_SLIDE_H:.5f}em;"
                     f"font-weight:{700 if it.get('bold', True) else 400};"
                     # radius is a fraction of the button height; em here is the button's own font size
                     f"border-radius:{it.get('radius', 0.3) * it['box'][3] * PT_PER_SLIDE_H / it.get('size', 16):.4f}em;"
                     f"font-family:'{it.get('font', font)}',sans-serif;"
                     f"box-shadow:{'0 0 0 0.25em #fff inset' if active else 'none'}")
            target = (f'data-url="{html.escape(it["url"])}"' if "url" in it
                      else f'data-link="{html.escape(it["link"])}"')
            out.append(f'<button class="ab bt{" on" if active else ""}" {target} '
                       f'style="{style}">{html.escape(it["text"])}</button>')
    return out


def _video(v, base, assets, out_dir, used, posters):
    url = _asset(base, v["src"], assets, out_dir, used)
    poster = v.get("poster", "first")
    if poster in ("first", "last"):
        src = pptxdeck._path(base, v["src"], "video")
        key = (str(src), poster)
        if key not in posters:
            img = pptxdeck._poster(src, poster, out_dir)  # ffmpeg frame, as in the pptx
            posters[key] = _asset(out_dir, img, assets, out_dir, used)
            Path(img).unlink(missing_ok=True)
        purl = posters[key]
    else:
        purl = _asset(base, poster, assets, out_dir, used)
    start = v.get("start", "auto")
    lf = f'data-loop-from="{v["loop_from"]:g}" ' if "loop_from" in v else ""
    attrs = (f'data-start="{start}" data-full="{1 if v.get("fullscreen") else 0}" {lf}'
             f'{"muted " if v.get("mute") else ""}{"loop " if v.get("loop") and not lf else ""}')
    return (f'<video class="ab" src="{url}" poster="{purl}" preload="auto" playsinline {attrs}'
            f'style="{_pct(v["box"])}"></video>')


JS = r"""
const S=[...document.querySelectorAll('.sl')], byId={};
S.forEach((s,i)=>{if(s.dataset.id)byId[s.dataset.id]=i});
let cur=-1;
function show(i){
  if(i<0||i>=S.length||i===cur)return;
  const prev=S[cur];
  if(prev){prev.classList.remove('cur');prev.querySelectorAll('video').forEach(v=>{v.pause();v.currentTime=0})}
  const s=S[i]; s.classList.toggle('fade', s.dataset.tr==='fade'); s.classList.add('cur'); cur=i;
  s.querySelectorAll('iframe[data-src]').forEach(f=>{if(!f.src||f.dataset.replay)f.src=f.dataset.src});
  s.querySelectorAll('video[data-start=auto]').forEach(v=>{v.currentTime=0;v.play().catch(()=>{v.muted=true;v.play()})});
  history.replaceState(null,'','#'+(s.dataset.id||i+1)); document.body.dataset.cur=s.dataset.id||String(i+1);
}
function step(d){let i=cur+d; while(i>=0&&i<S.length&&S[i].dataset.hidden==='1')i+=d; show(i)}
function pick(d){const bs=[...S[cur].querySelectorAll('.bt[data-link]')]; if(!bs.length)return false;
  const k=bs.findIndex(b=>b.classList.contains('on')), n=k<0?(d>0?0:bs.length-1):k+d;
  if(n>=0&&n<bs.length&&bs[n].dataset.link in byId)show(byId[bs[n].dataset.link]); return true}
document.addEventListener('keydown',e=>{
  if(['ArrowRight','PageDown',' ','Enter'].includes(e.key)){e.preventDefault();step(1)}
  else if(['ArrowLeft','PageUp','Backspace'].includes(e.key)){e.preventDefault();step(-1)}
  else if(e.key==='ArrowDown'||e.key==='ArrowUp'){if(pick(e.key==='ArrowDown'?1:-1))e.preventDefault()}
  else if(e.key==='Home')show(0);
  else if(e.key==='f'||e.key==='F'){document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen()}
});
document.addEventListener('click',e=>{
  const b=e.target.closest('.bt'); if(b){e.stopPropagation(); if(b.dataset.url){window.open(b.dataset.url,'_blank','noopener');return}
    if(b.dataset.link in byId)show(byId[b.dataset.link]); return}
  const v=e.target.closest('video');
  if(v&&v.dataset.start==='click'){ if(v.dataset.full==='1'){v.requestFullscreen&&v.requestFullscreen(); v.onended=()=>document.fullscreenElement&&document.exitFullscreen()}
    v.paused?v.play():v.pause(); return }
  if(e.target.closest('#stage'))step(1);
});
// loop_from: setelah selesai, putar ulang dari detik itu saja (intro tidak diulang)
document.querySelectorAll('video[data-loop-from]').forEach(v=>v.addEventListener('ended',()=>{
  if(v.closest('.sl.cur')){v.currentTime=+v.dataset.loopFrom;v.play()}}));
function fit(){const st=document.getElementById('stage'), W=innerWidth, H=innerHeight, r=W/H>16/9;
  const w=r?H*16/9:W, h=r?H:W*9/16; Object.assign(st.style,{width:w+'px',height:h+'px',fontSize:h+'px'})}
addEventListener('resize',fit); fit();
const h=decodeURIComponent(location.hash.slice(1)); show(h in byId?byId[h]:(+h>0?+h-1:0));
document.body.dataset.ready='1';
"""

CSS = """
*{box-sizing:border-box;margin:0;padding:0}
html,body{height:100%;background:#000;overflow:hidden}
body{display:flex;align-items:center;justify-content:center}
#stage{position:relative;overflow:hidden}
.sl{position:absolute;inset:0;visibility:hidden;background-size:cover;background-position:center}
.sl.cur{visibility:visible}.sl.cur.fade{animation:fd .35s ease}
@keyframes fd{from{opacity:0}to{opacity:1}}
.ab{position:absolute;display:block}
.tx{position:absolute;display:flex;flex-direction:column;white-space:pre-wrap}
.bt{border:0;cursor:pointer;padding:0 .6em;text-align:left;display:flex;align-items:center}
.bt:hover{filter:brightness(1.15)}
.em{border:0;background:#fff;border-radius:.012em;box-shadow:0 .01em .04em rgba(0,0,0,.25)}
video{object-fit:contain;background:transparent}video[data-start=click]{cursor:pointer}
"""


def build(spec, out_dir, base="."):
    pptxdeck.validate(_split_html_only(spec), base)
    for i, s in enumerate(spec["slides"], 1):
        for v in pptxdeck._videos(s):
            lf = v.get("loop_from")
            if lf is not None and (isinstance(lf, bool) or not isinstance(lf, (int, float)) or lf < 0):
                raise ValueError(f"slide {i}: video loop_from must be seconds >= 0, got {lf!r}")
    # A local embed is left out of the shared validate pass, so check it here, before anything is written.
    for s in spec["slides"]:
        for it in s.get("items") or []:
            if it.get("type") == "embed" and not _is_url(it["src"]):
                pptxdeck._path(base, it["src"], "embed")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # Build into a fresh folder and swap it in only when everything worked: a failed build keeps the
    # previous deck whole, and a source that lives in OUT/assets is still there while it is copied.
    assets = Path(tempfile.mkdtemp(prefix=".assets-", dir=out_dir))
    try:
        n = _build_into(spec, out_dir, base, assets)
    except BaseException:
        shutil.rmtree(assets, ignore_errors=True)
        raise
    return n


def _build_into(spec, out_dir, base, assets):
    final = out_dir / "assets"
    font = spec.get("font", "Arial")
    used, posters, slides = {}, {}, []
    icon = (f'<link rel="icon" href="{_asset(base, spec["favicon"], assets, out_dir, used)}">'
            if spec.get("favicon") else "")
    for i, s in enumerate(spec["slides"], 1):
        bg = s.get("bg", "#000000")
        bgcss = (f"background-color:{_rgba(bg)}" if pptxdeck._is_colour(bg)
                 else f"background-image:url('{_asset(base, bg, assets, out_dir, used)}')")
        tr = s.get("transition", spec.get("transition", "fade")) or "fade"
        parts = [_video(v, base, assets, out_dir, used, posters) for v in pptxdeck._videos(s)]
        parts += _items(s, base, assets, out_dir, used, font)
        slides.append(f'<section class="sl" data-id="{html.escape(s.get("id") or "")}" '
                      f'data-hidden="{1 if s.get("hidden") else 0}" data-tr="{tr}" style="{bgcss}">'
                      + "".join(parts) + "</section>")
    title = html.escape(spec.get("title", "Deck"))
    doc = (f'<!DOCTYPE html><html lang="id"><head><meta charset="utf-8"><title>{title}</title>{icon}'
           f'<meta name="viewport" content="width=device-width,initial-scale=1"><style>{CSS}</style></head>'
           f'<body><div id="stage">{"".join(slides)}</div><script>{JS}</script></body></html>')
    if final.exists():
        old = final.resolve()
        inside = sorted(k for k in used if Path(k).is_relative_to(old))
        if inside:
            raise ValueError(f"OUT_DIR/assets is rebuilt from scratch, but the spec reads its own files from "
                             f"there ({inside[0]}); pick another OUT_DIR or move those files out of {final}")
        shutil.rmtree(final)
    assets.rename(final)
    (out_dir / "index.html").write_text(doc, encoding="utf-8")
    return len(spec["slides"])


def build_file(spec_path, out_dir):
    spec_path = Path(spec_path)
    return build(json.loads(spec_path.read_text()), out_dir, base=spec_path.parent)
