"""The console must not depend on saved user preferences or on a pre-existing PDF."""
from pathlib import Path
from itertools import product
from contextlib import redirect_stdout
import io
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import codecs
import os
import subprocess
import sys

from hypothesis import given, settings, strategies as st

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'workflow_v3')]
import _common
import inspect_dwg
import plot_master_pdf as plot
from cad.extract import run_dxfout
from cad import extract as geometry
from cad.console_session import file_prompt
from cad_fixture import file_answer, native_pdf


def plot_path(script):
    commands=script.read_text(encoding='utf-8-sig').splitlines()
    return Path(file_answer(commands[commands.index('_.-PLOT')+17]))


def job(root):
    p=root/'样例 图.dwg'
    p.write_bytes(b'example')
    return (dict(dwg=str(p),frame=[0,0,20,10]),
            SimpleNamespace(device='pdf',plot_style='灰阶.ctb',accoreconsole=None,timeout=30))


def log_prepared(script,ready=True,separated=True):
    script.with_suffix('.console.log').write_text(
        'CADPS_PREPARED\n'*ready+'CADPS_HATCH_ISOLATED\n'*separated,encoding='utf8')


class ConsoleProofs(TestCase):
    @settings(max_examples=32,deadline=None)
    @given(st.lists(st.tuples(st.integers(-999,999),st.sampled_from([None,0,1])),
                    min_size=1,max_size=24))
    def test_frame_bounds_skip_hidden_entities_without_requiring_a_visibility_code(self, seq):
        # Extract the actual group/value used by the bundled AutoLISP guard.
        # Real execution of both rectangles and circles is in native_console.py.
        src=(_common.LISP_DIRECTORY/'inspect_dwg.lsp').read_text('utf8')
        fn=src.split('(defun cpv2-frame-bounds ',1)[1].split('(defun ',1)[0]
        rule=re.search(r'\(if\s+\(not\s+\(equal\s+\(cdr\s+\(assoc\s+(\d+)\s+data\)\)\s+(\d+)\)\)\s+\(setq bounds \(cpv2-frame-entity data bounds\)\)\)',fn)
        self.assertIsNotNone(rule)
        self.assertEqual(fn.count('cpv2-frame-entity'),1)
        self.assertNotIn('cpv2-update-point',fn)
        code,hidden=map(int,rule.groups())
        objects=[{10:x,62:1,**({60:v} if v is not None else {})} for x,v in seq]
        kept=[r[10] for r in objects if r.get(code)!=hidden]
        self.assertEqual(kept,[x for x,v in seq if v!=1])

    def test_a_nonempty_file_is_not_a_layer_isolation_receipt(self):
        from itertools import product
        with TemporaryDirectory() as td:
            root=Path(td)
            manifest,args=job(root)
            target=root/'drawing.pdf'
            for split,prepared,isolated in product((False,True),repeat=3):
                target.write_bytes(b'kept')
                def simulate(src,script,*_):
                    plot_path(script).write_bytes(native_pdf())
                    log_prepared(script,prepared,isolated)
                spec=plot.HatchIsolation('P','F',('s',)) if split else None
                valid=prepared and (not split or isolated)
                with patch.object(plot,'run_accoreconsole',simulate):
                    if valid:
                        plot.plot_pdf(manifest,target,args,spec)
                    else:
                        with self.assertRaises(RuntimeError):
                            plot.plot_pdf(manifest,target,args,spec)
                self.assertEqual(target.read_bytes(),native_pdf() if valid else b'kept')

    @settings(max_examples=15,deadline=None)
    @given(st.sampled_from(['','CADPS_PREPARED','CADPS_HATCH_ISOLATED','both']),
           st.booleans(),st.binary(min_size=1,max_size=32))
    def test_isolation_receipts_must_be_complete_for_the_requested_plot(self,marker,split,data):
        with TemporaryDirectory() as td:
            root=Path(td)
            manifest,args=job(root)
            target=root/'result.pdf'
            spec=plot.HatchIsolation('road','F',('grey',)) if split else None
            def callback(src,script,*_):
                plot_path(script).write_bytes(native_pdf(('F','road'),data))
                log_prepared(script,marker in ('CADPS_PREPARED','both'),marker in ('CADPS_HATCH_ISOLATED','both'))
                with script.with_suffix('.console.log').open('a',encoding='utf8') as log:
                    log.write('partial CADPS_PREPARED\nCADPS_HATCH_ISOLATED ...\n')
            allowed=(marker=='both' or (not split and marker=='CADPS_PREPARED'))
            with patch.object(plot,'run_accoreconsole',callback):
                if allowed:
                    plot.plot_pdf(manifest,target,args,spec)
                    self.assertEqual(target.read_bytes(),native_pdf(('F','road'),data))
                else:
                    with self.assertRaises(RuntimeError):
                        plot.plot_pdf(manifest,target,args,spec)
                    self.assertFalse(target.exists())

    @settings(deadline=None,max_examples=6)
    @given(st.text(alphabet='01绘框AZ',min_size=1,max_size=8))
    def test_model_view_is_prepared_before_counting_registered_objects(self, name):
        # A successful host exit with zero selection is not evidence of an
        # empty layer if the object was outside the saved view.
        with TemporaryDirectory() as td:
            root=Path(td)
            manifest,_=job(root)
            argv=['inspect','--dwg',manifest['dwg'],'--output',str(root/'info.json'),'--frame-layer',name]
            with patch.object(sys,'argv',argv),patch.object(inspect_dwg,'run_accoreconsole') as call:
                with self.assertRaisesRegex(RuntimeError,'did not create'):
                    inspect_dwg.main()
            commands=call.call_args.args[1].read_text('utf-8-sig').splitlines()
            start=commands.index('TILEMODE')
            self.assertEqual(commands[start:start+6],['TILEMODE','1','_.UCS','_World','_.PLAN','_World'])
            self.assertLess(start, next(i for i,s in enumerate(commands) if s.startswith('(cpv2-inspect ')))
            lisp=(_common.LISP_DIRECTORY/'inspect_dwg.lsp').read_text('utf8')
            fn=lisp[lisp.index('(defun cpv2-inspect '):]
            bound,zoom,rebuild,count=map(fn.index,('(cpv2-frame-bounds ', '(command "_.ZOOM" "_W"',
                                               '(command "_.REGEN")','(cpv2-layer-frame-count '))
            self.assertTrue(bound < zoom < rebuild < count)

    def test_saved_view_can_hide_every_interior_entity(self):
        # Exhaust a scalar viewport model with an inclusive crossing box.
        # A 0.95 zoom encloses all candidate centres even when the prior
        # viewport misses the whole parcel. Off-frame centres stay excluded.
        from itertools import product
        lost=0
        for left,width,old,x in product((-2,0,3),range(1,7),range(-6,9),range(-5,13)):
            in_frame=left<=x<=left+width
            visible=old<=x<=old+2
            after=38*left-width<=38*x<=38*(left+width)+width
            self.assertEqual(in_frame and after,in_frame)
            lost+=int(in_frame and not visible)
        self.assertGreater(lost,0)

    @settings(deadline=None,max_examples=12)
    @given(st.sampled_from(['图框','灌木 2','école','庭院']),st.booleans())
    def test_unicode_scripts_carry_an_unambiguous_header(self, name, audit):
        with TemporaryDirectory() as td:
            base=Path(td)/name
            base.mkdir()
            manifest,args=job(base)
            output=base/'主图.pdf'
            def assert_text(script):
                raw=script.read_bytes()
                self.assertTrue(raw.startswith(codecs.BOM_UTF8))
                self.assertIn(name,raw.decode('utf-8-sig'))
            def simulated(src,script,*_):
                assert_text(script)
                log_prepared(script)
                plot_path(script).write_bytes(native_pdf())
            with patch.object(plot,'run_accoreconsole',simulated):
                plot.plot_pdf(manifest,output,args)
            argv=['inspect','--dwg',manifest['dwg'],'--output',str(base/'info.json'),'--frame-layer',name]
            with patch.object(sys,'argv',argv),patch.object(inspect_dwg,'run_accoreconsole') as call:
                with self.assertRaisesRegex(RuntimeError,'did not create'):
                    inspect_dwg.main()
                assert_text(call.call_args.args[1])
            with patch.object(subprocess,'run',return_value=SimpleNamespace(returncode=0)):
                run_dxfout('fake',base,1,audit)
            assert_text(base/'export.scr')

    def test_unmarked_utf8_gives_a_different_directory_on_a_legacy_decoder(self):
        path='G:/工作区/彩平/图层'
        b=path.encode('utf8')
        self.assertNotEqual(b.decode('cp936',errors='replace'),path)
        self.assertEqual((codecs.BOM_UTF8+b).decode('utf-8-sig'),path)

    @settings(deadline=None,max_examples=6)
    @given(st.sampled_from(['ok','failed','timeout']),st.booleans())
    def test_each_console_session_has_a_separate_profile(self, outcome, v3):
        with TemporaryDirectory() as td:
            root=Path(td)
            source=root/'source.dwg'
            source.write_bytes(b'synthetic')
            scr=root/'input.scr'
            scr.write_text('_.QUIT\n',encoding='utf-8-sig')
            identities,homes=[],[]
            def simulate(argv,**kwargs):
                index=argv.index('/isolate')
                user,home=argv[index+1:index+3]
                self.assertTrue(user)
                self.assertTrue(Path(home).is_dir())
                self.assertNotEqual(Path(home),root)
                identities.append(user)
                homes.append(Path(home))
                if outcome=='timeout':
                    raise subprocess.TimeoutExpired(argv,1)
                return subprocess.CompletedProcess(argv,int(outcome=='failed'),b'',b'')
            def launch():
                if v3:
                    return run_dxfout('fake',root,1)
                _common.run_accoreconsole(source,scr,None,1)
            with patch.object(subprocess,'run',simulate),patch.object(_common,'accoreconsole_path',return_value='fake'):
                for _ in range(2):
                    if outcome=='timeout':
                        with self.assertRaises(subprocess.TimeoutExpired):
                            launch()
                    elif outcome=='failed' and not v3:
                        with self.assertRaises(RuntimeError):
                            launch()
                    else:
                        launch()
            self.assertEqual(len(set(identities)),2)
            self.assertEqual(len(set(homes)),2)
            self.assertTrue(all(not h.exists() for h in homes))
            self.assertEqual(source.read_bytes(),b'synthetic')

    def test_helper_loads_are_bracketed_by_setting_save_and_restore(self):
        for names in [('inspect_dwg.lsp',),('prepare_plot.lsp',),('prepare_plot.lsp','plot_hard_hatches.lsp')]:
            code=_common.bundled_lisp_commands(*names)
            self.assertEqual(code[0],'(setq cpv2-prior-trust (getvar "TRUSTEDPATHS"))')
            self.assertEqual(code[-1],'(setvar "TRUSTEDPATHS" cpv2-prior-trust)')
            self.assertEqual([Path(s.split('"')[1]).name for s in code[2:-1]],list(names))
            self.assertNotIn('SECURELOAD','\n'.join(code))

    @settings(max_examples=16,deadline=None)
    @given(st.sampled_from(('none','touch','partial','empty','same','new','competitor')),st.booleans())
    def test_native_plot_has_an_isolated_output_and_preserves_prior_revision(self,action,hatch):
        with TemporaryDirectory() as td:
            root=Path(td).resolve()
            manifest,args=job(root)
            path=root/'native.pdf'
            old=native_pdf(('frame','P'),b'old')
            new=native_pdf(('frame','P'),b'new')
            path.write_bytes(old)
            stamp=path.stat().st_mtime_ns
            isolate=plot.HatchIsolation('P','frame',('a',)) if hatch else None
            outputs=[]
            def run(_dwg,script,*_):
                log_prepared(script)
                candidate=plot_path(script)
                outputs.append(candidate)
                self.assertFalse(candidate.exists())
                self.assertNotEqual(candidate,path)
                self.assertEqual(path.read_bytes(),old)
                if action=='partial':
                    candidate.write_bytes(b'half')
                    raise RuntimeError('host failed')
                if action=='touch':
                    os.utime(path,ns=(stamp,stamp+10**10))
                if action=='competitor':
                    path.write_bytes(b'someone else')
                if action not in ('none','touch'):
                    candidate.write_bytes(dict(empty=b'',same=old).get(action,new))
                    os.utime(candidate,ns=(stamp,stamp))
            with patch.object(plot,'run_accoreconsole',run):
                if action in ('same','new'):
                    plot.plot_pdf(manifest,path,args,isolate)
                else:
                    with self.assertRaises(RuntimeError):
                        plot.plot_pdf(manifest,path,args,isolate)
            self.assertEqual(path.read_bytes(),dict(new=new,competitor=b'someone else').get(action,old))
            self.assertEqual(len(outputs),1)
            self.assertFalse(outputs[0].exists())
            self.assertEqual(Path(manifest['dwg']).read_bytes(),b'example')

    @settings(max_examples=14,deadline=None)
    @given(st.text(alphabet='测绘 项目abc012',min_size=1,max_size=14),st.booleans())
    def test_path_with_spaces_is_a_single_file_answer(self, component, audit):
        with TemporaryDirectory() as td:
            root=Path(td)/('工作 '+component+' 区')
            root.mkdir()
            with patch.object(subprocess,'run',return_value=SimpleNamespace(returncode=0)):
                out,_=run_dxfout('fake',root,1,audit)
            lines=(root/'export.scr').read_text('utf-8-sig').splitlines()
            self.assertEqual(file_answer(lines[lines.index('_.DXFOUT')+1]),out.as_posix())
            manifest,args=job(root)
            def run(_src,script,*_):
                dest=plot_path(script)
                self.assertEqual(dest.parent.parent,root.resolve())
                log_prepared(script)
                dest.write_bytes(native_pdf())
            with patch.object(plot,'run_accoreconsole',run):
                plot.plot_pdf(manifest,root/'套 图.pdf',args)
            self.assertEqual((root/'套 图.pdf').read_bytes(),native_pdf())

    def test_path_lexing_counterexample(self):
        path='D:/设计 工作/场地 图.dxf'
        tokens=lambda value:re.findall(r'"[^"]*"|\S+',value)
        self.assertEqual(len(tokens(path)),3)
        self.assertEqual(tokens(file_prompt(path)),['"'+path+'"'])
        for char in ('\r','\n','"','\0','\u2028'):
            with self.assertRaises(ValueError):
                file_prompt(path+char+'b')

    @settings(max_examples=18,deadline=None)
    @given(st.sampled_from(['same','link','separate']),st.binary(min_size=1,max_size=60))
    def test_inspection_output_cannot_alias_the_drawing(self,mode,data):
        with TemporaryDirectory() as td:
            root=Path(td)
            source=root/'x.dwg'
            source.write_bytes(data)
            out=source if mode=='same' else root/'result.json'
            if mode=='link':
                os.link(source,out)
            argv=['inspect','--dwg',str(source),'--output',str(out)]
            with patch.object(sys,'argv',argv),patch.object(inspect_dwg,'run_accoreconsole') as call:
                if mode=='separate':
                    with self.assertRaisesRegex(RuntimeError,'did not create'):
                        inspect_dwg.main()
                    call.assert_called_once()
                else:
                    with self.assertRaisesRegex(ValueError,'separate'):
                        inspect_dwg.main()
                    call.assert_not_called()
            self.assertEqual(source.read_bytes(),data)

    def test_different_names_can_refer_to_the_same_file(self):
        with TemporaryDirectory() as td:
            a,b=Path(td)/'input.dwg',Path(td)/'manifest.json'
            a.write_bytes(b'fixture')
            os.link(a,b)
            self.assertNotEqual(a.resolve(),b.resolve())
            self.assertTrue(a.samefile(b))

    @settings(max_examples=22,deadline=None)
    @given(st.integers(1,5),st.integers(0,4),st.sampled_from(['valid','short','more','extra','truncated']))
    def test_only_complete_inspections_replace_the_previous_manifest(self,n,h,mode):
        with TemporaryDirectory() as td,redirect_stdout(io.StringIO()):
            root=Path(td)
            manifest,_=job(root)
            out=root/'inspection.json'
            out.write_bytes(b'previous')
            lines=['FRAME\t0\t0\t8\t8']+[f'LAYER\tL{i}\t0\t1\t4\t3' for i in range(n)]
            lines+=['HATCH\tL0\tANSI31\t0\t1']*h
            lines+=[f'END\t{n+int(mode=="more")}\t{h}']
            if mode=='short':lines.pop(1)
            if mode=='extra':lines.append(lines[-1])
            if mode=='truncated':lines.pop()
            def simulated(_src,script,*_):
                target=re.search(r'\(cpv2-inspect "([^"]+)"',script.read_text('utf-8-sig'))[1]
                Path(target).write_text('\n'.join(lines)+'\n',encoding='utf8')
            argv=['inspect','--dwg',manifest['dwg'],'--output',str(out)]
            with patch.object(sys,'argv',argv),patch.object(inspect_dwg,'run_accoreconsole',simulated):
                if mode=='valid':
                    inspect_dwg.main()
                    self.assertNotEqual(out.read_bytes(),b'previous')
                else:
                    with self.assertRaisesRegex(RuntimeError,'Incomplete'):
                        inspect_dwg.main()
                    self.assertEqual(out.read_bytes(),b'previous')

    def test_inspection_trailer_excludes_strict_prefixes(self):
        import z3 as z
        layers,hatches,dl,dh=z.Ints('layers hatches missing_layers missing_hatches')
        s=z.Solver()
        s.add(layers>0,hatches>=0,dl>=0,dh>=0,dl<=layers,dh<=hatches,dl+dh>0)
        self.assertEqual(s.check(),z.sat)
        # Even if the original footer survived, deleting any record is detectable.
        s.add(2+(layers-dl)+(hatches-dh)==2+layers+hatches)
        self.assertEqual(s.check(),z.unsat)

    @settings(max_examples=12,deadline=None)
    @given(st.sampled_from(('source','prepared','direct','unchanged')),st.integers(51,220))
    def test_geometry_checks_both_inputs_before_replacing_prior_output(self,mode,width):
        with TemporaryDirectory() as td:
            root=Path(td)
            dxf=root/'drawing.dxf'
            doc=geometry.ezdxf.new('R2013')
            doc.modelspace().add_lwpolyline([(0,0),(80,0),(80,60),(0,60)],close=True,dxfattribs={'layer':'FRAME'})
            doc.saveas(dxf)
            source=root/'drawing.dwg'
            source.write_bytes(b'dwg fixture')
            out=root/'geometry.json'
            out.write_bytes(b'previous')
            read=geometry.ezdxf.readfile
            def during_read(path):
                parsed=read(path)
                if mode!='unchanged':
                    (source if mode=='source' else dxf).write_bytes(b'changed')
                return parsed
            with patch.object(geometry.ezdxf,'readfile',during_read):
                if mode=='unchanged':
                    geometry.extract(source,out,width,'FRAME',prepared=dxf)
                    self.assertNotEqual(out.read_bytes(),b'previous')
                else:
                    with self.assertRaisesRegex(ValueError,'Source changed'):
                        if mode=='direct':geometry.extract(dxf,out,width,'FRAME')
                        else:geometry.extract(source,out,width,'FRAME',prepared=dxf)
                    self.assertEqual(out.read_bytes(),b'previous')
            self.assertEqual(list(root.glob('*.tmp')),[])

    def test_final_revision_check_is_before_geometry_commit(self):
        for unchanged in product((False,True),repeat=2):
            with TemporaryDirectory() as td:
                root=Path(td)
                paths=[root/'a',root/'b']
                for p in paths:p.write_bytes(b'old')
                versions=[(p,geometry.sha256(p)) for p in paths]
                out=root/'result'
                out.write_bytes(b'old')
                def stream():
                    yield {'x':2}
                    for p,ok in zip(paths,unchanged):
                        if not ok:p.write_bytes(b'next')
                if all(unchanged):
                    geometry.write_json(out,{'a':1},stream(),{}, {},versions)
                    self.assertNotEqual(out.read_bytes(),b'old')
                else:
                    with self.assertRaises(ValueError):
                        geometry.write_json(out,{'a':1},stream(),{}, {},versions)
                    self.assertEqual(out.read_bytes(),b'old')

    @settings(deadline=None,max_examples=24)
    @given(st.sampled_from(['flat','bad','empty','missing','extra','valid','size','multipage','scaled']),
           st.booleans(),st.binary(min_size=1,max_size=25))
    def test_malformed_or_unlayered_pdf_never_replaces_native_layers(self,state,split,data):
        with TemporaryDirectory() as td:
            root=Path(td)
            manifest,args=job(root)
            manifest['frame_layer']='F'
            spec=plot.HatchIsolation('P','F',('A',)) if split else None
            target=root/'out.pdf'
            target.write_bytes(b'previous')
            layers={'flat':(),'missing':('P',),'extra':('F','P','X')}.get(state,('F','P'))
            value=data if state=='bad' else native_pdf(layers,data,
                  size=(612,792) if state=='size' else (2384,1684),
                  pages=2 if state=='multipage' else 1,blank=state=='empty',
                  user_unit=2 if state=='scaled' else 1)
            def console(_src,script,*_):
                log_prepared(script)
                plot_path(script).write_bytes(value)
            accepted=state=='valid' or (state=='extra' and not split)
            with patch.object(plot,'run_accoreconsole',console):
                if accepted:plot.plot_pdf(manifest,target,args,spec)
                else:
                    with self.assertRaisesRegex(RuntimeError,'Invalid native layered PDF'):
                        plot.plot_pdf(manifest,target,args,spec)
            self.assertEqual(target.read_bytes(),value if accepted else b'previous')

    def test_layer_set_and_page_size_must_both_match_the_plot(self):
        with TemporaryDirectory() as td:
            out=Path(td)/'page.pdf'
            for frame,paving,other,split,correct_size in product((False,True),repeat=5):
                names=tuple(n for n,used in zip(('F','P','X'),(frame,paving,other)) if used)
                out.write_bytes(native_pdf(names,size=(1684,2384) if correct_size else (1000,1800)))
                spec=plot.HatchIsolation('P','F',('A',)) if split else None
                ok=frame and correct_size and (not split or (paving and not other))
                if ok:plot.validate_native_pdf(out,'F',spec)
                else:
                    with self.assertRaises(RuntimeError):
                        plot.validate_native_pdf(out,'F',spec)

    @settings(max_examples=10,deadline=None)
    @given(st.booleans(),st.binary(min_size=2,max_size=30))
    def test_two_native_publishers_cannot_pass_the_check_together(self, prior, payload):
        with TemporaryDirectory() as td:
            root=Path(td)
            target=root/'out.pdf'
            if prior:target.write_bytes(b'v')
            old=plot._revision(target)
            with plot._publish_slot(target,old):
                with self.assertRaisesRegex(RuntimeError,'already in progress'):
                    with plot._publish_slot(target,old):
                        self.fail('second writer entered')
                target.write_bytes(payload)
            with self.assertRaisesRegex(RuntimeError,'destination changed'):
                with plot._publish_slot(target,old):
                    self.fail('late writer entered')
            self.assertEqual(target.read_bytes(),payload)
            self.assertFalse(target.with_suffix('.plot.lock').exists())

    def test_exception_does_not_abandon_the_publication_slot(self):
        for exists,abort in product((False,True),repeat=2):
            with TemporaryDirectory() as td:
                out=Path(td)/'result.pdf'
                if exists:out.write_bytes(b'prev')
                version=plot._revision(out)
                try:
                    with plot._publish_slot(out,version):
                        if abort:raise OSError('interrupted')
                except OSError:
                    self.assertTrue(abort)
                with plot._publish_slot(out,version):
                    self.assertEqual(plot._revision(out),version)

    @settings(max_examples=18,deadline=None)
    @given(st.integers(-500,500),st.integers(-500,500),st.integers(1,250),st.integers(1,250))
    def test_scope_for_hatch_evidence_uses_the_same_model_window(self,x,y,w,h):
        spec=plot.HatchIsolation('P#1','F',('style',))
        command=spec.command([x,y,x+w,y+h])
        self.assertTrue(command.endswith(f"'({x} {y}) '({x+w} {y+h}))"))
        for bad in ([x,y,x,y+h],[x,y,x+w,y-1],[x,True,x+w,y+h],[x,y,float('inf'),y+h]):
            with self.assertRaises(ValueError):
                spec.command(bad)
        inspect=(_common.LISP_DIRECTORY/'inspect_dwg.lsp').read_text('utf8')
        plotter=(_common.LISP_DIRECTORY/'plot_hard_hatches.lsp').read_text('utf8')
        self.assertIn('(ssget "_X" (cpv2-model-filter layer-name))',inspect)
        self.assertIn('(cons 410 "Model")',inspect)
        self.assertIn('(ssget "_C" (list (car bounds)',inspect)
        self.assertIn('(410 . "Model")',inspect)
        self.assertIn('(ssget "_C" p1 p2 \'((410 . "Model")))',plotter)
        for src in (inspect,plotter):
            self.assertGreater(src.count('(ssname '),0)
            self.assertEqual(src.count('(ssname '),src.count('(ssname ss (float index))'))

    def test_layout_or_off_frame_style_is_not_site_evidence(self):
        import z3 as z
        # A one-dimensional projection is sufficient to disprove an all-drawing
        # style query. A real crossing on both axes still needs native selection.
        model,hatch=z.Bools('model hatch')
        left,right,a,b=z.Reals('left right a b')
        chosen=z.And(model,hatch,a<=right,b>=left)
        s=z.Solver()
        s.add(a<=b,left<right,hatch)
        self.assertEqual(s.check(),z.sat)
        for outside in (z.Not(model),b<left,a>right):
            self.assertEqual(s.check(outside),z.sat)
            self.assertEqual(s.check(outside,chosen),z.unsat)
        self.assertEqual(s.check(chosen),z.sat)
