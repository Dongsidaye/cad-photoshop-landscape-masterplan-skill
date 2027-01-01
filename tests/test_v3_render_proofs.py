"""Finite models and synthetic regression witnesses for CAD-to-PSD rendering."""

from copy import deepcopy
from hashlib import sha256
from itertools import permutations, product
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
import z3 as z

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'workflow_v3'))
import workflow
from architecture_style import LEGACY, WHITE
from cad.extract import extract, model_units
from exterior import decide, verify_selection
from planting import split_beds
from project_styles import with_styles
from registered import cue_priority, resolve_exterior
from registered_review import id_channels, preview_arrays
from studio import project
from studio.common import hash_file, read, save, write
from studio.geometry import target
from studio.paint import adjacent_phases, shadow
from studio.scene import solve
from studio.source import separate
from studio.surfaces import fingerprint
from surface_output import validate_layout
from verify import check_architecture_rows, registered_canvas

from test_beds import drawing as bed_anchors
from test_cad_scale import write_dxf
from test_export_properties import PREVIEW, effect, library, make_pattern, readback, write_style


def ring(x0, y0, x1, y1):
    return dict(closed=True, points=[[x0, y0], [x1, y0], [x1, y1], [x0, y1]])


def line(*points):
    return dict(closed=False, points=list(points))


def site_mask(entities):
    return target(dict(width=65, height=65, roles={'site': entities}))


def ground_at(roles, *points):
    owners, objects, _ = solve(dict(width=200, height=160, roles=roles))
    assert all(owners[y, x] > 0 for x, y in points)
    return [objects[owners[y, x] - 1] for x, y in points]


