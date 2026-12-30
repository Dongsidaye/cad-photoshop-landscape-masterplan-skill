"""Adapt verified Studio masks without changing the source project or the panel's [LPS] identity."""
from layers import *
from studio.audit import verify
from studio.common import load
from studio.paint import shadow
from architecture_style import LEGACY, WHITE, architecture_palette
GATES=Path(os.environ.get('LANDSCAPE_GATES',BASE/'local'/'gates'))
from planting import review_for


def gates(folder,a,config):
    check(sha(GATES/'drawing.json')==config['gateRecord'],'门头记录变化')
    info=read(GATES/'drawing.json')
    masks=[]
    for r in info['masks']:
        m=load(GATES/(r['name']+'.png'))
        check(m.shape==a.empty.shape and digest(m)==r['sha'],'门头坐标或蒙版不符')
        masks.append(m)
    cast,body,ink,rim=masks
    old=load(folder/'building_shadow.png')
    arch=load(folder/'building.png')
    # The registered roof returns meet the building edge. Keep that small overlap on two height planes.
    check(not np.any((body>0)&(load(folder.parent/'target.png')==0)),'门头越界')
    check(all(not arch[y,x] and body[y,x] for x,y in (g['center'] for g in info['gates'])),'门头中心与建筑冲突')
    a.meta['roofWallJunctionPixels']=int(cv2.countNonZero(body&arch))
    check(np.array_equal(old|cast|body,shadow(arch|body,read(folder/'layers.json')['shadowSteps'])),'门头或建筑投影变化')
    check(cv2.connectedComponents(body,connectivity=4)[0]==len(info['gates'])+1==config['gateCount']+1,'门头数量')
    a.meta['gates']=info['gates']
    return masks
