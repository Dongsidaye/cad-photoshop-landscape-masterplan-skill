"""Immutable project sources and atomic, append-only revisions."""
import json,tempfile,shutil,os,uuid
from pathlib import Path
from contextlib import contextmanager
from collections import Counter
import cv2
import numpy as np
from .common import read,write,save,load,digest,hash_file,CODES,MATERIALS
from .source import separate,context_map,role
from .geometry import target,trim,neighbors
from .scene import solve
from .paint import cards,render,cache_art
from .audit import verify,check_files

def version(root,n=None):
    root=Path(root)
    if n is None:
        candidates=[int(d.name[1:]) for d in root.glob("v[0-9]*")if d.name[1:].isdigit()and(d/'seal.json').is_file()]
        if not candidates:raise ValueError("项目目录中没有完整版本")
        n=max(candidates)
    return root/f'v{int(n):04d}'

def fingerprint(folder):
    return {p.name:hash_file(p) for p in sorted(folder.iterdir())if p.is_file()}

@contextmanager
def publish(path):
    path=Path(path).absolute()
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():raise FileExistsError(f"已有项目或版本，请选择新位置 · {path}")
    job=Path(tempfile.mkdtemp(prefix=".draft-",dir=path.parent))
    try:
        yield job
        if path.exists():raise FileExistsError("项目版本已更新，请刷新后重试")
        job.rename(path)
    finally:
        if job.exists():shutil.rmtree(job)

def make_revision(root,labels,objects,n,steps,changes):
    p=read(root/'project.json')
    dest=version(root,n)
    head={k:p[k]for k in ("width","height","dpi","projectId")}
    head.update(revision=n,marker=f"LPS·{p['projectId']}·{n}")
    with publish(dest) as folder:
        write(folder/'decisions.json',changes)
        write(folder/'studio.json',dict(head,schema=1,psdName=f"{p['projectId']}-v{n:04d}.psd",
              materials=cards(),objects=objects,title=p['title'],name=p["title"]))
        render(root,folder,labels,objects,head,steps)
        result=verify(root,folder,False)
        write(folder/'audit.json',result)
        write(folder/'seal.json',dict(project=hash_file(root/'project.json'),files=fingerprint(folder)))
    return dest

def registration(d):
    tr=d.get("transform") or {}
    if not all(k in tr for k in ("origin_wcs","right_wcs","down_wcs","pixels_per_unit")):return None
    f=np.asarray([tr['right_wcs'][:2],tr['down_wcs'][:2]],float)*float(tr['pixels_per_unit'])
    origin=np.asarray(tr['origin_wcs'][:2],float)
    inv=np.linalg.inv(f)
    w,h=d['width'],d['height']
    cross=np.array([[0,0],[w,0],[0,h],[w,h],[w*.315,h*.45],[w*.61,h*.72],[w*.5,h*.5]])
    error=abs(((cross@inv.T+origin)-origin)@f.T-cross).max()
    if not np.isfinite(error) or error>.001:raise ValueError("CAD 坐标往返错误")
    return dict(forward=f.tolist(),inverse=inv.tolist(),origin=origin.tolist(),maxRoundtripPx=float(error),
                originConvention='pixel center at integer sample; x right, y down',samples=cross.tolist())

