"""Local review assets. Pixel selection indexes the original face, never an approximate centroid."""
import base64
import json
from pathlib import Path

import cv2
import numpy as np

from studio.common import CODES, MATERIALS, load, rgb, save, hash_file
from studio.ground import PENDING


def check_routes(rules, material, legend, *, disputed=None):
    """Verify nonempty, clipped, 4-connected paths over explicit material unions."""
    if not isinstance(rules, list):
        raise ValueError("检查项需为数组")
    if disputed is not None and (disputed.shape!=material.shape or disputed.dtype!=np.bool_):
        raise ValueError("争议像素需与材质图对齐")
    results = []
    h,w=material.shape
    names=set()
    for rule in rules:
        if not isinstance(rule,dict):
            raise ValueError("检查项格式无效")
        name,points,classes = (rule.get(k) for k in ('name','points','codes'))
        clip=rule.get('clip',[0,0,w,h])
        if not (isinstance(name,str) and name.strip() and name not in names
                and isinstance(clip,list) and len(clip)==4 and all(type(k) is int for k in clip)
                and isinstance(classes,list) and classes
                and all(type(k) is int and k in legend and 0<=k<PENDING for k in classes)
                and len(set(classes))==len(classes)
                and isinstance(points,list) and points and all(isinstance(pt,list) and len(pt)==2
                    and all(type(x) is int for x in pt) for pt in points)):
            raise ValueError("请核对检查项的名称、点位、材质与范围")
        names.add(name)
        x0,y0,x1,y1=clip
        if not (0<=x0<x1<=w and 0<=y0<y1<=h and all(x0<=x<x1 and y0<=y<y1 for x,y in points)):
            raise ValueError("检查点超出校核框")
        route=len(points)>1
        if route and (len(set(map(tuple,points)))<2 or 0 in classes):
            raise ValueError("连续通路需至少两个不同端点，不允许借道纸白")
        passed=all(material[y,x] in classes and (disputed is None or not disputed[y,x]) for x,y in points)
        if route and passed:
            walk=np.isin(material[y0:y1,x0:x1],classes)
            if disputed is not None:
                walk &= ~disputed[y0:y1,x0:x1]
            _,cc=cv2.connectedComponents(walk.astype('uint8'),connectivity=4)
            passed=len({int(cc[y-y0,x-x0]) for x,y in points})==1
        results.append(dict(name=name,passed=bool(passed),kind='route' if route else 'point',
                            points=points,codes=classes,clip=clip,observed=[int(material[y,x]) for x,y in points]))
    return results


def id_channels(owner):
    if owner.dtype.kind not in 'iu' or owner.min()<0 or owner.max()>=1<<24:
        raise ValueError('复核图超出可编码对象上限')
    return np.stack([(owner >> i)&255 for i in (16,8,0)],axis=2).astype('uint8')


def original_grid(owners,side=1024):
    """Encode exact pixel ownership offline without a canvas the size of an A1 sheet."""
    tiles=[]
    for y in range(0,owners.shape[0],side):
        for x in range(0,owners.shape[1],side):
            good,buf=cv2.imencode('.png',id_channels(owners[y:y+side,x:x+side]))
            if not good:
                raise ValueError('面索引编码失败')
            tiles.append(base64.b64encode(buf).decode('ascii'))
    return dict(tileSize=side,ownerTiles=tiles)


def palette(legend):
    lut=np.full((256,3),255,np.uint8)
    for k in legend:
        if k>0:
            lut[k]=rgb('#%02X%02X%02X'%tuple(98+(k*n)%131 for n in (47,101,79)))
    for role,k in CODES.items():
        if legend.get(k)==MATERIALS[role][0]:
            lut[k]=rgb(MATERIALS[role][1])
    lut[PENDING]=rgb('#F0E8DA')
    return lut


def preview_arrays(line,owners,material,legend,limit=2800):
    """Integer sample at each display pixel. RGB is the exact owner ID in little-endian order."""
    h,w=line.shape
    scale=min(1,limit/max(h,w))
    u,v=max(1,round(w*scale)),max(1,round(h*scale))
    x=np.floor((np.arange(u)+.5)*w/u).astype(int)
    y=np.floor((np.arange(v)+.5)*h/v).astype(int)
    sel=np.ix_(y,x)
    bgr=id_channels(owners[sel])
    fill=palette(legend)[material[sel]]
    ink=cv2.resize(line,(u,v),interpolation=cv2.INTER_AREA)
    overlay=np.minimum(fill,(255-(ink*.68).astype('uint8'))[:,:,None])
    return bgr,overlay,255-ink


def write_review(dest,line,owners,values,material,legend,xy,stats,queue,observations,audit):
    scope=audit.get('mode')=='exterior'
    labels,preview,ink=preview_arrays(line,owners,material,dict.fromkeys(range(241)) if scope else legend)
    save(dest/'preview.png',preview)
    save(dest/'boundaries.png',ink)
    if audit.get('renderingVerified'):
        artwork=load(dest/'photoshop'/'快速预览.png')
        save(dest/'appearance.png',cv2.resize(artwork,preview.shape[1::-1],interpolation=cv2.INTER_AREA))
    rows=np.column_stack((xy,values,stats[:,4])).astype(int).tolist()
    points=[[int(owners[y,x]),x,y,v] for x,y,v in observations['samples']]
    known={k:v for k,x,y,v in points}
    data=dict(legend=legend,rows=rows,queue=queue.tolist(),known=known,
              hasAppearance=bool(audit.get('renderingVerified')),
              **original_grid(owners),colors=palette(legend)[:,::-1].tolist(),
              vetoes=audit.get('cadVetoes',{}),blockedCad=audit.get('blockedCadFaces',[]),
              source=audit['source'],owners=audit['owners'],size=list(owners.shape[::-1]),
              conflicts=audit.get('conflictFaces',[]),mixed=audit.get('splitCandidates',[]),
              original=points,untrained=audit['missingCodes'],blocked=audit['missingRequired'],checks=audit['checks'],
              cues=[dict(face=r['face'],name=r['name']) for r in audit['reviewCues'] if r['face']],
              ties=audit['ties'],unresolved=audit['unknownPixels'])
    if scope:
        ok,buf=cv2.imencode('.png',labels)
        if not ok:
            raise ValueError('接驳候选面预览编码失败')
        data['exteriorIndex']=base64.b64encode(buf).decode('ascii')
    if 'firstExteriorFace' in audit:
        data['firstExteriorFace']=audit['firstExteriorFace']
    if not scope and 'materialDigest' in audit:
        data['reviewBase']=dict(faces=hash_file(dest/'faces.npz'),material=audit['materialDigest'])
        if 'localEdit' in audit:
            data['localChanges']=len(audit['localEdit']['changedFaces'])
    template=Path(__file__).with_name('registered_review.html').read_text(encoding='utf8')
    config=json.dumps(data,ensure_ascii=True,separators=(',',':')).replace('<',r'\u003c')
    html=template.replace('@@DATA@@',config)
    (dest/'review.html').write_text(html,encoding='utf8')
