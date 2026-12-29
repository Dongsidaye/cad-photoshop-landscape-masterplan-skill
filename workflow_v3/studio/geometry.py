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

def target(data):
    h,w=data["height"],data["width"]
    es=data["roles"].get("site",[])
    rings=[]
    for e in es:
        if (e.get("closed") or e['points'][0]==e['points'][-1]) and len(e['points'])>=3:
            p=sg.Polygon(e['points'],e.get("holes",[]))
            if not p.is_valid:
                fixed=sg.make_valid(p)
                if abs(fixed.area-p.area)>max(1,p.area*.00005):
                    raise ValueError('地块环自交，请确认红线')
                for q in sg.get_parts(fixed):
                    if q.geom_type=='Polygon':rings.append(q)
            else:rings.append(p)
    if not rings:
        rings=polygons(es,.001*w/3600)
    if not rings:raise ValueError("找不到独立闭合的地块环。请在图层映射中指定 site，图框不能代替地块。")
    areas=sorted(rings,key=lambda p:-p.area)
    accepted=[]
    for p in areas:
        if any(p.equals(g) for g in accepted):continue
        accepted.append(p)
    mask=np.zeros((h,w),np.uint8)
    report=[]
    for i,p in enumerate(accepted):
        depth=sum(q.covers(p) for q in accepted[:i])
        if any(q.overlaps(p) and q.intersection(p).area>max(2,p.area*.0002)for q in accepted[:i]):
            raise ValueError("多个地块边界存在重叠，须指定不冲突的范围")
        if p.difference(sg.box(-1,-1,w,h)).area>1:raise ValueError("地块超出当前图框")
        cv2.fillPoly(mask,[pts(p.exterior.coords)],255 if depth%2==0 else 0)
        for hole in p.interiors:cv2.fillPoly(mask,[pts(hole.coords)],0)
        report.append(dict(area=round(p.area,3),depth=depth,holes=len(p.interiors),bounds=p.bounds))
    if not mask.any():raise ValueError("目标区域为空")
    return mask,report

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
