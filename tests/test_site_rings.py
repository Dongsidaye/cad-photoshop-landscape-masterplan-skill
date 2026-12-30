"""Site-mask properties over synthetic CAD entity encodings."""

from pathlib import Path
import random
import sys
import unittest

import numpy as np
from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'workflow_v3'))
from studio.geometry import target


@st.composite
def canvases(draw):
    side = 64
    scale = draw(st.integers(1, 5))
    x0, y0 = draw(st.tuples(st.integers(2, 9), st.integers(2, 10)))
    quarter_turns = draw(st.integers(0, 3))
    reflect = draw(st.booleans())
    offset = draw(st.sampled_from([0, 0.15625]))

    def transform(x, y):
        if reflect:
            x = side - x
        for _ in range(quarter_turns):
            x, y = side - y, x
        return [x0 + offset + x * scale, y0 + offset + y * scale]

    return x0 + side * scale + 3, y0 + side * scale + 3, transform


def corners(transform, box):
    left, top, right, bottom = box
    return [transform(left, top), transform(right, top),
            transform(right, bottom), transform(left, bottom)]


def ring(transform, box, holes=()):
    return {'closed': True, 'points': corners(transform, box),
            'holes': [corners(transform, hole) for hole in holes]}


def edges(transform, box, split=False):
    points = corners(transform, box)
    segments = []
    for a, b in zip(points, points[1:] + points[:1]):
        if split:
            midpoint = [(x + y) / 2 for x, y in zip(a, b)]
            segments.extend([{'points': [a, midpoint]}, {'points': [midpoint, b]}])
        else:
            segments.append({'points': [a, b]})
    return segments


def shuffle(entities, seed):
    rng = random.Random(seed)
    result = [dict(e, points=e['points'][::rng.choice([-1, 1])]) for e in entities]
    rng.shuffle(result)
    return result


def solve(canvas, entities):
    width, height, _ = canvas
    return target({'width': width, 'height': height, 'roles': {'site': entities}})


def oracle(canvas, *layers):
    width, height, transform = canvas
    result = np.zeros((height, width), np.uint8)
    for box, value in layers:
        xy = np.rint(corners(transform, box)).astype(int)
        x0, y0 = xy.min(axis=0)
        x1, y1 = xy.max(axis=0)
        result[y0:y1 + 1, x0:x1 + 1] = value
    return result


SEEDS = st.integers(0, 65535)


