from __future__ import annotations

import sys
from tempfile import TemporaryDirectory
import numpy as np
from scipy import ndimage
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from classify_regions import choose_stable_site_candidate, dashed_site_mask
from resolve_layers import resolve_role
from summarize_selection_reports import report_classes
from confirm_layer_plan import include_xref_equivalents
from summarize_selection_reports import CLASS_NAMES


class CoreRegionRegressionTests(unittest.TestCase):
    def test_site_mask_waits_for_stable_area_plateau(self) -> None:
        candidates = [
            ("premature", 8, 0.4751),
            ("core-filled", 12, 0.6154),
            ("stable", 16, 0.6216),
            ("overgrown", 24, 0.6340),
        ]

        self.assertEqual(choose_stable_site_candidate(candidates), candidates[1])

    def test_building_first_floor_adds_xref_equivalent(self) -> None:
        selected = ["building-first-floor"]
        supported = [
            "building-first-floor",
            "JZ masterplan|building-first-floor",
            "building-outline",
        ]

        layers, added = include_xref_equivalents(selected, supported)

        self.assertEqual(
            layers,
            ["building-first-floor", "JZ masterplan|building-first-floor"],
        )
        self.assertEqual(added, ["JZ masterplan|building-first-floor"])

    def test_inner_plateau_before_broken_exterior(self):
        lines = np.zeros((1000, 1000), bool)
        for i in (100, 330):
            lines[i, i:-i] = lines[-i-1, i:-i] = True
            lines[i:-i, i] = lines[i:-i, -i-1] = True
        lines[100, 488:512] = False
        site, radius, ratio = dashed_site_mask(lines, ndimage, np)
        self.assertTrue(site[200, 200] and site[500, 500])
        self.assertFalse(site[10, 10])
        self.assertEqual(site.dtype, np.bool_)
        self.assertEqual(radius, 12)
        self.assertAlmostEqual(site.mean(), ratio)

    def test_xref_alias_is_reviewed_and_exclusions_win(self):
        spec = dict(exact=["floor"], aliases={"floor":["level1"]},
                    exclude_patterns=["old"])
        available = ["floor", "A|Level1", "old|floor", "B|roof"]
        self.assertEqual(resolve_role(available, spec, first_floor=True)[0],
                         ["floor", "A|Level1"])
        self.assertEqual(resolve_role(available, spec)[0], ["floor"])
        self.assertEqual(include_xref_equivalents(["A|floor"], ["floor"]), (["A|floor"], []))

    def test_legacy_reports_and_incomplete_shades_are_distinct(self):
        with TemporaryDirectory() as d:
            folder = Path(d)
            self.assertEqual(len(report_classes(folder)), 6)
            (folder / "hard_light.txt").touch()
            self.assertEqual(report_classes(folder), CLASS_NAMES)

    def test_preflight_does_not_close_documents(self):
        root = SCRIPTS.parent
        runner = (SCRIPTS / "run_photoshop_pipeline.py").read_text(encoding="utf-8")
        self.assertNotIn("close_all_without_saving", runner)
        self.assertIn("check_workspace.jsx", runner)
        guard = (root / "assets/check_workspace.jsx").read_text(encoding="utf-8").strip()
        self.assertNotIn(".close(", guard)
        for action in ("workspace", "resume_workspace"):
            js = (root / f"assets/photoshop_{action}_template.jsx").read_text(encoding="utf-8")
            self.assertTrue(js.startswith(guard))

    def test_workspace_save_binds_active_document(self) -> None:
        template = (
            Path(__file__).resolve().parents[1]
            / "assets"
            / "photoshop_import_workspace_asset_template.jsx"
        ).read_text(encoding="utf-8")

        self.assertIn("target.saveAs(new File(job.workspace_psd), saveOptions, false);", template)
        self.assertNotIn("target.saveAs(new File(job.workspace_psd), saveOptions, true);", template)

    def test_reference_style_supports_generated_library(self) -> None:
        template = (
            Path(__file__).resolve().parents[1]
            / "assets"
            / "apply_reference_styles_template.jsx"
        ).read_text(encoding="utf-8")

        self.assertIn("findReferenceStyle", template)
        self.assertIn("findLayerByPrefix", template)

    def test_selection_summary_includes_three_hard_materials(self) -> None:
        self.assertIn("hard_light", CLASS_NAMES)
        self.assertIn("hard_medium", CLASS_NAMES)
        self.assertIn("hard_dark", CLASS_NAMES)


if __name__ == "__main__":
    unittest.main()
