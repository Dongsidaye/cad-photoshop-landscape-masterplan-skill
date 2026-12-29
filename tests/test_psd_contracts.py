"""Read-only mutation checks on opt-in, local PSDs. No fixture is redistributed."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'workflow_v3'))
from verify import check_document, tree, Library, PSDImage, PAT, LIGHT, LABEL, FX, read


@unittest.skipUnless(os.getenv('V3_PSD') and os.getenv('V3_PSD_META'), 'set V3_PSD and V3_PSD_META')
class PSDContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = Library()
        cls.meta = read(Path(os.environ['V3_PSD_META']))
        cls.folder = Path(os.environ['V3_PROJECT_REVISION']) if os.getenv('V3_PROJECT_REVISION') else None
        cls.ps = PSDImage.open(os.environ['V3_PSD'])
        cls.rows = {r['source']:l for (l,_),r in zip(tree(cls.ps), cls.meta['layers'],strict=True)}
        cls.validate()

    @classmethod
    def validate(cls):
        return check_document(cls.ps, cls.meta, cls.lib, cls.folder)

    @classmethod
    def tearDownClass(cls):
        cls.validate()

    @settings(max_examples=4, deadline=None)
    @given(st.integers(1,15))
    def test_light_labels_strength_phase_and_order(self, delta):
        angle = self.ps.image_resources[LIGHT[0]].data
        label = self.rows[30].tagged_blocks[LABEL].data
        strength = self.rows[73].tagged_blocks[FX].data[b'SoFi'][b'Opct']
        phase = self.rows[22].tagged_blocks[FX].data[b'patternFill'][b'phase'][b'Hrzn']
        for field, value, error in [(angle,angle.value+delta,'全局光'),
                                    (label,(int(label.value)+1+delta%7)%8,'标签'),
                                    (strength,strength.value-delta,'效果不符'),
                                    (phase,phase.value+delta,'描述符')]:
            with patch.object(field,'value',value), self.assertRaisesRegex(ValueError,error):
                self.validate()
        if self.meta['kind']=='template':
            a,b = self.rows[148],self.rows[308]
            layers = a.parent._layers.copy()
            i,j = layers.index(a),layers.index(b)
            layers[i],layers[j] = b,a
            with patch.object(a.parent,'_layers',layers), self.assertRaisesRegex(ValueError,'顺序'):
                self.validate()
        else:
            mask = self.rows[30].mask.data
            with (patch.object(mask,'left',mask.left+delta), patch.object(mask,'right',mask.right+delta),
                  self.assertRaisesRegex(ValueError,'蒙版位置')):
                self.validate()

    @settings(max_examples=5, deadline=None)
    @given(st.integers(0,13))
    def test_removing_any_embedded_pattern_is_detected(self,index):
        patterns = self.ps.tagged_blocks[PAT].data
        index %= len(patterns)
        saved = patterns.pop(index)
        try:
            self.assertRaisesRegex(ValueError,'图案',self.validate)
        finally:
            patterns.insert(index,saved)


if __name__=='__main__':
    unittest.main()
