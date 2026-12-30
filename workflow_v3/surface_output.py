"""Translate reviewed or provisional CAD material IDs into native editable layers.

The description is data, never executable code. A drawing, an effect and a
material have separate identities. No flattening or RGB source image is used.
"""
import numpy as np
from layers import Artwork, check, tint
from studio.ground import PENDING, layer_mask
from studio.surfaces import fingerprint


def validate_layout(layout, keys, available, library, *, used=()):
    allowed=set(keys)-{0,PENDING}
    parents={"":True}
    names=set()
    material_ids=[]
    line_ids=[]
    previous=""
    check(isinstance(layout,list) and layout,"缺少图层版式")
    for row in layout:
        name=row["name"]
        parent=row.get("parent","")
        check(isinstance(parent,str) and isinstance(name,str),"图层和父组名须为字符串")
        path=parent+"/"+name if parent else name
        kind=row["kind"]
        check(isinstance(name,str) and name and "/" not in name and len(name)<=200
              and path not in names and parent in parents,"无效或重复的层路径 "+path)
        names.add(path)
        check(not parent or previous==parent or previous.startswith(parent+"/"),"不能返回已结束的图层组 "+parent)
        previous=path
        check(type(row["label"]) is int and 0<=row["label"]<=7,"图层色标")
        check(type(row.get("visible",True)) is bool,"图层开关")
        opacity=row.get("opacity",255)
        check(type(opacity) is int and 0<=opacity<=255,"透明度无效")
        shown=parents[parent] and row.get("visible",True) and opacity>0
        if kind=="group":
            parents[path]=shown
            continue
        check(kind in ("material","ink","paper","unknown"),"未知图层用途")
        rgb=row["rgb"]
        check(isinstance(rgb,str) and len(rgb)==7 and rgb.startswith("#") and
              all(c in "abcdefABCDEF0123456789" for c in rgb[1:]),"基色无效")
        key=row.get("style")
        if key is not None:
            check(type(key) in (int,str) and key in library.fx,"缺失原生图层效果 "+path)
            check(type(key) is not int or not getattr(library,'templateContextChanged',False),
                  '母版样式的全局光或 ICC 与当前项目不一致 '+path)
        if kind=="material":
            i=row["code"]
            check(type(i) is int and i in allowed and key is not None,"材质样式未映射")
            material_ids.append(i)
            under=row.get("under",[])
            check(isinstance(under,list) and all(type(other) is int for other in under)
                  and len(set(under))==len(under) and set(under)<=allowed-{i},"底层引用无效")
            check(shown or not set(used).intersection([i,*under]),"有效材质被本层或祖先组隐藏 "+path)
        if kind=="ink":
            line_ids.append(row["ink"])
        if kind=="unknown":
            check(not row.get("visible",True),"诊断层须显式设为默认隐藏")
    check(sum(r["kind"]=="unknown" for r in layout)<=1,"重复的诊断层")
    check(len(material_ids)==len(allowed) and set(material_ids)==allowed,"每种材质必须有唯一归属")
    check(len(line_ids)==len(available) and set(line_ids)==set(available),"缺少或重复的原始线稿")
    check(layout[-1]["kind"]=="paper" and sum(r["kind"]=="paper" for r in layout)==1
          and not layout[-1].get("parent") and layout[-1].get("visible",True)
          and layout[-1]["rgb"].upper()=="#FFFFFF" and layout[-1].get("opacity",255)==255
          and layout[-1].get("style") is None,"纸白必须在最底层")
    # Overprinting a symbol on its carrier needs a declared, top-facing overlay.
    order={k:i for i,k in enumerate(material_ids)}
    for row in layout:
        if row["kind"]=="material":
            check(all(order[other]<order[row["code"]] for other in row.get("under",[])),"底层必须在标识下方")


