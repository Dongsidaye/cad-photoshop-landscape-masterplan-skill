"""Scale-aware, appearance-free features from registered CAD roles and connected faces.

The inputs are aligned masks (nonzero is ink), stats and labels as returned by
studio.surfaces.partition. Rows correspond to faces, including a reserved row 0.
The center coordinates are returned for review; they are never predictor inputs.
"""
import math
import cv2
import numpy as np

CONTEXT = ("kerb", "joint", "building", "site", "water", "plant", "sport",
           "stone", "wall", "detail", "pavement")
DETAILS = ("fluid", "basin", "rim", "fountain", "turf", "hedge", "run",
           "rubber", "furniture", "road", "pave_stone", "hatch")
GEOMETRY = ("solidity", "rect_fill", "slenderness", "corners", "hull_ratio",
            "holes", "outline_ratio", "area_depth", "perimeter_depth", "core")


def _interiors(ids, stats, scale):
    xy = np.zeros((len(stats), 2), np.int32)
    depth = np.zeros(len(stats), np.float32)
    geo = np.zeros((len(stats), len(GEOMETRY)), np.float32)
    for i in range(1, len(stats)):
        x,y,w,h,n = map(int, stats[i])
        patch = (ids[y:y+h, x:x+w] == i).astype(np.uint8)
        if n < 48*scale**2 or min(w,h) < 3 or w*h > 80000000:
            # The exterior must not allocate a canvas-sized float transform.
            pos = int(patch.argmax())
            xy[i] = x + pos%w, y + pos//w
            depth[i] = 1
            continue
        padded = cv2.copyMakeBorder(patch, 1,1,1,1, cv2.BORDER_CONSTANT, value=0)
        dt = cv2.distanceTransform(padded, cv2.DIST_L2, 5)
        _, d, _, (u,v) = cv2.minMaxLoc(dt)
        xy[i] = x+u-1, y+v-1
        depth[i] = d
        contours, _ = cv2.findContours(patch, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        outer = max(contours, key=cv2.contourArea)
        hull = cv2.convexHull(outer)
        per = max(1., cv2.arcLength(outer, True))
        a,b = cv2.minAreaRect(outer)[1]
        geo[i] = (n/max(n, cv2.contourArea(hull)), n/max(n,a*b),
                  min(a,b)/max(a,b,1), len(cv2.approxPolyDP(outer, max(.9, per*.008), True)),
                  cv2.arcLength(hull, True)/per, math.log1p(len(contours)-1),
                  cv2.contourArea(outer)/n, n/max(1,d*d), per/max(1,d),
                  np.count_nonzero(dt > d*.5)/n)
    if not np.array_equal(ids[xy[1:,1],xy[1:,0]], np.arange(1,len(stats))):
        raise ValueError("Interior seed outside face")
    return xy, depth, geo


def _border(ids):
    # One-pixel row halos avoid seam artifacts without materialising a full bitmap.
    parts = []
    for y in range(0, ids.shape[0], 512):
        stop = min(ids.shape[0],y+512)
        a = max(0,y-1)
        m = (ids[a:stop+1] > 0).astype(np.uint8)
        border = m > cv2.erode(m,np.ones((3,3),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0)
        yy,xx = np.nonzero(border[y-a:stop-a])
        parts.append(np.array([yy+y,xx],dtype=np.uint16))
    return np.concatenate(parts,axis=1).astype(np.int32)


def _enclosure(bins, px, py, margin):
    # Independent closure is a feature, never a rewrite of the ownership map.
    k = 2*margin+1
    ink = cv2.morphologyEx(bins,cv2.MORPH_CLOSE,np.ones((k,k),np.uint8))
    n, tags, stats, _ = cv2.connectedComponentsWithStats(1-ink,connectivity=4)
    outside = np.zeros(n,bool)
    outside[0] = True
    for edge in (tags[0],tags[-1],tags[:,0],tags[:,-1]):
        outside[edge] = True
    key = tags[py,px]
    return np.where(outside[key], 0, np.log1p(stats[key,4]))


def describe(regions, stats, centers, bands, *, unit=1.0, progress=None, details=False):
    """unit is measured pixels per reference unit. The caller chooses a common physical scale."""
    if (regions.ndim != 2 or regions.dtype.kind not in "iu" or not regions.size
            or regions.min() < 0 or regions.max() >= len(stats)
            or stats.shape != (len(stats),5) or centers.shape != (len(stats),2)
            or max(regions.shape)>30000 or not 0 < unit <= 64):
        raise ValueError("Invalid geometric features")
    h,w = regions.shape
    n = len(stats)
    xy,depth,geo = _interiors(regions,stats,unit)
    yy,xx = _border(regions)
    key = regions[yy,xx]
    per = np.bincount(key,minlength=n).clip(1)
    data = {}
    def col(k,v):
        a = np.array(v,dtype=np.float32,copy=True)
        a[0] = 0
        if not np.isfinite(a).all():
            raise ValueError("Invalid feature "+k)
        data[k] = a
    x,y,bw,bh,area = stats.astype(np.float64).T
    bw,bh,area = [np.maximum(v,1) for v in (bw,bh,area)]
    cx,cy = centers.T
    col("log_area",np.log1p(area/unit**2))
    col("log_minor",np.log1p(np.minimum(bw,bh)/unit))
    col("aspect",np.minimum(bw,bh)/np.maximum(bw,bh))
    col("box",area/(bw*bh))
    col("eccentricity",np.hypot((cx-x+.5)/bw-.5,(cy-y+.5)/bh-.5))
    col("edge",(x==0)|(y==0)|(x+bw==w)|(y+bh==h))
    col("log_depth",np.log1p(depth/unit))
    col("compactness",np.sqrt(area)/per)
    col("width",np.log1p(area/per/unit))
    col("irregularity",area/per/(depth+.1))
    col("per_span",per/(bw+bh))
    for i,k in enumerate(GEOMETRY):
        col(k,geo[:,i])
    step = max(1, round(4*unit))
    small_shape = ((w+step-1)//step,(h+step-1)//step)
    px = np.minimum(small_shape[0]-1, np.floor((xy[:,0]+.5)*small_shape[0]/w).astype(int))
    py = np.minimum(small_shape[1]-1, np.floor((xy[:,1]+.5)*small_shape[1]/h).astype(int))
    for k in CONTEXT+(DETAILS if details else ()):
        enclosed = k in ("building","site","plant","kerb","water","wall")
        if k not in bands:
            for kind in ("inside","contact","density17","density73","gap","peak","known"):
                col(kind+"_"+k,np.zeros(n))
            if enclosed:
                for m in (0,2,6):
                    col(f"ring{m}_{k}",np.zeros(n))
            if details:
                col("contact_count_"+k,np.zeros(n))
                col("net_ink_"+k,np.zeros(n))
            continue
        q = bands[k]
        if q.shape != regions.shape or q.dtype != np.uint8:
            raise ValueError("Unregistered evidence "+k)
        counts = np.bincount(regions[q>0], minlength=n)
        col("inside_"+k,counts/area)
        width = max(1, round(3*unit))*2+1
        near = cv2.dilate(q,np.ones((width,width),np.uint8))
        touches=np.bincount(key[near[yy,xx]>0],minlength=n)
        col("contact_"+k,touches/per)
        if details:
            col("contact_count_"+k,np.log1p(touches/unit))
            col("net_ink_"+k,np.log1p(counts/unit))
        small = cv2.resize(near,small_shape,interpolation=cv2.INTER_AREA)
        del near
        bins = (small>0).astype(np.uint8)
        for size in (17,73):
            avg = cv2.boxFilter(bins,cv2.CV_32F,(size,size))
            col(f"density{size}_{k}",avg[py,px])
        gap = cv2.distanceTransform(1-bins,cv2.DIST_L2,3)
        col("gap_"+k,np.log1p(np.minimum(gap[py,px],10000)*step/unit))
        col("peak_"+k,small[py,px]/255.)
        col("known_"+k,np.ones(n))
        if enclosed:
            for margin in (0,2,6):
                col(f"ring{margin}_{k}",_enclosure(bins,px,py,margin))
        if progress:
            progress(k)
    return np.stack(list(data.values()),axis=1),tuple(data),xy,depth
