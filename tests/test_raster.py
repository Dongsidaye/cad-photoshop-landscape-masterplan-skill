"""Independent pixel and graph oracles for the V3 raster hot paths."""
import sys
import unittest
from pathlib import Path

import numpy as np
from hypothesis import given, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'workflow_v3'))
from checks import check_map
from studio.common import CODES, rgb
from studio.paint import compose, shadow
from studio.selection import wand


def flood(mask, start):
    h,w = mask.shape
    stack = [start]
    seen = set()
    while stack:
        x,y = stack.pop()
        if 0 <= x < w and 0 <= y < h and mask[y,x] and (x,y) not in seen:
            seen.add((x,y))
            stack.extend([(x-1,y),(x+1,y),(x,y-1),(x,y+1)])
    return seen


class Raster(unittest.TestCase):
    @given(st.integers(1,65), st.integers(1,65), st.integers(1,120), st.integers(0,2**32-1))
    def test_shadow_is_clipped_union_without_wrap(self, h,w,steps,seed):
        a = np.random.default_rng(seed).integers(0,256,(h,w),np.uint8)
        expected = a.copy()
        for n in range(1,min(h,w,steps+1)):
            for y in (n-1,n):
                dst = expected[:h-y,:w-n]
                np.maximum(dst, a[y:,n:], out=dst)
        np.testing.assert_array_equal(shadow(a,steps),expected)
        for bad in (-1,0,121,True,1.5):
            self.assertRaises(ValueError,shadow,a,bad)

    @given(st.integers(0,2**32-1), st.sampled_from(['solid','empty','binary','sparse','soft']),
           st.one_of(st.just(100),st.integers(0,100)), st.binary(min_size=3,max_size=3))
    def test_exact_alpha_rounding(self, seed,kind,opacity,color):
        rng = np.random.default_rng(seed)
        shape = (266,47)
        a = rng.integers(0,256,shape,np.uint8)
        if kind=='solid': a.fill(255)
        if kind=='empty': a.fill(0)
        if kind=='binary': a[a>0]=255
        if kind=='sparse': a[a>16]=0
        image = rng.integers(0,256,(*shape,3),np.uint8)
        hexcolor = '#'+color.hex()
        t = a[...,None].astype(np.float32)*(opacity/25500)
        expected = (image*(1-t)+np.array(rgb(hexcolor),np.float32)*t+.5).astype('uint8')
        compose(image,a,hexcolor,opacity)
        np.testing.assert_array_equal(image,expected)

    @given(st.integers(0,2**32-1), st.integers(0,100), st.integers(2,10))
    def test_wand_follows_fixed_seed_range_and_respects_barrier(self, seed,tolerance,b):
        rng = np.random.default_rng(seed)
        a = rng.integers(0,256,(12,12), np.uint8)
        own = a>15
        own[2,1] = True
        allowed = own & (abs(a.astype(int)-int(a[2,1]))<=tolerance)
        allowed[:,b] = False
        barriers = [[(b,0),(b,11)]]
        result = wand(a,own,[(1,2)],tolerance=tolerance,barriers=barriers)
        self.assertEqual(set(zip(*np.where(result)[::-1])),flood(allowed,(1,2)))
        self.assertRaises(ValueError,wand,a,own,[(1,2)],negative=[(1,2)])

    @given(st.integers(0,2**32-1), st.integers(1,7), st.integers(1,7))
    def test_local_connectivity(self,seed,x,y):
        a = np.random.default_rng(seed).choice([CODES['hard'],CODES['shrub'],CODES['lawn']],(9,9)).astype('uint8')
        points = [(1,1),(x,y)]
        scope = [1,1,8,8]
        rule = dict(name='walk',clip=scope,points=points)
        rules = dict(width=9,height=9,checks=[dict(name='probe',points=[(x,y)],materials=['lawn'])],routes=[rule])
        result = check_map(a,rules)
        self.assertEqual(not result['failedPoints'],a[y,x]==CODES['lawn'])
        for materials in (['hard'],['lawn','shrub']):
            allowed = np.isin(a,[CODES[k] for k in materials])
            ok = (x-1,y-1) in flood(allowed[1:8,1:8],(0,0))
            if len(materials)==1:
                self.assertEqual(not result['brokenRoutes'],ok)
            from studio.audit import route_matches
            self.assertEqual(route_matches(a,points,materials,scope),ok)
            self.assertEqual(route_matches(a,[(x,y)],materials),allowed[y,x])
            self.assertFalse(route_matches(a,[(0,0)],materials,scope))

    def test_all_three_by_three_masks(self):
        from studio.audit import route_matches
        for bits in range(512):
            mask = np.array([(bits>>i)&1 for i in range(9)],'uint8').reshape(3,3)
            codes = mask*CODES['hard']
            self.assertEqual(route_matches(codes,[(0,0),(2,2)],['hard']),(2,2) in flood(mask,(0,0)))


if __name__=='__main__':
    unittest.main()
