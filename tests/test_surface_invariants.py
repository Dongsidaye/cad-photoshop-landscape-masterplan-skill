"""Generated geometry, replay, appearance and holdout failures. Uses no private files."""
from collections import deque
from itertools import product
from pathlib import Path
import sys
import unittest

import numpy as np
from hypothesis import given, settings, strategies as st

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"workflow_v3"))
from studio.surfaces import (partition, fingerprint, restore_strokes, bind_review,
                             check_conflict, review_summary)
from studio.ground import paint, layer_mask, classify, source_key, PENDING
from studio.descriptors import describe
from studio.learning import decide, split_blocks, review_order, from_samples, cross_predict
from studio.scene import solve
from studio.source import separate
from studio.audit import route_matches
from studio.common import CODES
from continuity import inherit, ignore_layer
from studio.geometry import neighbors, trim
from studio.project import registration


def independent_fill(seeds,domain,hops):
    """Independent oracle. BFS from each eligible seed; do not borrow the production wavefront."""
    h,w=seeds.shape
    distance=np.full(seeds.shape,hops+1)
    values=[[set() for x in range(w)] for y in range(h)]
    for sy,sx in zip(*np.nonzero((seeds!=0)&domain)):
        seen={(sy,sx)}
        q=deque([(sy,sx,0)])
        while q:
            y,x,d=q.popleft()
            if d<distance[y,x]:
                values[y][x].clear()
                distance[y,x]=d
            if d==distance[y,x]:
                values[y][x].add(int(seeds[sy,sx]))
            if d==hops:
                continue
            for v,u in ((y-1,x),(y+1,x),(y,x-1),(y,x+1)):
                if 0<=u<w and 0<=v<h and domain[v,u] and (v,u) not in seen:
                    seen.add((v,u))
                    q.append((v,u,d+1))
    return (np.array([[min(a,default=0) for a in row] for row in values]),
            np.array([[len(a)>1 for a in row] for row in values]))


def ring(left,top,right,bottom):
    return dict(id=str((left,top)),points=[[left,top],[right,top],[right,bottom],[left,bottom]],closed=True)


