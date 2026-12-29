from pathlib import Path
import sys
import json
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'workflow_v3'))
import numpy as np
from hypothesis import given, settings, strategies as st
from continuity import inherit, erase_area
from planting import review_for
from studio.common import CODES
from studio.project import selection


class Contracts(unittest.TestCase):
    @given(st.integers(3, 100), st.integers(0, 99))
    def test_shared_length_fragmentation_and_order(self, winning, opposing):
        opposing = min(opposing, winning - 1)
        def make(parts):
            opening = dict(index=1, pixels=100, id='v', role='opening', name='外廊', status='review', material='terrace', neighbors={**{f'a{i}': n for i, n in enumerate(parts)}, 'b': opposing})
            return [opening, *[dict(id=f'a{i}', material='lawn') for i in range(len(parts))], dict(id='b', material='hard')]
        single = make([winning])
        split = make([winning // 2, winning - winning // 2])
        self.assertEqual(inherit(single)[1]['material'], 'lawn')
        self.assertEqual(inherit(list(reversed(split)))[1]['material'], 'lawn')

    @given(st.integers(1, 100), st.sampled_from(['review', 'accepted']), st.booleans())
    def test_ties_and_manual_decisions(self, length, status, edited):
        row = dict(index=1, pixels=10, id='v', role='opening', name='外廊', status=status, edited=edited, material='terrace', neighbors={'a': length, 'b': length})
        others = [dict(id='a', material='lawn'), dict(id='b', material='hard')]
        self.assertEqual(inherit([row, *others]), {})
        row['neighbors']['a'] += 1
        if status != 'review' or edited:
            self.assertEqual(inherit([row, *others]), {})

    @given(st.integers(0, 24), st.integers(0, 24))
    def test_erase_never_touches_wall(self, x, y):
        labels = np.ones((25, 25), dtype=np.uint16)
        codes = np.full((25, 25), CODES['terrace'], dtype=np.uint8)
        codes[y, x] = CODES['wall']
        mask = erase_area(labels, codes, {1: {}})
        self.assertFalse(mask[max(0,y-1):y+2, max(0,x-1):x+2].any())

    @given(st.integers(1, 8), st.integers(1, 8))
    def test_selection_is_subset_of_owner(self, x, y):
        labels = np.ones((10, 10), dtype=np.uint8)
        labels[y, x] = 2
        mask = selection(None, labels, {'index': 1}, {'polygon': [[0,0],[9,0],[9,9],[0,9]]})
        self.assertFalse(mask[y, x])
        self.assertFalse(np.any(mask & (labels != 1)))

    @given(st.text(min_size=1, max_size=20))
    @settings(max_examples=20)
    def test_review_digest_mismatch(self, digest):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'review.json'
            path.write_text(json.dumps({'drawingDigest': digest}), encoding='utf8')
            with patch.dict('os.environ', {'LANDSCAPE_REVIEW': str(path)}):
                self.assertIsNone(review_for({'drawingDigest': digest + '!'}))

if __name__ == '__main__':
    unittest.main()
