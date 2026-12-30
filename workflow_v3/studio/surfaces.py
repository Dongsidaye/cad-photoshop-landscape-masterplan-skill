"""Partition, evidence and restoration of stroke pixels for registered CAD sheets.

Zero always denotes no geometric owner. A material code (including paper or
unclassified) is a separate lookup. No project coordinates or RGB enter here.
"""
import hashlib
from collections import defaultdict
import cv2
import numpy as np

# A role has to be explicitly selected as a geometric boundary. Cosmetic lines,
# annotation, floor interiors and texture detail are never authorisation to cut.
BOUNDARIES = frozenset({
    "site", "building", "wall", "water", "rim", "lawn", "shrub", "kerb",
    "joint", "opening", "structural_detail", "reviewed_boundary",
})
MAX_STROKE_HOPS = 256


def fingerprint(a):
    h = hashlib.sha256()
    h.update(repr((a.shape, a.dtype.str)).encode("ascii"))
    h.update(np.ascontiguousarray(a))
    return h.hexdigest()


def display_domain(site, extensions=None, protected=None):
    """Permit explicit off-site connections without changing land statistics."""
    if site.ndim!=2 or site.dtype!=np.bool_ or not np.any(site):
        raise ValueError("A nonempty registered statistical scope is required")
    out=site.copy()
    for mask in (extensions,protected):
        if mask is not None and (mask.shape!=site.shape or mask.dtype!=np.bool_):
            raise ValueError("Scope inputs must share a boolean grid")
    if extensions is not None:
        out |= extensions
    if protected is not None:
        out &= ~protected
    return out


def assess_area(reference, predicted, domain, *, undecided=255, tile_rows=384):
    """Count spills and missed materials independently of overall paper coverage."""
    if (reference.shape!=domain.shape or predicted.shape!=domain.shape or reference.ndim!=2
            or reference.dtype!=np.uint8 or predicted.dtype!=np.uint8 or domain.dtype!=np.bool_
            or type(tile_rows) is not int or tile_rows<1 or type(undecided) is not int or not 1<=undecided<=255):
        raise ValueError("Registered uint8 material grids and a boolean evaluation domain required")
    result=dict(reference=0,matched=0,wrong=0,missed=0,extra=0,outside=0,unseen=0,
                unknownReference=0,fillOnUnknown=0,domainPixels=0)
    for y in range(0,reference.shape[0],tile_rows):
        rows=slice(y,y+tile_rows)
        a,b,d=reference[rows],predicted[rows],domain[rows]
        valid=d & (a!=undecided)
        true=valid & (a!=0)
        fill=(b!=0)&(b!=undecided)
        for name,mask in (("reference",true),("matched",true&(a==b)),
                          ("wrong",true&fill&(a!=b)),("missed",true&~fill),
                          ("extra",valid&~true&fill),("outside",~d&fill),
                          ("unseen",valid&(b==undecided)),("domainPixels",d),
                          ("unknownReference",d&~valid),("fillOnUnknown",d&~valid&fill)):
            result[name]+=int(np.count_nonzero(mask))
    denom=result["reference"]+result["extra"]+result["outside"]
    result["matchOnUnion"]=result["matched"]/denom if denom else None
    return result


def partition(bands, shape, *, threshold=1, radius=0, scope=None):
    """4-neighbour free interiors. The brush radius only changes the cut network."""
    if (len(shape) != 2 or any(type(n) is not int or n < 1 or n > 30000 for n in shape)
            or shape[0]*shape[1] > 300000000):
        raise ValueError("Invalid registered grid")
    if type(radius) is not int or not 0 <= radius <= 64 or type(threshold) is not int or not 1 <= threshold <= 255:
        raise ValueError("Invalid boundary settings")
    ink = np.zeros(shape, np.uint8)
    used = 0
    for name, a in bands.items():
        if name not in BOUNDARIES:
            continue
        if a.shape != shape or a.dtype != np.uint8:
            raise ValueError(f"Unregistered boundary {name}")
        cv2.max(ink, a, dst=ink)
        used += 1
    if not used:
        raise ValueError("No structural input")
    if radius:
        cv2.dilate(ink, np.ones((2*radius+1,)*2, np.uint8), dst=ink)
    free = (ink < threshold).astype(np.uint8)
    if scope is not None:
        if scope.shape != shape or scope.dtype != np.bool_:
            raise ValueError("Expected a registered, boolean scope")
        free[~scope] = 0
    return cv2.connectedComponentsWithStats(free, connectivity=4)


def check_conflict(contacts, perimeter, tags, scale):
    """Weak edge clues can disqualify a guess. They cannot approve a surface."""
    if not np.isfinite(perimeter) or perimeter <= 0 or scale <= 0 or not np.isfinite(scale):
        raise ValueError("Invalid evidence scale")
    if any(not np.isfinite(c) or c < 0 or c > perimeter for c in contacts.values()):
        raise ValueError("Invalid contact count")
    path = contacts.get("kerb", 0) + contacts.get("joint", 0)
    wet = contacts.get("water", 0)
    green = contacts.get("lawn", 0) + contacts.get("shrub", 0)
    if wet >= max(3*scale, .10*perimeter) and path >= .20*perimeter:
        return "water_path"
    if (not tags and not wet and not green and not contacts.get("joint", 0)
            and not contacts.get("building", 0) and not contacts.get("wall", 0)
            and contacts.get("kerb", 0)*2 > perimeter):
        return "kerb_only"
    return None


