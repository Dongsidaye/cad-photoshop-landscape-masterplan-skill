"""The solver takes only the output of restrict(). No layout in its view."""
from collections import defaultdict
import re
import numpy as np
import cv2
from .common import draw

ROLES={
 'rim':r'构筑物[（(]水景[)）]',
 'site':r'^(0-红线|用地红线|地块边界|规划红线|用地范围)$',
 'building':r'(建筑轮廓线?|建筑外轮廓|建筑基底)$',
 'wall':r'(构筑物[（(]墙体[)）]|墙体|围墙边界)$',
 'water':r'(水池边界|水体边界|水景边界|1-水|1-\(水景\)|水域)$',
 'lawn':r'(草坪边界|草坪填充|绿化范围|种植边界)$',
 'shrub':r'(模纹绿篱填充|模纹绿篱|灌木边界|花境)$',
 'kerb':r'(铺装边界|路缘线|001-kerb|道路边界|小区道路)$',
 'joint':r'(铺装分隔|铺装分割线)$',
 'sport':r'(塑胶图案|运动标线|羽毛球|球场标线)',
 'track':r'跑道图案|跑道线',
 'floor':r'(建筑首层|首层平面|建筑一层)$',
 'detail':r'构筑物[（(]水景|隐蔽结构投影线|结构剖切线|饰面剖切线|景石|构筑物[（(]廊架',
 'notes':r'建筑信息|场地文字|功能标注|场地标注'}
STRUCTURE=('site','kerb','building','wall','lawn','shrub','water','joint')
ANNOTATIONS=r'^(?:主?庭院|下沉庭院|采光井|采光天窗|外廊|休息平台|地库出入口|羽毛球场地?|羽毛球|DOUBLE|泳池|水池|水景|塑胶场地|跑道|草坪|客厅|会客厅|中厨|卧室|餐厅|商业|大堂吧|玄关|门厅|公卫|卫生间|多功能间)$'

def ignore_layer(name):
    """Ignore hollow drafting outlines in every input path, including mapped XREFs."""
    return bool(re.search(r'中空(?:轮廓|边界|投影)?线|(?:^|[-_| ])中空$',name))

def role(name,overrides=None):
    s=name.rsplit('|',1)[-1]
    if ignore_layer(name):return None
    if re.search(r'原始消防|原有消防|历史消防|旧消防|作废|参考底图|排版大样',name):return None
    if '|' in name and not (overrides and name in overrides):return None
    if overrides and name in overrides and overrides[name] is None:return None
    if re.search(r'铺装排版|铺装排板|铺装纹理|铺装图案',name): return 'layout'
    if re.search(r'等高线|terrain|地形线',name,re.I):return 'terrain'
    if re.search(r'消防',name):return 'fire' if re.fullmatch(r'(?:0-)?消防(?:车道|通道|车道线)',s) else None
    if overrides and name in overrides:
        r=overrides[name]
        if r not in (*ROLES,None): raise ValueError("未知的图层角色")
        return r
    # Unverified XREFs must be mapped by full instance name.
    if '|' in name: return None
    return next((r for r,pattern in ROLES.items() if re.search(pattern,s)),None)

def separate(d,overrides=None):
    w,h=d["width"],d["height"]
    if type(w)!=int or type(h)!=int or not (0<w<=30000 and 0<h<=30000 and w*h<=300000000):
        raise ValueError("图幅尺寸无效")
    table={e["name"]:role(e["name"],overrides) for e in d["layers"] if e.get("enabled") is True}
    data=defaultdict(list)
    art=defaultdict(list)
    for e in d["entities"]:
        r=table.get(e['layer'])
        if not r or not e.get("enabled",True) or not e.get('points'):continue
        if e['kind']=='text':
            t=e.get('text','').strip()
            if r not in ('layout','terrain','fire') and re.fullmatch(ANNOTATIONS,t,re.I):
                data["text"].append(dict(e,text=t))
            continue
        if len(e["points"])<2:continue
        if r in STRUCTURE or r in ("sport","track","rim"): data[r].append(e)
        else: art[r].append(e)
    # Only the local line segments near named architectural openings are
    # admitted as subface evidence. They never reach the ground segmentation.
    radius=max(38,round(w*.045))
    cells=set()
    for e in data["text"]:
        if e['text'] in ("采光天窗","采光井","外廊","下沉庭院","休息平台"):
            x,y=e["points"][0]
            cells.add((int(x//radius),int(y//radius)))
    if cells:
        near={(x+i,y+j) for x,y in cells for i in (-1,0,1) for j in (-1,0,1)}
        for group in ('floor','detail'):
            for e in art[group]:
                if e["kind"]=='line' and any((int(x//radius),int(y//radius)) in near for x,y in e["points"]):
                    data["local"].append(e)
    for key in data:
        data[key].sort(key=lambda e:(str(e["id"]),str(e["points"][0])))
    return {"width":w,"height":h,"roles":dict(data)},dict(art)

def context_map(a):
    img=np.full((a["height"],a["width"],3),250,np.uint8)
    for r,color in zip((*STRUCTURE,"sport","track","rim"),[(95,95,195),(65,70,75),(23,33,42),(41,47,56),(58,147,68),(42,115,43),(178,121,42),(165,165,165),(73,92,187),(99,117,140),(173,111,52)]):
        draw(img,a["roles"].get(r,[]),color,1,True)
    return img
