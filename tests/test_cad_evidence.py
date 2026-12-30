"""End-to-end witnesses for the separation of CAD vetoes from missing evidence."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import ezdxf
import numpy as np
from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'workflow_v3'))
from registered import run, verify_revision
from studio.common import CODES, hash_file, load, read, save, write
from studio.ground import PENDING


def rectangle(x, y, u, v):
    return [(x, y), (u, y), (u, v), (x, v)]


def scenario(root, entities, point, *, reverse=False, extra=None):
    d = ezdxf.new('R2013', units=ezdxf.units.MM)
    space = d.modelspace()
    for name, points in [('0000-tukuang', rectangle(0, 0, 180, 100)),
                         ('用地红线', rectangle(2, 2, 178, 98)), *entities]:
        if name not in d.layers:
            d.layers.add(name)
        if reverse:
            points = points[::-1]
        space.add_lwpolyline([(x, 100-y) for x, y in points], close=len(points) > 2,
                             dxfattribs={'layer': name})
    d.saveas(root/'site.dxf')
    config = root/'case.json'
    spec = dict(schema=1, drawing='site.dxf', width=180, checks=[
        dict(name='独立检查', points=[point], codes=[CODES['hard'], CODES['water']])])
    spec.update(extra or {})
    write(config, spec)
    return config


class DeclaredEvidence(TestCase):
    @given(st.sampled_from(['missing', 'all-empty', 'veto', 'marked-count']), st.booleans())
    @settings(max_examples=8, deadline=None)
    def test_cad_replay_requires_all_dispute_roles_even_in_an_initial_revision(self, fault, reverse):
        def votes(area, owners, n, prepared):
            flags = np.zeros(n, bool)
            flags[owners[20, 20]] = True
            return np.full(n, PENDING, np.uint8), flags, [], {'boundary': [int(owners[75, 75])]}
        with TemporaryDirectory() as temp:
            root = Path(temp)
            cfg = scenario(root, [('铺装边界', rectangle(10, 10, 40, 40))], [20, 20], reverse=reverse)
            out = root/'proposal'
            with patch('registered.geometric_votes', side_effect=votes):
                run(cfg, root/'initial')
                obs = read(root/'initial/review-template.json')
                obs['samples'] = [[20, 20, CODES['hard']]]
                write(root/'review.json', obs)
                run(cfg, out, review=root/'review.json')
            self.assertEqual(verify_revision(out)['failed'], 1)
            report = read(out/'audit.json')
            self.assertEqual(report['sampledMixedFaces'], 1)
            if fault == 'marked-count':
                report['sampledMixedFaces'] = 0
            elif fault == 'veto':
                report['cadVetoes'] = {}
            else:
                for key in ('conflictFaces', 'splitCandidates', 'blockedCadFaces'):
                    report.pop(key)
                if fault == 'all-empty':
                    for key in ('mixedFaces', 'ruleModelConflicts', 'sampledMixedFaces', 'cadVetoes'):
                        report.pop(key)
                domain = load(out/'display.png') != 0
                # With no residual vetoes or mixed faces only normal stroke exclusions remain.
                from studio.ground import paint
                with np.load(out/'faces.npz') as faces:
                    _, ties, unreachable = paint(np.load(out/'owners.npy'), faces['values'], domain, report['hops'])
                disputed = ties | unreachable | ~domain
                save(out/'disputed.png', disputed.astype(np.uint8)*255)
                report.update(disputedPixels=int((domain & disputed).sum()), failed=0)
                report['checks'][0]['passed'] = True
            write(out/'audit.json', report)
            write(out/'seal.json', {p.name:hash_file(p) for p in out.iterdir() if p.name != 'seal.json'})
            with self.assertRaises(ValueError):
                verify_revision(out)

    @given(st.integers(0, 7), st.booleans(), st.booleans())
    @settings(max_examples=8, deadline=None)
    def test_mixed_face_dispute_cannot_disappear_from_a_local_child(self, dx, reverse, remove_record):
        x = 20 + dx
        def one_mixed_face(area, owners, n, prepared):
            flags = np.zeros(n, bool)
            flags[owners[20, x]] = True
            return np.full(n, PENDING, np.uint8), flags, [], {}
        with TemporaryDirectory() as temp:
            root = Path(temp)
            cfg = scenario(root, [('铺装边界', rectangle(10, 10, 40, 40))], [x, 20], reverse=reverse)
            with patch('registered.geometric_votes', side_effect=one_mixed_face):
                run(cfg, root/'initial')
            obs = read(root/'initial/review-template.json')
            obs['samples'] = [[x, 20, CODES['hard']]]
            write(root/'review.json', obs)
            out = root/'child'
            audit = run(cfg, out, review=root/'review.json', local_from=root/'initial')
            self.assertEqual(verify_revision(out)['failed'], 1)
            disputed = load(out/'disputed.png')
            self.assertEqual(disputed[20, x], 255)
            disputed[20, x] = 0
            save(out/'disputed.png', disputed)
            audit['disputedPixels'] -= 1
            audit['failed'] = 0
            audit['checks'][0]['passed'] = True
            if remove_record:
                audit.update(splitCandidates=[], mixedFaces=0, sampledMixedFaces=0)
            write(out/'audit.json', audit)
            write(out/'seal.json', {p.name: hash_file(p) for p in out.iterdir() if p.name != 'seal.json'})
            with self.assertRaises(ValueError):
                verify_revision(out)

    @settings(max_examples=8, deadline=None)
    @given(st.integers(0, 9), st.booleans(), st.sampled_from(['water_path', 'kerb_only']))
    def test_geometric_veto_survives_training_on_two_other_interiors(self, dx, reverse, reason):
        x = 100+dx
        wet = '水池边界' if reason == 'water_path' else '铺装边界'
        edges = [('铺装分隔', rectangle(10, 10, 31, 36)), ('水池边界', rectangle(50, 10, 76, 35)),
                 (wet, [(x, 40), (x+28, 40)]), (wet, [(x, 62), (x+28, 62)]),
                 ('铺装边界', [(x, 40), (x, 62)]), ('铺装边界', [(x+28, 40), (x+28, 62)])]
        with TemporaryDirectory() as temp:
            root = Path(temp)
            config = scenario(root, edges, [x+13, 50], reverse=reverse)
            a = run(config, root/'blank')
            self.assertEqual(a['failed'], 1)
            obs = read(root/'blank'/'review-template.json')
            obs['samples'] = [[20, 20, CODES['hard']], [65, 20, CODES['water']]]
            write(root/'review.json', obs)
            b = run(config, root/'trained', review=root/'review.json')
            self.assertTrue(b['modelTrained'])
            self.assertEqual(load(root/'trained'/'materials.png')[50, x+13], PENDING)
            self.assertEqual(b['failed'], 1)
            self.assertEqual(load(root/'trained'/'disputed.png')[50, x+13], 255)
            self.assertTrue(b['cadVetoes'][reason])

    @settings(max_examples=12, deadline=None)
    @given(st.integers(0, 23), st.booleans(), st.booleans())
    def test_crossing_closed_roles_cannot_hide_behind_priority_or_order(self, dx, reverse, flip):
        for kind, wet in (
                ('cross', rectangle(40, 40, 85, 85)), ('equal', rectangle(20, 20, 70, 70)),
                ('contact', rectangle(70, 40, 115, 85)), ('child', rectangle(30, 30, 60, 60))):
            grass = rectangle(20, 20, 70, 70)
            alt = [('草坪边界', grass), ('水池边界', wet)]
            if flip:
                alt.reverse()
            edges = [(k, [(x+dx, y) for x, y in p]) for k, p in alt]
            with TemporaryDirectory() as temp:
                root = Path(temp)
                x = (90 if kind == 'contact' else 50) + dx
                config = scenario(root, edges, [x, 50], reverse=reverse)
                a = run(config, root/'out')
                codes = load(root/'out'/'materials.png')
                disputed = load(root/'out'/'disputed.png')
                if kind in ('cross', 'equal'):
                    self.assertEqual(codes[50, x], PENDING)
                    self.assertTrue(disputed[50, x])
                    self.assertEqual(a['failed'], 1)
                    self.assertTrue(a['cadVetoes']['role_overlap'])
                else:
                    self.assertEqual(codes[50, x], CODES['water'])
                    self.assertEqual(a['failed'], 0)
                if kind != 'equal':
                    self.assertEqual(codes[25, 25+dx], CODES['lawn'])
                if kind == 'cross':
                    self.assertEqual(codes[80, 80+dx], CODES['water'])
