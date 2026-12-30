"""Generated read-back and native layout contracts using synthetic inputs."""

from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from uuid import UUID

from hypothesis import example, given, settings, strategies as st
import numpy as np
from PIL import Image, ImageCms, PngImagePlugin
from psd_tools import PSDImage
from psd_tools.constants import ColorMode, Tag
from psd_tools.psd.descriptor import Bool, Descriptor, DescriptorBlock2, Double, Integer, String
from psd_tools.psd.patterns import Pattern, Patterns, VirtualMemoryArray, VirtualMemoryArrayList
from psd_tools.psd.tagged_blocks import TaggedBlock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'workflow_v3'))
from layers import color
from project_styles import with_styles
from surface_output import compose
from verify import verify_surface_images


PREVIEW = '快速预览.png'
SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
LAB = ImageCms.ImageCmsProfile(ImageCms.createProfile('LAB')).tobytes()


def readback(folder, image, dpi, *, tagged=False):
    width, height = image.size
    ps = SimpleNamespace(size=image.size, width=width, height=height,
                         image_resources=SimpleNamespace(get_data=lambda resource: SRGB))
    meta = dict(name='Example', dpi=dpi)
    if tagged:
        meta['pngProfileSHA256'] = sha256(SRGB).hexdigest()
    return verify_surface_images(folder, ps, meta, np.asarray(image))


def make_pattern(uid, level):
    channel = VirtualMemoryArray()
    channel.set_data((1, 1), bytes([level]), 8)
    data = VirtualMemoryArrayList(rectangle=(0, 0, 1, 1),
                                  channels=[channel, VirtualMemoryArray(), VirtualMemoryArray()])
    return Pattern(pattern_id=uid, name='Sample', point=(1, 1), image_mode=ColorMode.GRAYSCALE, data=data)


def effect(rgb, pattern=None):
    pattern_items = {b'enab': Bool(pattern is not None)}
    if pattern is not None:
        pattern_items[b'Ptrn'] = Descriptor(items={b'Idnt': String(pattern.pattern_id),
                                                    b'Nm  ': String(pattern.name)})
    data = DescriptorBlock2(version=0, items={
        b'masterFXSwitch': Bool(True),
        b'numModifyingFX': Integer(2 if pattern else 1),
        b'SoFi': Descriptor(items={b'enab': Bool(True), b'Clr ': color(rgb), b'Opct': Double(100)}),
        b'patternFill': Descriptor(items=pattern_items),
    })
    return TaggedBlock(key=Tag.OBJECT_BASED_EFFECTS_LAYER_INFO, data=data)


def library(fx, patterns=()):
    return SimpleNamespace(catalog=dict(sha256='synthetic', dpi=600, angle=120, altitude=35),
                           fx={22: effect('#FFFFFF'), **fx}, items={}, icc=b'', patterns=patterns)


def write_style(root, project, layer, block, pattern):
    root.mkdir()
    data = {'patterns.bin': Patterns([pattern]).tobytes(), 'profile.icc': b'Synthetic profile',
            f'{layer}.bin': block.tobytes()}
    for name, content in data.items():
        (root / name).write_bytes(content)
    return dict(project=project, labels=[layer],
                assets={name: sha256(content).hexdigest() for name, content in data.items()},
                patterns={pattern.pattern_id: sha256(pattern.tobytes()).hexdigest()},
                light=dict(angle=100, altitude=50))


