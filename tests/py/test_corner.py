"""deckkit corner: a logo pasted into the same page corner on every slide, recoloured per page.

Added 2026-11-13: an offer deck mixed image renders (logo drawn by the model, or none) and HTML
slides (logo top-left); the seller wanted one real logo in the top-right corner of every page."""
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from tools.deckkit import corner


def logo(path):
    im = Image.new("RGBA", (200, 50), (0, 0, 0, 0))
    for x in range(10, 190):
        for y in range(10, 40):
            im.putpixel((x, y), (20, 30, 40, 255))
    im.save(path)


class CornerTest(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = Path(self._t.name)
        logo(self.d / "logo.png")

    def page(self, name, colour):
        p = self.d / name
        Image.new("RGB", (1000, 560), colour).save(p)
        return p

    def test_dark_logo_top_right_on_light_page(self):
        src = self.page("01.png", (243, 246, 245))
        out = self.d / "out.png"
        corner.paste(src, out, self.d / "logo.png", height_frac=0.05, margin_frac=0.03, pos="tr")
        im = Image.open(out).convert("RGB")
        # logo sits in the top-right quarter, dark ink
        xs = [x for x in range(1000) for y in range(0, 80) if sum(im.getpixel((x, y))) < 200]
        self.assertTrue(xs, "no dark logo pixels in the top band")
        self.assertGreater(min(xs), 700)
        # top-left untouched
        self.assertEqual(im.getpixel((30, 30)), (243, 246, 245))

    def test_logo_turns_white_on_dark_page(self):
        src = self.page("15.png", (21, 33, 43))
        out = self.d / "out.png"
        corner.paste(src, out, self.d / "logo.png", height_frac=0.05, margin_frac=0.03, pos="tr")
        im = Image.open(out).convert("RGB")
        bright = [x for x in range(700, 1000) for y in range(0, 80) if sum(im.getpixel((x, y))) > 600]
        self.assertTrue(bright, "logo was not recoloured white on a dark page")

    def test_dir_keeps_names_and_skips_nothing(self):
        src = self.d / "src"; src.mkdir()
        for n in ("01.png", "02.png"):
            Image.new("RGB", (400, 225), (240, 240, 240)).save(src / n)
        out = self.d / "dst"
        names = corner.paste_dir(src, out, self.d / "logo.png")
        self.assertEqual(names, ["01.png", "02.png"])
        self.assertTrue((out / "02.png").is_file())

    def test_bad_pos_refused(self):
        src = self.page("01.png", (255, 255, 255))
        with self.assertRaisesRegex(ValueError, "pos"):
            corner.paste(src, self.d / "o.png", self.d / "logo.png", pos="middle")


class ShiftTest(CornerTest):
    def test_shift_x_moves_logo_left_of_a_corner_photo(self):
        src = self.page("10.png", (243, 246, 245))
        out = self.d / "out.png"
        corner.paste(src, out, self.d / "logo.png", height_frac=0.05, margin_frac=0.03, pos="tr", shift_x_frac=0.3)
        im = Image.open(out).convert("RGB")
        xs = [x for x in range(1000) for y in range(0, 80) if sum(im.getpixel((x, y))) < 200]
        self.assertTrue(xs)
        self.assertLess(max(xs), 700)


class ReviewFixTest(CornerTest):
    """Review 2026-12-20."""

    def test_big_shift_keeps_logo_on_the_page(self):
        src = self.page("01.png", (243, 246, 245))
        out = self.d / "out.png"
        corner.paste(src, out, self.d / "logo.png", pos="tr", shift_x_frac=2.0)
        im = Image.open(out).convert("RGB")
        xs = [x for x in range(1000) for y in range(0, 80) if sum(im.getpixel((x, y))) < 200]
        self.assertTrue(xs, "logo pasted off the page")
        self.assertGreaterEqual(min(xs), 0)

    def test_logo_wider_than_page_refused(self):
        src = self.d / "tiny.png"
        Image.new("RGB", (60, 400), (243, 246, 245)).save(src)
        with self.assertRaisesRegex(ValueError, "wider"):
            corner.paste(src, self.d / "o.png", self.d / "logo.png", height_frac=0.2)

    def test_single_page_file_as_src(self):
        # the shifted page is run alone: SRC may be one file, DST a file or a folder
        src = self.page("07.png", (243, 246, 245))
        (self.d / "out").mkdir()
        self.assertEqual(corner.paste_dir(src, self.d / "out", self.d / "logo.png"), ["07.png"])
        self.assertTrue((self.d / "out" / "07.png").exists())
        self.assertEqual(corner.paste_dir(src, self.d / "x.png", self.d / "logo.png"), ["07.png"])
        self.assertTrue((self.d / "x.png").exists())
