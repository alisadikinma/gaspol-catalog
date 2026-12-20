import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from tools.deckkit import __main__ as cli
from tools.deckkit import prompts

PRESET = {
    "name": "t",
    "intro": "INTRO {language} {seller} {audience}.",
    "style": "STYLE for {seller}.",
    "guard": "RULES {seller}{ai}. No people, no faces, no hands. End.",
    "ai_clause": " plus AI",
    "people_clause_from": "No people, no faces, no hands. ",
    "people_clause_to": "No people other than the figures described. ",
    "text_header": "TEXT:",
    "roles": {"head": "headline, large bold navy"},
    "palette": {},
    "fonts": {},
}
HOUSE = {"seller": "ContohAI", "preset": "isometrik-terang", "language": "Indonesian"}


def slide(n, **kw):
    s = {"n": n, "sid": f"s{n}", "layout": f"lay{n}", "visual": f"vis{n}",
         "text": [["head", f"Judul {n}"]], "refs": [], "ai": False, "people": False, "extra": ""}
    s.update(kw)
    return s


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = Path(self._t.name)

    def spec(self, slides, **top):
        data = {"audience": "a distributor", "client": "PT X", "ref_dir": "ref", "slides": slides}
        data.update(top)
        p = self.dir / "slides.json"
        p.write_text(json.dumps(data), encoding="utf-8")
        return p

    def build(self, slides, house=HOUSE, **kw):
        return prompts.build(self.spec(slides), house=house, preset=PRESET_NAME, **kw)


PRESET_NAME = "isometrik-terang"


class RenderPromptTest(unittest.TestCase):
    CTX = {"seller": "ContohAI", "language": "Indonesian", "audience": "a distributor"}

    def test_exact_layout(self):
        out = prompts.render_prompt(slide(2), PRESET, self.CTX)
        self.assertEqual(out, (
            "INTRO Indonesian ContohAI a distributor.\n\n"
            "LAYOUT: lay2\n\n"
            "VISUAL: vis2\n\n"
            "STYLE for ContohAI.\n\n"
            'TEXT:\n- headline, large bold navy: "Judul 2"\n\n'
            "RULES ContohAI. No people, no faces, no hands. End.\n\n"
            "REVISION LOG"))

    def test_ai_true_adds_clause(self):
        self.assertIn("RULES ContohAI plus AI.", prompts.render_prompt(slide(2, ai=True), PRESET, self.CTX))

    def test_ai_false_no_clause(self):
        out = prompts.render_prompt(slide(2), PRESET, self.CTX)
        self.assertNotIn("plus AI", out)
        self.assertNotIn("{ai}", out)

    def test_people_swaps_clause(self):
        out = prompts.render_prompt(slide(2, people=True), PRESET, self.CTX)
        self.assertIn("No people other than the figures described. End.", out)
        self.assertNotIn("No people, no faces", out)

    def test_extra_empty_vs_set(self):
        self.assertIn("\n\nSTYLE for ContohAI.\n\nTEXT:", prompts.render_prompt(slide(2), PRESET, self.CTX))
        out = prompts.render_prompt(slide(2, extra="More."), PRESET, self.CTX)
        self.assertIn("\n\nSTYLE for ContohAI. More.\n\nTEXT:", out)

    def test_literal_role_kept(self):
        s = slide(2, text=[["eyebrow, small caps", "A"], ["head", "B"]])
        out = prompts.render_prompt(s, PRESET, self.CTX)
        self.assertIn('- eyebrow, small caps: "A"\n- headline, large bold navy: "B"', out)

    def test_quote_in_text_names_slide_and_role(self):
        s = slide(7, text=[["head", 'say "hi"']])
        with self.assertRaises(ValueError) as c:
            prompts.render_prompt(s, PRESET, self.CTX)
        self.assertIn("slide 7", str(c.exception))
        self.assertIn("headline, large bold navy", str(c.exception))

    def test_empty_text_refused(self):
        for bad in ([], None):
            with self.assertRaises(ValueError) as c:
                prompts.render_prompt(slide(3, text=bad), PRESET, self.CTX)
            self.assertIn("slide 3", str(c.exception))
            self.assertIn("text", str(c.exception))


