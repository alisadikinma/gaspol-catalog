import tempfile
import unittest
from pathlib import Path

from PIL import Image

from tools.deckkit import refstrip


class RefstripTest(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = Path(self._t.name)

    def img(self, name, size, colour):
        p = self.d / name
        Image.new("RGB", size, colour).save(p)
        return p

    def test_side_by_side_equal_height(self):
        a = self.img("a.png", (200, 100), (255, 0, 0))
        b = self.img("b.png", (100, 200), (0, 0, 255))
        out = refstrip.strip([a, b], height=300, gap=10)
        self.assertEqual(out.height, 300)
        self.assertEqual(out.width, 600 + 10 + 150)
        self.assertEqual(out.getpixel((10, 150))[:3], (255, 0, 0))
        self.assertEqual(out.getpixel((600 + 10 + 20, 150))[:3], (0, 0, 255))
        self.assertEqual(out.getpixel((605, 150))[:3], (255, 255, 255))

    def test_needs_two_images(self):
        a = self.img("a.png", (10, 10), (0, 0, 0))
        with self.assertRaisesRegex(ValueError, "at least 2"):
            refstrip.strip([a])

    def test_missing_file(self):
        a = self.img("a.png", (10, 10), (0, 0, 0))
        with self.assertRaises(FileNotFoundError):
            refstrip.strip([a, self.d / "nope.png"])

    def test_transparent_logo_on_white(self):
        p = self.d / "logo.png"
        Image.new("RGBA", (50, 50), (0, 0, 0, 0)).save(p)
        b = self.img("b.png", (50, 50), (0, 0, 0))
        out = refstrip.strip([p, b], height=50, gap=0)
        self.assertEqual(out.mode, "RGB")
        self.assertEqual(out.getpixel((25, 25)), (255, 255, 255))

    def test_phone_photo_rotation_is_kept(self):
        # review 2026-12-20: a JPEG stored landscape with EXIF "rotate 90" came out sideways
        p = self.d / "phone.jpg"
        exif = Image.Exif(); exif[0x0112] = 6
        Image.new("RGB", (200, 100), (90, 90, 90)).save(p, exif=exif)
        b = self.img("b.png", (100, 100), (0, 0, 0))
        out = refstrip.strip([p, b], height=100, gap=0)
        self.assertEqual(out.width, 50 + 100)  # portrait 100x200 scaled to height 100 -> 50 wide
