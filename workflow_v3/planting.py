"""Separate registered roadside planting from paving with private CAD anchors."""
from master import BASE, check, sha
import os
from pathlib import Path
import cv2
import numpy as np
import shapely as sg
from studio.geometry import lines, polygons
from studio.common import CODES, read, load


def review_for(head):
    """Project-specific evidence stays outside the repository."""
    configured = os.environ.get('LANDSCAPE_REVIEW')
    path = Path(configured or BASE/'local'/'review.json')
    if not configured and not path.exists():
        return None
    cfg = read(path)
    if cfg['drawingDigest'] != head['drawingDigest']:
        return None
    check(len(cfg['seeds'])==len(cfg['bedPixels'])==3, '复核配置版本有误')
    return cfg


def contours(a,cfg):
    def edge(role,key):
        e, = (e for e in a[role] if e['id']==key)
        return e
    curves = a['wall'] + a['kerb'] + a['building'] + a['gateProfile']
    circle, = lines([edge('kerb',cfg['circle'])])
    joins = []
    gaps = []
    for key in cfg['kerbs']:
        kerb, = lines([edge('kerb',key)])
        delta = sg.shortest_line(kerb,circle)
        check(0 < delta.length < .06 and delta.coords[0]==kerb.coords[-1], '水景接缝超出已核范围')
        gaps.append(round(delta.length,6))
        start,end = sg.get_coordinates(delta)
        # Cross the snapped edge just enough to node it. No global snapping or CAD edits.
        joins.append(dict(id='review-'+key,points=[start.tolist(),(start+3*(end-start)).tolist()],closed=False))
    ends = [edge('wall',cfg['stopWall'])['points'][-1],edge('kerb',cfg['stopKerb'])['points'][-1]]
    check(abs(ends[0][0]-ends[1][0])<1 and cfg['endSpan'][0] < ends[1][1]-ends[0][1] < cfg['endSpan'][1],'东端院墙定位变化')
    joins.append(dict(id='review-stop',points=ends,closed=False))
    return polygons(curves+joins,.025),gaps,ends

def split_beds(folder,labels,rows,gates,cfg):
    check(sha(folder/'seal.json')==cfg['registered'] and labels.shape==(cfg['probes']['height'],cfg['probes']['width']),'中巷复核仅适用核对过的版本')
    owner = cfg['ownerIndex']
    check(1 <= owner <= len(rows),'对象编号越界')
    src = rows[owner-1]
    check(src['id']==cfg['ownerId'] and src['material']=='hard' and src['status']=='review','巷道对象已改变')
    a = read(folder.parent/'anchors.json')
    faces,gaps,ends = contours(a,cfg)
    joints = sg.union_all(list(lines(a['joint'])),grid_size=.025)
    protected = load(gates/'门头白底.png')!=0
    reasons = ['水景圆弧与两段路缘局部接合，沿南侧和转角内缘分出种植带',
               '绿带西半段仍为硬地，仅取相邻门柱间的硬地部分',
               '东端按院墙和路缘端点推断收口，保留相邻路面']
    check(protected.shape==labels.shape,'门头蒙版尺寸不匹配')
    check(len(rows)+3<=np.iinfo(labels.dtype).max,'种植带索引越界')
    notes, pending = [], []
    for i,((x,y),reason) in enumerate(zip(cfg["seeds"],reasons,strict=True)):
        p, = (p for p in faces if p.contains(sg.Point(x,y)))
        check(p.is_valid and 5<2*p.area/p.length<20 and p.area<9200 and
              joints.intersection(p.buffer(-.2)).length==0, '植带未闭合或穿越铺装分隔')
        l,t,r,b = np.rint(p.bounds).astype(int)
        check(0<=l<=x<=r<labels.shape[1] and 0<=t<=y<=b<labels.shape[0],'种植带超出画布')
        yy,xx = np.mgrid[t:b+1,l:r+1]
        area = sg.contains_xy(p,xx,yy) & (labels[yy,xx]==owner) & ~protected[yy,xx]
        n,cc = cv2.connectedComponents(area.astype('uint8'),connectivity=4)
        check(n==2 and cc[y-t,x-l] and int(area.sum())==cfg['bedPixels'][i],'种植带范围变动')
        check(all(not p.equals(q) for q,_,_ in pending),'种植带重复')
        pending.append((p,yy[area],xx[area]))
        notes.append(dict(seed=[x,y],pixels=int(area.sum()),reason=reason,outline=sg.get_coordinates(p.exterior).tolist()))
    # Commit only after all three faces, counts and protected pixels pass.
    for (_,ys,xs),reason in zip(pending,reasons,strict=True):
        index = len(rows)+1
        labels[ys,xs] = index
        rows.append(dict(index=index,material='shrub',name='灌木',role='split',parentId=src['id'],
                         status='review',edited=True,reason=reason))
    src.update(reason='分出三段已指认的灌木带，余下硬地仍需复核')
    return dict(beds=notes,arcGapPx=gaps,inferredStop=ends)

def validate(folder,updated,gates,cfg):
    from checks import check_map
    before = load(folder/'materials.png')
    after = load(updated/'materials.png')
    changed = before!=after
    protected = load(gates/'门头白底.png')>0
    check(not np.any(changed&protected),'改动进入门头')
    owners = load(folder/'owners.png')
    green = np.isin(owners,cfg['greenOwners'])
    hard = np.isin(owners,cfg['hardOwners'])
    shrub = after==CODES['shrub']
    check(np.array_equal(green,changed&(after==CODES['lawn'])) and
          np.array_equal(hard,changed&(after==CODES['hard'])) and
          (changed&shrub).sum()==sum(cfg['bedPixels']) and not np.any(changed&shrub&(owners!=cfg['ownerIndex'])) and
          not np.any(changed&~(green|hard|shrub)),'非指定对象材料发生变化')
    rules = cfg["probes"]
    status = check_map(after,rules)
    check(status['passed'],str(status))
    for key in ('building','building_shadow','wall','water','skylight','well','fire','site','structure','outline'):
        check(np.array_equal(load(updated/(key+'.png')),load(folder/(key+'.png'))),key+' 发生移动')
    return dict(status,changedPixels=int(changed.sum()),greenPixels=int(green.sum()),hardPixels=int(hard.sum()),
                shrubPixels=int((changed&shrub).sum()),protectedGates=len(read(gates/'drawing.json')['gates']))