class BuildTest(Base):
    def test_writes_files_and_manifest(self):
        n = self.build([slide(2), slide(10)])
        self.assertEqual(n, 2)
        out = self.dir / "prompts"
        self.assertTrue((out / "slide-02.md").is_file())
        self.assertTrue((out / "slide-10.md").is_file())
        man = json.loads((out / "manifest.json").read_text())
        self.assertEqual([m["n"] for m in man], [2, 10])
        self.assertEqual(man[0]["prompt_file"], "slide-02.md")
        self.assertEqual(man[0]["sid"], "s2")
        self.assertIn("ContohAI", (out / "slide-02.md").read_text())

    def test_refs_house_first_then_slide_absolute(self):
        (self.dir / "ref").mkdir()
        (self.dir / "ref" / "a.jpg").write_bytes(b"x")
        (self.dir / "style.png").write_bytes(b"x")
        house = dict(HOUSE, style_refs=[str(self.dir / "style.png")])
        self.build([slide(2, refs=["a.jpg"])], house=house)
        man = json.loads((self.dir / "prompts" / "manifest.json").read_text())
        self.assertEqual(man[0]["refs"], [str((self.dir / "style.png").resolve()),
                                           str((self.dir / "ref" / "a.jpg").resolve())])
        self.assertTrue(all(Path(r).is_absolute() for r in man[0]["refs"]))

    def test_missing_ref_names_path(self):
        with self.assertRaises(ValueError) as c:
            self.build([slide(2, refs=["gone.jpg"])])
        self.assertIn("gone.jpg", str(c.exception))
        self.assertIn("slide 2", str(c.exception))
        self.assertFalse((self.dir / "prompts").exists())

    def test_duplicate_n_names_slide(self):
        with self.assertRaises(ValueError) as c:
            self.build([slide(2), slide(2, sid="other")])
        self.assertIn("duplicate", str(c.exception))
        self.assertIn("2", str(c.exception))

    def test_duplicate_footer_text_names_both_slides(self):
        a = slide(3, text=[["head", "A"], ["footer line", "Sumber X"]])
        b = slide(5, text=[["head", "B"], ["Band, bottom", "Sumber X"]])
        c = slide(6, text=[["footer", "Sumber Y"], ["band", "Sumber X"]])
        with self.assertRaises(ValueError) as ctx:
            self.build([a, b, c])
        self.assertIn("slide 3", str(ctx.exception))
        self.assertIn("slide 5", str(ctx.exception))

    def test_same_text_in_non_footer_roles_allowed(self):
        self.build([slide(2, text=[["head", "Sama"]]), slide(3, text=[["head", "Sama"]])])

    def test_only_writes_subset_manifest_all(self):
        n = self.build([slide(2), slide(3)], only=[2])
        self.assertEqual(n, 1)
        out = self.dir / "prompts"
        self.assertTrue((out / "slide-02.md").is_file())
        self.assertFalse((out / "slide-03.md").exists())
        self.assertEqual([m["n"] for m in json.loads((out / "manifest.json").read_text())], [2, 3])

    def test_only_unknown_slide_refused(self):
        with self.assertRaises(ValueError) as c:
            self.build([slide(2)], only=[9])
        self.assertIn("9", str(c.exception))

    def test_house_absent_refusal(self):
        with self.assertRaises(ValueError) as c:
            self.build([slide(2)], house=None)
        self.assertEqual(str(c.exception), "no seller: pass --house or set GASPOL_CATALOG_HOUSE")

    def test_preset_defaults_to_house_preset(self):
        p = prompts.build(self.spec([slide(2)]), house=HOUSE)
        self.assertEqual(p, 1)
        self.assertIn("A finished 16:9", (self.dir / "prompts" / "slide-02.md").read_text())

    def test_spec_language_overrides_house(self):
        prompts.build(self.spec([slide(2)], language="English"), house=HOUSE)
        text = (self.dir / "prompts" / "slide-02.md").read_text()
        self.assertIn("slide in English", text)
        self.assertIn("other than English", text)
        self.assertNotIn("Indonesian", text)

    def test_house_language_used_without_spec_language(self):
        prompts.build(self.spec([slide(2)]), house=HOUSE)
        self.assertIn("slide in Indonesian", (self.dir / "prompts" / "slide-02.md").read_text())

    def test_no_preset_anywhere_refused(self):
        with self.assertRaises(ValueError):
            prompts.build(self.spec([slide(2)]), house={"seller": "S"})

    def test_out_dir_override(self):
        out = self.dir / "elsewhere"
        prompts.build(self.spec([slide(2)]), house=HOUSE, preset=PRESET_NAME, out_dir=out)
        self.assertTrue((out / "slide-02.md").is_file())
        man = json.loads((out / "manifest.json").read_text())
        self.assertEqual(man[0]["prompt_file"], "slide-02.md")

    def test_bad_spec_missing_slides(self):
        p = self.dir / "slides.json"
        p.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            prompts.build(p, house=HOUSE, preset=PRESET_NAME)


