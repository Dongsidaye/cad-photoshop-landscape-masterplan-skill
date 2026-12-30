"""A1 gates with synthetic reports, CAD manifests and actual single-page PDFs."""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pikepdf
from hypothesis import given, settings, strategies as st
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import classify_regions as cr
import confirm_layer_plan as cp
import run_photoshop_pipeline as rp
import verify_pdf_alignment as va
import inject_hard_material_pdfs as inject
import filter_master_pdf as pdf_filter


class A1Contracts(unittest.TestCase):
    @given(st.integers(4, 25))
    def test_enclosed_can_be_larger_than_outside(self, inset):
        a = np.zeros((100,100), bool)
        a[inset,inset:-inset] = a[-inset-1,inset:-inset] = True
        a[inset:-inset,inset] = a[inset:-inset,-inset-1] = True
        result = cr.enclosed_mask(a, ndimage, np)
        self.assertTrue(result[50,50])
        self.assertFalse(result[0,0])

    @settings(deadline=None)  # Test geometric closure even on a cold SciPy import.
    @given(st.integers(0, 8))
    def test_repair_requires_an_interior(self, gap):
        a = np.zeros((200,200), bool)
        a[50,50:151] = a[150,50:151] = True
        a[50:151,50] = a[50:151,150] = True
        a[50,95:95+gap] = False
        mask, _, ratio = cr.dashed_site_mask(a, ndimage, np)
        self.assertTrue(mask[100,100] and not mask[0,0] and .1 <= ratio <= .9)
        a[51:] = False
        with self.assertRaises(RuntimeError):
            cr.dashed_site_mask(a, ndimage, np)

    @given(st.integers(0, 2000), st.integers(0,2000), st.booleans())
    def test_only_complete_same_class_reports_allow_resume(self, requested, accepted, bom):
        accepted = min(accepted, requested)
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/'hard.txt'
            self.assertFalse(rp.classification_completed(p))
            p.write_bytes(b'\xff')
            self.assertFalse(rp.classification_completed(p))
            rows = [f'region-{index:04d}={"accepted" if index < accepted else "rejected"};details'
                    for index in range(requested)]
            lines = ['class=hard', f'requested={requested}', *rows, f'accepted={accepted}', 'completed=true']
            def check(items):
                p.write_text('\n'.join(items)+'\n', encoding='utf-8-sig' if bom else 'utf8')
                return rp.classification_completed(p)
            self.assertTrue(check(lines))
            self.assertFalse(rp.classification_completed(p,p.stat().st_mtime+1))
            for bad in (lines[:-1], lines[-1:], ['class=lawn', *lines[1:]], lines+['fatal=error'],
                        [*lines[:2], 'fatal=fail', *lines[2:]], [*lines[:-2], 'accepted=-1', lines[-1]],
                        [*lines[:-2], f'accepted={requested+1}', lines[-1]], [*lines, lines[-1]]):
                self.assertFalse(check(bad), bad)

    @given(st.lists(st.sampled_from(['A','B','C']), max_size=15))
    def test_unique_existing(self, layers):
        self.assertEqual(cp.unique_existing(layers, set('ABC'), 'x'), list(dict.fromkeys(layers)))
        for bad in (layers+['missing'], 'A', [1]):
            with self.assertRaises(SystemExit):
                cp.unique_existing(bad, set('ABC'), 'x')

    @settings(max_examples=10, deadline=None)
    @given(st.binary(min_size=1, max_size=500), st.sampled_from(sorted(cp.PIPELINE_REQUIRED_EXPORTS)))
    def test_dwg_revision_and_mandatory_exports(self, content, role):
        with TemporaryDirectory() as td, redirect_stdout(io.StringIO()):
            d = Path(td)
            dwg = d/'draft.dwg'
            dwg.write_bytes(content)
            m = dict(dwg=str(dwg), frame_layer='f', layers=['f','a'], dwg_sha256=cp.sha256_file(dwg))
            roles = sorted(cp.PIPELINE_REQUIRED_EXPORTS)
            p = dict(m, status='confirmed', base_lineart=dict(layers=['a']),
                     individual_exports=[dict(role=k,enabled=True,layers=['a']) for k in roles])
            (d/'roles').write_text(json.dumps(dict(roles=dict.fromkeys(roles))))
            def confirm():
                (d/'plan').write_text(json.dumps(p))
                (d/'info').write_text(json.dumps(m))
                with patch.object(sys, 'argv', ['confirm','--manifest',str(d/'info'),'--layer-plan',str(d/'plan'),
                                                '--resolved-layers',str(d/'roles'),'--output',str(d/'out')]):
                    cp.main()
            confirm()
            entry = p['individual_exports'][roles.index(role)]
            entry['enabled'] = False
            self.assertRaises(SystemExit, confirm)
            entry['enabled'] = True
            dwg.write_bytes(content + b'!')
            self.assertRaises(SystemExit, confirm)
            m.pop('dwg_sha256')
            p.pop('dwg_sha256')
            self.assertRaises(SystemExit, confirm)

    @settings(max_examples=12, deadline=None)
    @given(st.integers(1,500), st.sampled_from(['CropBox','MediaBox','Rotate']))
    def test_alignment_is_registration_and_page_geometry_not_ink(self, n, field):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            d = Path(tmp)
            def pdf(file, pos, broken=False):
                with pikepdf.Pdf.new() as doc:
                    page = doc.add_blank_page(page_size=(841/25.4*72,594/25.4*72))
                    page.Contents = doc.make_stream(f'{pos} 10 m 20 20 l S'.encode())
                    if broken:
                        page['/'+field] = 90 if field=='Rotate' else [n,0,2340,1600]
                    doc.save(file)
            pdf(d/'master.pdf',0)
            pdf(d/'role.pdf',n)
            roles = {k:dict(pdf=str(d/'role.pdf'),registration_layer='frame',layers=['frame']) for k in ('a','b')}
            def verify():
                (d/'manifest').write_text(json.dumps(roles))
                with patch.object(sys,'argv',['verify','--master',str(d/'master.pdf'),'--semantic-manifest',
                                             str(d/'manifest'),'--output',str(d/'out')]):
                    va.main()
            verify()
            pdf(d/'role.pdf',n,True)
            self.assertRaises(SystemExit, verify)
            pdf(d/'role.pdf',n)
            roles['b'].update(registration_layer='other',layers=['other'])
            self.assertRaises(SystemExit, verify)

    @settings(max_examples=5, deadline=None)
    @given(st.text(alphabet='ABC景观图框', min_size=1, max_size=8))
    def test_physical_hatch_exports_keep_frame(self, frame):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            d=Path(tmp)
            mats = {k:dict(styles=[k]) for k in ('light','medium','dark')}
            for k in mats:
                (d/f'hard_{k}.pdf').write_bytes(b'nonempty')
            (d/'roles').write_text(json.dumps(dict(base=dict(registration_layer=frame,layers=[frame]))))
            (d/'hard').write_text(json.dumps(dict(materials=mats,source_layer='hatch')))
            with patch.object(sys,'argv',['inject','--semantic-manifest',str(d/'roles'),
                                         '--hard-material-manifest',str(d/'hard'),'--pdf-dir',str(d)]):
                inject.main()
            result=json.loads((d/'roles').read_bytes())
            self.assertEqual(len(result),7)
            for item in result.values():
                self.assertIn(frame,item.get('layers',[]))

    @given(st.sets(st.sampled_from(list('ABCD'))))
    def test_optional_content_exact_partition(self, keep):
        with pikepdf.Pdf.new() as pdf:
            groups = [pdf.make_indirect(pikepdf.Dictionary(Name=n)) for n in 'ABC']
            pdf.Root.OCProperties=pikepdf.Dictionary(OCGs=groups,D=pikepdf.Dictionary(AS=[]))
            found, missing=pdf_filter.set_visibility(pdf,keep,pikepdf)
            default=pdf.Root.OCProperties.D
            self.assertEqual(set(found),keep & set('ABC'))
            self.assertEqual({str(a.Name) for a in default.ON},set(found))
            self.assertEqual({str(a.Name) for a in default.OFF},set('ABC')-keep)
            self.assertNotIn('/AS',default)
            self.assertEqual(set(missing),keep-set('ABC'))


if __name__=='__main__':
    unittest.main()