def compose(library,title,dpi,materials,legend,inks,layout,provenance):
    h,w=materials.shape
    used=set(np.unique(materials))
    check(materials.dtype==np.uint8 and used<=set(legend)|{0,PENDING},"材质编码越界")
    validate_layout(layout,legend,inks,library,used=used)
    a=Artwork(library,title,w,h,dpi,"surfaces")
    a.scale=dpi/library.catalog["dpi"]
    a.meta.update(scale=a.scale,provenance=provenance,groundDigest=fingerprint(materials),
                  status="proposal",releaseReady=False)
    for row in layout:
        kind=row["kind"]
        parent=row.get("parent","")
        visible=row.get("visible",True)
        if kind=="group":
            a.add(parent,name=row["name"],label=row["label"],visible=visible,group=True,
                  opacity=row.get("opacity",255))
            continue
        source=row.get("style")
        if kind=="ink":
            mask=inks[row["ink"]]
            role="ink:"+row["ink"]
        elif kind=="material":
            mask=layer_mask(materials,row["code"],cover=row.get("under",()))
            role="material:"+str(row["code"])
        elif kind=="unknown":
            mask=(materials==PENDING).astype(np.uint8)*255
            role="diagnostic"
        else:
            mask=None
            role="paper"
        a.add(parent,source,mask=mask,name=row["name"],role=role,visible=visible,derived=True,
              opacity=row.get("opacity",255),label=row["label"],rgb=row["rgb"],
              block=tint(library,row["rgb"]) if source is None else None)
        if kind=="material":
            a.rows[-1]["under"]=row.get("under",[])
        del mask
    check(all(row["group"] or row["fx"] for row in a.rows),"存在无效果的内容层")
    return a


def standard_layout(lib, inks):
    """Use the original group colours and native style IDs with a white architecture default."""
    from studio.common import CODES,MATERIALS
    rows=[]
    def group(key,parent='',visible=True):
        name=lib.items[key]['name'] if key else '线稿'
        label=lib.items[key]['label'] if key else 6
        rows.append(dict(kind='group',name=name,parent=parent,label=label,visible=visible))
        return parent+'/'+name if parent else name
    def coat(parent,material,style,label=None):
        ref=lib.items[style]
        rows.append(dict(kind='material',code=CODES[material],name=MATERIALS[material][0],
                         parent=parent,label=label if label is not None else ref['label'],
                         rgb='#FFFFFF' if material=='building' else ref['rgb'],style=style,
                         opacity=ref['opacity']))
    def pen(parent,key,name,label,rgb,opacity):
        if key in inks:
            rows.append(dict(kind='ink',ink=key,name=name,parent=parent,label=label,
                             rgb=rgb,opacity=opacity))
    info=group(61)
    pen(info,'fire','消防车道',1,'#A64542',115)
    rows.append(dict(kind='unknown',name='待核 · 未决地面',parent=info,visible=False,
                     label=1,rgb='#F85776',opacity=185))
    arch=group(67)
    pen(arch,'floor','建筑首层',7,'#393E3B',220)
    coat(arch,'skylight',6,7)
    coat(arch,'well',7,7)
    coat(arch,'building',168)
    group(19,visible=False)
    line=group(None)
    pen(line,'structural','结构线稿',6,'#333D37',175)
    pen(line,'detail','构筑细节',6,'#303630',145)
    pen(line,'layout','铺装排版',6,'#494E48',85)
    for key in inks:
        if key not in ('structural','detail','layout','floor','fire'):
            pen(line,key,key,6,'#3D4844',170)
    wet=group(65)
    coat(wet,'wall',30)
    coat(wet,'water',301)
    planting=group(17,wet)
    coat(planting,'shrub',74)
    coat(planting,'lawn',73)
    hard=group(63)
    paving=group(15,hard)
    for key,style in [('terrace',21),('ramp',24),('hard',22)]:
        coat(paving,key,style)
    rubber=group(13,hard)
    for key,style in [('track',11),('rubber',10),('court',9)]:
        coat(rubber,key,style)
    rows.append(dict(kind='paper',name='纸白',rgb='#FFFFFF',label=0))
    return rows


