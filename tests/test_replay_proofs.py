"""Small executable models for correction, offline evidence, and replay.

Each enumeration names its finite domain. The algebraic model also proves
the indexing and counting claims for the declared evaluator bounds.
"""
import json
from itertools import permutations, product
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

import numpy as np
import z3 as z

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'workflow_v3'))
import registered as reg
from evaluate_revision import face_counts
from local_review import check_binding, compare, compatible
from registered_review import check_routes
from studio.common import read, save, write
from studio.project import publish
from studio.surfaces import bind_review, fingerprint

BITS = (False, True)


def accepts(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return False
    return True


class ReplayProofs(TestCase):
    def test_cue_ink_has_one_placement_and_a_witness_when_unassigned(self):
        face,stroke,outside=z.Ints('cue_face cue_stroke cue_outside')
        s=z.Solver()
        s.add(face>=0,stroke>=0,outside>=0)
        inside=face+stroke
        total=inside+outside
        empty=total==0
        clipped=z.And(total>0,inside==0)
        on_line=z.And(inside>0,face==0)
        hit=face>0
        for option in (empty,clipped,on_line,hit):
            self.assertEqual(s.check(option),z.sat)
        one=z.Sum([z.If(p,1,0) for p in (empty,clipped,on_line,hit)])==1
        witness=z.Implies(z.And(total>0,face==0),z.Or(stroke>0,outside>0))
        self.assertEqual(s.check(z.Not(z.And(one,witness,face<=inside,inside<=total))),z.unsat)

    def test_no_face_cue_anchor_survives_tile_seams_and_a_protected_gap(self):
        # Every subset of seven isolated dots across two 384-row seams.
        # A scope hole and an excluded border must never be used for an
        # interior anchor. On a completely external drawing use raw ink.
        ids=np.zeros((770,3),'i4')
        ids[:,2]=1
        domain=np.ones_like(ids,bool)
        domain[:,0]=False
        domain[384,1]=False
        positions=[(0,0),(383,1),(384,1),(385,1),(767,0),(768,1),(769,1)]
        for mask in product(BITS,repeat=len(positions)):
            ink=np.zeros_like(ids,'u1')
            raw=[(y,x) for (y,x),bit in zip(positions,mask) if bit]
            active=[p for p in raw if domain[p]]
            for p in raw:ink[p]=255
            q,items=reg.cue_priority(ids,np.bincount(ids.ravel()),{'proof':ink},np.array([1]),domain=domain)
            r=items[0]
            self.assertEqual(q.tolist(),[1])
            self.assertEqual(r['placement'],'stroke' if active else 'outside' if raw else 'empty')
            pool=active or raw
            self.assertEqual(r['anchor'],list(reversed(pool[len(pool)//2])) if pool else None)

    def test_mapped_storage_at_every_header_exit(self):
        # Keep tracebacks. Exercise both callers' dtypes, both storage orders,
        # each accepted and rejected geometry and an archive disguised as NPY.
        with TemporaryDirectory() as td:
            path = Path(td)/'test.npy'
            for want, have, order, shape in product((np.uint8, np.int32),
                    (np.uint8, np.int32, np.uint16), ('C','F'), ((2,3),(3,2),(6,),(1,2,3))):
                raw = np.arange(6, dtype=have).reshape(shape, order=order)
                np.save(path, raw)
                held = []
                try:
                    try:
                        image = reg.detached_grid(path, want, (2,3))
                    except ValueError as exc:
                        held.append(exc)
                    ok = shape == (2,3) and want == have
                    self.assertEqual(not held, ok)
                    np.save(path, np.zeros((2,3), dtype=want))
                    if ok:
                        self.assertTrue(image.flags.owndata and image.flags.c_contiguous)
                        np.testing.assert_array_equal(image, raw)
                finally:
                    held.clear()
            with path.open('wb') as dest:
                np.savez(dest, values=np.array([[1]], np.uint8))
            self.assertFalse(accepts(reg.detached_grid, path, np.uint8))
            path.unlink()

    def test_sample_export_is_an_ordered_multiset_until_edited(self):
        html = (ROOT/'workflow_v3/registered_review.html').read_text('utf8')
        code = html[html.index('function collectSamples('):html.index("$('save').onclick")]
        # Both material codes, repeated observations and two distinct positions
        # on the same face. Only consistent incoming histories are supported.
        alphabet = [(i,x,0,v) for i,x in ((1,0),(1,1),(2,3)) for v in (0,1)]
        rows = [[0,0],[1,0],[3,0]]
        cases, expected = [], []
        for length in range(4):
            for series in product(alphabet, repeat=length):
                prior = {i:v for i,_,_,v in series}
                if any(prior[i] != v for i,_,_,v in series):
                    continue
                for edits in product((None,0,1), repeat=2):
                    new = {i:v for i,v in enumerate(edits,1) if v is not None}
                    keep = {i for i in prior if prior[i] == new.get(i)}
                    kept = [[x,y,c] for i,x,y,c in series if i in keep]
                    replacement = [[*rows[i],new[i]] for i in sorted(set(new)-keep)]
                    cases.append((series,prior,new,rows))
                    expected.append(kept+replacement)
        code += "\nconst cases=JSON.parse(require('fs').readFileSync(0,'utf8'));" \
                "process.stdout.write(JSON.stringify(cases.map(x=>collectSamples(...x))))"
        got = subprocess.run(['node','-e',code], input=json.dumps(cases).encode(),
                             capture_output=True, check=True, timeout=30)
        self.assertEqual(json.loads(got.stdout), expected)

    def test_all_two_face_rebindings(self):
        # Codes are zero and one, every old mark can be present or absent.
        # No requested edit on an unmarked face keeps its old prediction.
        for codes, flags, new, base in product(product((0,1),repeat=2), product(BITS,repeat=2),
                      product((None,0,1),repeat=2), ('legacy','same','stale')):
            old = dict(enumerate(codes))
            known = {k:old[k] for k in old if flags[k]}
            requested = {k:c for k,c in enumerate(new) if c is not None}
            if base == 'same':
                allowed = known.keys() <= requested.keys()
            elif base == 'legacy':
                allowed = known.items() <= requested.items()
            else:
                allowed = requested == known
            observations = {} if base == 'legacy' else {'reviewBase':base}
            values = [(old | requested)[i] for i in old]
            accepted = accepts(check_binding, observations, 'same', np.array(flags), np.array(codes),
                               np.array([i in requested for i in old]), np.array(values))
            self.assertEqual(accepted, allowed, (codes,flags,new,base))

    def test_two_face_parent_receipt_and_compatibility(self):
        case = dict(source='s', owners='o', interiorFaces=2, requiredCodes=[1,2],
                    hops=2, closeArea=1, settings={'legend':{'1':'grass','2':'pond'}}, checks=[])
        changes = dict(source='new', owners='p', interiorFaces=3, requiredCodes=[1],
                       hops=1, closeArea=0, settings={'legend':{'1':'pond','2':'grass'}},
                       checks=[dict(name='check',clip=[0,0,3,1],points=[[0,0]],codes=[1])])
        for bits in product(BITS, repeat=len(changes)):
            modified = case | {k:v for (k,v),b in zip(changes.items(), bits) if b}
            self.assertEqual(accepts(compatible,case,modified), not any(bits))
        # Alternating face IDs distinguish equal total counts on different owners.
        owners = np.array([[1,2,1]], np.int32)
        domain = owners > 0
        for labels, next_codes, flags in product(product((1,2),repeat=2),
                                      product((1,2),repeat=2), product(BITS,repeat=2)):
            claims = np.array([[255,0],[labels[0],0],[labels[1],0]],np.uint8)
            values = np.array([255,*next_codes],np.uint8)
            marked = np.array([False,*flags])
            expected = {i+1 for i in range(2) if labels[i] != next_codes[i]}
            before = claims[:,0][owners]
            args = (owners,values[owners],marked,values,claims,before,domain,0,0,None)
            valid = all(flags[i-1] for i in expected)
            self.assertEqual(accepts(compare,*args),valid)
            if valid:
                receipt = compare(*args)
                self.assertEqual(receipt['changedFaces'],sorted(expected))
                self.assertEqual(receipt['changedPixels'],sum(i in expected for i in (1,2,1)))
                damaged = before.copy()
                damaged[0,0] = 3 - before[0,0]
                self.assertFalse(accepts(compare, *args[:5], damaged, *args[6:]))

    def test_malformed_record_never_commits_a_prefix(self):
        owners = np.array([[1,0,2]],np.int32)
        template = dict(source='f'*64, owners=fingerprint(owners))
        # Index the legal records, independently of implementation validation.
        legal = [(x,0,c) for x in (0,2) for c in (0,1)]
        bad = [None, 7, [0,0], [0,0,1,2], [0,0,True], [0,0,1.0], [1,0,0], [-1,0,1],[0,0,2]]
        alphabet = legal + bad
        expected_args = (owners,template['source'],[0,1])
        proposed = np.array([0,1,0],np.uint8)
        for ids in product(range(len(alphabet)),repeat=3):
            votes = [alphabet[i] for i in ids]
            valid = max(ids) < len(legal)
            if valid:
                expected = {x:c for x,_,c in votes}
                valid = len(set(votes)) == len(expected)
            args = (*expected_args,proposed,dict(template,samples=votes))
            self.assertEqual(accepts(bind_review,*args),valid,ids)
            self.assertEqual(proposed.tolist(),[0,1,0])
            if valid:
                values, marked = bind_review(*args)
                self.assertEqual({x:int(values[k]) for x,k in ((0,1),(2,2)) if marked[k]},expected)

    def test_vector_index_presence_lattice(self):
        owners = np.array([[1]],np.int32)
        marked = np.zeros(2,bool)
        fields = dict(conflictFaces=[], splitCandidates=[], blockedCadFaces=[],
                      cadVetoes={}, mixedFaces=0, sampledMixedFaces=0, ruleModelConflicts=0)
        # Every subset of all seven independent records. An empty value is
        # evidence of checking, whereas a missing record is not.
        for cad, bits in product(({}, {'drawing':'revision'}),product(BITS, repeat=len(fields))):
            audit = dict(settings=dict(cad=cad))
            audit.update({k:v for (k,v),b in zip(fields.items(),bits) if b})
            accepted = accepts(reg.cad_disputes,audit,owners,marked,owners>0,1)
            self.assertEqual(accepted,all(bits) or (not cad and not any(bits)),(cad,bits))

    def test_mixed_claims_propagate_even_for_same_material_and_ties(self):
        # Enumerate 2x3 grids with one confirmed mixed seed, one clean seed
        # and four cells each blocked or traversable. Independent graph distances.
        audit = dict(conflictFaces=[],splitCandidates=[1],blockedCadFaces=[],cadVetoes={},
                     mixedFaces=1, sampledMixedFaces=1, ruleModelConflicts=0)
        neighbors = [{j for j in range(6) if abs(i//3-j//3)+abs(i%3-j%3)==1} for i in range(6)]
        def distances(seed, inside):
            dist = [99]*6
            dist[seed] = 0
            queue = [seed]
            for i in queue:
                for j in neighbors[i] & inside:
                    if dist[j] == 99:
                        queue.append(j)
                        dist[j] = dist[i]+1
            return dist
        for (a,b), other in product(permutations(range(6),2),product(BITS,repeat=4)):
            inside = {a,b} | {j for j,yes in zip(sorted(set(range(6))-{a,b}),other) if yes}
            mask = np.array([i in inside for i in range(6)]).reshape(2,3)
            owners = np.zeros((2,3),np.int32)
            owners.flat[a],owners.flat[b] = 1,2
            d1, d2 = distances(a,inside),distances(b,inside)
            for hops in range(6):
                observed = reg.cad_disputes(audit,owners,np.array([False,True,True]),mask,hops)
                disputed = [p <= hops and p <= q for p,q in zip(d1,d2)]
                self.assertEqual(observed.ravel().tolist(),disputed,(a,b,other,hops))
        corridor = np.array([[1,0,0,0,2]],np.int32)
        rule = [dict(name='bridge',points=[[1,0],[4,0]],codes=[1])]
        denied = reg.cad_disputes(audit,corridor,np.array([False,True,True]),corridor>=0,3)
        paint = np.ones_like(corridor,np.uint8)
        self.assertTrue(check_routes(rule,paint,[1])[0]['passed'])
        self.assertFalse(check_routes(rule,paint,[1],disputed=denied)[0]['passed'])

    def test_all_disputed_and_unknown_pixel_states(self):
        # Include all combinations, even a site pixel removed by protection
        # or a separately displayed pixel beyond the site boundary.
        for material, bits in product((0,1,19,255), product(BITS,repeat=6)):
            site, domain, assigned, pending, tie, disputed = bits
            rasters = dict(zip(('site.png','display.png','unresolved.png','ties.png','disputed.png'),
                          (np.array([[k]]) for k in (site,domain,pending,tie,disputed))))
            audit = dict(settings={},sitePixels=int(site), displayPixels=int(domain),
                extensionPixels=int(domain and not site), ties=int(tie),
                disputedPixels=int(domain and disputed), siteCodes={str(material):1} if site else {})
            valid = (material in (0,1,255) and pending == (material == 255)
                     and (domain or (material == 0 and not assigned and disputed))
                     and (not tie or (domain and disputed and not assigned)))
            args = (None,np.array([[material]],np.uint8),np.array([[assigned]],np.int32),[0,1])
            with patch.object(reg,'raster',new=lambda root,name,*a,**kw: rasters[name]):
                self.assertEqual(accepts(reg.verify_rasters,*args,audit),valid,(material,bits))
                if valid:
                    for key in ('sitePixels','displayPixels','extensionPixels','ties','disputedPixels'):
                        self.assertFalse(accepts(reg.verify_rasters,*args,audit | {key:1-audit[key]}))
                    self.assertFalse(accepts(reg.verify_rasters,*args,audit | {'siteCodes':{'19':1}}))

    def test_resealed_draft_never_inherits_success(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            save(root/'sheet.png',np.full((6,8),255,np.uint8))
            ink = np.zeros((6,8),np.uint8)
            ink[:,3] = 255
            save(root/'line.png',ink)
            check = dict(name='pending',points=[[1,1]],codes=[1])
            write(root/'case.json',dict(schema=1,siteMask='sheet.png',bands={'kerb':'line.png'},
                  legend={'0':'paper','1':'bed'},checks=[check],details=False,dpi=600))
            folder = root/'draft'
            reg.run(root/'case.json',folder)
            original = read(folder/'audit.json')
            seal = read(folder/'seal.json')
            self.assertEqual(original['failed'],1)
            for promote, reviewed, pass_check, reseal in product(BITS,repeat=4):
                claimed = original | dict(releaseReady=promote, status='approved' if reviewed else 'proposal')
                if pass_check:
                    claimed.update(failed=0, checks=[original['checks'][0] | {'passed':True}])
                write(folder/'audit.json',claimed)
                digest = reg.hash_file(folder/'audit.json') if reseal else seal['audit.json']
                write(folder/'seal.json',seal | {'audit.json':digest})
                if promote or reviewed or pass_check:
                    with self.assertRaises(ValueError):
                        reg.verify_revision(folder)
                else:
                    receipt = reg.verify_revision(folder)
                    self.assertFalse(receipt['releaseReady'])
                    self.assertEqual(receipt['failed'],1)

    def test_snapshot_file_subsets_and_transient_replacement_limit(self):
        # We model comparison at the final pass. Matching at both endpoints
        # cannot certify that a producer never changed a file in between.
        keys = ('seal.json','audit.json','observations.json','owners.npy','faces.npz',
                'materials.png','site.png','display.png')
        original = {k:'initial-'+k for k in keys}
        frozen = dict(files=original,seal=original['seal.json'])
        live = dict(original)
        with patch.object(reg,'hash_file',new=lambda path:live[path.name]):
            for bits in product(BITS,repeat=len(keys)):
                live = {k:('other' if changed else original[k]) for k,changed in zip(keys,bits)}
                self.assertEqual(accepts(reg.confirm_snapshot,Path('.'),frozen),not any(bits),bits)
            live = dict(original)
            live['display.png'] = 'temporary'
            self.assertFalse(accepts(reg.confirm_snapshot,Path('.'),frozen))
            live['display.png'] = original['display.png']
            self.assertTrue(accepts(reg.confirm_snapshot,Path('.'),frozen))

    def test_disjoint_batches_and_histogram_address_bounds(self):
        # Face IDs are contiguous; if i<j the last key of i precedes the
        # first key of j. This also bounds indexing in signed int32. Counts
        # are nonnegative and at most the declared number of canvas pixels.
        i,j,k,a,b,n,total,part = z.Ints('i j columns a b faces total part')
        conditions = [0 <= i, i < j, j < n, n <= 1000001, 1 <= k, k <= 255,
                      0 <= a, a < k, 0 <= b, b < k, 0 <= part, part <= total,
                      total <= 300000000]
        # Independent summation over rows and columns must commute. A code
        # belongs to exactly one batch. Its maximum is taken after all rows.
        p,q,r,s = z.Ints('p q r s')
        constraints = conditions+[p>=0,q>=0,r>=0,s>=0,p+q+r+s==total]
        solver = z.Solver()
        solver.add(*constraints)
        self.assertEqual(solver.check(),z.sat)
        solver.add(z.Not(z.And(i*k+a >= 0, i*k+a < j*k+b, j*k+b < 2**31,
                               (p+r)+(q+s)==total, part < 2**31)))
        self.assertEqual(solver.check(),z.unsat)
        # One face crosses the strip boundary, another pixel has no face.
        # White, the highest valid code and unknown must all remain distinct.
        owners = np.array([[1,0],[2,1]],np.int32)
        for raw in product((0,1,254,255),repeat=4):
            truth = np.array(raw,np.uint8).reshape(2,2)
            seen = np.bincount(truth.ravel(),minlength=256) > 0
            labels = np.array([255,raw[1],raw[0]],np.uint8)
            expected = [(0,0,0)]
            for face in (1,2):
                items = [v for v,o in zip(raw,owners.flat) if o==face and v!=255]
                effective = 0 if labels[face] == 255 else int(labels[face])
                expected.append((len(items),max(map(items.count,items),default=0),items.count(effective)))
            for budget in (1,24,100):
                got = face_counts(truth,owners,labels,seen,[slice(0,1),slice(1,2)],budget=budget)
                self.assertEqual(list(zip(*got)),expected,(raw,budget))

    def test_publish_trace_boundaries(self):
        # Try every position of the first non-retry event. Vary the retry
        # reason and include seven consecutive failures (the retry limit).
        for count, code, outcome in product(range(8),(5,32,33),('commit','competing','permanent')):
            if count==0 and outcome=='competing':
                continue
            with TemporaryDirectory() as td, patch('time.sleep'):
                dest = Path(td)/'result'
                calls, executions = [], []
                rename = Path.rename
                def attempt(path,target):
                    calls.append(path)
                    if len(calls)<=count:
                        if outcome=='competing' and len(calls)==count:
                            dest.mkdir()
                            (dest/'result').write_text('other')
                        exc = PermissionError('retry')
                        exc.winerror = code
                        raise exc
                    if outcome=='permanent':
                        raise OSError('permanent error')
                    return rename(path,target)
                def build():
                    with publish(dest) as draft:
                        executions.append(draft)
                        (draft/'result').write_text('ours')
                with patch.object(Path,'rename',new=attempt):
                    if outcome=='commit' and count<7:
                        build()
                    else:
                        with self.assertRaises(OSError):
                            build()
                expected = 'other' if outcome=='competing' else (
                    'ours' if outcome=='commit' and count<7 else None)
                self.assertEqual((dest/'result').read_text() if dest.exists() else None,expected)
                self.assertEqual(len(executions),1)
                self.assertEqual(len(calls),min(7,count+int(outcome!='competing')))
                self.assertEqual(set(calls),set(executions))
                self.assertFalse(executions[0].exists())

    def test_skill_manifest_contains_the_transitive_local_targets(self):
        # The property suite installs all client locations. Here compute the
        # edges against the manifest, independent of the live source tree.
        lines = (ROOT/'agents/skill-files.txt').read_text('utf8').splitlines()
        paths = set(lines)
        self.assertEqual(len(paths),len(lines))
        required = {p.relative_to(ROOT).as_posix() for p in (ROOT/'tests').glob('test_*.py')}
        for name in sorted(paths):
            doc = ROOT/name
            if doc.suffix.lower() != '.md':
                continue
            for raw in re.findall(r'\]\(([^)]+)\)',doc.read_text('utf-8-sig')):
                url = urlsplit(raw)
                if url.scheme or url.netloc or not url.path:
                    continue
                target = (doc.parent/unquote(url.path)).resolve(strict=True)
                self.assertTrue(target.is_file())
                required.add(target.relative_to(ROOT).as_posix())
        self.assertIn('tests/regressions.json',required)
        self.assertFalse(required - paths, sorted(required - paths))
        # Deleting only the manifest entry leaves a working checkout but
        # would sever an edge after installation. Test every missing target.
        from contextlib import redirect_stdout
        from io import StringIO
        sys.path.insert(0,str(ROOT/'scripts'))
        import install_skill
        with TemporaryDirectory() as td, redirect_stdout(StringIO()):
            src = Path(td)/'source'
            (src/'agents').mkdir(parents=True)
            (src/'tests').mkdir()
            (src/'SKILL.md').write_text('[Guide](tests/intro.md)')
            (src/'agents/openai.yaml').write_text('name: test')
            (src/'tests/intro.md').write_text('[Table](../tests/regressions.json#table)')
            (src/'tests/regressions.json').write_text('{}')
            with patch.object(install_skill,'ROOT',src):
                manifest = src/'agents/skill-files.txt'
                for guide, table in product(BITS,repeat=2):
                    manifest.write_text('SKILL.md\nagents/openai.yaml\nagents/skill-files.txt\n'
                                        +'tests/intro.md\n'*guide+'tests/regressions.json\n'*table)
                    if not (guide and table):
                        with self.assertRaises(ValueError):
                            install_skill.install(Path(td),'all')
                        self.assertEqual(list(Path(td).iterdir()),[src])
                install_skill.install(Path(td),'codex')
            out = Path(td)/install_skill.TARGETS['codex']/install_skill.NAME
            self.assertTrue((out/'SKILL.md').is_file())
            self.assertTrue((out/'tests/regressions.json').is_file())
