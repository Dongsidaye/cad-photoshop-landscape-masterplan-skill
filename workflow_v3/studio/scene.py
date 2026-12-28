"""Geometry -> independent surface ownership -> functional evidence."""
from collections import defaultdict,Counter
import numpy as np
import cv2
import shapely as sg
from .functions import sport_faces,pools,yards
from .source import separate,STRUCTURE
from .common import draw,MATERIALS,pts
from .geometry import polygons,polygon_patch,opening_faces,trim,neighbors,target

def solve(data):
    site,rings=target(data)
    roles=data["roles"]
    h,w=site.shape
    k=w/3600
    scale=max(.3,k)
    log={"rings":rings,"paths":{},"missing":[],"targetPixels":int(np.count_nonzero(site)),
         "roleCounts":{r:len(v)for r,v in roles.items()}}
    labels=np.zeros_like(site,dtype=np.int32)
    objects=[]
    def new(mat,reason,status='accepted',name=None,**extra):
        i=len(objects)+1
        objects.append(dict(index=i,material=mat,reason=reason,status=status,
                            name=name or MATERIALS[mat][0],**extra))
        return i
    def add_polygon(p,mat,reason,status='accepted',name=None,**extra):
        s,m=polygon_patch(p,w,h)
        if s is None:return
        m &= site[s]>0
        if not m.any():return
        labels[s][m]=new(mat,reason,status,name,**extra)
    # True paired outlines retain an interior courtyard (no unconditional fill-holes).
    for role in ('building','wall','water','lawn','shrub'):
        es=roles.get(role,[])
        plog=log["paths"][role]={}
        faces=polygons(es,max(.001,.025*k),plog)
        contours=set()
        for p in faces:
            if p.area<max(2,3*k*k):continue
            key=sg.normalize(sg.LineString(p.exterior.coords)).wkb
            if key in contours:continue
            for hole in p.interiors:contours.add(sg.normalize(sg.LineString(hole.coords)).wkb)
            band=2*p.area/p.length
            if role=="wall" and band>max(8,12*k):continue
            if role=="building" and (band<max(2,5*k) or p.area<230*k*k):continue
            if role in ('water','shrub','lawn') and p.area>log['targetPixels']*.65:continue
            stat='accepted'
            mat=role
            reason={'building':'建筑轮廓组网闭合，保留内部孔洞','water':'水池边界或水域实体闭合',
                    'wall':'墙体线组网形成窄实体，内外分别保留','lawn':'草坪或绿化边界闭合','shrub':'绿篱或花境边界闭合'}[role]
            if role=='building' and p.area<1250*k*k:stat='review'
            if role=='water' and band<2*k:stat='review'
            if role=='building':
                x,y,r,b=p.bounds
                garage=next((e for e in roles['text'] if e['text']=='地库出入口' and
                    x<=e['points'][0][0]<=r and 0<e['points'][0][1]-b<max(15,175*k)),None)
                if garage and b-y>1.3*(r-x) and p.area/p.envelope.area>.85:
                    mat,stat,reason='ramp','review','狭长轮廓正对地库出入口，疑似坡道'
            add_polygon(p,mat,reason,stat,role=role,band=round(band,3))
    for p,ids in sport_faces(roles,scale):
        add_polygon(p,'court','塑胶场内有闭合比赛框及多条纵横发球线，外围缓冲区独立保留','review','羽毛球场',edgeIds=ids,role='sport')
    for p,ids,ends in pools(roles,scale):
        add_polygon(p,'water','同组水景构筑物双侧池壁，开口沿端部延伸，待核池缘','review','景观池',edgeIds=ids,virtualEnds=ends,role='rim')
    # Critical child faces are carved out before determining parent material.
    children=[]
    for e,p,edges in opening_faces(data):
        t=e["text"]
        if p is None or not edges:
            log["missing"].append(dict(text=t,xy=e["points"][0],source=e["id"]))
            continue
        children.append((p,e,edges))
    for p,e,edges in sorted(children,key=lambda c:-c[0].area):
        t=e["text"]
        mat={"采光井":"well","采光天窗":"skylight"}.get(t,"terrace")
        add_polygon(p,mat,f"{t}标注与局部原线闭合面匹配，保留 {len(edges)} 条边线索",
                    'accepted' if mat=="skylight" and len(edges)==4 else 'review',t,
                    textId=e["id"],edgeIds=edges,role='opening',xy=e["points"][0])
    log["proposedClosures"]=[]
    for e,s,m,gap in yards(roles,labels,site,scale,log["proposedClosures"]):
        labels[s][m]=new("lawn","庭院文字和相邻墙体支持局部范围，入口临时封线仅供复核",
            "review","私家庭院",textId=e["id"],role="yard",gap=gap)
    # Raster fallback. A 4-connected fill visits full-resolution free space.
    # No closing, erosion, line width inflation or arbitrary bridge at doorways.
    lines={}
    blockers=np.zeros_like(site)
    for role in (*STRUCTURE[1:],"sport","track"):
        m=np.zeros_like(site)
        draw(m,roles.get(role,[]))
        if role in STRUCTURE:cv2.bitwise_or(blockers,m,blockers)
        lines[role]=m
    free=(site!=0)&(blockers==0)&(labels==0)
    n,regions,stats,centroids=cv2.connectedComponentsWithStats(free.astype('uint8'),connectivity=4)
    tagged=defaultdict(list)
    for e in roles["text"]:
        x,y=map(round,e["points"][0])
        if 0<=x<w and 0<=y<h and regions[y,x]:
            tagged[int(regions[y,x])].append(e)
    lookup=np.zeros(n,np.int32)
    minarea=max(5,round(13*k*k))
    small_count=0
    for j in range(1,n):
        x,y,bw,bh,area=map(int,stats[j])
        if area<minarea and j not in tagged:
            small_count+=1;continue
        sy=slice(max(y-1,0),y+bh+1);sx=slice(max(x-1,0),x+bw+1)
        pixels=(regions[sy,sx]==j).astype(np.uint8)
        edge=cv2.dilate(pixels,np.ones((3,3),np.uint8))-pixels
        perimeter=max(1,int(edge.sum()))
        def hits(name):
            return int(cv2.countNonZero(cv2.bitwise_and(lines[name][sy,sx],edge)))
        counts={r:hits(r) for r in STRUCTURE[1:]}
        sport,track=(int(cv2.countNonZero(cv2.bitwise_and(lines[r][sy,sx],pixels))) for r in ('sport','track'))
        tags=sorted(set(t['text'] for t in tagged[j]))
        court=any(t in tags for t in ('庭院','主庭院'))
        car=any(t in tags for t in ('地库出入口',))
        narrow=area/perimeter
        box=area/(bw*bh)
        extent=area/log['targetPixels']
        lawn=counts['lawn'];water=counts['water'];joint=counts['joint']
        path=counts['kerb']+joint
        status="review"
        if '大堂吧' in tags and counts['building']>.45*perimeter and len(tagged[j])>=2:
            mat,why='building','首层室内标注与大部分建筑轮廓一致，入口有缺口'
        elif any(t in tags for t in ('羽毛球场','羽毛球','DOUBLE')) and extent<.24:
            mat,why='court','羽毛球功能标注位于本场地内部'
            status='accepted'
        elif car and extent<.022:mat,why='ramp','地库入口标注附近的独立坡道'
        elif counts["wall"]>0 and counts["building"]>0 and (extent>.08 or (court and (bw>540*k or bh>470*k))):
            mat,why='hard','庭院扣除后的连续地面，入口处与庭院可能相连'
        elif court and (len(tagged[j])<=3 or extent<.009) and extent<.04:
            mat,why='lawn','庭院标注定位，扣除天窗与外廊后暂按草坪，硬质比例待核'
        elif any(t in tags for t in ('水池','泳池','水景')) and extent<.05:
            mat,why='water','水景文字落在独立围合面'
        elif water>max(12*k,.24*perimeter) and narrow>3*scale and extent<.045:
            mat,why='water','水池边界形成容器，需排除岸边踏步'
        elif (sport>max(15*k,.025*area) or '塑胶场地' in tags) and extent<.04:
            mat,why='rubber','场内有塑胶图案，保留整块活动场地'
        elif (track>max(8*k,.045*area) and extent>=.025) or (extent>.022 and box<.2 and joint<.1*perimeter and narrow>7*k):
            mat,why='lawn','外围路缘与用地边缘之间的连续空地，零星标线不足以证明整片为跑道'
        elif (track>max(8*k,.024*area) or '跑道' in tags) and extent<.12:
            mat,why='track','跑道标线连续分布于此围合面'
        elif len(roles.get("lawn",[]))>10 and counts["building"]>.55*perimeter and bw>150*k and bh>88*k and narrow>25*k and extent<.035:
            mat,why='building','建筑轮廓占主导，首层开口处请确认架空空间'
        elif counts["wall"]>perimeter*.42 and narrow<=max(2.5,k*3.5):
            mat,why='wall','双侧墙体线形成窄带，局部端点待核'
        elif counts['shrub']>perimeter*.24:
            mat,why='shrub','绿篱边缘形成局部种植空间'
        elif lawn>perimeter*.23 and narrow>2.5*scale:
            mat='lawn' if narrow>7*scale else 'shrub'
            why='绿地边缘与形状支持种植，草灌比例待核'
        elif (counts["wall"]>perimeter*.18 and counts["building"]>perimeter*.08
              and extent<.009 and narrow>4*scale and box>.32 and path<perimeter*.4):
            mat,why='lawn','围墙与住宅相邻的小庭院，地面构成待核'
        elif extent>.10 and counts['wall']>0 and counts['building']>0 and len(tagged[j])<8:
            mat,why='hard','庭院与建筑剥离后的连续通行面，部分宅间开口仍待拆分'
        elif extent>.10 or len(tagged[j])>=5 or (court and extent>=.04):
            mat,why='unknown','多处开口相连或功能冲突，请沿原线局部拆分'
            status='unknown'
        elif len(roles.get('lawn',[]))>8 and path>.48*perimeter and not (lawn or water) and narrow>8*scale and box<.66 and joint<.12*perimeter:
            mat,why='lawn','曲折围合岛状空间，缺种植图例，请核实用途'
        elif path+counts['building']+counts['wall']>perimeter*.22 or area<85*k*k:
            mat,why='hard','路缘、建筑出入口或铺装分隔围合的通行面'
            if joint>.38*perimeter and not (lawn or water or sport or track or court):status='accepted'
        else:
            mat,why='unknown','缺少可靠功能证据'
            status='unknown'
        name='私家庭院' if court and mat=='lawn' else None
        features=[round(v/perimeter,4)for v in counts.values()]+[round(sport/area,5),round(track/area,5),
             round(np.log1p(area/(scale*scale)),3),round(box,4),round(narrow/scale,3),int(court),int(car)]
        lookup[j]=new(mat,why,status,name,role="ground",tags=tags,features=features,edgePixels=counts,
                     textIds=[e["id"]for e in tagged[j]],sportPixels=sport,trackPixels=track)
    labels[free]=lookup[regions[free]]
    # Assign only raster stroke pixels and very small slivers by proximity.
    # A disconnected plot with no valid seeds is kept explicitly unresolved.
    missing=(site!=0)&(labels==0)
    if missing.any():
        need=(labels==0).astype(np.uint8)
        distance,nearest=cv2.distanceTransformWithLabels(need,cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
        owners=np.zeros(int(nearest.max())+1,np.int32)
        owners[nearest[labels>0]]=labels[labels>0]
        ok=missing&(distance<=max(2.8,4*k))
        labels[ok]=owners[nearest[ok]]
        orphan=(site!=0)&(labels==0)
        if orphan.any():labels[orphan]=new("unknown","线网密集或独立地块缺乏有效种子","unknown",role="gap")
    log["freeComponents"]=n-1
    log["smallSlivers"]=small_count
    log["strokePixels"]=int(missing.sum())
    labels,objects=trim(labels,objects)
    neighbors(labels,objects)
    for o in objects:
        if o.get('role')=='opening':
            near=sorted(o['neighbors'].items(),key=lambda x:-x[1])
            if near:o['parent']=near[0][0]
    return labels,objects,log
