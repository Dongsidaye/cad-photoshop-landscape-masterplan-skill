"""Fail closed on stale geometry, target shrink, mask swaps or lost artwork."""
import numpy as np
import cv2
from .common import read,load,hash_file,image_codes,identity,CODES,MATERIALS,digest
from .geometry import target
from .paint import layer,shadow,paving,read_layout

def check_files(folder,index):
    for name,h in index.items():
        p=folder/name
        if not p.is_file() or p.resolve().parent!=folder.resolve() or hash_file(p)!=h:
            raise ValueError(f"文件缺失或已被外部修改，请保留副本并重新导入 · {name}")

def dimensions(meta):
    return (meta["height"],meta["width"])

def matches(m,expected,name):
    if m.shape!=expected.shape or m.dtype!=expected.dtype or not np.array_equal(m,expected):
        raise ValueError(f"像素不符 · {name}")

def route_matches(codes,points,materials,clip=None):
    """A single point needs a lookup. A route needs 4-connectivity within the clip."""
    h,w=codes.shape
    x0,y0,x1,y1=clip or (0,0,w,h)
    if not (0<=x0<x1<=w and 0<=y0<y1<=h):raise ValueError("校核范围无效")
    if not points or any(not (0<=x<w and 0<=y<h) for x,y in points):raise ValueError("校核点无效")
    values=[CODES[k] for k in materials]
    if any(not (x0<=x<x1 and y0<=y<y1) or codes[y,x] not in values for x,y in points):
        return False
    if len(points)==1:return True
    mask=np.isin(codes[y0:y1,x0:x1],values).astype('uint8')
    _,ids=cv2.connectedComponents(mask,connectivity=4)
    return len({int(ids[y-y0,x-x0]) for x,y in points})==1

def verify(root,folder,strict=True):
    project=read(root/'project.json')
    rev=read(folder/'studio.json')
    if strict:
        head=read(folder/'seal.json')
        if hash_file(root/'project.json')!=head["project"]:raise ValueError('来源版本不匹配')
        check_files(folder,head['files'])
        check_files(root,project['assets'])
    layers=read(folder/"layers.json")
    if any(layers[k]!=rev[k]for k in ('projectId','revision','marker','width','height','dpi')):
        raise ValueError('版本或画布不一致')
    if rev['projectId']!=project['projectId'] or rev['marker']!=f"LPS·{rev['projectId']}·{rev['revision']}":
        raise ValueError("项目身份异常")
    if dimensions(project)!=dimensions(rev):raise ValueError("源图画布变化")
    source=read(root/'boundary.json')
    a,rings=target(source)
    matches(load(root/'target.png'),a,'独立地块')
    labels=load(folder/'owners.png')
    if labels.dtype!=np.uint16:raise ValueError("标签精度错误")
    matches(labels!=0,a!=0,'归属与独立地块')
    objs=rev["objects"]
    if len(objs)!=labels.max() or len({o['id']for o in objs})!=len(objs):raise ValueError("对象索引错误")
    count=np.bincount(labels.ravel())
    pending=0;unknown=0;groups={}
    for i,o in enumerate(objs,1):
        x,y,r,b=o['bbox']
        if not (0<=x<r<=a.shape[1] and 0<=y<b<=a.shape[0]):raise ValueError('对象范围越界')
        m=labels[y:b,x:r]==i
        g=identity(m,[x,y,r,b])
        if (o["index"]!=i or o['geometryHash']!=g or o['id']!='o'+g[:16] or o["pixels"]!=count[i]
            or m.sum()!=count[i]):raise ValueError("对象的像素、几何或索引不一致")
        if o["status"]not in ('review','accepted','unknown') or o["material"]not in CODES:
            raise ValueError("异常决定")
        if o['material']=='unknown':
            if o['status']!='unknown':raise ValueError("未决不可冒充已核定")
            unknown+=o["pixels"]
        if o['status']!='accepted':
            pending+=o["pixels"]
            groups[o["reason"]]=groups.get(o["reason"],0)+1
    codes=image_codes(labels,objs)
    matches(load(folder/'materials.png'),codes,'每个对象的决定')
    specs=layers['layers'];names=[s['id']for s in specs]
    layout=read_layout(root)
    if layout['fireWidth']<=layout['normalWidth']:raise ValueError('消防线宽不足')
    expected=[layer(k,*v,'material') for k,v in MATERIALS.items()if k not in ('wall','building')]
    for spec,m in paving(a,layout,codes==CODES["hard"]):
        expected.append(spec)
        matches(load(folder/spec['file']),m,spec['id'])
    expected.extend([layer('wall',*MATERIALS['wall'],'material'),
        layer('building_shadow','建筑投影','#000000','shadow',26),layer('building',*MATERIALS['building'],'material')])
    expected.extend(layout['lines'])
    if specs!=expected or ('fire' in names and names[-1]!='fire'):raise ValueError('图层、样式或顺序不符')
    for s in specs:
        if s['kind']=='appearance':continue  # compared to regenerated paving above
        k=s['id']; m=load(folder/s['file'])
        if s['kind']=='material':
            matches(m,(codes==CODES[k]).astype('uint8')*255,k)
        elif k=='building_shadow':
            matches(m,shadow((codes==CODES['building']).astype('uint8')*255,layers['shadowSteps']),k)
        elif s['kind']=='overlay':
            ref=load(root/s['file'])
            if k in ('layout','joints'):ref[~np.isin(codes,[CODES['hard'],CODES['terrace'],CODES['water']])]=0
            if k=='terrain':ref[~np.isin(codes,[CODES['lawn'],CODES['shrub']])]=0
            matches(m,ref,k)
    # A supplied route must be continuous inside the requested union.
    change=read(folder/'decisions.json')
    approved=change.get('record') if change.get('action')=='source-review' else None
    tests=list(project.get('checks',[]))
    if approved:
        for extra in approved['checks']:
            if extra not in tests:tests.append(extra)
    failures=[r['name'] for r in tests if not route_matches(codes,r['points'],r['materials'],r.get('clip'))]
    total=int(np.count_nonzero(a))
    blockers=[] if approved else list(project["sourceWarnings"])+['尚未登记整图与局部目检']
    if pending:blockers.append("有未确认的对象")
    if project.get("unmatched"):blockers.append("存在未定位的功能标注")
    if failures:blockers.append('关键点或通路校核未通过')
    if not tests:blockers.append("尚未录入独立的关键点或通路校核")
    return dict(geometry=True,coverage=True,order=True,targetPixels=total,unassignedPixels=0,
                duplicatePixels=0,overflowPixels=0,unknownPixels=unknown,pendingPixels=pending,
                pendingObjects=sum(groups.values()),reviewGroups=groups,objectCount=len(objs),
                directCoverage=round((total-pending)/total,5),materialPixels={k:int(np.count_nonzero(codes==v))for k,v in CODES.items()},
                failedChecks=failures,checks=len(tests),releaseReady=not blockers,blockers=blockers,
                geometryDigest=digest(labels.tobytes()),baseDigest=digest(codes.tobytes()),layers=len(names))