class PreviewReadbackProperties(unittest.TestCase):
    @settings(max_examples=16, deadline=None)
    @given(st.sampled_from([12, 3600, 3601]), st.sampled_from(['Example.png', PREVIEW]),
           st.sampled_from([LAB, b'bad profile']))
    @example(12, 'Example.png', LAB)
    @example(3601, PREVIEW, LAB)
    def test_equal_rgb_does_not_permit_a_different_png_profile(self, width, target, conflict):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            image = Image.new('RGB', (width, 11), '#459860')
            for name in ('Example.png', PREVIEW):
                rendered = image.resize((3600, 11)) if name == PREVIEW and width > 3600 else image
                rendered.save(folder/name, dpi=(600, 600), icc_profile=conflict if name == target else None)
            with self.assertRaisesRegex(ValueError, 'ICC'):
                readback(folder, image, 600)

    @settings(max_examples=10, deadline=None)
    @given(st.integers(1, 83), st.integers(0, 255), st.sampled_from(['Example.png', PREVIEW]))
    def test_profile_attachment_keeps_original_payload_and_requires_all_copies(self, width, level, target):
        from surface_output import attach_profile
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            image = Image.new('RGB', (width, 8), (level, 17, 45))
            info = PngImagePlugin.PngInfo()
            info.add_text('Notes', 'original text')
            for name in ('Example.png', PREVIEW):
                image.save(folder/name, dpi=(600, 600), pnginfo=info)
            legacy = readback(folder, image, 600)[1]
            self.assertFalse(legacy['pngProfilesVerified'])
            for name in (target, PREVIEW if target != PREVIEW else 'Example.png'):
                with self.assertRaisesRegex(ValueError, 'ICC'):
                    readback(folder, image, 600, tagged=True)
                p = folder/name
                before = p.read_bytes()
                attach_profile(p, SRGB)
                after = p.read_bytes()
                self.assertEqual(before[:33], after[:33])
                self.assertTrue(after.endswith(before[33:]))
                with Image.open(p) as result:
                    self.assertEqual(result.info['icc_profile'], SRGB)
                    self.assertEqual(result.info['Notes'], 'original text')
                attach_profile(p, SRGB)
                self.assertEqual(after, p.read_bytes())
            self.assertTrue(readback(folder, image, 600, tagged=True)[1]['pngProfilesVerified'])

    @settings(max_examples=9, deadline=None)
    @given(st.sampled_from([LAB, b'broken']), st.booleans(), st.integers(1, 31))
    def test_conflicting_or_invalid_profile_never_replaces_source(self, bad, present, width):
        from surface_output import attach_profile
        with TemporaryDirectory() as temp:
            path = Path(temp)/'export.png'
            Image.new('RGB', (width, 5)).save(path, icc_profile=bad if present else None)
            before = path.read_bytes()
            with self.assertRaisesRegex(ValueError, 'ICC'):
                attach_profile(path, SRGB if present else bad)
            self.assertEqual(path.read_bytes(), before)

    @settings(max_examples=18, deadline=None)
    @given(st.integers(1, 3600), st.integers(1, 21), st.integers(0, 254))
    @example(3600, 7, 200)
    def test_full_size_preview_must_match_each_pixel(self, width, height, level):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            image = Image.new('RGB', (width, height), (level, 21, 197))
            image.save(folder / 'Example.png', dpi=(600, 600))
            image.save(folder / PREVIEW, dpi=(600, 600))
            self.assertEqual(readback(folder, image, 600)[1]['pngDifference'], 0)
            other = image.copy()
            other.putpixel((width // 2, height // 2), (level + 1, 21, 197))
            other.save(folder / PREVIEW, dpi=(600, 600))
            with self.assertRaises(ValueError):
                readback(folder, image, 600)

    @settings(max_examples=12, deadline=None)
    @given(st.integers(3601, 6300), st.integers(30, 50), st.integers(0, 34))
    @example(3601, 30, 0)
    def test_scaled_preview_preserves_low_frequency_content(self, width, height, tint):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            pixels = np.empty((height, width, 3), dtype=np.uint8)
            pixels[..., 0] = np.linspace(20 + tint, 135 + tint, width, dtype=np.uint8)
            pixels[..., 1] = np.linspace(25, 160, height, dtype=np.uint8)[:, None]
            pixels[..., 2] = 50 + tint
            image = Image.fromarray(pixels)
            image.save(folder / 'Example.png', dpi=(600, 600))
            size = (3600, round(height * 3600 / width))
            preview = image.resize(size, Image.Resampling.BICUBIC)
            preview.save(folder / PREVIEW, dpi=(600, 600))
            self.assertEqual(readback(folder, image, 600)[1]['pngDifference'], 0)
            unrelated = Image.fromarray(255 - np.asarray(preview))
            unrelated.save(folder / PREVIEW, dpi=(600, 600))
            with self.assertRaises(ValueError):
                readback(folder, image, 600)

    @settings(max_examples=20, deadline=None)
    @given(st.integers(10, 95990).map(lambda n: n / 10))
    @example(501.0)
    @example(595.3)
    @example(9600.0)
    def test_png_resolution_uses_integer_pixels_per_meter(self, dpi):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            image = Image.new('RGB', (5, 9), (10, 20, 30))
            image.save(folder / 'Example.png', dpi=(dpi, dpi))
            image.save(folder / PREVIEW, dpi=(dpi, dpi))
            self.assertEqual(readback(folder, image, dpi)[1]['pngDifference'], 0)
            image.save(folder / 'Example.png', dpi=(dpi, dpi + 0.0254))
            with self.assertRaises(ValueError):
                readback(folder, image, dpi)


class SurfaceArtworkProperties(unittest.TestCase):
    @settings(max_examples=18, deadline=None)
    @given(st.integers(1, 254), st.integers(1, 6),
           st.sampled_from((('layer', 'visible'), ('layer', 'opacity'),
                            ('group', 'visible'), ('group', 'opacity'))))
    @example(7, 2, ('group', 'visible'))
    @example(7, 2, ('group', 'opacity'))
    def test_used_material_cannot_be_hidden_by_layer_or_ancestor(self, code, width, defect):
        lib = library({})
        unused_code = code % 254 + 1
        layers = {
            'group': dict(kind='group', name='Outer', label=0),
            'child': dict(kind='group', name='Inner', parent='Outer', label=0),
            'layer': dict(kind='material', name='Ground', parent='Outer/Inner', label=0,
                          style=22, code=code, rgb='#809770'),
            'unused': dict(kind='material', name='Unused', label=0, style=22, code=unused_code,
                           rgb='#445566', visible=False, opacity=0),
            'paper': dict(kind='paper', name='Paper', rgb='#FFFFFF', label=0),
        }
        legend = {0: 'Paper', code: 'Ground', unused_code: 'Unused'}
        materials = np.full((3, width), code, dtype=np.uint8)
        artwork = compose(lib, 'Example', 600, materials, legend, {}, list(layers.values()), {})
        self.assertEqual([r['pixels'] for r in artwork.rows if r['role'] == f'material:{code}'], [3 * width])
        row, key = defect
        layers[row][key] = False if key == 'visible' else 0
        with self.assertRaises(ValueError):
            compose(lib, 'Example', 600, materials, legend, {}, list(layers.values()), {})


class ProjectStyleProperties(unittest.TestCase):
    @settings(max_examples=9, deadline=None)
    @given(st.sampled_from(['angle', 'altitude', 'icc']), st.integers(1, 35), st.uuids())
    def test_global_appearance_cannot_be_reassigned_under_existing_styles(self, field, delta, uid):
        pattern = make_pattern(str(uid), 1)
        bank = library({})
        with TemporaryDirectory() as temp:
            root = Path(temp)/'first'
            project = sha256(b'first').hexdigest()
            spec = write_style(root, project, 73, effect('#777777', pattern), pattern)
            first = with_styles(root, spec, library=bank)
            original = first.catalog.copy(), first.icc
            if field == 'icc':
                other = first.icc + bytes([delta])
                (root/'profile.icc').write_bytes(other)
                spec['assets']['profile.icc'] = sha256(other).hexdigest()
            else:
                spec['light'][field] += delta
            with self.assertRaises(ValueError):
                with_styles(root, dict(spec, project=sha256(b'next').hexdigest()), library=first)
            self.assertEqual((first.catalog, first.icc), original)
            # Importing a project's own global context is legitimate when its
            # native styles alone are used. A numeric template style would drift.
            row = dict(kind='material', name='Ground', label=0, code=1, style=22, rgb='#333333')
            paper = dict(kind='paper', name='Paper', rgb='#FFFFFF', label=0)
            with self.assertRaises(ValueError):
                compose(first, 'Example', 600, np.ones((2, 3), np.uint8), {0:'Paper', 1:'Ground'},
                        {}, [row, paper], {})

    @settings(max_examples=14, deadline=None)
    @given(st.integers(1, 1024).filter(lambda i: i != 22), st.integers(0, 254), st.uuids())
    def test_same_layer_id_in_two_projects_keeps_distinct_styles(self, layer, level, uid):
        pattern = make_pattern(str(uid), level)
        first_style = effect('#102030', pattern)
        second_style = effect('#ABCDEF', pattern)
        base = effect('#303030')
        bank = library({layer: base}, [pattern])
        project_a = sha256(b'Project A').hexdigest()
        project_b = sha256(b'Project B').hexdigest()
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            ma = write_style(folder / 'a', project_a, layer, first_style, pattern)
            mb = write_style(folder / 'b', project_b, layer, second_style, pattern)
            key_a, key_b = f'{project_a}/{layer}', f'{project_b}/{layer}'
            first = with_styles(folder / 'a', ma, library=bank)
            merged = with_styles(folder / 'b', mb, library=first)
            self.assertEqual(merged.fx[layer].tobytes(), base.tobytes())
            self.assertEqual(merged.fx[key_a].tobytes(), first_style.tobytes())
            self.assertEqual(merged.fx[key_b].tobytes(), second_style.tobytes())
            self.assertEqual(list(p.pattern_id for p in merged.patterns), [str(uid)])
            self.assertNotIn(key_a, bank.fx)
            self.assertNotIn(key_b, first.fx)

            material = dict(kind='material', name='Ground', label=0, style=key_a,
                            code=1, rgb='#345678')
            paper = dict(kind='paper', name='Paper', rgb='#FFFFFF', label=0)
            art = compose(merged, 'Example', 600, np.ones((3, 4), np.uint8),
                          {0: 'Paper', 1: 'Ground'}, {}, [material, paper], {})
            self.assertEqual(art.rows[0]['source'], key_a)
            self.assertEqual(art.rows[0]['effects'][0]['color'], '#102030')
            art.save(folder)
            ps = PSDImage.open(folder / 'stage.psd')
            patterns = ps.tagged_blocks[Tag.PATTERNS1].data
            self.assertEqual([p.tobytes() for p in patterns], [pattern.tobytes()])

            same_key = dict(mb, project=project_a)
            with self.assertRaises(ValueError):
                with_styles(folder / 'b', same_key, library=merged)
            self.assertEqual(merged.fx[key_a].tobytes(), first_style.tobytes())

    @settings(max_examples=14, deadline=None)
    @given(st.integers(0, 254), st.uuids(), st.booleans())
    def test_equal_pattern_ids_only_deduplicate_equal_native_bytes(self, level, uid, conflict):
        existing_id = str(uid)
        imported_id = existing_id if conflict else str(UUID(int=uid.int ^ 1))
        existing = make_pattern(existing_id, level)
        incoming = make_pattern(imported_id, level + 1)
        draft_style = effect('#112233', incoming)
        bank = library({}, [existing])
        with TemporaryDirectory() as temp:
            root = Path(temp) / 'appearance'
            manifest = write_style(root, sha256(b'Style project').hexdigest(), 55, draft_style, incoming)
            if conflict:
                with self.assertRaisesRegex(ValueError, 'Pattern UUID'):
                    with_styles(root, manifest, library=bank)
                self.assertEqual([p.tobytes() for p in bank.patterns], [existing.tobytes()])
            else:
                loaded = with_styles(root, manifest, library=bank)
                self.assertEqual({p.pattern_id for p in loaded.patterns}, {existing_id, imported_id})


if __name__ == '__main__':
    unittest.main()
