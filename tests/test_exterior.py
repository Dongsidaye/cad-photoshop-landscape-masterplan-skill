"""The frame can separate the outside of a drawing but cannot grant a material."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from hypothesis import example, given, settings, strategies as st
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'workflow_v3'))
from registered import load_json, run, verify_revision
from studio.common import hash_file, load, write


def outer_case(root, n):
    shape=(3*n+4, 5*n+4)
    site=np.zeros(shape, np.uint8)
    site[n+2:2*n+2,2*n+2:3*n+2]=255
    frame=np.zeros(shape, np.uint8)
    frame[[1,-2],:]=255
    frame[:,[1,-2]]=255
    kerb=np.zeros(shape, np.uint8)
    kerb[:,n+1]=255
    kerb[:,4*n+2]=255
    forbid=np.zeros_like(site)
    forbid[n+1,n]=255
    for name,a in [('site',site),('edge',frame),('curbs',kerb),('protected',forbid)]:
        np.save(root/(name+'.npy'),a)
    spec=dict(schema=1,siteMask='site.npy',dpi=600,protected='protected.npy',
              extension={'frameInk':'edge.npy'},bands={'kerb':'curbs.npy'},details=False)
    write(root/'case.json',spec)
    return spec,site,frame,kerb,forbid


class ExteriorChecks(TestCase):
    @settings(max_examples=8,deadline=None)
    @given(st.integers(7,17),st.sampled_from(['redline','wall','protected','conservative']))
    @example(8,'redline')
    @example(8,'wall')
    @example(8,'protected')
    @example(8,'conservative')
    def test_only_explicit_administrative_strokes_can_let_a_route_meet_the_site(self,n,mode):
        with TemporaryDirectory() as t:
            root=Path(t)
            spec,site,frame,kerb,protect=outer_case(root,n)
            ring=np.zeros_like(site)
            ring[n+1:2*n+3,2*n+1:3*n+3]=255
            ring[n+3:2*n+1,2*n+3:3*n+1]=0
            np.save(root/'ring.npy',ring)
            spec['bands']['site']='ring.npy'
            if mode!='conservative':
                spec['extension']['ignoreSiteStroke']=True
            if mode=='wall':
                spec['bands']['wall']='ring.npy'
            if mode=='protected':
                np.save(root/'protected.npy',np.maximum(ring,protect))
            x,y=2*n+1,n+4
            spec['checks']=[dict(name='crossing',points=[[x+4,y],[x-2,y]],codes=[2],clip=[x-3,y-1,x+5,y+2])]
            path=root/'case.json'
            write(path,spec)
            run(path,root/'scope',exterior=True)
            pick=load_json(root/'scope'/'review-template.json')
            pick['samples']=[[x-2,y,1]]
            write(root/'picked.json',pick)
            spec['extension']['selection']='picked.json'
            write(path,spec)
            run(path,root/'first')
            review=load_json(root/'first'/'review-template.json')
            review['samples']=[[x+4,y,2],[x-2,y,2]]
            write(root/'notes.json',review)
            info=run(path,root/'second',review=root/'notes.json')
            self.assertEqual(info['checks'][0]['observed'],[2,2])
            self.assertEqual(info['checks'][0]['passed'],mode=='redline')
            self.assertEqual(verify_revision(root/'second')['failed'],int(mode!='redline'))
            spec['extension']['ignoreSiteStroke']=mode=='conservative'
            write(path,spec)
            with self.assertRaises(ValueError):
                run(path,root/'stale')

    @settings(max_examples=10,deadline=None)
    @given(st.integers(6,14),st.sampled_from(['empty','owner','source','conflicting','swapped','choice']))
    @example(8,'conflicting')
    @example(8,'swapped')
    def test_selected_exterior_must_match_the_original_candidate_pixels_and_selection(self,n,problem):
        with TemporaryDirectory() as t:
            root=Path(t)
            spec,*_=outer_case(root,n)
            path=root/'case.json'
            run(path,root/'scope',exterior=True)
            selection=load_json(root/'scope'/'review-template.json')
            selection['samples']=[[2,2,1],[2*n,n,0]]
            write(root/'picked.json',selection)
            spec['extension']['selection']='picked.json'
            write(path,spec)
            folder=root/'registered'
            run(path,folder)
            verify_revision(folder)
            audit=load_json(folder/'audit.json')
            ext=audit['settings']['exterior']
            if problem=='empty':
                ext['selected']=[0]
            if problem=='owner':
                ext['owners']='b'*64
            if problem=='source':
                ext['source']='a'*64
            if problem=='conflicting':
                ext['excluded']=ext['selected']
            if problem=='swapped':
                ext['excluded'],ext['selected']=ext['selected'],ext['excluded']
            if problem=='choice':
                selection['samples'][0][2]=0
                write(folder/'exterior.json',selection)
            write(folder/'audit.json',audit)
            write(folder/'seal.json',{f.relative_to(folder).as_posix():hash_file(f)
                           for f in folder.rglob('*') if f.is_file() and f!=folder/'seal.json'})
            with self.assertRaises(ValueError):
                verify_revision(folder)

    @settings(max_examples=12,deadline=None)
    @given(st.one_of(st.none(),st.integers(),st.text(max_size=12),st.just([1,2,3,4]),st.just([1,2]),st.just({})))
    def test_malformed_observations_are_rejected_before_any_face_is_published(self,invalid):
        with TemporaryDirectory() as t:
            root=Path(t)
            spec,*_=outer_case(root,6)
            path=root/'case.json'
            run(path,root/'scope',exterior=True)
            selection=load_json(root/'scope'/'review-template.json')
            selection['samples']=[[2,2,1],invalid]
            write(root/'picked.json',selection)
            spec['extension']['selection']='picked.json'
            write(path,spec)
            with self.assertRaisesRegex(ValueError,'sample'):
                run(path,root/'bad')
            self.assertFalse((root/'bad').exists())

    @settings(max_examples=7,deadline=None)
    @given(st.integers(6,17),st.integers(2,3))
    def test_one_column_exterior_is_neither_a_stroke_nor_training_data(self,n,out_code):
        with TemporaryDirectory() as t:
            root=Path(t)
            spec,site,frame,kerb,protect=outer_case(root,n)
            # The single column lies flush against an interior. Two other
            # interiors provide training data, independently of the connector.
            kerb[:,2*n]=255
            kerb[:,2*n+4]=255
            kerb[:,2*n+6]=255
            kerb[n+1,2*n+1]=255
            kerb[2*n+2,2*n+1]=255
            np.save(root/'curbs.npy',kerb)
            path=root/'case.json'
            run(path,root/'scope',exterior=True)
            selection=load_json(root/'scope'/'review-template.json')
            selection['samples']=[[2*n+1,n+3,1]]
            write(root/'picked.json',selection)
            spec['extension']['selection']='picked.json'
            write(path,spec)
            audit=run(path,root/'first')
            self.assertEqual(audit['extensionPixels'],n)
            notes=load_json(root/'first'/'review-template.json')
            notes['samples']=[[2*n+2,n+3,2],[2*n+5,n+3,3]]
            write(root/'inside.json',notes)
            run(path,root/'second',review=root/'inside.json')
            notes['samples'].append([2*n+1,n+3,out_code])
            write(root/'all.json',notes)
            run(path,root/'third',review=root/'all.json')
            before=load(root/'second'/'materials.png')
            after=load(root/'third'/'materials.png')
            col=np.s_[n+2:2*n+2,2*n+1]
            self.assertTrue((before[col]==255).all())
            self.assertTrue((after[col]==out_code).all())
            self.assertEqual(np.count_nonzero(before!=after),n)
            self.assertTrue(np.array_equal(before[site>0],after[site>0]))
            self.assertFalse(verify_revision(root/'third')['releaseReady'])
            meta=load_json(root/'third'/'audit.json')
            meta['firstExteriorFace']-=1
            write(root/'third'/'audit.json',meta)
            seal=load_json(root/'third'/'seal.json')
            seal['audit.json']=hash_file(root/'third'/'audit.json')
            write(root/'third'/'seal.json',seal)
            with self.assertRaisesRegex(ValueError,'接驳'):
                verify_revision(root/'third')

    @settings(max_examples=9,deadline=None)
    @given(st.integers(4,18),st.booleans())
    def test_sheet_is_not_site_and_domain_is_not_a_material(self,n,flip):
        with TemporaryDirectory() as t:
            root=Path(t)
            spec,site,frame,kerb,protect=outer_case(root,n)
            path=root/'case.json'
            plan=run(path,root/'scope',exterior=True)
            self.assertFalse(plan['releaseReady'])
            self.assertFalse((root/'scope'/'materials.png').exists())
            self.assertFalse((root/'scope'/'extension.png').exists())
            samples=load_json(root/'scope'/'review-template.json')
            with self.assertRaisesRegex(ValueError,'范围|接驳'):
                run(path,root/'premature')
            self.assertFalse((root/'premature').exists())
            x=site.shape[1]-3 if flip else 2
            other=2 if flip else site.shape[1]-3
            spec['extension']['selection']='selected.json'
            write(path,spec)
            samples['samples']=[[x,2,1],[other,2,0]]
            write(root/'selected.json',samples)
            audit=run(path,root/'included')
            ext=(np.indices(site.shape)[1]>4*n+2 if flip else np.indices(site.shape)[1]<n+1)
            ext&=(protect==0)
            ext[:2,:]=ext[-2:,:]=ext[:,:2]=ext[:,-2:]=False
            np.testing.assert_array_equal(load(root/'included'/'site.png'),site)
            np.testing.assert_array_equal(load(root/'included'/'display.png')!=0,ext|(site>0))
            material=load(root/'included'/'materials.png')
            self.assertTrue((material[ext]==255).all())
            self.assertEqual(audit['extensionPixels'],int(ext.sum()))
            self.assertEqual(audit['evidenceFaces'],0)
            self.assertFalse(verify_revision(root/'included')['releaseReady'])
            self.assertEqual(audit['sitePixels'],int(np.count_nonzero(site)))
            with self.assertRaises(ValueError):
                run(path,root/'wrong-mode',review=root/'selected.json')

    @settings(max_examples=14,deadline=None)
    @given(st.integers(4,23),st.sampled_from(['gap','outside','conflict','protection','stale','site','frame']))
    @example(5,'gap')
    @example(5,'conflict')
    def test_exterior_leaks_stale_anchors_and_contradictions_are_rejected(self,n,fault):
        with TemporaryDirectory() as t:
            root=Path(t)
            spec,site,frame,kerb,protect=outer_case(root,n)
            path=root/'case.json'
            if fault=='gap':
                frame[1,2]=0
                np.save(root/'edge.npy',frame)
            run(path,root/'scope',exterior=True)
            points=load_json(root/'scope'/'review-template.json')
            points['samples']=[[2,2,1]]
            if fault=='conflict':
                points['samples'].append([3,2,0])
            elif fault=='protection':
                points['samples']=[[n,n+1,1]]
            elif fault=='site':
                points['samples']=[[2*n+2,n+2,1]]
            elif fault=='frame':
                points['samples']=[[2,1,1]]
            elif fault=='outside':
                points['samples']=[[0,0,1]]
            elif fault=='stale':
                # Same cut topology, different evidence.
                frame[1,3]=254
                np.save(root/'edge.npy',frame)
            write(root/'picked.json',points)
            spec['extension']['selection']='picked.json'
            write(path,spec)
            with self.assertRaises(ValueError):
                run(path,root/'bad')
            self.assertFalse((root/'bad').exists())

    @settings(max_examples=10,deadline=None)
    @given(st.integers(6,30),st.booleans())
    def test_exterior_choice_cannot_join_an_interior_face(self,n,with_observation):
        with TemporaryDirectory() as t:
            root=Path(t)
            spec,site,frame,kerb,protect=outer_case(root,n)
            path=root/'case.json'
            run(path,root/'scope',exterior=True)
            decision=load_json(root/'scope'/'review-template.json')
            decision['samples']=[[2*n, n, 1]]
            write(root/'picked.json',decision)
            spec['extension']['selection']='picked.json'
            write(path,spec)
            run(path,root/'pass1')
            owners=np.load(root/'pass1'/'owners.npy')
            self.assertGreater(int(owners[n,2*n]),0)
            self.assertGreater(int(owners[n+3,2*n+3]),0)
            self.assertNotEqual(owners[n,2*n],owners[n+3,2*n+3])
            self.assertEqual(np.unique(owners[site>0]).size,1)
            if with_observation:
                inside=load_json(root/'pass1'/'review-template.json')
                inside['samples']=[[2*n+3,n+3,2]]
                write(root/'notes.json',inside)
                run(path,root/'pass2',review=root/'notes.json')
                final=load(root/'pass2'/'materials.png')
                self.assertTrue((final[site>0]==2).all())
                self.assertEqual(final[n,2*n],255)
