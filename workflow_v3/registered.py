"""Create an inspectable set of CAD faces, material proposals and optional layered PSD.

Inputs are a DWG/DXF, an extraction, or registered monochrome roles. A review
belongs to one geometry and one legend. Appearance and project style assets
are deliberately evaluated after classification.
"""
import argparse
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from studio import ground
from studio.common import CODES, MATERIALS, draw, hash_file, image_codes, read, save, write
from studio.descriptors import CONTEXT, DETAILS, describe
from studio.geometry import target
from studio.project import publish, registration
from studio.source import separate
from studio.surfaces import (BOUNDARIES, MAX_STROKE_HOPS, display_domain, fingerprint, partition,
                             restore_strokes)

DEFAULT_LEGEND = {0: '纸白', **{v: MATERIALS[k][0] for k,v in CODES.items() if k != 'unknown'}}
ROLES = BOUNDARIES | set(CONTEXT) | set(DETAILS)
GUARDS = ('building', 'site', 'opening', 'wall')
OPTIONS = {'schema','title','drawing','frame','mapping','width','dpi','unit','bands','cuts',
           'siteMask','extension','protected','threshold','radius','hops','details','closeArea',
           'legend','inks','layout','styleAssets','veilRole','checks','evidence','reviewCues','requiredCodes'}


def require(test, message):
    if not test:
        raise ValueError(message)


def distinct(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "JSON 键重复")
    return data


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'), object_pairs_hook=distinct)


def local(root, name):
    require(isinstance(name, str) and name.strip() and not Path(name).anchor, '请使用相对路径')
    path = (root/name).resolve(strict=True)
    require(path.is_relative_to(root.resolve()) and path.is_file(), '输入文件须在配置目录内')
    return path


def grid(shape):
    require(len(shape) == 2 and all(type(d) is int and 0 < d <= 30000 for d in shape)
            and math.prod(shape) <= 300000000, "图幅必须是有效的单通道注册网格")
    return shape


def detached_grid(path, dtype, shape=None):
    """Validate the mapped header before copying, even for inputs that will be rejected."""
    mapped = np.load(path, mmap_mode='r', allow_pickle=False)
    try:
        if not isinstance(mapped, np.ndarray):
            mapped.close()
            raise ValueError('仅允许单个 NPY 数组')
        grid(mapped.shape)
        require(mapped.dtype == dtype and (shape is None or mapped.shape == shape),
                '分面类型无效' if dtype == np.int32 else '图层尺寸或位深不符')
        return np.array(mapped, copy=True, order='C')
    finally:
        # A retained traceback must not keep a file-backed view alive on Windows.
        del mapped


