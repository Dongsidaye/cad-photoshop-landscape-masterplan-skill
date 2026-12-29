"""Offline tests, built only from synthetic inputs."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import numpy as np
from continuity import build_cad, inherit, erase_area
from studio.audit import verify
from studio.common import CODES, load
from checks import check_map


class TestWorkflow(unittest.TestCase):
    def test_inherit_from_borders(self):
        region = dict(index=1, pixels=150, id='void', role='opening', name='外廊',
                      status='review', material='terrace', neighbors={'a':5,'b':6,'c':8})
        rows = [region,dict(id='a',material='lawn'),dict(id='b',material='lawn'),
                dict(id='c',material='hard')]
        self.assertEqual(inherit(rows)[1]['material'], 'lawn')
        region['neighbors']['c']=11
        self.assertEqual(inherit(rows),{})
        region['neighbors']['c']=15
        self.assertEqual(inherit(rows)[1]['material'],'hard')
        region['edited']=True
        self.assertEqual(inherit(rows),{})
        region.update(edited=False, status='accepted')
        self.assertEqual(inherit(rows),{})

    def test_keep_real_openings(self):
        for name in ('采光天窗','采光井','休息平台'):
            rows=[dict(index=1, id='a', role='opening', material='terrace', status='review',
                       name=name, neighbors={'b':40}),dict(id='b',material='lawn')]
            self.assertFalse(inherit(rows))

    def test_preserve_walls(self):
        labels=np.ones((25,25),np.uint16)
        labels[6:19,6:19]=2
        codes=np.full(labels.shape,CODES['lawn'],np.uint8)
        codes[labels==2]=CODES['terrace']
        codes[:,5]=CODES['wall']
        mask=erase_area(labels,codes,{2: {}})
        self.assertFalse(mask[:,5:7].any())
        self.assertTrue(mask[12,21])
        self.assertFalse(mask[12,22])

    def test_road_detour_outside_clip_is_invalid(self):
        a=np.full((15,20),CODES['hard'],np.uint8)
        rules=dict(height=15,width=20,
                   checks=[dict(name='road',points=[[4,8]],materials=['hard'])],
                   routes=[dict(name='road',clip=[1,5,19,10],points=[[4,8],[16,8]])])
        self.assertTrue(check_map(a,rules)['passed'])
        a[5:10,9]=CODES['shrub']
        self.assertEqual(check_map(a,rules)['brokenRoutes'],['road'])

    def test_void_layer_ignored_at_ingest(self):
        import ezdxf
        with TemporaryDirectory() as tmp:
            source=Path(tmp)/'demo.dxf'
            d=ezdxf.new('R2013')
            space=d.modelspace()
            for layer,w,h in [('0000-tukuang',1000,250),('0-红线',920,220),('1-草坪填充',910,210)]:
                d.layers.add(layer)
                space.add_lwpolyline([(-w,-h),(w,-h),(w,h),(-w,h)],close=True,dxfattribs={'layer':layer})
            hidden='中空线-建筑首层'
            solid='0-建筑首层'
            for layer,x in ((hidden,-300),(solid,300)):
                d.layers.add(layer)
                space.add_line((x,-75),(x,75),dxfattribs={'layer':layer})
            d.saveas(source)
            rev=build_cad(source,Path(tmp)/'project','0000-tukuang',None)
            self.assertFalse(verify(rev.parent,rev)['failedChecks'])
            floor=load(rev/'floor.png')
            self.assertFalse(np.any(floor[:,:1800]))
            self.assertTrue(np.any(floor[:,1800:]))
            self.assertTrue(np.all(load(rev/'materials.png')[450,1300:2200]==CODES['lawn']))

if __name__=='__main__':
    unittest.main(verbosity=2)
