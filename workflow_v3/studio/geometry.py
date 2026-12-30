"""Topology in CAD pixel coordinates. No global gap repair."""
from collections import Counter
import numpy as np
import shapely as sg
import cv2
from .common import pts,ring,draw,identity

def lines(entities):
    for e in entities:
        p=e['points']
        if len(p)<2:continue
        yield sg.LineString(p+[p[0]] if e.get('closed') and p[0]!=p[-1] else p)
        for q in e.get("holes",[]):
            if len(q)>2:yield sg.LinearRing(q)

def polygons(es,step,log=None):
    data=list(lines(es))
    if not data:return []
    groups=sg.polygonize_full(sg.get_parts(sg.union_all(data,grid_size=step)))
    if log is not None:
        log.update(dict(zip(("faces","cuts","dangling","invalid"),[len(g.geoms)for g in groups])))
        log["danglingEnds"]=[[list(g.coords[0]),list(g.coords[-1])] for g in groups[2].geoms]
    return sorted((p for p in groups[0].geoms if p.area>.001),key=lambda g:(-g.area,g.bounds))

def _site_polygons(entities, step):
    explicit = []
    loose = []
    for entity in entities:
        points = entity['points']
        if len(points) < 2:
            continue
        if entity.get('closed') or points[0] == points[-1]:
            if len(points) < 3:
                raise ValueError('地块闭合轮廓点数不足，请确认红线')
            polygon = sg.Polygon(points, entity.get('holes', []))
            if polygon.is_valid:
                explicit.append(polygon)
                continue
            fixed = sg.make_valid(polygon)
            parts = [p for p in sg.get_parts(fixed) if p.geom_type == 'Polygon']
            if not parts or abs(fixed.area - polygon.area) > max(1, polygon.area * .00005):
                raise ValueError('地块环自交，请确认红线')
            explicit.extend(parts)
        else:
            line = sg.LineString(points)
            if not line.is_valid or not line.is_simple:
                raise ValueError('地块线段无效或自相交，请确认红线')
            loose.append(line)

    if not loose:
        return explicit
    index = sg.STRtree(loose)
    if any(index.query(line, predicate='crosses').size for line in loose):
        raise ValueError('地块线段相交且未在端点连接，请确认红线')
    # Mixed inputs need their original vertices to identify duplicate contours.
    # Keep the legacy CAD grid tolerance for drawings made entirely of lines.
    noded = sg.union_all(loose, grid_size=None if explicit else step)
    faces = sg.get_parts(sg.polygonize(sg.get_parts(noded)))
    # Each bounded face supplies one contour. Its interior rings also occur
    # as the exterior of their own face, so counting both would lose parity.
    outlines = [sg.Polygon(face.exterior) for face in faces]
    return explicit + [p for p in outlines if p.area > .001]


def _rounded_shared_edge(first, second):
    """Accept only a shared seam lost to four-place CAD projection.

    The grid is a diagnostic, never used to redraw a contour. A small area
    alone cannot distinguish a long seam from a real incursion.
    """
    step = .0001
    for polygon in (first, second):
        vertices = sg.get_coordinates(polygon)
        if not np.array_equal(vertices, np.round(vertices, 4)):
            return False
    overlap = first.intersection(second)
    parts = sg.get_parts(overlap)
    shared = sg.union_all([p for p in parts if p.geom_type == 'LineString'])
    if not shared.length or any(p.area and not p.intersects(shared) for p in parts):
        return False
    seam = sg.intersection(first, second, grid_size=step)
    if seam.area or not seam.length:
        return False
    return seam.buffer(step).covers(overlap)


def _site_mask(accepted, parents, h, w):
    """Subtract each completed child only from its parent, then union roots."""
    mask = np.zeros((h, w), np.uint8)
    pending = {}

    def tile(index):
        if index not in pending:
            vertices = pts(accepted[index][0].exterior.coords)
            x, y = np.maximum(vertices.min(axis=0), 0)
            r, b = np.minimum(vertices.max(axis=0) + 1, (w, h))
            local = np.zeros((max(0, b-y), max(0, r-x)), np.uint8)
            if local.size:
                cv2.fillPoly(local, [vertices - (x, y)], 255)
            pending[index] = (x, y, local)
        return pending[index]

    # Parents are always larger, so reversed order finishes every child
    # before it is used. No recursion limit for deeply nested contours.
    for index in reversed(range(len(accepted))):
        parent = parents[index]
        if parent is None and index not in pending:
            cv2.fillPoly(mask, [pts(accepted[index][0].exterior.coords)], 255)
            continue
        x, y, part = tile(index)
        del pending[index]
        if not part.size:
            continue
        rows, cols = part.shape
        if parent is None:
            mask[y:y+rows, x:x+cols] |= part
        else:
            left, top, target = tile(parent)
            target[y-top:y-top+rows, x-left:x-left+cols] &= ~part
    return mask