class SiteRingProperties(unittest.TestCase):
    @given(canvases(), SEEDS)
    @settings(deadline=None)
    def test_closed_site_retains_disjoint_line_parcels_and_line_holes(self, canvas, seed):
        _, _, t = canvas
        main, hole, second = (4, 7, 27, 53), (9, 15, 22, 41), (36, 11, 56, 43)
        entities = [ring(t, main), *edges(t, hole), *edges(t, second)]
        mask, report = solve(canvas, shuffle(entities, seed))
        np.testing.assert_array_equal(mask, oracle(canvas, (main, 255), (hole, 0), (second, 255)))
        self.assertEqual(sorted(r['depth'] for r in report), [0, 0, 1])

    @given(canvases(), SEEDS, st.booleans())
    @settings(deadline=None)
    def test_nested_line_faces_follow_ring_parity(self, canvas, seed, split):
        _, _, t = canvas
        main, hole, island = (4, 5, 57, 60), (12, 15, 49, 48), (20, 22, 29, 35)
        entities = [e for box in (main, hole, island) for e in edges(t, box, split)]
        mask, report = solve(canvas, shuffle(entities, seed))
        np.testing.assert_array_equal(mask, oracle(canvas, (main, 255), (hole, 0), (island, 255)))
        self.assertEqual([r['depth'] for r in report], [0, 1, 2])

    @given(canvases(), SEEDS, st.booleans())
    @settings(deadline=None)
    def test_duplicate_shell_and_explicit_hole_do_not_toggle_membership(self, canvas, seed, split):
        _, _, t = canvas
        main, hole, island = (4, 5, 57, 60), (12, 15, 49, 48), (20, 22, 29, 35)
        entities = [ring(t, main, [hole]), ring(t, main), ring(t, hole),
                    *edges(t, main, split), *edges(t, hole, split), *edges(t, island, split)]
        mask, report = solve(canvas, shuffle(entities, seed))
        np.testing.assert_array_equal(mask, oracle(canvas, (main, 255), (hole, 0), (island, 255)))
        self.assertEqual([(r['depth'], r['holes']) for r in report], [(0, 1), (2, 0)])
        mask_again, report_again = solve(canvas, shuffle(entities, seed + 1))
        np.testing.assert_array_equal(mask, mask_again)
        self.assertEqual(report, report_again)

    @given(canvases(), SEEDS)
    def test_clean_explicit_site_preserves_net_area_and_report_order(self, canvas, seed):
        _, _, t = canvas
        main, hole, second = (4, 7, 27, 53), (9, 15, 22, 41), (36, 11, 56, 43)
        entities = [ring(t, main, [hole]), ring(t, second)]
        mask, report = solve(canvas, shuffle(entities, seed))
        np.testing.assert_array_equal(mask, oracle(canvas, (main, 255), (hole, 0), (second, 255)))
        size = np.linalg.norm(np.asarray(t(1, 0)) - t(0, 0))
        self.assertEqual([(r['area'], r['depth'], r['holes']) for r in report],
                         [(720 * size**2, 0, 1), (640 * size**2, 0, 0)])

    @given(canvases(), SEEDS)
    def test_conflicting_explicit_holes_for_duplicate_shell_fail_closed(self, canvas, seed):
        _, _, t = canvas
        main = (4, 5, 57, 60)
        first, second = (12, 15, 26, 48), (33, 15, 47, 48)
        entities = [ring(t, main, [first]), ring(t, main, [second])]
        with self.assertRaisesRegex(ValueError, '外环.*冲突'):
            solve(canvas, shuffle(entities, seed))

    @given(canvases(), SEEDS, st.sampled_from(['line', 'explicit', 'mixed']))
    @settings(deadline=None)
    def test_shared_edges_preserve_both_independently_closed_parcels(self, canvas, seed, encoding):
        _, _, t = canvas
        first, second = (4, 8, 27, 51), (27, 15, 55, 43)
        one = edges(t, first) if encoding == 'line' else [ring(t, first)]
        two = [ring(t, second)] if encoding == 'explicit' else edges(t, second, split=True)
        mask, report = solve(canvas, shuffle(one + two, seed))
        np.testing.assert_array_equal(mask, oracle(canvas, (first, 255), (second, 255)))
        self.assertEqual(len(report), 2)
        self.assertTrue(all(r['depth'] == 0 for r in report))

    @given(canvases(), SEEDS)
    def test_open_linework_cannot_borrow_an_explicit_edge_or_frame(self, canvas, seed):
        _, _, t = canvas
        first, second = (4, 8, 27, 51), (27, 15, 55, 43)
        open_lines = shuffle(edges(t, second)[:3], seed)
        with self.assertRaisesRegex(ValueError, '图框不能代替地块'):
            solve(canvas, open_lines)
        mask, report = solve(canvas, [*open_lines, ring(t, first)])
        np.testing.assert_array_equal(mask, oracle(canvas, (first, 255)))
        self.assertEqual(len(report), 1)

    @given(canvases(), SEEDS, st.booleans())
    def test_crossing_linework_or_overlapping_parcels_cannot_extend_site(self, canvas, seed, mixed):
        _, _, t = canvas
        first, second = (4, 8, 32, 46), (25, 15, 55, 51)
        one = [ring(t, first)] if mixed else edges(t, first)
        with self.assertRaisesRegex(ValueError, '相交|重叠'):
            solve(canvas, shuffle(one + edges(t, second), seed))

    @given(canvases(), SEEDS, st.booleans())
    def test_chord_in_duplicate_line_boundary_cannot_erase_explicit_site(self, canvas, seed, split):
        _, _, t = canvas
        main = (4, 7, 27, 53)
        diagonal = {'points': [t(4, 7), t(27, 53)]}
        entities = [ring(t, main), *edges(t, main, split), diagonal]
        with self.assertRaisesRegex(ValueError, '内外地块.*共边'):
            solve(canvas, shuffle(entities, seed))

    @given(SEEDS, st.integers(0, 3), st.integers(0, 4))
    def test_shared_seam_rounded_at_cad_precision_preserves_original_pixels(self, seed, turns, shift):
        # One parcel subdivides a shared segment. At y=20, x=29.500025
        # becomes 29.5000 in the four-decimal CAD export. Never move the
        # observed vertices merely to accept a sub-grid intersection.
        def transform(x, y):
            for _ in range(turns):
                x, y = 64 - y, x
            return [round(x + shift, 4), round(y + shift, 4)]
        canvas = 72, 72, transform
        def parcel(*vertices):
            return dict(points=[transform(*p) for p in vertices], closed=True)
        left = parcel((4, 4), (30, 4), (30, 10), (28.0001, 50), (4, 50))
        def right(x):
            return parcel((30, 4), (55, 4), (55, 50), (28.0001, 50), (x, 20), (30, 10))
        a, _ = solve(canvas, [left])
        b, _ = solve(canvas, [right(29.5)])
        observed, reports = solve(canvas, shuffle([left, right(29.5)], seed))
        np.testing.assert_array_equal(observed, a | b)
        self.assertEqual([p['depth'] for p in reports], [0, 0])
        # Still far below a pixel of area, but visible on the CAD grid.
        with self.assertRaisesRegex(ValueError, '重叠'):
            solve(canvas, shuffle([left, right(29.4999)], seed))

    @given(canvases(), SEEDS)
    def test_small_overlap_without_shared_edge_is_not_a_seam(self, canvas, seed):
        _, _, t = canvas
        main = ring(t, (4, 5, 31, 50))
        tip = {'closed': True, 'points': [t(31 - .00001, 20), t(55, 11), t(55, 40)]}
        with self.assertRaisesRegex(ValueError, '重叠'):
            solve(canvas, shuffle([main, tip], seed))

    @given(SEEDS, st.integers(0, 3), st.integers(0, 5), st.booleans())
    def test_hole_rounding_cannot_erase_a_neighboring_parcel(self, seed, turns, shift, rounded):
        def transform(x, y):
            for _ in range(turns):
                x, y = 64 - y, x
            return [round(x + shift, 4), round(y + shift, 4)]
        canvas = 72, 72, transform
        end = 28.0001 if rounded else 28
        left = dict(closed=True, points=[transform(x, y) for x, y in
                    [(4, 4), (30, 4), (30, 10), (end, 50), (4, 50)]],
                    holes=[corners(transform, (28.75, 29, 28.9, 30))])
        right = dict(closed=True, points=[transform(x, y) for x, y in
                     [(30, 4), (55, 4), (55, 50), (end, 50), (29.5, 20), (30, 10)]])
        a, _ = solve(canvas, [left])
        b, _ = solve(canvas, [right])
        both, _ = solve(canvas, shuffle([left, right], seed))
        self.assertTrue(np.any((a == 0) & (b != 0)))
        np.testing.assert_array_equal(both, a | b)

    @given(SEEDS, st.integers(0, 5), st.integers(1, 3))
    def test_remote_shared_segment_does_not_excuse_a_detached_overlap(self, seed, offset, gap):
        def transform(x, y):
            return [round(x + offset, 4), round(y + offset, 4)]
        left = [(4, 4), (30, 4), (30, 10), (28.0001, 50), (4, 50)]
        right = [(30, 4), (55, 4), (55, 50), (28.0001, 50), (29.5, 20),
                 (30, 10), (30.01, 9), (30.01, 5 + gap), (30, 5)]
        entities = [dict(closed=True, points=[transform(*p) for p in s]) for s in (left, right)]
        with self.assertRaisesRegex(ValueError, '重叠'):
            solve((72, 72, transform), shuffle(entities, seed))

    @given(SEEDS, st.integers(0, 5), st.integers(0, 3))
    def test_equivalent_duplicate_with_subdivided_edge_has_one_stable_raster(self, seed, offset, turns):
        def transform(x, y):
            for _ in range(turns):
                x, y = 64 - y, x
            return [x + offset, y + offset]
        canvas = 72, 72, transform
        a = [(4, 4), (30, 4), (30, 10), (28, 50), (4, 50)]
        b = a[:3] + [(29.5, 20)] + a[3:]
        entities = [dict(closed=True, points=[transform(*p) for p in s]) for s in (a, b)]
        expected, report = solve(canvas, [entities[0]])
        mixed = shuffle(entities, seed)
        for values in (mixed, mixed[::-1]):
            actual, info = solve(canvas, values)
            self.assertEqual(report, info)
            np.testing.assert_array_equal(expected, actual)

    @given(st.integers(256, 512), SEEDS)
    def test_line_only_retains_subpixel_node_tolerance(self, width, seed):
        # Coordinates initially on the legacy noding grid. One end is within
        # a quarter of that grid step and cannot close at exact precision.
        step = .001 * width / 3600

        def transform(x, y):
            return [round(x / step) * step, round(y / step) * step]

        canvas = width, 40, transform
        box = (2, 5, 30, 35)
        entities = edges(transform, box)
        x, y = entities[0]['points'][0]
        entities[0]['points'][0] = [x + step / 4, y]
        mask, _ = solve(canvas, shuffle(entities, seed))
        np.testing.assert_array_equal(mask, oracle(canvas, (box, 255)))