def build(drawing,out,title=None,settings=None):
    settings=settings or {}
    d=read(drawing)
    src=d["source"]
    if not isinstance(src.get("sha256"),str) or len(src["sha256"])!=64:raise ValueError("缺少源图指纹")
    w,h=d['width'],d['height']
    a,art=separate(d,settings.get("layers"))
    site,rings=target(a)
    transform=registration(d)
    with publish(out) as root:
        write(root/'boundary.json',dict(width=w,height=h,roles={"site":a['roles']['site']}))
        save(root/'target.png',site)
        save(root/'context.png',context_map(a))
        write(root/'roles.json',[dict(l,role=role(l['name'],settings.get("layers"))if l.get("enabled")else None) for l in d["layers"]])
        write(root/'settings.json',settings)
        labels,objects,log=solve(a)
        # Keep CAD evidence and visible context separate from late artwork.
        log['annotations']=a["roles"]["text"]
        write(root/'geometry.json',log)
        write(root/'anchors.json',{k:[dict(id=e['id'],layer=e["layer"],points=e["points"],closed=e.get("closed",False))for e in v]
             for k,v in a['roles'].items()if k not in ('local','text')})
        cache_art(root,site,a,art)
        if settings.get("pavingLocks"):
            art_file=root/"appearance.json"
            write(art_file,dict(read(art_file),locked=settings["pavingLocks"]))
        warnings=[]
        if not transform or d['transform'].get('frame_method')!='drawing_frame':warnings.append("缺少已核实图框注册")
        if 'audit_copy' in src.get('conversion',''):warnings.append("源图副本经过 AUDIT 修复，请对照修复日志")
        if 'provided' in src.get('conversion',''):warnings.append("外部 DXF 未经自动来源校验")
        omitted=d.get('diagnostics',{}).get('omitted',{})
        for k,v in omitted.items():
            if v and k not in ('POINT','degenerate_line'):
                warnings.append(f'CAD 未展开 {k} × {v}')
        sourceid=src['sha256'][:10]+'-'+uuid.uuid4().hex[:6]
        p=dict(schema=1,title=title or Path(src['name']).stem,source=src,drawingDigest=hash_file(drawing),
               projectId=sourceid,width=w,height=h,dpi=d['dpi'],transform=d.get("transform"),
               registration=transform,sourceWarnings=warnings,diagnostics=d.get("diagnostics",{}),
               unmatched=log['missing'],checks=settings.get('checks',[]),assets=fingerprint(root))
        write(root/'project.json',p)
        make_revision(root,labels,objects,1,settings.get('shadowSteps',32),
                      dict(action='build',source=src['sha256'],solver='native-linework-1'))
    return version(out)

def current(root,payload):
    folder=version(root)
    rev=read(folder/'studio.json')
    if any(payload.get(k)!=rev[k] for k in ('schema','projectId','revision')):
        raise ValueError("项目或版本已变化，请重新打开后再提交")
    verify(root,folder)
    return folder,rev,load(folder/'owners.png')

def revise(root,payload,proposal=False,study=False):
    root=Path(root)
    folder,rev,labels=current(root,payload)
    lookup={o['id']:o for o in rev['objects']}
    changes=payload['decisions']
    if not isinstance(changes,list) or not 0<len(changes)<=len(lookup):raise ValueError('无有效改判')
    if not (proposal or study):
        fields={'id','geometryHash','material','reason','polygon','wand'}
        if set(payload)!={'schema','projectId','revision','decisions'} or any(
            not isinstance(d,dict) or not set(d)<=fields or ('polygon'in d and 'wand'in d) for d in changes
        ):
            raise ValueError("仅接受人工改判单，模型建议请通过 proposal 及原始判读包导入")
    used=set()
    for decision in changes:
        k=decision.get("id")
        if k not in lookup or k in used:raise ValueError("未知或重复的对象")
        used.add(k);o=lookup[k]
        if decision.get("geometryHash")!=o["geometryHash"]:raise ValueError("对象几何已变化")
        new=decision.get("material");why=decision.get("reason")
        if new not in CODES or not isinstance(why,str) or not 1<=len(why.strip())<=500:raise ValueError('缺少合法的材质或改判说明')
        status='unknown' if new=='unknown' else ('review' if proposal or study else 'accepted')
        if proposal and o['status']=='accepted':raise ValueError("模型不得覆盖已判读对象")
        if "polygon" in decision or "wand" in decision:
            if proposal:raise ValueError("模型不得直接绘制边界")
            selected=selection(root,labels,o,decision)
            if not 0<selected.sum()<o['pixels']:raise ValueError("拆分线应穿过所选对象")
            if len(lookup)>=65534:raise ValueError('对象数超限')
            i=len(lookup)+1
            labels[selected]=i
            lookup[f"new{i}"]=dict(index=i,role='split',parentId=k,material=new,name=MATERIALS[new][0],
                            reason=why,status=status,edited=not study)
            o["status"]='unknown' if o["material"]=="unknown" else 'review'
            o['reason']='拆分后保留的原区域，需确认余下部分'
        else:
            if new!=o['material']:o['name']=MATERIALS[new][0]
            o.update(material=new,reason=why,status=status,edited=not proposal and not study)
            if proposal:o['proposal']=decision
    labels,objs=trim(labels,lookup.values());neighbors(labels,objs)
    surviving={o["id"]for o in objs}
    for obj in objs:
        if obj.get("parent") and obj['parent'] not in surviving:
            obj['parent']=max(obj['neighbors'],key=obj['neighbors'].get,default=None)
    return make_revision(root,labels,objs,rev["revision"]+1,read(folder/'layers.json')['shadowSteps'],
                          dict(action="local-study" if study else ("proposal"if proposal else "review"),request=payload))