class RenderProofs(unittest.TestCase):
    def test_a_hidden_or_disabled_competitor_cannot_displace_a_live_frame(self):
        # Same layer priority. The incumbent is enabled. An ancestor's hidden
        # state excludes descendants even if their own DXF flag is zero.
        leaf, ancestor, layer, parent = z.Bools('leaf_hidden ancestor_hidden layer_on parent_on')
        live_area, candidate_area = z.Reals('live_area candidate_area')
        s = z.Solver()
        s.add(live_area > 0, candidate_area > 0)
        eligible = z.Not(z.Or(leaf, ancestor))
        enabled = z.And(layer, parent)
        better = z.And(eligible, enabled, candidate_area > live_area)
        unavailable = z.Or(leaf, ancestor, z.Not(layer), z.Not(parent))
        self.assertEqual(s.check(better), z.sat)
        self.assertEqual(s.check(unavailable, candidate_area > live_area), z.sat)
        self.assertEqual(s.check(unavailable, better), z.unsat)
        # Turning off a layer alone cannot erase the sole registration frame.
        self.assertEqual(s.check(eligible, z.Not(layer)), z.sat)
        self.assertEqual(s.check(eligible, ancestor), z.unsat)

    def test_hidden_children_cannot_enlarge_an_unframed_canvas(self):
        # Enumerate every pair of visibility flags along both branches and
        # original/transformed placements. The live diagonal fixes the bounds.
        import ezdxf
        from cad.geometry import find_frame, layer_state
        for left, parent_hidden, child_hidden, child_off, offset in product(
                (False,True), (False,True), (False,True), (False,True), (-5,3)):
            doc=ezdxf.new()
            layer=doc.layers.add('leaf')
            if child_off:layer.off()
            model=doc.modelspace()
            model.add_line((offset,0),(offset+10,10))
            block=doc.blocks.new('box')
            block.add_line((0,0),(10,10),dxfattribs={'layer':'leaf','invisible':int(child_hidden)})
            model.add_blockref('box',(offset+(-10 if left else 10),0),dxfattribs={'invisible':int(parent_hidden)})
            frame=find_frame(doc,layer_state(doc),100,None)
            admitted=not (parent_hidden or child_hidden or child_off)
            self.assertEqual(frame.height,50 if admitted else 100)
            self.assertEqual(frame.origin.x,offset-10*int(admitted and left))

    def test_each_bed_can_fail_before_any_mutation_and_retry_matches_fresh_input(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rev = root / 'rev'
            rev.mkdir()
            write(rev / 'seal.json', {'rev': 3})
            write(root / 'anchors.json', bed_anchors(5, 4, 14, 16, .03))
            original = np.ones((32, 60), np.uint16)
            original[9, 12] = 2
            rows = [dict(id='path', material='hard', status='review', reason='original'),
                    dict(id='island', material='lawn', status='accepted')]
            protected = np.zeros(original.shape, np.uint8)
            protected[5, (6, 23, 40)] = 255
            save(root / '门头白底.png', protected)
            areas = [194, 194, 194]
            areas[0] -= 1
            config = dict(registered=hash_file(rev/'seal.json'), probes=dict(height=32, width=60),
                          circle='lower', kerbs=['a', 'b'], stopWall='stop', stopKerb='bottom',
                          endSpan=[15, 17], ownerIndex=1, ownerId='path',
                          seeds=[[7, 6], [24, 6], [41, 6]], bedPixels=areas)
            expected = original.copy()
            for index, left in enumerate((5, 22, 39), 3):
                window = np.s_[5:20, left+1:left+14]
                expected[window][(original[window] == 1) & (protected[window] == 0)] = index
            for first_bad in range(3):
                with self.subTest(first_bad=first_bad):
                    labels, records = original.copy(), deepcopy(rows)
                    wrong = areas.copy()
                    wrong[first_bad] -= 1
                    with self.assertRaisesRegex(ValueError, '种植带范围'):
                        split_beds(rev, labels, records, root, dict(config, bedPixels=wrong))
                    np.testing.assert_array_equal(labels, original)
                    self.assertEqual(records, rows)
                    split_beds(rev, labels, records, root, config)
                    np.testing.assert_array_equal(labels, expected)
                    self.assertEqual(records[1], rows[1])
                    self.assertEqual([r['parentId'] for r in records[2:]], ['path'] * 3)

    def test_batch_permutations_bind_two_distinct_revision_directories(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            inputs = []
            expected = {}
            for name, revision in (('one', 'v0002'), ('two', 'v0007'), ('swatches', None)):
                source = root / name
                source.mkdir()
                seal = None
                if revision:
                    folder = source / '对象工坊' / revision
                    folder.mkdir(parents=True)
                    write(folder / 'seal.json', {'project': name, 'revision': revision})
                    seal = hash_file(folder / 'seal.json')
                    expected[name] = {revision: seal}
                else:
                    folder = None
                write(source / '任务.json', dict(name=name, inputSeal=seal))
                write(source / 'PS会话.json', {})
                inputs.append((source, folder))
            for number, jobs in enumerate(permutations(inputs)):
                with (patch.object(workflow, 'make_view'), patch('builtins.print'),
                      patch.object(workflow, 'evaluate', return_value=dict(styled=0, effects=0, files={})),
                      patch('studio.audit.verify', return_value=dict(failedChecks=[])) as audit):
                    out = workflow.publish(root / f'batch-{number}', SimpleNamespace(catalog={}), jobs)
                actual = {name: {p.parent.name: hash_file(p)
                                 for p in (out/name/'对象工坊').glob('*/seal.json')}
                          for name in expected}
                self.assertEqual(actual, expected)
                self.assertEqual({call.args[1] for call in audit.call_args_list},
                                 {out/name/'对象工坊'/next(iter(revisions)) for name, revisions in expected.items()})
                self.assertFalse((out/'swatches'/'对象工坊').exists())

    def test_hollow_xref_leaves_separation_unchanged_including_local_opening_evidence(self):
        hollow = 'xref|L1-中空投影线'
        physical = 'xref|铺装边界'
        genuine_detail = 'xref|构筑物(廊架'
        annotation = '场地文字'
        layers = [hollow, physical, genuine_detail, annotation]
        entities = [dict(id='draft', kind='line', layer=hollow, points=[[3, 3], [15, 3]]),
                    dict(id='kerb', kind='line', layer=physical, points=[[3, 5], [15, 5]]),
                    dict(id='real', kind='line', layer=genuine_detail, points=[[3, 6], [15, 6]]),
                    dict(id='well', kind='text', layer=annotation, text='采光井', points=[[3, 7]])]
        document = dict(width=40, height=30, layers=[dict(name=v, enabled=True) for v in layers])
        mapping = {physical: 'kerb', genuine_detail: 'detail'}
        expected = separate(dict(document, entities=entities[1:]), mapping)
        self.assertEqual([row['id'] for row in expected[0]['roles']['local']], ['real'])
        for override in ('kerb', 'wall', 'detail'):
            self.assertEqual(separate(dict(document, entities=entities), dict(mapping, **{hollow: override})), expected)

    def test_registration_rejects_invertible_shears_and_requires_frame_provenance(self):
        transform = dict(origin_wcs=[0, 32], right_wcs=[1, 0], down_wcs=[0, -1],
                         pixels_per_unit=2, frame_method='drawing_frame',
                         frame_layer='FRAME', frame_entity='FACE')
        document = dict(width=30, height=32, dpi=600, transform=transform,
                        source=dict(sha256='a'*64, name='synthetic.dxf'),
                        layers=[dict(name='0-红线', enabled=True)],
                        entities=[dict(ring(3, 3, 26, 28), id='site', kind='line', layer='0-红线')])
        for dx, dy in product((-1, 0, 1), (-1, 1)):
            matrix = np.array([[1, 0], [dx, dy]]) * 2
            self.assertNotEqual(np.linalg.det(matrix), 0)
            candidate = dict(document, transform=dict(transform, down_wcs=[dx, dy]))
            if (dx, dy) == (0, -1):
                reg = project.registration(candidate)
                np.testing.assert_array_equal(reg['forward'], matrix)
            else:
                with self.assertRaisesRegex(ValueError, '正交单位轴'):
                    project.registration(candidate)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'drawing.json'
            for index, omit in enumerate((None, 'frame_layer', 'frame_entity')):
                write(source, dict(document, transform={k: v for k, v in transform.items() if k != omit}))
                output = project.build(source, root / f'project-{index}')
                head = read(output.parent / 'project.json')
                self.assertEqual(head['registration'], reg)
                self.assertEqual(head['sourceWarnings'], [] if omit is None else ['缺少已核实图框注册'])

    def test_legacy_gate_and_building_rgb_cannot_be_relabelled_as_new_white_mode(self):
        style = dict(rgb='#363636', label=2, opacity=230, blend='NORMAL')
        lib = SimpleNamespace(items={168: style})
        rows = [dict(style, role=role, source=168, visible=True,
                     mask=sha256(role.encode()).hexdigest()) for role in ('gate', 'building')]
        rows.append(dict(role='gate_cast'))
        white_rows = [dict(row, rgb='#FFFFFF') if 'rgb' in row else row for row in rows]
        white = dict(architectureMode=WHITE, layers=white_rows, gates=[{'block': 'A'}])
        legacy = dict(white, architectureMode=LEGACY, layers=[dict(role='white'), *rows])
        check_architecture_rows(white, lib, {})
        check_architecture_rows(legacy, lib, {})
        for index, field in product(range(2), ('rgb', 'label', 'opacity')):
            bad = deepcopy(white)
            bad['layers'][index][field] = {'rgb': style['rgb'], 'label': 1, 'opacity': 0}[field]
            with self.assertRaisesRegex(ValueError, '建筑填充外观'):
                check_architecture_rows(bad, lib, {})
        with self.assertRaisesRegex(ValueError, '建筑图层顺序'):
            check_architecture_rows(dict(white, layers=[white_rows[1], white_rows[0], white_rows[2]]), lib, {})

    def test_piling_identical_linework_on_shared_kerb_cannot_substitute_for_joints(self):
        roles = dict(site=[ring(1, 1, 168, 150)], lawn=[ring(10, 10, 50, 111)], text=[],
                     kerb=[line([50, 10], [50, 111])], joint=[])
        common = line([50, 30], [50, 76])
        independent = line([50, 30], [95, 30], [95, 76], [50, 76])
        base = None
        for duplicates, with_joints in product((0, 1, 7), (False, True)):
            result, lawn = ground_at(dict(roles, joint=[common]*duplicates + ([independent] if with_joints else [])),
                                     (65, 52), (32, 52))
            self.assertEqual(lawn['material'], 'lawn')
            self.assertEqual(result['independentJoints'] > 0, with_joints)
            if with_joints:
                self.assertEqual((result['material'], result['status']), ('hard', 'review'))
                if base is None:
                    base = result['independentJoints']
                self.assertEqual(result['independentJoints'], base)
            else:
                self.assertNotEqual((result['material'], result['status']), ('hard', 'accepted'))

    def test_shore_hole_open_side_and_missing_joint_independently_veto_paving(self):
        water = ring(22, 20, 62, 90)
        tile = ring(62, 20, 90, 90)
        for closed, paved, sound, joints in product((False, True), repeat=4):
            paving = dict(tile, closed=paved)
            if not sound:
                paving['holes'] = [ring(63, 34, 89, 53)['points']]
            roles = dict(site=[ring(1, 1, 170, 150)], text=[], lawn=[ring(90, 20, 120, 90)],
                         kerb=[paving],
                         water=[water if closed else line([62, 20], [62, 90])],
                         joint=[line([62, y], [90, y]) for y in (30, 54)] if joints else [])
            tile_row, lawn_row = ground_at(roles, (73, 40), (100, 44))
            self.assertEqual(lawn_row['material'], 'lawn')
            expected = closed and paved and sound and joints
            with self.subTest(closed=closed, paved=paved, sound=sound, joints=joints):
                self.assertEqual(tile_row['closedPavingSide'], expected)
                self.assertEqual((tile_row['material'], tile_row['status']),
                                 ('hard', 'review') if expected else ('unknown', 'unknown'))

    def test_thumbnail_owner_centres_against_exact_integer_oracle(self):
        for width, height, limit in product(range(1, 9), range(1, 9), range(1, 9)):
            ink = np.zeros((height, width), np.uint8)
            owners = ((1 << 24) - np.arange(1, 1 + width*height)).reshape(height, width)
            image, _, _ = preview_arrays(ink, owners, ink, {0: 'paper'}, limit=limit)
            h, w = image.shape[:2]
            channel_weights = np.array([65536, 256, 1])
            observed = image @ channel_weights
            expected = [[owners[((2*y+1)*height)//(2*h), ((2*x+1)*width)//(2*w)]
                         for x in range(w)] for y in range(h)]
            np.testing.assert_array_equal(observed, expected)
        with self.assertRaisesRegex(ValueError, '编码对象上限'):
            id_channels(np.array([[1 << 24]], np.int32))

    def test_cue_order_promotes_wide_and_rare_without_losing_unanswered_faces(self):
        owners = np.tile(np.repeat(np.arange(1, 8), 3), (5, 1))
        counts = np.bincount(owners.ravel())
        masks = {f'rare{i}': (owners == i).astype(np.uint8) for i in (1, 2, 3)}
        masks['wide'] = ((owners >= 4) & (owners <= 6)).astype(np.uint8)
        # Faces 5 and 6 support the common cue weakly; face 4 is its unique representative.
        masks['wide'][1:, owners[0] >= 5] = 0
        before = owners.copy(), counts.copy(), {k: v.copy() for k, v in masks.items()}
        for queue in permutations((1, 2, 3, 4, 6, 7)):
            reordered, evidence = cue_priority(owners, counts, masks, np.array(queue), urgent=(7,))
            self.assertEqual(reordered.tolist(), [7, 1, 4, 2, 3, 6])
            self.assertEqual(next(r for r in evidence if r['name'] == 'wide')['touched'], 3)
        np.testing.assert_array_equal(owners, before[0])
        np.testing.assert_array_equal(counts, before[1])
        for name, expected in before[2].items():
            np.testing.assert_array_equal(masks[name], expected)

    def test_native_layout_order_accepts_only_contiguous_groups_and_top_facing_overlays(self):
        lib = SimpleNamespace(fx={1: object()})
        group = dict(kind='group', name='Outer', label=0)
        mark = dict(kind='material', name='Mark', code=2, style=1, label=0, rgb='#112233')
        base = dict(mark, name='Base', code=1, parent='Outer', under=[2])
        other = dict(kind='unknown', name='Diagnostic', label=0, rgb='#FF0000', visible=False)
        paper = dict(kind='paper', name='Paper', label=0, rgb='#FFFFFF')
        accepted = []
        for ordering in permutations((group, mark, base, other)):
            names = [row['name'] for row in ordering]
            should_pass = names.index('Outer') + 1 == names.index('Base') and names.index('Mark') < names.index('Base')
            if should_pass:
                validate_layout([*ordering, paper], [0, 1, 2], [], lib, used=(2,))
                accepted.append(names)
            else:
                with self.assertRaises(ValueError):
                    validate_layout([*ordering, paper], [0, 1, 2], [], lib, used=(2,))
        self.assertEqual(len(accepted), 3)

    def test_used_overlay_carrier_obeys_every_ancestor_visibility(self):
        lib = SimpleNamespace(fx={1: object()})
        mark = dict(kind='material', name='Mark', code=2, style=1, label=0, rgb='#112233')
        base = dict(mark, name='Base', code=1, parent='Outer/Inner', under=[2])
        outer = dict(kind='group', name='Outer', label=0)
        inner = dict(outer, name='Inner', parent='Outer')
        paper = dict(kind='paper', name='Paper', label=0, rgb='#FFFFFF')
        states = [{'visible': True, 'opacity': 1}, {'visible': False}, {'opacity': 0}]
        for a, b, c in product(range(3), repeat=3):
            body = [dict(layer, **states[state]) for layer, state in zip((outer, inner, base), (a, b, c))]
            validate_layout([mark, *body, paper], [0, 1, 2], [], lib, used=())
            if a == b == c == 0:
                validate_layout([mark, *body, paper], [0, 1, 2], [], lib, used=(2,))
            else:
                with self.assertRaisesRegex(ValueError, '祖先组隐藏'):
                    validate_layout([mark, *body, paper], [0, 1, 2], [], lib, used=(2,))

    def test_native_collisions_distinguish_pattern_content_and_project_namespace(self):
        uid = '6a211ef5-00c2-443c-b329-924cb0bc9e2b'
        pattern, changed = make_pattern(uid, 41), make_pattern(uid, 42)
        self.assertNotEqual(pattern.tobytes(), changed.tobytes())
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            one, two = 'a'*64, 'b'*64
            red, blue = effect('#CC133A', pattern), effect('#2255BB', pattern)
            entries = []
            for name, namespace, block, payload in (
                    ('red', one, red, pattern), ('blue', two, blue, pattern),
                    ('same_id', one, blue, pattern), ('pattern_collision', two, blue, changed)):
                path = root / name
                entries.append((path, write_style(path, namespace, 73, block, payload)))
            red_bank = with_styles(*entries[0], library=library({}))
            merged = with_styles(*entries[1], library=red_bank)
            self.assertEqual(merged.fx[one+'/73'].tobytes(), red.tobytes())
            self.assertEqual(merged.fx[two+'/73'].tobytes(), blue.tobytes())
            self.assertEqual([item.tobytes() for item in merged.patterns], [pattern.tobytes()])
            with self.assertRaisesRegex(ValueError, '同名样式内容冲突'):
                with_styles(*entries[2], library=red_bank)
            with self.assertRaisesRegex(ValueError, 'UUID'):
                with_styles(*entries[3], library=red_bank)

    def test_preview_identical_size_cannot_mask_a_channel_change_even_if_average_is_unchanged(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = Image.new('RGB', (13, 257), (100, 110, 120))
            mutation = image.copy()
            mutation.putpixel((0, 255), (101, 110, 120))
            mutation.putpixel((0, 256), (99, 110, 120))
            for item in ('Example.png', PREVIEW):
                image.save(root / item, dpi=(600, 600))
            self.assertEqual(readback(root, image, 600)[1]['previewDifference'], 0)
            mutation.save(root / PREVIEW, dpi=(600, 600))
            with self.assertRaisesRegex(ValueError, '原尺寸快速预览'):
                readback(root, image, 600)
            image = Image.new('RGB', (3601, 10), (100, 110, 120))
            image.save(root / 'Example.png', dpi=(600, 600))
            scaled = image.resize((3600, 10))
            scaled.save(root / PREVIEW)
            self.assertEqual(readback(root, image, 600)[1]['previewCoarse']['mean'], 0)
            scaled.putpixel((500, 5), (101, 110, 120))
            scaled.save(root / PREVIEW)
            self.assertLessEqual(readback(root, image, 600)[1]['previewCoarse']['maxTile'], 16)
            Image.new('RGB', (3600, 10), (155, 145, 135)).save(root / PREVIEW)
            with self.assertRaisesRegex(ValueError, '区域颜色'):
                readback(root, image, 600)

    def test_print_quantization_half_step_and_one_axis_error(self):
        dpi = z.Real('requested_dpi')
        raw = z.Int('nearest_pixels_per_meter')
        step = z.RealVal('0.0254')
        # At a half-step there can be two accepted integers. Prove the error
        # bound for nearest rounding and rejection at a distance of two steps.
        premises = [dpi > 0, raw == z.ToInt(dpi / step + z.RealVal('0.5'))]
        solver = z.Solver()
        solver.add(*premises)
        self.assertEqual(solver.check(), z.sat)
        solver.add(z.Or(z.Abs(raw*step - dpi) > step/2, z.Abs((raw+2)*step - dpi) <= step/2))
        self.assertEqual(solver.check(), z.unsat)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = Image.new('RGB', (9, 7), 'white')
            for item in ('Example.png', PREVIEW):
                image.save(root / item, dpi=(501, 501))
            with Image.open(root/'Example.png') as encoded:
                xres, yres = encoded.info['dpi']
            self.assertGreater(abs(xres-501), .01)
            self.assertEqual(readback(root, image, 501)[1]['pngDifference'], 0)
            image.save(root / PREVIEW, dpi=(xres, yres-.0254))
            with self.assertRaisesRegex(ValueError, '出图分辨率'):
                readback(root, image, 501)
        original = Image.MAX_IMAGE_PIXELS
        with self.assertRaisesRegex(RuntimeError, 'simulated nested read'):
            with registered_canvas(30_000, 10_000):
                self.assertGreaterEqual(Image.MAX_IMAGE_PIXELS, 300_000_000)
                with registered_canvas(9, 7):
                    self.assertGreaterEqual(Image.MAX_IMAGE_PIXELS, 300_000_000)
                    raise RuntimeError('simulated nested read')
        self.assertEqual(Image.MAX_IMAGE_PIXELS, original)

    def test_export_phase_permutations_and_clipped_shadows_have_independent_oracles(self):
        slabs = [dict(ring(10*i, 0, 10*i+10, 8), id=str(i)) for i in range(4)]
        for order, phase in product(permutations(slabs), (0, 1)):
            self.assertEqual(adjacent_phases(order, {'2': phase}),
                             {str(i): (phase + abs(i-2)) % 2 for i in range(4)})
        for n in range(1 << 9):
            points = {(x, y) for x, y in product(range(3), repeat=2) if n & (1 << (3*y+x))}
            source = np.array([[255*((x, y) in points) for x in range(3)] for y in range(3)], np.uint8)
            for steps, offsets in ((1, ((0, 0), (1, 0), (1, 1))),
                                   (2, ((0, 0), (1, 0), (1, 1), (2, 1), (2, 2)))):
                covered = {(x-dx, y-dy) for x, y in points for dx, dy in offsets
                           if x >= dx and y >= dy}
                actual = shadow(source, steps)
                self.assertEqual({(x, y) for y, x in np.argwhere(actual)}, covered)

    def test_dxf_paper_scale_cannot_distinguish_units_and_loader_promotion_is_not_evidence(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            headers = {}
            for code in (4, 6, None, 0, 99):
                path = root / f'{code}.dxf'
                write_dxf(path, 'R2000', code, 100)
                headers[code], _ = extract(path, path.with_suffix('.json'), width=300, frame_layer='FRAME')
            self.assertEqual({(d['width'], d['height'], d['dpi']) for d in headers.values()},
                             {(300, 120, headers[4]['dpi'])})
            self.assertTrue(all(d['transform'] == headers[4]['transform'] for d in headers.values()))
            self.assertEqual([headers[k]['modelUnits']['status'] for k in headers],
                             ['declared', 'declared', 'missing', 'unitless', 'unknownCode'])
            self.assertEqual({headers[k]['modelUnits']['insunits'] for k in (4, 6)}, {4, 6})
            # The same reported model area (100 × 40 WCS²) would be 0.004 m²
            # under a millimetre interpretation, and 4000 m² under metres.
            world_area = (headers[4]['width'] * headers[4]['height']
                          / headers[4]['modelUnits']['pixelsPerWcsUnit']**2)
            self.assertEqual((world_area / 1_000_000, world_area), (0.004, 4000))
            pre_upgrade = SimpleNamespace(loaded_dxfversion='AC1014', dxfversion='AC1015',
                                          header={'$INSUNITS': 6})
            self.assertEqual(model_units(pre_upgrade, 3),
                             dict(source='dxfHeader', status='unsupportedVersion', insunits=None,
                                  pixelsPerWcsUnit=3))

    def test_site_conflicts_fail_closed_in_all_orders_and_missing_edges_stay_open(self):
        main = ring(4, 4, 35, 54)
        other = ring(35, 15, 51, 48)
        vertices = other['points']
        edges = [line(a, b) for a, b in zip(vertices, vertices[1:]+vertices[:1])]
        expected, report = site_mask([main])
        for order in permutations(edges[:3]):
            with self.assertRaisesRegex(ValueError, '图框不能代替地块'):
                site_mask(order)
            mask, actual = site_mask([main, *order])
            np.testing.assert_array_equal(mask, expected)
            self.assertEqual(actual, report)
        alternatives = [
            (main, ring(34, 15, 51, 48)),
            (dict(main, holes=[ring(6, 8, 14, 20)['points']]),
             dict(main, holes=[ring(16, 25, 24, 37)['points']])),
        ]
        for pair in alternatives:
            for ordering in permutations(pair):
                with self.assertRaisesRegex(ValueError, '重叠|冲突'):
                    site_mask(ordering)

    def test_exterior_equal_area_candidates_do_not_have_interchangeable_receipts(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            ids = np.zeros((9, 11), np.int32)
            ids[2:4, 2:5] = 1
            ids[2:4, 6:9] = 2
            stats = np.zeros((3, 5), np.int32)
            stats[:, 4] = np.bincount(ids.ravel())
            self.assertEqual(stats[1, 4], stats[2, 4])
            site = np.zeros(ids.shape, bool)
            site[5:7, 2:9] = True
            owners = site.astype(np.int32)
            identity = dict(owners=fingerprint(ids), source='f'*64)
            choice = dict(identity, samples=[[2, 2, 1], [6, 2, 0]])
            _, _, summary = decide(ids, stats, identity, choice)
            save(root/'exterior-ids.png', id_channels(ids))
            verify_selection(root, summary, owners, site | (ids == 1), site, choice)
            with self.assertRaisesRegex(ValueError, '实际选择'):
                verify_selection(root, summary, owners, site | (ids == 2), site, choice)
            for alteration in (dict(summary, selected=[2], excluded=[1]),
                               dict(summary, selected=[0]), dict(summary, excluded=[1])):
                with self.assertRaisesRegex(ValueError, '范围记录'):
                    verify_selection(root, alteration, owners, site | (ids == 1), site, choice)

    def test_administrative_stroke_opt_in_preserves_independent_barriers_and_binding(self):
        def capture_candidates(dest, lines, frame, ids, stats, identity, selection):
            return ids, identity

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = np.zeros((15, 18), bool)
            site[5:10, 7:11] = True
            frame = np.zeros(site.shape, np.uint8)
            frame[[1, -2], :] = frame[:, [1, -2]] = 255
            np.save(root/'frame.npy', frame)
            stroke = np.zeros_like(frame)
            stroke[4:11, 6:12] = 255
            stroke[5:10, 7:11] = 0
            for ignore, wall, protect in product((False, True), repeat=3):
                settings = dict(cuts=['site', 'wall'], radius=0, threshold=1, cad=False)
                bands = {'site': stroke, 'wall': stroke if wall else np.zeros_like(stroke)}
                forbidden = (stroke != 0) if protect else np.zeros_like(site)
                extension = dict(frameInk='frame.npy', ignoreSiteStroke=ignore)
                with patch('exterior.page', side_effect=capture_candidates):
                    ids, identity = resolve_exterior(root, extension, site, forbidden, bands, None,
                                                     settings, dest=root)
                self.assertGreater(ids[7, 4], 0)
                self.assertEqual(ids[7, 6] == ids[7, 4], ignore and not wall and not protect)
                if not wall and not protect:
                    if ignore:
                        write(root/'receipt.json', dict(identity, samples=[[4, 7, 1]]))
                        with self.assertRaisesRegex(ValueError, 'another source or partition'):
                            resolve_exterior(root, dict(extension, ignoreSiteStroke=False,
                                                       selection='receipt.json'), site, forbidden,
                                             bands, None, settings)

    def test_duplicate_subdivided_slope_has_real_raster_counterexample_but_stable_batch(self):
        short = [[4, 4], [30, 4], [30, 10], [28, 50], [4, 50]]
        # Exactly a quarter of the distance along the slope in WCS.
        split = short[:3] + [[29.5, 20]] + short[3:]
        np.testing.assert_array_equal(4*(np.array(split[3])-short[2]), np.array(short[3])-short[2])
        compact, report = site_mask([dict(closed=True, points=short)])
        subdivided, _ = site_mask([dict(closed=True, points=split)])
        self.assertGreater(np.count_nonzero(compact != subdivided), 0)
        for a, b, order in product((short, short[::-1]), (split, split[::-1]), ((0, 1), (1, 0))):
            candidates = [dict(closed=True, points=p) for p in (a, b)]
            actual, info = site_mask([candidates[i] for i in order])
            self.assertEqual(info, report)
            np.testing.assert_array_equal(actual, compact)
