"""Shared CAD-to-mask path. A rendering choice never writes back to the geometric owners."""
import hashlib
import json
import numpy as np
from .surfaces import bind_review, restore_strokes, fingerprint, review_summary
from .learning import from_samples, review_order

PENDING = 255


def source_key(bands, settings):
    """Bind revision to actual inputs, units and the meaning of the numeric legend."""
    return source_from_digests({name:fingerprint(a) for name,a in bands.items()}, settings)


def source_from_digests(inputs, settings):
    payload = {"schema":1, "settings":settings, "inputs":inputs}
    encoded=json.dumps(payload,sort_keys=True,allow_nan=False,separators=(",",":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def classify(owners, source, codes, stats, features, review, *, trees=120, learn_until=None):
    """Accept evidence only on the geometry to which it belongs. Never issue a sign-off."""
    if (not codes or 0 not in codes or PENDING in codes or
            any(type(k) is not int or not 0<=k<PENDING for k in codes)):
        raise ValueError("Define codes 0 (paper) through 254; 255 is reserved for uncertain areas")
    if (owners.ndim!=2 or owners.dtype.kind not in 'iu' or not owners.size or owners.min()<0
            or stats.shape!=(len(features),5) or stats.dtype.kind not in 'iu'
            or len(features)!=int(owners.max())+1 or features.ndim!=2 or not np.isfinite(features).all()):
        raise ValueError("Missing face metadata")
    n = len(features)
    counts=np.zeros(n,np.int64)
    for start in range(0,owners.shape[0],384):
        counts+=np.bincount(owners[start:start+384].ravel().astype(np.intp,copy=False),minlength=n)
    if np.any(counts[1:]==0) or not np.array_equal(counts,stats[:,4]):
        raise ValueError("Face areas must match the registered partition")
    labels,marked=bind_review(owners,source,codes,np.zeros(n,np.uint8),review)
    values=labels.copy()
    margin=np.zeros(n,np.float32)
    area=stats[1:,4].astype(np.int64)
    # Optional off-site faces get explicit decisions only. They never teach
    # material classes to an interior, even when their area dominates the sheet.
    end=n if learn_until is None else learn_until
    if type(end) is not int or not 1<end<=n:
        raise ValueError("Invalid training subset")
    local=marked.copy()
    local[end:]=False
    trainable=np.unique(labels[local]).size>=2
    values[~marked]=PENDING
    if trainable:
        values[1:end],margin[1:end],_=from_samples(features[1:end],area[:end-1],labels[1:end],marked[1:end],trees=trees)
    next_ids=review_order(area,marked[1:],margin[1:])
    values[0]=PENDING
    missing=sorted(set(codes)-set(np.unique(labels[local]).tolist()))
    audit=review_summary(area,np.zeros_like(marked[1:]),missing=len(missing))
    audit.update(evidenceFaces=int(marked.sum()),evidencePixels=int(area[marked[1:]].sum()),
                 missingCodes=missing,interiorFaces=n-1,unseenFaces=int((~marked[1:]).sum()),
                 disputedVotes=int(((margin[1:end]==0)&~marked[1:end]).sum()) if trainable else 0,
                 modelTrained=bool(trainable and not marked[1:end].all()),status="proposal")
    return values,marked,margin,next_ids+1,audit


def paint(owners, values, domain, hops, *, tile_rows=384):
    """Fill the stroke underlay on the domain. Zero/paper is itself a valid seed.

    Positive seed codes are offset by one, reserving 0 for unreachable pixels.
    Unknown is also a seed, preventing certainty being imported into a hole.
    """
    if (owners.ndim!=2 or owners.dtype.kind not in "iu" or owners.min()<0
            or values.dtype!=np.uint8 or values.ndim!=1 or int(owners.max())+1!=len(values)
            or domain.shape!=owners.shape or domain.dtype!=np.bool_):
        raise ValueError("Incompatible rendering grid")
    lut=values.astype(np.uint16)+1
    lut[0]=0
    image,ties=restore_strokes(lut[owners],domain,hops,tile_rows=tile_rows)
    unseen=domain & (image==0)
    image[~domain]=1
    image[unseen]=PENDING+1
    return (image-1).astype(np.uint8),ties,unseen


def layer_mask(materials, primary, *, cover=()):
    """Top-facing surfaces have one class. Marks can sit over a declared, continuous support."""
    if any(type(i) is not int or not 1<=i<PENDING for i in (primary,*cover)):
        raise ValueError("Paper and unknown are never a material layer")
    pixels=materials==primary
    for other in cover:
        pixels |= materials==other
    return pixels.astype(np.uint8)*255


def close_ink_voids(materials, uncertain_paper, protected, *, max_area, domain=None):
    """Underpaint dense, enclosed stroke gaps without treating every hole as landscape.

    Eligible paper is explicitly supplied by the caller. At least one unreachable
    stroke and precisely one positive class around the *entire* component are
    required. No rule for a solid architectural hole or an open site edge.
    """
    import cv2
    if (materials.ndim!=2 or materials.dtype!=np.uint8 or not materials.size
            or uncertain_paper.shape!=materials.shape or protected.shape!=materials.shape
            or protected.dtype!=np.bool_ or uncertain_paper.dtype!=np.bool_
            or type(max_area) is not int or max_area<=0):
        raise ValueError("Invalid registered stroke masks")
    if domain is not None:
        if domain.dtype!=np.bool_ or domain.shape!=materials.shape:
            raise ValueError("Invalid display domain")
        protected=protected|~domain
    region=((materials==PENDING) | ((materials==0)&uncertain_paper)) & ~protected
    n,ids,stats,_=cv2.connectedComponentsWithStats(region.astype(np.uint8),connectivity=4)
    h,w=ids.shape
    touched=np.unique(ids[materials==PENDING])
    cross=cv2.getStructuringElement(cv2.MORPH_CROSS,(3,3))
    result=materials.copy()
    accepted=[]
    for i in touched:
        if i==0:continue
        x,y,bw,bh,area=map(int,stats[i])
        if not (0<x and 0<y and x+bw<w and y+bh<h and area<=max_area):
            continue
        r=np.s_[y-1:y+bh+1,x-1:x+bw+1]
        patch=(ids[r]==i).astype(np.uint8)
        edge=cv2.dilate(patch,cross)>patch
        around=materials[r][edge]
        if (not len(around) or around[0] in (0,PENDING) or np.any(protected[r][edge])
                or not np.all(around==around[0])):
            continue
        result[r][patch>0]=around[0]
        accepted.append(dict(rect=[x,y,bw,bh],pixels=area,code=int(around[0])))
    return result,accepted
