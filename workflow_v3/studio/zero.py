"""Evidence from the current drawing only. No learned parameters or reference masks."""

import cv2
import numpy as np

from .common import CODES
from .surfaces import restore_strokes

CUTS = ("kerb", "joint", "building", "turf", "plant", "wall", "rim", "pool", "site", "residential")
SIGNALS = ("floor", "pool_detail", "water", "paving", "deck", "track", "rubber")
UNKNOWN = 255


def combine(bands, names):
    a = np.zeros_like(next(iter(bands.values())))
    for key in names:
        if key in bands:
            cv2.max(a, bands[key], dst=a)
    return a


def expand(a, r):
    return cv2.dilate(a, np.ones((2 * r + 1,) * 2, np.uint8))


def components(cuts, radius):
    clear = cv2.compare(expand(cuts, radius), 0, cv2.CMP_EQ)
    n, ids, stats, _ = cv2.connectedComponentsWithStats(clear, connectivity=4)
    x, y, w, h, _ = stats.T
    open_ = (x == 0) | (y == 0) | (x + w == ids.shape[1]) | (y + h == ids.shape[0])
    open_[0] = True
    return n, ids, stats, open_


def enclosed(line, radius, min_area):
    _, ids, stats, edge = components(line, radius)
    keep = (~edge) & (stats[:, 4] >= min_area)
    return expand(keep[ids].astype(np.uint8), radius)


def peripheral(bands, unit):
    """Exterior road only where open arms enclose an island, never a page-wide flood."""
    # General site-survey ink is only a supporting exterior edge. It is
    # never sufficient to name a road or subdivide a courtyard on its own.
    keys = ("kerb", "joint", "existing")
    if "site" in bands and "kerb" in bands and "joint" in bands:
        keys += ("context",)
    a = combine(bands, keys)
    h, w = a.shape
    out = np.zeros_like(a)
    framed = "frame" in bands
    x, y, u, v = cv2.boundingRect(bands["frame"] if framed else a)
    if u < 0.6 * w or v < 0.6 * h or "kerb" not in bands or ("joint" not in bands and not framed):
        return out
    r = max(1, round(unit))
    inner = a[y : y + v, x : x + u]
    n, ids, stats, edge = components(inner, r)
    area = stats[:, 4]
    internal = np.flatnonzero(~edge & (area >= 0.005 * u * v))
    if not len(internal) and not framed:
        return out
    arms = np.zeros(n, int)
    edges = np.zeros(n, int)
    corners = np.bincount(ids[[0, 0, -1, -1], [0, -1, 0, -1]], minlength=n)
    for side in (ids[0], ids[-1], ids[:, 0], ids[:, -1]):
        lengths = np.bincount(side, minlength=n)
        edges += lengths > 0
        arms += (lengths >= 2 * unit) & (lengths < 0.5 * len(side))
    # A border component must connect distinct mouths and pass along the site,
    # not simply surround the drawing on four white margins.
    wide = (stats[:, 2] > 0.75 * u) & (stats[:, 3] > 0.75 * v)
    admit = edge & wide & (arms >= 3) & (area < 0.46 * u * v)
    if framed:
        # Cropped road across a page or between two adjacent page edges.
        # Require two short mouths, no corner and a strip rather than a field.
        _, _, ww, hh, aa = stats.T.astype(float)
        span2 = ww * ww + hh * hh
        strips = (arms >= 2) & (corners == 0) & (aa < 0.1 * span2)
        strips &= (np.maximum(ww, hh) > 0.25 * min(u, v)) & (edges >= 2)
        admit |= strips
    admit[0] = False
    if admit.any():
        out[y : y + v, x : x + u] = expand(admit[ids].astype(np.uint8), r)
    return out


def counts(ids, flag, n):
    return np.bincount(ids[flag], minlength=n)