def target(data):
    h, w = data['height'], data['width']
    sources = _site_polygons(data['roles'].get('site', []), .001 * w / 3600)
    if not sources:
        raise ValueError('找不到独立闭合的地块环。请在图层映射中指定 site，图框不能代替地块。')

    contours = [(sg.Polygon(source.exterior), source) for source in sources]
    contours.extend((sg.Polygon(hole), None) for source in sources for hole in source.interiors)
    # Parents precede children. Prefer explicit holes and sources carrying
    # interior rings when matching redundant drawings of the same contour.
    contours.sort(key=lambda item: (-item[0].area, item[0].bounds,
                                    item[1] is not None, item[1].area if item[1] is not None else 0,
                                    len(item[0].exterior.coords), item[0].normalize().wkb))
    accepted = []
    parents = []
    reports = []
    frame = sg.box(-1, -1, w, h)
    for contour, source in contours:
        duplicate = next((item for item in accepted
                          if item[0].bounds == contour.bounds and item[0].equals(contour)), None)
        if duplicate is not None:
            previous = duplicate[1]
            if (previous is not None and source is not None and len(previous.interiors)
                    and len(source.interiors) and not previous.equals(source)):
                raise ValueError('同一地块外环包含冲突的孔洞范围')
            continue
        depth = 0
        ancestor = None
        rounded = False
        for index, (parent, _) in enumerate(accepted):
            if parent.covers(contour):
                if parent.boundary.intersection(contour.boundary).length > 0:
                    raise ValueError('内外地块轮廓共边，无法确认孔洞范围')
                if parents[index] != ancestor:
                    raise ValueError('地块轮廓有多个互相冲突的父级')
                ancestor = index
                depth += 1
            elif parent.overlaps(contour):
                if (source is not None and not depth and parents[index] is None
                        and _rounded_shared_edge(parent, contour)):
                    rounded = True
                    continue
                raise ValueError('多个地块边界存在重叠，须指定不冲突的范围')
        if rounded and depth:
            raise ValueError('孔洞或内岛存在重叠，请确认地块边界')
        if contour.difference(frame).area > 1:
            raise ValueError('地块超出当前图框')
        accepted.append((contour, source))
        parents.append(ancestor)
        if source is not None:
            reports.append((source, depth))
    mask = _site_mask(accepted, parents, h, w)
    if not mask.any():
        raise ValueError('目标区域为空')

    reports.sort(key=lambda item: (-item[0].area, item[0].bounds))
    return mask, [dict(area=round(p.area, 3), depth=depth, holes=len(p.interiors), bounds=p.bounds)
                  for p, depth in reports]

def polygon_patch(p,w,h):
    x,y,r,b=p.bounds
    x,y,r,b=max(0,int(x)-1),max(0,int(y)-1),min(w,int(r)+2),min(h,int(b)+2)
    if x>=r or y>=b:return None,None
    a=np.zeros((b-y,r-x),np.uint8)
    cv2.fillPoly(a,[pts(g.coords)-np.int32([x,y]) for g in [p.exterior,*p.interiors]],1)
    return (slice(y,b),slice(x,r)),a.astype(bool)

