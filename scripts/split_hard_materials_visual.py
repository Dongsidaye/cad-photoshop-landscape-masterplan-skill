#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

if __package__:
    from .classify_regions import labels_for_closure, load_deps
else:
    from classify_regions import labels_for_closure, load_deps


def kmeans_1d(values, np):
    distinct = np.unique(values)
    if len(distinct) < 3:
        raise RuntimeError("Visual paving evidence has fewer than three distinct texture levels")
    # Preserve the previous solution when all buckets are populated. For
    # coincident quantiles, retry from three observed values instead.
    initial = np.quantile(values, [0.2, 0.5, 0.8])
    for start in (initial, distinct[[0, len(distinct)//2, -1]]):
        centers = start.astype(float)
        for _ in range(60):
            assignment = np.abs(values[:, None] - centers).argmin(axis=1)
            updated = centers.copy()
            for index in range(3):
                members = values[assignment == index]
                if len(members):
                    updated[index] = float(members.mean())
            if np.allclose(updated, centers, atol=1e-5):
                break
            centers = updated
        if len(np.unique(assignment)) == 3:
            break
    else:
        raise RuntimeError("The three paving clusters collapsed; inspect texture levels")
    labels = np.argsort(np.argsort(centers))
    return assignment, centers, labels


def main() -> None:
    parser = argparse.ArgumentParser(description="Split generic hardscape regions into three paving materials using texture image features.")
    parser.add_argument("--classification", required=True)
    parser.add_argument("--raster-manifest", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--preview", required=True)
    args = parser.parse_args()

    np, Image, ImageDraw, ndimage = load_deps(fast_partition=True)
    classification = json.loads(Path(args.classification).read_text(encoding="utf-8"))
    raster = json.loads(Path(args.raster_manifest).read_text(encoding="utf-8"))
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    hard_regions = list(classification["classes"].get("hard", {}).get("regions", []))
    if not hard_regions:
        raise RuntimeError("The classification has no generic hardscape regions to split")
    if "select_all" not in raster["roles"] or "texture_hard" not in raster["roles"]:
        raise RuntimeError("Raster manifest requires select_all and texture_hard")

    closure = np.asarray(Image.open(raster["roles"]["select_all"]["png"]).convert("L"), dtype=np.uint8)
    texture = np.asarray(Image.open(raster["roles"]["texture_hard"]["png"]).convert("L"), dtype=np.uint8)
    labels, (x0, y0, x1, y1) = labels_for_closure(closure, config, ndimage, np)
    if texture.shape != closure.shape:
        raise RuntimeError("Closure and texture must have the same canvas")
    texture = texture[y0:y1, x0:x1]
    # Aggregate once per component. Multiple seeds may refer to the same
    # connected region, including a large component spanning the page.
    flat = labels.ravel()
    areas = np.bincount(flat)
    ink = np.bincount(flat, weights=(255 - texture).ravel())
    covered = np.bincount(flat, weights=(texture < 238).ravel())
    scale = float(classification["scale"])
    scores: list[float] = []
    records: list[tuple[dict, int, float, float]] = []
    for region in hard_regions:
        sx, sy = region["seed_600dpi"]
        px = int(round(sx / scale - 0.5)) - x0
        py = int(round(sy / scale - 0.5)) - y0
        if not (0 <= px < labels.shape[1] and 0 <= py < labels.shape[0]):
            raise RuntimeError(f"Hard region seed is outside the closure raster: {region['id']}")
        label = int(labels[py, px])
        if label == 0:
            raise RuntimeError(f"Hard region seed hits the closure boundary: {region['id']}")
        coverage = float(covered[label] / areas[label])
        score = float(ink[label] / areas[label] + coverage * 80.0)
        scores.append(score)
        records.append((region, label, score, coverage))

    assignments, centers, ranks = kmeans_1d(np.asarray(scores), np)
    class_names = ("hard_light", "hard_medium", "hard_dark")
    base = dict(classification["classes"]["hard"])
    groups = {name: [] for name in class_names}
    material_ids = np.zeros(len(areas), dtype=np.uint8)
    for index, (region, label, score, coverage) in enumerate(records):
        material = class_names[int(ranks[int(assignments[index])])]
        item = dict(region)
        item["class"] = material
        item["visual_texture_score"] = round(score, 5)
        item["visual_texture_coverage"] = round(coverage, 6)
        groups[material].append(item)
        material_ids[label] = int(ranks[assignments[index]]) + 1

    classification["classes"]["hard"] = dict(base, points=[], regions=[])
    for name in class_names:
        classification["classes"][name] = dict(base, points=[item["seed_600dpi"] for item in groups[name]], regions=groups[name])
    classification["hard_visual_clusters"] = {
        "method": "texture_hard.mean_ink_plus_coverage.kmeans_1d",
        "centers": [round(float(value), 5) for value in centers],
        "ordered": {class_names[rank]: round(float(centers[index]), 5) for index, rank in enumerate(ranks)},
        "counts": {name: len(groups[name]) for name in class_names},
    }

    preview = Image.open(classification["preview"]).convert("RGB")
    if preview.size != (labels.shape[1], labels.shape[0]):
        raise RuntimeError(f"Classification preview size {preview.size} does not match closure labels {(labels.shape[1], labels.shape[0])}")
    colors = np.array([(0,0,0), (212,213,208), (167,169,162), (115,118,111)], dtype=np.uint8)
    ids = material_ids[labels]
    # Keep all unclassified pixels and boundary artwork from the input.
    preview.paste(Image.fromarray(colors[ids]), mask=Image.fromarray(ids != 0))
    draw = ImageDraw.Draw(preview)
    for name, group in classification["classes"].items():
        for item in group.get("regions", []):
            sx, sy = item["seed_600dpi"]
            x = int(sx / scale - x0)
            y = int(sy / scale - y0)
            draw.ellipse((x - 2, y - 2, x + 2, y + 2), fill=(20, 20, 20))
    Path(args.output).resolve().write_text(json.dumps(classification, ensure_ascii=False, indent=2), encoding="utf-8")
    preview.save(args.preview, quality=95)
    print(args.output)


if __name__ == "__main__":
    main()