def raster(root, name, shape=None, *, binary=False):
    path = local(root, name)
    before = hash_file(path)
    if path.suffix.lower() == '.npy':
        a = detached_grid(path, np.uint8, shape)
    else:
        require(path.suffix.lower() == '.png', '图层需为灰度 PNG 或 NPY')
        # Read IHDR before allocating an image or inflating a compressed stream.
        with path.open('rb') as f:
            head = f.read(26)
        require(head[:8] == b'\x89PNG\r\n\x1a\n' and head[12:16] == b'IHDR'
                and head[24:26] == b'\x08\x00', "图层必须为 8 位灰度 PNG")
        dims = grid((int.from_bytes(head[20:24],'big'), int.from_bytes(head[16:20],'big')))
        require(shape is None or shape == dims, '像素尺寸不同，禁止静默缩放')
        from studio.common import load
        a = load(path)
        require(a.dtype == np.uint8 and a.shape == dims, '图层尺寸或位深不符')
    require(hash_file(path)==before,'载入期间图层发生变化')
    if binary:
        require(all(not ((r!=0)&(r!=255)).any() for r in np.array_split(a, max(1,len(a)//256))),
                '范围蒙版必须仅含 0 和 255')
        return a != 0
    return a


def vector(root, spec):
    source = local(root, spec['drawing'])
    digest = hash_file(source)
    if source.suffix.lower() == '.json':
        d = load_json(source)
        require('width' not in spec or spec['width'] == d['width'], '提取记录图宽不符')
    else:
        from cad.extract import extract
        width = spec.get('width',3600)
        require(type(width) is int and 0 < width <= 30000, '图宽无效')
        with TemporaryDirectory() as temp:
            dump = Path(temp)/'drawing.json'
            extract(source,dump,width,spec.get('frame','0000-tukuang'))
            d = read(dump)
    require(hash_file(source) == digest, '读取期间图纸变化')
    area, artwork = separate(d, spec.get('mapping'))
    site, _ = target(area)
    bands = {}
    for key, entities in area['roles'].items():
        if not entities or key in ('text','local'):
            continue
        if key=='track':
            key='run'
        if key not in ROLES:
            continue
        a = np.zeros_like(site)
        draw(a,entities)
        for e in entities:
            for ring in e.get('holes',[]):
                draw(a,[dict(points=ring,closed=True)])
        bands[key] = a
    inks = {}
    for key in ('floor','fire','layout','detail'):
        if artwork.get(key):
            a=np.zeros_like(site)
            draw(a,artwork[key],aa=True)
            inks[key]=a
    meta = dict(drawing=digest,registration=registration(d),diagnostics=d.get('diagnostics',{}),
                modelUnits=d.get('modelUnits'),
                transform=d.get('transform'),mapping=spec.get('mapping',{}))
    # These channels point the designer to unusual interiors. They never
    # become a cut, a colour label or a feature merely by being a review cue.
    cues={}
    layout=[e for e in artwork.get('layout',[]) if any(k in e['layer'] for k in ('水景','水池','泳池'))]
    if layout:
        cues['水景排版']=np.zeros_like(site)
        draw(cues['水景排版'],layout)
    if 'floor' in inks:
        cues['建筑首层']=inks['floor']
    for k,name in [('sport','运动标线'),('run','跑道标线')]:
        if k in bands:
            cues[name]=bands[k]
    return area,site!=0,bands,inks,meta,d['dpi'],cues


def required_codes(spec, legend):
    # A custom legend declares the project's intended vocabulary. The built-in
    # catalogue also contains optional layers that may not occur in any one drawing.
    needed=spec.get('requiredCodes',sorted(set(legend)-{0}) if 'legend' in spec else [])
    require(isinstance(needed,list) and all(type(k) is int and k in legend for k in needed)
            and len(needed)==len(set(needed)),'必采类别需为图例内不重复的编号')
    return sorted(needed)


def application(root, spec, *, scope_path=None):
    require(isinstance(spec,dict) and type(spec.get('schema')) is int and spec['schema']==1
            and not set(spec)-OPTIONS, '请核对 schema=1 和配置字段')
    require(('drawing' in spec) != ('siteMask' in spec), '只允许一个地块来源，图框不能代替地块')
    if 'drawing' in spec:
        area,site,bands,inks,meta,default_dpi,cues = vector(root,spec)
    else:
        require(not set(spec)&{'width','frame','mapping'},'已配准图层不能覆盖图框')
        area,site,bands,inks,meta,default_dpi,cues = None,raster(root,spec['siteMask'],binary=True),{},{},{},None,{}
    shape = site.shape
    require(isinstance(spec.get('bands',{}),dict) and isinstance(spec.get('inks',{}),dict),
            '证据和展示图层需按名称映射')
    for key,name in spec.get('bands',{}).items():
        require(key in ROLES and key not in bands, '无效或重复的证据角色 '+key)
        bands[key] = raster(root,name,shape)
    for key,name in spec.get('inks',{}).items():
        require(key and '/' not in key and key not in inks, '无效或重复的展示图层')
        inks[key] = raster(root,name,shape)
    supplied=spec.get('reviewCues',{})
    require(isinstance(supplied,dict),'复核提示需按名称映射')
    for key,name in supplied.items():
        require(key.strip() and len(key)<=100 and key not in cues, '复核提示名称无效或重复')
        cues[key]=raster(root,name,shape)
    cuts = spec.get('cuts',sorted(BOUNDARIES & bands.keys()))
    require(isinstance(cuts,list) and cuts and all(isinstance(k,str) for k in cuts) and len(cuts)==len(set(cuts)) and
            set(cuts)<=BOUNDARIES & bands.keys(),'仅明确指定的结构线可参与分面')
    evidence = spec.get('evidence',sorted(bands.keys() & (set(CONTEXT)|set(DETAILS if spec.get('details',True) else ()))))
    require(isinstance(evidence,list) and all(isinstance(k,str) for k in evidence) and len(evidence)==len(set(evidence)) and
            set(evidence)<=bands.keys() & (set(CONTEXT)|set(DETAILS)),'未知特征图层')
    dpi=spec.get('dpi',default_dpi)
    require(type(dpi) in (int,float) and 1<=dpi<=9600,'请明确图纸分辨率')
    unit=spec.get('unit',dpi/600)
    require(type(unit) in (int,float) and 0<unit<=64,'特征尺度无效')
    if 'hops' in spec:
        require(type(spec['hops']) is int and 0<=spec['hops']<=MAX_STROKE_HOPS,
                f'线下传播步数需为 0 至 {MAX_STROKE_HOPS} 的整数')
    details=spec.get('details',True)
    require(type(details) is bool,'details 必须为布尔值')
    require(details or not set(evidence).intersection(DETAILS),
            '使用细分证据时请开启 details，或显式限定 evidence')
    legend=DEFAULT_LEGEND.copy()
    if 'legend' in spec:
        require(isinstance(spec['legend'],dict),'材质字典应以数字为键')
        require(all(k.isascii() and k.isdecimal() and str(int(k))==k and 0<=int(k)<255
                    and isinstance(v,str) and v.strip() and len(v)<=160
                    for k,v in spec['legend'].items()),'材质编号 0–254，请使用明确名称')
        legend={int(k):v for k,v in spec['legend'].items()}
    require(0 in legend and len(legend)>1 and len(set(legend.values()))==len(legend),'需要纸白与可区分的材质')
    settings=dict(schema=1,dpi=dpi,unit=unit,details=details,legend=legend,cuts=sorted(cuts),
                  evidence=sorted(evidence),threshold=spec.get('threshold',1),radius=spec.get('radius',0),cad=meta)
    extension=spec.get('extension')
    protect=raster(root,spec['protected'],shape,binary=True) if 'protected' in spec else None
    if isinstance(extension,dict):
        require('selection' in extension,'接驳范围需先用 --exterior 复核并下载选择文件')
        ext,settings['exterior']=resolve_exterior(root,extension,site,protect,bands,area,settings,record=scope_path)
    else:
        ext=raster(root,extension,shape,binary=True) if 'extension' in spec else None
    domain=display_domain(site,ext,protect)
    require(domain.any(),'所有可着色像素均被排除')
    inputs={name:fingerprint(a) for name,a in {**bands,'@site':site,'@domain':domain}.items()}
    key=ground.source_from_digests(inputs,settings)
    if scope_path is not None:
        write(scope_path/'source-inputs.json',dict(sorted(inputs.items())))
        if spec.get('closeArea'):
            for name in GUARDS:
                if name in bands:
                    save(scope_path/('protect-'+name+'.png'),bands[name])
    return site,domain,bands,inks,area,key,settings,cues


def cue_anchor(mask, scope, count):
    """Locate one actual ink pixel, even if a cue never intersects a face."""
    if not count:
        return None
    remaining=count//2
    for y in range(0,len(mask),384):
        active=mask[y:y+384]!=0
        if scope is not None:
            active &= scope[y:y+384]
        rows=np.cumsum(np.count_nonzero(active,axis=1),dtype=np.int64)
        if remaining<int(rows[-1]):
            row=int(np.searchsorted(rows,remaining,side='right'))
            offset=remaining-(int(rows[row-1]) if row else 0)
            return [int(np.flatnonzero(active[row])[offset]),y+row]
        remaining-=int(rows[-1])
    raise ValueError('复核提示像素与统计不符')


def cue_priority(owners, area, cues, queue, *, urgent=(), domain=None):
    """Ask about one representative per signal, without assigning its class.

    Rank by interior ink count times density. Alternate rare and widespread signals; skip
    previously answered representatives. Existing split/conflict reviews stay
    first and the remaining order is stable. No answers enter the ranking.
    """
    n=len(area)
    require(owners.ndim==2 and owners.dtype.kind in 'iu' and owners.size
            and owners.min()>=0 and int(owners.max())+1==n and area.ndim==1
            and (area[1:]>0).all(), '复核面索引无效')
    require(queue.ndim==1 and queue.dtype.kind in 'iu' and np.all((queue>0)&(queue<n))
            and len(np.unique(queue))==len(queue),'复核队列不完整或重复')
    require(domain is None or (domain.shape==owners.shape and domain.dtype==np.bool_),'复核提示范围不匹配')
    records=[]
    for name,mask in sorted(cues.items()):
        require(mask.shape==owners.shape and mask.dtype==np.uint8,'复核提示与分面不匹配')
        hits=np.zeros(n,np.int64)
        for y in range(0,len(mask),384):
            r=slice(y,y+384)
            active=mask[r]!=0
            if domain is not None:
                active &= domain[r]
            hits+=np.bincount(owners[r][active].astype(np.intp,copy=False),minlength=n)
        inside=int(hits.sum())
        total=inside if domain is None else int(np.count_nonzero(mask))
        hits[0]=0
        count=int(np.count_nonzero(hits))
        best=0 if not count else int(np.argmax(hits.astype(float)**2/np.maximum(1,area)))
        # A stroke can border different uses. Report it without borrowing
        # either material or promoting a guessed side of the boundary.
        placement='face' if count else 'stroke' if inside else 'outside' if total else 'empty'
        anchor=None if count else cue_anchor(mask,domain if inside else None,inside or total)
        records.append(dict(name=name,touched=count,face=best,pixels=int(hits[best]),digest=fingerprint(mask),
                            inkPixels=total,inScopePixels=inside,facePixels=int(hits.sum()),
                            placement=placement,anchor=anchor))
    # Ordering cannot depend on the language or spelling of the layer name.
    spread=sorted({(r['touched'],-r['pixels']/int(area[r['face']]),r['face'])
                   for r in records if r['face']})
    representatives=[]
    for j in range((len(spread)+1)//2):
        representatives.append(spread[j][-1])
        if j<len(spread)//2:
            representatives.append(spread[-1-j][-1])
    leading=set(map(int,urgent))
    promote=dict.fromkeys(int(i) for i in queue if i in leading)
    promote.update(dict.fromkeys(representatives))
    rank={key:i for i,key in enumerate(promote)}
    order=np.array(sorted(queue,key=lambda i:rank.get(i,len(rank))),dtype=queue.dtype)
    return order,records


def guard_model(values, marked, margin, required, *, trained):
    """Abstain before combining with independent CAD evidence. Never revoke a sample."""
    missing=sorted(set(required)-set(values[marked].tolist()))
    ties=~marked & (margin==0) if trained else np.zeros(len(values),bool)
    ties[0]=False
    safe=values.copy()
    safe[~marked if missing else ties]=ground.PENDING
    return safe,missing,ties


def cad_cut_network(barriers,shape,area):
    """Preserve raw strokes and include the corresponding noded polygon outlines.

    Polygon intersection precision and original endpoint rounding may differ at
    half pixels. Treat both representations as boundary, never as two interiors.
    Only explicitly selected structural roles can contribute either outline.
    """
    from studio.common import pts
    from studio.scene import structural_faces
    line=np.zeros(shape,np.uint8)
    for a in barriers.values():
        cv2.max(line,a,dst=line)
    if area is None:
        return line,line,None
    prepared=structural_faces(area)
    cuts=line.copy()
    for role,faces in prepared[0].items():
        if role in barriers:
            for p in faces:
                cv2.polylines(cuts,[pts(g.coords) for g in (p.exterior,*p.interiors)],True,255)
    return line,cuts,prepared


def geometric_votes(area,owners,n,prepared=None):
    """Only uniform V3 interiors can supply an initial suggestion. No model trains on these votes."""
    from studio.scene import solve
    labels,objects,log=solve(area,prepared=prepared)
    # A missing proposal and an explicit geometric veto are different states.
    # Keep the latter even if every pixel happens to have the same code 255.
    reasons=sorted({o['conflict'] for o in objects if o['material']=='unknown' and o.get('conflict')})
    flags=np.zeros(len(objects)+1,np.uint8)
    require(len(reasons)<=8, '几何冲突类型超限')
    for o in objects:
        if o['material']=='unknown' and o.get('conflict'):
            flags[o['index']]=1<<reasons.index(o['conflict'])
    veto=np.zeros(n,np.uint8)
    codes=image_codes(labels,objects)
    codes[(codes==0)|(codes==CODES['unknown'])]=ground.PENDING
    lo=np.full(n,255,np.uint8)
    hi=np.zeros(n,np.uint8)
    for y in range(0,len(codes),384):
        sl=slice(y,y+384)
        np.minimum.at(lo,owners[sl],codes[sl])
        np.maximum.at(hi,owners[sl],codes[sl])
        if reasons:
            np.bitwise_or.at(veto,owners[sl],flags[labels[sl]])
    mixed=lo!=hi
    mixed[0]=False
    lo[mixed]=ground.PENDING
    lo[0]=ground.PENDING
    veto[0]=0
    return lo,mixed,log.get('missing',[]),{
        key:np.flatnonzero(veto & (1<<i)).tolist() for i,key in enumerate(reasons)}


def reconcile(values, marked, queue, hints, mixed):
    """A model that never saw a class cannot disprove it or veto its CAD evidence."""
    observed=set(np.unique(values[marked]).tolist())
    supported=(hints!=ground.PENDING)
    available=supported & ~marked
    seen=np.isin(hints,list(observed))
    conflict=available & seen & (values!=ground.PENDING) & (hints!=values)
    missing=sorted(set(np.unique(hints[supported]).tolist())-observed)
    result=values.copy()
    # When the examples do not cover even the CAD proposals, do not turn
    # absence of contra-evidence into confident fills of unresolved interiors.
    if missing:
        result[~marked]=ground.PENDING
    result[available]=hints[available]
    result[mixed & ~marked]=ground.PENDING
    urgent=conflict|mixed
    order=np.r_[queue[urgent[queue]],queue[~urgent[queue]]]
    log=dict(geometricVotes=int(available.sum()),mixedFaces=int(mixed.sum()),
             ruleModelConflicts=int(conflict.sum()),sampledMixedFaces=int((marked&mixed).sum()),
             unseenCadClasses=missing,conflictFaces=np.flatnonzero(conflict).tolist(),
             splitCandidates=np.flatnonzero(mixed).tolist())
    return result,order,log


def conflict_scope(owners, contested, domain, hops):
    """Exclude paint derived from any nearest contested face, including same-colour ties."""
    require(owners.ndim==2 and owners.dtype.kind in 'iu' and owners.size and owners.min()>=0
            and contested.dtype==np.bool_ and contested.shape==(int(owners.max())+1,)
            and not contested[0], '无效的争议面索引')
    # The minimum among tied nearest seeds is 1 iff any nearest source is contested.
    rank=np.where(contested,1,2).astype(np.uint8)
    rank[0]=0
    nearest,_=restore_strokes(rank[owners],domain,hops)
    return nearest==1


def cad_disputes(audit, owners, marked, inside, hops):
    """Reconstruct the mandatory disputed subset without trusting a display mask."""
    keys=('conflictFaces','splitCandidates','blockedCadFaces')
    if not any(key in audit for key in keys):
        # Registered monochrome rasters use {}, while direct CAD extraction
        # always carries a drawing digest and registration diagnostics.
        require(audit.get('settings',{}).get('cad',{})=={} and
                not any(k in audit for k in ('mixedFaces','sampledMixedFaces','ruleModelConflicts','cadVetoes')),
                'CAD 争议面索引全部缺失')
        return None
    n=len(marked)
    def validate(ids):
        require(isinstance(ids,list) and all(type(k) is int and 0<k<n for k in ids)
                and len(ids)==len(set(ids)), '争议面记录不完整或越界')
    conflict=np.zeros(n,bool)
    for key in keys:
        ids=audit.get(key)
        validate(ids)
        conflict[ids]=True
    vetoes=audit.get('cadVetoes')
    require(isinstance(vetoes,dict),'缺少 CAD 冲突来源')
    blocked=np.zeros(n,bool)
    for ids in vetoes.values():
        validate(ids)
        blocked[ids]=True
    require(audit['blockedCadFaces']==np.flatnonzero(blocked & ~marked).tolist()
            and not marked[audit['conflictFaces']].any(), 'CAD 否决、样本与冲突面编号不符')
    require(len(audit['splitCandidates'])==audit.get('mixedFaces')
            and int(marked[audit['splitCandidates']].sum())==audit.get('sampledMixedFaces')
            and len(audit['conflictFaces'])==audit.get('ruleModelConflicts'),'争议面数量不符')
    if conflict.any():
        return conflict_scope(owners,conflict,inside,hops)


def underpaint(material, owners, marked, unreached, domain, bands, close):
    """Only gaps unreached by any source may seed a repair. Never seed it with an abstention."""
    protect=((owners!=0)&marked[owners]) | ((material==ground.PENDING)&~unreached)
    for key in GUARDS:
        if key in bands:
            protect |= bands[key]!=0
    return ground.close_ink_voids(material,(owners==0),protect,max_area=close,domain=domain)


def resolve_exterior(root,extension,site,protect,bands,area,settings,*,dest=None,record=None):
    import exterior
    require(isinstance(extension,dict) and not set(extension)-{'frameInk','selection','ignoreSiteStroke'},
            '接驳范围需指定图框线或范围选择文件，不能混入材质')
    frame=raster(root,extension['frameInk'],site.shape) if 'frameInk' in extension else None
    barriers={k:bands[k] for k in settings['cuts']}
    ignore=extension.get('ignoreSiteStroke',False)
    require(type(ignore) is bool and (not ignore or 'site' in barriers),'仅可忽略已指定的地块示意线')
    # Site membership already clips the exterior. A confirmed administrative
    # line can be omitted before asking for selection. All physical cuts remain.
    ignored=barriers.pop('site') if ignore else None
    _,lines,_=cad_cut_network(barriers,site.shape,area)
    ids,stats,identity=exterior.candidates(site,protect,lines,frame,settings,ignored_ink=ignored)
    selection=load_json(local(root,extension['selection'])) if 'selection' in extension else identity
    if dest is not None:
        return exterior.page(dest,lines,frame,ids,stats,identity,selection)
    values,_,summary=exterior.decide(ids,stats,identity,selection)
    if record is not None:
        from registered_review import id_channels
        write(record/'exterior.json',selection)
        packed=np.empty((*ids.shape,3),np.uint8)
        for start in range(0,len(ids),384):
            packed[start:start+384]=id_channels(ids[start:start+384])
        save(record/'exterior-ids.png',packed)
    return values[ids]!=0,summary


def run(config,out,*,review=None,photoshop=False,exterior=False,local_from=None):
    specfile = Path(config).resolve(strict=True)
    spec=load_json(specfile)
    root=specfile.parent
    prior=None
    if local_from is not None:
        from local_review import overlay, record
        parent=Path(local_from).resolve(strict=True)
        require(review is not None and not exterior and not Path(out).resolve().is_relative_to(parent),
                '局部复核需要原版本以外的新输出目录和完整材质样本')
        prior={}
        verify_revision(parent,snapshot=prior)
    with publish(out) as dest:
        if exterior:
            require(review is None and not photoshop and isinstance(spec,dict),
                    '接驳范围与材质复核、出图分开执行')
            extension=spec.pop('extension',{})
            site,_,bands,_,area,_,settings,_=application(root,spec)
            protect=raster(root,spec['protected'],site.shape,binary=True) if 'protected' in spec else None
            return resolve_exterior(root,extension,site,protect,bands,area,settings,dest=dest)
        site,domain,bands,inks,area,source,settings,cues=application(root,spec,scope_path=dest)
        legend=settings['legend']
        required=required_codes(spec,legend)
        barriers={k:bands[k] for k in settings['cuts']}
        line,cuts,prepared=cad_cut_network(barriers,site.shape,area)
        added=int(np.count_nonzero(cuts!=line)) if prepared is not None else 0
        separate_scope=bool(settings.get('exterior',{}).get('pixels'))
        inside=domain&site if separate_scope else domain
        n,owners,stats,centers=partition({'structural_detail':cuts},site.shape,threshold=settings['threshold'],
                                         radius=settings['radius'],scope=inside)
        del cuts
        require(n>1,'线网没有留下任何可复核的面')
        require(n<=1000001,'独立面过多，请排除排版和纹理线或分区处理')
        xy_roles={k:bands[k] for k in settings['evidence']}
        if prior is None:
            features,names,xy,depth=describe(owners,stats,centers,xy_roles,unit=settings['unit'],
                                             details=settings['details'])
            feature_count=len(names)
        else:
            features=np.empty((n,0),np.float32)
            xy,depth=prior['xy'][:n],prior['depth'][:n]
            feature_count=prior['audit']['features']
        end=n
        if separate_scope:
            from exterior import append_faces
            stats,features,xy,depth=append_faces(owners,stats,features,xy,depth,domain&~site,settings['unit'])
            n=len(stats)
        template=dict(source=source,owners=fingerprint(owners),samples=[])
        observations=load_json(review) if review is not None else template
        require(isinstance(observations,dict) and isinstance(observations.get('samples'),list),'样本文件格式无效')
        if prior is None:
            values,marked,margin,queue,audit=ground.classify(owners,source,list(legend),stats,features,observations,
                                                             learn_until=end)
            values[:end],missing,contested=guard_model(values[:end],marked[:end],margin[:end],required,trained=audit['modelTrained'])
        else:
            values,marked,margin,queue,audit,missing=overlay(prior,owners,source,legend,required,observations,end,stats)
            contested=np.zeros(end,bool)
        if 'exterior' in settings:
            audit.update(siteFaces=end-1,exteriorFaces=n-end,siteEvidence=int(marked[:end].sum()),
                         exteriorEvidence=int(marked[end:].sum()))
        if separate_scope:
            audit['firstExteriorFace']=end
        audit.update(requiredCodes=required,missingRequired=missing)
        if area is not None and prior is None:
            hints,mixed,unmatched,vetoes=geometric_votes(area,owners,n,prepared)
            if legend!=DEFAULT_LEGEND:
                # Geometry can reject a crossing under any legend. Its default
                # numeric material codes have no meaning in a custom catalogue.
                hints[:]=ground.PENDING
            if separate_scope:
                # A selected connection with a material sample is still not
                # evidence that its class occurs inside the site.
                interior=queue[queue<end]
                values[:end],interior,diagnostics=reconcile(values[:end],marked[:end],interior,
                                                             hints[:end],mixed[:end])
                queue=np.r_[queue[queue>=end],interior]
            else:
                values,queue,diagnostics=reconcile(values,marked,queue,hints,mixed)
            veto=np.zeros(n,bool)
            for ids in vetoes.values():
                veto[ids]=True
            veto &= ~marked
            values[veto]=ground.PENDING
            audit.update(cadVetoes=vetoes,blockedCadFaces=np.flatnonzero(veto).tolist())
            # Model ties do not invalidate a separate, uniform CAD suggestion.
            contested &= hints[:end]==ground.PENDING
            audit.update(unmatched=unmatched,**diagnostics)
        del prepared
        audit['canonicalEdgePixels']=added
        audit['strokeReplay']=1
        audit['abstainedTies']=int(contested.sum())
        queue,audit['reviewCues']=cue_priority(owners,stats[:,4],cues,queue,domain=domain,
            urgent=audit.get('conflictFaces',[])+audit.get('splitCandidates',[])+audit.get('blockedCadFaces',[]))
        del cues
        hops=spec.get('hops',min(MAX_STROKE_HOPS,max(1,round(10*settings['unit']))))
        material,ties,unreached=ground.paint(owners,values,inside,hops)
        if separate_scope:
            exterior_pixels=domain&~site
            material[exterior_pixels]=values[owners[exterior_pixels]]
            del exterior_pixels
        close=spec.get('closeArea',0)
        require(type(close) is int and 0<=close<=domain.size,'无效补缝面积')
        holes=[]
        disputed=ties|unreached|~domain
        if close:
            repaired,holes=underpaint(material,owners,marked,unreached,inside,bands,close)
            disputed |= repaired!=material
            material=repaired
        require(not np.any((material!=0)&~domain),'着色越界')
        from registered_review import write_review, check_routes
        # Ties and underpaint are display repairs, not semantic connectivity evidence.
        mandatory=cad_disputes(audit,owners,marked,inside,hops)
        if mandatory is not None:
            disputed |= mandatory
        del mandatory
        checks=check_routes(spec.get('checks',[]),material,legend,disputed=disputed)
        counts=np.bincount(material[site],minlength=256)
        audit.update(source=source,owners=template['owners'],settings=settings,features=feature_count,
                     sitePixels=int(site.sum()),displayPixels=int(domain.sum()),extensionPixels=int((domain&~site).sum()),
                     siteCodes={int(i):int(k) for i,k in enumerate(counts) if k},
                     ties=int(ties.sum()),disputedPixels=int((disputed&domain).sum()),
                     unreachableBeforeRepair=int(unreached.sum()),underpaint=holes,
                     unknownPixels=int((material==ground.PENDING).sum()),materialDigest=fingerprint(material),
                     checks=checks,failed=sum(not r['passed'] for r in checks),hops=hops,closeArea=close,
                     renderingVerified=False,releaseReady=False)
        if prior is not None:
            record(dest,prior,audit,owners,material,marked,values,inside,conflict_scope)
            confirm_snapshot(parent,prior)
            del prior
        write(dest/'review-template.json',template)
        write(dest/'observations.json',observations)
        np.save(dest/'owners.npy',owners,allow_pickle=False)
        np.savez_compressed(dest/'faces.npz',xy=xy,area=stats[:,4],values=values,marked=marked,margin=margin,
                            queue=queue,depth=depth)
        save(dest/'materials.png',material)
        save(dest/'ties.png',ties.astype('uint8')*255)
        save(dest/'disputed.png',disputed.astype('uint8')*255)
        save(dest/'unresolved.png',(material==ground.PENDING).astype('uint8')*255)
        save(dest/'site.png',site.astype('uint8')*255)
        save(dest/'display.png',domain.astype('uint8')*255)
        # Release full-resolution input bands and diagnostics before constructing
        # native masks alongside Photoshop's own composite and scratch buffers.
        del barriers,xy_roles,bands,area,site,domain,ties,disputed,unreached
        if photoshop:
            require(not audit['failed'],'指定点位或通路未通过，不能向 Photoshop 导出')
            require(np.any((material!=ground.PENDING)&(material!=0)),'无有效地面供 Photoshop 导出')
            from surface_output import export_registered
            export_registered(dest,root,spec,material,legend,inks,line,audit,local,load_json)
            audit['renderingVerified']=True
        write_review(dest,line,owners,values,material,legend,xy,stats,queue,observations,audit)
        write(dest/'audit.json',audit)
        write(dest/'seal.json',{p.relative_to(dest).as_posix():hash_file(p) for p in dest.rglob('*') if p.is_file()})
    return audit


def verify_rasters(root, material, owners, legend, audit):
    shape=material.shape
    rows=[slice(y,y+384) for y in range(0,shape[0],384)]
    domain=raster(root,'display.png',shape,binary=True)
    site=raster(root,'site.png',shape,binary=True)
    allowed=np.zeros(256,bool)
    allowed[[*legend,ground.PENDING]]=True
    counts=np.zeros(256,np.int64)
    extension=0
    offsite=audit['settings'].get('exterior')
    if offsite is not None:
        from exterior import verify_selection
        verify_selection(root,offsite,owners,domain,site,load_json(root/'exterior.json'))
        first=audit.get('firstExteriorFace',audit['interiorFaces']+1)
        require(type(first) is int and 1<first<=audit['interiorFaces']+1
                and offsite['pixels']==audit['extensionPixels']
                and len(offsite['selected'])==audit['interiorFaces']+1-first,
                '接驳统计与入选范围不符')
    for s in rows:
        require(allowed[material[s]].all(),'材质编号不在当前图例内')
        require(not np.any((~domain[s])&((material[s]!=0)|(owners[s]!=0))),
                '显示域外存在材质或分面')
        counts+=np.bincount(material[s][site[s]],minlength=256)
        extension+=int(np.count_nonzero(domain[s]&~site[s]))
        if offsite is not None:
            require(np.array_equal(owners[s]>=first,domain[s]&~site[s]),'接驳面混入地块或丢失')
    site_codes={str(i):int(k) for i,k in enumerate(counts) if k}
    require(int(counts.sum())==audit['sitePixels'] and int(domain.sum())==audit['displayPixels']
            and extension==audit['extensionPixels'] and site_codes==audit['siteCodes'],'地块或显示域统计不符')
    unresolved=raster(root,'unresolved.png',shape,binary=True)
    require(all(np.array_equal(unresolved[s],material[s]==ground.PENDING) for s in rows),
            '未决蒙版与材质不一致')
    del unresolved
    ties=raster(root,'ties.png',shape,binary=True)
    disputed=raster(root,'disputed.png',shape,binary=True)
    disputed_pixels=0
    for s in rows:
        require(not np.any(ties[s]&(~domain[s]|~disputed[s]|(owners[s]!=0)))
                and not np.any(~domain[s]&~disputed[s]),'平票或争议蒙版范围不符')
        disputed_pixels+=int(np.count_nonzero(disputed[s]&domain[s]))
    require(int(ties.sum())==audit['ties'] and disputed_pixels==audit['disputedPixels'],'平票或争议统计不符')
    return disputed,site,domain,ties


def replay_strokes(root, manifest, audit, owners, values, marked, site, domain, inside, material, disputed, ties):
    """Check actual reach and hole topology, not just how many pixels changed."""
    close=audit['closeArea']
    require(type(close) is int and 0<=close<=domain.size, '补孔面积无效')
    current='strokeReplay' in audit or 'source-inputs.json' in manifest
    present={name for name in manifest if name.startswith('protect-')}
    guards={}
    if current:
        require(type(audit.get('strokeReplay')) is int and audit['strokeReplay']==1
                and 'source-inputs.json' in manifest, '缺少补色重放记录')
        inputs=load_json(root/'source-inputs.json')
        settings=audit['settings'].copy()
        # The legend's integer keys were sorted numerically at source registration.
        settings['legend']={int(k):v for k,v in settings['legend'].items()}
        require(isinstance(inputs,dict) and inputs.get('@site')==fingerprint(site)
                and inputs.get('@domain')==fingerprint(domain)
                and ground.source_from_digests(inputs,settings)==audit['source'], '地块、显示范围或角色来源不一致')
        required={name for name in GUARDS if close and name in inputs}
        require(present=={'protect-'+name+'.png' for name in required}, '补孔保护图层不完整')
        for name in required:
            band=raster(root,'protect-'+name+'.png',owners.shape)
            require(fingerprint(band)==inputs[name], '补孔保护图层与原始输入不一致')
            guards[name]=band
    else:
        require(not present,'补孔保护图层没有来源记录')
    raw, expected_ties, unreached=ground.paint(owners,values,inside,audit['hops'])
    if 'firstExteriorFace' in audit:
        ext=domain&~site
        raw[ext]=values[owners[ext]]
    require(np.array_equal(expected_ties,ties) and int(unreached.sum())==audit['unreachableBeforeRepair'],
            '传播距离或平票范围不符')
    del expected_ties
    mandatory=ties | unreached | ~domain
    holes=[]
    expected=raw
    if close:
        if not current:
            # Older exports lack the static building/edge guards. Restrict the
            # candidate set to claimed repairs. Every accepted component must
            # still have a closed, uniform rim in the original unpatched grid.
            guards['wall']=(raw==material) & ((raw==ground.PENDING) | (raw==0))
        expected,holes=underpaint(raw,owners,marked,unreached,inside,guards,close)
        mandatory |= expected!=raw
    require(np.array_equal(material,expected) and holes==audit['underpaint'], '线下传播或封闭补孔与记录不一致')
    del raw, expected, unreached, guards
    conflicts=cad_disputes(audit,owners,marked,inside,audit['hops'])
    if conflicts is not None:
        mandatory |= conflicts
    require(np.array_equal(disputed,mandatory),'争议蒙版与传播、补孔或几何冲突不一致')
    return 'complete' if current else 'legacy-geometry'


def verify_rendering(root, manifest, audit, shape):
    require({'appearance.png','photoshop/任务.json','photoshop/读回验收.json','photoshop/PS会话.json'}<=set(manifest),
            '缺失 Photoshop 记录或效果预览')
    task=load_json(root/'photoshop'/'任务.json')
    receipt=load_json(root/'photoshop'/'读回验收.json')
    state=load_json(root/'photoshop'/'PS会话.json')
    proof=task['provenance']
    name=task.get('name')
    require(isinstance(name,str) and name and '/' not in name and '\\' not in name
            and name not in ('快速预览','全区正常显示'),'无效的成品名')
    require(task.get('kind')=='surfaces' and task.get('status')=='proposal' and task.get('releaseReady') is False
            and (task.get('height'),task.get('width'))==shape and receipt.get('size')==list(shape[::-1])
            and receipt.get('name')==name and state['unchanged'] is True and state['result'].startswith('OK ')
            and receipt['releaseReady'] is False and receipt['pngDifference']==0
            and task['groundDigest']==audit['materialDigest'] and proof['source']==audit['source']
            and proof['owners']==audit['owners'] and proof['samples']==manifest['observations.json']
            and proof['legend']==audit['settings']['legend'],'宿主回执与当前建议不一致')
    expected={name+'.psd',name+'.png','快速预览.png'}
    if task.get('veilRole'):
        expected.add('全区正常显示.png')
    products=receipt.get('files')
    require(isinstance(products,dict) and set(products)==expected
            and all('photoshop/'+f in manifest and manifest['photoshop/'+f]==products[f] for f in expected),
            '成品清单或摘要不对应当前宿主回执')
    if 'pngProfileSHA256' in task:
        profile=task['pngProfileSHA256']
        require(isinstance(profile,str) and len(profile)==64 and all(c in '0123456789abcdef' for c in profile)
                and receipt.get('pngProfilesVerified') is True
                and receipt.get('pngProfiles')=={f:profile for f in expected if f.endswith('.png')},
                'PNG 色彩配置与宿主回执不一致')


def confirm_snapshot(root, frozen):
    """Every array used by a second pass belongs to the verified version."""
    require(hash_file(root/'seal.json')==frozen['seal'],'核验过程中版本封存发生变化')
    for name in ('audit.json','observations.json','owners.npy','faces.npz','materials.png',
                 'site.png','display.png'):
        require(hash_file(root/name)==frozen['files'][name],'核验过程中输入发生变化 '+name)


def verify_revision(folder, *, snapshot=None):
    """Offline consistency check against the supplied manifest. No host calls or signature claim."""
    from registered_review import check_routes
    from studio.surfaces import bind_review
    root=Path(folder).resolve(strict=True)
    seal=hash_file(root/'seal.json')
    manifest=load_json(local(root,'seal.json'))
    files={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
    require(isinstance(manifest,dict) and set(manifest)==files-{'seal.json'},'复核目录缺少文件或混入了其他版本')
    required={'audit.json','review.html','observations.json','owners.npy','materials.png','faces.npz',
              'site.png','display.png','ties.png','unresolved.png','disputed.png','boundaries.png','preview.png'}
    require(required<=set(manifest),'复核目录不完整')
    for rel,digest in manifest.items():
        require(hash_file(local(root,rel))==digest,'版本文件已变化 '+rel)
    audit=load_json(root/'audit.json')
    require(audit['releaseReady'] is False and audit['status']=='proposal'
            and type(audit['renderingVerified']) is bool,'材质建议或验收状态无效')
    legend={int(k):v for k,v in audit['settings']['legend'].items()}
    require(0 in legend and all(0<=k<ground.PENDING for k in legend),'材质图例无效')
    owners=detached_grid(root/'owners.npy',np.int32)
    shape=owners.shape
    require(fingerprint(owners)==audit['owners'],'分面与记录不一致')
    samples=load_json(root/'observations.json')
    n=audit['interiorFaces']+1
    require(1<n<=1000001,'无效的分面数量')
    labels,marked=bind_review(owners,audit['source'],list(legend),np.zeros(n,np.uint8),samples)
    require(int(marked.sum())==audit['evidenceFaces'],'复核样本计数不符')
    supplied={'exterior.json','exterior-ids.png'}&set(manifest)
    if 'exterior' in audit['settings'] or supplied:
        require(len(supplied)==2 and isinstance(audit['settings'].get('exterior'),dict),'缺失接驳选择或候选面记录')
        first=audit.get('firstExteriorFace',n)
        require(type(first) is int and 1<first<=n and audit['siteFaces']==first-1 and audit['exteriorFaces']==n-first
                and int(marked[first:].sum())==audit['exteriorEvidence']
                and int(marked[:first].sum())==audit['siteEvidence'],'地块或接驳面数量不符')
    material=raster(root,'materials.png',shape)
    require(fingerprint(material)==audit['materialDigest'] and
            np.count_nonzero(material==ground.PENDING)==audit['unknownPixels'],'材质与记录不一致')
    with np.load(root/'faces.npz',allow_pickle=False) as faces:
        values=faces['values']
        if snapshot is not None:
            table={k:faces[k] for k in ('area','margin','queue','xy','depth')}
        require(values.shape==(n,) and values.dtype==np.uint8 and np.array_equal(faces['marked'],marked) and
                np.array_equal(values[marked],labels[marked]),'样本与分面决定不一致')
        if 'firstExteriorFace' in audit:
            first=audit['firstExteriorFace']
            require('exterior' in audit['settings'] and type(first) is int and 1<first<n
                    and int(marked[first:].sum())==audit['exteriorEvidence']
                    and np.all(values[first:][~marked[first:]]==ground.PENDING),'接驳赋色未经独立复核')
        for start in range(0,len(owners),384):
            s=slice(start,start+384)
            require(not np.any((owners[s]!=0)&(material[s]!=values[owners[s]])),'面内材质与决定不一致')
    disputed,site,domain,ties=verify_rasters(root,material,owners,legend,audit)
    import local_review
    inside=domain & site if 'firstExteriorFace' in audit else domain
    local_review.verify(root,manifest,audit,owners,material,marked,values,inside,conflict_scope,samples)
    stroke_mode=replay_strokes(root,manifest,audit,owners,values,marked,site,domain,inside,material,disputed,ties)
    checks=check_routes(audit['checks'],material,legend,disputed=disputed)
    require(checks==audit['checks'] and sum(not r['passed'] for r in checks)==audit['failed'],
            '重新检查点位或通路时发现差异')
    if audit['renderingVerified']:
        verify_rendering(root,manifest,audit,shape)
    require(hash_file(root/'seal.json')==seal,'核验过程中版本封存发生变化')
    if snapshot is not None:
        frozen=dict(root=root,seal=seal,files=manifest,audit=audit,owners=owners,material=material,
                    site=site,display=domain,marked=marked,values=values,**table)
        confirm_snapshot(root,frozen)
        snapshot.update(frozen)
    return dict(files=len(manifest),checks=len(checks),failed=audit['failed'],releaseReady=False,strokeReplay=stroke_mode,
                materialDigest=audit['materialDigest'],renderingVerified=audit['renderingVerified'])


def main():
    parser=argparse.ArgumentParser(description='读取 CAD 或已配准线稿，按设计师样本生成可复核彩平')
    parser.add_argument('config',type=Path,nargs='?')
    parser.add_argument('--out',type=Path)
    parser.add_argument('--verify',type=Path,help='离线复核已有目录的封存、样本、材质与点位通路')
    parser.add_argument('--review',type=Path)
    parser.add_argument('--local-from',type=Path,help='只按复核点修订指定版本的面及关联接缝，不重训')
    parser.add_argument('--photoshop',action='store_true')
    parser.add_argument('--exterior',action='store_true',help='单独选择红线外可展示的接驳面，不赋予材质')
    args=parser.parse_args()
    if args.verify:
        if args.config or args.out or args.review or args.photoshop or args.exterior or args.local_from:
            parser.error('--verify 只能单独使用')
        print(json.dumps(verify_revision(args.verify),ensure_ascii=False))
        return
    if not args.config or not args.out:
        parser.error('生成模式需要配置文件与 --out')
    if args.exterior:
        scope=run(args.config,args.out,review=args.review,photoshop=args.photoshop,exterior=True,local_from=args.local_from)
        print(json.dumps(scope,ensure_ascii=False))
        print((args.out/'review.html').resolve())
        return
    audit=run(args.config,args.out,review=args.review,photoshop=args.photoshop,local_from=args.local_from)
    fields=('interiorFaces','evidenceFaces','siteFaces','siteEvidence','exteriorFaces','exteriorEvidence',
            'unknownPixels','failed','renderingVerified','releaseReady')
    summary={k:audit[k] for k in fields if k in audit}
    inactive={r['name']:r['placement'] for r in audit['reviewCues'] if not r['face']}
    if inactive:
        summary['inactiveReviewCues']=inactive
    print(json.dumps(summary,ensure_ascii=False))
    print((args.out/'review.html').resolve())


if __name__=='__main__':
    main()
