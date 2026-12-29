"""Three synthetic planted strips, partial lines, gates, and protected circulation."""
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory

import numpy as np
from hypothesis import given, settings, strategies as st

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'workflow_v3'))
from planting import split_beds, contours
from studio.common import hash_file, write, save
from studio.geometry import neighbors
from studio.paint import adjacent_phases


def drawing(x,y,w,h,gap):
    # First two U shapes end just short of a common lower edge.
    def edge(key,*points):
        return dict(id=key,points=list(points))
    ks = [edge('lower',(x,y+h),(x+2*w+3,y+h))]
    for key,left in [('a',x),('b',x+w+3)]:
        ks.append(edge('side'+key,(left,y+h),(left,y)))
        ks.append(edge(key,(left,y),(left+w,y),(left+w,y+h-gap)))
    u=x+2*(w+3)
    ks.append(edge('bottom',(u,y+h),(u+w,y+h)))
    return dict(kerb=ks,wall=[edge('stop',(u,y+h),(u,y),(u+w,y))],joint=[],building=[],gateProfile=[])


class Beds(unittest.TestCase):
    @settings(max_examples=20,deadline=None)
    @given(st.integers(12,24),st.integers(12,24),st.integers(1,5))
    def test_beds_are_local_and_all_or_nothing(self,w,h,gap):
        with TemporaryDirectory() as td:
            root=Path(td)
            rev=root/'rev'
            rev.mkdir()
            write(rev/'seal.json',{})
            cfg=dict(registered=hash_file(rev/'seal.json'),probes=dict(height=40,width=100),
                     circle='lower',kerbs=['a','b'],stopWall='stop',stopKerb='bottom',
                     endSpan=[h-1,h+1],ownerIndex=1,ownerId='path')
            x,y=5,4
            starts=[x+i*(w+3) for i in range(3)]
            cfg.update(seeds=[[l+2,y+2] for l in starts],bedPixels=[(w-1)*(h-1)-1]*3)
            anchors=drawing(x,y,w,h,gap/100)
            write(root/'anchors.json',anchors)
            labels=np.ones((40,100),np.uint16)
            protected=np.zeros_like(labels,np.uint8)
            expected=labels.copy()
            for i,l in enumerate(starts,2):
                protected[y+1,l+1]=255
                expected[y+1:y+h,l+1:l+w]=i
            expected[protected>0]=1
            save(root/'门头白底.png',protected)
            rows=[dict(id='path',material='hard',status='review')]

            # Force failure on the final bed. No earlier split may leak into retries.
            counts=cfg['bedPixels'].copy()
            counts[-1]+=1
            with self.assertRaisesRegex(ValueError,'种植带范围'):
                split_beds(rev,labels,rows,root,dict(cfg,bedPixels=counts))
            self.assertTrue(np.all(labels==1))
            self.assertEqual(len(rows),1)
            result=split_beds(rev,labels,rows,root,cfg)
            np.testing.assert_array_equal(labels,expected)
            self.assertEqual([r['material'] for r in rows],['hard']+['shrub']*3)
            self.assertEqual(result['arcGapPx'],[gap/100]*2)
            self.assertRaisesRegex(ValueError,'水景接缝',contours,drawing(x,y,w,h,.1),cfg)

    @given(st.integers(0,2**32-1))
    def test_neighbors_count_shared_edges_once(self,seed):
        labels=np.random.default_rng(seed).integers(0,5,(11,12),np.uint16)
        rows=[dict(id=i) for i in range(1,5)]
        neighbors(labels,rows)
        for i in range(1,5):
            for j in range(1,5):
                if i==j:continue
                count=0
                for a,b in ((labels[1:],labels[:-1]),(labels[:,1:],labels[:,:-1])):
                    count+=int(np.sum(((a==i)&(b==j))|((a==j)&(b==i))))
                self.assertEqual(rows[i-1]['neighbors'].get(j,0),count)

    @given(st.integers(2,15),st.integers(0,1))
    def test_locked_slab_preserves_phase_under_reordering(self,n,phase):
        slabs=[dict(id=str(i),points=[(10*i,0),(10*i+10,0),(10*i+10,8),(10*i,8)]) for i in range(n)]
        correct={str(i):(phase+i)%2 for i in range(n)}
        for values in (slabs,slabs[::-1]):
            self.assertEqual(adjacent_phases(values,{'0':phase}),correct)


if __name__=='__main__':
    unittest.main()