def selection(root,labels,o,decision):
    if "wand" in decision:
        from .selection import wand
        params=decision["wand"]
        x,y,r,b=o['bbox']
        def local(pt):return [pt[0]-x,pt[1]-y]
        gray=cv2.cvtColor(load(root/"context.png")[y:b,x:r],cv2.COLOR_BGR2GRAY)
        mask=wand(gray,labels[y:b,x:r]==o['index'],[local(p)for p in params["seeds"]],
                  [local(p)for p in params.get("negative",[])],params.get("tolerance",12),
                  [[local(p)for p in line] for line in params.get("barriers",[])])
        selected=np.zeros(labels.shape,bool)
        selected[y:b,x:r]=mask
        return selected
    pts=np.array(decision["polygon"],dtype=np.float64)
    if (pts.ndim!=2 or pts.shape[1]!=2 or not 3<=len(pts)<=4096 or not np.isfinite(pts).all()
        or np.any(pts<0) or np.any(pts>=[labels.shape[1],labels.shape[0]])):raise ValueError("拆分范围不合法")
    import shapely as sg
    if not sg.Polygon(pts).is_valid:raise ValueError('请检查自交或退化边界')
    m=np.zeros_like(labels,np.uint8)
    cv2.fillPoly(m,[np.rint(pts).astype('int32')],1)
    return (labels==o["index"])&(m>0)
def restore(root,n):
    root=Path(root)
    current_folder=version(root)
    old=version(root,n)
    verify(root,old)
    src=read(old/'studio.json')
    latest=read(current_folder/'studio.json')['revision']
    if n>=latest:raise ValueError("只能从已核验的早期版本恢复")
    return make_revision(root,load(old/'owners.png'),src['objects'],latest+1,
                         read(old/'layers.json')['shadowSteps'],dict(action='restore',fromRevision=n))

def signoff(root,review):
    """Record a reviewed source and route test contract for exactly this drawing."""
    root=Path(root)
    f=version(root)
    verify(root,f)
    s=read(f/'studio.json')
    p=read(root/'project.json')
    if any(s[k]!=review.get(k) for k in ('projectId','revision')) or review.get("drawingDigest")!=p["drawingDigest"]:
        raise ValueError("底图验收与版本不匹配")
    if (not review.get("reviewer","").strip() or not review.get("visualReview","").strip() or
        set(review.get("acknowledgedWarnings",[]))!=set(p["sourceWarnings"]) or not review.get("checks")):
        raise ValueError("需逐项登记来源例外、复核人、整图及局部核查意见和独立校核点")
    if not any(len({tuple(pt) for pt in rule.get('points',[])})>=2 for rule in review['checks']):raise ValueError("至少提供一段关键通路")
    for r in review["checks"]:
        if not r.get("name")or not r.get("materials") or not set(r["materials"])<=set(CODES)-{'unknown'}:
            raise ValueError("无效校核条件")
    return make_revision(root,load(f/'owners.png'),s['objects'],s["revision"]+1,read(f/'layers.json')['shadowSteps'],
        dict(action='source-review',record=review))
