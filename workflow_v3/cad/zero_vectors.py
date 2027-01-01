"""Rasterize independent semantic ink for the zero-sample CAD workflow."""

from collections import Counter, defaultdict
from dataclasses import replace
from math import ceil, isfinite
from pathlib import Path, PureWindowsPath
from ezdxf.xclip import XClip
from ezdxf.math import Matrix44

import cv2
import ezdxf
import numpy as np
from ezdxf import bbox, transform
from ezdxf.math import Vec3
from shapely.errors import GEOSException

from .extract import model_units, sha256, source_dxf
from .geometry import (
    FRAME_LAYERS,
    HATCH_TYPES,
    LINE_TYPES,
    CanvasTransform,
    find_frame,
    geometry_records,
    hatch_strokes,
    layer_state,
    model_entities,
)
from .plot_roles import role


PAPER_WIDTH_MM = 841
FRAME_NAMES = {name.casefold() for name in FRAME_LAYERS}
BOUNDARIES = {"kerb", "building", "turf", "joint", "wall"}
FILL_ROLES = {"residential", "paving", "pool_detail", "deck", "rubber", "track"}
GEOMETRY_ERRORS = (
    ArithmeticError,
    ValueError,
    TypeError,
    NotImplementedError,
    ezdxf.DXFError,
    GEOSException,
)


def collect_entities(doc, layers, frame_layer, omitted, ignored):
    selected = []
    requested = frame_layer.casefold() if frame_layer else None
    for root in doc.modelspace():
        # The shared traversal detects XCLIP but does not apply it. Withhold
        # the whole affected reference rather than emitting unprinted ink.
        events = Counter()
        leaves = []
        for entity, ids, layer, enabled, matrix in model_entities([root], layers, events):
            category = role(layer)
            if layer.casefold() in FRAME_NAMES or layer.casefold() == requested:
                category = "frame"
            if not enabled or category is None:
                ignored.add(layer)
                omitted["hidden_entity" if not enabled else "unknown_layer"] += 1
            elif entity.dxftype() in LINE_TYPES | HATCH_TYPES:
                leaves.append((entity, ids, layer, matrix, category))
            else:
                omitted[entity.dxftype()] += 1
        omitted.update(events)
        if events["xclip_unapplied"]:
            omitted["xclip_reference_withheld"] += 1
        else:
            selected.extend(leaves)
    return selected


def drawing_canvas(doc, layers, selected, dpi, frame_layer, omitted):
    width = ceil(PAPER_WIDTH_MM * dpi / 25.4)
    visible_frames = {"/".join(ids): layer for _, ids, layer, _, key in selected if key == "frame"}
    requested = frame_layer.casefold() if frame_layer else None
    available = set(visible_frames.values())
    preferred = [
        name for name in FRAME_LAYERS if any(name.casefold() == layer.casefold() for layer in available)
    ]
    candidates = [frame_layer] if frame_layer else preferred + sorted(available)
    for layer in dict.fromkeys(candidates):
        if layer.casefold() not in {name.casefold() for name in available}:
            continue
        try:
            frame = find_frame(doc, layers, width - 1, layer)
        except GEOMETRY_ERRORS:
            omitted["invalid_frame_layer"] += 1
            continue
        if frame.frame_entity in visible_frames:
            # The surveyed outline runs through the centers of both end
            # pixels, including the bottom and right edges.
            return replace(frame, width=width, height=frame.height + 1)
    if requested:
        raise ValueError(f"指定图层缺少可见的矩形图框：{frame_layer}")

    def visible_curves():
        for entity, _, _, matrix, category in selected:
            if category == "frame":
                continue
            if matrix is None:
                yield entity
            else:
                errors, copies = transform.copies([entity], matrix)
                omitted["extents_transform_skipped"] += len(errors)
                yield from copies

    bounds = bbox.extents(visible_curves())
    if (
        not bounds.has_data
        or min(bounds.size.x, bounds.size.y) <= 0
        or not all(isfinite(value) for value in (*bounds.extmin, *bounds.extmax, *bounds.size))
    ):
        raise ValueError("已知可见 CAD 几何未形成二维范围")
    # Leave enough paper to retain all edge pixels in the extents fallback.
    scale = (width - 5) / bounds.size.x
    margin = 2 / scale
    height = ceil(bounds.size.y * scale) + 5
    return CanvasTransform(
        Vec3(bounds.extmin.x - margin, bounds.extmax.y + margin),
        Vec3(1, 0),
        Vec3(0, -1),
        scale,
        width,
        height,
        None,
        None,
    )


