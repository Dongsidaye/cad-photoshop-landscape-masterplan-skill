"""Cross-check the paving CLI with a full-canvas reference on generated grids."""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from hypothesis import example, given, settings, strategies as st
from PIL import Image, ImageDraw
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import split_hard_materials_visual as split


class TestPaving(unittest.TestCase):
    @settings(max_examples=32, deadline=None)
    @given(cols=st.integers(3, 8), rows=st.integers(1, 4), radius=st.integers(0, 2),
           offset=st.integers(1, 7), seed=st.integers(0, 2**32-1), repeat=st.booleans())
    def test_scoring_and_preview(self, cols, rows, radius, offset, seed, repeat):
        with TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            d = Path(temp)
            rng = np.random.default_rng(seed)
            h, w = rows*20+1, cols*20+1
            a = np.full((h, w), 255, np.uint8)
            a[::20] = a[:, ::20] = 0
            # Non-rectangular regions, texture on both sides of the strict threshold.
            a[1:10, 6] = 0
            a = np.pad(a, 6, constant_values=255)
            a[0, 0] = a[-1, -1] = 0
            h,w = a.shape
            tex = rng.choice([20, 130, 237, 238, 240, 255], size=a.shape).astype('uint8')
            for name, arr in [('select_all', a), ('texture_hard', tex)]:
                Image.fromarray(np.pad(arr, offset, constant_values=255)).save(d/f'{name}.png')
            roles = {k:dict(png=str(d/f'{k}.png')) for k in ('select_all', 'texture_hard')}
            Image.new('RGB', (w,h), '#ffeecc').save(d/'base.png')
            regs = [dict(id=str(i), seed_600dpi=[4*(i%cols*20+offset+16)+2, 4*(i//cols*20+offset+16)+2])
                    for i in range(rows*cols)]
            if repeat:
                regs.append(dict(regs[0], id='dup'))
            job = dict(classes=dict(hard=dict(regions=regs)), scale=4, preview=str(d/'base.png'))
            config = dict(classification=dict(line_threshold=245, boundary_close_radius=radius))
            args = ['split', '--preview', str(d/'out.png'), '--output', str(d/'out.json')]
            for key, val in [('config',config), ('classification',job), ('raster-manifest',dict(roles=roles))]:
                path = d/(key+'.json')
                path.write_text(json.dumps(val))
                args.extend(['--'+key, str(path)])
            with patch.object(sys, 'argv', args):
                split.main()
                data = json.loads((d/'out.json').read_bytes())
                boundary = a < 245
                if radius:
                    box = np.ones((3,3), bool)
                    boundary = ndimage.binary_dilation(ndimage.binary_closing(boundary, box, iterations=radius), box)
                labels, _ = ndimage.label(~boundary)
                groups = {'hard_light':(212,213,208), 'hard_medium':(167,169,162), 'hard_dark':(115,118,111)}
                canvas = np.full((h,w,3), [255,238,204], 'uint8')
                found = {}
                for material, color in groups.items():
                    group = data['classes'][material]
                    self.assertEqual(group['points'], [r['seed_600dpi'] for r in group['regions']])
                    for obj in group['regions']:
                        x, y = [v//4-offset for v in obj['seed_600dpi']]
                        mask = labels == labels[y,x]
                        values = tex[mask]
                        coverage = float(np.mean(values < 238))
                        score = float(np.mean(255-values)) + 80*coverage
                        self.assertEqual(obj['visual_texture_score'], round(score,5))
                        self.assertEqual(obj['visual_texture_coverage'], round(coverage,6))
                        self.assertEqual(obj['class'], material)
                        found[obj['id']] = groups[material]
                        canvas[mask] = color
                self.assertCountEqual(found, [r['id'] for r in regs])
                expected = Image.fromarray(canvas)
                draw = ImageDraw.Draw(expected)
                for r in regs:
                    x,y = [v//4-offset for v in r['seed_600dpi']]
                    draw.ellipse((x-2,y-2,x+2,y+2), fill=(20,20,20))
                with Image.open(d/'out.png') as actual:
                    np.testing.assert_array_equal(actual, expected)
                for bad in ([-50, 0], [offset*4+2, offset*4+2] if not radius else [4*(offset+26)+2, 4*(offset+16)+2]):
                    regs[0]['seed_600dpi'] = bad
                    (d/'classification.json').write_text(json.dumps(job))
                    with self.assertRaisesRegex(RuntimeError, 'seed'):
                        split.main()

    @given(st.integers(0,2**32-1), st.integers(0,5), st.integers(1,120), st.integers(1,120))
    def test_fast_partition_matches_scipy(self, seed, radius, h, w):
        a = np.random.default_rng(seed).choice([0,245,255,255,255,255],size=(h,w)).astype('uint8')
        a[0,0] = 0
        cfg = dict(classification=dict(line_threshold=245,boundary_close_radius=radius))
        expected, box = split.labels_for_closure(a,cfg,ndimage,np)
        actual, bounds = split.labels_for_closure(a,cfg,None,np)
        self.assertEqual(box,bounds)
        # Component numbering may differ. Check equality of the whole partition.
        np.testing.assert_array_equal(actual == 0, expected == 0)
        pairs = np.unique(expected.astype(np.int64)*(actual.max()+1) + actual)
        self.assertEqual(pairs.size, np.unique(expected).size)
        self.assertEqual(pairs.size, np.unique(actual).size)

    @given(st.lists(st.integers(0, 100), min_size=1, max_size=40))
    @example([0]*20+[1,2])
    def test_three_shades_need_three_scores(self, scores):
        if len(set(scores)) < 3:
            with self.assertRaises(RuntimeError):
                split.kmeans_1d(np.array(scores), np)
        else:
            labels, centers, ranks = split.kmeans_1d(np.array(scores), np)
            self.assertEqual(set(ranks[labels]), {0,1,2})
            result = sorted(zip(scores, ranks[labels]))
            self.assertEqual([rank for _, rank in result], sorted(ranks[labels]))


if __name__ == '__main__':
    unittest.main()