def opening_faces(data):
    es=data["roles"]
    hints=[e for e in es["text"] if e['text'] in ("采光天窗","采光井","外廊","下沉庭院","休息平台")]
    if not hints:return []
    w=data["width"]
    scale=w/3600
    segs=[];ids=[]
    for r in ("local","wall","building","joint","kerb"):
        for e in es.get(r,[]):
            seq=e["points"]+([e["points"][0]]if e.get("closed") else [])
            for a,b in zip(seq,seq[1:]):
                if abs(b[0]-a[0])+abs(b[1]-a[1])>0.2*scale:
                    segs.append([a,b]);ids.append(e["id"])
    if not segs:return [(e,None,[])for e in hints]
    a=np.asarray(segs)
    geom=sg.linestrings(a)
    tree=sg.STRtree(geom)
    result=[]
    for e in hints:
        x,y=e["points"][0]
        t=e['text']
        radius=(132 if t in ("采光井","采光天窗") else 139)*scale
        near=tree.query(sg.box(x-radius,y-radius,x+radius,y+radius))
        p=None;used=[]
        if len(near) and t=="采光天窗":
            # Four real edges spanning the text; a cross inside a skylight
            # must not select one triangular half of its opening.
            local=a[near]; lo=local.min(1);hi=local.max(1)
            u,v=lo.T;r,b=hi.T
            eps=.28*scale
            V=(r-u<eps)&(v<y-eps)&(b>y+eps)
            H=(b-v<eps)&(u<x-eps)&(r>x+eps)
            def by(ok,dist):
                f=np.flatnonzero(ok)
                return f[np.argsort(dist[f])[:7]]
            options=[]
            for i in by(V&(r<x-4*scale),x-r):
                for j in by(V&(u>x+4*scale),u-x):
                    for k in by(H&(b<y-1.5*scale),y-b):
                        for m in by(H&(v>y+1.5*scale),v-y):
                            L,R,T,B=r[i],u[j],b[k],v[m]
                            if not 13*scale<R-L<155*scale or not 6*scale<B-T<86*scale:continue
                            if (max(v[i],v[j])<=T+eps and min(b[i],b[j])>=B-eps
                                and max(u[k],u[m])<=L+eps and min(r[k],r[m])>=R-eps):
                                options.append(((R-L)*(B-T),[L,T,R,B],[i,j,k,m]))
            if options:
                smallest=min(options)[1]
                _,bb,inds=max(c for c in options if np.max(np.abs(np.subtract(c[1],smallest)))<=3.1*scale)
                p=sg.box(*bb)
                used=[ids[near[i]] for i in inds]
        if p is None and len(near):
            pieces=sg.get_parts(sg.union_all(geom[near],grid_size=.03*scale))
            candidates=sg.get_parts(sg.polygonize(pieces))
            good=sg.intersects_xy(candidates,x,y)&(sg.area(candidates)>8*scale**2)
            pool=candidates[good]
            if len(pool):
                q=pool[sg.area(pool).argmin()]
                if q.area<scale**2*(16400 if t in ("采光井","采光天窗") else 30000):
                    p=q
                    hits=near[sg.length(sg.intersection(geom[near],p.boundary.buffer(.08*scale)))>scale]
                    used=sorted({ids[i]for i in hits})[:48]
        result.append((e,p,used))
    return result

def trim(labels,records):
    """Re-key with the actual pixel membership, never just a sequential ID."""
    from scipy.ndimage import find_objects
    info={o['index']:o for o in records}
    out=[]
    renumber=np.zeros(int(labels.max())+1,np.uint16)
    for i,s in enumerate(find_objects(labels),1):
        if s is None: continue
        if len(out)>=65534:raise ValueError("对象数量超限，请检查结构层映射")
        sy,sx=s
        bb=[sx.start,sy.start,sx.stop,sy.stop]
        m=labels[s]==i
        g=identity(m,bb)
        o=dict(info[i],index=len(out)+1,id="o"+g[:16],bbox=bb,pixels=int(m.sum()),geometryHash=g)
        renumber[i]=o["index"]
        out.append(o)
    return renumber[labels],out

def neighbors(labels,objects):
    keys=[]
    for a,b in ((labels[1:,:],labels[:-1,:]),(labels[:,1:],labels[:,:-1])):
        ok=(a!=b)&(a!=0)&(b!=0)
        x=a[ok].astype(np.int64);y=b[ok].astype(np.int64)
        keys.append(np.minimum(x,y)*65536+np.maximum(x,y))
    rel=[{} for _ in range(len(objects)+1)]
    pairs,counts=np.unique(np.concatenate(keys),return_counts=True)
    for k,n in zip(pairs,counts):
        i,j=divmod(int(k),65536)
        rel[i][objects[j-1]["id"]]=int(n)
        rel[j][objects[i-1]["id"]]=int(n)
    for o,adj in zip(objects,rel[1:]):
        o["neighbors"]=adj