def pixels(points):
    array = np.asarray(points)
    if np.abs(array).max() > 10_000_000:
        raise ValueError("CAD geometry outside the supported pixel coordinate range")
    return np.rint(array * 16).astype(np.int32)


def draw_entity(ink, entity, matrix, canvas, category, omitted):
    for shape in geometry_records(entity, matrix, canvas, omitted):
        contour = pixels(shape["points"])
        if shape["kind"] == "line":
            cv2.polylines(ink, [contour], shape["closed"], 255, 1, cv2.LINE_8, 4)
            continue
        if category in FILL_ROLES and getattr(entity, "gradient", None) is not None:
            omitted["gradient_unrendered"] += 1
            return
        if category in FILL_ROLES and not entity.dxf.solid_fill:
            count = 0
            for stroke in hatch_strokes(entity, matrix, canvas, omitted):
                cv2.polylines(ink, [pixels(stroke)], False, 255, 1, cv2.LINE_8, 4)
                count += 1
            if not count:
                omitted["pattern_no_visible_strokes"] += 1
            # Native hatch strokes already cover all islands of this entity.
            return
        rings = [contour, *(pixels(hole) for hole in shape["holes"])]
        if category in FILL_ROLES:
            cv2.fillPoly(ink, rings, 255, cv2.LINE_8, 4)
        else:
            cv2.polylines(ink, rings, True, 255, 1, cv2.LINE_8, 4)


def attach_reference(host, layers, path, omitted):
    """Only the supplied direct reference is read. Ignore path components stored in CAD."""
    source = Path(path)
    if source.suffix.lower() not in {".dwg", ".dxf"} or not source.is_file():
        raise ValueError("外参须为单独指定的 DWG 或 DXF")
    matches = []
    for entity in host.modelspace().query("INSERT"):
        block = entity.block()
        if block is None or not (block.block.is_xref or block.block.is_xref_overlay):
            continue
        filename = PureWindowsPath(block.block.dxf.get("xref_path") or "").name
        if filename.casefold() != source.name.casefold():
            continue
        state = layers.get(entity.dxf.layer.casefold(), {})
        if entity.dxf.get("invisible", 0) or not state.get("enabled", True):
            continue
        if entity.mcount != 1 or (entity.has_extension_dict and XClip(entity).is_clipping_enabled):
            raise ValueError("无法安全还原裁剪或阵列外参")
        matches.append(entity)
    if len(matches) != 1:
        raise ValueError("需唯一可见的同名直属外参插入")
    insert = matches[0]
    digest = sha256(source)
    with source_dxf(source) as (dxf, conversion):
        converted = sha256(dxf)
        ref = ezdxf.readfile(dxf)
        if sha256(dxf) != converted or sha256(source) != digest:
            raise ValueError("读取期间外参发生变化")
    origin = Vec3(ref.header.get("$INSBASE", (0, 0, 0)))
    base = Vec3(insert.block().block.dxf.base_point)
    # matrix44() subtracts the host block base already.
    matrix = Matrix44.chain(Matrix44.translate(*(base - origin)), insert.matrix44())
    rows = layer_state(ref)
    # Even an undeclared DXF leaf can have a host visibility override.
    # Populate disabled rows before traversal, including parent block layers.
    prefix = (insert.dxf.name + "|").casefold()
    for key, override in layers.items():
        if key.startswith(prefix) and not override["enabled"]:
            leaf = key[len(prefix) :]
            state = rows.setdefault(leaf, {"name": override["name"].partition("|")[2]})
            state["enabled"] = False
    events = Counter()
    items = []
    for entity, ids, layer, enabled, placement in model_entities(
        ref.modelspace(), rows, events, matrix=matrix
    ):
        name = insert.dxf.name + "|" + layer
        category = role(layer)
        if not enabled or category in (None, "frame") or entity.dxftype() not in LINE_TYPES | HATCH_TYPES:
            continue
        items.append((entity, (insert.dxf.handle, *ids), name, placement, category))
    if events["xclip_unapplied"] or events["xref"]:
        raise ValueError("外参含嵌套引用或裁剪，需先在 CAD 核对")
    if not items:
        raise ValueError("外参中没有可用的可见图层")
    omitted.update(events)
    omitted["xref"] -= 1
    return items, dict(
        sha256=digest,
        dxf_sha256=converted,
        conversion=conversion,
        insertion=insert.dxf.handle,
        matrix=list(matrix),
    )


