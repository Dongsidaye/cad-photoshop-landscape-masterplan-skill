"""After-the-fact evaluation may never turn labels into training samples."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'workflow_v3'))
from evaluate_revision import breakdown, evaluate, face_counts, template
from registered import run, verify_revision
from studio.common import hash_file, write
from studio.surfaces import assess_area


class Evaluation(TestCase):
    @given(st.integers(1, 6), st.integers(1, 12), st.integers(0, 2**32-1))
    @settings(deadline=None)
    def test_bounded_batches_match_counts_even_when_a_face_spans_every_strip(self, batch, height, seed):
        rng = np.random.default_rng(seed)
        values = np.array([255, 1, 0, 254, 255], np.uint8)
        ids = rng.integers(0, len(values), size=(height, 80), dtype=np.int32)
        ids[:, 0] = 1
        truth = rng.integers(0, 256, size=ids.shape, dtype=np.uint8)
        seen = np.bincount(truth.ravel(), minlength=256) > 0
        rows = [slice(y, y+2) for y in range(0, height, 2)]
        total, best, correct = face_counts(truth, ids, values, seen, rows, budget=4*len(values)*batch)
        for k in range(1, len(values)):
            real = truth[(ids == k) & (truth != 255)]
            self.assertEqual(total[k], len(real))
            self.assertEqual(best[k], np.bincount(real, minlength=256).max())
            self.assertEqual(correct[k], (real == (0 if values[k] == 255 else values[k])).sum())

    @given(st.sampled_from(['site.png', 'display.png', 'faces.npz', 'owners.npy', 'materials.png', 'seal.json']))
    @settings(deadline=None)
    def test_receipt_does_not_outlive_any_changed_decision_input(self, filename):
        with TemporaryDirectory() as tmp:
            root, out = Path(tmp), Path(tmp)/'draft'
            pixels = np.full((7, 13), 255, np.uint8)
            np.save(root/'site.npy', pixels)
            np.save(root/'line.npy', pixels * 0)
            write(root/'case.json', dict(schema=1, dpi=300, siteMask='site.npy',
                  bands={'kerb':'line.npy'}, legend={'0':'blank', '1':'green'}, details=False))
            run(root/'case.json', out)
            write(root/'eval.json', template(out))
            (root/'truth.png').write_bytes((out/'materials.png').read_bytes())
            copied = evaluate(out, root/'eval.json')
            self.assertTrue(copied['identicalToOutput'])
            self.assertFalse(copied['independenceVerified'])

            def replace(*args, **kwargs):
                summary = verify_revision(*args, **kwargs)
                (out/filename).write_bytes(b'unrelated')
                return summary
            with patch('evaluate_revision.verify_revision', side_effect=replace):
                with self.assertRaises(ValueError):
                    evaluate(out, root/'eval.json')

    @given(st.integers(0, 2**32 - 1), st.integers(1, 10), st.integers(1, 8))
    @settings(deadline=None)
    def test_errors_partition_once_even_for_unknown_paper_or_a_face_spanning_site(self, seed, h, chunk):
        rng = np.random.default_rng(seed)
        shape = (h, 8)
        codes = np.array([0, 8, 41, 255], np.uint8)
        owners = rng.integers(0, 5, shape, dtype=np.int32)
        known = rng.integers(0, 2, 5).astype(bool)
        known[0] = False
        truth = rng.choice(codes, shape)
        values = rng.choice(codes, 5)
        site = rng.random(shape) > .5
        display = (owners > 0) | (rng.random(shape) > .5)
        material = np.where(owners, values[owners], rng.choice(codes, shape))
        material[~display] = 0
        data = (truth, material, site, display, owners, known, values)
        measured = breakdown(*data, tile_rows=chunk)
        self.assertEqual(measured, breakdown(*data, tile_rows=h))
        expected = assess_area(truth, material, np.ones(shape, bool))
        for name in ('matched', 'wrong', 'missed', 'extra', 'unknownReference', 'fillOnUnknown',
                     'reference', 'matchOnUnion', 'unseen'):
            self.assertEqual(measured['total'][name], expected[name])
        grouped = measured['regions'].values()
        for name in ('reference', 'matched', 'wrong', 'missed', 'extra', 'unknownReference', 'loss', 'pixels'):
            self.assertEqual(sum(r[name] for r in grouped), measured['total'][name])
        for sampled, key in enumerate(('unmarked', 'marked')):
            mine = measured['interiors'][key]
            actual = minimum = 0
            for k in range(1, 5):
                if known[k] != bool(sampled):
                    continue
                ref = truth[(owners == k) & (truth != 255)]
                minimum += min(int((ref != c).sum()) for c in codes[:-1])
                actual += int((ref != (values[k] if values[k] != 255 else 0)).sum())
            self.assertEqual((mine['minimumLoss'], mine['excessLoss']), (minimum, actual - minimum))
        self.assertEqual(sum(measured['decomposition'].values()), measured['total']['loss'])

    @given(st.integers(2, 20), st.booleans())
    def test_one_correct_sample_or_one_perfect_class_score_can_hide_the_dominant_error(self, width, invert):
        ids = np.ones((1, width), np.int32)
        a = np.ones_like(ids, np.uint8)
        ref = np.zeros_like(a)
        ref[0, 0] = 1
        if invert:
            ref = ref[:, ::-1]
        mask = np.ones_like(a, bool)
        result = breakdown(ref, a, mask, mask, ids, np.array([False, True]), np.array([255, 1], np.uint8))
        self.assertEqual(result['total']['matched'], result['total']['reference'])
        self.assertEqual(result['total']['matchOnUnion'], 1/width)
        self.assertEqual(result['interiors']['marked']['minimumLoss'], 1)
        self.assertEqual(result['interiors']['marked']['excessLoss'], width-2)
        self.assertEqual(result['worst'][0]['face'], 1)

    @given(st.sampled_from(('source', 'owners', 'legend', 'label', 'self', 'shape', 'dtype')))
    @settings(deadline=None)
    def test_equal_dimensions_do_not_authorize_foreign_truth_or_self_grading(self, change):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root/'result'
            pixels = np.full((11, 16), 255, np.uint8)
            np.save(root/'site.npy', pixels)
            np.save(root/'cut.npy', pixels * 0)
            write(root/'case.json', dict(schema=1, dpi=300, siteMask='site.npy',
                  bands={'kerb':'cut.npy'}, legend={'0':'blank', '1':'green'}, details=False))
            run(root/'case.json', out)
            first = hash_file(out/'seal.json')
            plan = template(out)
            plan['truth'] = 'ref.npy'
            write(root/'exam.json', plan)
            np.save(root/'ref.npy', pixels)
            good = evaluate(out, root/'exam.json')
            self.assertIsNone(good['total']['matchOnUnion'])
            self.assertFalse(good['independenceVerified'])
            self.assertFalse(good['releaseReady'])
            if change in ('source', 'owners'):
                plan[change] = '0'*64
            elif change == 'legend':
                plan['legend']['1'] = 'water'
            elif change == 'self':
                plan['truth'] = 'result/materials.png'
            else:
                altered = dict(shape=pixels.T, dtype=pixels.astype(np.int32), label=pixels//3)[change]
                np.save(root/'ref.npy', altered)
            write(root/'exam.json', plan)
            with self.assertRaises(ValueError):
                evaluate(out, root/'exam.json')
            self.assertEqual(hash_file(out/'seal.json'), first)
            self.assertFalse(verify_revision(out)['releaseReady'])
