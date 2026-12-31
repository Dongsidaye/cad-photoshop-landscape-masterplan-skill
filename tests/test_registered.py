"""Project-independent generated cases for the registered CAD → proposal → PSD boundary."""
import base64
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock, skipUnless

from hypothesis import example, given, settings, strategies as st
import numpy as np
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'workflow_v3'))
from registered import (application, cad_cut_network, conflict_scope, cue_priority, guard_model, load_json, raster,
                        reconcile, required_codes, run, underpaint, verify_revision)
from registered_review import check_routes, preview_arrays, write_review
from studio.common import draw, hash_file, load, save, write
from studio.ground import PENDING, paint
from studio.scene import solve
from studio.surfaces import MAX_STROKE_HOPS, assess_area, fingerprint, partition
from surface_output import validate_layout
from verify import registered_canvas


def strip(root,width=8,height=11):
    size=(height,3*width+2)
    mask=np.full(size,255,np.uint8)
    ink=np.zeros_like(mask)
    ink[:,(width,2*width+1)]=240
    np.save(root/'cut.npy',ink)
    Image.fromarray(mask).save(root/'site.png')
    cfg=dict(schema=1,dpi=600,siteMask='site.png',bands={'kerb':'cut.npy'},
             legend={'0':'纸白','1':'草','2':'水'},hops=2,details=False)
    write(root/'input.json',cfg)
    return cfg


def review_at(out, triples):
    doc=load_json(out/'review-template.json')
    doc['samples']=triples
    path=out.parent/'samples.json'
    write(path,doc)
    return path


def reseal(out):
    write(out/'seal.json',{f.relative_to(out).as_posix():hash_file(f)
                          for f in out.rglob('*') if f.is_file() and f!=out/'seal.json'})


