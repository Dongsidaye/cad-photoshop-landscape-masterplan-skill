"""Convert DXF model-space entities to the landscape canvas contract."""

from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from math import atan2, ceil, degrees, hypot, isfinite

from ezdxf import bbox, path, transform
from ezdxf.lldxf.const import DXFError
from ezdxf.math import Matrix44, Vec3
from ezdxf.xclip import XClip
from shapely import STRtree
from shapely.errors import GEOSException
from shapely.geometry import Polygon


LINE_TYPES = {"ARC", "CIRCLE", "ELLIPSE", "LINE", "LWPOLYLINE", "POLYLINE", "SPLINE"}
HATCH_TYPES = {"HATCH", "MPOLYGON"}
TEXT_TYPES = {"TEXT", "MTEXT", "ATTRIB"}
FRAME_LAYERS = ("0000-tukuang", "A-图框", "图框")


@dataclass(frozen=True)
class CanvasTransform:
    origin: Vec3
    right: Vec3
    down: Vec3
    scale: float
    width: int
    height: int
    frame_layer: str | None
    frame_entity: str | None

    def project(self, point):
        offset = Vec3(point) - self.origin
        return [round(offset.dot(self.right) * self.scale, 4),
                round(offset.dot(self.down) * self.scale, 4)]

    def metadata(self):
        return {
            "coordinate_space": "pixels, origin at upper left, y down",
            "source_space": "DXF model space, WCS XY",
            "origin_wcs": list(self.origin),
            "right_wcs": list(self.right),
            "down_wcs": list(self.down),
            "pixels_per_unit": self.scale,
            "frame_layer": self.frame_layer,
            "frame_entity": self.frame_entity,
            "frame_method": "drawing_frame" if self.frame_layer else "visible_model_extents",
        }


def layer_state(doc):
    return {row.dxf.name.casefold(): {
        "name": row.dxf.name,
        "enabled": row.is_on() and not row.is_frozen(),
        "off": row.is_off(),
        "frozen": row.is_frozen(),
        "locked": row.is_locked(),
        "color": row.color,
    } for row in doc.layers}


def model_entities(entities, layers, omitted, prefix=(), parent_layer="0",
                   parent_enabled=True, matrix=None, block_names=(), *, omit_invisible=False):
    """Yield leaves with their original handles and composed WCS transforms."""
    for index, entity in enumerate(entities):
        handle = entity.dxf.handle or str(index)
        identifiers = (*prefix, handle)
        entity_type = entity.dxftype()
        layer = entity.dxf.layer
        if layer == "0" and prefix:
            layer = parent_layer
        record = layers.setdefault(layer.casefold(), {
            "name": layer, "enabled": True, "off": False, "frozen": False,
            "locked": False, "color": 7, "implicit": True,
        })
        layer = record["name"]
        invisible = entity.dxf.get("invisible", 0) or (entity_type == "ATTRIB" and entity.is_invisible)
        # DXF 60 belongs to the entity, not its layer. Skip an invisible
        # INSERT before expanding it, but keep disabled leaves in export.
        if omit_invisible and invisible:
            continue
        enabled = parent_enabled and record["enabled"] and not invisible

        if entity_type != "INSERT":
            yield entity, identifiers, layer, bool(enabled), matrix
            continue

        block = entity.block()
        if block is None:
            omitted["missing_block"] += 1
            continue
        if block.block.is_xref or block.block.is_xref_overlay:
            omitted["xref"] += 1
            continue
        name = block.name.casefold()
        if name in block_names:
            omitted["recursive_block"] += 1
            continue
        if len(block_names) >= 64:
            omitted["block_nesting_limit"] += 1
            continue
        if entity.has_extension_dict and XClip(entity).is_clipping_enabled:
            omitted["xclip_unapplied"] += 1

        instances = entity.multi_insert() if entity.mcount > 1 else (entity,)
        for instance_index, instance in enumerate(instances):
            instance_id = identifiers
            if entity.mcount > 1:
                instance_id = (*identifiers, f"cell-{instance_index}")
            instance_matrix = instance.matrix44()
            if matrix is not None:
                instance_matrix = Matrix44.chain(instance_matrix, matrix)
            yield from model_entities(
                block, layers, omitted, instance_id, layer, enabled,
                instance_matrix, (*block_names, name), omit_invisible=omit_invisible,
            )
            # A reference's attached attributes already use placement coordinates.
            yield from model_entities(
                instance.attribs, layers, omitted, (*instance_id, "attributes"), layer, enabled, matrix,
                block_names, omit_invisible=omit_invisible,
            )


def transformed_points(entity_path, matrix, tolerance):
    if matrix is not None:
        entity_path = entity_path.transform(matrix)
    return list(entity_path.flattening(tolerance, segments=4))


