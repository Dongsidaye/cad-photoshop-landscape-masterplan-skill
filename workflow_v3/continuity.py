"""Create a checked, independent material project for export. The registered source stays immutable."""
from collections import Counter
import re
import shutil
import tempfile
from projects import GATES, cv2, np, check, sha, verify, read, load, Path
from studio.common import CODES, save, write, image_codes
from studio.geometry import trim, neighbors
from studio.project import make_revision, publish
from planting import review_for, split_beds, validate

# Old project files store the CAD annotation in 'name'. Never use all openings or all terraces.
VOID_NAMES = {'外廊','下沉庭院','中空线','中空','中空区域','中空区'}
SIDES = {'shrub':'灌木','lawn':'草坪','hard':'硬质铺地','rubber':'塑胶'}
POLICY = '边色连续填充-v1'

def ignore_layer(name):
    return bool(re.search(r'中空(?:轮廓|边界|投影)?线|(?:^|[-_| ])中空$', name))

def build_cad(source, root, frame, settings):
    """Ignore explicitly named void line layers before they become cuts or artwork."""
    from cad.extract import extract
    from studio.project import build
    with tempfile.TemporaryDirectory() as td:
        path = Path(td)/'drawing.json'
        extract(source.resolve(),path,3600,frame)
        data = read(path)
        opts = dict(settings or {})
        overrides = dict(opts.get('layers') or {})
        for layer in data['layers']:
            name = layer['name']
            if ignore_layer(name):
                overrides[name] = None
        opts['layers'] = overrides
        del data
        return build(path,root,settings=opts)

def inside(o,b):
    x,y,u,v=o['bbox']
    l,t,r,d=b
    return l<=x and t<=y and u<=r and v<=d

def inherit(rows):
    """Use shared edge length, not the number of fragments. Keep unsupported or approved uses."""
    lookup = {o['id']:o for o in rows}
    choices = {}
    for o in rows:
        if not (o.get('role')=='opening' and o['material']=='terrace' and o['name'] in VOID_NAMES
                and o['status']=='review' and not o.get('edited')):
            continue
        sides = Counter()
        remnants = []
        for key,contact in o['neighbors'].items():
            other = lookup[key]
            if (o['name']=='下沉庭院' and other.get('role')=='ground' and other['material']=='hard'
                and inside(other,o['bbox']) and other['pixels']<o['pixels']/4
                and other['status']=='review' and not other.get('edited') and not other.get('tags')
                and all(k==o['id'] or lookup[k]['material'] in ('building','wall') for k in other['neighbors'])):
                # A trapped triangular remnant is not an adjacent street.
                remnants.append(other)
            elif other['material'] in SIDES:
                sides[other['material']] += contact
        if not sides:
            continue
        material,length = sides.most_common(1)[0]
        if length<3 or length*2<=sum(sides.values()):
            continue
        for item in (o,*remnants):
            i=item['index']
            check(i not in choices,'中空边界重叠')
            choices[i]=dict(index=i,origin=item['material'],opening=o['index'],source=o['name'],
                            material=material,contact=dict(sides),pixels=item['pixels'])
    return choices

def erase_area(labels,old,choices):
    void = np.isin(labels,list(choices)).astype(np.uint8)
    # Raster antialias fringe. Leave shared building, gate, site and wall edges in their own masks.
    # Double strokes can sit two working pixels outside the face, plus an antialiased edge.
    radius = max(3,int(np.ceil(labels.shape[1]/1800))+max(1,round(labels.shape[1]/7500)))
    kernel=cv2.getStructuringElement(cv2.MORPH_RECT,(2*radius+1,)*2)
    zone = cv2.dilate(void,kernel)>0
    allowed = np.isin(old,[CODES[k] for k in (*SIDES,'terrace')])
    solid = np.isin(old,[CODES[k] for k in ('building','wall','skylight','well')]).astype(np.uint8)
    protected = cv2.dilate(solid,np.ones((3,3),np.uint8))!=0
    return zone & allowed & ~protected