def extract_vector(path, dpi, frame_layer=None, reference=None):
    """Return same-canvas uint8 ink layers and a JSON-compatible source record."""
    source = Path(path)
    if (
        source.suffix.lower() not in {".dxf", ".dwg"}
        or not source.is_file()
        or type(dpi) is not int
        or not 96 <= dpi <= 600
    ):
        raise ValueError("需提供 DWG 或 DXF 图纸，分辨率 96 至 600 dpi")
    digest = sha256(source)
    omitted = Counter()
    with source_dxf(source) as (dxf, conversion):
        converted_digest = digest if dxf == source else sha256(dxf)
        doc = ezdxf.readfile(dxf)
        layers = layer_state(doc)
        ignored = {
            row["name"] for row in layers.values() if not row["enabled"] or role(row["name"]) is None
        }
        entities = collect_entities(doc, layers, frame_layer, omitted, ignored)
        reference_record = None
        if reference is not None:
            if Path(reference).samefile(source):
                raise ValueError("主图和外参必须不同")
            extra, reference_record = attach_reference(doc, layers, reference, omitted)
            # The same filename may occur under a different site. A detached
            # reference cannot determine the scale or the canvas of this plot.
            host_canvas = drawing_canvas(doc, layers, entities, dpi, frame_layer, Counter())
            ref_canvas = drawing_canvas(doc, layers, extra, dpi, None, Counter())

            def box(t):
                end = t.origin + t.right * (t.width / t.scale) + t.down * (t.height / t.scale)
                corners = [
                    t.origin,
                    t.origin + t.right * (t.width / t.scale),
                    t.origin + t.down * (t.height / t.scale),
                    end,
                ]
                return [
                    min(p.x for p in corners),
                    min(p.y for p in corners),
                    max(p.x for p in corners),
                    max(p.y for p in corners),
                ]

            hbox, rbox = box(host_canvas), box(ref_canvas)
            if any(hbox[a] >= rbox[a + 2] or rbox[a] >= hbox[a + 2] for a in (0, 1)):
                raise ValueError("外参与主图可见范围不相交")
            entities.extend(extra)
        if not BOUNDARIES.intersection(row[-1] for row in entities):
            raise ValueError("缺少可用于围合的可见 CAD 轮廓图层")
        canvas = drawing_canvas(doc, layers, entities, dpi, frame_layer, omitted)
        transform_record = canvas.metadata()
        shape = (canvas.height, canvas.width)
        area = canvas.height * canvas.width
        categories = {row[-1] for row in entities}
        if max(shape) > 20_000 or area > 60_000_000 or area * len(categories) > 200_000_000:
            raise ValueError("CAD 画布过大，请降低 dpi 后再试")
        bands = {}
        used = defaultdict(set)
        for entity, ids, layer, matrix, category in entities:
            if category == "frame" and "/".join(ids) != canvas.frame_entity:
                continue
            if category not in bands:
                bands[category] = np.zeros(shape, dtype=np.uint8)
            try:
                draw_entity(bands[category], entity, matrix, canvas, category, omitted)
                used[category].add(layer)
            except GEOMETRY_ERRORS:
                omitted[f"invalid_{entity.dxftype()}"] += 1
        bands = {key: ink for key, ink in bands.items() if cv2.countNonZero(ink)}
        if not BOUNDARIES.intersection(bands):
            raise ValueError("图框内缺少可用于围合的 CAD 墨迹")
        if sha256(source) != digest or (dxf != source and sha256(dxf) != converted_digest):
            raise ValueError("读取期间源图纸或转换图纸发生变化")
        if reference_record and sha256(reference) != reference_record["sha256"]:
            raise ValueError("出图期间外参发生变化")
        used_layers = {key: sorted(used[key]) for key in sorted(bands)}
        ignored.difference_update(layer for names in used_layers.values() for layer in names)
        return bands, [
            dict(
                sha256=digest,
                dxf_sha256=converted_digest,
                conversion=conversion,
                layers=used_layers,
                ignored=sorted(ignored),
                reference=reference_record,
                omitted={key: count for key, count in sorted(omitted.items()) if count},
                missing_roles=sorted(categories - bands.keys()),
                transform={**transform_record, "width": canvas.width, "height": canvas.height},
                modelUnits=model_units(doc, canvas.scale),
                paper={
                    "nominal_width_mm": PAPER_WIDTH_MM,
                    "nominal_dpi": dpi,
                    "physical_plot_scale_known": False,
                },
            )
        ]