def visible_geometry(doc, layers):
    """Apply the same visibility and composed WCS transforms as the export."""
    for entity, _, _, enabled, matrix in model_entities(
            doc.modelspace(), layers, Counter(), omit_invisible=True):
        if enabled:
            if matrix is None:
                yield entity
            else:
                _, copies = transform.copies([entity], matrix)
                yield from copies


def find_frame(doc, layers, width, requested_layer):
    candidates = (requested_layer,) if requested_layer else FRAME_LAYERS
    lookup = {value.casefold(): index for index, value in enumerate(candidates)}
    best = None
    for entity, identifiers, layer, enabled, matrix in model_entities(
            doc.modelspace(), layers, Counter(), omit_invisible=True):
        match = lookup.get(layer.casefold())
        if match is None or entity.dxftype() not in {"LWPOLYLINE", "POLYLINE"}:
            continue
        outline = path.make_path(entity)
        if not outline.is_closed or len(outline) != 4:
            continue
        vertices = [Vec3(p.x, p.y) for p in transformed_points(outline, matrix, 0.1)[:-1]]
        if len(vertices) != 4:
            continue
        edges = [b - a for a, b in zip(vertices, vertices[1:] + vertices[:1])]
        if min(edge.magnitude for edge in edges) == 0:
            continue
        # Direct division keeps an axis-aligned unit vector exact. Multiplying
        # by a rounded reciprocal can turn e.g. a 98-unit edge into 1 - 1 ulp.
        tangents = [Vec3(edge.x / edge.magnitude, edge.y / edge.magnitude) for edge in edges]
        if any(abs(a.dot(b)) > 1e-3 for a, b in zip(tangents, tangents[1:] + tangents[:1])):
            continue
        right = max(tangents, key=lambda edge: (edge.x, edge.y))
        down = Vec3(right.y, -right.x)
        origin = min(vertices, key=lambda point: point.dot(right) + point.dot(down))
        wcs_width = max((point - origin).dot(right) for point in vertices)
        wcs_height = max((point - origin).dot(down) for point in vertices)
        # A deliberately switched-off registration layer may be the only
        # frame. For the same name prefer a live instance before comparing area.
        score = (-match, enabled, wcs_width * wcs_height)
        if best is None or score > best[0]:
            best = (score, origin, right, down, wcs_width, wcs_height, layer, "/".join(identifiers))

    if best is None:
        if requested_layer:
            raise ValueError(f"No closed rectangular model-space frame on layer {requested_layer!r}")
        bounds = bbox.extents(visible_geometry(doc, layers))
        if not bounds.has_data or min(bounds.size.x, bounds.size.y) <= 0:
            raise ValueError("Drawing has no model-space area for a canvas")
        origin = Vec3(bounds.extmin.x, bounds.extmax.y)
        best = (None, origin, Vec3(1, 0), Vec3(0, -1), bounds.size.x, bounds.size.y, None, None)

    _, origin, right, down, wcs_width, wcs_height, layer, entity_id = best
    scale = width / wcs_width
    # Ceil the ratio once. 7 * (58 / 14) evaluates to 29.000000000000004.
    # Keep genuine fractional extents instead of subtracting an epsilon.
    height = ceil(width * Fraction(wcs_height) / Fraction(wcs_width))
    return CanvasTransform(origin, right, down, scale, width, max(1, height), layer, entity_id)


def projected_points(entity_path, matrix, transform):
    points = []
    for vertex in transformed_points(entity_path, matrix, 0.3 / transform.scale):
        point = transform.project(vertex)
        if not all(isfinite(coordinate) for coordinate in point):
            raise ValueError("Non-finite geometry")
        if not points or point != points[-1]:
            points.append(point)
    if len(points) > 1 and points[0] == points[-1]:
        points.pop()
    return points


def hatch_rings(entity, matrix, transform, omitted):
    """Reconstruct shell/hole ancestry for the hatch's selected boundary paths."""
    rings = []
    has_invalid_boundary = False
    style = entity.dxf.hatch_style
    for boundary in entity.paths.rendering_paths(style):
        boundary_path = path.from_hatch_boundary_path(boundary, entity.ocs(), elevation=entity.dxf.elevation.z)
        for subpath in boundary_path.sub_paths():
            points = projected_points(subpath, matrix, transform)
            if len(points) < 3:
                omitted["degenerate_hatch_ring"] += 1
                has_invalid_boundary = True
                continue
            polygon = Polygon(points)
            if not polygon.is_valid or polygon.area == 0:
                omitted["invalid_hatch_ring"] += 1
                has_invalid_boundary = True
                continue
            rings.append((polygon, points))
    if has_invalid_boundary:
        omitted["hatch_with_invalid_boundary"] += 1
        return
    if not rings:
        omitted["empty_hatch"] += 1
        return
    rings.sort(key=lambda ring: ring[0].area, reverse=True)

    ring_index = STRtree([polygon for polygon, _ in rings])
    parents = []
    depths = []
    for index, (polygon, _) in enumerate(rings):
        if ring_index.query(polygon, predicate="overlaps").size:
            omitted["overlapping_hatch_boundaries"] += 1
            return
        candidates = ring_index.query(polygon, predicate="covered_by")
        containers = [int(previous) for previous in candidates if previous != index]
        if any(rings[previous][0].area == polygon.area for previous in containers):
            omitted["duplicate_hatch_boundaries"] += 1
            return
        parent = max(containers, default=None)
        parents.append(parent)
        depths.append(0 if parent is None else depths[parent] + 1)

    for index, ((_, points), depth) in enumerate(zip(rings, depths)):
        if depth % 2 == 0:
            holes = [rings[child][1] for child, parent in enumerate(parents) if parent == index]
            if not Polygon(points, holes).is_valid:
                omitted["invalid_hatch_face"] += 1
                continue
            yield points, holes