def prepare(folder,out):
    """Return original when already normalized. Otherwise return a sealed standalone project."""
    root=folder.parent
    head=read(root/'project.json')
    rev=read(folder/'studio.json')
    rows=rev['objects']
    source_seal=sha(folder/'seal.json')
    cfg=review_for(head)
    registered=cfg is not None and source_seal==cfg['registered']
    if not registered and not any(o.get('role')=='opening' and o.get('name') in VOID_NAMES and
                                  o.get('material')=='terrace' for o in rows):
        return folder
    check(not verify(root,folder)['failedChecks'],'输入检查点有误')
    labels=load(folder/'owners.png')
    old=load(folder/'materials.png')
    neighbors(labels,rows)
    choices=inherit(rows)
    if not choices and not registered:
        return folder
    changes=dict(action='continuous-surfaces',policy=POLICY,parentSeal=source_seal,
                 parentProject=rev['projectId'],parentRevision=rev['revision'],inherited=list(choices.values()))
    if registered:
        changes.update(split_beds(folder,labels,rows,GATES,cfg))
    erase=erase_area(labels,old,choices)
    for i,c in choices.items():
        rows[i-1].update(material=c['material'], reason=c['source']+'中空线不出图，延续相邻'+SIDES[c['material']],
                         originalMaterial=c['origin'],inheritedFrom=c['opening'])
    labels,rows=trim(labels,rows)
    neighbors(labels,rows)
    codes=image_codes(labels,rows)
    changed=codes!=old
    check(not np.any(changed&~np.isin(old,[CODES['terrace'],CODES['hard']])),'填充越界')
    n=rev['revision']+1
    with publish(out) as dest:
        for f,h in head['assets'].items():
            check(Path(f).name==f,'无效项目资产名称')
            shutil.copyfile(root/f,dest/f)
            check(sha(dest/f)==h,'源文件变动 '+f)
        head.update(projectId=head['source']['sha256'][:10]+'-'+sha(folder/'seal.json')[:6],derivedFrom=rev['projectId'])
        # Only first-floor void strokes are suppressed. Never remove an entire source polyline.
        if 'floor.png' in head['assets']:
            floor=load(dest/'floor.png')
            changes['floorRemovedPixels']=int(np.count_nonzero(floor[erase]))
            floor[erase]=0
            save(dest/'floor.png',floor)
            head['assets']['floor.png']=sha(dest/'floor.png')
        layout=read(dest/'appearance.json')
        if not layout.get('preservePanelPhases') and np.any((codes==CODES['hard'])!=(old==CODES['hard'])):
            layout['preservePanelPhases']=True
            write(dest/'appearance.json',layout)
            save(dest/'panel-reference.png',(old==CODES['hard']).astype('uint8')*255)
            for f in ('appearance.json','panel-reference.png'):
                head['assets'][f]=sha(dest/f)
        write(dest/'project.json',head)
        updated=make_revision(dest,labels,rows,n,read(folder/'layers.json')['shadowSteps'],changes)
        audit=verify(dest,updated)
        check(not audit['failedChecks'],'复核点未通过 '+str(audit['failedChecks']))
        before={s['id'] for s in read(folder/'layers.json')['layers']}
        after={s['id'] for s in read(updated/'layers.json')['layers']}
        for k in before|after:
            f=k+'.png'
            a=load(folder/f) if k in before else np.zeros_like(old)
            b=load(updated/f) if k in after else np.zeros_like(old)
            scope=erase if k=='floor' else changed
            check(not ((a!=b)&~scope).any(),'指定范围外的图层发生变化 '+k)
        summary=validate(folder,updated,GATES,cfg) if registered else {}
        summary.update(parentSeal=source_seal,policy=POLICY,materialPixels=int(changed.sum()),
                       inputs=len(choices),hiddenPixels=changes.get('floorRemovedPixels',0))
        write(dest/'材质复核.json',summary)
    return out/updated.name
