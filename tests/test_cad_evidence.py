"""End-to-end witnesses for the separation of CAD vetoes from missing evidence."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

import ezdxf
from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'workflow_v3'))
from registered import run
from studio.common import CODES, load, read, write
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