class SurfaceInvariants(unittest.TestCase):
    @settings(max_examples=95,deadline=None)
    @given(st.integers(1,10),st.integers(1,13),st.integers(0,12),st.integers(1,8),st.integers(0,65535))
    def test_domain_geodesic_fill_matches_independent_bfs(self,h,w,hops,tile,seed):
        rng=np.random.default_rng(seed)
        scope=rng.random((h,w))>.24
        seeds=rng.choice([0,0,0,1,2,65535],size=(h,w)).astype(np.uint16)
        before=seeds.copy()
        oracle=independent_fill(seeds,scope,hops)
        for actual,expected in zip(restore_strokes(seeds,scope,hops,tile_rows=tile),oracle):
            np.testing.assert_array_equal(actual,expected)
        np.testing.assert_array_equal(seeds,before)

    def test_exhaustive_two_by_three_with_obstacles_and_ties(self):
        # outside, open/blank, source one, source two. Every cell independently.
        for case in product(range(4),repeat=6):
            grid=np.array(case,dtype=np.uint8).reshape(2,3)
            scope=grid!=0
            seeds=np.maximum(grid.astype(int)-1,0).astype(np.uint8)
            actual=restore_strokes(seeds,scope,6,tile_rows=1)
            expected=independent_fill(seeds,scope,6)
            if not all(np.array_equal(a,b) for a,b in zip(actual,expected)):
                self.fail(str(case))

    @given(st.integers(2,31),st.integers(1,37))
    def test_no_seed_can_jump_a_one_pixel_gap(self,h,hops):
        a=np.zeros((h,3),np.uint16);a[0,0]=121
        scope=np.ones_like(a,bool);scope[:,1]=False
        out,ties=restore_strokes(a,scope,hops)
        self.assertFalse(out[:,1:].any() or ties.any())
        self.assertEqual(out[0,0],121)

    @given(st.integers(3,25),st.integers(0,65535),st.integers(0,3))
    def test_presentation_and_order_cannot_change_structural_ownership(self,h,seed,radius):
        rng=np.random.default_rng(seed)
        a=rng.integers(0,6,(h,27),np.uint8)
        b=rng.integers(0,255,(h,27),np.uint8)
        bands={k:b for k in ('terrain','fire','layout','veil','void','floor','texture','pavement')}
        base=partition({'kerb':a},a.shape,threshold=5,radius=radius)
        new=partition({**bands,'kerb':a},a.shape,threshold=5,radius=radius)
        np.testing.assert_array_equal(base[1],new[1])
        self.assertEqual(base[0],new[0])
        with self.assertRaises(ValueError):
            partition(bands,a.shape)

    @given(st.integers(3,30),st.integers(0,65535),st.integers(0,2))
    def test_a_new_barrier_may_split_never_merge(self,h,seed,r):
        rng=np.random.default_rng(seed)
        a=(rng.random((h,30))<.15).astype(np.uint8)
        b=(rng.random((h,30))<.08).astype(np.uint8)
        before=partition({'kerb':a},a.shape,radius=r)[1]
        after=partition({'kerb':a,'water':b},a.shape,radius=r)[1]
        self.assertFalse(np.any((after>0)&(before==0)))
        pairs=np.unique(np.column_stack((after[after!=0],before[after!=0])),axis=0)
        self.assertEqual(len(pairs),len(np.unique(after[after!=0])))

    @settings(deadline=None)
    @given(st.integers(0,100),st.integers(0,100),st.booleans())
    def test_large_green_face_does_not_swallow_building_pool_or_shrubs(self,dx,dy,flip):
        def box(x,y,u,v):
            b=ring(x+dx,y+dy,u+dx,v+dy)
            if flip:b['points'].reverse()
            return b
        roles=dict(site=[box(2,2,197,137)],lawn=[box(38,30,160,100)],
                   building=[box(50,42,80,82)],water=[box(85,42,110,82)],
                   shrub=[box(112,45,130,80)],text=[])
        owners,objects,_=solve(dict(width=201+dx,height=140+dy,roles=roles))
        def at(x):
            return objects[owners[60+dy,x+dx]-1]['material']
        self.assertEqual([at(x) for x in (60,94,119,144)],['building','water','shrub','lawn'])
        self.assertFalse(owners[0].any())
        self.assertTrue((owners[3+dy:136+dy,3+dx:196+dx]>0).all())

    @settings(deadline=None)
    @given(st.integers(10,88),st.integers(10,88),st.integers(1,30))
    def test_a_kerb_alone_does_not_certify_or_imply_a_hard_island(self,w,h,dx):
        data=dict(width=w+82+dx,height=h+82,roles=dict(
            site=[ring(1,1,w+80+dx,h+80)],kerb=[ring(dx+32,32,dx+w+32,h+32)],text=[]))
        lab,objects,_=solve(data)
        item=objects[lab[32+h//2,32+dx+w//2]-1]
        self.assertEqual((item['material'],item['status'],item['conflict']),('unknown','unknown','kerb_only'))

    @given(st.integers(1,150),st.integers(1,40))
    def test_mixed_shore_requires_local_resolution(self,n,k):
        self.assertEqual(check_conflict({'kerb':44*n,'water':20*n},100*n,[],n),'water_path')
        self.assertIsNone(check_conflict({'kerb':44*k,'water':0},100*k,[],k))
        self.assertEqual(check_conflict({'kerb':78*n},100*n,[],n),'kerb_only')
        self.assertIsNone(check_conflict({'kerb':78*n,'shrub':12*n},100*n,[],n))

    @given(st.integers(1,99),st.sampled_from(['wall','building','well','skylight','water','shrub']))
    def test_void_policy_does_not_rewrite_functional_objects(self,n,material):
        v=dict(id='x',index=1,material=material,status='review',name='外廊',role='opening',neighbors={'o':n})
        self.assertEqual(inherit([v,dict(id='o',material='lawn')]),{})
        self.assertTrue(ignore_layer(str(n)+'-中空投影线'))
        self.assertFalse(ignore_layer(str(n)+'-采光井'))

    @given(st.integers(0,23),st.integers(0,18),st.integers(1,250))
    def test_replay_is_idempotent_and_rejects_revision_drift_or_conflicting_votes(self,x,y,k):
        ids=np.ones((20,25),np.uint16);ids[-1,-1]=2
        before=np.array([0,1,2],np.uint8)
        source='a'*64
        review={'source':source,'owners':fingerprint(ids),'samples':[[x,y,k],[0,0,k]]}
        run=lambda a,t:bind_review(ids,source,[0,1,2,k],a,t)
        out,seen=run(before,review)
        self.assertEqual(out.tolist(),[0,k,2])
        self.assertEqual(seen.tolist(),[False,True,False])
        self.assertTrue(np.array_equal(out,run(out,review)[0]))
        for bad in (dict(review,source='b'*64), dict(review,owners=fingerprint(ids.T)),
                    dict(review,samples=[[x,y,k],[0,0,0]]),dict(review,samples=[[-1,y,k]])):
            with self.assertRaises(ValueError):
                run(before,bad)
        self.assertEqual(before.tolist(),[0,1,2])

    @given(st.integers(2,24),st.integers(1,254))
    def test_unreachable_strokes_distinguish_paper_from_missing(self,h,k):
        owners=np.array([[1,0,0,0,0,2]]*h,np.uint16)
        m=np.array([255,0,k],np.uint8)
        grid=np.ones_like(owners,bool)
        filled,ties,missing=paint(owners,m,grid,1)
        self.assertEqual(filled[0].tolist(),[0,0,255,255,k,k])
        self.assertEqual(int(missing.sum()),2*h)
        self.assertFalse(ties.any())
        self.assertEqual(int(layer_mask(filled,k).sum()),h*2*255)

    @given(st.integers(1,127),st.integers(128,254))
    def test_arrows_are_not_holes_in_their_base_material(self,base,symbol):
        ids=np.array([[0,symbol,base,PENDING]],np.uint8)
        saved=ids.copy()
        self.assertEqual(layer_mask(ids,base,cover=(symbol,)).tolist(),[[0,255,255,0]])
        self.assertEqual(layer_mask(ids,symbol).tolist(),[[0,255,0,0]])
        np.testing.assert_array_equal(ids,saved)

    @given(st.lists(st.integers(0,10**8),min_size=1,max_size=20),st.booleans(),st.booleans(),st.booleans(),st.integers(0,3))
    def test_no_unreviewed_or_incomplete_output_is_approved(self,areas,geo,style,confirmed,failed):
        counts=np.array(areas,np.int64)
        approved=(counts%2)==0
        q=review_summary(counts,approved,geometry_verified=geo,style_verified=style,reviewed=confirmed,failed=failed)
        self.assertEqual(q['approved']+q['pending'],sum(areas))
        self.assertEqual(q['releaseReady'],bool(sum(areas) and geo and style and confirmed and not failed and all(approved)))

    @given(st.integers(0,32767),st.integers(1,255))
    def test_cad_role_digest_and_coordinates_separate_appearance_from_provenance(self,n,level):
        role=np.zeros((11,17),np.uint8);role[n%11,n%17]=level
        a={'wall':role,'kerb':role.T.copy().T}
        self.assertEqual(source_key(a,{}),source_key(dict(reversed(a.items())),{}))
        self.assertNotEqual(source_key(a,{}),source_key(a,{'unit':2}))
        self.assertNotEqual(source_key(a,{}),source_key({'wall':role,'kerb':np.zeros_like(role)},{}))

    @given(st.integers(0,2**18),st.integers(2,15))
    def test_perimeter_and_inner_samples_are_stable_with_cosmetic_lines(self,n,w):
        rng=np.random.default_rng(n)
        a=np.zeros((27,37),np.uint8);a[:,w]=255;a[12,:]=255
        _,reg,stats,c=partition({'kerb':a},a.shape)
        x,keys,xy,_=describe(reg,stats,c,{'kerb':a})
        y,other,_,_=describe(reg,stats,c,{'kerb':a,'fire':rng.integers(0,256,a.shape,np.uint8)})
        self.assertEqual(keys,other)
        np.testing.assert_array_equal(x,y)
        np.testing.assert_array_equal(reg[xy[1:,1],xy[1:,0]],np.arange(1,len(stats)))
        self.assertNotIn("x",keys)
        self.assertNotIn("y",keys)

    @given(st.integers(0,999),st.integers(1,99))
    def test_empty_or_single_label_bank_cannot_force_unseen_surfaces(self,n,k):
        owners=np.array([[1,0,2,3]],np.uint8)
        stats=np.zeros((4,5),np.int32);stats[:,4]=1
        src='b'*64
        ev=dict(source=src,owners=fingerprint(owners),samples=[[0,0,k]] if n%2 else [])
        values,marked,_,order,report=classify(owners,src,[0,k],stats,np.zeros((4,4)),ev)
        self.assertTrue(np.all(values[~marked]==PENDING))
        self.assertEqual(set(order),set(np.flatnonzero(~marked))-{0})
        self.assertFalse(report['releaseReady'])

    @settings(deadline=None,max_examples=6)
    @given(st.integers(0,65535))
    def test_no_influence_from_hidden_truth(self,seed):
        rng=np.random.default_rng(seed)
        x=rng.random((20,6))
        a=np.arange(1,21)
        known=np.arange(20)<8
        y=(a%3).astype(np.uint8)
        other=y.copy();other[~known]=255
        r=from_samples(x,a,y,known,trees=4)
        s=from_samples(x,a,other,known,trees=4)
        for p,q in zip(r,s):
            np.testing.assert_array_equal(p,q)
        # Delete a whole material from one training fold. The held class cannot be proposed.
        groups=np.repeat([0,1,2,3],5)
        classes,prob,_=cross_predict(x,groups,groups,trees=4)
        self.assertTrue((prob[np.arange(len(groups)),groups]==0).all())

    @given(st.integers(0,100),st.integers(0,100))
    def test_ties_are_representation_independent_and_pending(self,x,y):
        labels=np.array([3,7,9],np.uint8)
        votes=np.array([[.5,.5,0],[.3,.3,.4]])
        ix=np.roll(np.arange(3),x-y)
        result,margin=decide(labels[ix],votes[:,ix])
        self.assertEqual(result.tolist(),[3,9])
        self.assertEqual(margin[0],0)
        self.assertGreater(margin[1],0)
        groups=split_blocks(np.array([[x,y],[x,y],[200,250]]),10,10)
        self.assertEqual(groups[0],groups[1])

    @given(st.integers(50,6000),st.integers(-1000000,1000000),st.integers(1,500))
    def test_cad_transform_round_trip(self,w,x,scale):
        d=dict(width=w,height=w//2,transform=dict(origin_wcs=[x,-x],right_wcs=[0,1],
                down_wcs=[1,0],pixels_per_unit=scale/100))
        r=registration(d)
        self.assertLessEqual(r['maxRoundtripPx'],.001)
        np.testing.assert_allclose(np.array(r["forward"])@np.array(r["inverse"]),np.eye(2),atol=1e-10)


if __name__=="__main__":
    unittest.main()