def _propagate(seed, scope, hops):
    """Synchronous breadth-first expansion. On ties record both extreme IDs."""
    hi = np.array(seed, copy=True)
    hi[~scope] = 0
    lo = hi.copy()
    cap = np.iinfo(hi.dtype).max
    lo[lo == 0] = cap
    cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    for _ in range(hops):
        missing = (hi == 0) & scope
        if not missing.any():
            break
        mx = cv2.dilate(hi, cross)
        take = missing & (mx != 0)
        if not take.any():
            break
        mn = cv2.erode(lo, cross)
        hi[take] = mx[take]
        lo[take] = mn[take]
    # The low ID is a reproducible preview fallback only. Equal distance between
    # different owners is exposed to the caller even after the wavefront splits.
    lo[hi == 0] = 0
    return lo, hi != lo


def restore_strokes(seeds, scope, hops, *, tile_rows=384):
    """Grow only through the supplied domain, never through off-site shortcuts.

    A halo of hops rows gives exactly the full-grid result. The uint8/16
    constraint is checked before casting so excess owners cannot silently wrap.
    """
    if (seeds.ndim != 2 or seeds.dtype not in (np.uint8, np.uint16) or scope.shape != seeds.shape
            or scope.dtype != np.bool_ or not seeds.size or type(hops) is not int or
            not 0 <= hops <= MAX_STROKE_HOPS or type(tile_rows) is not int or tile_rows < 1):
        raise ValueError("Check seed IDs, scope, radius and tile size")
    out = np.empty_like(seeds)
    ambiguous = np.empty_like(scope)
    h = seeds.shape[0]
    for y in range(0, h, tile_rows):
        stop = min(h, y+tile_rows)
        a, b = max(0, y-hops), min(h, stop+hops)
        fill, ties = _propagate(seeds[a:b], scope[a:b], hops)
        out[y:stop] = fill[y-a:stop-a]
        ambiguous[y:stop] = ties[y-a:stop-a]
    return out, ambiguous


def bind_review(owners, source_digest, classes, suggestions, review):
    """Apply sparse evidence atomically. Unknown, contradictory or stale input cannot silently win."""
    if (owners.ndim != 2 or owners.dtype.kind not in "iu" or not owners.size or owners.min() < 0
            or suggestions.ndim != 1 or suggestions.dtype.kind not in "iu"
            or int(owners.max())+1 != len(suggestions)):
        raise ValueError("Invalid face index")
    if not isinstance(review,dict) or not isinstance(review.get('samples'),(list,tuple)):
        raise ValueError("Expected a sample list")
    if (not isinstance(source_digest, str) or len(source_digest) != 64
            or any(c not in "0123456789abcdef" for c in source_digest)
            or review.get("source") != source_digest or review.get("owners") != fingerprint(owners)):
        raise ValueError("Review belongs to another source or partition")
    domain = set(classes)
    if not domain or any(type(i) is not int or i < 0 or i > np.iinfo(suggestions.dtype).max for i in domain):
        raise ValueError("Material dictionary exceeds storage")
    if not set(np.unique(suggestions[1:])).issubset(domain):
        raise ValueError("Unknown proposed material")
    votes = defaultdict(set)
    h,w = owners.shape
    for index,item in enumerate(review["samples"],1):
        if not isinstance(item,(list,tuple)) or len(item)!=3:
            raise ValueError(f"Invalid sample {index}: expected [x, y, value]")
        x,y,value=item
        if not all(type(i) is int for i in (x,y,value)) or not (0 <= x < w and 0 <= y < h):
            raise ValueError("Invalid sample coordinate or label")
        owner = int(owners[y,x])
        if owner == 0 or value not in domain:
            raise ValueError("Review must resolve to an interior and known material")
        votes[owner].add(value)
    conflicts = sorted(k for k,v in votes.items() if len(v) != 1)
    if conflicts:
        raise ValueError(f"Split conflicting faces before classification: {conflicts[:10]}")
    values = suggestions.copy()
    marked = np.zeros(len(values), dtype=bool)
    for key, options in votes.items():
        values[key] = next(iter(options))
        marked[key] = True
    return values, marked


def review_summary(counts, approved, *, conflicts=0, missing=0, failed=0,
                   geometry_verified=False, style_verified=False, reviewed=False):
    """Approvals concern the declared geometry only, never the visibility of a fill."""
    if (approved.dtype != np.bool_ or counts.dtype.kind not in "iu" or counts.ndim != 1
            or counts.shape != approved.shape or (counts < 0).any()
            or any(type(n) is not int or n < 0 for n in (conflicts, missing, failed))
            or any(type(b) is not bool for b in (geometry_verified, style_verified, reviewed))):
        raise ValueError("Invalid review counts")
    total = sum(map(int, counts))
    pending = sum(map(int, counts[~approved]))
    ready = bool(total and geometry_verified and style_verified and reviewed
                 and not (pending or conflicts or missing or failed))
    return dict(total=total, pending=pending, approved=total-pending,
                conflicts=conflicts, missing=missing, failed=failed, releaseReady=ready)
