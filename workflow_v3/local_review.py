"""Apply explicit corrections to verified faces without retraining distant predictions."""
from shutil import copyfile

import cv2
import numpy as np

from studio.common import hash_file, load, read
from studio.surfaces import bind_review, fingerprint, review_summary

FILES = {'parent-seal.json', 'parent-faces.npz', 'parent-materials.png', 'parent-audit.json'}


def compatible(parent, audit):
    def signature(checks):
        return [[c[k] for k in ('name', 'clip', 'points', 'codes')] for c in checks]
    keys = ('source', 'owners', 'interiorFaces', 'requiredCodes', 'hops', 'closeArea')
    check(all(parent[key] == audit[key] for key in keys)
          and {str(k):v for k,v in audit['settings']['legend'].items()} == parent['settings']['legend']
          and signature(audit['checks']) == signature(parent['checks']), '局部改判须沿用原图例、传播、补洞与检查项')


def check(condition, message):
    if not condition:
        raise ValueError(message)


def check_binding(observations, expected, previous, old, marked, values):
    """Enforce the same provenance for new decisions and offline replay."""
    check(not np.any(previous & ~marked), '局部复核不能撤销旧样本。撤销后请使用常规重算。')
    if 'reviewBase' in observations:
        check(observations['reviewBase'] == expected or
              (np.array_equal(values, old) and np.array_equal(marked, previous)),
              '样本来自另一版复核页，请从当前父版本重新下载')
    else:
        check(not np.any(previous & (values != old)),
              '旧格式样本只能追加，覆盖已确认材质需要当前复核页导出的样本')


def overlay(state, owners, source, legend, required, observations, end, stats):
    old = state['audit']
    n = len(stats)
    check(old['source'] == source and np.array_equal(owners, state['owners'])
          and old['requiredCodes'] == required and np.array_equal(stats[:, 4], state['area'])
          and old.get('firstExteriorFace', n) == end, '局部复核的来源、分面或必采类别变更')
    labels, marked = bind_review(owners, source, list(legend), np.zeros(n, np.uint8), observations)
    values = np.where(marked, labels, state['values'])
    binding = dict(faces=state['files']['faces.npz'], material=old['materialDigest'])
    check_binding(observations, binding, state['marked'], state['values'], marked, values)
    margin = state['margin'].copy()
    margin[marked] = 1
    queue = state['queue']
    check(queue.ndim == 1 and queue.dtype.kind in 'iu'
          and np.array_equal(np.sort(queue), np.flatnonzero(~state['marked'])[1:]), '旧复核队列与样本不符')
    queue = queue[~marked[queue]]
    observed = set(values[:end][marked[:end]].tolist())
    missing = sorted(set(legend) - observed)
    audit = review_summary(stats[1:, 4], np.zeros(n-1, bool), missing=len(missing))
    audit.update(interiorFaces=n-1, evidenceFaces=int(marked.sum()), unseenFaces=len(queue),
                 evidencePixels=int(stats[marked, 4].sum()), missingCodes=missing,
                 modelTrained=False, status='proposal', disputedVotes=0)
    # Keep unresolved CAD conflicts for the frozen, unedited faces. A mixed
    # shape still needs a split even when given a sample for display.
    if 'conflictFaces' in old:
        for key in ('cadVetoes', 'splitCandidates', 'mixedFaces', 'unmatched'):
            audit[key] = old[key]
        for name in ('conflictFaces', 'blockedCadFaces'):
            audit[name] = [i for i in old[name] if not marked[i]]
        audit['ruleModelConflicts'] = len(audit['conflictFaces'])
        audit['sampledMixedFaces'] = int(marked[old['splitCandidates']].sum())
    return values, marked, margin, queue, audit, sorted(set(required) - observed)


