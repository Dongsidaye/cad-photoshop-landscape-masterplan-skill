"""All outputs are temporary, including mocked host results."""
import io
import re
from urllib.parse import unquote, urlsplit
from contextlib import redirect_stdout
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from hypothesis import given, settings, strategies as st

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'workflow_v3'),str(ROOT/'scripts')]
import workflow
import install_skill
from studio.common import write, hash_file
from studio.project import publish as publish_revision


class Publish(unittest.TestCase):
    @settings(deadline=None)
    @given(st.sampled_from([*install_skill.TARGETS, 'all']))
    def test_installed_reference_links_and_property_modules_resolve(self, agent):
        with TemporaryDirectory() as td, redirect_stdout(io.StringIO()):
            base = Path(td).resolve()
            install_skill.install(base, agent)
            install_skill.install(base, agent, check_only=True)
            locations = (set(install_skill.TARGETS.values()) if agent == 'all'
                         else {install_skill.TARGETS[agent]})
            for location in locations:
                root = base / location / install_skill.NAME
                self.assertTrue((root/'tests/regressions.json').is_file())
                for check in (ROOT/'tests').glob('test_*.py'):
                    self.assertTrue((root/'tests'/check.name).is_file(), check.name)
                for doc in root.rglob('*.md'):
                    for dest in re.findall(r'\]\(([^)]+)\)', doc.read_text('utf-8-sig')):
                        url = urlsplit(dest)
                        if url.scheme or url.netloc or not url.path:
                            continue
                        linked = (doc.parent / unquote(url.path)).resolve()
                        self.assertTrue(linked.is_relative_to(root) and linked.is_file(),
                                        (doc.name, dest))

    @settings(max_examples=12, deadline=None)
    @given(st.sampled_from([5, 32, 33]), st.integers(1, 3), st.sampled_from(['release','competitor','persistent']))
    def test_temporary_windows_lock_never_repeats_the_job_or_replaces_a_competitor(self, code, retries, case):
        with TemporaryDirectory() as td:
            dest = Path(td)/'new'
            rename = Path.rename
            attempts = []
            jobs = []
            def locked(source, target):
                attempts.append(source)
                if len(attempts) <= retries or case == 'persistent':
                    if case == 'competitor' and len(attempts) == retries:
                        dest.mkdir()
                        (dest/'note').write_bytes(b'other')
                    error = PermissionError('in use')
                    error.winerror = code
                    raise error
                return rename(source, target)
            def run_once():
                with publish_revision(dest) as draft:
                    jobs.append(draft)
                    (draft/'note').write_bytes(b'ours')
            with patch.object(Path, 'rename', locked), patch('time.sleep'):
                if case == 'release':
                    run_once()
                    self.assertEqual((dest/'note').read_bytes(), b'ours')
                    self.assertEqual(len(attempts), retries+1)
                elif case == 'competitor':
                    with self.assertRaises(FileExistsError):
                        run_once()
                    self.assertEqual((dest/'note').read_bytes(), b'other')
                    self.assertEqual(len(attempts), retries)
                else:
                    with self.assertRaises(PermissionError):
                        run_once()
                    self.assertLessEqual(len(attempts), 10)
                    self.assertFalse(dest.exists())
            self.assertEqual(len(jobs), 1)
            self.assertFalse(jobs[0].exists())

    @settings(max_examples=6,deadline=None)
    @given(st.permutations(['project','template','swatches']))
    def test_each_job_keeps_its_revision(self,kinds):
        with TemporaryDirectory() as td, redirect_stdout(io.StringIO()):
            root=Path(td)
            jobs=[]
            for kind in kinds:
                src=root/kind
                src.mkdir()
                folder=None
                meta=dict(name=kind)
                if kind=='project':
                    folder=src/'对象工坊/v0003'
                    folder.mkdir(parents=True)
                    write(folder/'seal.json',dict(version=3))
                    meta['inputSeal']=hash_file(folder/'seal.json')
                write(src/'任务.json',meta)
                write(src/'PS会话.json',{})
                jobs.append((src,folder))
            with (patch.object(workflow,'make_view'),
                  patch.object(workflow,'evaluate',return_value=dict(styled=1,effects=1,files={})),
                  patch('studio.audit.verify',return_value=dict(failedChecks=[]))):
                workflow.publish(root/'out',SimpleNamespace(catalog={}),jobs)
            self.assertTrue((root/'out/project/对象工坊/v0003/seal.json').is_file())
            self.assertFalse((root/'out/template/对象工坊').exists())

    @given(st.sampled_from(['..','../copy','C:demo','关闭效果','Stage','关闭门头投影','建筑门头白底','NUL','CON']),
           st.booleans())
    def test_reserved_names(self,name,upper):
        self.assertRaises(ValueError,workflow.safe_name,name.upper() if upper else name)

    @settings(max_examples=8,deadline=None)
    @given(st.sampled_from(list(install_skill.TARGETS)), st.binary(max_size=128))
    def test_conflicts_never_clobber_local_edits(self,agent,content):
        with TemporaryDirectory() as td, redirect_stdout(io.StringIO()):
            d=Path(td)
            location=install_skill.TARGETS[agent]
            skill=d/location/install_skill.NAME
            skill.mkdir(parents=True)
            src=skill/'SKILL.md'
            src.write_bytes(content)
            self.assertRaises(FileExistsError,install_skill.install,d,'all')
            self.assertEqual(src.read_bytes(),content)
            self.assertEqual(list(d.rglob('SKILL.md')),[src])


if __name__=='__main__':
    unittest.main()