def attach_profile(path,icc):
    """Tag a fresh unlabelled Photoshop export without decoding or resampling its pixels."""
    import shutil
    import struct
    import zlib
    from pathlib import Path
    from tempfile import NamedTemporaryFile
    from PIL import Image
    from verify import png_profile_matches, rgb_profile
    rgb_profile(icc)
    with Image.open(path) as im:
        check(im.format=='PNG' and im.mode=='RGB','PNG 必须为 RGB')
        if png_profile_matches(im,icc):
            return
    payload=b'ICC Profile\0\0'+zlib.compress(icc)
    block=struct.pack('>I',len(payload))+b'iCCP'+payload+struct.pack('>I',zlib.crc32(b'iCCP'+payload))
    with NamedTemporaryFile(dir=path.parent,delete=False) as out:
        temp=Path(out.name)
    try:
        with path.open('rb') as src,temp.open('wb') as out:
            header=src.read(33)
            check(len(header)==33 and header[:16]==b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR','无效 PNG 文件头')
            out.write(header)
            out.write(block)
            shutil.copyfileobj(src,out,length=1048576)
        with Image.open(temp) as im:
            check(png_profile_matches(im,icc),'ICC 写入失败')
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def export_registered(dest,root,spec,material,legend,inks,line,audit,local,load_json):
    """Reopen the native PSD and compare every mask to the proposed ground and the registered ink."""
    from studio.common import CODES, MATERIALS, write, hash_file
    from workflow import safe_name
    from layers import Library, digest
    from photoshop import host
    from verify import evaluate, registered_canvas, rgb_profile
    from project_styles import with_styles
    lib=Library()
    title=safe_name(spec.get('title','分层彩平'))
    check(title not in ('快速预览','全区正常显示'),'项目名称与验收图重名')
    if 'styleAssets' in spec:
        manifest=local(root,spec['styleAssets'])
        lib=with_styles(manifest.parent,load_json(manifest),library=lib)
    inks=dict(inks)
    if 'layout' in spec:
        layout=load_json(local(root,spec['layout']))
    else:
        defaults={0:'纸白',**{k:MATERIALS[role][0] for role,k in CODES.items() if role!='unknown'}}
        check(legend==defaults and 'structural' not in inks,'自定义材质需指定一一对应的图层版式')
        inks['structural']=line
        layout=standard_layout(lib,inks)
    proof=dict(source=audit['source'],owners=audit['owners'],samples=hash_file(dest/'observations.json'),
               inks={k:fingerprint(a) for k,a in inks.items()},legend=legend)
    art=compose(lib,title,audit['settings']['dpi'],material,legend,inks,layout,proof)
    art.meta['pngProfileSHA256']=rgb_profile(lib.icc)
    if 'veilRole' in spec:
        veil=spec['veilRole']
        check(isinstance(veil,str) and veil.startswith('ink:') and veil[4:] in inks,'淡显必须引用展示图层')
        art.meta['veilRole']=veil
    path=dest/'photoshop'
    path.mkdir()
    write(path/'版式.json',layout)
    art.save(path)
    meta=art.meta
    del art
    from win32com.client import Dispatch,GetActiveObject
    from pywintypes import com_error
    try:
        ps=GetActiveObject('Photoshop.Application')
    except com_error:
        ps=Dispatch('Photoshop.Application')
    print('Photoshop',ps.Version,flush=True)
    host(path)
    with registered_canvas(meta['width'],meta['height']):
        files=[title+'.png','快速预览.png']
        if meta.get('veilRole'):
            files.append('全区正常显示.png')
        for name in files:
            attach_profile(path/name,lib.icc)
    stats=evaluate(path,lib)
    check(meta['groundDigest']==audit['materialDigest']==fingerprint(material),'导出期间材质归属发生变化')
    count=0
    for row in meta['layers']:
        role=row['role']
        if role.startswith('material:'):
            mask=layer_mask(material,int(role.split(':')[1]),cover=row['under'])
            check(digest(mask)==row['mask'],'图层与地面归属不符')
            count+=1
        elif role.startswith('ink:'):
            check(digest(inks[role[4:]])==row['mask'],'原始线稿变化')
    check(count==len(legend)-1,'材质缺少图层')
    stats.update(groundFromRebuiltMasks=count,sourceInk=len(inks))
    write(path/'读回验收.json',stats)
    (path/'stage.psd').unlink()