class CliTest(Base):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def house_file(self):
        f = self.dir / "house.md"
        f.write_text("```json\n" + json.dumps(HOUSE) + "\n```\n", encoding="utf-8")
        return f

    def test_cli_builds(self):
        spec = self.spec([slide(2), slide(3)])
        rc, out, _ = self.run_cli("prompts", str(spec), "--house", str(self.house_file()), "--only", "2")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), f"1 prompt -> {self.dir.resolve() / 'prompts'}")

    def test_cli_no_house_fails(self):
        spec = self.spec([slide(2)])
        import os
        old = os.environ.pop("GASPOL_CATALOG_HOUSE", None)
        self.addCleanup(lambda: os.environ.__setitem__("GASPOL_CATALOG_HOUSE", old) if old else None)
        rc, _, err = self.run_cli("prompts", str(spec))
        self.assertEqual(rc, 1)
        self.assertEqual(err.strip(), "FAIL: no seller: pass --house or set GASPOL_CATALOG_HOUSE")


class SilentFailureTest(Base):
    CTX = {"seller": "ContohAI", "language": "Indonesian", "audience": "a distributor"}

    def test_newline_in_text_rejected_naming_slide_and_role(self):
        with self.assertRaisesRegex(ValueError, "slide 2.*headline.*newline"):
            prompts.render_prompt(slide(2, text=[["head", "a\nb"]]), PRESET, self.CTX)
        with self.assertRaisesRegex(ValueError, "newline"):
            prompts.render_prompt(slide(2, text=[["head", "a\rb"]]), PRESET, self.CTX)

    def test_guard_without_ai_placeholder_rejected(self):
        pre = dict(PRESET, guard="RULES {seller}. No people, no faces, no hands. End.")
        with self.assertRaisesRegex(ValueError, r"\{ai\}"):
            prompts.render_prompt(slide(1), pre, self.CTX)

    def test_people_clause_missing_from_guard_rejected(self):
        pre = dict(PRESET, guard="RULES {seller}{ai}. End.")
        with self.assertRaisesRegex(ValueError, "people_clause_from"):
            prompts.render_prompt(slide(1, people=True), pre, self.CTX)

    def test_leftover_placeholder_rejected(self):
        pre = dict(PRESET, style="STYLE {colour} for {seller}.")
        with self.assertRaisesRegex(ValueError, r"\{colour\}"):
            prompts.render_prompt(slide(1), pre, self.CTX)

    def test_empty_audience_rejected_when_intro_uses_it(self):
        with self.assertRaisesRegex(ValueError, "audience"):
            prompts.render_prompt(slide(1), PRESET, dict(self.CTX, audience=""))

    def test_empty_language_rejected_when_intro_uses_it(self):
        with self.assertRaisesRegex(ValueError, "language"):
            prompts.render_prompt(slide(1), PRESET, dict(self.CTX, language=""))

    def test_empty_audience_fine_when_intro_ignores_it(self):
        pre = dict(PRESET, intro="INTRO {language} {seller}.")
        self.assertIn("INTRO", prompts.render_prompt(slide(1), pre, dict(self.CTX, audience="")))


if __name__ == "__main__":
    unittest.main()


FIXTURE = Path(__file__).parent / "fixtures" / "slides-parity.json"


