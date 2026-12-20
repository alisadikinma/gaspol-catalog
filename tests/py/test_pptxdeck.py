import json
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

try:
    from PIL import Image
    import pptx as _pptx  # noqa: F401
except ImportError:
    raise unittest.SkipTest("needs Pillow + python-pptx: use the gaspol-video venv python")

from tools.deckkit import pptxdeck

HAVE_FFMPEG = shutil.which("ffmpeg") is not None


def _img(path, size=(320, 180), colour=(30, 60, 90)):
    Image.new("RGB", size, colour).save(path)
    return path


def _mp4(path, seconds=1):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=blue:s=160x90:d={seconds}",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def _slide_xml(out, n=1):
    return zipfile.ZipFile(out).read(f"ppt/slides/slide{n}.xml").decode()


class BuildTest(unittest.TestCase):
    def test_background_cover_text_rect_and_notes(self):
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            _img(t / "bg.jpg", size=(400, 300))  # 4:3 on a 16:9 slide -> cropped top and bottom
            spec = {"transition": "fade", "font": "Arial", "slides": [
                {"bg": "bg.jpg", "notes": "Ucapan satu",
                 "items": [
                     {"type": "rect", "box": [0, 0, 1, 0.3], "fill": "#071224", "alpha": 0.55},
                     {"type": "text", "box": [0.05, 0.05, 0.9, 0.2], "size": 32, "bold": True,
                      "color": "#E2C877", "align": "c", "text": ["Judul besar", {"text": "sub", "size": 18}]},
                 ]},
                {"bg": "#0C2340", "items": []},
            ]}
            out = t / "o.pptx"
            self.assertEqual(pptxdeck.build(spec, out, base=t), 2)
            prs = Presentation(str(out))
            pic = prs.slides[0].shapes[0]
            self.assertEqual((pic.width, pic.height), (prs.slide_width, prs.slide_height))
            self.assertGreater(pic.crop_top, 0.05)
            self.assertAlmostEqual(pic.crop_top, pic.crop_bottom, places=3)
            tf = prs.slides[0].shapes[2].text_frame
            self.assertEqual(tf.paragraphs[0].runs[0].text, "Judul besar")
            self.assertEqual(tf.paragraphs[0].runs[0].font.size.pt, 32)
            self.assertTrue(tf.paragraphs[0].runs[0].font.bold)
            self.assertEqual(str(tf.paragraphs[0].runs[0].font.color.rgb), "E2C877")
            self.assertEqual(tf.paragraphs[1].runs[0].font.size.pt, 18)
            self.assertEqual(prs.slides[0].notes_slide.notes_text_frame.text, "Ucapan satu")
            xml = _slide_xml(out)
            self.assertIn('<a:alpha val="55000"/>', xml)
            self.assertIn("<p:fade", xml)
            self.assertIn('val="0C2340"', _slide_xml(out, 2))

    def test_image_cover_and_contain_keep_aspect(self):
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            _img(t / "wide.png", size=(400, 100))
            spec = {"slides": [{"bg": "#FFFFFF", "items": [
                {"type": "image", "src": "wide.png", "box": [0, 0, 0.5, 0.5]},
                {"type": "image", "src": "wide.png", "box": [0.5, 0.5, 0.5, 0.5], "fit": "contain"}]}]}
            out = t / "o.pptx"
            pptxdeck.build(spec, out, base=t)
            prs = Presentation(str(out))
            cover, contain = list(prs.slides[0].shapes)
            self.assertGreater(cover.crop_left, 0.1)
            self.assertEqual(cover.width, prs.slide_width // 2)
            self.assertAlmostEqual(contain.width / contain.height, 4.0, places=2)
            self.assertEqual(contain.width, prs.slide_width // 2)
            self.assertGreater(contain.top, prs.slide_height // 2)  # centred vertically in its box
            with self.assertRaises(ValueError):
                pptxdeck.build({"slides": [{"items": [{"type": "image", "src": "wide.png", "box": [0, 0, 1, 1], "fit": "fill"}]}]}, out, base=t)

    def test_notes_out_keeps_notes_out_of_the_pptx(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            spec = {"notes_out": "ucapan.md", "slides": [{"bg": "#000000", "notes": "Kalimat pembuka"}, {"bg": "#FFFFFF"}]}
            out = t / "o.pptx"
            pptxdeck.build(spec, out, base=t)
            self.assertFalse([n for n in zipfile.ZipFile(out).namelist() if "notesSlide" in n])
            md = (t / "ucapan.md").read_text()
            self.assertIn("## Slide 1", md)
            self.assertIn("Kalimat pembuka", md)
            self.assertNotIn("## Slide 2", md)

    def test_errors_before_writing(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            out = t / "o.pptx"
            with self.assertRaises(FileNotFoundError):
                pptxdeck.build({"slides": [{"bg": "missing.jpg"}]}, out, base=t)
            with self.assertRaises(ValueError):
                pptxdeck.build({"slides": [{"bg": "#000000", "items": [{"type": "circle", "box": [0, 0, 1, 1]}]}]}, out, base=t)
            with self.assertRaises(ValueError):
                pptxdeck.build({"slides": [{"bg": "#000000", "items": [{"type": "rect", "box": [0.5, 0, 0.6, 1]}]}]}, out, base=t)
            with self.assertRaises(ValueError):
                pptxdeck.build({"slides": []}, out, base=t)
            self.assertFalse(out.exists())


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg not on PATH")
class VideoTest(unittest.TestCase):
    def test_video_autoplays_with_poster(self):
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            _mp4(t / "c.mp4")
            spec = {"slides": [{"bg": "#000000", "video": {"src": "c.mp4"},
                                "items": [{"type": "text", "box": [0.1, 0.1, 0.8, 0.2], "text": "di atas video"}]}]}
            out = t / "o.pptx"
            pptxdeck.build(spec, out, base=t)
            names = zipfile.ZipFile(out).namelist()
            self.assertTrue(any(n.startswith("ppt/media/") and n.endswith(".mp4") for n in names), names)
            xml = _slide_xml(out)
            movie = [s for s in Presentation(str(out)).slides[0].shapes if s.shape_type == 16 or "Movie" in type(s).__name__]
            self.assertEqual(len(movie), 1)
            spid = movie[0].shape_id
            self.assertIn('presetClass="mediacall"', xml)
            self.assertIn('nodeType="afterEffect"', xml)
            self.assertIn('cmd="playFrom(0.0)"', xml)
            self.assertIn(f'<p:spTgt spid="{spid}"/>', xml)
            self.assertNotIn('nodeType="clickEffect"', xml)
            self.assertIn('<p:cMediaNode vol="80000">', xml)
            # text box sits above the movie in z-order
            ids = [s.shape_id for s in Presentation(str(out)).slides[0].shapes]
            text_id = [s.shape_id for s in Presentation(str(out)).slides[0].shapes
                       if s.has_text_frame and s.text_frame.text == "di atas video"][0]
            self.assertLess(ids.index(spid), ids.index(text_id))

    def test_poster_last_frame_and_cli(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            _mp4(t / "c.mp4", seconds=2)
            spec = {"slides": [{"bg": "#000000", "video": {"src": "c.mp4", "poster": "last", "mute": True}}]}
            (t / "spec.json").write_text(json.dumps(spec))
            from tools.deckkit.__main__ import main
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                rc = main(["pptx-build", str(t / "spec.json"), str(t / "o.pptx")])
            self.assertEqual(rc, 0)
            self.assertIn('<p:cMediaNode vol="0" mute="1">', _slide_xml(t / "o.pptx"))


LEGACY_AUTOPLAY = (
    '<p:timing xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:tnLst><p:par>'
    '<p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>'
    '<p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst>'
    '<p:par><p:cTn id="3" fill="hold"><p:stCondLst><p:cond delay="indefinite"/><p:cond evt="onBegin" delay="0">'
    '<p:tn val="2"/></p:cond></p:stCondLst><p:childTnLst>'
    '<p:par><p:cTn id="4" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
    '<p:par><p:cTn id="5" presetID="1" presetClass="mediacall" presetSubtype="0" fill="hold" nodeType="afterEffect">'
    '<p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
    '<p:cmd type="call" cmd="playFrom(0.0)"><p:cBhvr><p:cTn id="6" dur="{dur}" fill="hold"/>'
    '<p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl></p:cBhvr></p:cmd>'
    '</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par>'
    '</p:childTnLst></p:cTn><p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond>'
    '</p:prevCondLst><p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond>'
    '</p:nextCondLst></p:seq>'
    '<p:video><p:cMediaNode vol="80000"><p:cTn id="7" fill="hold" display="0"><p:stCondLst><p:cond delay="indefinite"/>'
    '</p:stCondLst></p:cTn><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl></p:cMediaNode></p:video>'
    '</p:childTnLst></p:cTn></p:par></p:tnLst></p:timing>')

NS = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}


def _xp(el, path):
    from lxml import etree
    if not type(el).__module__.startswith("lxml.etree"):  # python-pptx's own element class has its own xpath()
        el = etree.fromstring(etree.tostring(el))
    return el.xpath(path, namespaces=NS)


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg not on PATH")
class InteractiveTest(unittest.TestCase):
    def _hub_spec(self, t):
        _mp4(t / "a.mp4")
        _mp4(t / "b.mp4")
        _mp4(t / "c.mp4")
        _img(t / "bg.jpg")

        def buttons(active):
            return [{"type": "button", "box": [0.05 + 0.2 * i, 0.9, 0.18, 0.07], "text": lab, "link": ident,
                     "fill": "#0E7C86", "color": "#FFFFFF", "size": 16, "bold": True, "radius": 0.3,
                     "active": ident == active}
                    for i, (lab, ident) in enumerate([("Solar", "irn-solar"), ("Peta", "irn-map"), ("AI", "irn-ai")])]
        slides = [{"id": "irn-hub", "bg": "bg.jpg", "items": buttons(None)}]
        for ident, clip in [("irn-solar", "a.mp4"), ("irn-map", "b.mp4"), ("irn-ai", "c.mp4")]:
            slides.append({"id": ident, "hidden": True, "bg": "bg.jpg", "transition": "none",
                           "video": {"src": clip, "box": [0.1, 0.1, 0.8, 0.7]}, "items": buttons(ident)})
        return {"transition": "fade", "slides": slides}

    def test_legacy_single_video_xml_is_unchanged(self):
        from lxml import etree
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            _mp4(t / "c.mp4")
            out = t / "o.pptx"
            pptxdeck.build({"slides": [{"bg": "#000000", "video": {"src": "c.mp4"}}]}, out, base=t)
            sld = Presentation(str(out)).slides[0]
            spid = [s for s in sld.shapes if "Movie" in type(s).__name__][0].shape_id
            dur = pptxdeck._duration_ms(t / "c.mp4")
            got = etree.tostring(sld._element.find("{%s}timing" % NS["p"]), method="c14n", exclusive=True)
            want = etree.tostring(etree.fromstring(LEGACY_AUTOPLAY.format(dur=dur, spid=spid)), method="c14n", exclusive=True)
            self.assertEqual(got, want)
            self.assertIsNone(sld._element.get("show"))

    def test_hub_and_hidden_clip_slides_with_jump_buttons(self):
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            out = t / "o.pptx"
            self.assertEqual(pptxdeck.build(self._hub_spec(t), out, base=t), 4)
            prs = Presentation(str(out))
            slides = list(prs.slides)
            self.assertIsNone(slides[0]._element.get("show"))
            self.assertEqual([s._element.get("show") for s in slides[1:]], ["0", "0", "0"])
            self.assertEqual(len(_xp(slides[0]._element, "//p:transition")), 1)   # global fade
            self.assertEqual(len(_xp(slides[1]._element, "//p:transition")), 0)   # per-slide none
            for s in slides:
                links = _xp(s._element, "//a:hlinkClick[@action='ppaction://hlinksldjump']")
                self.assertEqual(len(links), 3)
                targets = [s.part.related_part(l.get("{%s}id" % NS["r"])).partname for l in links]
                self.assertEqual(targets, [slides[1].part.partname, slides[2].part.partname, slides[3].part.partname])
            # each hidden slide: one auto video, play command for its movie
            for s in slides[1:]:
                mv = [x for x in s.shapes if "Movie" in type(x).__name__]
                self.assertEqual(len(mv), 1)
                self.assertEqual(len(_xp(s._element, "//p:cmd[@cmd='playFrom(0.0)']")), 1)
                self.assertEqual(len(_xp(s._element, "//p:cTn[@nodeType='afterEffect']")), 1)
            # button is a rounded rectangle with its text; active one differs from inactive
            b = [x for x in slides[1].shapes if x.has_text_frame and x.text_frame.text == "Solar"][0]
            self.assertEqual(_xp(b._element, ".//a:prstGeom/@prst"), ["roundRect"])
            self.assertEqual(_xp(b._element, ".//a:avLst/a:gd/@fmla"), ["val 30000"])
            idle = [x for x in slides[0].shapes if x.has_text_frame and x.text_frame.text == "Solar"][0]
            self.assertNotEqual(_xp(b._element, ".//p:spPr/a:ln"), [])
            self.assertEqual(_xp(idle._element, ".//p:spPr/a:ln/a:noFill") != [], True)

    def test_multiple_videos_click_trigger_fullscreen_loop(self):
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            _mp4(t / "a.mp4")
            _mp4(t / "b.mp4")
            _mp4(t / "c.mp4")
            spec = {"slides": [{"bg": "#000000", "videos": [
                {"src": "a.mp4", "box": [0, 0, 0.5, 0.5]},
                {"src": "b.mp4", "box": [0.5, 0, 0.5, 0.5], "start": "click", "fullscreen": True},
                {"src": "c.mp4", "box": [0, 0.5, 0.5, 0.5], "start": "click", "loop": True, "mute": True}]}]}
            out = t / "o.pptx"
            pptxdeck.build(spec, out, base=t)
            sld = Presentation(str(out)).slides[0]
            el = sld._element
            movies = [x for x in sld.shapes if "Movie" in type(x).__name__]
            self.assertEqual(len(movies), 3)
            ids = [m.shape_id for m in movies]
            self.assertEqual(len(set(ids)), 3)
            self.assertEqual(len(_xp(el, "//p:pic")), 3)
            self.assertEqual(len(_xp(el, "//p:video")), 3)
            # one auto effect (first video), two interactive sequences triggered by clicking the shape itself
            self.assertEqual(_xp(el, "//p:cTn[@nodeType='afterEffect']//p:spTgt/@spid"), [str(ids[0])])
            seqs = _xp(el, "//p:cTn[@nodeType='interactiveSeq']")
            self.assertEqual(len(seqs), 2)
            trig = [_xp(s, "./p:stCondLst/p:cond[@evt='onClick']/p:tgtEl/p:spTgt/@spid") for s in seqs]
            self.assertEqual(trig, [[str(ids[1])], [str(ids[2])]])
            for s, spid in zip(seqs, ids[1:]):
                self.assertEqual(_xp(s, ".//p:cmd[@cmd='playFrom(0.0)']//p:spTgt/@spid"), [str(spid)])
            vids = {v.xpath("string(.//p:tgtEl/p:spTgt/@spid)", namespaces=NS): v for v in _xp(el, "//p:video")}
            self.assertEqual(vids[str(ids[1])].get("fullScrn"), "1")
            self.assertIsNone(vids[str(ids[0])].get("fullScrn"))
            self.assertEqual(_xp(vids[str(ids[2])], ".//p:cMediaNode/@mute"), ["1"])
            self.assertEqual(_xp(vids[str(ids[2])], ".//p:cMediaNode/p:cTn/@repeatCount"), ["indefinite"])
            tn_ids = _xp(el, "//p:timing//p:cTn/@id")
            self.assertEqual(len(tn_ids), len(set(tn_ids)))

    def test_legacy_video_and_videos_combine(self):
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            _mp4(t / "a.mp4")
            _mp4(t / "b.mp4")
            spec = {"slides": [{"bg": "#000000", "video": {"src": "a.mp4", "box": [0, 0, 0.5, 1]},
                                "videos": [{"src": "b.mp4", "box": [0.5, 0, 0.5, 1], "start": "click"}]}]}
            out = t / "o.pptx"
            pptxdeck.build(spec, out, base=t)
            self.assertEqual(len(_xp(Presentation(str(out)).slides[0]._element, "//p:pic")), 2)

    def test_new_spec_errors_before_writing(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            _mp4(t / "a.mp4")
            out = t / "o.pptx"
            btn = {"type": "button", "box": [0, 0, 0.2, 0.1], "text": "X", "link": "nope"}
            bad = [
                {"slides": [{"id": "a", "bg": "#000000", "items": [btn]}]},                      # unknown link
                {"slides": [{"id": "a", "bg": "#000000"}, {"id": "a", "bg": "#000000"}]},        # duplicate id
                {"slides": [{"bg": "#000000", "transition": "wipe"}]},                           # bad transition
                {"slides": [{"bg": "#000000", "videos": [{"src": "a.mp4", "start": "later"}]}]},  # bad start
                {"slides": [{"bg": "#000000", "videos": [{"src": "gone.mp4"}]}]},                # missing file
                {"slides": [{"id": "a", "bg": "#000000", "items": [dict(btn, link="a", fill="red")]}]},  # bad colour
                {"slides": [{"id": "a", "bg": "#000000", "items": [dict(btn, link="a", text="")]}]},      # no text
            ]
            for spec in bad:
                with self.assertRaises((ValueError, FileNotFoundError), msg=str(spec)):
                    pptxdeck.build(spec, out, base=t)
            self.assertFalse(out.exists())

    def test_transition_none_global(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            out = t / "o.pptx"
            pptxdeck.build({"transition": "none", "slides": [{"bg": "#000000"},
                                                             {"bg": "#000000", "transition": "fade"}]}, out, base=t)
            self.assertNotIn("<p:transition", _slide_xml(out, 1))
            self.assertIn("<p:fade", _slide_xml(out, 2))


if __name__ == "__main__":
    unittest.main()