class RegisteredPipeline(TestCase):
    @settings(max_examples=28,deadline=None)
    @given(st.integers(4,30),st.integers(1,255),st.integers(1,65535))
    def test_missing_cues_report_where_ink_went_without_claiming_a_neighbor(self,width,ink,seed):
        rng=np.random.default_rng(seed)
        ids=np.repeat(np.array([0,1,0,2,0],dtype='i4')[None,:],width,axis=1).repeat(6,axis=0)
        domain=np.ones_like(ids,bool)
        domain[:,:width]=False
        strokes=((ids==0)&domain).astype('u1')*ink
        strokes[:,4*width:]=0
        masks={'outside':(~domain).astype('u1')*ink,'stroke':strokes,'empty':np.zeros_like(strokes),
               'random':rng.integers(0,2,ids.shape,dtype='u1')*ink}
        area=np.bincount(ids.ravel())
        q=np.array([2,1])
        ranked,records=cue_priority(ids,area,masks,q,domain=domain)
        control,_=cue_priority(ids,area,{'random':masks['random']},q,domain=domain)
        np.testing.assert_array_equal(ranked,control)
        for r in records:
            m=masks[r['name']]!=0
            total,inside,direct=[int(np.count_nonzero(a)) for a in (m,m&domain,m&domain&(ids>0))]
            self.assertEqual((r['inkPixels'],r['inScopePixels'],r['facePixels']),(total,inside,direct))
            status='face' if direct else 'stroke' if inside else 'outside' if total else 'empty'
            self.assertEqual(r['placement'],status)
            self.assertEqual(bool(r['face']),bool(direct))
            if total and not direct:
                x,y=r['anchor']
                self.assertTrue(m[y,x])
                self.assertEqual(domain[y,x],bool(inside))
                self.assertEqual(ids[y,x],0)
            else:self.assertIsNone(r['anchor'])

    @settings(max_examples=6,deadline=None)
    @given(st.integers(6,16),st.integers(1,240))
    def test_cue_on_cut_is_reported_even_when_every_pixel_lacks_a_face(self,w,ink):
        with TemporaryDirectory() as td:
            root=Path(td)
            cfg=strip(root,w)
            first=run(root/'input.json',root/'initial')
            a=np.zeros((11,3*w+2),np.uint8)
            a[:,w]=ink
            np.save(root/'cue.npy',a)
            name='运动</script>图层'
            write(root/'input.json',dict(cfg,reviewCues={name:'cue.npy'}))
            result=run(root/'input.json',root/'next')
            cue=result['reviewCues'][0]
            self.assertEqual((cue['face'],cue['placement'],cue['facePixels'],cue['anchor']),(0,'stroke',0,[w,5]))
            for k in ('owners','source','materialDigest','unknownPixels','releaseReady'):
                self.assertEqual(first[k],result[k])
            for k in ('materials.png','disputed.png','ties.png','owners.npy','faces.npz'):
                self.assertEqual(hash_file(root/'initial'/k),hash_file(root/'next'/k))
            html=(root/'next/review.html').read_text('utf8')
            self.assertNotIn(name,html)
            self.assertIn('"placement":"stroke"',html)
            self.assertFalse(verify_revision(root/'next')['releaseReady'])

    @settings(max_examples=16,deadline=None)
    @given(st.integers(2,17),st.integers(2,17),st.sampled_from(['rgb','bits','size','mask']))
    @example(3,4,'bits')
    @example(3,4,'rgb')
    @example(3,4,'size')
    def test_rejected_raster_does_not_lock_a_corrected_input(self,h,w,why):
        import weakref
        with TemporaryDirectory() as temp:
            root=Path(temp)
            path=root/'sample.npy'
            a=np.ones((h,w),np.uint8)
            np.save(path,dict(rgb=np.dstack((a,a,a)),bits=a.astype(np.uint16),size=a[1:],mask=a)[why])
            errors,views=[],[]
            load_array=np.load
            def trace(*args,**kwargs):
                raw=load_array(*args,**kwargs)
                if isinstance(raw,np.memmap):
                    views.append(weakref.ref(raw))
                return raw
            try:
                with mock.patch('registered.np.load',new=trace):
                    try:
                        raster(root,path.name,(h,w),binary=why=='mask')
                    except ValueError as error:
                        errors.append(error)
                self.assertEqual(len(errors),1)
                # unittest.assertRaises clears tracebacks. Keep this one alive so
                # a lingering mapping is detected even on a non-Windows runner.
                self.assertIsNotNone(errors[0].__traceback__)
                self.assertFalse(any(ref() is not None for ref in views))
                np.save(path,a*255)
                self.assertTrue(raster(root,path.name,(h,w),binary=True).all())
            finally:
                errors.clear()

    @given(st.integers(4,10), st.sampled_from(['evidenceFaces','owners','unknownPixels']))
    @settings(max_examples=7,deadline=None)
    def test_failed_verification_releases_owner_storage_even_with_a_retained_error(self,width,field):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            write(root/'case.json',strip(root,width))
            out=root/'draft'
            run(root/'case.json',out)
            audit=load_json(out/'audit.json')
            audit[field]='bad'
            write(out/'audit.json',audit)
            reseal(out)
            errors=[]
            try:
                verify_revision(out)
            except ValueError as error:
                errors.append(error)
            self.assertEqual(len(errors),1)
            # Windows holds a memory-mapped file open if a traceback keeps
            # a view alive. A failed temporary revision must remain disposable.
            proof=out/'owners.npy'
            backup=proof.read_bytes()
            try:
                proof.open('wb').close()
                self.assertEqual(proof.stat().st_size,0)
                proof.write_bytes(backup)
            finally:
                errors.clear()

    @given(st.integers(4,11), st.booleans(), st.sampled_from(['cadVetoes','sampledMixedFaces','mixedFaces']))
    @settings(max_examples=8,deadline=None)
    def test_registered_raster_has_empty_cad_metadata_without_vector_disputes(self,width,legacy,orphan):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            write(root/'case.json',strip(root,width))
            out=root/'draft'
            run(root/'case.json',out)
            audit=load_json(out/'audit.json')
            self.assertEqual(audit['settings']['cad'],{})
            if legacy:
                audit.pop('strokeReplay')
                (out/'source-inputs.json').unlink()
                write(out/'audit.json',audit)
                reseal(out)
            self.assertEqual(verify_revision(out)['strokeReplay'],'legacy-geometry' if legacy else 'complete')
            audit[orphan]={} if orphan=='cadVetoes' else 1
            write(out/'audit.json',audit)
            reseal(out)
            with self.assertRaises(ValueError):
                verify_revision(out)

    @settings(max_examples=8,deadline=None)
    @given(st.integers(5,12),st.sampled_from(['missing','changed','extra','silent upgrade','false check']))
    def test_offline_receipt_binds_the_folder_and_does_not_promote_a_draft(self,w,fault):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            spec=strip(root,w)
            spec['checks']=[dict(name='unknown',points=[[2,3]],codes=[1])]
            write(root/'input.json',spec)
            out=root/'draft'
            run(root/'input.json',out)
            receipt=verify_revision(out)
            self.assertFalse(receipt['releaseReady'])
            self.assertEqual(receipt['failed'],1)
            if fault=='missing':
                (out/'ties.png').unlink()
            elif fault=='changed':
                (out/'review.html').write_text('different',encoding='utf8')
            elif fault=='extra':
                (out/'stale.png').write_bytes(b'old')
            else:
                audit=load_json(out/'audit.json')
                if fault=='silent upgrade':
                    audit['releaseReady']=True
                else:
                    audit['checks'][0]['passed']=True
                    audit['failed']=0
                write(out/'audit.json',audit)
                manifest=load_json(out/'seal.json')
                manifest['audit.json']=hash_file(out/'audit.json')
                write(out/'seal.json',manifest)
            with self.assertRaises(ValueError):
                verify_revision(out)

    @settings(max_examples=16,deadline=None)
    @given(st.integers(5,12),st.booleans(),st.sampled_from(
        ['empty receipt','missing product','extra receipt entry','stale digest','missing appearance',
         'invalid profile digest','missing profile receipt','wrong profile receipt']))
    @example(8,True,'missing product')
    @example(8,False,'empty receipt')
    @example(8,True,'wrong profile receipt')
    def test_offline_rendering_requires_every_product_in_the_current_readback(self,w,veil,fault):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            strip(root,w)
            cfg=root/'input.json'
            draft=root/'draft'
            out=root/'reviewed'
            run(cfg,draft)
            audit=run(cfg,out,review=review_at(draft,[[1,1,1]]))
            audit['renderingVerified']=True
            write(out/'audit.json',audit)
            ps=out/'photoshop'
            ps.mkdir()
            name='Proof'
            products={name+'.psd',name+'.png','快速预览.png'}
            if veil:
                products.add('全区正常显示.png')
            for product in products:
                (ps/product).write_bytes(product.encode('utf-8'))
            shutil.copyfile(out/'preview.png',out/'appearance.png')
            write(ps/'PS会话.json',dict(unchanged=True,result='OK test'))
            width,height=3*w+2,11
            task=dict(name=name,kind='surfaces',status='proposal',releaseReady=False,width=width,height=height,
                      groundDigest=audit['materialDigest'],provenance=dict(source=audit['source'],
                      owners=audit['owners'],samples=hash_file(out/'observations.json'),
                      legend=audit['settings']['legend']))
            if veil:
                task['veilRole']='ink:site'
            files={product:hash_file(ps/product) for product in products}
            receipt=dict(name=name,size=[width,height],releaseReady=False,pngDifference=0,files=files)
            if 'profile' in fault:
                profile='a'*64
                task['pngProfileSHA256']=profile
                receipt.update(pngProfilesVerified=True,
                               pngProfiles={f:profile for f in products if f.endswith('.png')})
            write(ps/'任务.json',task)
            write(ps/'读回验收.json',receipt)
            reseal(out)
            self.assertIs(verify_revision(out)['renderingVerified'],True)
            if fault=='empty receipt':
                receipt['files']={}
                for product in products:
                    (ps/product).unlink()
            elif fault=='missing product':
                (ps/('全区正常显示.png' if veil else '快速预览.png')).unlink()
            elif fault=='extra receipt entry':
                extra=ps/'历史.png'
                extra.write_bytes(b'old')
                files[extra.name]=hash_file(extra)
            elif fault=='stale digest':
                (ps/(name+'.psd')).write_bytes(b'other')
            elif fault=='missing appearance':
                (out/'appearance.png').unlink()
            elif fault=='invalid profile digest':
                task['pngProfileSHA256']='z'*64
                receipt['pngProfiles']=dict.fromkeys(receipt['pngProfiles'],'z'*64)
            elif fault=='missing profile receipt':
                receipt.pop('pngProfilesVerified')
            else:
                receipt['pngProfiles']['全区正常显示.png' if veil else '快速预览.png']='b'*64
            write(ps/'任务.json',task)
            write(ps/'读回验收.json',receipt)
            reseal(out)
            with self.assertRaisesRegex(ValueError,'成品清单或摘要|效果预览|PNG 色彩配置'):
                verify_revision(out)

    @settings(max_examples=18,deadline=None)
    @given(st.integers(5,12),st.integers(0,10),st.sampled_from(
        ['outside','unlisted code','unresolved','ties','disputed','site']))
    @example(8,3,'outside')
    @example(8,3,'unresolved')
    def test_offline_verifier_checks_registered_raster_invariants_after_resealing(self,w,y,fault):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            strip(root,w)
            site=load(root/'site.png')
            site[:,-1]=0
            save(root/'site.png',site)
            out=root/'draft'
            audit=run(root/'input.json',out)
            verify_revision(out)
            if fault in ('outside','unlisted code'):
                material=load(out/'materials.png')
                material[y,-1 if fault=='outside' else w]=1 if fault=='outside' else 19
                save(out/'materials.png',material)
                audit['materialDigest']=fingerprint(material)
                audit['unknownPixels']=int(np.count_nonzero(material==PENDING))
                expected='显示域外' if fault=='outside' else '材质编号'
            else:
                image=load(out/(fault+'.png'))
                if fault=='ties':
                    image[y,0]=255
                    audit['ties']=1
                    expected='平票或争议蒙版'
                elif fault=='disputed':
                    image[y,-1]=0
                    expected='平票或争议蒙版'
                else:
                    image[y,0]=255-image[y,0]
                    expected='未决蒙版' if fault=='unresolved' else '地块或显示域统计'
                save(out/(fault+'.png'),image)
            write(out/'audit.json',audit)
            reseal(out)
            with self.assertRaisesRegex(ValueError,expected):
                verify_revision(out)

    @settings(max_examples=12,deadline=None)
    @given(st.integers(1,6400),st.one_of(st.integers(-20,-1),
                                       st.integers(MAX_STROKE_HOPS+1,MAX_STROKE_HOPS+50),st.booleans()))
    @example(2560,MAX_STROKE_HOPS+1)
    @example(2570,MAX_STROKE_HOPS+1)
    @example(6400,True)
    def test_automatic_and_explicit_hops_respect_the_shared_stroke_bound(self,unit_hundredths,rejected):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            cfg=root/'input.json'
            spec=strip(root)
            del spec['hops']
            unit=unit_hundredths/100
            spec['unit']=unit
            write(cfg,spec)
            out=root/'draft'
            audit=run(cfg,out)
            expected=min(MAX_STROKE_HOPS,max(1,round(10*unit)))
            self.assertEqual(audit['hops'],expected)
            verify_revision(out)
            for name,hops in [('zero',0),('maximum',MAX_STROKE_HOPS)]:
                write(cfg,dict(spec,hops=hops))
                self.assertEqual(run(cfg,root/name)['hops'],hops)
            write(cfg,dict(spec,hops=rejected))
            with self.assertRaisesRegex(ValueError,'线下传播步数'):
                run(cfg,root/'invalid')
            self.assertFalse((root/'invalid').exists())

    @settings(max_examples=10,deadline=None)
    @given(st.integers(0,2799),st.integers(256,65538),st.booleans())
    def test_original_grid_index_retains_single_pixel_faces_across_tile_edges(self,x,high,transpose):
        # A two-to-one preview samples only odd columns. All even-column
        # singleton faces must remain addressable in the offline inspector.
        ids=np.ones((3,5600),np.int32)
        ids[0,2*x]=2
        ids[1,1023:1025]=[0,high]
        ids[2,-1]=high
        if transpose:ids=ids.T.copy()
        a=np.zeros_like(ids,dtype='u1')
        info=dict(source='s',owners='g',missingCodes=[],missingRequired=[],checks=[],
                  reviewCues=[],ties=0,unknownPixels=0)
        with TemporaryDirectory() as temp:
            root=Path(temp)
            # Only the pixel codec is exercised; the sample table is irrelevant.
            write_review(root,a,ids,np.array([0,1,2]),a,{0:'paper',1:'a',2:'b'},
                         np.zeros((3,2),int),np.ones((3,5),int),np.array([1,2]),dict(samples=[]),info)
            html=(root/'review.html').read_text(encoding='utf8')
            data=json.JSONDecoder().raw_decode(html.split('const data=',1)[1])[0]
            self.assertIn('ownerTiles',data)
            out=np.zeros(ids.shape,np.int32)
            side=data['tileSize']
            for i,s in enumerate(data['ownerTiles']):
                y,x0=divmod(i,(ids.shape[1]+side-1)//side)
                with Image.open(io.BytesIO(base64.b64decode(s))) as image:
                    rgb=np.asarray(image).astype(np.int32)
                out[y*side:(y+1)*side,x0*side:(x0+1)*side]=rgb@np.array([1,256,65536])
            np.testing.assert_array_equal(out,ids)
    @skipUnless(shutil.which('node'),'Node.js required to verify local form exports')
    @settings(max_examples=12,deadline=None)
    @given(st.integers(1,254),st.integers(2,200),st.integers(1,8))
    def test_review_download_preserves_original_samples_until_edited(self,k,x,repeat):
        template=Path(__file__).resolve().parents[1]/'workflow_v3'/'registered_review.html'
        html=template.read_text(encoding='utf8')
        fn=html[html.index('function collectSamples('):html.index("$('save').onclick")]
        points=[[1,x,3,k]]*repeat+[[2,x+1,4,0],[1,x+2,5,k]]
        prior={1:k,2:0}
        rows=[[0,0],[1,2],[3,4],[5,6]]
        other=k%254+1
        requests=[[points,prior,d,rows] for d in [prior,{1:other,3:k},{2:0}]]
        script=fn+'\nconsole.log(JSON.stringify('+json.dumps(requests)+'.map(r=>collectSamples(...r))))'
        result=subprocess.run(['node','-e',script],capture_output=True,check=True,timeout=15)
        self.assertEqual(json.loads(result.stdout),[[p[1:] for p in points],[[1,2,other],[5,6,k]],[[x+1,4,0]]])

    @given(st.integers(12000,20000),st.integers(8000,12500))
    def test_large_declared_readback_limit_is_scoped_even_on_failure(self,w,h):
        original=Image.MAX_IMAGE_PIXELS
        with self.assertRaisesRegex(RuntimeError,'simulated read error'):
            with registered_canvas(w,h):
                self.assertGreaterEqual(Image.MAX_IMAGE_PIXELS,w*h)
                raise RuntimeError('simulated read error')
        self.assertEqual(Image.MAX_IMAGE_PIXELS,original)
        with self.assertRaises(ValueError), registered_canvas(30000,10001):
            pass
        self.assertEqual(Image.MAX_IMAGE_PIXELS,original)

    @given(st.integers(2,250),st.integers(0,7))
    def test_group_subtrees_and_overlay_order_are_not_interchangeable(self,k,label):
        lib=SimpleNamespace(fx={1:object()})
        group=dict(name='Paving',kind='group',label=label)
        icon=dict(name='Mark',kind='material',code=k,style=1,label=label,rgb='#112233')
        base=dict(icon,name='Base',parent='Paving',code=1,under=[k])
        diagnostic=dict(name='Diagnostic',kind='unknown',visible=False,label=label,rgb='#FF0000')
        paper=dict(name='Paper',kind='paper',label=0,rgb='#FFFFFF')
        def verify(layout):
            validate_layout(layout+[paper],[0,1,k],[],lib,used=[k])
        verify([icon,group,base])
        for bad in [[group,icon,base],[group,base,icon],[icon,group,dict(base,visible=False)],
                    [dict(icon,style=True),group,base],[icon,group,dict(base,under=[k,k])],
                    [diagnostic,dict(diagnostic,name='Dup'),icon,group,base]]:
            with self.assertRaises(ValueError):
                verify(bad)

    @settings(max_examples=8,deadline=None)
    @given(st.integers(7,24),st.integers(7,17))
    def test_registered_rerun_preserves_sampled_interiors_and_all_artifacts(self,w,h):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            spec=strip(root,w,h)
            cfg=root/'input.json'
            out=root/'zero'
            initial=run(cfg,out)
            self.assertEqual((initial['interiorFaces'],initial['disputedVotes']),(3,0))
            self.assertEqual(initial['unknownPixels'],(3*w+2)*h)
            self.assertFalse(initial['releaseReady'])
            self.assertTrue(np.all(load(out/'materials.png')==PENDING))
            points=[[2,3,1],[3,4,1],[2,3,1]]
            one=run(cfg,root/'one',review=review_at(out,points))
            self.assertEqual(one['evidenceFaces'],1)
            self.assertFalse(one['modelTrained'])
            self.assertEqual(one['missingCodes'],[0,2])
            self.assertTrue(np.all(load(root/'one'/'materials.png')[:,:w]==1))
            self.assertTrue(np.all(load(root/'one'/'materials.png')[:,w+1:]==PENDING))
            # Different classes on the same face must fail before the directory becomes visible.
            with self.assertRaises(ValueError):
                run(cfg,root/'bad',review=review_at(out,points+[[1,1,2]]))
            self.assertFalse((root/'bad').exists())
            self.assertFalse(list(root.glob('.draft-*')))
            points.append([w+2,3,2])
            two=run(cfg,root/'two',review=review_at(out,points))
            self.assertEqual(two['evidenceFaces'],2)
            self.assertTrue(two['modelTrained'])
            self.assertEqual(two['missingCodes'],[0])
            self.assertEqual(two['source'],one['source'])
            a=load(root/'two'/'materials.png')
            self.assertTrue((a[:,:w]==1).all() and (a[:,w+1:2*w+1]==2).all())
            self.assertTrue((load(root/'two'/'disputed.png')[:,w]==255).all())
            points.append([2*w+2,3,0])
            p=review_at(out,points)
            spec['checks']=[dict(name='confirmed paper',points=[[2*w+2,3]],codes=[0]),
                            dict(name='no shortcut',points=[[1,1],[w+2,1]],codes=[1,2])]
            write(cfg,spec)
            full=run(cfg,root/'full',review=p)
            self.assertFalse(full['releaseReady'])
            self.assertEqual(full['failed'],1)
            self.assertEqual(full['unseenFaces'],0)
            self.assertTrue((load(root/'full'/'materials.png')[:,2*w+2:]==0).all())
            with self.assertRaisesRegex(ValueError,'通路'):
                run(cfg,root/'denied',review=p,photoshop=True)
            self.assertFalse((root/'denied').exists())
            with self.assertRaises(FileExistsError):
                run(cfg,root/'full',review=p)
            sealed=load_json(root/'full'/'seal.json')
            self.assertEqual(sealed,{f.name:hash_file(f) for f in (root/'full').iterdir() if f.name!='seal.json'})

    @settings(max_examples=15,deadline=None)
    @given(st.integers(6,21),st.integers(1,220))
    def test_material_meaning_and_domain_bind_review_but_display_ink_does_not(self,w,v):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            spec=strip(root,w)
            source=application(root,spec)[5]
            layer=np.zeros((11,3*w+2),np.uint8)
            layer[1:3,2]=v
            np.save(root/'ink.npy',layer)
            decor=dict(spec,inks={'floor':'ink.npy'},title='new legend caption')
            self.assertEqual(application(root,decor)[5],source)
            mask=layer>0
            np.save(root/'void.npy',mask.astype('u1')*255)
            for update in [dict(legend={'0':'纸白','1':'铺装','2':'水'}),dict(protected='void.npy'),
                           dict(unit=2),dict(radius=1),dict(threshold=230),
                           dict(bands={'joint':'cut.npy'}),dict(evidence=[])]:
                self.assertNotEqual(application(root,dict(spec,**update))[5],source)
            # A different threshold can leave owner IDs unchanged but must still invalidate annotations.
            run(root/'input.json',root/'v1')
            p=review_at(root/'v1',[[0,0,1]])
            write(root/'input.json',dict(spec,threshold=230))
            with self.assertRaisesRegex(ValueError,'another source'):
                run(root/'input.json',root/'v2',review=p)
            self.assertFalse((root/'v2').exists())

    @settings(max_examples=20,deadline=None)
    @given(st.integers(4,30),st.integers(1,254))
    def test_input_arrays_are_detached_and_precision_is_never_guessed(self,n,v):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            a=np.full((n,n),v,np.uint8)
            p=root/'a.npy'
            np.save(p,a)
            snap=raster(root,p.name)
            view=np.load(p,mmap_mode='r+')
            view[:]=255
            view.flush()
            del view
            np.testing.assert_array_equal(snap,a)
            self.assertNotIsInstance(snap,np.memmap)
            with mock.patch('registered.hash_file',side_effect=['old','new']):
                with self.assertRaises(ValueError):
                    raster(root,p.name)
            for wrong in (a.astype(np.uint16),np.dstack((a,a,a)),a[:-1]):
                np.save(p,wrong)
                with self.assertRaises(ValueError):
                    raster(root,p.name,a.shape)
            for wrong in (a.astype(np.uint16),np.dstack((a,a,a)),a[:-1]):
                Image.fromarray(wrong).save(root/'x.png')
                with self.assertRaises(ValueError):
                    raster(root,'x.png',a.shape)
            Image.fromarray(a).save(root/'x.png')
            with self.assertRaises(ValueError):
                raster(root,'x.png',binary=True)
            (root/'spec.json').write_text('{"schema":1,"schema":'+str(v)+'}',encoding='utf8')
            with self.assertRaises(ValueError):
                load_json(root/'spec.json')

    @settings(max_examples=12,deadline=None)
    @given(st.integers(6,20),st.integers(2,8))
    def test_protection_overrides_extensions_without_expanding_site_statistics(self,w,h):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            shape=(h,w)
            site=np.zeros(shape,'u1');site[:,:w//2]=255
            ext=np.zeros_like(site);ext[0,:]=255
            keep=np.zeros_like(site);keep[-1,0]=keep[0,-1]=255
            for name,mask in [('site',site),('extension',ext),('protected',keep),('wall',np.zeros_like(site))]:
                np.save(root/(name+'.npy'),mask)
            cfg=root/'case.json'
            write(cfg,dict(schema=1,dpi=300,siteMask='site.npy',extension='extension.npy',
                           protected='protected.npy',bands={'wall':'wall.npy'},legend={'0':'纸','7':'灌木'}))
            run(cfg,root/'a')
            result=run(cfg,root/'b',review=review_at(root/'a',[[1,0,7]]))
            expected=((site|ext)&~keep)>0
            self.assertEqual(result['sitePixels'],int((site>0).sum()))
            self.assertEqual(sum(result['siteCodes'].values()),result['sitePixels'])
            self.assertEqual(result['extensionPixels'],int((expected&(site==0)).sum()))
            self.assertFalse(result['releaseReady'])
            np.testing.assert_array_equal(load(root/'b'/'materials.png'),expected.astype('u1')*7)
            np.testing.assert_array_equal(load(root/'b'/'site.png'),site)


class RegisteredSemantics(TestCase):
    @given(st.integers(0,65535),st.integers(3,66))
    def test_missing_required_class_and_model_ties_block_only_inference(self,seed,n):
        rng=np.random.default_rng(seed)
        values=np.r_[np.uint8(PENDING),rng.integers(1,4,n,dtype='u1')]
        marked=rng.random(n+1)<.4
        marked[0]=False
        margin=rng.integers(0,3,n+1).astype('f4')*.5
        before=values.copy()
        known=set(int(i) for i in values[marked])
        required=sorted(known|{7})
        abstain,missing,_=guard_model(values,marked,margin,required,trained=True)
        self.assertEqual(missing,[7])
        np.testing.assert_array_equal(abstain,np.where(marked,before,PENDING))
        guarded,missing,ties=guard_model(values,marked,margin,sorted(known),trained=True)
        self.assertFalse(missing)
        self.assertFalse(ties[0])
        np.testing.assert_array_equal(guarded,np.where(marked|(margin>0),before,PENDING))
        np.testing.assert_array_equal(values,before)
        self.assertEqual(required_codes({'legend':{}},[0,*required]),required)
        for invalid in [[False],[7,7],[255],{},'7']:
            with self.assertRaises(ValueError):
                required_codes(dict(requiredCodes=invalid),[0,*required])

    @given(st.integers(1,41),st.integers(3,12))
    def test_widespread_cue_gets_a_turn_before_rare_queue_exhaustion(self,w,h):
        owners=np.arange(1,7,dtype='i4')[None,:].repeat(w,1).repeat(h,0)
        masks={str(i):(owners==i).astype('u1') for i in range(1,5)}
        m=(owners>=2).astype('u1')
        m[0,:4*w]=0
        masks['common']=m
        area=np.bincount(owners.ravel())
        q=np.arange(1,7)
        first,_=cue_priority(owners,area,masks,q)
        renamed={str(i):v for i,v in enumerate(reversed(list(masks.values())))}
        second,_=cue_priority(owners,area,renamed,q)
        self.assertEqual(first[1],5)
        np.testing.assert_array_equal(first,second)

    @given(st.integers(3,20),st.integers(1,20),st.integers(0,65535))
    def test_review_signals_prioritise_rare_interiors_without_assigning_a_class(self,w,h,seed):
        rng=np.random.default_rng(seed)
        owners=np.repeat(np.arange(5,dtype='i4')[None,:],w,axis=1).repeat(h,axis=0)
        area=np.bincount(owners.ravel())
        masks={'rare':(owners==3).astype('u1'),'broad':((owners==1)|(owners==2)).astype('u1'),
               'outside':(owners==0).astype('u1')}
        masks['broad'][0,w]=0
        q=rng.permutation(np.array([1,2,3,4]))
        original=q.copy()
        order,records=cue_priority(owners,area,masks,q)
        self.assertEqual(order.tolist(),[3,2]+[i for i in q if i in (1,4)])
        self.assertEqual([r['face'] for r in records],[2,0,3])
        np.testing.assert_array_equal(q,original)
        second,_=cue_priority(owners,area,dict(reversed(list(masks.items()))),q,urgent=[4])
        self.assertEqual(second.tolist(),[4,3,2,1])
        short,_=cue_priority(owners,area,masks,q[q!=3],urgent=[4,3])
        self.assertEqual(short.tolist(),[4,2,1])
        with self.assertRaises(ValueError):
            cue_priority(owners,area,masks,np.array([1,1]))

    @settings(max_examples=8,deadline=None)
    @given(st.integers(7,15),st.integers(1,240))
    def test_cosmetic_review_cue_changes_priority_but_not_segmentation_or_output(self,w,ink):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            spec=strip(root,w)
            cfg=root/'input.json'
            first=run(cfg,root/'first')
            cue=np.zeros((11,3*w+2),np.uint8)
            cue[:,2*w+3]=ink
            np.save(root/'cue.npy',cue)
            # A display string is data even when the review is rendered in a local browser.
            signal='</script><b>site</b>'
            write(cfg,dict(spec,reviewCues={signal:'cue.npy'}))
            second=run(cfg,root/'second',review=root/'first'/'observations.json')
            self.assertEqual(second['reviewCues'][0]['face'],3)
            with np.load(root/'second'/'faces.npz') as faces:
                self.assertEqual(faces['queue'][0],3)
                self.assertTrue((faces['values']==PENDING).all())
            for k in ('owners','source','materialDigest','unknownPixels'):
                self.assertEqual(first[k],second[k])
            self.assertNotIn(signal,(root/'second'/'review.html').read_text(encoding='utf8'))
            self.assertFalse(second['releaseReady'])

    @given(st.integers(3,45),st.integers(1,65535))
    def test_incomplete_samples_never_erase_unseen_cad_classes(self,n,seed):
        rng=np.random.default_rng(seed)
        raw=rng.integers(1,3,n,dtype='u1')
        raw[0]=PENDING
        marked=rng.random(n)<.35
        marked[[0,-1]]=False
        hint=rng.choice(np.array([1,2,7,PENDING],np.uint8),n)
        hint[0]=PENDING;hint[-1]=7
        mixed=(rng.random(n)<.22)
        mixed[[0,-1]]=False
        hint[mixed]=PENDING
        queue=rng.permutation(np.flatnonzero(~marked)[1:])
        vals,order,log=reconcile(raw,marked,queue,hint,mixed)
        self.assertIn(7,log['unseenCadClasses'])
        self.assertEqual(vals[-1],7)
        np.testing.assert_array_equal(vals,np.where(marked,raw,hint))
        urgent=set(log['conflictFaces']+log['splitCandidates'])
        self.assertEqual(order.tolist(),sorted(queue,key=lambda k:k not in urgent))
        self.assertFalse(any(hint[k]==7 for k in log['conflictFaces']))

    @given(st.integers(1,254),st.integers(2,16),st.integers(2,16))
    def test_only_enclosed_unreachable_ink_can_be_repaired(self,c,w,h):
        a=np.full((h+6,w+6),c,'u1')
        ids=np.ones_like(a,'i4');ids[3:-3,3:-3]=0
        domain=np.ones_like(a,bool)
        marked=np.zeros(2,bool)
        gap=ids==0
        a[gap]=0;a[3,3]=PENDING
        missing=a==PENDING
        def fix(g,m=missing,bands=None,n=w*h):
            return underpaint(g,ids,marked,m,domain,bands or {},n)
        out,holes=fix(a)
        self.assertEqual(len(holes),1)
        self.assertEqual(holes[0]['pixels'],w*h)
        self.assertTrue(np.all(out==c))
        np.testing.assert_array_equal(fix(a,~domain)[0],a)
        np.testing.assert_array_equal(fix(a,n=w*h-1)[0],a)
        for k in ('building','wall','site','opening'):
            np.testing.assert_array_equal(fix(a,bands={k:missing.astype('u1')})[0],a)
        other=a.copy();other[2,3]=c%254+1
        np.testing.assert_array_equal(fix(other)[0],other)
        other[2,3]=PENDING
        np.testing.assert_array_equal(fix(other)[0],other)
        domain[2,3]=False
        np.testing.assert_array_equal(fix(a)[0],a)

    @given(st.integers(1,80),st.integers(1,11),st.booleans())
    def test_same_colour_disputed_seeds_cannot_bridge_a_gap(self,c,steps,transpose):
        r=steps+1
        ids=np.zeros((2,2*r+1),'i4')
        ids[0,r]=2;ids[1,0]=1;ids[1,-1]=3
        ends=[[0,1],[2*r,1]]
        if transpose:
            ids=ids.T
            ends=[p[::-1] for p in ends]
        allowed=ids>0
        if transpose:allowed[:,1]=True
        else:allowed[1]=True
        material,ties,_=paint(ids,np.array([PENDING,c,c,c],'u1'),allowed,steps)
        self.assertFalse(ties.any())
        disputed=conflict_scope(ids,np.array([False,False,True,False]),allowed,steps)
        checks=[dict(name='link',points=ends,codes=[c])]
        self.assertTrue(check_routes(checks,material,[0,c],disputed=ids==2)[0]['passed'])
        self.assertFalse(check_routes(checks,material,[0,c],disputed=disputed)[0]['passed'])
        self.assertFalse((disputed&~allowed).any())

    @given(st.integers(1,253),st.booleans())
    def test_display_tie_must_not_count_as_a_confirmed_route(self,v,flip):
        owners=np.array([[0,2,0],[1,0,3]],'i4')
        if flip:owners=owners[::-1]
        domain=(owners!=0);y=int(not flip)
        domain[y,1]=True
        material,tied,_=paint(owners,np.array([255,v,v+1,v],'u1'),domain,2)
        check=dict(name='bridge',points=[[0,y],[2,y]],codes=[v])
        for m,expected in [(None,True),(tied,False)]:
            self.assertEqual(check_routes([check],material,[0,v],disputed=m)[0]['passed'],expected)
        for rules in ([check,check],[dict(check,codes=[0])],[dict(check,codes=[True])],
                      [dict(check,points=[[0,y],[0,y]])],[dict(check,clip=[0,0,2,2])],
                      [dict(check,points=[])],[dict(check,codes=[v,v])]):
            with self.assertRaises(ValueError):
                check_routes(rules,material,[0,v])

    @given(st.integers(1,126),st.integers(1,83),st.integers(1,59),st.integers(0,2**24-1))
    def test_preview_index_is_the_registered_cell_centre_not_a_nearest_face(self,w,h,limit,k):
        ink=np.zeros((h,w),np.uint8)
        ids=(np.arange(w*h,dtype='i4').reshape(h,w)*153+k)%(1<<24)
        ids[0,0]=0
        bgr,_,_=preview_arrays(ink,ids,ink,{0:'paper'},limit=limit)
        b,g,r=bgr.astype('i4').transpose(2,0,1)
        actual=r+256*g+65536*b
        u,v=actual.shape
        expected=ids[np.ix_(((2*np.arange(u)+1)*h)//(2*u),((2*np.arange(v)+1)*w)//(2*v))]
        np.testing.assert_array_equal(actual,expected)
        with self.assertRaises(ValueError):
            preview_arrays(ink,np.full_like(ids,1<<24),ink,{0:'paper'})

    @given(st.integers(1,37),st.integers(1,42),st.integers(1,100000),st.integers(1,12))
    def test_partitioned_area_receipts_account_for_every_fill(self,h,w,seed,stride):
        rng=np.random.default_rng(seed)
        ref,pred=rng.choice(np.array([0,0,1,2,4,255],np.uint8),(2,h,w))
        domain=rng.random((h,w))<.8
        a=assess_area(ref,pred,domain,tile_rows=stride)
        self.assertEqual(a,assess_area(ref,pred,domain,tile_rows=h))
        self.assertEqual(a['reference'],a['matched']+a['wrong']+a['missed'])
        self.assertEqual(sum(a[k] for k in ('matched','wrong','extra','outside','fillOnUnknown')),
                         int(np.count_nonzero((pred!=0)&(pred!=255))))
        self.assertEqual(a['unknownReference'],int(np.count_nonzero(domain&(ref==255))))
        self.assertEqual(a['domainPixels'],int(domain.sum()))
        value=a['matchOnUnion']
        if value is not None:self.assertTrue(0<=value<=1)


def entity(tag,points,closed=False):
    return dict(id=str(tag),points=points,closed=closed)


def box(x,y,x1,y1):
    return entity((x,y),[[x,y],[x1,y],[x1,y1],[x,y1]],True)


class HierarchyProperties(TestCase):
    @settings(max_examples=28,deadline=None)
    @given(st.integers(20,30),st.integers(0,19),st.booleans())
    def test_paving_beside_a_pool_needs_closed_support_joints_and_an_independent_other_side(self,w,dx,flip):
        a,b=60+dx,60+dx+w
        for case in ('all','no joints','unclosed','open shore','island','hole'):
            tile=box(a,20,b,90)
            water=box(a-40,20,a,90)
            if case=='open shore':water=entity('line',[[a,20],[a,90]])
            if case=='hole':tile['holes']=[box(a+1,35,b-1,60)['points']]
            if case=='unclosed':tile['closed']=False
            roles=dict(site=[box(1,1,170,150)],water=[water],kerb=[tile],text=[],
                       lawn=[box(b,20,b+30,90)],joint=[entity(y,[[a,y],[b,y]]) for y in (30,54)])
            if case=='no joints':del roles['joint']
            if case=='island':roles['shrub']=[box(a+3,33,b-3,51)]
            if flip:
                for v in roles.values():
                    for e in v:e['points'].reverse()
            ids,objects,_=solve(dict(width=200,height=160,roles=roles))
            def obj(x):return objects[ids[40,x]-1]
            item=obj(a+w//2)
            if case=='all':
                self.assertTrue(item['closedPavingSide'])
                self.assertEqual((item['material'],item['status']),('hard','review'))
            elif case=='island':
                self.assertEqual(item['material'],'shrub')
            else:
                self.assertFalse(item['closedPavingSide'])
                self.assertEqual(item['material'],'unknown')
            if case!='open shore':
                self.assertEqual(obj(a-15)['material'],'water')
            self.assertEqual(obj(b+14)['material'],'lawn')

    @settings(max_examples=32,deadline=None)
    @given(st.integers(7,36),st.integers(2,10),st.booleans(),st.sampled_from([1200,1800,2400,3600]))
    def test_subpixel_noding_cannot_turn_a_ring_fringe_into_mixed_lawn(self,start,width,flip,w):
        # Half-pixel endpoints round to different cells before and after planar noding.
        x=2*start
        ring=box(x+.5001,10,x+2*width+.5001,28)
        if flip:ring['points'].reverse()
        data=dict(width=w,height=42,roles=dict(shrub=[ring],text=[]))
        raw=np.zeros((42,w),'u1')
        draw(raw,[ring])
        line,cut,prepared=cad_cut_network({'shrub':raw},raw.shape,data)
        np.testing.assert_array_equal(raw,line)
        self.assertEqual(raw[17,x],0)
        self.assertEqual(cut[17,x],255)
        self.assertEqual(cut[17,x+1],255)
        self.assertEqual(len(prepared[0]['shrub']),1)
        self.assertTrue((cut>=raw).all())
        _,ids,_,_=partition({'shrub':cut},raw.shape)
        self.assertNotEqual(ids[17,x-2],ids[17,x+width])
        self.assertEqual(ids[17,x],0)
        # A physically present but excluded role may not cut the requested surface.
        blank=np.zeros_like(raw)
        _,unused,_=cad_cut_network({'joint':blank},raw.shape,data)
        self.assertFalse(unused.any())

    @settings(max_examples=35,deadline=None)
    @given(st.integers(27,53),st.integers(31,62),st.booleans(),st.booleans())
    def test_shared_lawn_kerb_never_outvotes_an_independent_paving_perimeter(self,w,h,flip,rot):
        roles=dict(site=[box(1,1,168,168)],lawn=[box(10,10,50,111)],text=[],
                   kerb=[entity('edge',[[50,10],[50,111]])],
                   joint=[entity('pave',[[50,30],[50+w,30],[50+w,30+h],[50,30+h]])])
        def xy(x,y):return [y,x] if rot else [x,y]
        for entities in roles.values():
            for e in entities:
                e['points']=[xy(*p) for p in e['points']]
                if flip:e['points'].reverse()
        ids,objects,_=solve(dict(width=170,height=170,roles=roles))
        def get(x,y):
            a,b=xy(x,y)
            return objects[ids[b,a]-1]
        self.assertEqual(get(30,50)['material'],'lawn')
        tile=get(50+w//2,30+h//2)
        self.assertEqual((tile['material'],tile['status']),('hard','review'))
        self.assertGreater(tile['independentJoints'],0)
        self.assertEqual(tile['sharedGreen'],tile['edgePixels']['lawn'])

    @settings(max_examples=22,deadline=None)
    @given(st.integers(0,25),st.integers(0,16),st.booleans())
    def test_structured_children_precede_broad_green_but_not_buildings(self,dx,dy,flip):
        x=32+dx;y=32+dy
        sport=[entity(i,[[x,y+d],[x+60,y+d]]) for i,d in enumerate((0,2,28,30))]
        sport+=[entity(i+4,[[x+d,y],[x+d,y+30]]) for i,d in enumerate((0,5,55,60))]
        if flip:
            sport.reverse()
            for e in sport:e['points'].reverse()
        rim=[entity('rim1',[[132,55],[132,32],[165,32]]),
             entity('rim2',[[169,34],[169,60],[136,60]])]
        roles=dict(site=[box(1,1,220,142)],lawn=[box(18,22,187,104)],text=[],
                   sport=sport,rim=rim,building=[box(x+10,y+8,x+20,y+18)])
        ids,objects,_=solve(dict(width=222,height=145,roles=roles))
        def get(a,b):return objects[ids[b,a]-1]
        self.assertEqual(get(x+15,y+12)['material'],'building')
        self.assertEqual(get(x+36,y+12)['material'],'court')
        self.assertEqual(get(x+36,y+12)['status'],'review')
        self.assertEqual(get(150,48)['material'],'water')
        self.assertEqual(get(150,48)['status'],'review')
        self.assertEqual(get(150,82)['material'],'lawn')
