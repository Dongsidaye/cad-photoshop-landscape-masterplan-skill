"""Rendering reads expression inputs only after a material assignment exists."""
from collections import defaultdict
import numpy as np
import cv2
from .common import CODES,MATERIALS,draw,ring,load,save,write,read,image_codes,rgb,pts,digest
from .source import STRUCTURE

def shadow(mask,steps):
    if type(steps)!=int or not 1<=steps<=120:raise ValueError('投影步数应为 1 至 120 的整数')
    # (0,0), (-1,0), (-1,-1), (-2,-1), ... Max union, zero outside.
    n=min(steps,min(mask.shape)-1)
    out=mask.copy()
    if n<=0:return out
    # Grow a contiguous union of diagonal shifts [0,length) by at most
    # doubling. Then add the horizontal half-steps and final diagonal.
    length=1
    while length<n:
        d=min(length,n-length)
        out[:-d,:-d]=np.maximum(out[:-d,:-d],out[d:,d:])
        length+=d
    out[:,:-1]=np.maximum(out[:,:-1],out[:,1:])
    np.maximum(out[:-n,:-n],mask[n:,n:],out=out[:-n,:-n])
    return out

def layer(key,name,c,kind="overlay",opacity=100):
    d=dict(id=key,name=f'[LPS] {key} · {name}',hex=c,kind=kind,opacity=opacity,file=key+'.png')
    if key=='wall':d['effect']='wall_shadow'
    return d

def cache_art(root,site,d,art):
    roles=d["roles"];h,w=site.shape
    thin=max(1,round(w/7500))
    inventory=[]
    def lines(id,name,groups,hex,opacity,width=thin,clip=True):
        img=np.zeros_like(site)
        for group in groups:
            draw(img,(e for e in group if e['kind']=='line'),255,width,True)
        if clip:img[site==0]=0
        if img.any():
            save(root/(id+'.png'),img)
            inventory.append(layer(id,name,hex,opacity=opacity))
    lines('structure','地面与墙体线稿',[roles.get(r,[])for r in ('kerb','wall','water','lawn','shrub','joint','rim')],"#373D37",67)
    lines('detail','构筑细节',[art.get('detail',[])],"#555C54",35)
    lines('sport_lines','运动场标线',[roles.get('sport',[]),roles.get('track',[])],"#FDF8E9",89)
    lines('layout','铺装排版',[art.get("layout",[])],"#555950",38)
    pattern=np.zeros_like(site)
    for e in art.get('layout',[]):
        fragments=e.get('strokes')
        if fragments:
            cv2.polylines(pattern,[np.int32(np.rint(seg))for seg in fragments],False,255,thin,cv2.LINE_AA)
    pattern[site==0]=0
    if pattern.any():
        save(root/'joints.png',pattern)
        inventory.append(layer('joints','铺装纹理 · CAD 原生填充','#59605B',opacity=23))
    lines('terrain','等高线',[art.get("terrain",[])],"#5B754E",44)
    lines('outline','建筑轮廓',[roles.get('building',[])],"#202727",92)
    lines('floor','建筑首层',[art.get('floor',[])],"#495255",40)
    lines('site','用地边界',[roles["site"]],"#313F3A",80,clip=False)
    lines('fire','消防通道',[art.get("fire",[])],"#D73537",92,thin+1)
    hatches=[]
    for e in art.get("layout",[]):
        if e['kind']=='hatch' and len(e['points'])>=3:
            hatches.append({k:v for k,v in e.items()if k!="strokes"})
    inventory_file=dict(strategy="adjacent",lines=inventory,hatches=hatches,normalWidth=thin,fireWidth=thin+1)
    write(root/'appearance.json',inventory_file)

def read_layout(root):
    layout=read(root/'appearance.json')
    if (root/'layout.png').exists():layout['strokes']=load(root/'layout.png')
    if layout.get('preservePanelPhases'):
        ref=load(root/'panel-reference.png')
        if ref.dtype!=np.uint8 or ref.ndim!=2 or not np.all((ref==0)|(ref==255)):
            raise ValueError('铺装跳色参照蒙版损坏')
        layout['panelReference']=ref>0
    return layout

