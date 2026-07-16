#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load_deps():
    deps = Path(__file__).resolve().parents[2] / "python_deps"
    if deps.exists():
        sys.path.insert(0, str(deps))
    import numpy as np
    from PIL import Image, ImageDraw
    from scipy import ndimage
    return np, Image, ImageDraw, ndimage


def labels_for_closure(gray, config, ndimage, np):
    threshold = int(config["classification"]["line_threshold"])
    ys, xs = np.nonzero(gray < threshold)
    if not len(xs):
        raise RuntimeError("The select_all raster has no linework")
    x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    boundary = gray[y0:y1, x0:x1] < threshold
    radius = int(config["classification"]["boundary_close_radius"])
    if radius:
        structure = ndimage.generate_binary_structure(2, 2)
        boundary = ndimage.binary_closing(boundary, structure=structure, iterations=radius)
        boundary = ndimage.binary_dilation(boundary, structure=structure, iterations=1)
    labels, _ = ndimage.label(~boundary, structure=ndimage.generate_binary_structure(2, 1))
    return labels, (x0, y0, x1, y1)


def kmeans_1d(values, np):
    if len(values) < 3 or len(np.unique(values)) < 3:
        raise RuntimeError("Visual paving evidence has fewer than three distinct texture levels")
    centers = np.quantile(values, [0.2, 0.5, 0.8]).astype(float)
    for _ in range(60):
        distances = np.abs(values[:, None] - centers[None, :])
        assignment = distances.argmin(axis=1)
        updated = centers.copy()
        for index in range(3):
            members = values[assignment == index]
            if len(members):
                updated[index] = float(members.mean())
        if np.allclose(updated, centers, atol=1e-5):
            break
        centers = updated
    order = np.argsort(centers)
    labels = np.empty(3, dtype=int)
    for rank, original in enumerate(order):
        labels[original] = rank
    return assignment, centers, labels


def main() -> None:
    parser = argparse.ArgumentParser(description="Split generic hardscape regions into three paving materials using texture image features.")
    parser.add_argument("--classification", required=True)
    parser.add_argument("--raster-manifest", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--preview", required=True)
    args = parser.parse_args()

    np, Image, ImageDraw, ndimage = load_deps()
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
    texture = texture[y0:y1, x0:x1]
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
        region_mask = labels == label
        gray = texture[region_mask].astype(float)
        ink = 255.0 - gray
        coverage = float((gray < 238.0).mean())
        score = float(ink.mean() + coverage * 80.0)
        scores.append(score)
        records.append((region, label, score, coverage))

    assignments, centers, ranks = kmeans_1d(np.asarray(scores), np)
    class_names = ("hard_light", "hard_medium", "hard_dark")
    base = dict(classification["classes"]["hard"])
    groups = {name: [] for name in class_names}
    region_materials: list[tuple[int, str]] = []
    for index, (region, _, score, coverage) in enumerate(records):
        material = class_names[int(ranks[int(assignments[index])])]
        item = dict(region)
        item["class"] = material
        item["visual_texture_score"] = round(score, 5)
        item["visual_texture_coverage"] = round(coverage, 6)
        groups[material].append(item)
        region_materials.append((records[index][1], material))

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
    pixels = np.asarray(preview).copy()
    colors = {"hard_light": (212, 213, 208), "hard_medium": (167, 169, 162), "hard_dark": (115, 118, 111)}
    for label, material in region_materials:
        pixels[labels == label] = colors[material]
    preview = Image.fromarray(pixels, mode="RGB")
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
