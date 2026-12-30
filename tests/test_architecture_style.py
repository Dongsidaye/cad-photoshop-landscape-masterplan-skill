"""Properties for V3 architectural presentation and the sealed legacy format."""

from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

from hypothesis import given, settings, strategies as st
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'workflow_v3'))
import projects
import verify
from architecture_style import LEGACY, WHITE, architecture_palette
from photoshop import export_job
from master import LIB


class ArchitectureProperties(unittest.TestCase):
    @given(st.integers(0, 100), st.integers(128, 255))
    def test_white_base_and_distinct_line_weights(self, old_opacity, mask_alpha):
        items = {168: {'rgb': '#363636'}}
        inputs = {'outline': {'opacity': old_opacity}}
        base, lines = architecture_palette(WHITE, items, inputs)
        self.assertEqual(base, '#FFFFFF')

        def on_white(role):
            ink, opacity = lines[role]
            alpha = opacity * mask_alpha / (255 * 255)
            return 255 * (1-alpha) + max(bytes.fromhex(ink[1:])) * alpha

        self.assertLess(on_white('floor'), 200)
        self.assertLess(on_white('outline'), on_white('floor') - 25)
        self.assertEqual(architecture_palette(LEGACY, items, inputs), (
            '#363636', {'outline': ('#9B9B9B', round(old_opacity*2.55+1e-6)),
                        'floor': ('#AFAFAF', 255)}))

    @given(st.integers(1, 13), st.integers(1, 13), st.integers(0, 254))
    def test_gate_proof_independent_of_legacy_white_files(self, x, y, shadow):
        shape = (16, 16)
        mask = np.zeros(shape, dtype=np.uint8)
        mask[y, x] = 255
        image = np.full((*shape, 3), 255, dtype=np.uint8)
        image[y, x] = shadow
        brighter = np.full_like(image, 255)
        ps = SimpleNamespace(size=shape[::-1])
        meta = dict(kind='project', architectureMode=WHITE, layers=[{'role': 'gate_cast'}],
                    gates=[dict(block='A', bounds=[x, y, x+2, y+2])])
        with (patch.object(verify, 'tree', return_value=[(mask, 'gate')]),
              patch.object(verify, 'mask_of', return_value=mask),
              patch.object(verify, 'pixels', return_value=brighter) as read_pixels):
            files, stats = verify.check_gate_exports(Path('export'), ps, meta, None, None, image)
            self.assertEqual([p.name for p in files], ['关闭门头投影.png'])
            self.assertEqual(stats['gateShadowPixels'], 1)
            self.assertEqual(stats['gates'], [{'block': 'A', 'shadowPixels': 1}])
            read_pixels.assert_called_once()
            history = {k: v for k, v in meta.items() if k != 'architectureMode'}
            with self.assertRaisesRegex(ValueError, '历史门头项目缺少白底对照'):
                verify.check_gate_exports(Path('export'), ps, history, None, None, image)
            brighter[y, x+1] = shadow
            with self.assertRaisesRegex(ValueError, '投影越界'):
                verify.check_gate_exports(Path('export'), ps, meta, None, None, image)
            brighter[y, x+1] = 255
            brighter[y, x] = shadow
            with self.assertRaisesRegex(ValueError, '投影未生效'):
                verify.check_gate_exports(Path('export'), ps, meta, None, None, image)


