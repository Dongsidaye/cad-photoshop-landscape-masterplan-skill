"""Localized subface proposals. Unverified closures remain review decisions."""
import cv2
import shapely as sg
import numpy as np
from .common import draw
from .geometry import lines

def sport_faces(roles,k):
    # A hall or a plaza rectangle without playing lines is never enough.
    es=roles.get('sport',[])
    items=[(e,sg.LineString(e['points']))for e in es if len(e['points'])==2]
    if len(items)<7:return
    candidates=[(e,g)for e,g in items if g.length>25*k]
    for e,g in candidates:
        u,v=map(np.array,g.coords)
        axis=(v-u)/g.length
        normal=np.array([-axis[1],axis[0]])
        for other,q in candidates:
            if str(other['id'])<=str(e['id']) or abs(g.length-q.length)>.02*g.length:continue
            a,b=map(np.array,q.coords)
            if np.linalg.norm(u-b)<np.linalg.norm(u-a):a,b=b,a
            depth=abs((a-u)@normal)
            if not 1.7<=g.length/max(depth,1e-6)<=2.45:continue
            if abs((a-u)@axis)>k or abs((b-v)@axis)>k:continue
            p=sg.Polygon([u,v,b,a])
            if not p.is_valid:continue
            crosscut=[];parallel=[]
            for ent,line in items:
                if not p.buffer(k*.6).covers(line):continue
                delta=np.diff(np.array(line.coords),axis=0)[0]
                if abs(delta@axis)<k*.5 and abs(delta@normal)>.64*depth:
                    crosscut.append(ent["id"])
                if abs(delta@normal)<k*.5 and abs(delta@axis)>.28*g.length:
                    parallel.append(ent["id"])
            if len(crosscut)>=4 and len(parallel)>=4:
                yield p,sorted(set(crosscut+parallel))
                break

def pools(roles,k):
    # Find facing, open L/U rims. Use orthogonal continuations only for a
    # review candidate, retaining the original terminal vertices for audit.
    parts=[]
    for e in roles.get('rim',[]):
        if e.get('closed') or len(e['points'])<3:continue
        g=sg.LineString(e["points"])
        if g.length>100*k:parts.append((e,g))
    seen=[]
    for e,g in sorted(parts,key=lambda r:r[1].length):
        for f,q in parts:
            if q.length<=g.length:continue
            a,b=g.coords[0],g.coords[-1]
            c,d=q.coords[0],q.coords[-1]
            gaps=[np.linalg.norm(np.subtract(b,c)),np.linalg.norm(np.subtract(d,a))]
            if not 2*k<min(gaps)<=max(gaps)<min(g.length*.3,80*k):continue
            p=sg.Polygon([*g.coords,(c[0],b[1]),*q.coords,(d[0],a[1])])
            if not p.is_valid or p.area<400*k*k or p.area/p.envelope.area<.5:continue
            if any(p.intersection(o).area>.5*min(p.area,o.area)for o in seen):continue
            seen.append(p)
            yield p,[e["id"],f["id"]],[b,c,d,a]

def yards(roles,labels,site,k,log):
    """Propose bounded private yards using local, reversible gap tests only."""
    h,w=site.shape
    barriers=np.zeros_like(site)
    for r in ('wall','building','kerb'):draw(barriers,roles.get(r,[]))
    barriers[site==0]=255
    area=np.zeros_like(site)
    accepted=[]
    for e in roles["text"]:
        if e['text'] not in ('主庭院','庭院'):continue
        x,y=map(round,e['points'][0])
        if not(0<=x<w and 0<=y<h and site[y,x]) or area[y,x]:continue
        rad=max(45,int(370*k))
        left=max(0,x-rad);top=max(0,y-rad);s=np.s_[top:y+rad,left:x+rad]
        ox,oy=x-left,y-top
        crop=barriers[s]
        for width in (0,14,27,45,66):
            a=crop.copy()
            if width:
                size=2*int(k*width/2)+1
                for kernel in ((size,1),(1,size)):
                    a=cv2.morphologyEx(a,cv2.MORPH_CLOSE,cv2.getStructuringElement(cv2.MORPH_RECT,kernel))
            if a[oy,ox]:continue
            n,_,_,(l,t,bw,bh)=cv2.floodFill(a,None,(ox,oy),128,flags=4)
            if l<=0 or t<=0 or l+bw>=crop.shape[1] or t+bh>=crop.shape[0]:continue
            if n<45*k*k or n>46000*k*k or bw>375*k or bh>310*k:continue
            if not width:break
            mask=(a==128)&(labels[s]==0)&(area[s]==0)
            if np.count_nonzero(mask)<40*k*k:break
            # Keep only those temporary closures which touch the proposed face.
            contact=cv2.dilate((a==128).astype('uint8'),np.ones((3,3),np.uint8))
            holes=(contact!=0)&(crop==0)&(a==255)
            yy,xx=np.where(holes)
            area[s][mask]=1
            accepted.append((e,s,mask,width))
            log.append(dict(textId=e["id"],maxGap=width*k,virtualPixels=int(holes.sum()),
                contacts=np.column_stack((xx+left,yy+top)).tolist(),state="review"))
            break
    return accepted
