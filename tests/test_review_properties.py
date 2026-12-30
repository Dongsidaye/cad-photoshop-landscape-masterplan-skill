"""Generated counterexamples for revision ownership, release gates and WCS registration."""

import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'workflow_v3'))
from cad.geometry import CanvasTransform
from ezdxf.math import Vec3
from studio import audit, project
from studio.common import CODES, hash_file, load, read, save, write
from studio.geometry import target, trim


DRAWING_DIGEST = 'a' * 64
NON_HARD = st.sampled_from([k for k in CODES if k != 'hard'])


def seed(root, width, status='accepted', material='hard', reason='CAD'):
    height = 18
    ring = dict(id='site', closed=True, points=[[1, 1], [width - 2, 1],
                                              [width - 2, height - 2], [1, height - 2]])
    boundary = dict(width=width, height=height, roles={'site': [ring]})
    write(root / 'boundary.json', boundary)
    mask, _ = target(boundary)
    save(root / 'target.png', mask)
    write(root / 'appearance.json', dict(strategy='adjacent', lines=[], hatches=[], normalWidth=1, fireWidth=2))
    write(root / 'project.json', dict(width=width, height=height, dpi=600, projectId='synthetic',
                                     title='Synthetic', drawingDigest=DRAWING_DIGEST, sourceWarnings=['x'],
                                     unmatched=[], assets=project.fingerprint(root)))
    labels, rows = trim((mask > 0).astype(np.uint16), [dict(index=1, role='ground', status=status,
                         material=material, reason=reason, name=material)])
    return project.make_revision(root, labels, rows, 1, 3, dict(action='build'))


def request(folder, obj, material, **extra):
    rev = read(folder / 'studio.json')
    decision = dict(id=obj['id'], geometryHash=obj['geometryHash'], material=material,
                    reason='Check synthetic object', **extra)
    return dict(schema=rev['schema'], projectId=rev['projectId'], revision=rev['revision'], decisions=[decision])


def review(folder, last_x, **extra):
    rev = read(folder / 'studio.json')
    record = dict(projectId=rev['projectId'], revision=rev['revision'], drawingDigest=DRAWING_DIGEST,
                  reviewer='Reviewer', visualReview='Canvas and detail reviewed', acknowledgedWarnings=['x'],
                  checks=[dict(name='Route', points=[[3, 3], [last_x, 3]], materials=['hard'])])
    record.update(extra)
    return record


def first(folder):
    return read(folder / 'studio.json')['objects'][0]


