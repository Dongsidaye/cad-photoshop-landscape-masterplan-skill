"""Read-only error attribution for a frozen registered revision. Never imported by generation."""
import argparse
import json
from pathlib import Path

import numpy as np

from registered import confirm_snapshot, load_json, local, raster, require, verify_revision
from studio.surfaces import fingerprint


REGIONS = ('excluded', 'siteGaps', 'siteMarked', 'siteUnmarked',
           'extensionGaps', 'extensionMarked', 'extensionUnmarked')


def counts(matrix):
    # Axes are reference and prediction. Unknown reference is never paper.
    real = matrix[1:255]
    matched = int(real[:, 1:255].trace())
    reference = int(real.sum())
    missed = int(real[:, (0, 255)].sum())
    extra = int(matrix[0, 1:255].sum())
    denominator = reference + extra
    return dict(pixels=int(matrix.sum()), reference=reference, matched=matched,
                wrong=reference-matched-missed, missed=missed, extra=extra,
                unseen=int(matrix[:255, 255].sum()), unknownReference=int(matrix[255].sum()),
                fillOnUnknown=int(matrix[255, 1:255].sum()), loss=denominator-matched,
                matchOnUnion=matched/denominator if denominator else None)


def face_counts(truth, owners, values, seen, rows, *, budget=64*1024**2):
    """Bound the face histogram by counting disjoint code batches in turn."""
    n = len(values)
    width = max(1, budget // (4*n))
    size = np.zeros(n, np.int64)
    best, correct = size.copy(), size.copy()
    codes = np.flatnonzero(seen[:255])
    for start in range(0, len(codes), width):
        group = codes[start:start+width]
        lut = np.full(256, -1, np.int32)
        lut[group] = np.arange(len(group))
        hist = np.zeros((n, len(group)), np.int32)
        for sl in rows:
            column, face = lut[truth[sl]], owners[sl]
            use = (face != 0) & (column >= 0)
            keys, counts = np.unique(face[use]*len(group) + column[use], return_counts=True)
            hist.reshape(-1)[keys] += counts
        size += hist.sum(axis=1)
        best = np.maximum(best, hist.max(axis=1))
        # An abstention misses a material but adds no paint on paper.
        cols = lut[np.where(values == 255, 0, values)]
        ids = np.flatnonzero(cols >= 0)
        correct[ids] = hist[ids, cols[ids]]
    return size, best, correct


def breakdown(truth, predicted, site, display, owners, marked, values, *, tile_rows=256):
    """Attribute known errors once. Minimum loss holds owners and all gap pixels fixed."""
    require(type(tile_rows) is int and tile_rows > 0 and truth.ndim == 2 and truth.size > 0
            and all(a.shape == truth.shape for a in (predicted, site, display, owners))
            and site.dtype == display.dtype == marked.dtype == np.bool_
            and truth.dtype == predicted.dtype == values.dtype == np.uint8
            and owners.dtype == np.int32 and marked.ndim == 1 and marked.size > 0
            and values.shape == marked.shape and not marked[0], '参考与分面数据类型或尺寸不一致')
    table = np.zeros((len(REGIONS), 256, 256), np.int64)
    require(truth.size <= 300000000 and len(values) <= 1000001, '评估网格超出分面上限')
    rows = [slice(y, y+tile_rows) for y in range(0, len(truth), tile_rows)]
    for sl in rows:
        idx, a, b = owners[sl], truth[sl], predicted[sl]
        require(idx.min() >= 0 and idx.max() < len(marked), '分面编号超出范围')
        require(not np.any((~display[sl]) & ((idx != 0) | (b != 0)))
                and not np.any((idx != 0) & (b != values[idx])), '显示范围或面内材质改变')
        # Grouped confusion counts across disjoint sets. Zero may denote
        # either an excluded pixel or an in-scope cut with no interior owner.
        group = 1 + 3 * (~site[sl]).astype(np.int32)
        group += (idx != 0) * (2 - marked[idx].astype(np.int32))
        group[~display[sl]] = 0
        packed = (group * 256 + a) * 256 + b
        table += np.bincount(packed.ravel(), minlength=table.size).reshape(table.shape)
    size, best, correct = face_counts(truth, owners, values, table.any(axis=(0, 2)), rows)
    minimum, excess = size - best, best - correct
    loss = minimum + excess
    groups = {k: counts(t) for k, t in zip(REGIONS, table)}
    parts = {}
    for key, select, slot in [('marked', marked, 2), ('unmarked', ~marked, 3)]:
        section = counts(table[slot] + table[slot+3])
        section.update(minimumLoss=int(minimum[select].sum()), excessLoss=int(excess[select].sum()),
                       mixedFaces=int(np.count_nonzero(select & (minimum > 0))))
        require(section['loss'] == section['minimumLoss'] + section['excessLoss'], '分面损失分解不守恒')
        parts[key] = section
    split = dict(excluded=groups['excluded']['loss'],
                 gaps=groups['siteGaps']['loss'] + groups['extensionGaps']['loss'],
                 mixed=int(minimum.sum()), marked=parts['marked']['excessLoss'],
                 unmarked=parts['unmarked']['excessLoss'])
    total = counts(table.sum(axis=0))
    require(sum(split.values()) == total['loss'], '全图损失分解不守恒')
    worst = [dict(face=int(k), marked=bool(marked[k]), predicted=int(values[k]),
                  knownPixels=int(size[k]), loss=int(loss[k]), minimumLoss=int(minimum[k]),
                  excessLoss=int(excess[k]))
             for k in np.argsort(-loss, kind='stable')[:20] if loss[k]]
    return dict(total=total, regions=groups, interiors=parts, decomposition=split, worst=worst)


def template(root):
    audit = load_json(root/'audit.json')
    return dict(schema=1, source=audit['source'], owners=audit['owners'],
                legend=audit['settings']['legend'], truth='truth.png')


def evaluate(root, manifest):
    root = root.resolve(strict=True)
    manifest = manifest.resolve(strict=True)
    require(not manifest.is_relative_to(root), '评估资料必须留在封存目录外')
    expected = template(root)
    supplied = load_json(manifest)
    require(isinstance(supplied, dict) and type(supplied.get('schema')) is int
            and supplied == {**expected, 'truth': supplied.get('truth')}, '参考图的来源、分面或图例不一致')
    path = local(manifest.parent, supplied['truth'])
    require(not path.is_relative_to(root) and not path.samefile(root/'materials.png'),
            '不可使用本版输出充当独立参考')
    frozen = {}
    receipt = verify_revision(root, snapshot=frozen)
    owners = frozen['owners']
    truth = raster(manifest.parent, supplied['truth'], owners.shape)
    allowed = np.zeros(256, bool)
    allowed[[255, *map(int, expected['legend'])]] = True
    for start in range(0, len(truth), 256):
        require(allowed[truth[start:start+256]].all(), '参考中存在未知材质编号')
    result = breakdown(truth, frozen['material'], frozen['site'], frozen['display'],
                       owners, frozen['marked'], frozen['values'])
    confirm_snapshot(root, frozen)
    require(template(root) == expected and frozen['audit']['source'] == expected['source']
            and frozen['audit']['owners'] == expected['owners'], '评估期间版本改变')
    truth_digest = fingerprint(truth)
    result.update(revision=frozen['seal'], source=expected['source'], owners=expected['owners'],
                  truthDigest=truth_digest, materialDigest=receipt['materialDigest'],
                  identicalToOutput=truth_digest == receipt['materialDigest'], independenceVerified=False,
                  releaseReady=False)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='独立评估已封存的彩平，不填色、不保存样本')
    parser.add_argument('revision', type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--template', action='store_true', help='输出评估文件模板')
    group.add_argument('--reference', type=Path, help='独立参考配置 JSON')
    args = parser.parse_args()
    if args.template:
        verify_revision(args.revision)
        data = template(args.revision)
    else:
        data = evaluate(args.revision, args.reference)
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
