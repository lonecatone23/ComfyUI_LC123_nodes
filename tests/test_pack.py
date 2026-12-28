"""Tests for this pack. No GPU, no models, nothing to install. From the ComfyUI_windows_portable folder:

    python_embeded\\python.exe -s ComfyUI\\custom_nodes\\ComfyUI_LC123_nodes\\tests\\test_pack.py
"""
import ast
import contextlib
import importlib
import io
import os
import sys
import tempfile
import types
import unittest

PACK = os.path.abspath(os.environ.get("LC_TEST_PACK") or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
COMFY = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.argv = [sys.argv[0], "--cpu"]  # ComfyUI reads its settings from here
sys.path.insert(0, COMFY)
import comfy.options

comfy.options.enable_args_parsing()
_pkg = types.ModuleType("lc_pack")  # the pack without its __init__: no server, no banner, no routes
_pkg.__path__ = [PACK]
sys.modules["lc_pack"] = _pkg


def load(name):
    with contextlib.redirect_stdout(io.StringIO()):
        return importlib.import_module("lc_pack." + name)


def said(fn, *args, **kwargs):
    """(what fn returned, what it printed)"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = fn(*args, **kwargs)
    return result, out.getvalue()


def broken(*args, **kwargs):
    raise OSError("disk full")


class SigmaCurve(unittest.TestCase):
    def setUp(self):
        self.m = load("lc_sigma_curve")

    def run_node(self, preset, curve):
        return self.m.LCSigmaCurve().build(preset=preset, total_steps=4, curve=curve)["result"][0].tolist()

    def test_a_typo_stops_the_node(self):
        with self.assertRaisesRegex(ValueError, "value 2 .*0.7x"):
            self.run_node("Custom", "1, 0.7x, 0.4, 0.2, 0")

    def test_a_typo_in_an_unused_curve_does_not(self):
        self.assertEqual(self.run_node("simple", "1, 0.7x, 0"), self.run_node("simple", ""))

    def test_a_good_curve_comes_out_as_typed(self):
        for got, want in zip(self.run_node("Custom", "1, 0.75, 0.5, 0.25, 0"), (1, 0.75, 0.5, 0.25, 0)):
            self.assertAlmostEqual(got, want, places=5)

    def test_rough_beta_is_told_once(self):
        real, keep = sys.modules.get("scipy.stats"), self.m._beta_ppf(0.3, 0.6, 0.6)
        sys.modules["scipy.stats"] = None
        try:
            first, words = said(self.m._beta_ppf, 0.3, 0.6, 0.6)
            _, again = said(self.m._beta_ppf, 0.4, 0.6, 0.6)
        finally:
            sys.modules.pop("scipy.stats")
            if real is not None:
                sys.modules["scipy.stats"] = real
        self.assertIn("approximation", words)
        self.assertEqual(again, "")
        self.assertAlmostEqual(first, keep, delta=0.05)


class WeightedPrompt(unittest.TestCase):
    def test_token_count(self):
        import torch
        m, state = load("lc_weighted_prompt"), {}
        m._txt_probe(lambda x: x, state)(torch.zeros(1, 7, 2))
        self.assertEqual(state["txtlen"], 7)

    def test_a_failed_count_is_told_once(self):
        m = load("lc_weighted_prompt")
        forward = m._txt_probe(lambda x: x, {})
        result, words = said(forward, "not a tensor")
        self.assertEqual(result, "not a tensor")
        self.assertIn("word weights", words)
        self.assertEqual(said(forward, "not a tensor")[1], "")


class Previews(unittest.TestCase):
    def test_a_failed_preview_keeps_the_result(self):
        import torch
        picture = torch.zeros(1, 8, 8, 3)
        for name in ("lc_apply_lut", "lc_directional_blur", "lc_image_tools", "lc_text_overlay", "lc_watermark"):
            with self.subTest(name):
                out, words = said(load(name)._preview, types.SimpleNamespace(save_images=broken), picture)
                self.assertIs(out["result"][0], picture)
                self.assertIn("disk full", words)


class Saving(unittest.TestCase):
    def test_save_text_never_overwrites(self):
        cls = next(c for c in load("lc_save_text").NODE_CLASS_MAPPINGS.values())
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "note_00001.txt"), "w").close()
            listdir = os.listdir
            os.listdir = broken  # even when the folder can't be listed
            try:
                path = cls()._next_path(d, "note", "txt")[0]
            finally:
                os.listdir = listdir
            self.assertEqual(os.path.basename(path), "note_00002.txt")


class Source(unittest.TestCase):
    def test_every_file_compiles(self):
        for name in sorted(os.listdir(PACK)):
            if name.endswith(".py"):
                with open(os.path.join(PACK, name), encoding="utf-8") as f:
                    ast.parse(f.read(), name)

    def test_a_route_that_fails_to_load_says_so(self):
        """Buttons and panels that die at startup must leave a line in the console."""
        silent = []
        for name in sorted(os.listdir(PACK)):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(PACK, name), encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for node in tree.body:
                if isinstance(node, ast.Try) and "PromptServer" in ast.dump(node):
                    silent += [f"{name}:{h.lineno}" for h in node.handlers if all(isinstance(x, ast.Pass) for x in h.body)]
        self.assertEqual(silent, [])


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], "-v"])
