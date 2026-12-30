#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load_deps(*, fast_partition=False):
    deps = Path(__file__).resolve().parents[2] / "python_deps"
    if deps.exists():
        sys.path.insert(0, str(deps))
    import numpy as np
    from PIL import Image, ImageDraw
    if fast_partition:
        try:
            import cv2
        except ImportError:
            pass  # Standalone A1 installations may have only SciPy.
        else:
            return np, Image, ImageDraw, None
    from scipy import ndimage
    return np, Image, ImageDraw, ndimage


def read_gray(path, np, Image):
    return np.asarray(Image.open(path).convert("L"), dtype=np.uint8)


def nonwhite_bbox(gray, threshold, np):
    ink = gray < threshold
    xs = np.flatnonzero(ink.any(axis=0))
    ys = np.flatnonzero(ink.any(axis=1))
    if not len(xs):
        raise RuntimeError("No CAD linework was found in the closure helper raster")
    return int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1


def labels_for_closure(closure, config, ndimage, np):
    """One registration crop and 4-neighbour partition for all semantic passes."""
    rules = config["classification"]
    line_threshold = int(rules["line_threshold"])
    x0, y0, x1, y1 = nonwhite_bbox(closure, line_threshold, np)
    crop = closure[y0:y1, x0:x1]
    boundary = crop < line_threshold
    radius = int(rules["boundary_close_radius"])
    if ndimage is None:
        # Only the visual split uses this path. Preserve SciPy's zero padding
        # and 4-connectivity. The original classifier owns public region IDs.
        import cv2
        ink = boundary.astype(np.uint8)
        if radius:
            kernel = np.ones((3,3), np.uint8)
            ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, kernel, iterations=radius,
                                   borderType=cv2.BORDER_CONSTANT, borderValue=0)
            ink = cv2.dilate(ink, kernel)
        _, labels = cv2.connectedComponents(1 - ink, connectivity=4)
        return labels, (x0, y0, x1, y1)
    if radius:
        structure = ndimage.generate_binary_structure(2, 2)
        boundary = ndimage.binary_closing(boundary, structure=structure, iterations=radius)
        boundary = ndimage.binary_dilation(boundary, structure=structure, iterations=1)
    labels, _ = ndimage.label(~boundary, structure=ndimage.generate_binary_structure(2, 1))
    return labels, (x0, y0, x1, y1)


def enclosed_mask(line_mask, ndimage, np, minimum_area=100):
    boundary = ndimage.binary_closing(line_mask, structure=ndimage.generate_binary_structure(2, 2), iterations=2)
    boundary = ndimage.binary_dilation(boundary, iterations=1)
    labels, count = ndimage.label(~boundary, structure=ndimage.generate_binary_structure(2, 1))
    if count == 0:
        return np.zeros_like(line_mask, dtype=bool)
    areas = np.bincount(labels.ravel(), minlength=count + 1)
    outside = np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1]))
    keep = np.ones(count + 1, dtype=bool)
    keep[0] = False
    keep[outside] = False
    keep[areas < minimum_area] = False
    return keep[labels]


def choose_stable_site_candidate(plausible):
    """Use a stable area after the last large closure, not a nested early plateau."""
    start = 0
    for index, (previous, current) in enumerate(zip(plausible, plausible[1:])):
        # Normal dilation adds a thin border. A large jump often unlocks
        # the exterior of a nested parcel after the inner outline closed.
        if current[2] - previous[2] > max(.05, previous[2] * .15):
            start = index + 1
    for index in range(start, len(plausible) - 1):
        candidate = plausible[index]
        if abs(plausible[index + 1][2] - candidate[2]) <= candidate[2] * .03:
            return candidate
    if plausible:
        return plausible[-1]
    raise RuntimeError("site_boundary did not form a plausible closed interior after dashed-line repair")