class ParityTest(unittest.TestCase):
    """Block order and TEXT-line format of a real deck's prompt (problem slide, isometric style)."""

    def test_layout_matches_real_deck_prompt(self):
        with tempfile.TemporaryDirectory() as d:
            n = prompts.build(FIXTURE, house=HOUSE, out_dir=d)
            self.assertEqual(n, 1)
            blocks = (Path(d) / "slide-02.md").read_text().strip().split("\n\n")
        prefixes = ["A finished 16:9", "LAYOUT:", "VISUAL:", "STYLE:", "TEXT (print exactly", "RULES:",
                    "REVISION LOG"]
        self.assertEqual(len(blocks), len(prefixes), blocks)
        for block, prefix in zip(blocks, prefixes):
            self.assertTrue(block.startswith(prefix), (prefix, block[:60]))
        self.assertIn("for a B2B offer from ContohAI to a food distributor.", blocks[0])
        text_lines = blocks[4].splitlines()[1:]
        self.assertEqual(text_lines[0], '- eyebrow, small caps burnt orange: "PERMASALAHAN 1 · GUDANG"')
        self.assertEqual(len(text_lines), 8)
        for line in text_lines:
            self.assertRegex(line, r'^- [^:"]+: "[^"]+"$')


class TextBudgetTest(Base):
    """2026-10-31: the seller rejected slides whose canvas carried a 22-word headline and
    25-word points ("kok banyak sekali tulisan.. harus lebih byk ilustrasinya"). The preset's
    text_budget caps words per headline and per other line; a slide that must be dense (price,
    comparison table) says why in its 'dense' field. Opt-in: a spec turns the cap into a stop with
    top-level "strict_budget": true; without it an over-budget line is a warning, so an existing
    deck still builds."""

    LONG_HEAD = " ".join(["kata"] * 19)
    LONG_LINE = " ".join(["kata"] * 17)

    def test_long_headline_refused(self):
        with self.assertRaisesRegex(ValueError, r"slide 2: headline has 19 words \(max 18\)"):
            self.build([slide(2, text=[["head", self.LONG_HEAD]])], strict=True)

    def test_long_line_refused(self):
        with self.assertRaisesRegex(ValueError, r'slide 3, role "point 1": 17 words \(max 16\)'):
            self.build([slide(3, text=[["head", "Pendek"], ["point 1", self.LONG_LINE]])], strict=True)

    def test_within_budget_passes(self):
        n = self.build([slide(4, text=[["head", " ".join(["kata"] * 18)],
                                       ["point 1", " ".join(["kata"] * 16)]])])
        self.assertEqual(n, 1)

    def test_dense_with_reason_skips_budget(self):
        n = self.build([slide(5, dense="halaman harga", text=[["head", self.LONG_HEAD],
                                                              ["point 1", self.LONG_LINE]])])
        self.assertEqual(n, 1)

    def test_dense_without_reason_refused(self):
        with self.assertRaisesRegex(ValueError, r"slide 6: field 'dense' must be a non-empty reason"):
            self.build([slide(6, dense="", text=[["head", "Pendek"]])], strict=True)

    def test_default_warns_and_builds(self):
        import contextlib, io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            n = self.build([slide(7, text=[["head", self.LONG_HEAD]])], strict=False)
        self.assertEqual(n, 1)
        self.assertIn("WARN slide 7: headline has 19 words (max 18)", err.getvalue())

    def build(self, slides, strict=False):
        top = {"strict_budget": True} if strict else {}
        return prompts.build(self.spec(slides, **top), house=HOUSE, preset=PRESET_NAME)


class NoTextSlideTest(unittest.TestCase):
    """A pure illustration (an image placed inside an HTML slide) prints no text. Added 2026-11-13:
    a price slide needed two text-free package illustrations and `text: []` was refused."""
    CTX = {"seller": "ContohAI", "language": "Indonesian", "audience": "a distributor"}

    def test_empty_text_still_refused_without_reason(self):
        with self.assertRaisesRegex(ValueError, "field 'text' is empty"):
            prompts.render_prompt(slide(3, text=[]), PRESET, self.CTX)

    def test_no_text_reason_allows_empty_text(self):
        out = prompts.render_prompt(slide(3, text=[], no_text="ilustrasi kartu harga"), PRESET, self.CTX)
        self.assertIn("TEXT:\n- none: this canvas prints no text at all", out)
        self.assertIn("RULES ContohAI", out)  # guard block survives

    def test_no_text_with_text_is_contradiction(self):
        with self.assertRaisesRegex(ValueError, "no_text"):
            prompts.render_prompt(slide(3, no_text="x"), PRESET, self.CTX)

    def test_no_text_reason_must_be_non_empty(self):
        with self.assertRaisesRegex(ValueError, "no_text"):
            prompts.render_prompt(slide(3, text=[], no_text="  "), PRESET, self.CTX)


