"""End-to-end checks on fresh vector plots. No project fixtures or installed styles."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pymupdf as pdf
from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workflow_v3"))
from cad.plot_roles import extract
from studio.common import read, write, CODES
from zero_sample import generate, verify


def sheet(path, shift=0, stray=None, hidden=True):
    with pdf.open() as doc:
        page = doc.new_page(width=280, height=170)
        for name, rect in (
            ("图名|01-彩平出图框", (4 + shift, 4, 270, 165)),
            ("红线", (12, 12, 259, 152)),
            ("建筑轮廓", (20, 20, 60, 70)),
            ("草坪边界", (30, 80, 68, 135)),
            ("水池边界", (169, 30, 240, 117)),
            ("铺装边界", (112, 12, 132, 152)),
        ):
            page.draw_rect(rect, oc=doc.add_ocg(name))
        if stray is not None:
            page.draw_rect((15, 18, 255, 149), oc=doc.add_ocg(stray), fill=(0, 0, 0))
        if hidden:
            page.draw_rect((13, 13, 249, 142), oc=doc.add_ocg("铺装排版", on=False), fill=(0, 0, 0))
        doc.save(path)


class IsolatedPlot(unittest.TestCase):
    @settings(max_examples=6, deadline=None)
    @given(st.sampled_from(["中空线", "消防车道", "图层 1", "采样点", "水池边界旧", "绿地参考"]))
    def test_unrecognized_layers_and_sibling_answers_are_inert(self, stray):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sheet(root / "a.pdf", hidden=False)
            sheet(root / "b.pdf", stray=stray)
            doc = generate([root / "a.pdf"], root / "one", dpi=96, compare=True)
            for filename in (
                "a.psd",
                "b.psd",
                "samples.json",
                "observations.json",
                "truth.npy",
                "material.png",
            ):
                (root / filename).write_bytes(b"invalid data")
            with patch.dict("os.environ", {"LANDSCAPE_STYLE_LIBRARY": str(root / "absent")}):
                second = generate([root / "b.pdf"], root / "two", dpi=96, compare=True)
            self.assertNotEqual(doc["inputs"], second["inputs"])
            first, a = verify(root / "one")
            other, b = verify(root / "two")
            self.assertEqual(first["materialDigest"], other["materialDigest"])
            self.assertFalse(other["trained"] or other["samples"] or other["releaseReady"])
            self.assertEqual(other["files"], first["files"])
            np.testing.assert_array_equal(a, b)
            self.assertEqual(a[60, 45], CODES["building"])
            self.assertEqual(a[80, 252], CODES["water"])

    @settings(max_examples=6, deadline=None)
    @given(st.integers(7, 36))
    def test_same_paper_different_frame_is_rejected(self, delta):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sheet(root / "one.pdf")
            sheet(root / "two.pdf", shift=delta)
            with self.assertRaisesRegex(ValueError, "图框位置"):
                generate([root / "one.pdf", root / "two.pdf"], root / "out", dpi=96)
            self.assertFalse((root / "out").exists())

    @settings(max_examples=8, deadline=None)
    @given(
        st.sampled_from(
            [
                "materials.png",
                "review.png",
                "faces.json",
                "structural.png",
                "structure_only.png",
                "preview.png",
                "samples",
                "engine",
            ]
        )
    )
    def test_reject_changed_proposal(self, key):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "sealed"
            sheet(root / "i.pdf")
            generate([root / "i.pdf"], out, dpi=96, compare=True)
            verify(out)
            if "." in key:
                with (out / key).open("ab") as f:
                    f.write(b"x")
            else:
                data = read(out / "prediction.json")
                data[key] = 1
                write(out / "prediction.json", data)
            with self.assertRaises(ValueError):
                verify(out)

    def test_flattened_or_raster_reference_is_rejected(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.pdf"
            with pdf.open() as d:
                p = d.new_page()
                p.draw_rect((5, 5, 155, 260))
                d.save(path)
            with self.assertRaisesRegex(ValueError, "可见图层"):
                extract([path], 96)
            with pdf.open() as d:
                p = d.new_page()
                p.draw_rect((5, 5, 155, 260), oc=d.add_ocg("铺装边界"))
                p.insert_image((10, 10, 110, 110), pixmap=pdf.Pixmap(pdf.csRGB, 2, 2, bytes(12), False))
                d.save(path)
            with self.assertRaisesRegex(ValueError, "矢量"):
                extract([path], 96)
