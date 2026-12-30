"""Formal obligations and executable witnesses at workflow boundaries."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from hypothesis import given, strategies as st
import numpy as np
from PIL import Image
import z3 as z

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'workflow_v3'))
import verify as ps_readback
from surface_output import validate_layout
from studio import audit, project
from studio.common import CODES, load, save, write
from studio.geometry import target, trim
from studio.ground import PENDING, classify, close_ink_voids, paint
from studio.surfaces import assess_area, display_domain, fingerprint, partition


class BoundaryProofs(unittest.TestCase):
    def prove(self, assumptions, claim):
        solver = z.Solver()
        solver.add(*assumptions)
        self.assertEqual(solver.check(), z.sat, solver.sexpr())
        solver.add(z.Not(claim))
        self.assertEqual(solver.check(), z.unsat, solver.sexpr())

    def example(self, *conditions):
        solver = z.Solver()
        solver.add(*conditions)
        self.assertEqual(solver.check(), z.sat, solver.sexpr())
        return solver.model()

    def test_area_partition_and_exact_scope_of_perfect_score(self):
        reference, predicted = z.Ints('reference predicted')
        domain = z.Bool('domain')
        valid = z.And(domain, reference != PENDING)
        expected = z.And(valid, reference != 0)
        filled = z.And(predicted != 0, predicted != PENDING)
        matched = z.And(expected, reference == predicted)
        wrong = z.And(expected, filled, reference != predicted)
        missed = z.And(expected, z.Not(filled))
        extra = z.And(valid, z.Not(expected), filled)
        outside = z.And(z.Not(domain), filled)
        fill_on_unknown = z.And(domain, reference == PENDING, filled)

        def count(*masks):
            return z.Sum([z.If(mask, 1, 0) for mask in masks])

        self.prove([0 <= reference, reference <= 255, 0 <= predicted, predicted <= 255],
                   z.And(count(expected) == count(matched, wrong, missed),
                         count(filled) == count(matched, wrong, extra, outside, fill_on_unknown)))
        m, w, u, e, o, q = z.Ints('matched wrong missed extra outside fillOnUnknown')
        nonnegative = [number >= 0 for number in (m, w, u, e, o, q)]
        denominator = m + w + u + e + o
        self.prove([*nonnegative, denominator > 0],
                   (m == denominator) == z.And(w == 0, u == 0, e == 0, o == 0))
        model = self.example(*nonnegative, m == 1, m == denominator, q == 100)
        self.assertEqual(model[q].as_long(), 100)

    def test_statistical_scope_and_display_scope_have_distinct_area(self):
        site, extension, protected = z.Bools('site extension protected')
        display = z.And(z.Or(site, extension), z.Not(protected))
        inside = z.And(site, z.Not(protected))
        added = z.And(z.Not(site), extension, z.Not(protected))
        self.prove([], z.If(display, 1, 0) == z.If(inside, 1, 0) + z.If(added, 1, 0))
        model = self.example(site, protected, z.Not(display))
        self.assertTrue(z.is_true(model.eval(site)))
        model = self.example(z.Not(site), extension, z.Not(protected), display)
        self.assertTrue(z.is_true(model.eval(display)))

    def test_local_fill_limit_does_not_bound_total_filled_area(self):
        size_a, size_b, cap = z.Ints('sizeA sizeB cap')
        conditions = [0 < size_a, size_a <= cap, 0 < size_b, size_b <= cap]
        self.prove(conditions, size_a + size_b <= 2 * cap)
        model = self.example(*conditions, cap == 1, size_a + size_b > cap)
        self.assertEqual((model[size_a].as_long(), model[size_b].as_long()), (1, 1))

    def test_one_sample_per_face_cannot_certify_homogeneous_truth(self):
        sampled_pixel, other_pixel = z.Ints('sampledPixel otherPixel')
        sampled_truth, other_truth = z.Ints('sampledTruth otherTruth')
        face = z.Function('face', z.IntSort(), z.IntSort())
        material = z.Function('materialOfFace', z.IntSort(), z.IntSort())
        data = [sampled_pixel != other_pixel, face(sampled_pixel) == face(other_pixel),
                face(sampled_pixel) > 0, material(face(sampled_pixel)) == sampled_truth]
        self.prove([*data, sampled_truth == other_truth], material(face(other_pixel)) == other_truth)
        witness = self.example(*data, sampled_truth == 1, other_truth == 2,
                               material(face(other_pixel)) != other_truth)
        self.assertEqual(witness.eval(material(face(other_pixel))).as_long(), 1)

    def test_independent_receipts_require_a_shared_revision_to_compose(self):
        reviewed_revision, rendered_revision, requested_revision = z.Ints('reviewed rendered requested')
        signed, read_back = z.Bools('signed readBack')
        receipts = [signed, read_back, reviewed_revision > 0, rendered_revision > 0,
                    requested_revision > 0, rendered_revision == requested_revision]
        self.prove([*receipts, reviewed_revision == rendered_revision],
                   z.And(signed, read_back, reviewed_revision == requested_revision))
        witness = self.example(*receipts, reviewed_revision == 1, rendered_revision == 2,
                               reviewed_revision != requested_revision)
        self.assertEqual(witness[requested_revision].as_long(), 2)


class WorkflowWitnesses(unittest.TestCase):
    def make_project(self, root):
        root.mkdir()
        width = height = 12
        ring = dict(id='site', closed=True, points=[[1, 1], [10, 1], [10, 10], [1, 10]])
        boundary = dict(width=width, height=height, roles={'site': [ring]})
        write(root / 'boundary.json', boundary)
        mask, _ = target(boundary)
        save(root / 'target.png', mask)
        write(root / 'appearance.json', dict(strategy='adjacent', lines=[], hatches=[],
                                             normalWidth=1, fireWidth=2))
        write(root / 'project.json', dict(width=width, height=height, dpi=600,
                                         projectId='synthetic-material', title='Synthetic',
                                         drawingDigest='2' * 64, sourceWarnings=[],
                                         unmatched=[], assets=project.fingerprint(root)))
        owners, objects = trim((mask > 0).astype(np.uint16),
                               [dict(index=1, role='ground', status='accepted', material='hard',
                                     reason='Synthetic CAD evidence', name='Hard')])
        return project.make_revision(root, owners, objects, 1, 3, dict(action='build'))

    def test_display_extensions_and_prediction_on_unknown_have_separate_totals(self):
        reference = np.array([[1, PENDING, 0, 0]], dtype=np.uint8)
        predicted = np.array([[1, 2, 2, 0]], dtype=np.uint8)
        site = np.array([[True, True, False, True]])
        extension = np.array([[False, False, True, False]])
        protected = np.array([[False, False, False, True]])
        display = display_domain(site, extension, protected)
        np.testing.assert_array_equal(site, [[True, True, False, True]])
        np.testing.assert_array_equal(display, [[True, True, True, False]])

        site_report = assess_area(reference, predicted, site)
        self.assertEqual(site_report['outside'], 1)
        self.assertEqual(site_report['extra'], 0)
        on_display = assess_area(reference, predicted, display, tile_rows=1)
        self.assertEqual(on_display['outside'], 0)
        self.assertEqual(on_display['extra'], 1)

        predicted[0, 2] = 0
        scoped_report = assess_area(reference, predicted, site)
        self.assertEqual(scoped_report['matchOnUnion'], 1)
        self.assertEqual(scoped_report['domainPixels'], 3)
        self.assertEqual(scoped_report['unknownReference'], 1)
        self.assertEqual(scoped_report['fillOnUnknown'], 1)

    @given(st.integers(1, 8), st.integers(1, 4), st.integers(1, 254), st.data())
    def test_each_accepted_component_is_counted_once_and_scope_cannot_add_fills(self, count, width, code, data):
        materials = np.full((5, count * (width + 1) + 1), code, dtype=np.uint8)
        domain = np.ones_like(materials, dtype=bool)
        qualified = np.zeros_like(domain)
        protected = np.zeros_like(domain)
        blocked = data.draw(st.sets(st.integers(0, count - 1)))
        for i in range(count):
            x = 1 + i * (width + 1)
            materials[2, x:x + width] = 0
            materials[2, x] = PENDING
            qualified[2, x:x + width] = True
            if i in blocked:
                domain[1, x] = False

        output, components = close_ink_voids(materials, qualified, protected,
                                             max_area=width, domain=domain)
        changed = output != materials
        self.assertEqual(int(changed.sum()), (count - len(blocked)) * width)
        self.assertEqual(sum(row['pixels'] for row in components), int(changed.sum()))
        self.assertFalse(np.any(changed & ~domain))
        np.testing.assert_array_equal(output[changed], code)
        repeated, second_pass = close_ink_voids(output, qualified, protected,
                                                max_area=width, domain=domain)
        np.testing.assert_array_equal(repeated, output)
        self.assertEqual(second_pass, [])

    def test_enclosed_voids_respect_per_component_cap_and_explicit_domain(self):
        materials = np.ones((5, 7), dtype=np.uint8)
        materials[2, 1] = materials[2, 5] = PENDING
        qualified_paper = np.zeros_like(materials, dtype=bool)
        protected = np.zeros_like(qualified_paper)
        out, components = close_ink_voids(materials, qualified_paper, protected, max_area=1)
        self.assertEqual([row['pixels'] for row in components], [1, 1])
        self.assertEqual(int(np.count_nonzero(out != materials)), 2)

        domain = np.ones_like(protected)
        domain[2, 5] = False
        protected[1, 1] = True  # Protected neighbour vetoes the whole left component.
        strict, selected = close_ink_voids(materials, qualified_paper, protected,
                                          max_area=1, domain=domain)
        np.testing.assert_array_equal(strict, materials)
        self.assertEqual(selected, [])
        repeated, selected = close_ink_voids(out, qualified_paper, protected,
                                            max_area=1, domain=domain)
        np.testing.assert_array_equal(repeated, out)
        self.assertEqual(selected, [])

    @given(st.integers(2, 8), st.integers(2, 9))
    def test_sample_area_requires_the_exact_owner_counts(self, height, split):
        band = np.zeros((height, 2 * split + 2), dtype=np.uint8)
        band[:, split] = 255
        _, owners, stats, _ = partition({'kerb': band}, band.shape)
        a, b = int(owners[0, 0]), int(owners[0, -1])
        self.assertNotEqual(stats[a, 4], stats[b, 4])
        source = '1' * 64
        samples = dict(source=source, owners=fingerprint(owners), samples=[[0, 0, 1]])
        features = np.zeros((len(stats), 1))
        _, _, _, _, review = classify(owners, source, [0, 1], stats, features, samples)
        self.assertEqual(review['evidencePixels'], height * split)
        self.assertEqual(review['total'], height * (2 * split + 1))
        swapped = stats.copy()
        swapped[[a, b], 4] = swapped[[b, a], 4]
        self.assertEqual(int(swapped[:, 4].sum()), int(stats[:, 4].sum()))
        with self.assertRaisesRegex(ValueError, 'Face areas'):
            classify(owners, source, [0, 1], swapped, features, samples)

    def test_layout_rejects_return_to_closed_group_before_artwork_creation(self):
        library = SimpleNamespace(fx={22: object()})
        group = dict(name='Ground', kind='group', label=0)
        symbol = dict(name='Symbol', kind='material', code=2, style=22, label=0, rgb='#112233')
        carrier = dict(name='Paving', parent='Ground', kind='material', code=1,
                       under=[2], style=22, label=0, rgb='#334455')
        paper = dict(name='Paper', kind='paper', label=0, rgb='#FFFFFF')
        validate_layout([symbol, group, carrier, paper], [1, 2], [], library)
        with self.assertRaises(ValueError):
            validate_layout([group, symbol, carrier, paper], [1, 2], [], library)
        inside_symbol = dict(symbol, parent='Ground')
        validate_layout([group, inside_symbol, carrier, paper], [1, 2], [], library)
        with self.assertRaises(ValueError):
            validate_layout([group, carrier, inside_symbol, paper], [1, 2], [], library)

    def test_same_reviewed_sample_has_two_possible_interior_truths(self):
        band = np.zeros((3, 5), dtype=np.uint8)
        _, owners, stats, _ = partition({'kerb': band}, band.shape)
        source = '1' * 64
        samples = dict(source=source, owners=fingerprint(owners), samples=[[1, 1, 1]])
        values, marked, _, _, review = classify(owners, source, [0, 1, 2], stats,
                                               np.zeros((len(stats), 1)), samples)
        domain = np.ones_like(owners, dtype=bool)
        predicted, _, _ = paint(owners, values, domain, hops=0)
        np.testing.assert_array_equal(marked, [False, True])
        self.assertFalse(review['releaseReady'])

        homogeneous = np.ones_like(band)
        mixed = homogeneous.copy()
        mixed[1, 3] = 2
        self.assertEqual(homogeneous[1, 1], mixed[1, 1])
        self.assertEqual(assess_area(homogeneous, predicted, domain)['wrong'], 0)
        self.assertEqual(assess_area(mixed, predicted, domain)['wrong'], 1)

    def test_signed_route_does_not_measure_an_undeclared_material_patch(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'source'
            revision = self.make_project(root)
            self.assertFalse(audit.verify(root, revision)['releaseReady'])
            route = dict(name='Declared route', points=[[2, 2], [9, 2]], materials=['hard'],
                         clip=[1, 1, 11, 4])
            signed = project.signoff(root, dict(projectId='synthetic-material', revision=1,
                                               drawingDigest='2' * 64, reviewer='Synthetic reviewer',
                                               visualReview='Review fixture', acknowledgedWarnings=[],
                                               checks=[route]))
            receipt = audit.verify(root, signed)
            self.assertTrue(receipt['releaseReady'])
            self.assertEqual(receipt['checks'], 1)
            self.assertEqual(receipt['failedChecks'], [])

            predicted = load(signed / 'materials.png')
            truth = predicted.copy()
            truth[7:9, 7:9] = CODES['lawn']
            mask = load(root / 'target.png')
            self.assertEqual(assess_area(truth, predicted, mask > 0)['wrong'], 4)

    def test_successful_readback_does_not_change_audit_status(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            revision = self.make_project(out / 'source')
            audited = audit.verify(revision.parent, revision)
            self.assertEqual(audited['pendingObjects'], 0)
            self.assertFalse(audited['releaseReady'])
            write(out / '任务.json', dict(name='Synthetic', kind='project', width=12, height=12, dpi=600,
                                         master='Synthetic', audit=dict(audited, releaseReady=True)))
            write(out / 'PS会话.json', dict(unchanged=True, result='OK Synthetic native boundary'))
            image = Image.new('RGB', (12, 12), 'white')
            image.save(out / 'Synthetic.png')
            Image.new('RGB', (12, 12), 'black').save(out / '关闭效果.png')
            icc = b'Synthetic ICC payload'
            image.save(out / 'Synthetic.tif', dpi=(600, 600), icc_profile=icc)
            (out / 'Synthetic.psd').write_bytes(b'Synthetic PSD boundary')
            ps = SimpleNamespace(size=image.size, topil=lambda **_: image)
            with (patch.object(ps_readback.PSDImage, 'open', return_value=ps),
                  patch.object(ps_readback, 'check_document', return_value={})):
                receipt = ps_readback.evaluate(out, SimpleNamespace(icc=icc), revision)
            self.assertEqual(receipt['changed'], 144)
            self.assertFalse(receipt['releaseReady'])
            self.assertEqual(receipt['blockers'], audited['blockers'])


if __name__ == '__main__':
    unittest.main()
