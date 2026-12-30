"""Decision contracts checked against registered CAD and review primitives."""

from itertools import permutations, product
from pathlib import Path
import sys
import unittest

import numpy as np
import z3 as z

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'workflow_v3'))
from registered import reconcile
from registered_review import check_routes
from studio.ground import PENDING, paint
from studio.surfaces import assess_area


def resolved(marked, mixed, has_hint, model, hint, missing):
    """A bound sample wins. An unresolved mixed face takes precedence over a suggestion."""
    return z.If(marked, model, z.If(mixed, PENDING,
                z.If(has_hint, hint, z.If(missing, PENDING, model))))


class DecisionProofs(unittest.TestCase):
    def test_zero_owner_does_not_prove_domain_and_small_gaps_can_touch_edges(self):
        owner, parent, child = z.Bools('has_owner old_domain new_domain')
        valid = [z.Implies(owner, parent), z.Implies(owner, child)]
        self.prove(valid + [z.Not(parent), child], z.Not(owner))
        self.prove(valid + [z.Not(parent), parent == child], z.Not(child))
        x, y, w, h, width, height, size, cap = z.Ints('x y w h width height size cap')
        box = [x >= 0, y >= 0, w > 0, h > 0, x+w <= width, y+h <= height, size > 0, size <= cap]
        inset = z.And(x > 0, y > 0, x+w < width, y+h < height)
        # A single pixel next to a changed stroke can still be a boundary opening.
        self.prove(box + [width == 9, height == 3, x == 4, y == 0, w == 1, h == 1, size == 1, cap == 2],
                   z.Not(inset))
        px, py = z.Ints('px py')
        self.prove(box + [inset, x <= px, px < x+w, y <= py, py < y+h],
                   z.And(px-1 >= 0, py-1 >= 0, px+1 < width, py+1 < height))

    def test_local_override_has_no_implicit_retraining_and_counts_all_changes(self):
        old, sample, previous = z.Ints('before label stale')
        selected, protected = z.Bools('selected protected')
        result = z.If(selected, sample, old)
        self.prove([z.Not(selected)], result == old)
        self.prove([selected], result == sample)
        self.prove([], z.If(selected, sample, result) == result)
        self.prove([], (result != old) == z.And(selected, old != sample))
        # The same face can have a different answer on an older review page.
        self.prove([old != previous, sample == previous, selected, protected],
                   z.And(result != old, result == previous))
        self.prove([z.Implies(protected, z.And(selected, sample == old)), protected],
                   result == old)

    def test_loss_partition_has_no_double_counted_gaps_or_mixed_pixels(self):
        size, dominant, hit, gap, excluded = z.Ints('size dominant hit gaps excluded')
        assumptions = [0 <= hit, hit <= dominant, dominant <= size, gap >= 0, excluded >= 0]
        minimum = size - dominant
        excess = dominant - hit
        self.prove(assumptions, z.And(minimum >= 0, excess >= 0,
                   minimum + excess + gap + excluded == size - hit + gap + excluded))
        # One hit, the rest extra on known paper, can give perfect recall
        # even though the union denominator is arbitrarily large.
        self.prove([size > 1, hit == 1, dominant == size-1],
                   z.And(size-hit > 0, minimum == 1, excess == size-2))

    def prove(self, conditions, claim):
        solver = z.Solver()
        solver.add(*conditions)
        self.assertEqual(solver.check(), z.sat, solver.sexpr())
        solver.add(z.Not(claim))
        self.assertEqual(solver.check(), z.unsat, solver.sexpr())

    def test_explicit_veto_is_not_the_same_as_missing_evidence(self):
        marked, mixed, missing = z.Bools('marked mixed missing')
        hint, proposal = z.Ints('hint proposal')
        flags, other, more = z.BitVecs('flags other more', 8)
        self.prove([], ((flags | other) | more) == (more | (other | flags)))
        self.prove([flags != 0], (flags | other) != 0)
        self.prove([], ((flags | other) == 0) == z.And(flags == 0, other == 0))
        base = resolved(marked, mixed, hint != PENDING, proposal, hint, missing)
        final = z.If(z.And(flags != 0, z.Not(marked)), PENDING, base)
        self.prove([flags != 0, z.Not(marked)], final == PENDING)
        self.prove([marked, 0 <= proposal, proposal < PENDING], final == proposal)
        self.prove([flags == 0], final == base)
        # Without the separate flag the sample-trained predictor wins. The
        # independent DXF fixture reproduces this with a real 567-pixel patch.
        self.prove([flags != 0, z.Not(marked), z.Not(mixed), z.Not(missing),
                    hint == PENDING, proposal == 2], z.And(base == 2, final == PENDING))

    def test_original_tile_index_is_lossless_while_preview_sampling_is_not(self):
        identifier = z.BitVec('owner24', 24)
        channels = [z.Extract(i+7, i, identifier) for i in (0, 8, 16)]
        packed = sum(z.ZeroExt(16, channel) << (8*i) for i, channel in enumerate(channels))
        self.prove([], packed == identifier)
        x, y, width, height = z.Ints('x y width height')
        side = 1024
        cols = (width+side-1)/side
        self.prove([0 <= x, x < width, width <= 30000, 0 <= y, y < height, height <= 30000],
                   z.And(x/side < cols, y/side < (height+side-1)/side,
                         (x/side)*side+x%side == x, (y/side)*side+y%side == y))
        # Projecting to one centre per 2x1 cell loses both identity and area.
        self.prove([0 <= x, x < 2800, 0 <= y, y < 2800], 2*x+1 != 2*y)

    def test_one_psd_cannot_keep_two_inconsistent_document_contexts(self):
        a, b, document = z.Ints('light_a light_b light_doc')
        self.prove([a != b, -360 <= a, a <= 360, -360 <= b, b <= 360],
                   z.Not(z.And(document == a, document == b)))
        # This is an equality contract. It makes no claim of a visible change
        # for a particular layer that ignores global light.
        self.prove([a == b, document == a], document == b)

    def test_complete_receipt_needs_exact_product_membership(self):
        # Four product slots and one unexpected file. A veil adds the fourth
        # product only. Empty loops over an incomplete receipt cannot certify it.
        veil = z.Bool('veil')
        required = z.If(veil, z.BitVecVal(15, 5), z.BitVecVal(7, 5))
        listed, present, matched = z.BitVecs('listed present matched', 5)
        prior = (listed & present & matched) == listed
        valid = z.And(listed == required, prior)
        self.prove([valid], z.And(listed & 7 == 7, listed & 16 == 0,
                                  (listed & 8 != 0) == veil,
                                  present & required == required, matched & required == required))
        self.prove([listed == 0, present == 0], z.And(prior, z.Not(valid)))
        self.prove([listed & 8 == 0, veil], z.Not(valid))
        # A match of RGB sample triples alone does not establish profile identity.
        px, other = z.BitVecs('sample other', 24)
        icc, second = z.Ints('profile second')
        self.prove([px == other, icc != second], z.Not(z.And(px == other, icc == second)))

    def test_offsite_indices_are_disjoint_and_no_scope_can_teach_a_class(self):
        # Per cell: components have positive 1-based IDs. The outside ID
        # offset equals the number of real inside faces, excluding row zero.
        last, n, a, b = z.Ints('last extra_count inside_id outside_id')
        selected, protected, inside, anchored = z.Bools('selected protected inside anchored')
        ext = z.And(selected, z.Not(inside), z.Not(protected))
        new_id = z.If(ext, last+b, z.If(z.And(inside, z.Not(protected)), a, 0))
        train = z.And(anchored, new_id > 0, new_id <= last)
        bounds = [last > 0, n > 0, 1 <= a, a <= last, 1 <= b, b <= n]
        self.prove(bounds, z.And((new_id > last) == ext, new_id >= 0, new_id <= last+n))
        self.prove(bounds+[ext], z.Not(train))
        self.prove(bounds+[inside, z.Not(protected)], z.And(new_id == a, train == anchored))
        self.prove(bounds+[protected], new_id == 0)
        code = z.Int('outside_code')
        fill = z.If(ext, z.If(anchored, code, PENDING), 0)
        self.prove(bounds+[ext, z.Not(anchored)], fill == PENDING)
        self.prove(bounds+[ext, anchored, 0 <= code, code < PENDING], fill == code)

    def test_export_precision_bounds_interpolated_displacement_not_overlap_area(self):
        # In grid units, a straight segment with fixed endpoints and a
        # rounded split vertex has piecewise-linear displacement. On each
        # piece a convex combination of endpoint errors stays in the box.
        t, a, b, length = z.Reals('fraction error_a error_b length')
        half = z.RealVal('1/2')
        delta = (1-t)*a + t*b
        self.prove([0 <= t, t <= 1, -half <= a, a <= half, -half <= b, b <= half],
                   z.And(-half <= delta, delta <= half))
        # Area of a triangular sliver cannot determine the maximum
        # displacement. Equal areas can have markedly different heights.
        self.prove([length > 0, a == half, b == 4*a],
                   z.And(length*a/2 == (length/4)*b/2, b > 1))

    def test_nested_ring_parity_counts_a_duplicate_once(self):
        # On a laminar family, a cell belongs to a unique chain of strict
        # ancestors. Ring identity, geometry and raster boundaries are premises.
        depth = z.Int('containing_rings')
        self.prove([depth >= 0], (depth % 2 == 1) == ((depth+2) % 2 == 1))
        self.prove([depth >= 0], (depth % 2 == 1) != ((depth+1) % 2 == 1))
        # Counting both a polygonized hole and a repeated outline restores
        # an excluded cell. Deduplication removes the second toggle.
        self.prove([depth == 1], z.And((depth+1)%2 == 0, (depth+2)%2 == 1))

    def test_local_hole_subtraction_cannot_erase_a_sibling(self):
        a, b, hole, island, other = z.Bools('a b hole island other')
        local = z.And(a, z.Not(z.And(hole, z.Not(island))))
        combined = z.Or(local, b)
        global_cut = z.And(z.Or(a, b), z.Not(hole))
        self.prove([b], combined)
        self.prove([a, b, hole, z.Not(island)], z.And(combined, z.Not(global_cut)))
        self.prove([a, hole, island], local)
        self.prove([z.Not(a)], z.Not(local))
        self.prove([], z.Or(combined, other) == z.Or(b, z.Or(other, local)))

    def test_derived_hops_saturate_without_exceeding_the_wavefront_bound(self):
        raw, cap = z.Ints('rounded limit')
        hops = z.If(raw > cap, cap, z.If(raw < 1, 1, raw))
        self.prove([cap > 0], z.And(hops >= 1, hops <= cap))
        self.prove([cap > 0, raw >= 1, raw <= cap], hops == raw)
        self.prove([raw == 640, cap == 256], z.And(hops == 256, raw > cap))

    def test_canvas_height_is_the_minimal_containing_integer(self):
        # Let a/b be the positive projected height of the measured frame.
        # Euclidean division of a by b gives q and r. Floating point in the
        # input geometry is upstream of this contract.
        a, b, q, r = z.Ints('extent denominator quotient remainder')
        n = z.If(r == 0, q, q+1)
        self.prove([a > 0, b > 0, q >= 0, r >= 0, r < b, a == b*q+r],
                   z.And(n >= 1, (n-1)*b < a, a <= n*b))
        self.assertEqual(7 * 58 // 14, 29)
        self.assertGreater(7 * (58 / 14), 29)


    def test_bound_sample_is_immutable_even_when_cad_disagrees(self):
        model, hint = z.Ints('sample supported_hint')
        mixed, known, missing = z.Bools('mixed known missing')
        outcome = resolved(True, mixed, known, model, hint, missing)
        self.prove([0 <= model, model < PENDING, known, hint != model], outcome == model)
        self.prove([0 <= model, model < PENDING, mixed], outcome == model)

        values = np.array([PENDING, 1, 1], np.uint8)
        marked = np.array([False, True, True])
        hints = np.array([PENDING, 2, PENDING], np.uint8)
        actual, queue, details = reconcile(values, marked, np.array([], dtype=int), hints,
                                           np.array([False, False, True]))
        np.testing.assert_array_equal(actual, values)
        self.assertEqual(queue.tolist(), [])
        self.assertEqual(details['sampledMixedFaces'], 1)
        self.assertEqual(details['conflictFaces'], [])

    def test_missing_classes_abstain_only_without_usable_surface_evidence(self):
        model, hint = z.Ints('proposed_class cad_class')
        known, mixed = z.Bools('has_cad_class mixed_face')
        facts = [0 <= model, model <= PENDING, 0 <= hint, hint < PENDING]
        result = resolved(False, mixed, known, model, hint, True)
        self.prove([*facts, known, z.Not(mixed)], result == hint)
        self.prove([*facts, z.Or(z.Not(known), mixed)], result == PENDING)
        self.prove([*facts, z.Not(known), z.Not(mixed)],
                   resolved(False, mixed, known, model, hint, False) == model)

        # The two material codes exercise equality and inequality. PENDING is a distinct state.
        observed_banks = ((), (1,), (2,), (1, 2))
        for observed in observed_banks:
            codes = (*observed, PENDING)
            for model_code, hint_code, extra_hint, mixed_face in product(codes, (1, 2, PENDING),
                                                                         (1, 2, PENDING), (False, True)):
                if mixed_face and hint_code != PENDING:
                    continue  # geometric_votes emits PENDING for mixed faces.
                with self.subTest(observed=observed, model=model_code, hint=hint_code,
                                  extra_hint=extra_hint, mixed=mixed_face):
                    face = len(observed) + 1
                    values = np.array([PENDING, *observed, model_code, PENDING], np.uint8)
                    marked = np.array([False, *([True] * len(observed)), False, False])
                    hints = np.array([PENDING, *([PENDING] * len(observed)), hint_code, extra_hint], np.uint8)
                    mixed = np.zeros(len(values), dtype=bool)
                    mixed[face] = mixed_face
                    actual, _, details = reconcile(values, marked, np.array([face, face + 1]), hints, mixed)
                    missing = sorted({hint_code, extra_hint} - {PENDING, *observed})
                    expected = resolved(False, mixed_face, hint_code != PENDING, model_code, hint_code, bool(missing))
                    self.assertEqual(int(actual[face]), z.simplify(expected).as_long())
                    self.assertEqual(details['unseenCadClasses'], missing)

    def test_priority_is_stable_and_unseen_hints_are_not_model_conflicts(self):
        candidate_a, candidate_b, queue_size = z.Ints('queue_index_a queue_index_b queue_size')
        urgent_a, urgent_b = z.Bools('urgent_a urgent_b')
        facts = [0 <= candidate_a, candidate_a < queue_size, 0 <= candidate_b,
                 candidate_b < queue_size, candidate_a != candidate_b]
        rank_a = z.If(urgent_a, candidate_a, queue_size + candidate_a)
        rank_b = z.If(urgent_b, candidate_b, queue_size + candidate_b)
        self.prove([*facts, urgent_a, z.Not(urgent_b)], rank_a < rank_b)
        self.prove([*facts, urgent_a == urgent_b], (rank_a < rank_b) == (candidate_a < candidate_b))
        self.prove(facts, rank_a != rank_b)

        values = np.array([PENDING, 1, 1, 1, 1, 1, 2], np.uint8)
        marked = np.array([False, False, False, False, False, True, True])
        hints = np.array([PENDING, 2, PENDING, 3, PENDING, PENDING, PENDING], np.uint8)
        mixed = np.array([False, False, True, False, False, False, False])
        for order in permutations([1, 2, 3, 4]):
            actual, priority, details = reconcile(values, marked, np.array(order), hints, mixed)
            self.assertEqual(details['conflictFaces'], [1])
            self.assertEqual(details['splitCandidates'], [2])
            self.assertEqual(details['unseenCadClasses'], [3])
            self.assertEqual(actual.tolist(), [PENDING, 2, PENDING, 3, PENDING, 1, 2])
            self.assertEqual(priority.tolist(), sorted(order, key=lambda face: face not in (1, 2)))

    def test_disputed_route_matches_every_small_grid_and_needs_complete_mask(self):
        legend = {0: 'Paper', 1: 'Paving'}
        route = dict(name='Approved material along route', points=[[0, 0], [2, 0]], codes=[1])
        # All simple paths from the top-left to the top-right of a 2×3 four-neighbour grid.
        paths = ((0, 1, 2), (0, 1, 4, 5, 2), (0, 3, 4, 1, 2), (0, 3, 4, 5, 2))
        for state in product((0, 1, 2), repeat=6):
            arr = np.array(state, np.uint8).reshape(2, 3)
            materials = (arr != 0).astype(np.uint8)
            actual = check_routes([route], materials, legend, disputed=arr == 2)[0]['passed']
            self.assertEqual(actual, any(all(state[i] == 1 for i in path) for path in paths), state)

        # A display-only bridge disappears when the mask marks the uncertain midpoint.
        owners = np.array([[0, 2, 0], [1, 0, 3]], np.uint16)
        domain = np.array([[False, True, False], [True, True, True]])
        values = np.array([PENDING, 1, 2, 1], np.uint8)
        materials, ties, unreachable = paint(owners, values, domain, hops=1)
        route['points'] = [[0, 1], [2, 1]]
        self.assertTrue(ties[1, 1])
        self.assertTrue(check_routes([route], materials, legend)[0]['passed'])
        self.assertFalse(check_routes([route], materials, legend, disputed=ties | unreachable | ~domain)[0]['passed'])

        # Material code 1 is identical for all sources, so material ties alone
        # hide that the only nearby source at the centre was a disputed face.
        from registered import conflict_scope
        owners = np.array([[0, 0, 0, 2, 0, 0, 0], [1, 0, 0, 0, 0, 0, 3]], np.uint16)
        domain = (owners != 0)
        domain[1, :] = True
        values = np.array([PENDING, 1, 1, 1], np.uint8)
        contested = np.array([False, False, True, False])
        materials, ties, unreachable = paint(owners, values, domain, hops=2)
        route['points'] = [[0, 1], [6, 1]]
        self.assertFalse(ties.any())
        invalid = ties | unreachable | ~domain
        self.assertTrue(check_routes([route], materials, legend, disputed=invalid | contested[owners])[0]['passed'])
        disputed = conflict_scope(owners, contested, domain, hops=2)
        np.testing.assert_array_equal(disputed[1], [False, False, True, True, True, False, False])
        self.assertFalse(check_routes([route], materials, legend, disputed=invalid | disputed)[0]['passed'])

    def test_area_receipts_match_scalar_partition_for_every_pixel_state(self):
        counts = ('reference', 'matched', 'wrong', 'missed', 'extra', 'outside', 'unseen',
                  'unknownReference', 'fillOnUnknown', 'domainPixels')
        for undecided in (17, PENDING):
            states = list(product((0, 1, 2, undecided), (0, 1, 2, undecided), (False, True)))
            aggregate = dict.fromkeys(counts, 0)
            for ref, pred, inside in states:
                filled = pred not in (0, undecided)
                expected = dict.fromkeys(counts, 0)
                if not inside:
                    expected['outside'] = int(filled)
                else:
                    expected['domainPixels'] = 1
                    if ref == undecided:
                        expected['unknownReference'] = 1
                        expected['fillOnUnknown'] = int(filled)
                    else:
                        expected['unseen'] = int(pred == undecided)
                        if ref == 0:
                            expected['extra'] = int(filled)
                        else:
                            expected['reference'] = 1
                            status = 'matched' if ref == pred else ('wrong' if filled else 'missed')
                            expected[status] = 1
                actual = assess_area(np.array([[ref]], np.uint8), np.array([[pred]], np.uint8),
                                     np.array([[inside]]), undecided=undecided)
                self.assertEqual({key: actual[key] for key in counts}, expected, (ref, pred, inside))
                for key in counts:
                    aggregate[key] += expected[key]

            ref, pred, domain = (np.asarray(col, dtype=dtype).reshape(8, 4)
                                 for col, dtype in zip(zip(*states), (np.uint8, np.uint8, bool), strict=True))
            for tile in (1, 3, 8, 131):
                actual = assess_area(ref, pred, domain, undecided=undecided, tile_rows=tile)
                self.assertEqual({key: actual[key] for key in counts}, aggregate)
                self.assertEqual(actual['reference'], actual['matched'] + actual['wrong'] + actual['missed'])
                filled = int(np.count_nonzero((pred != 0) & (pred != undecided)))
                self.assertEqual(filled, sum(actual[k] for k in ('matched', 'wrong', 'extra', 'outside', 'fillOnUnknown')))
                self.assertEqual(actual['matchOnUnion'], actual['matched'] /
                                 (actual['reference'] + actual['extra'] + actual['outside']))

        ref = np.array([[1, 0, 0], [1, 1, 1]], np.uint8)
        pred = np.array([[1, 0, 0], [0, 0, 0]], np.uint8)
        domain = np.ones((2, 3), dtype=bool)
        row_scores = [assess_area(ref[i:i + 1], pred[i:i + 1], domain[i:i + 1])['matchOnUnion']
                      for i in range(2)]
        self.assertEqual(row_scores, [1, 0])
        self.assertEqual(assess_area(ref, pred, domain, tile_rows=1)['matchOnUnion'], 0.25)


if __name__ == '__main__':
    unittest.main()
