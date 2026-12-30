"""DXF model units are declarations independent of paper DPI and pixel registration."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import ezdxf
from hypothesis import example, given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workflow_v3"))
from cad.extract import extract


def write_dxf(path, version, insunits, wcs_width, encoding="asc", height=40):
    doc = ezdxf.new(version, units=0)
    if insunits is None:
        del doc.header["$INSUNITS"]
    else:
        doc.header["$INSUNITS"] = insunits
    frame = [(0, 0), (wcs_width, 0), (wcs_width, height), (0, height)]
    doc.modelspace().add_polyline2d(frame, close=True, dxfattribs={"layer": "FRAME"})
    doc.saveas(path, fmt=encoding)


class CadModelUnits(unittest.TestCase):
    @settings(max_examples=25, deadline=None)
    @given(st.integers(10, 220), st.integers(1, 99), st.integers(50, 2000))
    @example(14, 7, 58)
    @example(98, 40, 100)
    def test_integer_frame_projection_cannot_invent_a_row(self, span, height, width):
        with TemporaryDirectory() as folder:
            source = Path(folder) / "frame.dxf"
            write_dxf(source, "R2018", 4, span, height=height)
            out, _ = extract(source, source.with_suffix(".json"), width=width, frame_layer="FRAME")
            self.assertEqual(out['height'], (height * width + span - 1) // span)
            self.assertEqual(out['transform']['right_wcs'], [1, 0, 0])
            self.assertEqual(out['transform']['pixels_per_unit'], width / span)

    @settings(max_examples=12, deadline=None, database=None)
    @given(
        st.lists(st.integers(1, 24), min_size=2, max_size=2, unique=True),
        st.integers(50, 200),
        st.integers(100, 800),
        st.sampled_from(["asc", "bin"]),
    )
    @example([4, 6], 100, 200, "asc")
    @example([4, 6], 98, 100, "asc")
    @example([1, 2], 187, 102, "asc")
    def test_same_wcs_geometry_keeps_transform_but_records_distinct_header_units(
        self, insunits, wcs_width, pixel_width, encoding
    ):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            reports = []
            for code in insunits:
                source = root / f"{code}.dxf"
                target = source.with_suffix(".json")
                write_dxf(source, "R2018", code, wcs_width, encoding)
                header, count = extract(source, target, width=pixel_width, frame_layer="FRAME")
                self.assertGreater(count, 0)
                self.assertEqual(header["modelUnits"], {
                    "source": "dxfHeader",
                    "status": "declared",
                    "insunits": code,
                    "pixelsPerWcsUnit": pixel_width / wcs_width,
                })
                self.assertEqual(header["modelUnits"], json.loads(target.read_bytes())["modelUnits"])
                reports.append(header)
            self.assertEqual(reports[0]["transform"], reports[1]["transform"])
            self.assertEqual(reports[0]["dpi"], reports[1]["dpi"])
            self.assertEqual(reports[0]["dpi"], 600 * pixel_width / 19867)

    @settings(max_examples=12, deadline=None, database=None)
    @given(st.sampled_from([None, 0, -1, 25, 99]), st.sampled_from(["asc", "bin"]))
    @example(None, "asc")
    @example(0, "asc")
    @example(99, "bin")
    def test_missing_unitless_and_unknown_codes_remain_unverified(self, code, encoding):
        with TemporaryDirectory() as folder:
            source = Path(folder) / "units.dxf"
            write_dxf(source, "R2000", code, 100, encoding)
            header, _ = extract(source, source.with_suffix(".json"), width=300, frame_layer="FRAME")
            units = header["modelUnits"]
            expected = {None: "missing", 0: "unitless"}.get(code, "unknownCode")
            self.assertEqual(units["insunits"], code)
            self.assertEqual(units["status"], expected)
            self.assertEqual(units["pixelsPerWcsUnit"], header["transform"]["pixels_per_unit"])

    def test_legacy_dxf_loader_upgrade_cannot_confirm_model_units(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / "legacy.dxf"
            for version in ("AC1009", "AC1014"):
                with self.subTest(version=version):
                    if version == "AC1009":
                        write_dxf(source, "R12", 0, 100)
                    else:
                        write_dxf(source, "R2000", 6, 100)
                        # Set the original file version before ezdxf's internal upgrade.
                        source.write_bytes(source.read_bytes().replace(b"AC1015", b"AC1014", 1))
                    header, _ = extract(source, source.with_suffix(".json"), width=300, frame_layer="FRAME")
                    self.assertEqual(header["modelUnits"], {
                        "source": "dxfHeader",
                        "status": "unsupportedVersion",
                        "insunits": None,
                        "pixelsPerWcsUnit": 3.0,
                    })