def text_geometry(entity, matrix, transform):
    bounds = bbox.extents([entity], fast=True)
    position = bounds.center if bounds.has_data else entity.ocs().to_wcs(entity.dxf.insert)
    is_mtext = entity.dxftype() == "MTEXT"
    height = entity.dxf.char_height if is_mtext else entity.dxf.height
    source_rotation = entity.get_rotation() if is_mtext else entity.dxf.rotation
    horizontal = Vec3.from_deg_angle(source_rotation)
    vertical = Vec3.from_deg_angle(source_rotation + 90, height)
    if not is_mtext:
        horizontal = entity.ocs().to_wcs(horizontal)
        vertical = entity.ocs().to_wcs(vertical)
    if matrix is not None:
        position = matrix.transform(position)
        horizontal = matrix.transform_direction(horizontal)
        vertical = matrix.transform_direction(vertical)
    projected_position = transform.project(position)
    projected_height = round(hypot(vertical.dot(transform.right), vertical.dot(transform.down)) * transform.scale, 4)
    rotation = degrees(atan2(horizontal.dot(transform.down), horizontal.dot(transform.right)))
    if not all(isfinite(value) for value in (*projected_position, projected_height, rotation)):
        raise ValueError("Non-finite text placement")
    return {
        "kind": "text", "points": [projected_position], "closed": False,
        "text": entity.plain_text(), "height": projected_height, "rotation": rotation,
    }


def geometry_records(entity, matrix, transform, omitted):
    entity_type = entity.dxftype()
    if entity_type in LINE_TYPES:
        entity_path = path.make_path(entity)
        points = projected_points(entity_path, matrix, transform)
        if len(points) >= 2:
            yield {"kind": "line", "points": points, "closed": entity_path.is_closed}
        else:
            omitted["degenerate_line"] += 1
    elif entity_type in HATCH_TYPES:
        for points, holes in hatch_rings(entity, matrix, transform, omitted):
            yield {"kind": "hatch", "points": points, "closed": True, "holes": holes,
                   "pattern": entity.dxf.pattern_name}
    elif entity_type in TEXT_TYPES:
        yield text_geometry(entity, matrix, transform)
    elif entity_type != "ATTDEF":
        omitted[entity_type] += 1


def hatch_strokes(entity,matrix,transform,omitted):
    """Expression only. Preserve the native CAD pattern, including rotated blocks."""
    from ezdxf.render.hatching import hatch_entity
    try:
        for i,(a,b) in enumerate(hatch_entity(entity,jiggle_origin=False)):
            if i>=100000:
                omitted["pattern_limit"]+=1
                break
            if matrix is not None:a,b=matrix.transform(a),matrix.transform(b)
            x=transform.project(a);y=transform.project(b)
            if not all(isfinite(v)and abs(v)<10000000 for v in x+y):
                omitted["pattern_out_of_range"]+=1
                continue
            if hypot(x[0]-y[0],x[1]-y[1])>.28:yield [x,y]
    except (ArithmeticError,ValueError,TypeError,NotImplementedError,DXFError):
        omitted["pattern_unrendered"]+=1

def export_entities(doc, layers, transform, omitted):
    for entity, identifiers, layer, enabled, matrix in model_entities(doc.modelspace(), layers, omitted):
        try:
            for piece_index, record in enumerate(geometry_records(entity, matrix, transform, omitted)):
                if (piece_index==0 and enabled and record["kind"]=="hatch"
                    and ("铺装排版" in layer or "铺装排板" in layer)):
                    record["strokes"]=list(hatch_strokes(entity,matrix,transform,omitted))
                yield {"id": "/".join(identifiers) + (f":{piece_index}" if piece_index else ""),
                       "source_handle": entity.dxf.handle, "cad_type": entity.dxftype(),
                       "layer": layer, "enabled": enabled, **record}
        except (ArithmeticError, ValueError, TypeError, NotImplementedError, DXFError, GEOSException):
            omitted[f"invalid_{entity.dxftype()}"] += 1
