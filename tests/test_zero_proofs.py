"""Small proofs with stated domains. These are not claims about CAD semantics."""

from itertools import product
from pathlib import Path
import sys
import unittest

import numpy as np
import z3 as z

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workflow_v3"))
from studio.zero import combine, components
from studio.surfaces import restore_strokes


class Contracts(unittest.TestCase):
    def impossible(self, *constraints):
        s = z.Solver()
        s.add(*constraints)
        self.assertEqual(s.check(), z.unsat)

    def test_evidence_union(self):
        # All 256 x 256 pairs under the actual uint8 union, including repetition.
        x, y = np.indices((256, 256), dtype=np.uint8)
        bands = {"kerb": x, "turf": y}
        m = combine(bands, ["kerb", "turf"])
        np.testing.assert_array_equal(m, np.maximum(x, y))
        np.testing.assert_array_equal(m, combine(bands, ["turf", "kerb", "turf"]))

    def test_connected_exterior_never_becomes_a_closed_face(self):
        # All binary 3x3 inputs. Verify edge flags via independent reachability.
        for bits in product((0, 1), repeat=9):
            ink = np.array(bits, dtype=np.uint8).reshape(3, 3)
            _, labels, _, edge = components(ink, 0)
            reachable = {i for i in range(9) if i != 4 and not bits[i]}
            if not bits[4] and reachable.intersection([1, 3, 5, 7]):
                reachable.add(4)
            self.assertEqual({i for i, j in enumerate(labels.flat) if j and edge[j]}, reachable)

    def test_abstention_is_not_a_bridge(self):
        # All one-pixel barriers in a 7-cell row, all radii through its diameter.
        for wall, steps in product(range(1, 6), range(7)):
            ids = np.zeros((1, 7), np.uint8)
            ids[0, 0] = 6
            ids[0, wall] = 255
            out, _ = restore_strokes(ids, ids != 255, steps)
            self.assertFalse(out[0, wall + 1 :].any())

    def test_water_and_floor_priority(self):
        # Single pixel after seed propagation, before final crop.
        old = z.Int("old")
        building, water = 14, 7
        from studio.common import CODES

        self.assertEqual((building, water), (CODES["building"], CODES["water"]))
        room, has_outline, pocket, protected, road = z.Bools("room outline pocket protected road")
        a = z.If(z.And(room, z.Not(has_outline), old != 0, old != water), building, old)
        b = z.If(z.And(pocket, a != 0, a != water, a != building, z.Not(protected), z.Not(road)), water, a)
        self.impossible(z.Or(old == 0, old == building, old == water), b != old)
        self.impossible(z.Or(protected, road), b != a)

    def test_sports_support_bound(self):
        # A sufficient upper bound for a union of clipped square patches.
        r, n, total, covered = z.Ints("r n total covered")
        self.impossible(
            r >= 0,
            n >= 0,
            total > 0,
            covered <= n * (2 * r + 1) ** 2,
            5 * n * (2 * r + 1) ** 2 < 3 * total,
            5 * covered >= 3 * total,
        )

    def test_recovering_a_facade_from_absence_is_underdetermined(self):
        # Two physically distinct plans, identical sparse floor observation.
        building_a, building_b, omitted_a, omitted_b = z.Bools("b1 b2 m1 m2")
        ink_a = z.And(building_a, z.Not(omitted_a))
        ink_b = z.And(building_b, z.Not(omitted_b))
        s = z.Solver()
        s.add(building_a, omitted_a, z.Not(building_b), z.Not(omitted_b), ink_a == ink_b)
        self.assertEqual(s.check(), z.sat)
        classifier = z.Function("floor_label", z.BoolSort(), z.BoolSort())
        self.impossible(
            ink_a == ink_b,
            building_a != building_b,
            classifier(ink_a) == building_a,
            classifier(ink_b) == building_b,
        )

    def test_xref_translation(self):
        # Real arithmetic. The block and INSBASE offsets must each be applied once.
        p, b, i, a, d, scale = z.Reals("p b i a d scale")
        placed = lambda x, origin: a + scale * ((x + b - origin) - b)
        self.impossible(placed(p + d, i + d) != a + scale * (p - i))
        self.impossible(placed(i, i) != a)

    def test_perimeter_requires_several_mouths(self):
        mouths, edges, corners = z.Ints("mouths edges corners")
        wide, strip, framed = z.Bools("wide strip framed")
        accepted = z.Or(
            z.And(wide, mouths >= 3), z.And(framed, strip, corners == 0, mouths >= 2, edges >= 2)
        )
        self.impossible(mouths <= edges, edges < 2, accepted)
        self.impossible(z.Not(wide), corners > 0, accepted)

    def test_superposition_cannot_reveal_intent(self):
        # A closed ring on a dedicated water layer and one on a planting layer
        # yield identical flattened black strokes, yet distinct target labels.
        from studio.zero import propose

        ink = np.zeros((125, 155), np.uint8)
        import cv2

        cv2.rectangle(ink, (27, 32), (93, 102), 32, 1)
        green = {"turf": ink}
        water = {"pool": ink, "rim": ink.copy()}
        keys = ("turf", "pool", "rim")
        np.testing.assert_array_equal(combine(green, keys), combine(water, keys))
        self.assertNotEqual(propose(green, 200)[0][54, 54], propose(water, 200)[0][54, 54])
