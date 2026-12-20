import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.deckkit import __main__ as cli
from tools.deckkit import gen

def _png():
    import io as _io
    from PIL import Image
    b = _io.BytesIO()
    Image.new("RGB", (160, 90), (200, 30, 30)).save(b, "PNG")
    return b.getvalue()


PNG = _png()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / "prompts").mkdir()
        self.src = self.root / "src.png"
        self.src.write_bytes(PNG)
        self.calls = []

    def manifest(self, ns=(1, 2), write=True):
        items = []
        for n in ns:
            items.append({"n": n, "sid": "", "prompt_file": f"slide-{n:02d}.md", "refs": ["r.png"] if n == 1 else []})
            if write:
                (self.root / "prompts" / f"slide-{n:02d}.md").write_text(f"PROMPT {n}\n", encoding="utf-8")
        p = self.root / "prompts" / "manifest.json"
        p.write_text(json.dumps(items), encoding="utf-8")
        return p

    def fake(self, **kw):
        def g(prompt, model, mode, aspect, resolution, output_format, output_dir, refs):
            self.calls.append(dict(prompt=prompt, model=model, mode=mode, aspect=aspect,
                                   resolution=resolution, output_format=output_format,
                                   output_dir=output_dir, refs=refs))
            return f"OK done local: {self.src}"
        return g


class RunTest(Base):
    def test_all_ok_defaults(self):
        res = gen.run(self.manifest(), self.fake(), model="m1", ver="r1")
        self.assertEqual(res, [(1, "OK"), (2, "OK")])
        self.assertTrue((self.root / "renders" / "r1" / "01.png").is_file())
        self.assertTrue((self.root / "renders" / "r1" / "02.png").is_file())
        c = next(x for x in self.calls if x["prompt"].startswith("PROMPT 1"))
        self.assertEqual((c["prompt"].strip(), c["model"], c["aspect"], c["resolution"], c["output_format"]),
                         ("PROMPT 1", "m1", "16:9", "2K", "png"))
        self.assertEqual(c["output_dir"], str(self.root / ".tmp" / "mentah"))
        self.assertEqual(c["refs"], ["r.png"])
        self.assertIsNone(next(x for x in self.calls if x["prompt"].startswith("PROMPT 2"))["refs"])

    def test_no_ver_names_slide(self):
        gen.run(self.manifest((3,)), self.fake(), model="m")
        self.assertTrue((self.root / "renders" / "slide-03.png").is_file())

    def test_custom_dirs(self):
        out, raw = self.root / "o", self.root / "w"
        gen.run(self.manifest((1,)), self.fake(), out_dir=out, raw_dir=raw, model="m")
        self.assertTrue((out / "slide-01.png").is_file())
        self.assertEqual(self.calls[0]["output_dir"], str(raw))

    def test_only(self):
        res = gen.run(self.manifest(), self.fake(), model="m", only=[2])
        self.assertEqual(res, [(2, "OK")])
        self.assertFalse((self.root / "renders" / "slide-01.png").exists())

    def test_existing_not_overwritten(self):
        (self.root / "renders").mkdir()
        keep = self.root / "renders" / "slide-01.png"
        keep.write_bytes(b"approved")
        res = gen.run(self.manifest(), self.fake(), model="m")
        self.assertEqual(res, [(1, "exists"), (2, "OK")])
        self.assertEqual(keep.read_bytes(), b"approved")
        self.assertEqual(len(self.calls), 1)

    def test_missing_prompt(self):
        m = self.manifest(write=False)
        res = gen.run(m, self.fake(), model="m")
        self.assertEqual(len(res), 2)
        self.assertTrue(res[0][1].startswith("FAIL missing prompt "))
        self.assertEqual(self.calls, [])

    def test_all_tries_fail_others_continue(self):
        def g(prompt, **kw):
            self.calls.append(prompt)
            if "PROMPT 1" in prompt:
                return "ERR quota"
            return f"OK local: {self.src}"
        res = gen.run(self.manifest(), g, model="m", tries=3, workers=1)
        self.assertEqual(res[0][0], 1)
        self.assertEqual(res[0][1], "FAIL ERR quota")
        self.assertEqual(res[1], (2, "OK"))
        self.assertEqual(sum("PROMPT 1" in c for c in self.calls), 3)

    def test_exception_then_success(self):
        state = {"n": 0}

        def g(**kw):
            state["n"] += 1
            if state["n"] < 3:
                raise RuntimeError("boom")
            return f"OK local: {self.src}"
        res = gen.run(self.manifest((1,)), g, model="m", tries=3)
        self.assertEqual(res, [(1, "OK")])
        self.assertEqual(state["n"], 3)

    def test_exception_exhausted_message(self):
        def g(**kw):
            raise RuntimeError("boom")
        res = gen.run(self.manifest((1,)), g, model="m", tries=2)
        self.assertIn("boom", res[0][1])
        self.assertTrue(res[0][1].startswith("FAIL"))

    def test_ok_without_local_is_failure(self):
        res = gen.run(self.manifest((1,)), lambda **kw: "OK but no path", model="m", tries=1)
        self.assertTrue(res[0][1].startswith("FAIL"))

    def test_error_truncated_200(self):
        res = gen.run(self.manifest((1,)), lambda **kw: "ERR " + "x" * 500, model="m", tries=1)
        self.assertEqual(len(res[0][1]), len("FAIL ") + 200)

    def test_style_only_when_accepted(self):
        seen = {}

        def g(prompt, style, **kw):
            seen.update(style=style)
            return f"OK local: {self.src}"
        gen.run(self.manifest((1,)), g, model="m")
        self.assertEqual(seen["style"], "None")

    def test_kwargs_generator_gets_no_style(self):
        got = {}

        def g(**kw):
            got.update(kw)
            return f"OK local: {self.src}"
        gen.run(self.manifest((1,)), g, model="m")
        self.assertNotIn("style", got)

    def test_no_model_raises(self):
        with self.assertRaises(ValueError) as cm:
            gen.run(self.manifest(), self.fake())
        self.assertIn("no model: pass --model or set image_model in the house standard", str(cm.exception))

    def test_mode_passed(self):
        gen.run(self.manifest((2,)), self.fake(), model="m", mode="fast", resolution="4K")
        self.assertEqual((self.calls[0]["mode"], self.calls[0]["resolution"]), ("fast", "4K"))

    def test_workers_keep_manifest_order(self):
        res = gen.run(self.manifest((1, 2, 3, 4)), self.fake(), model="m", workers=4)
        self.assertEqual([n for n, _ in res], [1, 2, 3, 4])


class LoadGeneratorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._path = list(sys.path)
        sys.modules.pop("mcp_image_server", None)
        self.addCleanup(self.restore)

    def restore(self):
        sys.modules.pop("mcp_image_server", None)
        sys.path[:] = self._path

    def write(self, body):
        (Path(self.tmp.name) / "mcp_image_server.py").write_text(body, encoding="utf-8")

    def test_plain_function(self):
        self.write("def generate_image(**kw):\n    return 'OK plain'\n")
        g = gen.load_generator(self.tmp.name)
        self.assertEqual(g(), "OK plain")

    def test_unwraps_fn(self):
        self.write("class W:\n    def fn(self, **kw):\n        return 'OK unwrapped'\n"
                   "    def __call__(self, **kw):\n        return 'wrapped'\n"
                   "generate_image = W()\n")
        self.assertEqual(gen.load_generator(self.tmp.name)(), "OK unwrapped")

    def test_none_dir(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(RuntimeError) as cm:
                gen.load_generator(None)
        self.assertIn("no image client: set image_client in the house standard or DECKKIT_IMAGE_CLIENT", str(cm.exception))

    def test_import_failure_names_dir(self):
        with self.assertRaises(RuntimeError) as cm:
            gen.load_generator(self.tmp.name)
        self.assertIn(self.tmp.name, str(cm.exception))


class CliTest(Base):
    def run_cli(self, argv, generator=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(gen, "load_generator", return_value=generator or self.fake()):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def house(self, **kw):
        h = {"seller": "S", "preset": "p", "image_client": "/x", "image_model": "hm"}
        h.update(kw)
        p = self.root / "house.md"
        p.write_text("```json\n" + json.dumps(h) + "\n```\n", encoding="utf-8")
        return p

    def test_ok_lines_and_house_model(self):
        m = self.manifest()
        rc, out, _ = self.run_cli(["gen", str(m), "--house", str(self.house()), "--ver", "r1"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.split("\n")[:2], ["01 OK", "02 OK"])
        self.assertEqual(self.calls[0]["model"], "hm")

    def test_model_flag_wins(self):
        m = self.manifest((1,))
        self.run_cli(["gen", str(m), "--house", str(self.house()), "--model", "cli"])
        self.assertEqual(self.calls[0]["model"], "cli")

    def test_exists_and_fail_exit_1(self):
        m = self.manifest(write=False)
        (self.root / "prompts" / "slide-01.md").write_text("P", encoding="utf-8")
        (self.root / "renders").mkdir()
        (self.root / "renders" / "slide-01.png").write_bytes(b"x")
        rc, out, _ = self.run_cli(["gen", str(m), "--house", str(self.house())])
        self.assertEqual(rc, 1)
        lines = out.strip().split("\n")
        self.assertEqual(lines[0], "01 exists")
        self.assertTrue(lines[1].startswith("02 FAIL missing prompt"))

    def test_no_model_error_exit_1(self):
        m = self.manifest()
        rc, _, err = self.run_cli(["gen", str(m), "--house", str(self.house(image_model=None))])
        self.assertEqual(rc, 1)
        self.assertIn("no model", err)

    def test_only_flag(self):
        m = self.manifest()
        rc, out, _ = self.run_cli(["gen", str(m), "--house", str(self.house()), "--only", "2"])
        self.assertEqual(out.strip(), "02 OK")


class SilentFailureTest(Base):
    def gen_with(self, data_for_attempt, tries=1, ver=None):
        files = []
        def g(prompt, model, mode, aspect, resolution, output_format, output_dir, refs):
            i = len(self.calls)
            self.calls.append(1)
            p = self.root / f"out{i}.bin"
            p.write_bytes(data_for_attempt(i))
            files.append(p)
            return f"OK local: {p}"
        return gen.run(self.manifest(ns=(1,)), g, model="m", tries=tries, ver=ver)

    def test_only_unknown_slide_raises(self):
        with self.assertRaisesRegex(ValueError, "9"):
            gen.run(self.manifest(), self.fake(), model="m", only=[2, 9])

    def test_square_png_is_failed_attempt(self):
        from PIL import Image
        import io as _io
        b = _io.BytesIO()
        Image.new("RGB", (100, 100)).save(b, "PNG")
        res = self.gen_with(lambda i: b.getvalue())
        self.assertTrue(res[0][1].startswith("FAIL bad image"), res)
        self.assertFalse((self.root / "renders" / "slide-01.png").exists())

    def test_zero_byte_and_corrupt_fail(self):
        for data in (b"", b"not an image at all"):
            res = self.gen_with(lambda i: data)
            self.assertTrue(res[0][1].startswith("FAIL bad image"), res)

    def test_bad_then_good_retries(self):
        res = self.gen_with(lambda i: b"" if i == 0 else PNG, tries=2)
        self.assertEqual(res, [(1, "OK")])
        self.assertEqual(len(self.calls), 2)

    def test_jpeg_converted_to_png_on_copy(self):
        from PIL import Image
        import io as _io
        b = _io.BytesIO()
        Image.new("RGB", (160, 90), "red").save(b, "JPEG")
        res = self.gen_with(lambda i: b.getvalue())
        self.assertEqual(res, [(1, "OK")])
        with Image.open(self.root / "renders" / "slide-01.png") as im:
            self.assertEqual(im.format, "PNG")


if __name__ == "__main__":
    unittest.main()


class NoDuplicateJobTest(Base):
    """2026-10-31: one deck render made ~94 paid jobs for 13 slides. A wait that ran out
    came back as an error, gen resubmitted, and a second gen run on the same version
    resubmitted everything again. A job that has a uuid is collected, never resubmitted."""

    def pending(self, uuid="job-1"):
        def g(prompt, model, mode, aspect, resolution, output_format, output_dir, refs):
            self.calls.append(prompt)
            return f"PENDING (still rendering)\nuuid: {uuid}\nPolling exceeded"
        return g

    def fetch_ok(self):
        self.fetched = []
        def f(uuid, output_format, output_dir):
            self.fetched.append(uuid)
            return f"OK\nlocal: {self.src}\nuuid: {uuid}"
        return f

    def test_pending_is_fetched_not_resubmitted(self):
        res = gen.run(self.manifest((1,)), self.pending(), fetcher=self.fetch_ok(), model="m", ver="r1", tries=3)
        self.assertEqual(res, [(1, "OK")])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.fetched, ["job-1"])

    def test_poll_error_with_uuid_is_not_resubmitted(self):
        def g(prompt, model, mode, aspect, resolution, output_format, output_dir, refs):
            self.calls.append(prompt)
            return "ERROR (poll, uuid=job-9): History API request failed"
        res = gen.run(self.manifest((1,)), g, fetcher=self.fetch_ok(), model="m", ver="r1", tries=3)
        self.assertEqual(res, [(1, "OK")])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.fetched, ["job-9"])

    def test_job_failed_on_server_is_fail_not_pending_and_next_run_resubmits(self):
        # 2026-11-05: two slides failed on the server ("Image generation failed"); gen kept
        # reporting PENDING on every rerun, so the deck waited forever on a dead job.
        mp = self.manifest((1,))
        gen.run(mp, self.pending("job-5"), model="m", ver="r1", tries=1)
        self.fetched = []
        def f(uuid, output_format, output_dir):
            self.fetched.append(uuid)
            return f"ERROR (poll, uuid={uuid}): GeminiGen job {uuid} failed: Image generation failed"
        res = gen.run(mp, self.fake(), fetcher=f, model="m", ver="r1", tries=3)
        self.assertEqual(self.fetched, ["job-5"])
        self.assertTrue(res[0][1].startswith("FAIL"), res)
        self.assertIn("failed on the server", res[0][1])
        self.assertIn("Image generation failed", res[0][1])
        self.calls.clear()
        res = gen.run(mp, self.fake(), fetcher=self.fetch_ok(), model="m", ver="r1")
        self.assertEqual(res, [(1, "OK")])
        self.assertEqual(len(self.calls), 1)

    def test_pending_without_fetcher_fails_and_names_uuid(self):
        res = gen.run(self.manifest((1,)), self.pending("job-2"), model="m", ver="r1", tries=3)
        self.assertEqual(len(self.calls), 1)
        self.assertIn("job-2", res[0][1])
        self.assertTrue(res[0][1].startswith("PENDING"))

    def test_unknown_outcome_is_not_resubmitted(self):
        def g(prompt, model, mode, aspect, resolution, output_format, output_dir, refs):
            self.calls.append(prompt)
            return "ERROR (submit): GeminiGen submit outcome unknown (reset); not resubmitted"
        res = gen.run(self.manifest((1,)), g, model="m", ver="r1", tries=3)
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(res[0][1].startswith("FAIL"))

    def test_next_run_collects_recorded_job_instead_of_submitting(self):
        mp = self.manifest((1,))
        gen.run(mp, self.pending("job-3"), model="m", ver="r1", tries=1)
        self.calls.clear()
        res = gen.run(mp, self.fake(), fetcher=self.fetch_ok(), model="m", ver="r1")
        self.assertEqual(res, [(1, "OK")])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.fetched, ["job-3"])

    def test_changed_prompt_ignores_old_job(self):
        mp = self.manifest((1,))
        gen.run(mp, self.pending("job-4"), model="m", ver="r1", tries=1)
        (self.root / "prompts" / "slide-01.md").write_text("PROMPT 1 revised\n", encoding="utf-8")
        self.calls.clear()
        res = gen.run(mp, self.fake(), fetcher=self.fetch_ok(), model="m", ver="r1")
        self.assertEqual(res, [(1, "OK")])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.fetched, [])

    def test_second_run_on_same_version_is_refused_while_first_runs(self):
        lock = self.root / "renders" / "r1" / ".gen.lock"
        lock.parent.mkdir(parents=True)
        import os
        lock.write_text(str(os.getpid()), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "already rendering"):
            gen.run(self.manifest((1,)), self.fake(), model="m", ver="r1")
        self.assertEqual(self.calls, [])

    def test_stale_lock_from_dead_process_is_taken_over(self):
        lock = self.root / "renders" / "r1" / ".gen.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text("999999", encoding="utf-8")
        res = gen.run(self.manifest((1,)), self.fake(), model="m", ver="r1")
        self.assertEqual(res, [(1, "OK")])
        self.assertFalse(lock.exists())