def paving(site,layout,hard):
    # Independent texture lanes. Each pattern gets two distinct neighboring
    # shade values. Alternate connected slabs, never checkerboard pixels.
    shapes=layout["hatches"]
    palette=sorted(set(str(e.get('pattern') or 'CAD') for e in shapes))
    patterns={key:i for i,key in enumerate(palette)}
    def order(e):
        v=np.array(e['points'])
        return (-abs(cv2.contourArea(pts(v))),str(e['id']))
    idx=np.zeros(site.shape,np.uint16)
    seq=defaultdict(int)
    combinations={}
    phases=adjacent_phases(shapes,layout.get('locked',{})) if layout.get('strategy')=='adjacent' else {}
    for e in sorted(shapes,key=order):
        name=str(e.get('pattern') or 'CAD')
        p=patterns[name]
        value=p*2+1+phases.get(e["id"],seq[p]%2)
        seq[p]+=1
        combinations[value]=name
        ring(idx,e,value)
    # Diagnostic copies retain the pre-edit line panel order. Clip to the
    # latest hard surface only after assigning phases, so removing one panel
    # does not reverse every subsequent panel in an unrelated street.
    reference=layout.get('panelReference',hard)
    if reference.shape!=hard.shape or reference.dtype!=np.bool_:
        raise ValueError('铺装跳色参照范围不符')
    # Also alternate whole line-defined paving panels where there is no
    # hatch entity. Fragment edges stay within the frozen hard mask.
    if layout.get("strokes") is not None:
        strokes=layout["strokes"]
        free=(reference & (strokes<90)&(idx==0)).astype(np.uint8)
        n,components,stats,_=cv2.connectedComponentsWithStats(free,connectivity=4)
        flags=np.zeros(n,np.uint16)
        base=len(patterns)*2+1
        i=0
        for j in range(1,n):
            x,y,w,h,area=map(int,stats[j])
            if area<max(20,25*(site.shape[1]/3600)**2) or min(w,h)<4:continue
            if area>site.size*.013:continue
            s=np.s_[max(y-1,0):y+h+1,max(x-1,0):x+w+1]
            edge=cv2.dilate((components[s]==j).astype(np.uint8),np.ones((3,3),np.uint8))
            if np.count_nonzero(edge & (strokes[s]>90))<.6*(w+h):continue
            flags[j]=base+i%2
            combinations[int(flags[j])]='线划板块'
            i+=1
        idx[free!=0]=flags[components[free!=0]]
    idx[~hard]=0
    used=set(np.unique(idx).tolist())-{0}
    for value in sorted(used):
        i=(value-1)//2
        v=(157 if value%2 else 204)+((13*i+9)%37-18)
        c="#%02X%02X%02X"%(v+min(7,i//37),v+1,v-4)
        yield layer(f'pave_{value:03d}',f'{combinations[value][:70]} · {"深" if value%2 else "浅"}',c,'appearance'),(idx==value).astype('uint8')*255

def cards():
    return [dict(id=k,name=n,hex=c,layerName=layer(k,n,c)['name'])for k,(n,c)in MATERIALS.items()]

def compose(img,alpha,hex,opacity):
    bb=cv2.boundingRect(alpha)
    if not bb[2]:return
    x,y,w,h=bb
    color=rgb(hex)
    if opacity==100 and not cv2.countNonZero(cv2.inRange(alpha,1,254)):
        # Exact solid fill without float conversion or allocating an RGB canvas.
        roi=img[y:y+h,x:x+w]
        mask=alpha[y:y+h,x:x+w]
        cv2.bitwise_xor(roi,roi,dst=roi,mask=mask)
        cv2.add(roi,(*color,0),dst=roi,mask=mask)
        return
    base=np.array(color,np.float32)
    for top in range(y,y+h,250):
        s=np.s_[top:min(top+250,y+h),x:x+w]
        a=alpha[s]
        count=cv2.countNonZero(a)
        if not count:continue
        if count<a.size//5:
            # Antialiased CAD lines often span the image but cover very little of it.
            u,v=cv2.findNonZero(a).reshape(-1,2).T
            s=(v+top,u+x)
        t=alpha[s][...,None].astype(np.float32)*(opacity/25500)
        img[s]=(img[s]*(1-t)+base*t+.5).astype(np.uint8)

def render(root,folder,labels,objects,meta,steps=32):
    site=load(root/'target.png')
    codes=image_codes(labels,objects)
    save(folder/'materials.png',codes)
    save(folder/'owners.png',labels)
    img=np.full((*site.shape,3),255,np.uint8)
    layers=[]
    def put(spec,m):
        save(folder/spec['file'],m)
        layers.append(spec)
        compose(img,m,spec["hex"],spec["opacity"])
    def material(k):
        return cv2.compare(codes,CODES[k],cv2.CMP_EQ)
    for k,(n,c) in MATERIALS.items():
        if k not in ('building','wall'):put(layer(k,n,c,'material'),material(k))
    layout=read_layout(root)
    for spec,m in paving(site,layout,codes==CODES["hard"]):
        put(spec,m)
    wall=material('wall')
    wall_fx=cv2.GaussianBlur(cv2.warpAffine(wall,np.float32([[1,0,-6],[0,1,-6]]),(site.shape[1],site.shape[0])),(0,0),4)
    compose(img,wall_fx,"#000000",75)
    put(layer('wall',*MATERIALS['wall'],'material'),wall)
    building=material('building')
    put(layer('building_shadow','建筑投影','#000000','shadow',26),shadow(building,steps))
    put(layer('building',*MATERIALS['building'],'material'),building)
    for spec in layout['lines']:
        m=load(root/spec['file'])
        if spec['id'] in ('layout','joints'):m[~np.isin(codes,[CODES['hard'],CODES['water'],CODES['terrace']])]=0
        if spec['id']=='terrain':m[~np.isin(codes,[CODES['lawn'],CODES['shrub']])]=0
        put(spec,m)
    write(folder/'layers.json',dict(meta,layers=layers,shadowSteps=steps))
    save(folder/'preview.png',img)
    factor=min(1,1720/img.shape[1])
    save(folder/'preview.jpg',cv2.resize(img,None,fx=factor,fy=factor,interpolation=cv2.INTER_AREA),95)
    return layers


def adjacent_phases(shapes,locks):
    """Alternate by neighboring panels, independently per texture and source ID."""
    from shapely import Polygon,STRtree,make_valid
    from collections import deque
    families=defaultdict(list)
    if not set(locks).issubset({str(e['id'])for e in shapes})or any(v not in (0,1)for v in locks.values()):
        raise ValueError('无效铺装锁色，需输入当前图元编号和 0 或 1')
    for e in shapes:families[str(e.get("pattern")or"CAD")].append(e)
    result={}
    for parts in families.values():
        parts=sorted(parts,key=lambda e:(min(x[1]for x in e["points"]),min(x[0]for x in e["points"]),e['id']))
        polygons=[make_valid(Polygon(e["points"],e.get("holes",[])))for e in parts]
        tree=STRtree(polygons)
        ids=[e['id']for e in parts]
        assigned={i:locks[v] for i,v in enumerate(ids)if v in locks}
        visited=set()
        for i in [*assigned,*range(len(parts))]:
            if i in visited:continue
            if i not in assigned:assigned[i]=i%2
            queue=deque([i])
            while queue:
                j=queue.popleft()
                if j in visited:continue
                visited.add(j)
                g=polygons[j]
                cand=tree.query(g,predicate='dwithin',distance=2.0)
                for n in sorted(cand,key=lambda t:(-g.boundary.intersection(polygons[t].boundary).length,int(t))):
                    n=int(n)
                    if n==j or n in visited:continue
                    if g.overlaps(polygons[n]) or g.contains(polygons[n]) or g.within(polygons[n]):continue
                    if n not in assigned:assigned[n]=1-assigned[j]
                    queue.append(n)
        for j,v in assigned.items():result[ids[j]]=v
    return result
