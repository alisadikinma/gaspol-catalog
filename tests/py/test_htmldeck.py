import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    raise unittest.SkipTest("needs Pillow: use the gaspol-video venv python")

from tools.deckkit import htmldeck

HAVE_FFMPEG = shutil.which("ffmpeg") is not None
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def _mp4(path):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=blue:s=160x90:d=1",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def _hub_spec():
    btn = lambda sid, act: {"type": "button", "box": [0.75, 0.2, 0.2, 0.1], "text": sid, "link": sid,
                            "active": act}
    return {"transition": "none", "slides": [
        {"bg": "bg.png", "items": [{"type": "text", "box": [0.1, 0.1, 0.5, 0.1], "text": "Cover", "size": 30}]},
        {"id": "hub", "bg": "#F3F6F5", "items": [btn("a", False)]},
        {"id": "a", "hidden": True, "bg": "#F3F6F5", "items": [btn("a", True)],
         "videos": [{"src": "v.mp4", "box": [0.03, 0.2, 0.7, 0.7], "start": "auto", "mute": True}]},
        {"bg": "#FFFFFF", "videos": [{"src": "v.mp4", "box": [0.1, 0.1, 0.4, 0.4], "start": "click",
                                      "fullscreen": True}]},
    ]}


@unittest.skipUnless(HAVE_FFMPEG, "needs ffmpeg")
class HtmlDeckTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        Image.new("RGB", (320, 180), (30, 60, 90)).save(self.d / "bg.png")
        _mp4(self.d / "v.mp4")

    def tearDown(self):
        shutil.rmtree(self.d)

    def build(self, spec):
        (self.d / "spec.json").write_text(json.dumps(spec))
        out = self.d / "out"
        n = htmldeck.build_file(self.d / "spec.json", out)
        return n, (out / "index.html").read_text(), out

    def test_hub_hidden_button_and_videos(self):
        n, doc, out = self.build(_hub_spec())
        self.assertEqual(n, 4)
        self.assertEqual(doc.count('class="sl"'), 4)
        self.assertIn('data-id="a" data-hidden="1"', doc)
        self.assertIn('data-link="a"', doc)
        self.assertIn('data-start="auto"', doc)
        self.assertIn('data-start="click" data-full="1"', doc)
        # same clip + same poster used twice is copied once (one mp4, one ffmpeg poster)
        self.assertEqual(sorted(p.suffix for p in (out / "assets").iterdir()), [".jpg", ".mp4", ".png"])
        self.assertFalse(list(out.glob("*.jpg")), "temporary poster frames must not stay in OUT")

    def test_bad_link_fails_before_writing(self):
        spec = _hub_spec()
        spec["slides"][1]["items"][0]["link"] = "nope"
        (self.d / "spec.json").write_text(json.dumps(spec))
        with self.assertRaises(ValueError):
            htmldeck.build_file(self.d / "spec.json", self.d / "out")
        self.assertFalse((self.d / "out" / "index.html").exists())

    def test_out_dir_holding_the_sources_is_refused_and_sources_survive(self):
        # spec folder used as OUT_DIR, with its media in assets/: rebuilding must never delete them
        (self.d / "assets").mkdir()
        shutil.copy2(self.d / "bg.png", self.d / "assets" / "bg.png")
        (self.d / "assets" / "keep.txt").write_text("user file")
        spec = _hub_spec()
        spec["slides"][0]["bg"] = "assets/bg.png"
        (self.d / "spec.json").write_text(json.dumps(spec))
        with self.assertRaises(ValueError):
            htmldeck.build_file(self.d / "spec.json", self.d)
        self.assertTrue((self.d / "assets" / "bg.png").exists())
        self.assertTrue((self.d / "assets" / "keep.txt").exists())
        self.assertFalse((self.d / "index.html").exists())
        self.assertEqual([p.name for p in self.d.glob(".assets-*")], [], "temporary build folder left behind")

    def test_missing_embed_fails_before_touching_the_previous_build(self):
        _, _, out = self.build(_hub_spec())
        (out / "assets" / "only-in-old-build.txt").write_text("x")  # a rebuild would not recreate it
        before = sorted(p.name for p in (out / "assets").iterdir())
        spec = _hub_spec()
        spec["slides"][2]["items"].append({"type": "embed", "src": "nope/index.html", "box": [0, 0, 0.1, 0.1]})
        (self.d / "spec.json").write_text(json.dumps(spec))
        with self.assertRaises(FileNotFoundError):
            htmldeck.build_file(self.d / "spec.json", out)
        self.assertEqual(sorted(p.name for p in (out / "assets").iterdir()), before)

    def _mockup_next_to_spec(self):
        (self.d / "mockup.html").write_text("<p>mockup</p>")
        spec = _hub_spec()
        spec["slides"][2]["items"].append({"type": "embed", "src": "mockup.html", "box": [0, 0, 0.1, 0.1]})
        (self.d / "spec.json").write_text(json.dumps(spec))
        return f"embed-{self.d.name}"

    def test_embed_folder_holding_out_dir_is_not_copied_into_itself(self):
        # mockup.html beside spec.json, OUT_DIR inside that folder: copying the folder must skip OUT_DIR
        name = self._mockup_next_to_spec()
        out = self.d / "out"
        for _ in range(2):  # the second build sees the first build's out/ inside the embed folder
            htmldeck.build_file(self.d / "spec.json", out)
        emb = out / "assets" / name
        self.assertTrue((emb / "mockup.html").exists())
        self.assertFalse((emb / "out").exists(), "OUT_DIR copied into its own assets")

    def test_embed_folder_equal_to_out_dir_skips_the_deck_assets(self):
        name = self._mockup_next_to_spec()
        for _ in range(2):
            htmldeck.build_file(self.d / "spec.json", self.d)
        emb = self.d / "assets" / name
        self.assertTrue((emb / "mockup.html").exists())
        self.assertFalse((emb / "assets").exists(), "the deck's own assets copied into the embed")
        self.assertFalse(list(emb.glob(".assets-*")), "the temporary build folder copied into the embed")

    def test_rebuild_replaces_old_assets(self):
        _, _, out = self.build(_hub_spec())
        (out / "assets" / "stale.png").write_text("old")
        self.build(_hub_spec())
        self.assertFalse((out / "assets" / "stale.png").exists())
        self.assertEqual([p.name for p in out.glob(".assets-*")], [])

    def _embed_spec(self):
        (self.d / "app" / "lib").mkdir(parents=True)
        (self.d / "app" / "index.html").write_text('<link href="lib/x.css"><p>app</p>')
        (self.d / "app" / "lib" / "x.css").write_text("p{}")
        spec = _hub_spec()
        spec["slides"][2]["items"] += [
            {"type": "embed", "src": "app/index.html", "box": [0.03, 0.2, 0.7, 0.7]},
            {"type": "embed", "src": "https://example.com/", "box": [0.0, 0.0, 0.1, 0.1]},
            {"type": "button", "box": [0.75, 0.4, 0.2, 0.1], "text": "Buka", "url": "https://example.com/"}]
        return spec

    def test_embed_and_url_button(self):
        _, doc, out = self.build(self._embed_spec())
        # local app: whole folder copied so its own relative links work; iframe waits for its slide
        self.assertTrue((out / "assets" / "embed-app" / "lib" / "x.css").exists())
        self.assertIn('data-src="assets/embed-app/index.html"', doc)
        self.assertIn('data-src="https://example.com/"', doc)
        self.assertNotIn(' src="assets/embed-app', doc)
        self.assertIn('data-url="https://example.com/"', doc)

    def test_passive_embed_lets_clicks_and_keys_reach_the_deck(self):
        spec = self._embed_spec()
        spec["slides"][2]["items"][-3]["passive"] = True
        _, doc, _ = self.build(spec)
        frame = next(f for f in doc.split("<iframe")[1:] if "embed-app" in f)
        self.assertIn('tabindex="-1"', frame)
        self.assertIn("pointer-events:none", frame)
        self.assertIn('data-replay="1"', frame)
        other = next(f for f in doc.split("<iframe")[1:] if "example.com" in f)
        self.assertNotIn("pointer-events:none", other)

    def test_loop_from_repeats_only_the_tail(self):
        spec = _hub_spec()
        spec["slides"][0]["videos"] = [{"src": "v.mp4", "box": [0, 0, 1, 1], "start": "auto", "loop_from": 0.5}]
        _, doc, _ = self.build(spec)
        tag = doc.split("<video")[1].split(">")[0]
        self.assertIn('data-loop-from="0.5"', tag)
        self.assertNotIn(" loop ", tag + " ")       # intro tidak diulang: JS yang melompat ke loop_from
        self.assertIn("loopFrom", doc)
        spec["slides"][0]["videos"][0]["loop_from"] = -1
        (self.d / "spec.json").write_text(json.dumps(spec))
        with self.assertRaises(ValueError):
            htmldeck.build_file(self.d / "spec.json", self.d / "out2")

    def test_favicon(self):
        Image.new("RGB", (64, 64), (35, 133, 127)).save(self.d / "fav.png")
        spec = _hub_spec()
        spec["favicon"] = "fav.png"
        _, doc, out = self.build(spec)
        self.assertIn('<link rel="icon" href="assets/fav.png"', doc)
        self.assertTrue((out / "assets" / "fav.png").exists())
        spec["favicon"] = "missing.png"
        (self.d / "spec.json").write_text(json.dumps(spec))
        with self.assertRaises((ValueError, FileNotFoundError)):
            htmldeck.build_file(self.d / "spec.json", self.d / "out2")

    def test_url_button_must_be_http(self):
        spec = self._embed_spec()
        spec["slides"][2]["items"][-1]["url"] = "javascript:alert(1)"
        (self.d / "spec.json").write_text(json.dumps(spec))
        with self.assertRaises(ValueError):
            htmldeck.build_file(self.d / "spec.json", self.d / "out")

    @unittest.skipUnless(Path(CHROME).exists(), "needs Google Chrome for the DOM smoke test")
    def test_embed_loads_when_slide_opens(self):
        spec = self._embed_spec()
        spec["slides"][2]["items"] = [i for i in spec["slides"][2]["items"] if "example.com" not in str(i)]
        _, _, out = self.build(spec)
        url = f"file://{out}/index.html"
        dump = lambda h: subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--allow-file-access-from-files",
                                         "--virtual-time-budget=3000", "--dump-dom", url + h],
                                        capture_output=True, text=True, timeout=60).stdout
        self.assertNotIn(' src="assets/embed-app/index.html"', dump(""))
        self.assertIn(' src="assets/embed-app/index.html"', dump("#a"))

    @unittest.skipUnless(Path(CHROME).exists(), "needs Google Chrome for the DOM smoke test")
    def test_script_runs_and_opens_slide_from_hash(self):
        _, _, out = self.build(_hub_spec())
        r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--allow-file-access-from-files",
                            "--virtual-time-budget=3000", "--dump-dom", f"file://{out}/index.html#a"],
                           capture_output=True, text=True, timeout=60)
        self.assertIn('data-ready="1"', r.stdout)
        self.assertIn('data-cur="a"', r.stdout)

    @unittest.skipUnless(Path(CHROME).exists(), "needs Google Chrome for the DOM smoke test")
    def test_arrow_up_down_moves_between_buttons(self):
        btn = lambda sid, act: {"type": "button", "box": [0.75, 0.2, 0.2, 0.1], "text": sid, "link": sid,
                                "active": act}
        hidden = lambda sid: {"id": sid, "hidden": True, "bg": "#F3F6F5", "items": [btn("a", sid == "a"),
                                                                                   btn("b", sid == "b")]}
        spec = {"transition": "none", "slides": [
            {"id": "hub", "bg": "#F3F6F5", "items": [btn("a", False), btn("b", False)]}, hidden("a"), hidden("b")]}
        _, _, out = self.build(spec)

        def after(*keys):
            page = out / "index.html"
            src = page.read_text().split("<!--keys-->")[0]
            js = "".join(f"document.dispatchEvent(new KeyboardEvent('keydown',{{key:'{k}'}}));" for k in keys)
            page.write_text(src + f"<!--keys--><script>{js}</script>")
            return subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--allow-file-access-from-files",
                                   "--virtual-time-budget=3000", "--dump-dom", f"file://{page}#hub"],
                                  capture_output=True, text=True, timeout=60).stdout

        self.assertIn('data-cur="a"', after("ArrowDown"))
        self.assertIn('data-cur="b"', after("ArrowDown", "ArrowDown"))
        self.assertIn('data-cur="a"', after("ArrowDown", "ArrowDown", "ArrowUp"))
        self.assertIn('data-cur="b"', after("ArrowDown", "ArrowDown", "ArrowDown"))   # tidak lewat ujung


if __name__ == "__main__":
    unittest.main()