class ReviewProperties(unittest.TestCase):
    @given(st.integers(16, 38), NON_HARD, NON_HARD, st.integers(4, 9))
    @settings(max_examples=22, deadline=None)
    def test_human_split_conserves_pixels_and_protects_both_children(self, width, chosen, incoming, edge):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = seed(root, width)
            old_labels = load(old / 'owners.png')
            split = project.revise(root, request(old, first(old), chosen,
                                   polygon=[[2, 2], [edge, 2], [edge, 7], [2, 7]]))
            labels = load(split / 'owners.png')
            records = read(split / 'studio.json')['objects']
            expected = np.zeros_like(labels, dtype=bool)
            expected[2:8, 2:edge + 1] = True
            np.testing.assert_array_equal(labels > 0, old_labels > 0)
            np.testing.assert_array_equal(labels == 2, expected)
            self.assertEqual({row['material'] for row in records}, {'hard', chosen})
            self.assertEqual([row['status'] for row in records], ['review', 'unknown' if chosen == 'unknown' else 'accepted'])
            seal = hash_file(split / 'seal.json')
            for row in records:
                self.assertTrue(row['edited'])
                for mode in ('proposal', 'study'):
                    with self.assertRaises(ValueError):
                        project.revise(root, request(split, row, incoming), **{mode: True})
            self.assertEqual(project.version(root), split)
            self.assertEqual(hash_file(split / 'seal.json'), seal)
            self.assertFalse(audit.verify(root, split)['releaseReady'])

    @given(st.integers(16, 38), NON_HARD, st.booleans())
    @settings(max_examples=16, deadline=None)
    def test_model_cannot_replace_manual_unknown_or_legacy_split(self, width, proposed, legacy_split):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            if legacy_split:
                v = seed(root, width, status='review', reason=project.SPLIT_REMAINDER)
            else:
                v = seed(root, width, status='review')
                v = project.revise(root, request(v, first(v), 'unknown'))
            with self.assertRaises(ValueError):
                project.revise(root, request(v, first(v), proposed), proposal=True)
            self.assertEqual(project.version(root), v)

    @given(st.integers(16, 38), NON_HARD)
    @settings(max_examples=14, deadline=None)
    def test_real_proposals_remain_possible_until_manual_review(self, width, suggested):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = seed(root, width, status='review')
            incompatible = request(original, first(original), suggested)
            with self.assertRaises(ValueError):
                project.revise(root, incompatible, proposal=True, study=True)
            boundary = request(original, first(original), suggested, polygon=[[1, 1], [3, 1], [3, 3]])
            with self.assertRaises(ValueError):
                project.revise(root, boundary, proposal=True)
            incompatible['revision'] = True
            with self.assertRaises(ValueError):
                project.revise(root, incompatible, proposal=True)
            proposed = project.revise(root, request(original, first(original), suggested), proposal=True)
            self.assertEqual(first(proposed)['proposal']['material'], suggested)
            self.assertEqual(first(proposed)['status'], 'unknown' if suggested == 'unknown' else 'review')
            edited = project.revise(root, request(proposed, first(proposed), 'hard'))
            self.assertNotIn('proposal', first(edited))
            self.assertEqual(first(proposed)['proposal']['material'], suggested)
            self.assertTrue(first(edited)['edited'])
            self.assertEqual(first(edited)['status'], 'accepted')

    @given(st.integers(16, 38), st.sampled_from(['warnings', 'revision', 'clip', 'points', 'duplicate', 'materials']))
    @settings(max_examples=28, deadline=None)
    def test_malformed_signoff_never_publishes_child_revision(self, width, defect):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            v = seed(root, width)
            record = review(v, width - 3)
            rule = record['checks'][0]
            if defect == 'warnings':
                record['acknowledgedWarnings'] = 'x'
            elif defect == 'revision':
                record['revision'] = True
            elif defect == 'clip':
                rule['clip'] = []
            elif defect == 'points':
                rule['points'][0][0] = 3.0
            elif defect == 'duplicate':
                rule['points'][1] = rule['points'][0]
            else:
                rule['materials'] = ['unknown']
            with self.assertRaises(ValueError):
                project.signoff(root, record)
            self.assertEqual(project.version(root), v)
            self.assertFalse(list(root.glob('.draft-*')))

    @given(st.integers(16, 38), st.booleans(), st.booleans())
    @settings(max_examples=20, deadline=None)
    def test_release_requires_signed_current_revision_and_passing_checks(self, width, pending, off_site):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            initial = seed(root, width, status='review' if pending else 'accepted')
            record = review(initial, width - 1 if off_site else width - 3)
            signed = project.signoff(root, record)
            signed_result = audit.verify(root, signed)
            self.assertEqual(signed_result['releaseReady'], not (pending or off_site))
            self.assertEqual(signed_result['failedChecks'], ['Route'] if off_site else [])
            with self.assertRaises(ValueError):
                project.signoff(root, record)
            checkpoint = project.restore(root, 1)
            np.testing.assert_array_equal(load(initial / 'owners.png'), load(checkpoint / 'owners.png'))
            self.assertFalse(audit.verify(root, checkpoint)['releaseReady'])
            self.assertEqual(audit.verify(root, signed), signed_result)

    @given(st.integers(16, 38), st.booleans())
    @settings(max_examples=14, deadline=None)
    def test_legacy_seal_remains_readable_under_reverification(self, width, malformed):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            initial = seed(root, width)
            record = review(initial, width - 3)
            signed = project.signoff(root, record)
            record['checks'][0]['clip'] = []
            if malformed:
                record['acknowledgedWarnings'] = 'x'
            # Reproduce the historical serialized shape and seal of a passed audit.
            write(signed / 'decisions.json', dict(action='source-review', record=record))
            seal = read(signed / 'seal.json')
            seal['files']['decisions.json'] = hash_file(signed / 'decisions.json')
            write(signed / 'seal.json', seal)
            before = hash_file(signed / 'seal.json')
            self.assertTrue(read(signed / 'audit.json')['releaseReady'])
            self.assertEqual(audit.verify(root, signed)['releaseReady'], not malformed)
            self.assertEqual(hash_file(signed / 'seal.json'), before)

    @given(st.integers(9, 48), st.integers(6, 17), st.booleans())
    def test_route_must_survive_inside_its_clip(self, width, height, gap):
        image = np.full((height, width), CODES['hard'], np.uint8)
        x = width // 2
        image[1:-1, x] = CODES['lawn']
        if gap:
            image[height // 2, x] = CODES['hard']
        points = [[2, 2], [width - 2, height - 2]]
        self.assertTrue(audit.route_matches(image, points, ['hard']))
        self.assertEqual(audit.route_matches(image, points, ['hard'], [1, 1, width, height - 1]), gap)


class FrameProperties(unittest.TestCase):
    @given(st.integers(16, 30), st.sampled_from(['frame_layer', 'frame_entity']))
    @settings(max_examples=10, deadline=None)
    def test_drawing_frame_claim_requires_frame_source_metadata(self, width, missing):
        height = 18
        coordinates = [[1, 1], [width - 2, 1], [width - 2, height - 2], [1, height - 2]]
        transform = CanvasTransform(Vec3(0, height), Vec3(1, 0), Vec3(0, -1), 1,
                                    width, height, 'frame', 'F1').metadata()
        drawing = dict(width=width, height=height, dpi=600, transform=transform,
                       source=dict(sha256=DRAWING_DIGEST, name='synthetic.dxf'),
                       layers=[dict(name='0-红线', enabled=True)],
                       entities=[dict(id='site', kind='line', layer='0-红线', closed=True, points=coordinates)])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'drawing.json'
            write(source, drawing)
            complete = project.build(source, root / 'complete')
            del transform[missing]
            write(source, drawing)
            incomplete = project.build(source, root / 'incomplete')
            self.assertEqual(read(complete.parent / 'project.json')['sourceWarnings'], [])
            head = read(incomplete.parent / 'project.json')
            self.assertTrue(head['registration'])
            self.assertIn('缺少已核实图框注册', head['sourceWarnings'])

    @given(st.integers(-3600, 3600), st.integers(-2_000_000, 2_000_000), st.integers(1, 300),
           st.integers(-250, 250), st.integers(-250, 250))
    def test_registered_pixels_match_native_cad_projection(self, tenths, origin, percent, x, y):
        angle = math.radians(tenths / 10)
        c, s = math.cos(angle), math.sin(angle)
        transform = CanvasTransform(Vec3(origin, -origin), Vec3(c, s), Vec3(s, -c), percent / 100,
                                    3600, 1900, 'frame', 'F1')
        data = dict(width=3600, height=1900, transform=transform.metadata())
        reg = project.registration(data)
        world = (origin + x, -origin + y)
        offset = np.asarray(world) - reg['origin']
        pixel = np.asarray(reg['forward']) @ offset
        np.testing.assert_allclose(pixel, transform.project(world), atol=0.000051, rtol=0)
        np.testing.assert_allclose(np.asarray(reg['inverse']) @ pixel + reg['origin'], world, atol=1e-8, rtol=0)

    @given(st.integers(1, 100), st.sampled_from(['skew', 'mirror', 'negative', 'degenerate', 'nonfinite']))
    def test_algebraic_invertibility_does_not_validate_frame(self, amount, defect):
        frame = dict(origin_wcs=[11, 33], right_wcs=[1, 0], down_wcs=[0, -1], pixels_per_unit=1)
        if defect == 'skew':
            frame['down_wcs'][0] = amount / 100
        elif defect == 'mirror':
            frame['down_wcs'][1] = 1
        elif defect == 'negative':
            frame['pixels_per_unit'] = -amount
        elif defect == 'degenerate':
            frame['right_wcs'] = [0, 0]
        else:
            frame['origin_wcs'][1] = float('inf')
        with self.assertRaises(ValueError):
            project.registration(dict(width=3600, height=1900, transform=frame))


if __name__ == '__main__':
    unittest.main()
