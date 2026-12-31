"""Synthetic CAD evidence, host I/O substitutes and generated Photoshop jobs."""
import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from PIL import Image
from hypothesis import given, settings, strategies as st

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import _common
import classify_regions
import resolve_hard_materials
import resolve_layers
import run_pipeline
import run_photoshop_pipeline as ps
import inspect_dwg
import plot_master_pdf as plot
import plot_hard_material_pdfs as hard_plot
from cad_fixture import native_pdf


class Cad(unittest.TestCase):
    @given(st.binary(min_size=1,max_size=600),st.booleans())
    @settings(max_examples=12,deadline=None)
    def test_console_only_operates_on_working_copy(self,content,failed):
        with TemporaryDirectory() as td:
            source=Path(td).resolve()/'sketch.dwg'
            source.write_bytes(content)
            def run(cmd,**kwargs):
                path=Path(cmd[cmd.index('/i')+1])
                self.assertNotEqual(source,path)
                self.assertEqual(source.parent,path.parent)
                self.assertEqual(path.read_bytes(),content)
                path.write_bytes(b'changed')
                return subprocess.CompletedProcess(cmd,int(failed),b'status',b'')
            with patch.object(_common,'accoreconsole_path',return_value='fake'),patch.object(subprocess,'run',run):
                args=(source,source.with_suffix('.scr'),None,1)
                if failed:self.assertRaises(RuntimeError,_common.run_accoreconsole,*args)
                else:_common.run_accoreconsole(*args)
            self.assertEqual(source.read_bytes(),content)
            self.assertEqual(list(source.parent.glob('*.dwg')),[source])

    @given(st.booleans(),st.sampled_from(['0-建筑信息','建筑信息新']))
    def test_first_floor_exact_or_explicit_alias(self,canonical,alias):
        spec=json.loads((ROOT/'assets/default-config.json').read_bytes())['roles']['building_first_floor']
        available=[alias,'建筑说明']+(['0-建筑首层'] if canonical else [])
        self.assertEqual(resolve_layers.resolve_role(available,spec),(['0-建筑首层' if canonical else alias],[]))

    @settings(max_examples=6,deadline=None)
    @given(st.permutations(['light','medium','dark']))
    def test_hatches_must_have_one_explicit_owner(self,order):
        with TemporaryDirectory() as td,redirect_stdout(io.StringIO()):
            d=Path(td)
            hs=[dict(layer='H',pattern=name,solid=0,style=i) for i,name in enumerate(order)]
            (d/'manifest').write_text(json.dumps(dict(hatches=hs)))
            cfg=dict(source_layer='h',**{name:dict(patterns=[name],color='#ffffff',reference_style=name) for name in order})
            def resolve():
                (d/'config').write_text(json.dumps(dict(hard_materials=cfg)))
                with patch.object(sys,'argv',['resolve','--manifest',str(d/'manifest'),'--config',str(d/'config'),'--output',str(d/'out')]):
                    resolve_hard_materials.main()
            resolve()
            result=json.loads((d/'out').read_bytes())['materials']
            for h in hs:
                self.assertEqual(result[h['pattern']]['styles'],[resolve_hard_materials.style_key(h)])
            cfg['light']['patterns'].append('dark')
            self.assertRaises(RuntimeError,resolve)
            cfg['light']['patterns']=[]
            self.assertRaises(RuntimeError,resolve)

    @settings(max_examples=12,deadline=None)
    @given(st.integers(3,10),st.sampled_from([75,150,300,600]))
    def test_semantic_precedence_and_registration(self,inset,dpi):
        with TemporaryDirectory() as td,redirect_stdout(io.StringIO()):
            d=Path(td)
            a=np.full((70,180),255,'uint8')
            a[0,0]=a[-1,-1]=0
            a[10:61,10:171:40]=0
            a[10:61:50,10:171]=0
            roles={}
            def put(key,arr):
                path=d/(key+'.png')
                Image.fromarray(arr).save(path)
                roles[key]=dict(png=str(path))
            put('select_all',a)
            for i,k in enumerate(['lawn','shrub','runway','hard']):
                ink=np.full_like(a,255)
                left=10+i*40
                ink[10+inset:61-inset,left+inset:left+41-inset]=0
                if k=='hard':ink[20:50,100:120]=0  # shared evidence in runway
                put('evidence_'+k,ink)
                if k in ('lawn','shrub'):put('evidence_'+k+'_pattern',ink)
            (d/'manifest').write_text(json.dumps(dict(roles=roles,dpi=dpi,size=[180,70])))
            with patch.object(sys,'argv',['classify','--raster-manifest',str(d/'manifest'),'--config',str(ROOT/'assets/default-config.json'),
                                          '--output',str(d/'out'),'--preview',str(d/'preview.png')]):
                classify_regions.main()
            result=json.loads((d/'out').read_bytes())
            self.assertEqual(result['region_count'],4)
            for i,k in enumerate(['lawn','shrub','runway','hard']):
                (r,)=result['classes'][k]['regions']
                x,y=[int(v/result['scale']) for v in r['seed_600dpi']]
                self.assertTrue(10+40*i<x<50+40*i and 10<y<60 and a[y,x]==255)

    @settings(max_examples=4,deadline=None)
    @given(st.booleans(),st.integers(0,200))
    def test_render_all_classes_once_per_job(self,with_styles,n):
        with TemporaryDirectory() as td,redirect_stdout(io.StringIO()):
            d=Path(td)
            for f in ('layer-plan','dwg-manifest'):
                (d/(f+'.json')).write_text('{}')
            names=_common.CLASSES
            job=dict(colors={k:'#445566' for k in names},class_reports_dir=td,workspace_psd=str(d/'doc.psd'),pdfs={})
            (d/'photoshop-job.json').write_text(json.dumps(job))
            argv=['prepare','--dwg','synthetic.dwg','--output-dir',td,'--confirm-layer-plan']
            if with_styles:argv+=['--reference-psd','ref.psd']
            for revision in (n,n+1):
                classes={k:dict(regions=[dict(id=str(revision))]) for k in names}
                (d/'region-classification.json').write_text(json.dumps(dict(classes=classes)))
                with patch.object(sys,'argv',argv),patch.object(run_pipeline,'run'):
                    run_pipeline.main()
                self.assertEqual(len(list(d.glob('*.jsx'))),18+with_styles)
                for k in names:
                    text=(d/f'photoshop-apply-{k}.jsx').read_text('utf8')
                    self.assertNotIn('__SHARED_JSX_',text)
                    spec=json.loads(text.split('var spec = ',1)[1].split(';\n',1)[0])
                    self.assertEqual(spec['regions'],classes[k]['regions'])
                    self.assertIsNone(spec['textureLayer'])
                    self.assertEqual(spec['className'],k)

    @settings(max_examples=6,deadline=None)
    @given(st.booleans(),st.integers(1,10))
    def test_timeout_never_resubmits(self,fatal,seconds):
        with TemporaryDirectory() as td:
            d=Path(td)
            marker=d/'done'
            marker.write_text('stale')
            class Session:
                calls=0
                def execute(self,*args,**kwargs):
                    self.calls+=1
                    if marker.exists():raise AssertionError('old marker survived')
                    marker.write_text('fatal=render' if fatal else 'ok')
                    raise TimeoutError()
            session=Session()
            args=(session,d/'job.jsx',marker,seconds)
            if fatal:self.assertRaises(RuntimeError,ps.submit,*args)
            else:ps.submit(*args)
            self.assertEqual(session.calls,1)

    @settings(max_examples=6,deadline=None)
    @given(st.integers(10,999),st.integers(10,999))
    def test_native_plots_use_same_window_and_reject_stale_pdf(self,w,h):
        with TemporaryDirectory() as td,redirect_stdout(io.StringIO()):
            d=Path(td).resolve()
            src=d/'draft.dwg'
            src.write_bytes(b'fixture')
            manifest=dict(dwg=str(src),dwg_sha256=_common.sha256_file(src),frame=[1,2,w,h],frame_layer='F')
            (d/'drawing.json').write_text(json.dumps(manifest))
            hard=dict(source_layer='P', materials={k:dict(styles=[k]) for k in ('light','medium','dark')})
            (d/'hard.json').write_text(json.dumps(hard))
            master=['plot','--manifest',str(d/'drawing.json'),'--output',str(d/'master.pdf')]
            hatch=master[:3]+['--output-dir',str(d),'--hard-material-manifest',str(d/'hard.json')]
            jobs=[]
            def fake(source,script,*args):
                script.with_suffix('.console.log').write_text('CADPS_PREPARED\nCADPS_HATCH_ISOLATED\n')
                lines=script.read_text('utf8').splitlines()
                jobs.append(lines[lines.index('_.-PLOT'):lines.index('_.-PLOT')+17])
                script.with_suffix('').with_suffix('.pdf').write_bytes(native_pdf())
            with patch.object(plot,'run_accoreconsole',fake),patch.object(sys,'argv',master):
                plot.main()
            with patch.object(plot,'run_accoreconsole',fake),patch.object(sys,'argv',hatch):
                hard_plot.main()
            self.assertEqual(len(jobs),4)
            for args in jobs:
                self.assertEqual(args,jobs[0])
                self.assertEqual(args[9:11],['1,2',f'{w},{h}'])
                self.assertEqual(args[15],'N')
            with patch.object(plot,'run_accoreconsole'),patch.object(sys,'argv',master):
                self.assertRaises(RuntimeError,plot.main)

    def test_inspection_cannot_reuse_previous_manifest(self):
        with TemporaryDirectory() as td,redirect_stdout(io.StringIO()):
            d=Path(td)
            temp=d/'.cad-inspect'
            temp.mkdir()
            (temp/'manifest.tsv').write_text('FRAME\t1\t1\t20\t50\n')
            (d/'draft.dwg').write_bytes(b'new')
            argv=['inspect','--dwg',str(d/'draft.dwg'),'--output',str(d/'out')]
            with patch.object(sys,'argv',argv),patch.object(inspect_dwg,'run_accoreconsole'):
                self.assertRaises(RuntimeError,inspect_dwg.main)
            self.assertFalse((d/'out').exists())


if __name__=='__main__':
    unittest.main()