def rim_candidate(ink, scale):
    """Bridge a partially obscured basin only with a long, supported outline.

    Reject isolated strokes and L shapes. This is a provisional proposal, not
    permission to change printed edges or overwrite paving, beds or buildings.
    """
    out = np.zeros_like(ink)
    r = max(1, round(4 * scale))
    groups, _ = cv2.findContours(expand(ink, r), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in groups:
        x, y, w, h = cv2.boundingRect(contour)
        if min(w, h) < 24 * scale or w * h > ink.size * 0.24:
            continue
        patch = ink[y : y + h, x : x + w]
        pts = cv2.findNonZero(patch)
        hull = cv2.convexHull(pts)
        a, b = cv2.minAreaRect(hull)[1]
        if min(a, b) < 18 * scale or cv2.contourArea(hull) < 0.62 * a * b:
            continue
        perimeter = np.zeros_like(patch)
        cv2.polylines(perimeter, [hull], True, 1)
        supported = np.count_nonzero(expand(patch, r)[perimeter > 0])
        if supported < 0.69 * cv2.countNonZero(perimeter):
            continue
        cv2.fillConvexPoly(out[y : y + h, x : x + w], hull, 1)
    return out


def land_limit(line, scale):
    # The smallest successful radius is retained. Do not globally close
    # narrow paths just because an administrative boundary is dashed.
    for gap in (3, 7, 14, 22):
        region = enclosed(line, max(1, round(gap * scale)), 0.003 * line.size)
        if cv2.countNonZero(region) > 0.01 * line.size:
            return region, gap
    return np.zeros_like(line), 0


def floor_disagreement(bands, scale):
    """Find deep open strips between surveyed floor rooms and parcel envelopes."""
    if "building" not in bands or "floor" not in bands:
        return None
    r = max(1, round(2 * scale))
    floor = bands["floor"]
    rooms = enclosed(floor, r, 20 * scale**2)
    # Closing a small gap in the floor plan is allowed only for corroboration.
    # Retain all printed floor edges even if the corresponding room is open.
    core = expand(cv2.max(rooms, floor), max(2, round(3 * scale)))
    n, idx, stats, open_ = components(bands["building"], max(1, round(scale)))
    interior = stats[:, 4].astype(float)
    strong = counts(idx, rooms > 0, n) > 0.33 * interior
    # An isolated fixture or a single detached room cannot trim a footprint.
    near = expand(core, max(1, round(2 * scale)))
    edges = (idx > 0) & (cv2.erode((idx > 0).astype("u1"), np.ones((3, 3), "u1")) == 0)
    strong &= counts(idx, edges & (near > 0), n) > counts(idx, edges, n) * 0.38
    strong &= ~open_
    potential = strong[idx] & (core == 0)
    deep = cv2.erode(potential.astype("u1"), np.ones((2 * r + 1,) * 2, "u1"))
    return potential & (expand(deep, r) > 0)


def water_pockets(bands, scale):
    """Use a second partition to find a mixed shoreline without cutting every main face."""
    ink = combine(bands, CUTS + ("water",))
    r = max(1, round(scale))
    n, ids, stats, edge = components(ink, r)
    border = (ids != 0) & (cv2.erode((ids > 0).astype("u1"), np.ones((3, 3), "u1")) == 0)
    length = np.maximum(counts(ids, border, n), 1)
    water = counts(ids, border & (expand(bands["water"], r + 2) > 0), n)
    basin = counts(ids, border & (expand(combine(bands, ("pool", "rim")), r + 2) > 0), n)
    paving = counts(ids, combine(bands, ("deck", "paving")) > 0, n)
    area = stats[:, 4]
    good = (water > 0.1 * length) & ((water + basin) > 0.54 * length)
    good &= (basin > 0.08 * length) | (water > 0.6 * length)
    greenery = counts(ids, border & (expand(combine(bands, ("turf", "plant")), r + 2) > 0), n)
    good &= ~edge & (area > 20 * scale**2) & (area < ink.size * 0.2) & (paving < 0.02 * area)
    good &= greenery < 0.04 * length
    return expand(good[ids].astype("u1"), r) > 0


def infer_faces(bands, dpi):
    scale = dpi / 200
    radius = max(1, round(scale))
    shape = next(iter(bands.values())).shape
    h, w = shape
    cuts = combine(bands, CUTS)
    # A floor-only plan often terminates path edges at the facade. Close
    # rooms for their outer perimeter, never cut on every fixture or caption.
    rooms = None
    if "floor" in bands and not {"building", "residential"}.intersection(bands):
        rooms = enclosed(bands["floor"], max(1, round(2 * scale)), 15 * scale**2)
        shell = cv2.morphologyEx(rooms, cv2.MORPH_GRADIENT, np.ones((3, 3), "u1"))
        cv2.max(cuts, shell, dst=cuts)
    site = None
    site_radius = 0
    if "site" in bands:
        # Use precisely the same closed outline for clipping and cutting.
        site, site_radius = land_limit(bands["site"], scale)
        ring = cv2.morphologyEx(site, cv2.MORPH_GRADIENT, np.ones((3, 3), "u1"))
        cv2.max(cuts, ring, dst=cuts)
    candidate = None
    if "rim" in bands:
        candidate = rim_candidate(bands["rim"], scale)
        ring = cv2.morphologyEx(candidate, cv2.MORPH_GRADIENT, np.ones((3, 3), "u1"))
        cv2.max(cuts, ring, dst=cuts)
    n, ids, stats, edge = components(cuts, radius)
    if n > 1000000:
        raise ValueError("轮廓过密，请移除非边界图层")
    x, y, width, height, area = stats.T.astype(float)
    size = np.maximum(area, 1)
    # Contact length is measured along the face edge, not by the number of
    # source entities. Width and area are interpreted in paper coordinates.
    border = (ids != 0) & (cv2.erode((ids > 0).astype(np.uint8), np.ones((3, 3), "u1")) == 0)
    contour = counts(ids, border, n)
    length = np.maximum(1, contour)
    touches, density = {}, {}
    for key in CUTS + ("existing",):
        z = np.zeros(n, float)
        if key in bands:
            z = counts(ids, border & (expand(bands[key], radius + 2) > 0), n) / length
        touches[key] = z
    for key in SIGNALS:
        z = np.zeros(n, float)
        if key in bands:
            votes = counts(ids, bands[key] > 0, n)
            z = np.where(votes >= max(3, round(4 * scale)), votes / size, 0.0)
        density[key] = z
    del border

    def inside(key, min_area):
        if key not in bands:
            return np.zeros(n, float)
        footprint = enclosed(bands[key], max(1, round(2 * scale)), min_area)
        return counts(ids, footprint > 0, n) / size

    scope = counts(ids, site > 0, n) / size if site is not None else np.zeros(n)
    has_site = bool((area * (scope > 0.5)).sum() > 0.01 * h * w)
    footprint = inside("building", 36 * scale**2)
    basin = inside("pool", 12 * scale**2)
    body = inside("water", 20 * scale**2)
    rim = inside("rim", 28 * scale**2)
    road = peripheral(bands, scale)
    if has_site:
        road[site > 0] = 0
    proposed = counts(ids, candidate > 0, n) / size if candidate is not None else np.zeros(n)
    plant = np.maximum(touches["turf"], touches["plant"])
    kerb, joint = touches["kerb"], touches["joint"]
    wall = touches["wall"]
    depth = size / length / scale
    slender = (depth < 7) & (np.maximum(width, height) > 8 * depth * scale)
    thin = depth < 3.5
    green = (plant > 0.035) & (area > 8 * scale**2)
    stripe = (density["paving"] > 0.025) | (density["deck"] > 0.04)
    pool_hint = (density["pool_detail"] > 0.007) | (density["water"] > 0.012)
    wet = (basin > 0.55) | (body > 0.55) | ((rim > 0.6) & (touches["rim"] > 0.20))
    shoreline = touches["pool"] + touches["rim"]
    wet |= (shoreline > 0.52) & (plant < 0.03) & ~stripe & (depth > 1)
    wet |= pool_hint & ((touches["pool"] + touches["rim"] > 0.02) | (density["pool_detail"] > 0.055))
    wet &= ~((density["paving"] > 0.10) & ~pool_hint & (basin < 0.5))
    occupied = (footprint > 0.55) | ((density["floor"] > 0.035) & (touches["building"] > 0.1))
    bridge = (proposed > 0.7) & ~stripe & ~green & (wall < 0.5)
    wet |= bridge
    sport_ink = (density["rubber"] > 0.015) | (density["track"] > 0.02)
    # A small run of painted graphics in one corner cannot label a whole
    # connected bed. Measure support only from ink inside candidate faces.
    sport = sport_ink.copy()
    for index in np.flatnonzero(sport_ink & (size > 1800 * scale**2)):
        left, top, wid, ht, _ = stats[index]
        region = np.s_[top : top + ht, left : left + wid]
        mask = ids[region] == index
        ink = np.zeros(mask.shape, "u1")
        for key in ("track", "rubber"):
            if key in bands:
                cv2.max(bands[key][region], ink, dst=ink)
        ink[~mask] = 0
        support = expand(ink, round(15 * scale))
        sport[index] = np.count_nonzero(mask & (support > 0)) >= 0.6 * size[index]
    anchored = stripe | occupied | wet | sport
    if has_site:
        eligible = (scope > 0.5) | ((stripe | wet | sport) & ~edge)
        # Keep footprints outside the boundary white without adding ground.
    else:
        eligible = ~edge
    # An unbounded region is not an ownership polygon. Outer roads have a
    # separate mask, so clipping a road never authorises its surrounding paper.
    if not has_site and anchored.any():
        # Detached plots without any evidence of landscape use are context.
        support = (anchored | green | (touches["building"] > 0.05)) & ~edge
        active = expand((~edge)[ids].astype(np.uint8), radius + 2)
        groups, domain = cv2.connectedComponents(active, connectivity=8)
        seen = np.zeros(groups, bool)
        seen[domain[support[ids]]] = True
        seen[0] = False
        eligible &= counts(ids, seen[domain], n) > 0.5 * area
    eligible &= ~edge
    eligible[0] = False
    hard_shape = (joint > 0.16) & (plant < 0.08) & ((kerb > 0.04) | (joint > 0.42))
    hard_shape |= slender & (kerb > 0.67) & (plant < 0.025) & (touches["building"] < 0.22)
    hard_shape |= thin & ((joint + kerb) > 0.4) & (plant < 0.03)
    # Grass contours may face two vegetation materials. Prefer the core as
    # lawn and the border along buildings/walls as shrub. Both are provisional.
    lawn = (touches["turf"] > 0.42) | ((plant > 0.13) & (touches["building"] < 0.06) & (depth > 7))
    value = np.zeros(n, np.uint8)
    why = np.full(n, "outside", dtype="<U24")

    def set_if(cond, typ, tag):
        chosen = eligible & cond
        value[chosen] = CODES[typ] if isinstance(typ, str) else typ
        why[chosen] = tag

    planted_context = bool(np.any(green & eligible) or "plant" in bands)
    set_if(eligible, UNKNOWN, "insufficient")
    if planted_context:
        set_if(eligible, "shrub", "landscape_prior")
    elif has_site and (occupied.any() or "residential" in bands) and ("paving" in bands or "kerb" in bands):
        # A missing grass layer is not evidence of a hard surface. Label the
        # remainder of a delineated residential plot as tentative planting.
        set_if(scope > 0.5, "shrub", "landscape_prior")
    set_if(hard_shape, "hard", "joint_or_corridor")
    # Some survey sheets close the public right-of-way as well as the inner
    # lot. A second, larger occupied region and coincident kerb are mandatory.
    # A single red line, even a large one, cannot supply this conclusion.
    if has_site and "kerb" in bands and "joint" in bands and ("floor" in bands or "building" in bands):
        _, _, sw, sh = cv2.boundingRect(site)
        covers = (width > 0.85 * sw) & (height > 0.85 * sh)
        traces = (touches["site"] > 0.85) & (kerb > 0.20) & (density["floor"] == 0)
        secondary = (area > 0.02 * sw * sh) & (area < 0.38 * sw * sh)
        inside_core = (scope > 0.5) & ~edge & ~covers & ((density["floor"] > 0) | occupied)
        if rooms is not None:
            inside_core |= (scope > 0.5) & ~edge & ~covers & (counts(ids, rooms > 0, n) > 0.5 * size)
        outer = covers & traces & secondary & ~green & ~occupied & eligible
        if inside_core.any() and outer.any():
            # Confirm a separate occupied core within the same connected lot.
            # Raster closure can leave the width of the red stroke as a seam.
            groups, lot = cv2.connectedComponents(expand(site, radius + 1), connectivity=4)
            contains = np.zeros(groups, bool)
            contains[lot[inside_core[ids]]] = True
            contains[0] = False
            set_if(outer & (counts(ids, contains[lot], n) > 0.90 * size), "hard", "outer_ring")
    if "existing" in bands:
        surrounding = touches["existing"]
        set_if((surrounding > 0.065) & (depth > 3) & ~green, "hard", "existing_road")
    set_if(green, "shrub", "plant_edge")
    set_if(green & lawn, "lawn", "lawn_edge")
    set_if((wall > 0.72) & thin, "wall", "narrow_wall")
    set_if(stripe, "hard", "paving")
    set_if((density["deck"] > 0.04), "terrace", "deck")
    set_if(sport & ~stripe, "track", "track")
    set_if(sport & (density["rubber"] > 0.015) & ~stripe, "rubber", "rubber")
    set_if(wet, "water", "basin")
    set_if(bridge, "water", "rim_repair")
    set_if(occupied, "building", "footprint")
    # Large mixed objects are never silently treated as high-confidence.
    conflict = ((stripe.astype(int) + wet + occupied + sport) > 1) | (green & (stripe | sport))
    conflict |= (why == "landscape_prior") | (why == "joint_or_corridor") | (value == UNKNOWN)
    conflict |= why == "outer_ring"
    conflict |= bridge | (sport_ink & ~sport) | (why == "existing_road")
    conflict |= (site_radius > 7) & (touches["site"] > 0.1)
    conflict &= eligible
    # Retain a turf cue where a peripheral road candidate would otherwise
    # swallow planting, or a protected structure within a clipped phase.
    if cv2.countNonZero(road):
        protected = (green | occupied) & ~edge
        road[protected[ids]] = 0
    return ids, stats, value, why, conflict, road, site_radius, rooms


def propose(bands, dpi):
    if (
        type(dpi) is not int
        or not 96 <= dpi <= 600
        or not bands
        or not set(bands).issubset(set(CUTS + SIGNALS + ("detail", "frame", "existing", "context")))
    ):
        raise ValueError("仅允许同框 CAD 语义通道")
    shape = next(iter(bands.values())).shape
    if (
        len(shape) != 2
        or not min(shape)
        or any(a.dtype != np.uint8 or a.shape != shape for a in bands.values())
    ):
        raise ValueError("CAD 图层必须是同框 8 位独立墨迹")
    ids, stats, value, why, conflict, road, site_radius, rooms = infer_faces(bands, dpi)
    seed = value[ids]
    road_ok = (road > 0) & ((seed == 0) | (seed == UNKNOWN))
    seed[road_ok] = CODES["hard"]
    # Only reach stroke pixels. Pixels of an unclassified or excluded
    # interior are never a shortcut to colour the far side of a boundary.
    near = max(2, round(4 * dpi / 200))
    domain = (seed > 0) | (ids == 0)
    domain[seed == UNKNOWN] = False
    result, ties = restore_strokes(seed, domain, near)
    result[seed == UNKNOWN] = UNKNOWN
    if "residential" in bands:
        result[bands["residential"] > 0] = CODES["building"]
    review = conflict[ids] | road_ok | ties | (result == UNKNOWN)
    disagreement = floor_disagreement(bands, dpi / 200)
    garden = 0
    if disagreement is not None:
        disagreement &= result == CODES["building"]
        garden = int(disagreement.sum())
        review |= disagreement
    # A closed room on the floor plot is a one-way fallback when no
    # footprint was issued. It can never erase a supplied building envelope.
    if rooms is not None:
        floor = expand(cv2.max(rooms, bands["floor"]), max(1, round(dpi / 200))) > 0
        ok = floor & (result != 0) & (result != CODES["water"])
        result[ok] = CODES["building"]
        review |= ok
    refined = 0
    if "water" in bands:
        pocket = water_pockets(bands, dpi / 200)
        pocket &= (result != 0) & (result != CODES["water"]) & (result != CODES["building"]) & ~road_ok
        protected = np.isin(why, ("paving", "deck", "narrow_wall", "track", "rubber"))
        pocket &= ~protected[ids]
        result[pocket] = CODES["water"]
        review |= pocket
        refined = int(pocket.sum())
    if "frame" in bands:
        x, y, w, h = cv2.boundingRect(bands["frame"])
        if w * h > 0:
            for plane in (result, review):
                plane[:y] = 0
                plane[y + h :] = 0
                plane[:, :x] = 0
                plane[:, x + w :] = 0
    facts = []
    for i in range(1, len(value)):
        if not value[i]:
            continue
        facts.append(
            dict(
                id=i,
                box=stats[i, :4].tolist(),
                pixels=int(stats[i, 4]),
                code=int(value[i]),
                basis=str(why[i]),
                weak=bool(conflict[i]),
            )
        )
    audit = dict(
        floorDiscrepancy=garden,
        waterRefinements=refined,
        faces=len(stats) - 1,
        usedSite=bool(site_radius),
        closure=site_radius,
        exterior=int(road_ok.sum()),
        ambiguousEdges=int(ties.sum()),
        weakPixels=int(review.sum()),
        reasons={
            key: int(stats[why == key, 4].sum()) for key in sorted(set(why.tolist())) if key != "outside"
        },
    )
    return result, review, audit, facts
