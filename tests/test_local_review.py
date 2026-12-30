"""A local edit is a change of a bound surface, never a new training set."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'workflow_v3'))
from registered import run, verify_revision
from registered_review import check_routes
from studio.common import hash_file, load, read, save, write
from studio.surfaces import fingerprint
from studio.ground import close_ink_voids


def setup(root, width, hops=2):
    shape = (9, (width+1)*6-1)
    site = np.full(shape, 255, np.uint8)
    ink = np.zeros(shape, np.uint8)
    ink[:, width::width+1] = 255
    save(root/'site.png', site)
    save(root/'line.png', ink)
    case = root/'plan.json'
    write(case, dict(schema=1, dpi=600, bands={'kerb': 'line.png'}, siteMask='site.png',
                     legend={'0': 'paper', '1': 'grass', '2': 'stone'}, hops=hops, details=False))
    run(case, root/'draft')
    review = read(root/'draft/review-template.json')
    review['samples'] = [[0, 0, 1], [width+1, 2, 2]]
    write(root/'initial.json', review)
    run(case, root/'base', review=root/'initial.json')
    return case, root/'base', review


class LocalReview(TestCase):
    @settings(max_examples=100, deadline=None)
    @given(st.binary(min_size=42, max_size=42), st.integers(1, 30))
    def test_extra_protection_cannot_create_a_new_eligible_component(self, data, cap):
        raw = np.frombuffer(data, np.uint8).reshape(6, 7)
        image = np.array([1, 1, 1, 1, 2, 0, 255, 255], np.uint8)[raw % 8]
        pending_paper = (raw & 8) != 0
        protected = (raw & 48) == 48
        extra = (raw & 192) == 192
        def apply_guard(mask):
            return close_ink_voids(image, pending_paper, mask, max_area=cap)[0]
        prior = apply_guard(protected)
        stricter = apply_guard(protected | extra)
        self.assertFalse(np.any((stricter != image) & (stricter != prior)))
        # Legacy replay lacks static guards. It can restrict the initial
        # candidate set to already claimed changes and validate their rims.
        omit = ((image == 0) | (image == 255)) & (image == stricter)
        np.testing.assert_array_equal(stricter, apply_guard(omit))

    @settings(deadline=None, max_examples=12)
    @given(st.sampled_from(['display', 'site', 'open-gap', 'false-tie']), st.integers(3, 9), st.booleans())
    def test_local_domain_and_stroke_replay_resist_recounted_edge_change(self, fault, height, flip):
        with TemporaryDirectory() as t:
            root = Path(t)
            site = np.full((height, 9), 255, np.uint8)
            line = np.zeros_like(site)
            line[:, 3:7] = 255
            protect = np.zeros_like(site)
            y = height-1 if flip else 0
            x = {'display': 0, 'site': 0, 'open-gap': 4, 'false-tie': 3}[fault]
            if fault == 'display':
                protect[y, x] = 255
            for name, image in [('site', site), ('line', line), ('protect', protect)]:
                save(root/(name+'.png'), image)
            cfg = root/'config.json'
            write(cfg, dict(schema=1, dpi=600, bands={'kerb': 'line.png'}, siteMask='site.png',
                            protected='protect.png', legend={'0': 'paper', '1': 'grass'},
                            hops=1, closeArea=2 if fault == 'open-gap' else 0, details=False,
                            checks=[dict(name='edge', points=[[x, y]], codes=[1])]))
            base, child = root/'base', root/'child'
            run(cfg, base)
            seal = hash_file(base/'seal.json')
            review = read(base/'review-template.json')
            review['samples'] = [[1, 1, 1]]
            write(root/'review.json', review)
            run(cfg, child, review=root/'review.json', local_from=base)
            self.assertEqual(verify_revision(child)['failed'], int(fault in ('display', 'open-gap')))
            audit = read(child/'audit.json')
            material, display, disputed = [load(child/(k+'.png')) for k in ('materials', 'display', 'disputed')]
            if fault == 'site':
                site[y, x] = 0
                save(child/'site.png', site)
            elif fault == 'false-tie':
                ties = load(child/'ties.png')
                ties[y, x] = disputed[y, x] = 255
                save(child/'ties.png', ties)
                audit['ties'] += 1
            else:
                self.assertNotEqual(material[y, x], 1)
                material[y, x], display[y, x], disputed[y, x] = 1, 255, 0
                for key in ('changedPixels', 'gapPixels'):
                    audit['localEdit'][key] += 1
            for key, image in [('display', display), ('materials', material), ('disputed', disputed),
                               ('unresolved', (material == 255).astype(np.uint8)*255)]:
                save(child/(key+'.png'), image)
            audit.update(materialDigest=fingerprint(material), displayPixels=int(np.count_nonzero(display)),
                         sitePixels=int(np.count_nonzero(site)), unknownPixels=int((material == 255).sum()),
                         extensionPixels=int(np.count_nonzero((display != 0) & (site == 0))),
                         disputedPixels=int(np.count_nonzero((display != 0) & (disputed != 0))))
            audit['siteCodes'] = {str(k): int(v) for k,v in enumerate(np.bincount(material[site != 0])) if v}
            audit['checks'] = check_routes(audit['checks'], material, {0:'paper', 1:'grass'}, disputed=disputed != 0)
            audit['failed'] = sum(not rule['passed'] for rule in audit['checks'])
            if fault in ('display', 'open-gap'):
                self.assertEqual(audit['failed'], 0)
            write(child/'audit.json', audit)
            write(child/'seal.json', {p.name: hash_file(p) for p in child.iterdir() if p.name != 'seal.json'})
            self.assertEqual(hash_file(base/'seal.json'), seal)
            with self.assertRaises(ValueError):
                verify_revision(child)

    @given(st.sampled_from(['building', 'site', 'opening', 'wall']), st.integers(1, 255))
    @settings(max_examples=8, deadline=None)
    def test_repair_protection_is_bound_to_source_even_for_faint_strokes(self, role, strength):
        with TemporaryDirectory() as t:
            root = Path(t)
            site = np.full((11, 15), 255, np.uint8)
            line = np.zeros_like(site)
            line[3:6, 3:6] = line[3:6, 9:12] = 255
            guard = np.zeros_like(site)
            guard[4, 4] = strength
            for name, image in [('land', site), ('line', line), ('guard', guard)]:
                save(root/(name+'.png'), image)
            cfg = root/'plan.json'
            write(cfg, dict(schema=1, dpi=600, bands={'kerb':'line.png', role:'guard.png'}, cuts=['kerb'],
                            siteMask='land.png', legend={'0':'paper','1':'grass','12':'water'},
                            hops=1, closeArea=2, details=False))
            run(cfg, root/'draft')
            samples = read(root/'draft/review-template.json')
            samples['samples'] = [[0, 0, 1]]
            write(root/'review.json', samples)
            child = root/'child'
            run(cfg, child, review=root/'review.json', local_from=root/'draft')
            self.assertEqual(verify_revision(child)['strokeReplay'], 'complete')
            self.assertEqual(load(child/'materials.png')[4, [4, 10]].tolist(), [255, 1])
            self.assertEqual(load(child/'disputed.png')[4, [4, 10]].tolist(), [255, 255])
            save(child/('protect-'+role+'.png'), np.zeros_like(guard))
            write(child/'seal.json', {p.name: hash_file(p) for p in child.iterdir() if p.name != 'seal.json'})
            with self.assertRaises(ValueError):
                verify_revision(child)

    @settings(deadline=None, max_examples=10)
    @given(st.integers(3, 15), st.integers(0, 3), st.booleans())
    def test_local_review_only_changes_requested_interiors_and_dependent_strokes(self, width, hops, replace):
        with TemporaryDirectory() as t:
            root = Path(t)
            cfg, base, review = setup(root, width, hops)
            before = load(base/'materials.png')
            seal = hash_file(base/'seal.json')
            owners = np.load(base/'owners.npy')
            k = 1 if replace else 4
            chosen = owners == k
            new = 0 if np.any(before[chosen] != 0) else 2
            if replace:
                review['reviewBase'] = dict(faces=hash_file(base/'faces.npz'),
                                            material=read(base/'audit.json')['materialDigest'])
                review['samples'][0][-1] = new
            else:
                review['samples'].append([3*(width+1), 4, new])
            write(root/'samples.json', review)
            out = root/'local'
            with patch('studio.ground.from_samples', side_effect=AssertionError('No training allowed')):
                report = run(cfg, out, review=root/'samples.json', local_from=base)
                self.assertFalse(verify_revision(out)['releaseReady'])
                rerun = run(cfg, root/'again', review=root/'samples.json', local_from=out)
            self.assertEqual(hash_file(base/'seal.json'), seal)
            self.assertEqual(report['localEdit']['changedFaces'], [k])
            self.assertFalse(report['modelTrained'])
            self.assertEqual(rerun['localEdit']['changedPixels'], 0)
            after = load(out/'materials.png')
            self.assertTrue(np.all(after[chosen] == new))
            self.assertFalse(np.any((after != before) & (owners != 0) & ~chosen))
            allowed = chosen.copy()
            if hops:
                allowed[:, 1:] |= chosen[:, :-1]
                allowed[:, :-1] |= chosen[:, 1:]
            self.assertFalse(np.any((before != after) & ~allowed))
            self.assertEqual(report['localEdit']['changedPixels'], int(np.count_nonzero(after != before)))
            self.assertEqual(report['localEdit']['gapPixels'], int(np.count_nonzero((after != before) & (owners == 0))))

    @given(st.sampled_from(['source', 'partition', 'withdraw', 'check', 'hops', 'closeArea', 'requiredCodes',
                            'corrupt', 'nested', 'no-review']))
    @settings(deadline=None)
    def test_local_edits_refuse_incompatible_revisions_or_loss_of_prior_evidence(self, fault):
        with TemporaryDirectory() as t:
            root = Path(t)
            cfg, base, review = setup(root, 5)
            case = read(cfg)
            out = root/'child'
            if fault == 'source':
                case['legend']['1'] = 'water'
            elif fault == 'partition':
                case['radius'] = 1
            elif fault == 'withdraw':
                review['samples'].pop()
            elif fault == 'check':
                case['checks'] = [dict(name='new', points=[[0, 0]], codes=[1])]
            elif fault in ('hops', 'closeArea'):
                case[fault] = 4
            elif fault == 'requiredCodes':
                case[fault] = [1]
            elif fault == 'corrupt':
                (base/'preview.png').write_bytes(b'x')
            elif fault == 'nested':
                out = base/'inner'/'child'
            write(cfg, case)
            write(root/'next.json', review)
            with self.assertRaises(ValueError):
                run(cfg, out, review=None if fault == 'no-review' else root/'next.json', local_from=base)
            self.assertFalse(out.exists())
            self.assertFalse((base/'inner').exists())

    @given(st.booleans(), st.integers(4, 8))
    @settings(deadline=None, max_examples=6)
    def test_old_page_cannot_revert_an_existing_correction(self, legacy, width):
        with TemporaryDirectory() as t:
            root = Path(t)
            cfg, base, review = setup(root, width)
            review['reviewBase'] = dict(faces=hash_file(base/'faces.npz'),
                                        material=read(base/'audit.json')['materialDigest'])
            write(root/'old.json', review)
            review['samples'][0][-1] = 0
            write(root/'edit.json', review)
            run(cfg, root/'change', review=root/'edit.json', local_from=base)
            with self.assertRaises(ValueError):
                run(cfg, root/'revert', review=root/('initial.json' if legacy else 'old.json'),
                    local_from=root/'change')
            self.assertFalse((root/'revert').exists())
            self.assertFalse(verify_revision(root/'change')['releaseReady'])

    @given(st.sampled_from(['omit', 'material', 'faces', 'empty']), st.integers(3, 9))
    @settings(max_examples=8, deadline=None)
    def test_offline_rebinding_obeys_the_same_rule_as_generating_a_correction(self, fault, width):
        with TemporaryDirectory() as t:
            root = Path(t)
            cfg, base, review = setup(root, width)
            review['reviewBase'] = dict(faces=hash_file(base/'faces.npz'),
                                        material=read(base/'audit.json')['materialDigest'])
            review['samples'][0][-1] = 2
            write(root/'update.json', review)
            child = root/'child'
            run(cfg, child, review=root/'update.json', local_from=base)
            verify_revision(child)
            # The same instruction can be repeated when it is now a no-op.
            run(cfg, root/'again', review=root/'update.json', local_from=child)
            verify_revision(root/'again')
            if fault == 'omit':
                review.pop('reviewBase')
            elif fault == 'empty':
                review['reviewBase'] = None
            else:
                review['reviewBase'][fault] = '0'*64
            write(child/'observations.json', review)
            sealed = read(child/'seal.json')
            sealed['observations.json'] = hash_file(child/'observations.json')
            write(child/'seal.json', sealed)
            with self.assertRaises(ValueError):
                run(cfg, root/'invalid', review=child/'observations.json', local_from=base)
            with self.assertRaises(ValueError):
                verify_revision(child)

    @given(st.sampled_from(['count', 'omit', 'foreign', 'reset', 'unmarked', 'false-seal', 'wrong-legend']))
    @settings(deadline=None)
    def test_local_receipt_rebuilds_the_difference_from_frozen_evidence(self, fault):
        with TemporaryDirectory() as t:
            root = Path(t)
            cfg, base, review = setup(root, 5)
            review['samples'].append([12, 0, 0])
            write(root/'next.json', review)
            child = root/'child'
            run(cfg, child, review=root/'next.json', local_from=base)
            audit = read(child/'audit.json')
            if fault == 'count':
                audit['localEdit']['changedPixels'] += 1
            elif fault == 'omit':
                audit['localEdit']['changedFaces'] = []
            elif fault == 'foreign':
                audit['localEdit']['parentMaterial'] = '0'*64
            elif fault == 'reset':
                audit.pop('localEdit')
            elif fault == 'false-seal':
                audit['localEdit']['parentSeal'] = 'f'*64
            elif fault == 'wrong-legend':
                # Same segmentation and codes, but the design intent differs.
                case = read(cfg)
                case['legend']['1'] = 'water'
                write(cfg, case)
                run(cfg, root/'other-draft')
                plan = read(root/'other-draft/review-template.json')
                plan['samples'] = review['samples'][:2]
                write(root/'other.json', plan)
                other = root/'other'
                run(cfg, other, review=root/'other.json')
                self.assertEqual(hash_file(base/'materials.png'), hash_file(other/'materials.png'))
                for name in ('faces.npz', 'materials.png', 'seal.json', 'audit.json'):
                    (child/('parent-'+name)).write_bytes((other/name).read_bytes())
                audit['localEdit']['parentSeal'] = hash_file(other/'seal.json')
            else:
                np.savez(child/'parent-faces.npz', values=np.zeros(7, np.uint8), marked=np.zeros(7, bool))
            write(child/'audit.json', audit)
            write(child/'seal.json', {p.name: hash_file(p) for p in child.iterdir() if p.name != 'seal.json'})
            with self.assertRaises(ValueError):
                verify_revision(child)