class WebhookWaitTest(Base):
    """With a notifier, gen submits without waiting, sleeps until the webhook for that uuid
    arrives, then collects once. No polling loop, and never a second submit."""

    class Hook:
        def __init__(self, arrives=True):
            self.arrives, self.waited = arrives, []

        def wait(self, uuid, timeout):
            self.waited.append((uuid, timeout))
            return {"event": "IMAGE_GENERATION_COMPLETED"} if self.arrives else None

    def gen_nowait(self):
        def g(prompt, model, mode, aspect, resolution, output_format, output_dir, refs,
              wait=True):
            self.calls.append(dict(wait=wait))
            return "PENDING (submitted, not waiting)\nuuid: job-w"
        return g

    def fetch(self, result="OK"):
        self.fetched = []
        def f(uuid, output_format, output_dir):
            self.fetched.append(uuid)
            return f"OK\nlocal: {self.src}\nuuid: {uuid}" if result == "OK" else f"PENDING\nuuid: {uuid}"
        return f

    def test_waits_for_webhook_then_collects(self):
        hook = self.Hook()
        res = gen.run(self.manifest((1,)), self.gen_nowait(), fetcher=self.fetch(), notifier=hook,
                      model="m", ver="r1")
        self.assertEqual(res, [(1, "OK")])
        self.assertEqual(self.calls, [dict(wait=False)])
        self.assertEqual(hook.waited[0][0], "job-w")
        self.assertEqual(self.fetched, ["job-w"])

    def test_no_webhook_in_time_checks_once_and_never_resubmits(self):
        hook = self.Hook(arrives=False)
        res = gen.run(self.manifest((1,)), self.gen_nowait(), fetcher=self.fetch("PENDING"), notifier=hook,
                      model="m", ver="r1", tries=3)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.fetched, ["job-w"])
        self.assertTrue(res[0][1].startswith("PENDING"))

    def test_generator_without_webhook_support_keeps_old_path(self):
        res = gen.run(self.manifest((1,)), self.fake(), notifier=self.Hook(), model="m", ver="r1")
        self.assertEqual(res, [(1, "OK")])


