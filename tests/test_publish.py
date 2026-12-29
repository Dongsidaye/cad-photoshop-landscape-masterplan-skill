"""All outputs are temporary, including mocked host results."""
import io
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


class Publish(unittest.TestCase):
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