def dashed_site_mask(line_mask, ndimage, np):
    boundary = line_mask.copy()
    margin = max(4, int(min(boundary.shape) * 0.003))
    boundary[:margin, :] = False
    boundary[-margin:, :] = False
    boundary[:, :margin] = False
    boundary[:, -margin:] = False
    frame_area = boundary.size
    radii = (2, 4, 8, 12, 16, 24, 32, 48)
    # The temporary closing brush must not become a permanent belt of land.
    # Pad first so that a parcel near the sheet edge is not eroded inward.
    pad = max(radii) + 1
    work = np.pad(boundary, pad)
    plausible = []
    for radius in radii:
        width = 2 * radius + 1
        joined = ndimage.maximum_filter(work, size=width, mode="constant", cval=0)
        filled = ndimage.binary_fill_holes(joined)
        candidates, count = ndimage.label(filled, structure=ndimage.generate_binary_structure(2, 1))
        if not count:
            continue
        areas = np.bincount(candidates.ravel(), minlength=count + 1)
        interiors = set(np.unique(candidates[filled & ~joined]))
        for label_id in np.argsort(areas[1:])[::-1] + 1:
            if label_id not in interiors:
                continue
            # Match the same square brush used for closing and measure the restored
            # parcel, not the inflated area. True enclosure was checked above.
            restored = ndimage.minimum_filter(candidates == label_id, size=width,
                                               mode="constant", cval=0)[pad:-pad, pad:-pad]
            ratio = float(restored.sum()) / float(frame_area)
            if 0.10 <= ratio <= 0.90:
                # Components come from binary_fill_holes already. Avoid keeping
                # eight full-resolution masks alive in an A1 job.
                packed = np.packbits(restored)
                plausible.append((packed, radius, ratio))
                break
    # Do not accept the first merely plausible mask. Dashed outer boundaries
    # can close before a branch or nested outline that cuts through the project
    # core. Choose the first repair radius whose area has reached a stable
    # plateau at the next radius; this preserves the smallest useful expansion
    # while preventing a large artificial interior hole.
    packed, radius, ratio = choose_stable_site_candidate(plausible)
    site = np.unpackbits(packed, count=frame_area).reshape(boundary.shape)
    return site.view(np.bool_), radius, ratio


