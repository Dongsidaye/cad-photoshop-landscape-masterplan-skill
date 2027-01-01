"""Counterexamples for missing context and project-independent regression tests."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import cv2
import ezdxf
import numpy as np
from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workflow_v3"))
from cad.zero_vectors import extract_vector
from cad.plot_roles import role
from studio.common import CODES
from studio.zero import propose, infer_faces, peripheral
from test_zero_vectors import rectangle, canvas_point


def pair(root, x=50, y=50, quarter=0, bad=None):
    host = ezdxf.new()
    reference = ezdxf.new()
    rectangle(host.modelspace(), "图框", 0, 0, 130, 130)
    rectangle(host.modelspace(), "铺装边界", 2, 2, 120, 120)
    # Pointing the stored filename outside the folder must never make the
    # loader open that path. Only the explicitly selected file is permitted.
    host.add_xref_def("../missing/road.dxf", "link")
    obj = host.modelspace().add_blockref("link", (x, y), dxfattribs={"rotation": quarter * 90})
    reference.header["$INSBASE"] = (100, 200, 0)
    rectangle(reference.modelspace(), "现状综合", 100, 200, 8, 15)
    rectangle(reference.modelspace(), "草坪边界", 108, 210, 8, 10)
    host.layers.new("link|草坪边界").off()
    if bad == "hidden":
        obj.dxf.invisible = 1
    if bad == "duplicate":
        host.modelspace().add_blockref("link", (41, 59))
    if bad == "array":
        obj.dxf.column_count = 2
        obj.dxf.column_spacing = 5
    if bad == "nested":
        reference.add_xref_def("other.dxf", "nested")
        reference.modelspace().add_blockref("nested", (0, 0))
    host.saveas(root / "host.dxf")
    reference.saveas(root / ("other.dxf" if bad == "name" else "road.dxf"))
    return root / "host.dxf", root / ("other.dxf" if bad == "name" else "road.dxf")


def ring(width, green=False, with_core=True):
    bands = {}

    def rect(k, a, b, c, d):
        m = bands.setdefault(k, np.zeros((250, 350), "u1"))
        cv2.rectangle(m, (a, b), (c, d), 32, 1)

    rect("site", 12, 12, 336, 234)
    rect("site", 12 + width, 12 + width, 336 - width, 234 - width)
    rect("kerb", 12 + width, 12 + width, 336 - width, 234 - width)
    rect("joint", 90, 70, 120, 103)
    if with_core:
        rect("building", 165, 90, 209, 157)
    if green:
        rect("turf", 12, 12, 336, 234)
    return bands


class Context(unittest.TestCase):
    @settings(max_examples=8, deadline=None)
    @given(st.integers(28, 90), st.integers(28, 90), st.integers(0, 3))
    def test_xref_placement_and_visibility(self, x, y, quarter):
        with TemporaryDirectory() as tmp:
            host, ref = pair(Path(tmp), x, y, quarter)
            inks, records = extract_vector(host, 96, reference=ref)
            self.assertNotIn("turf", inks)
            self.assertEqual(role("link$0$0-现状综合"), "context")
            dx, dy = [(8, 0), (0, 8), (-8, 0), (0, -8)][quarter]
            for u, v in [(x, y), (x + dx, y + dy)]:
                j, i = canvas_point(records[0], u, v)
                self.assertTrue(inks["context"][i - 1 : i + 2, j - 1 : j + 2].any())
            self.assertTrue(records[0]["reference"]["sha256"])
            self.assertNotIn("context", extract_vector(host, 96)[0])

    @given(st.sampled_from(["duplicate", "hidden", "name", "array", "nested", "remote"]))
    @settings(deadline=None)
    def test_ambiguous_and_detached_reference_rejected(self, bad):
        with TemporaryDirectory() as tmp:
            h, r = pair(Path(tmp), x=5000 if bad == "remote" else 62, bad=bad)
            with self.assertRaisesRegex(ValueError, "外参"):
                extract_vector(h, 96, reference=r)

    @settings(max_examples=7, deadline=None)
    @given(st.integers(12, 25))
    def test_ring_requires_separate_core_and_preserves_green(self, width):
        point = (110, 12 + width // 2)
        m, q, _, _ = propose(ring(width), 200)
        self.assertEqual(m[point], CODES["hard"])
        self.assertTrue(q[point])
        self.assertEqual(m[120, 180], CODES["building"])
        for data in [ring(width, green=True), ring(width, with_core=False)]:
            self.assertNotEqual(propose(data, 200)[0][point], CODES["hard"])

    @settings(max_examples=8, deadline=None)
    @given(st.integers(52, 112))
    def test_paths_end_at_floor_only_facade(self, x):
        b = {"kerb": np.zeros((200, 300), "u1")}
        cv2.rectangle(b["kerb"], (15, 15), (277, 180), 255, 1)
        cv2.line(b["kerb"], (x, 15), (x, 68), 255, 1)
        cv2.line(b["kerb"], (x, 131), (x, 180), 255, 1)
        b["floor"] = np.zeros_like(b["kerb"])
        cv2.rectangle(b["floor"], (x - 11, 68), (x + 19, 131), 255, 1)
        ids = infer_faces(b, 200)[0]
        self.assertNotEqual(ids[80, x - 20], ids[80, x + 28])
        m, q, _, _ = propose(b, 200)
        self.assertEqual(m[83, x], CODES["building"])
        self.assertTrue(q[83, x])
        b["building"] = np.zeros_like(b["floor"])
        cv2.rectangle(b["building"], (x - 20, 50), (x + 30, 150), 255, 1)
        self.assertEqual(propose(b, 200)[0][58, x], CODES["building"])

    @settings(max_examples=9, deadline=None)
    @given(st.integers(2, 19))
    def test_context_is_not_a_ground_label(self, pad):
        b = ring(16)
        b.pop("site")
        before = propose(b, 200)[0]
        ink = np.zeros_like(before)
        cv2.rectangle(ink, (pad, pad), (341 - pad, 240 - pad), 255, 1)
        b["context"] = ink
        np.testing.assert_array_equal(propose(b, 200)[0], before)
        self.assertFalse(peripheral({"context": ink}, 1).any())
