"""Independent, drawn-from-scratch CAD fixtures. No reference drawing or user samples."""

import sys
import unittest
from pathlib import Path

import cv2
import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workflow_v3"))
from cad.plot_roles import role
from studio.common import CODES
from studio.zero import propose


def court(dx=0, dy=0, s=1):
    data = {}

    def box(name, x, y, r, b):
        a = data.setdefault(name, np.zeros((190 * s, 300 * s), np.uint8))
        cv2.rectangle(a, ((x + dx) * s, (y + dy) * s), ((r + dx) * s, (b + dy) * s), 30, s)

    box("site", 15, 15, 263, 158)
    box("building", 29, 28, 77, 70)
    box("kerb", 110, 15, 138, 158)
    for y in range(19, 157, 4):
        box("paving", 110, y, 138, y)
    box("turf", 37, 90, 90, 138)
    box("pool", 164, 50, 242, 119)
    box("rim", 164, 50, 242, 119)
    for x in range(167, 242, 4):
        box("pool_detail", x, 52, x, 117)
    return data


class RawCad(unittest.TestCase):
    @settings(max_examples=22, deadline=None)
    @given(st.integers(0, 18), st.integers(0, 14), st.integers(1, 2))
    def test_cad_only(self, x, y, s):
        data = court(x, y, s)
        a = propose(data, 200 * s)[0]
        for i, j, code in [(40, 41, "building"), (121, 63, "hard"), (61, 111, "lawn"), (187, 68, "water")]:
            self.assertEqual(a[(y + j) * s, (x + i) * s], CODES[code])
        self.assertEqual(a[1, 1], 0)
        self.assertIn(a[(y + 76) * s, (x + 92) * s], [CODES["lawn"], CODES["shrub"]])

    @settings(max_examples=15, deadline=None)
    @given(st.integers(1, 254), st.integers(25, 140))
    def test_stray_ink(self, level, pos):
        b = court()
        a = propose(b, 200)[0]
        b["detail"] = np.full_like(a, level)
        b["paving"][pos, 98] = level
        c = propose(dict(reversed(list(b.items()))), 200)[0]
        self.assertTrue(np.array_equal(a, c))

    @settings(max_examples=6, deadline=None)
    @given(st.integers(3, 5))
    def test_open_redline_seal(self, gap):
        b = court()
        b["site"][15, 42 : 42 + gap] = 0
        a = propose(b, 200)[0]
        self.assertIn(a[82, 38], (CODES["shrub"], CODES["lawn"]))
        self.assertFalse(a[0].any())

    @settings(max_examples=8, deadline=None)
    @given(st.integers(12, 26))
    def test_interrupted_pool_rim(self, gap):
        b = court()
        del b["pool_detail"], b["pool"]
        cv2.rectangle(b["rim"], (169, 55), (237, 114), 30, 1)
        cv2.rectangle(b["rim"], (160, 45), (164 + gap, 50 + gap), 0, -1)
        a = propose(b, 200)[0]
        self.assertEqual(a[78, 203], CODES["water"])
        self.assertNotEqual(a[64, 151], CODES["water"])
        self.assertNotEqual(a[32, 203], CODES["water"])

    @settings(max_examples=8, deadline=None)
    @given(st.integers(112, 141))
    def test_local_track_does_not_swallow_garden(self, height):
        b = court()
        a = np.zeros_like(b["site"])
        cv2.rectangle(a, (22, 77), (58, 86), 36, -1)
        b["track"] = a
        c = propose(b, 200)[0]
        self.assertNotEqual(c[height, 99], CODES["track"])

    @settings(max_examples=8, deadline=None)
    @given(st.integers(7, 13))
    def test_dashed_site_no_grass_role(self, gap):
        b = court()
        del b["turf"]
        for p in range(28, 236, 32):
            b["site"][15, p : p + gap] = 0
        material, review, audit, _ = propose(b, 200)
        self.assertTrue(audit["usedSite"])
        self.assertEqual(material[105, 52], CODES["shrub"])
        self.assertTrue(review[105, 52])
        self.assertFalse(material[2].any())

    @settings(max_examples=8, deadline=None)
    @given(st.integers(6, 20))
    def test_clipped_corridor_and_context(self, width):
        b = court()
        frame = np.zeros_like(b["kerb"])
        cv2.rectangle(frame, (3, 3), (296, 186), 20, 1)
        b["frame"] = frame
        for y in [164, 164 + width]:
            cv2.line(b["kerb"], (3, y), (296, y), 25, 1)
        m = propose(b, 200)[0]
        self.assertEqual(m[164 + width // 2, 148], CODES["hard"])
        self.assertEqual(m[189, 148], 0)
        self.assertEqual(m[102, 284], 0)
        del b["frame"]
        self.assertNotEqual(propose(b, 200)[0][164 + width // 2, 148], CODES["hard"])

    @settings(max_examples=10, deadline=None)
    @given(st.integers(170, 189))
    def test_pool_composite_closure(self, x):
        b = court()
        del b["pool_detail"], b["pool"]
        b["rim"][:] = 0
        b["water"] = np.zeros_like(b["site"])
        cv2.line(b["water"], (x, 50), (242, 50), 30, 1)
        cv2.line(b["water"], (x, 119), (242, 119), 30, 1)
        cv2.line(b["rim"], (x, 50), (x, 119), 30, 1)
        cv2.line(b["kerb"], (242, 50), (242, 119), 30, 1)
        m = propose(b, 200)[0]
        self.assertEqual(m[83, 201], CODES["water"])
        self.assertNotEqual(m[58, 151], CODES["water"])

    @settings(max_examples=6, deadline=None)
    @given(st.integers(16, 24))
    def test_floor_and_front_garden(self, strip):
        b = court()
        b["floor"] = np.zeros_like(b["site"])
        cv2.rectangle(b["floor"], (30, 29), (76, 70 - strip), 32, 1)
        cv2.line(b["floor"], (54, 29), (54, 70 - strip), 32, 1)
        m, uncertain, _, _ = propose(b, 200)
        self.assertEqual(m[38, 48], CODES["building"])
        self.assertEqual(m[64, 48], CODES["building"])
        self.assertTrue(uncertain[64, 48])
        b.pop("floor")
        self.assertEqual(propose(b, 200)[0][64, 48], CODES["building"])

    @settings(max_examples=10, deadline=None)
    @given(st.integers(168, 234))
    def test_water_ornament_preserves_basin(self, x):
        b = court()
        b["water"] = np.zeros_like(b["site"])
        cv2.line(b["water"], (x, 50), (x, 119), 20, 3)
        m = propose(b, 200)[0]
        self.assertTrue(np.all(m[65:105, 182:229] == CODES["water"]))

    @given(
        st.sampled_from(
            [
                "中空线",
                "消防车道",
                "建筑地下室轮廓",
                "水景铺装排版大样",
                "铺装排版(旧)",
                "场地样本",
                "运动参考",
            ]
        )
    )
    def test_ambiguous_layers(self, name):
        self.assertIsNone(role("xref|01-" + name))
        self.assertEqual(role("XREF|1-水景铺装排版"), "pool_detail")
        self.assertEqual(role("XREF|1-构筑物（水景）"), "rim")
        self.assertEqual(role("1-铺装排版"), "paving")

    @settings(max_examples=12, deadline=None)
    @given(st.integers(35, 90))
    def test_open_margin(self, width):
        a = np.zeros((172, 280), np.uint8)
        cv2.rectangle(a, (width, 30), (202, 108), 30, 1)
        c = propose({"kerb": a}, 200)[0]
        self.assertFalse(c[:24].any() or c[-32:].any())
        self.assertNotEqual(c[72, 106], CODES["hard"])
