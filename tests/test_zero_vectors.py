"""Exercise raw CAD extraction exclusively with generated DXFs."""

import hashlib
import json
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import ezdxf
import numpy as np

try:
    from hypothesis import given, settings, strategies as st
except ImportError:
    given = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workflow_v3"))
from cad.zero_vectors import extract_vector


def rectangle(space, layer, x, y, width, height):
    return space.add_lwpolyline(
        [(x, y), (x + width, y), (x + width, y + height), (x, y + height)],
        close=True,
        dxfattribs={"layer": layer},
    )


def extract_fixture(doc, dpi=96, frame=None):
    with tempfile.TemporaryDirectory() as temporary:
        source = Path(temporary) / "generated.dxf"
        doc.saveas(source)
        bands, records = extract_vector(source, dpi, frame)
        assert records[0]["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
        json.dumps(records, allow_nan=False)
        return bands, records[0]


def canvas_point(record, x, y):
    transform = record["transform"]
    offset = np.asarray([x, y, 0]) - transform["origin_wcs"]
    return tuple(
        round(np.dot(offset, transform[axis]) * transform["pixels_per_unit"])
        for axis in ("right_wcs", "down_wcs")
    )


def shifted_drawing(left, bottom, unit):
    doc = ezdxf.new()
    model = doc.modelspace()
    rectangle(model, "TK", left, bottom, 120 * unit, 80 * unit)
    rectangle(model, "铺装边界", left + 20 * unit, bottom + 20 * unit, 60 * unit, 40 * unit)
    return extract_fixture(doc)[0]


def assert_ink_equivalent(test, x, y, scale):
    original = shifted_drawing(0, 0, 1)
    changed = shifted_drawing(x, y, scale)
    test.assertEqual(set(original), set(changed))
    for key in original:
        np.testing.assert_array_equal(original[key], changed[key])


class NativeZeroVectors(unittest.TestCase):
    def test_dwg_hash_tracks_original_container(self):
        doc = ezdxf.new()
        rectangle(doc.modelspace(), "建筑轮廓", 0, 0, 10, 10)
        with tempfile.TemporaryDirectory() as temporary:
            dxf = Path(temporary) / "converted.dxf"
            dwg = Path(temporary) / "source.dwg"
            doc.saveas(dxf)
            dwg.write_bytes(b"synthetic source container")

            @contextmanager
            def conversion(source):
                self.assertEqual(source, dwg)
                yield dxf, "synthetic_conversion"

            with patch("cad.zero_vectors.source_dxf", conversion):
                bands, [record] = extract_vector(dwg, 96)
            self.assertIn("building", bands)
            self.assertEqual(record["sha256"], hashlib.sha256(dwg.read_bytes()).hexdigest())
            self.assertEqual(record["dxf_sha256"], hashlib.sha256(dxf.read_bytes()).hexdigest())
            self.assertEqual(record["conversion"], "synthetic_conversion")

    def test_native_paving_pattern_respects_hole_and_block_placement(self):
        doc = ezdxf.new()
        model = doc.modelspace()
        rectangle(model, "TK", 0, 0, 120, 90)
        rectangle(model, "铺装边界", 39, 19, 42, 62)
        block = doc.blocks.new("surface")
        hatch = block.add_hatch(dxfattribs={"layer": "0"})
        hatch.paths.add_polyline_path([(0, 0), (60, 0), (60, 40), (0, 40)], flags=1)
        hatch.paths.add_polyline_path([(20, 10), (40, 10), (40, 30), (20, 30)], flags=0)
        hatch.set_pattern_fill("TEST", style=0, definition=[(0.0, (0.0, 0.0), (0.0, 5.0), [])])
        model.add_blockref("surface", (80, 20), dxfattribs={"layer": "铺装排版", "rotation": 90})
        bands, record = extract_fixture(doc)
        self.assertEqual(set(bands), {"frame", "kerb", "paving"})
        self.assertEqual(record["transform"]["frame_layer"], "TK")
        self.assertFalse(record["paper"]["physical_plot_scale_known"])
        self.assertTrue(np.all(bands["frame"][:, -1] == 255))
        self.assertTrue(np.all(bands["frame"][-1, :] == 255))
        stroke_x, stroke_y = canvas_point(record, 65, 30)
        gap_x, gap_y = canvas_point(record, 62.5, 30)
        hole_x, hole_y = canvas_point(record, 65, 50)
        self.assertEqual(bands["paving"][stroke_y, stroke_x], 255)
        self.assertEqual(bands["paving"][gap_y, gap_x], 0)
        self.assertEqual(bands["paving"][hole_y, hole_x], 0)

    def test_unknown_hidden_and_void_layers_cannot_move_extents(self):
        doc = ezdxf.new()
        model = doc.modelspace()
        rectangle(model, "建筑轮廓", 10, 10, 100, 66)
        before, record = extract_fixture(doc)
        rectangle(model, "中空线", -200, -5000, 500, 8000)
        rectangle(model, "陌生标注", -10000, -10000, 20000, 10000)
        hidden = doc.layers.new("铺装边界")
        hidden.off()
        rectangle(model, hidden.dxf.name, 0, 0, 20000, 10000)
        invisible = rectangle(model, "草坪边界", 0, 0, 30000, 20000)
        invisible.dxf.invisible = 1
        after, modified = extract_fixture(doc)
        self.assertEqual(record["transform"], modified["transform"])
        self.assertEqual(set(before), set(after))
        self.assertNotIn("frame", after)
        np.testing.assert_array_equal(before["building"], after["building"])
        self.assertEqual(modified["omitted"]["hidden_entity"], 2)
        self.assertIn("中空线", modified["ignored"])

    def test_only_unknown_or_hidden_is_rejected(self):
        doc = ezdxf.new()
        model = doc.modelspace()
        rectangle(model, "中空线", 0, 0, 50, 50)
        hidden = doc.layers.new("建筑轮廓")
        hidden.freeze()
        rectangle(model, hidden.dxf.name, 10, 10, 30, 30)
        with self.assertRaisesRegex(ValueError, "可见 CAD 轮廓"):
            extract_fixture(doc)

    def test_explicit_frame_controls_crop_and_long_sheet_is_bounded(self):
        doc = ezdxf.new()
        model = doc.modelspace()
        rectangle(model, "项目出图范围", 0, 0, 10, 100)
        rectangle(model, "建筑轮廓", 2, 2, 4, 5)
        with self.assertRaisesRegex(ValueError, "画布过大"):
            extract_fixture(doc, frame="项目出图范围")

    def test_large_wcs_offset_preserves_frame_registration(self):
        for x, y, scale in [(-200000, 0, 6), (100000, -190000, 11), (0, 180000, 20)]:
            with self.subTest(x=x, y=y, scale=scale):
                assert_ink_equivalent(self, x, y, scale)


if given is None:

    class NativeZeroVectorProperties(unittest.TestCase):
        @unittest.skip("Hypothesis is listed in tests/requirements.txt")
        def test_wcs_translation_and_uniform_units_preserve_ink(self):
            pass
else:

    class NativeZeroVectorProperties(unittest.TestCase):
        @settings(max_examples=8, deadline=None)
        @given(st.integers(-200000, 200000), st.integers(-200000, 200000), st.integers(1, 20))
        def test_wcs_translation_and_uniform_units_preserve_ink(self, x, y, scale):
            assert_ink_equivalent(self, x, y, scale)
