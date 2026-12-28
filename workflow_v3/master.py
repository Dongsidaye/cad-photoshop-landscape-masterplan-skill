"""Extract the Putian style library. Read layer records and sparse raw rows only, never render the original."""
import os,sys,json,hashlib,io,logging
from pathlib import Path
BASE=Path(__file__).resolve().parent
import numpy as np
from PIL import ImageCms
from psd_tools import PSDImage
from psd_tools.constants import Tag,Resource,Compression
from psd_tools.compression import rle
from psd_tools.psd.tagged_blocks import TaggedBlock
from psd_tools.psd.patterns import Patterns
logging.getLogger('psd_tools').setLevel(logging.ERROR)
LIB=Path(os.environ.get('LANDSCAPE_STYLE_LIBRARY', BASE/'莆田标准'))
FX=Tag.OBJECT_BASED_EFFECTS_LAYER_INFO
PAT=Tag.PATTERNS1
LABEL=Tag.SHEET_COLOR_SETTING
LIGHT=(Resource.GLOBAL_ANGLE,Resource.GLOBAL_ALTITUDE)
REFERENCE_DIGEST='1ac18ae2ec77f13420a06d8be0507e308ee1baadf886bbaaf003f93c48dc295c'
CATALOG_DIGEST='3dd7038746261aa5bfed4be7c44e85f22148b2a4c02a24fb24f51d474eb49fae'
RGB=(b'Rd  ',b'Grn ',b'Bl  ')
FX_NAMES={b'DrSh':'投影',b'IrSh':'内阴影',b'FrFX':'描边',b'OrGl':'外发光',b'IrGl':'内发光',b'patternFill':'图案叠加',b'SoFi':'颜色叠加',b'ebbl':'斜面和浮雕'}
def check(ok,message):
    if not ok:raise ValueError(message)
def read(path):return json.loads(path.read_text(encoding='utf-8-sig'))
def write(path,data):
    with path.open('x',encoding='utf8') as f:json.dump(data,f,ensure_ascii=False,indent=2)
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def tree(group,parents=()):
    for l in reversed(list(group)):
        path=(*parents,l.name)
        yield l,'/'.join(path)
        if l.is_group():yield from tree(l,path)
def fx_items(block):
    if block is None:return
    for key,seq in block.data.items():
        for obj in (seq if type(seq).__name__=='List' else [seq]):
            if hasattr(obj,'get') and obj.get(b'enab',False):
                check(key in FX_NAMES,'未定义的母版效果 '+str(key))
                yield key,obj
def rgb_hex(c):return '#'+bytes(round(float(c[k])) for k in RGB).hex().upper()
def summary(block):
    out=[]
    for key,o in fx_items(block):
        item={'name':FX_NAMES[key]}
        for k,field in [(b'Opct','opacity'),(b'Scl ','scale'),(b'Dstn','distance'),(b'Sz  ','stroke'),(b'blur','size'),(b'lagl','angle')]:
            if k in o:item[field]=round(float(o[k]),4)
        if b'Md  ' in o:item['blend']=o[b'Md  '].enum.decode('ascii')
        if b'uglg' in o:item['global']=bool(o[b'uglg'])
        if b'Clr ' in o:item['color']=rgb_hex(o[b'Clr '])
        if b'Ptrn' in o:
            ptr=o[b'Ptrn']
            item['pattern']=ptr[b'Idnt'].value.rstrip('\x00')
            item['texture']=ptr[b'Nm  '].value.rstrip('\x00')
        out.append(item)
    return out
def sample(l):
    """Most frequent high-alpha RGB on 384 evenly spaced rows. Ignore transparent padding."""
    w,h=l.size
    if not w or not h:return None,0,0
    rows=np.unique(np.linspace(0,h-1,min(h,384),dtype=int))
    def plane(i):
        ch=next((c for spec,c in zip(l._record.channel_info,l._channels) if int(spec.id)==i),None)
        if ch is None:
            check(i==-1,'missing RGB')
            return np.full((len(rows),w),255,np.uint8)
        if ch.compression==Compression.RLE:
            offsets=np.r_[0,np.cumsum(np.frombuffer(ch.data,'>u2',count=h),dtype=np.int64)]+2*h
            return np.frombuffer(b''.join(rle.decode(ch.data[offsets[r]:offsets[r+1]],w) for r in rows),np.uint8).reshape(-1,w)
        return np.frombuffer(ch.get_data(w,h,8,1),np.uint8).reshape(h,w)[rows]
    alpha=plane(-1)
    if not alpha.any():return None,0,0
    keep=alpha>=min(240,int(alpha.max()))
    value=plane(0)[keep].astype('uint32')
    for i in [1,2]:value=(value<<8)|plane(i)[keep]
    v,n=np.unique(value,return_counts=True)
    return '#%06X'%int(v[n.argmax()]),len(value),round(float(n.max()/len(value)),4)