@unittest.skipUnless((LIB/'母版清单.json').is_file(), 'configure LANDSCAPE_STYLE_LIBRARY for native descriptors')
class ArchitectureArtworkProperties(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = projects.Library()

    def project(self, x, y, *, with_gates, line_roles, mode=None):
        folder = Path('synthetic-architecture/v0002')
        shape = (20, 20)
        building = np.zeros(shape, dtype=np.uint8)
        building[y:y+4, x:x+4] = 255
        cast = np.roll(building, -1, axis=0)
        body = np.roll(building, 4, axis=1)
        line = np.minimum(building, np.roll(building, -2, axis=1))
        masks = {'building': building, 'building_shadow': cast, 'floor': line, 'outline': line}
        inputs = {role: dict(id=role, file=role+'.png', hex='#495255', opacity=40, kind='overlay')
                  for role in ('building', 'building_shadow', *line_roles)}
        docs = {'project.json': {'drawingDigest': 'synthetic'},
                'layers.json': dict(projectId='test', revision=2, layers=list(inputs.values()),
                                    dpi=600, width=shape[1], height=shape[0])}

        def add_gates(_, artwork, config):
            artwork.meta['gates'] = [dict(block='A', bounds=[x+4, y, x+8, y+4])]
            return cast, body, line, line

        with (patch.object(projects, 'read', side_effect=lambda p: docs[p.name]),
              patch.object(projects, 'sha', return_value='test-seal'),
              patch.object(projects, 'load', side_effect=lambda p: masks[p.stem]),
              patch.object(projects, 'verify', return_value={'failedChecks': []}),
              patch.object(projects, 'review_for', return_value={'gateCount': 1} if with_gates else None),
              patch.object(projects, 'gates', side_effect=add_gates)):
            options = {} if mode is None else {'architecture_mode': mode}
            art = projects.project(self.lib, folder, 'Example', **options)
        return art, inputs, masks

    @settings(max_examples=16, deadline=None)
    @given(st.integers(1, 11), st.integers(1, 15), st.sets(st.sampled_from(['floor', 'outline'])))
    def test_default_and_legacy_preserve_masks_effects_and_independent_proofs(self, x, y, line_roles):
        for mode in (None, LEGACY):
            alone, _, _ = self.project(x, y, with_gates=False, line_roles=line_roles, mode=mode)
            gated, inputs, masks = self.project(x, y, with_gates=True, line_roles=line_roles, mode=mode)
            actual = {r['role']: r for r in gated.rows if r['role'] not in ('', '预留')}
            plain = {r['role']: r for r in alone.rows if r['role'] not in ('', '预留')}
            self.assertEqual(gated.meta['architectureMode'], mode or WHITE)
            self.assertEqual(actual['building']['rgb'], '#FFFFFF' if mode is None else '#363636')
            self.assertEqual(actual['gate']['rgb'], actual['building']['rgb'])
            self.assertTrue(actual['building']['visible'])
            self.assertEqual(actual['building']['effects'], self.lib.items[168]['effects'])
            for role in ('building', 'building_shadow', *line_roles):
                self.assertEqual(actual[role]['mask'], projects.digest(masks[role]))
                self.assertEqual({k: v for k, v in actual[role].items() if k != 'id'},
                                 {k: v for k, v in plain[role].items() if k != 'id'})
            verify.check_architecture_rows(gated.meta, self.lib, inputs)
            gated_job = export_job(Path('stage'), gated.meta)
            plain_job = export_job(Path('stage'), alone.meta)
            self.assertIn('gate', gated_job)
            self.assertNotIn('gate', plain_job)
            self.assertNotIn('whitePsd', plain_job)
            self.assertEqual('whitePsd' in gated_job, mode == LEGACY)
            self.assertEqual('white' in actual, mode == LEGACY)
            if mode == LEGACY:
                self.assertFalse(actual['white']['visible'])
                history = {k: v for k, v in gated.meta.items() if k != 'architectureMode'}
                self.assertEqual(export_job(Path('stage'), history), gated_job)
                verify.check_architecture_rows(history, self.lib, inputs)

    @settings(max_examples=12, deadline=None)
    @given(st.sampled_from(['rgb', 'effects', 'label', 'opacity', 'order']), st.integers(1, 11))
    def test_manifest_rejects_old_appearance_reintroduced_in_default_mode(self, field, x):
        art, inputs, _ = self.project(x, 2, with_gates=False, line_roles={'floor'})
        if field == 'order':
            floor = next(i for i, r in enumerate(art.rows) if r['role']=='floor')
            building = next(i for i, r in enumerate(art.rows) if r['role']=='building')
            art.rows[floor], art.rows[building] = art.rows[building], art.rows[floor]
            with self.assertRaisesRegex(ValueError, '建筑图层顺序'):
                verify.check_architecture_rows(art.meta, self.lib, inputs)
            return
        role = 'building' if field == 'rgb' else 'floor'
        values = {'rgb': '#363636', 'effects': [{'name': '颜色叠加', 'color': '#AFAFAF'}],
                  'label': 0, 'opacity': 255}
        row = next(r for r in art.rows if r['role'] == role)
        row[field] = values[field]
        with self.assertRaisesRegex(ValueError, '建筑.*外观'):
            verify.check_architecture_rows(art.meta, self.lib, inputs)


if __name__ == '__main__':
    unittest.main()