class LoadNotifierTest(unittest.TestCase):
    """snapgen posts every job of the account to ONE registered URL; one always-on receiver
    (geminigen-api-client scripts.webhook_events) writes each event to a local file. gen
    waits on that file. No live receiver -> no notifier, gen polls (2026-11-01: a per-run
    quick tunnel got no event and gen sat 15 min per slide)."""

    CLIENT = os.environ.get("DECKKIT_TEST_CLIENT", "/Users/alisadikin/Drive-D/claude-plugin/geminigen-api-client")

    def setUp(self):
        if not Path(self.CLIENT, "scripts", "webhook_events.py").is_file():
            self.skipTest("image client not installed")
        self.tmp = Path(tempfile.mkdtemp())
        self.env = mock.patch.dict(os.environ, {"GEMINIGEN_EVENTS_DIR": str(self.tmp)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_no_live_receiver_means_no_notifier(self):
        (self.tmp / ".receiver.pid").write_text("999999")
        self.assertIsNone(gen.load_notifier(self.CLIENT))

    def test_live_receiver_gives_a_waiter_on_event_files(self):
        (self.tmp / ".receiver.pid").write_text(str(os.getpid()))
        hook = gen.load_notifier(self.CLIENT)
        self.assertIsNotNone(hook)
        job = "83e7f4ec-d571-11f1-ab95-da29abe6cfb9"
        (self.tmp / f"{job}.json").write_text(json.dumps({"event_name": "IMAGE_GENERATION_COMPLETED"}))
        self.assertEqual(hook.wait(job, 2)["event_name"], "IMAGE_GENERATION_COMPLETED")
        self.assertIsNone(hook.wait("00000000-0000-0000-0000-000000000000", 0.2))
        hook.close()

    def test_waiter_binds_no_port(self):
        (self.tmp / ".receiver.pid").write_text(str(os.getpid()))
        hook = gen.load_notifier(self.CLIENT)
        self.assertFalse(hasattr(hook, "local_url"))
        hook.close()


class FitRefsTest(unittest.TestCase):
    """2026-11-24 (Natuna deck): a 30.5 MB environment ref failed the submit with
    "exceeds 10 MB cap for this endpoint". gen now sends a smaller JPEG copy of any ref over
    the cap and leaves small refs and the original file untouched."""

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = Path(self._t.name)

    def test_small_ref_passes_unchanged(self):
        from PIL import Image
        p = self.dir / "small.png"
        Image.new("RGB", (64, 64), (10, 20, 30)).save(p)
        self.assertEqual(gen.fit_refs([str(p)], self.dir / "raw"), [str(p)])

    def test_large_ref_gets_smaller_copy(self):
        from PIL import Image
        import random
        p = self.dir / "big.png"
        rnd = random.Random(1)
        img = Image.frombytes("RGB", (900, 900), bytes(rnd.getrandbits(8) for _ in range(900 * 900 * 3)))
        img.save(p)
        cap = p.stat().st_size // 2
        out = gen.fit_refs([str(p)], self.dir / "raw", cap=cap)
        self.assertNotEqual(out[0], str(p))
        self.assertLessEqual(Path(out[0]).stat().st_size, cap)
        self.assertTrue(p.is_file())

    def test_none_and_empty(self):
        self.assertIsNone(gen.fit_refs(None, self.dir))
        self.assertIsNone(gen.fit_refs([], self.dir))

    # Review 2026-12-20: house style refs go into every slide and _one runs on 4 threads, so the
    # same oversized ref was rewritten in place by several threads at once; two refs sharing a
    # stem overwrote each other; transparency turned black and phone EXIF rotation was dropped.

    def test_same_stem_in_two_folders_gives_two_copies(self):
        from PIL import Image
        (self.dir / "a").mkdir(); (self.dir / "b").mkdir()
        pa, pb = self.dir / "a" / "bg.png", self.dir / "b" / "bg.png"
        Image.new("RGB", (40, 40), (255, 0, 0)).save(pa)
        Image.new("RGB", (40, 40), (0, 0, 255)).save(pb)
        oa, ob = gen.fit_refs([str(pa), str(pb)], self.dir / "raw", cap=1)
        self.assertNotEqual(oa, ob)
        self.assertGreater(Image.open(oa).getpixel((20, 20))[0], 200)
        self.assertGreater(Image.open(ob).getpixel((20, 20))[2], 200)

    def test_many_threads_on_one_ref_all_get_a_whole_file(self):
        from concurrent.futures import ThreadPoolExecutor
        from PIL import Image
        import random
        p = self.dir / "style.png"
        rnd = random.Random(2)
        Image.frombytes("RGB", (600, 600), bytes(rnd.getrandbits(8) for _ in range(600 * 600 * 3))).save(p)
        with ThreadPoolExecutor(8) as ex:
            outs = list(ex.map(lambda _: gen.fit_refs([str(p)], self.dir / "raw", cap=1)[0], range(16)))
        self.assertEqual(len(set(outs)), 1)
        Image.open(outs[0]).load()  # a truncated JPEG raises here
        left = sorted(f.name for f in (self.dir / "raw" / "refs-fit").iterdir())
        self.assertEqual(left, [Path(outs[0]).name], "temporary files left behind")

    def test_transparent_ref_becomes_white_not_black(self):
        from PIL import Image
        p = self.dir / "cutout.png"
        Image.new("RGBA", (40, 40), (0, 0, 0, 0)).save(p)
        out = gen.fit_refs([str(p)], self.dir / "raw", cap=1)[0]
        self.assertTrue(all(c > 240 for c in Image.open(out).getpixel((20, 20))))

    def test_phone_photo_rotation_is_kept(self):
        from PIL import Image
        p = self.dir / "phone.jpg"
        exif = Image.Exif(); exif[0x0112] = 6  # stored landscape, shown portrait
        Image.new("RGB", (200, 100), (90, 90, 90)).save(p, exif=exif)
        out = gen.fit_refs([str(p)], self.dir / "raw", cap=1)[0]
        self.assertEqual(Image.open(out).size, (100, 200))