class ClientStyleTest(Base):
    """spec "client_style" replaces the preset STYLE block (client brand look), keeps guard and text."""

    def test_client_style_replaces_preset_style(self):
        self.build([slide(1)])
        before = (self.dir / "prompts" / "slide-01.md").read_text(encoding="utf-8")
        p = self.spec([slide(1)], client_style="STYLE: deep purple and gold for {seller}.")
        prompts.build(p, house=HOUSE, preset=PRESET_NAME)
        after = (self.dir / "prompts" / "slide-01.md").read_text(encoding="utf-8")
        self.assertIn("STYLE: deep purple and gold for ContohAI.", after)
        self.assertNotIn("#f3f6f5", after)
        self.assertIn("#f3f6f5", before)
        self.assertIn('"Judul 1"', after)
        self.assertIn("RULES", after)

    def test_client_style_must_be_text(self):
        p = self.spec([slide(1)], client_style="   ")
        with self.assertRaisesRegex(ValueError, "client_style"):
            prompts.build(p, house=HOUSE, preset=PRESET_NAME)

    def test_slide_extra_still_appended(self):
        p = self.spec([slide(1, extra="EXTRA ONE.")], client_style="STYLE: purple.")
        prompts.build(p, house=HOUSE, preset=PRESET_NAME)
        out = (self.dir / "prompts" / "slide-01.md").read_text(encoding="utf-8")
        self.assertIn("STYLE: purple. EXTRA ONE.", out)


class HouseStyleOverrideTest(Base):
    """slide "house_style": true keeps the preset STYLE block even when the spec has client_style."""

    def test_slide_opts_back_into_house_style(self):
        p = self.spec([slide(1), slide(2, house_style=True)], client_style="STYLE: purple.")
        prompts.build(p, house=HOUSE, preset=PRESET_NAME)
        one = (self.dir / "prompts" / "slide-01.md").read_text(encoding="utf-8")
        two = (self.dir / "prompts" / "slide-02.md").read_text(encoding="utf-8")
        self.assertIn("STYLE: purple.", one)
        self.assertNotIn("STYLE: purple.", two)
        self.assertIn("#f3f6f5", two)


class PlateTest(unittest.TestCase):
    """2026-11-24 (Natuna deck): a PPTX deck types its text in PowerPoint, so each render is a
    text-free background plate. The slide intro ("a finished presentation slide"), the wordmark
    allowance and the no-blur rule of the slide guard made the model draw slide chrome and
    flattened the cinematic depth. A slide with "plate" gets its own intro and guard."""
    CTX = {"seller": "ContohAI", "language": "Indonesian", "audience": "a distributor"}

    def plate(self, **kw):
        return slide(3, text=[], no_text="typed in PPTX", plate="background for a PPTX slide", **kw)

    def test_plate_drops_slide_intro_and_slide_guard(self):
        out = prompts.render_prompt(self.plate(), PRESET, self.CTX)
        self.assertNotIn("INTRO", out)
        self.assertNotIn("RULES ContohAI", out)
        self.assertIn("single full-bleed 16:9 picture", out)
        self.assertIn("prints no text at all", out)
        self.assertIn("softly out of focus", out)

    def test_plate_keeps_layout_visual_style_and_log(self):
        out = prompts.render_prompt(self.plate(extra="Blank hulls."), PRESET, self.CTX)
        self.assertIn("LAYOUT: lay3", out)
        self.assertIn("VISUAL: vis3", out)
        self.assertIn("STYLE for ContohAI. Blank hulls.", out)
        self.assertTrue(out.endswith(prompts.LOG_HEADING))

    def test_plate_people_flag_changes_people_rule(self):
        self.assertIn("No people anywhere", prompts.render_prompt(self.plate(), PRESET, self.CTX))
        out = prompts.render_prompt(self.plate(people=True), PRESET, self.CTX)
        self.assertIn("No people other than the figures described", out)

    def test_plate_needs_no_text(self):
        with self.assertRaises(ValueError):
            prompts.render_prompt(slide(3, plate="bg"), PRESET, self.CTX)

    def test_plate_needs_reason(self):
        with self.assertRaises(ValueError):
            prompts.render_prompt(slide(3, text=[], no_text="x", plate=" "), PRESET, self.CTX)
