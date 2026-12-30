import hashlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from render_js import load_template

BASELINE = {
    'activate_magic_wand_helper_template.jsx': '48269dd81d71a0abf00441ff21c99d9b882e901fdb65b4a03128eb5f7db7d4e1',
    # Per-region outcomes and typed lookup are executed in test_a1_properties.
    'apply_classification_template.jsx': 'ac858df198589d059d48eb3d6cb83efcc521619af03842a57c307047c518bab1',
    'apply_reference_styles_template.jsx': '8bb306218dff71ba99ef044a225c2130aa4abf1be2af2cb1829992e3b8aa4324',
    'commit_magic_wand_selection_template.jsx': '28088cad68abb7adc5bbbe081fcf7a7691bb26d37819259fd1b22563e9b807a4',
    'diagnose_white_halo_template.jsx': '9add4fcced8d379c6f9bed544e0d0fb04a87308216c63a72dfa210930af76f09',
    'export_registration_preview_template.jsx': '595d8039f50af5104e24f7691e817139ba13aa52d02b45830532fd3815a3a304',
    'finalize_photoshop_template.jsx': 'f55c1b04142d11fddcd18f080f5f3fa3f57592754e1de2fac2da9c042e73c2be',
    'import_building_runway_template.jsx': '601cda375dbcc8cb09e0f862207225aa68c600de9cb4dfce894440a2f85a73bd',
    'inspect_style_effect_colors_template.jsx': 'ced5ff5a153b1dff0188eae3c80fdc5f3779d936a27abde4fd672649334d46f0',
    'magic_wand_points_template.jsx': 'a594a1681c3ce5d5fdcd97a72fa72e2872e86729741734fec373e499a1907e98',
    'photoshop_import_workspace_asset_template.jsx': 'a2d85f58bfd4ecf039fb817e8baee7598288f248bcdef44a789b3424c6e97ea5',
    'photoshop_resume_workspace_template.jsx': 'e4970143586e7a63586ae111dfea6d12357aae696a1b0aa7a1ac50c8b1be16ed',
    'photoshop_workspace_template.jsx': 'be24fa656796ac160a08fbba2e8baf041f411300368b55f7e5fd3966c1f8d751',
    'remove_white_halo_and_save_template.jsx': '5b108575b096acd74b4fa32480479b0b235d868ab29263c14b5399676e937f82',
    'replace_visible_cad_with_thin_template.jsx': '9517b8b371862e87b7cb52bb61dad7af84d193097a4ed456cc8a4b425e9a140c',
    'restore_runway_visibility_template.jsx': 'ad9b3fb27a4cfc1e5817607ef4fff5e58d7ba0ee1918be4cb932836893ff9129',
    'save_runway_final_template.jsx': 'ed147b30acd418418d274116748f5aef2b890c5f535d5a11a75f17d627c93150',
    'save_thinline_final_template.jsx': '6ea636b6cdd8d54d4022415bc23d6582d15499b533708e799048bfe1ca7fd3d5',
}

class RenderEquivalence(unittest.TestCase):
    def test_all_templates_match_baseline(self):
        self.assertEqual(set(BASELINE), {p.name for p in (ROOT / "assets").glob("*_template.jsx")})
        for name, expected in BASELINE.items():
            with self.subTest(name=name):
                actual = load_template(ROOT / "assets" / name)
                self.assertEqual(hashlib.sha256(actual.encode("utf-8")).hexdigest(), expected)

    def test_external_template_is_literal(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "custom.jsx"
            p.write_text("__SHARED_JSX_find_item__\n", encoding="utf-8")
            self.assertEqual(load_template(p), "__SHARED_JSX_find_item__\n")

if __name__ == "__main__":
    unittest.main()