def compare(owners, material, marked, values, claims, before, domain, hops, close, nearest):
    """Certify changes by owner. Repairs may only change next to affected gaps."""
    check(claims.shape == (len(values), 2) and claims.dtype == np.uint8
          and np.all(claims[:, 1] <= 1) and claims[0, 1] == 0 and claims[0, 0] == 255
          and before.shape == owners.shape and before.dtype == np.uint8, '局部复核的父版数据无效')
    old, previous = claims[:, 0], claims[:, 1].astype(bool)
    added = marked & ~previous
    changed = values != old
    check(not np.any((changed | previous) & ~marked), '存在未确认的跨面修改或遗失的旧样本')
    for start in range(0, len(owners), 384):
        sl = slice(start, start+384)
        ids = owners[sl]
        check(not np.any((ids != 0) & (before[sl] != old[ids])), '父版决定与材质栅格不符')
    diff = material != before
    gap = diff & (owners == 0)
    if gap.any():
        near = nearest(owners, changed | added, domain, hops)
        far = gap & ~near
        if far.any():
            check(close > 0, '非关联线稿发生改色')
            # Closing can affect an entire previously or newly filled hole.
            # No detached changed component is allowed even if tiny.
            n, ids, stats, _ = cv2.connectedComponentsWithStats(far.astype('u1'), connectivity=4)
            rim = cv2.dilate(near.astype('u1'), cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3)))
            linked = np.unique(ids[far & (rim != 0)])
            check(len(linked) == n-1 and np.all(stats[1:, 4] <= close), '有孤立或超限的补洞改色')
    return dict(parentMaterial=fingerprint(before), parentClaims=fingerprint(claims),
                addedFaces=np.flatnonzero(added).tolist(), changedFaces=np.flatnonzero(changed).tolist(),
                changedPixels=int(diff.sum()), gapPixels=int(gap.sum()))


def record(root, state, audit, owners, material, marked, values, domain, nearest):
    parent = state['audit']
    compatible(parent, audit)
    claims = np.column_stack((state['values'], state['marked'])).astype(np.uint8)
    before = state['material']
    receipt = compare(owners, material, marked, values, claims, before, domain, audit['hops'],
                      audit['closeArea'], nearest)
    audit['localEdit'] = dict(parentSeal=state['seal'], **receipt)
    for name in ('faces.npz', 'materials.png', 'seal.json', 'audit.json'):
        copyfile(state['root']/name, root/('parent-'+name))
        digest = state['seal'] if name == 'seal.json' else state['files'][name]
        check(hash_file(root/('parent-'+name)) == digest, '保存过程中父版证据发生变化')


def verify(root, manifest, audit, owners, material, marked, values, domain, nearest, observations):
    present = FILES & set(manifest)
    if not present and 'localEdit' not in audit:
        return
    report = audit.get('localEdit')
    check(present == FILES and isinstance(report, dict) and audit['modelTrained'] is False,
          '缺少局部改判证据')
    seal = report.get('parentSeal')
    check(isinstance(seal, str) and len(seal) == 64 and all(c in '0123456789abcdef' for c in seal),
          '父版封存编号无效')
    check(hash_file(root/'parent-seal.json') == seal, '父版封存摘要不符')
    parent = read(root/'parent-seal.json')
    check(isinstance(parent, dict)
          and all(parent.get(key) == manifest['parent-'+key] for key in ('faces.npz', 'materials.png', 'audit.json'))
          and parent.get('owners.npy') == manifest['owners.npy'], '父版归属与物料未绑定')
    for name in ('site.png', 'display.png', 'source-inputs.json'):
        if name in ('site.png', 'display.png') or name in parent:
            check(parent.get(name) == manifest.get(name), '局部改判改变了父版的地块或显示范围')
    parent_info = read(root/'parent-audit.json')
    compatible(parent_info, audit)
    for name in ('conflictFaces', 'blockedCadFaces'):
        expected = [i for i in parent_info.get(name, []) if marked.size > i > 0 and not marked[i]]
        check(audit.get(name, []) == expected, '父版未解决的争议面发生改变')
    for name in ('splitCandidates', 'cadVetoes', 'mixedFaces'):
        check(audit.get(name) == parent_info.get(name), '父版混合面或几何冲突记录丢失')
    check(parent_info['materialDigest'] == report['parentMaterial'], '父版材质编号摘要不符')
    with np.load(root/'parent-faces.npz', allow_pickle=False) as table:
        check(table['values'].dtype == np.uint8 and table['marked'].dtype == bool
              and table['values'].shape == values.shape == table['marked'].shape,
              '父版分面数据类型不符')
        claims = np.column_stack((table['values'], table['marked'])).astype(np.uint8)
    binding = dict(faces=parent['faces.npz'], material=parent_info['materialDigest'])
    check_binding(observations, binding, claims[:, 1].astype(bool), claims[:, 0], marked, values)
    before = load(root/'parent-materials.png')
    repeated = compare(owners, material, marked, values, claims, before, domain,
                       audit['hops'], audit['closeArea'], nearest)
    check(report == dict(parentSeal=seal, **repeated), '局部改判与父版差异不符')