def main() -> None:
    parser = argparse.ArgumentParser(description="Classify closed CAD regions from semantic evidence rasters.")
    parser.add_argument("--raster-manifest", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--preview", required=True)
    parser.add_argument("--magic-wand-helper")
    args = parser.parse_args()

    np, Image, ImageDraw, ndimage = load_deps()
    raster = json.loads(Path(args.raster_manifest).read_text(encoding="utf-8"))
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    rules = config["classification"]
    roles = raster["roles"]
    if "select_all" not in roles:
        raise RuntimeError("Raster manifest is missing select_all")

    closure = read_gray(roles["select_all"]["png"], np, Image)
    line_threshold = int(rules["line_threshold"])
    labels, (x0, y0, x1, y1) = labels_for_closure(closure, config, ndimage, np)
    crop = closure[y0:y1, x0:x1]
    count = int(labels.max())
    areas = np.bincount(labels.ravel(), minlength=count + 1)

    site_mask = None
    site_repair = None
    if "site_boundary" in roles:
        site_gray = read_gray(roles["site_boundary"]["png"], np, Image)[y0:y1, x0:x1]
        site_mask, site_radius, site_ratio = dashed_site_mask(site_gray < line_threshold, ndimage, np)
        site_repair = {"closing_radius_analysis_px": site_radius, "area_ratio": round(site_ratio, 6)}

    # Anything connected to the crop edge is outside the registration frame.
    edge_labels = set(np.unique(np.concatenate((labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]))).tolist())
    hard_materials = ("hard_light", "hard_medium", "hard_dark")
    evidence = {}
    evidence_threshold = int(rules["evidence_threshold"])
    for semantic in ("building", "water", "runway", *hard_materials, "hard", "lawn", "shrub"):
        role = f"evidence_{semantic}"
        if role not in roles:
            evidence[semantic] = np.zeros_like(labels, dtype=bool)
            continue
        gray = read_gray(roles[role]["png"], np, Image)[y0:y1, x0:x1]
        raw = gray < evidence_threshold
        if semantic == "building":
            mask = enclosed_mask(raw, ndimage, np, minimum_area=max(100, int(rules["minimum_region_pixels"])))
        elif semantic in ("water", "lawn", "shrub"):
            mask = np.zeros_like(raw, dtype=bool)
            boundary_role = f"evidence_{semantic}_boundary"
            pattern_role = f"evidence_{semantic}_pattern"
            if boundary_role in roles:
                boundary_gray = read_gray(roles[boundary_role]["png"], np, Image)[y0:y1, x0:x1]
                mask |= enclosed_mask(boundary_gray < evidence_threshold, ndimage, np, minimum_area=max(50, int(rules["minimum_region_pixels"])))
            if pattern_role in roles:
                pattern_gray = read_gray(roles[pattern_role]["png"], np, Image)[y0:y1, x0:x1]
                mask |= ndimage.binary_dilation(pattern_gray < evidence_threshold, iterations=2)
        else:
            mask = ndimage.binary_dilation(raw, iterations=2)
        evidence[semantic] = mask

    counts = {}
    for semantic, mask in evidence.items():
        counts[semantic] = np.bincount(labels[mask], minlength=count + 1)

    scale = 600.0 / float(raster["dpi"])
    min_area = int(rules["minimum_region_pixels"])
    min_count = int(rules["minimum_evidence_pixels"])
    min_density = float(rules["minimum_evidence_density"])
    slices = ndimage.find_objects(labels)
    region_items = []
    unknown = []
    palette = {"building": (252, 252, 248), "hard_light": (212, 213, 208), "hard_medium": (167, 169, 162), "hard_dark": (115, 118, 111), "hard": (167, 169, 162), "runway": (190, 145, 79), "lawn": (169, 214, 142), "shrub": (86, 138, 82), "water": (121, 188, 216), "unknown": (235, 102, 102)}
    preview = Image.new("RGB", (crop.shape[1], crop.shape[0]), "white")
    preview_pixels = np.asarray(preview).copy()

    for label_id in range(1, count + 1):
        area = int(areas[label_id])
        if label_id in edge_labels or area < min_area:
            continue
        sl = slices[label_id - 1]
        if sl is None:
            continue
        sy, sx = sl
        local = labels[sy, sx] == label_id
        if site_mask is not None:
            site_overlap = int((site_mask[sy, sx] & local).sum()) / float(max(area, 1))
            if site_overlap < 0.5:
                continue
        raw_counts = {name: int(values[label_id]) for name, values in counts.items()}
        densities = {name: raw_counts[name] / float(max(area, 1)) for name in raw_counts}

        # Specific CAD evidence wins over generic vegetation fallback.
        if densities["building"] >= 0.45:
            semantic = "building"
        elif densities["water"] >= 0.12 or (raw_counts["water"] >= max(20, min_count * 4) and densities["water"] >= min_density):
            semantic = "water"
        elif densities["runway"] >= 0.025 or (raw_counts["runway"] >= max(12, min_count * 3) and densities["runway"] >= min_density):
            semantic = "runway"
        elif any(densities[name] >= 0.025 or (raw_counts[name] >= max(12, min_count * 3) and densities[name] >= min_density) for name in hard_materials):
            semantic = max(hard_materials, key=lambda name: (densities[name], raw_counts[name]))
        elif densities["shrub"] >= 0.12 or (raw_counts["shrub"] >= max(12, min_count * 3) and densities["shrub"] >= min_density):
            semantic = "shrub"
        elif densities["lawn"] >= 0.18:
            semantic = "lawn"
        else:
            qualified = [name for name in ("runway", *hard_materials, "hard", "shrub", "lawn") if raw_counts[name] >= min_count and densities[name] >= min_density]
            semantic = qualified[0] if qualified else None
        if semantic is None:
            strong = sorted(raw_counts, key=lambda name: raw_counts[name], reverse=True)
            if strong and raw_counts[strong[0]] >= max(12, min_count * 3):
                semantic = strong[0]
        frame_area = crop.shape[0] * crop.shape[1]
        if semantic is None and area < frame_area * 0.12:
            semantic = "lawn" if rules.get("fallback", "green") == "green" else rules.get("fallback", "lawn")
        if semantic is None:
            unknown.append({"label": label_id, "area_analysis_px": area, "counts": raw_counts, "densities": densities})
            continue

        distance = ndimage.distance_transform_edt(local)
        py_local, px_local = np.unravel_index(int(distance.argmax()), distance.shape)
        px = int(sx.start + px_local)
        py = int(sy.start + py_local)
        bounds_analysis = [int(sx.start + x0), int(sy.start + y0), int(sx.stop + x0), int(sy.stop + y0)]
        item = {
            "id": f"region-{label_id:04d}",
            "class": semantic,
            "seed_600dpi": [round((px + x0 + 0.5) * scale, 2), round((py + y0 + 0.5) * scale, 2)],
            "bounds_600dpi": [round(v * scale, 2) for v in bounds_analysis],
            "area_600dpi": round(area * scale * scale, 2),
            "area_analysis_px": area,
            "evidence_counts": raw_counts,
            "evidence_density": {k: round(v, 7) for k, v in densities.items()}
        }
        region_items.append(item)
        preview_pixels[sy, sx][local] = palette[semantic]

    preview = Image.fromarray(preview_pixels, mode="RGB")
    draw = ImageDraw.Draw(preview)
    for item in region_items:
        sx600, sy600 = item["seed_600dpi"]
        sxp = int(sx600 / scale - x0)
        syp = int(sy600 / scale - y0)
        draw.ellipse((sxp - 2, syp - 2, sxp + 2, syp + 2), fill=(20, 20, 20))
    preview.save(args.preview, quality=95)

    magic_wand_helper = None
    if args.magic_wand_helper:
        import io
        import fitz
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        Image.MAX_IMAGE_PIXELS = None

        select_pdf = fitz.open(roles["select_all"]["pdf"])
        media_box = select_pdf[0].rect
        select_pdf.close()
        target_width = int(round(media_box.width * 600.0 / 72.0))
        target_height = int(round(media_box.height * 600.0 / 72.0))
        helper_pixels = np.full(closure.shape, 255, dtype=np.uint8)
        helper_pixels[y0:y1, x0:x1][labels == 0] = 0
        magic_wand_helper = str(Path(args.magic_wand_helper).resolve())
        helper_image = Image.fromarray(helper_pixels, mode="L").convert("1").resize(
            (target_width, target_height),
            Image.Resampling.NEAREST,
        )
        stream = io.BytesIO()
        helper_image.save(stream, format="PNG", optimize=True)
        helper_pdf = canvas.Canvas(
            magic_wand_helper,
            pagesize=(media_box.width, media_box.height),
            pageCompression=1,
            pdfVersion=(1, 4),
        )
        helper_pdf.drawImage(
            ImageReader(io.BytesIO(stream.getvalue())),
            0,
            0,
            width=media_box.width,
            height=media_box.height,
            preserveAspectRatio=False,
        )
        helper_pdf.showPage()
        helper_pdf.save()

    classes = {}
    helper = "魔棒辅助-统一闭合边界"
    for semantic in ("building", "hard_light", "hard_medium", "hard_dark", "hard", "runway", "lawn", "shrub", "water"):
        members = [item for item in region_items if item["class"] == semantic]
        classes[semantic] = {
            "helper": helper,
            "points": [item["seed_600dpi"] for item in members],
            "regions": members,
            "tolerance": 0,
            "bounds_tolerance": int(rules["selection_bounds_tolerance_px_600dpi"]),
            "area_ratio_min": float(rules["selection_area_ratio_min"]),
            "area_ratio_max": float(rules["selection_area_ratio_max"])
        }
    result = {
        "analysis_dpi": raster["dpi"],
        "photoshop_dpi": 600,
        "scale": scale,
        "canvas_analysis_px": raster["size"],
        "registration_bbox_analysis_px": [x0, y0, x1, y1],
        "site_boundary_role": "site_boundary" if site_mask is not None else None,
        "site_boundary_repair": site_repair,
        "region_count": len(region_items),
        "unknown_count": len(unknown),
        "classes": classes,
        "unknown": unknown,
        "preview": str(Path(args.preview).resolve()),
        "magic_wand_helper": magic_wand_helper
    }
    output = Path(args.output).resolve()
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