def project(lib,folder,name,*,architecture_mode=WHITE):
    folder=folder.resolve()
    head=read(folder.parent/'project.json')
    data=read(folder/'layers.json')
    audit=verify(folder.parent,folder)
    check(not audit['failedChecks'],'原项目关键点或通路不通过')
    w,h,dpi=[data[k] for k in ('width','height','dpi')]
    a=Artwork(lib,name,w,h,dpi,'project')
    a.meta.update(projectId=data['projectId'],revision=data['revision'],geometry=head['drawingDigest'],audit=audit,
                  inputSeal=sha(folder/'seal.json'),architectureMode=architecture_mode)
    inputs={s['id']:s for s in data['layers']}
    check(len(inputs)==len(data['layers']),'重复图层编号')
    building_rgb,arch_lines=architecture_palette(architecture_mode,lib.items,inputs)
    used=set()
    def m(key):
        s=inputs[key]
        check(s['file']==key+'.png','非标准蒙版路径')
        used.add(key)
        return load(folder/s['file'])
    def add(parent,key,source,**kwargs):
        if key in inputs:a.add(parent,source,mask=m(key),role=key,**kwargs)
    def line(parent,key,source,title,rgb,label,opacity=None,base=None):
        if key not in inputs:return
        q=inputs[key]
        a.add(parent,source,mask=m(key),role=key,name=title,label=label,rgb=base or q['hex'],
              opacity=opacity if opacity is not None else round(q['opacity']*2.55+1e-6),
              block=tint(lib,rgb),derived=True)
    def slot(parent,source):
        a.add(parent,source,role='预留',mask=a.empty,visible=False)
    # Families and exceptions come from the named PSD, including the blue wall within the yellow group.
    anno=a.add('',61,group=True)
    line(anno,'fire',308,'消防车道',lib.items[308]['rgb'],lib.items[308]['label'],255)
    add(anno,'site',56)
    arch=a.add('',67,group=True)
    config=review_for(head)
    if config:
        cast,body,ink,rim=gates(folder,a,config)
        a.add(arch,300,mask=rim,role='gate_rim',name='门头外轮廓',rgb='#202727',opacity=235,block=tint(lib,'#898989'),derived=True)
        a.add(arch,300,mask=ink,role='gate_ink',name='门扇与柱脚线稿',rgb='#555C54',opacity=130,block=tint(lib,'#AFAFAF'),derived=True)
    for key,title in [('outline','建筑轮廓'),('floor','建筑首层')]:
        rgb,opacity=arch_lines[key]
        line(arch,key,300,title,rgb,7,opacity)
    if config:
        if architecture_mode==LEGACY:
            a.add(arch,168,mask=body|load(folder/'building.png'),role='white',name='白底方案 · 建筑与门头',
                  rgb='#FFFFFF',visible=False,derived=True)
        a.add(arch,168,mask=body,role='gate',name='门头填充',rgb=building_rgb,derived=True)
    add(arch,'building',168,rgb=building_rgb,derived=architecture_mode==WHITE)
    if config:
        a.add(arch,261,mask=cast,role='gate_cast',name='门头投影',rgb=lib.items[168]['rgb'],block=tint(lib,'#000000'),derived=True)
    line(arch,'building_shadow',261,'建筑投影','#000000',lib.items[261]['label'],lib.items[261]['opacity'],lib.items[168]['rgb'])
    add(arch,'skylight',6,name='采光天窗',label=7,derived=True)
    add(arch,'well',7,name='采光井',label=7,derived=True)
    slot(arch,296)
    trees=a.add('',19,group=True)
    for i in (40,43,39,44,48,45,41,14):slot(trees,i)
    drafting=a.add('',name='线稿',group=True,label=6,derived=True)
    line(drafting,'sport_lines',299,'运动场标线','#FFFFFF',6)
    line(drafting,'structure',299,'地面与墙体线稿','#F2F2F2',6,125)
    line(drafting,'detail',299,'构筑细节','#FFFFFF',6,108)
    line(drafting,'terrain',299,'等高线','#F3F6DE',6,88)
    water=a.add('',65,group=True)
    slot(water,59)
    add(water,'wall',30)
    slot(water,301)
    slot(water,303)
    # Forecourt and cascade share all three active effects. Use them without guessing location.
    check(lib.items[301]['effects']==lib.items[303]['effects'],'前后场水景样式不一致')
    add(water,'water',301,name='水体',derived=True)
    green=a.add(water,17,group=True)
    slot(green,75)
    add(green,'shrub',74)
    slot(green,3)
    add(green,'lawn',73)
    slot(green,5)
    hard=a.add('',63,group=True)
    paving=a.add(hard,15,group=True)
    add(paving,'layout',37)
    line(paving,'joints',299,'铺装纹理 · CAD 填充','#FFFFFF',5)
    panels=[k for k,s in inputs.items() if s['kind']=='appearance']
    if panels:
        group=a.add(paving,name='铺装跳色',group=True,label=5,derived=True)
        for key in panels:
            _,family,tone=inputs[key]['name'].split(' · ',2)
            check(tone in ('深','浅'),'铺装没有明确深浅 '+key)
            source=24 if tone=='深' else 7
            add(group,key,source,name=lib.items[source]['name']+' · '+family.replace('/','／')+' · '+key[5:],derived=True)
    slot(paving,26)
    add(paving,'terrace',21,name='暖色铺装 · 平台与外廊',derived=True)
    add(paving,'ramp',24,name='深灰铺装 · 坡道',derived=True)
    add(paving,'hard',22)
    for i in (7,6,25,35):slot(paving,i)
    rubber=a.add(hard,13,group=True)
    slot(rubber,12)
    add(rubber,'track',11,name='橙黄 · 跑道',derived=True)
    add(rubber,'rubber',10,name='浅绿 · 塑胶场地',derived=True)
    add(rubber,'court',9,name='深绿 · 羽毛球场',derived=True)
    line(hard,'unknown',None,'未决地面','#E3DDD1',0,base='#FFFFFF')
    a.add('',4,role='底纸')
    check(used==set(inputs),'未映射输入 '+str(set(inputs)-used))
    check(all(r['fx'] for r in a.rows if not r['group'] and r['role']!='底纸'),'业务层缺少原生效果')
    a.meta['roles']=list(inputs)
    return a