def extract(src,dest):
    before=sha(src)
    check(before==REFERENCE_DIGEST,'原 PSD 版本变化，请另建库并重新核对图层 ID')
    p=PSDImage.open(src)
    check(p.depth==8 and int(p.color_mode)==3 and p.size==(14033,9925),'不是指定莆田 RGB 母版')
    dest.mkdir(parents=True,exist_ok=False)
    assets=dest/'assets'
    assets.mkdir()
    icc=p.image_resources.get_data(Resource.ICC_PROFILE)
    (assets/'profile.icc').write_bytes(icc)
    profile=ImageCms.getProfileName(ImageCms.ImageCmsProfile(io.BytesIO(icc))).strip()
    catalog=dict(name=src.name,sha256=before,width=p.width,height=p.height,profile=profile,
                 dpi=p.image_resources.get_data(Resource.RESOLUTION_INFO).horizontal/65536,
                 angle=int(p.image_resources.get_data(LIGHT[0])),altitude=int(p.image_resources.get_data(LIGHT[1])),
                 patterns=[],layers=[],assets={})
    pats=p.tagged_blocks[PAT].data
    (assets/'patterns.bin').write_bytes(pats.tobytes())
    for t in pats:
        catalog['patterns'].append(dict(id=t.pattern_id,name=t.name.rstrip('\x00'),size=t.point,sha256=hashlib.sha256(t.tobytes()).hexdigest()))
    for l,path in tree(p):
        block=l.tagged_blocks.get(FX)
        effects=summary(block)
        if block:
            check(l.effects.enabled and effects,'关闭或空效果 '+path)
            (assets/f'{l.layer_id}.bin').write_bytes(block.tobytes())
        rgb,n,pct=(None,0,0) if l.is_group() else sample(l)
        item=dict(id=l.layer_id,path=path,name=l.name,group=l.is_group(),label=int(l.tagged_blocks.get_data(LABEL,0)),
                  visible=l.visible,opacity=l.opacity,fill=l.fill_opacity,blend=l.blend_mode.name,rgb=rgb,
                  samples=n,modeShare=pct,fx=[e['name'] for e in effects],effects=effects)
        catalog['layers'].append(item)
        print(l.layer_id,path,rgb,pct,','.join(item['fx']),flush=True)
    check(before==sha(src),'母版读取过程中发生变化')
    catalog['assets']={x.name:sha(x) for x in sorted(assets.iterdir())}
    write(dest/'母版清单.json',catalog)
    print(profile,before,len(catalog['layers']),len(catalog['patterns']))
class Library:
    def __init__(self,root=LIB):
        check((root/'母版清单.json').is_file(),'缺少本地母版库，请设置 LANDSCAPE_STYLE_LIBRARY，或用 master.py 提取')
        check(sha(root/'母版清单.json')==CATALOG_DIGEST,'莆田标准库清单版本不符')
        self.catalog=c=read(root/'母版清单.json')
        check(c['sha256']==REFERENCE_DIGEST,'非指定母版')
        assets=root/'assets'
        self.items={r['id']:r for r in c['layers']}
        for name,digest in c['assets'].items():
            check(sha(assets/name)==digest,'样式资源变化 '+name)
        self.icc=(assets/'profile.icc').read_bytes()
        self.patterns=Patterns.frombytes((assets/'patterns.bin').read_bytes())
        self.fx={i:TaggedBlock.frombytes((assets/f'{i}.bin').read_bytes()) for i,r in self.items.items() if r['fx']}
        check(len(self.items)==len(c['layers']) and len(self.patterns)==14,'母版清单不全')
        for i,b in self.fx.items():check(summary(b)==self.items[i]['effects'],'样式与清单不一致 '+str(i))
if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='从本地授权的指定 PSD 创建母版效果库')
    parser.add_argument('source',type=Path)
    extract(parser.parse_args().source,LIB)
