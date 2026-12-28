"""Create Photoshop-native fill layers with independent masks and embedded Putian effects."""
from master import *
import struct,zlib,copy
import cv2
from psd_tools.api.layers import PixelLayer,Group
from psd_tools.constants import BlendMode,ChannelID,ColorMode,SheetColorType
from psd_tools.psd import PSD
from psd_tools.psd.header import FileHeader
from psd_tools.psd.image_data import ImageData
from psd_tools.psd.image_resources import ImageResource,ImageResources,ResoulutionInfo,Integer
from psd_tools.psd.layer_and_mask import ChannelData,ChannelDataList,ChannelInfo,LayerRecord
from psd_tools.psd.descriptor import Descriptor,Double
def _solid_rows(width, value):
    runs, remainder = divmod(width, 128)
    row = bytes((129, value)) * runs
    if remainder:
        control = 0 if remainder == 1 else 257 - remainder
        row += bytes((control, value))
    return row



cv2.setNumThreads(2)

def digest(m):return hashlib.sha256(np.ascontiguousarray(m)).hexdigest()
def color(hexcode):
    return Descriptor(classID=b'RGBC',items={k:Double(float(v)) for k,v in zip(RGB,bytes.fromhex(hexcode[1:]),strict=True)})
def tint(lib,rgb):
    # Native, adjustable colour override for drafting layers without a material style.
    # lfx2 must keep Photoshop's version 0, including the native descriptor headers.
    block=copy.deepcopy(lib.fx[22])
    del block.data[b'patternFill']
    block.data[b'numModifyingFX'].value=1
    overlay=block.data[b'SoFi']
    for k,v in zip(RGB,bytes.fromhex(rgb[1:]),strict=True):
        overlay[b'Clr '][k].value=float(v)
    overlay[b'Opct'].value=100.
    return block
def style(lib,source,scale):
    block=copy.deepcopy(lib.fx[source])
    if scale!=1:
        # Photoshop stores distances in canvas pixels. Keep the texture scale and blend unchanged.
        for _,o in fx_items(block):
            for k in (b'blur',b'Dstn',b'Sz  ',b'softness'):
                if k in o and float(o[k])>0:o[k].value=float(max(1,round(float(o[k])*scale)))
    return block
def canvas(lib,w,h,dpi):
    check(0<w<=30000 and 0<h<=30000 and 1<=dpi<=9600,'画布超出 PSD 范围')
    header=FileHeader(channels=3,width=w,height=h,depth=8,color_mode=ColorMode.RGB)
    row=_solid_rows(w,255)
    composite=ImageData(Compression.RLE,struct.pack('>H',len(row))*(3*h)+row*(3*h))
    res=ImageResources.new()
    res[Resource.VERSION_INFO].data.has_composite=False
    d=round(dpi*65536)
    for k,v in [(Resource.RESOLUTION_INFO,ResoulutionInfo(d,1,1,d,1,1)),(Resource.ICC_PROFILE,lib.icc),
                (LIGHT[0],Integer(lib.catalog['angle'])),(LIGHT[1],Integer(lib.catalog['altitude']))]:
        res[k]=ImageResource(key=k,data=v)
    return PSDImage(PSD(header=header,image_data=composite,image_resources=res))
def solid(parent,r,mask,block):
    rec=LayerRecord(opacity=r['opacity'],channel_info=[])
    rec.flags.pixel_data_irrelevant=True
    channels=ChannelDataList()
    for i in (-1,0,1,2):
        rec.channel_info.append(ChannelInfo(id=ChannelID(i),length=2))
        channels.append(ChannelData(Compression.RAW,b''))
    l=PixelLayer(parent,rec,channels)
    l.name=r['name']
    l.tagged_blocks.set_data(Tag.SOLID_COLOR_SHEET_SETTING,items={b'Clr ':color(r['rgb'])},classID=b'solidColorLayer')
    if block:l.tagged_blocks[FX]=block
    parent.append(l)
    if mask is not None:
        x,y,w,h=cv2.boundingRect(mask)
        w,h=max(1,w),max(1,h)
        ch=ChannelData(Compression.ZIP,zlib.compress(np.ascontiguousarray(mask[y:y+h,x:x+w]),2))
        l._add_mask(ch,w,h,y,x)
    return l
def mask_of(l,size):
    check(l.has_mask() and not l.has_vector_mask() and not l.mask.disabled,l.name+' 蒙版不可用')
    d=l.mask.data
    check(d.background_color==0 and not d.flags.invert_mask and not d.flags.user_mask_from_render,l.name+' 蒙版底色')
    p=d.parameters
    check(not p or (p.user_mask_density in (None,255) and p.user_mask_feather in (None,0)),l.name+' 蒙版浓度')
    x,y,r,b=l.mask.bbox
    check(0<=x<r<=size[0] and 0<=y<b<=size[1],'蒙版位置')
    m=np.zeros(size[::-1],np.uint8)
    m[y:b,x:r]=np.asarray(l.mask.topil(real=False))
    return m

class Artwork:
    """Rows follow the Layers panel from top to bottom. A source ID never depends on its display name."""
    def __init__(self,lib,name,w,h,dpi,kind):
        self.lib,self.kind=lib,kind
        self.doc=canvas(lib,w,h,dpi)
        self.scale=dpi/lib.catalog['dpi'] if kind=='project' else 1.
        self.empty=np.zeros((h,w),np.uint8)
        self.blank=digest(self.empty)
        self.rows=[]
        self.parents={'':self.doc}
        self.meta=dict(name=name,kind=kind,width=w,height=h,dpi=dpi,layers=self.rows,
                       master=lib.catalog['sha256'],scale=self.scale)
    def add(self,parent,source=None,*,role='',mask=None,name=None,label=None,rgb=None,opacity=None,
            visible=True,group=False,block=None,blend='NORMAL',derived=False):
        origin=self.lib.items.get(source,{})
        name=name or origin['name']
        path=parent+'/'+name if parent else name
        check(parent in self.parents and '/' not in name and len(name)<=200,'图层路径错误 '+path)
        idx=1000+len(self.rows)
        if label is None:label=origin['label']
        if opacity is None:opacity=origin.get('opacity',255)
        if group:blend='PASS_THROUGH'
        r=dict(id=idx,path=path,name=name,group=group,label=label,visible=visible,opacity=opacity,blend=blend,
               rgb=None if group else (rgb or origin['rgb']),source=source,role=role,pixels=0,
               derived=derived,fx=[],effects=[],mask=None)
        dest=self.parents[parent]
        if group:
            check(path not in self.parents,'组名冲突')
            l=Group.new(dest,name=name,open_folder=visible and name not in ('乔木','入户门头','铺装跳色'))
            l._record.name='Folder '+str(idx)
            self.parents[path]=l
        else:
            if mask is not None:
                check(mask.shape==self.empty.shape and mask.dtype==np.uint8,path+' 蒙版尺寸或位深')
                r.update(pixels=int(cv2.countNonZero(mask)),mask=self.blank if mask is self.empty else digest(mask))
            if block is None and source in self.lib.fx:block=style(self.lib,source,self.scale)
            if block is not None:
                check(block.data.version==0 and block.data.data_version==16,path+' 效果格式不兼容 Photoshop')
                r['effects']=summary(block)
                r['fx']=[k['name'] for k in r['effects']]
            l=solid(dest,r,mask,block)
        l.blend_mode=BlendMode[blend]
        l.opacity=opacity
        l.visible=visible
        l.tagged_blocks.set_data(Tag.LAYER_ID,idx)
        l.tagged_blocks.set_data(LABEL,SheetColorType(label))
        self.rows.append(r)
        return path
    def save(self,dest):
        # Reverse siblings only after all groups are populated. Never reverse a flattened tree.
        for g in self.parents.values():g._layers.reverse()
        self.doc._update_record()
        ids={e['pattern'] for r in self.rows for e in r['effects'] if 'pattern' in e}
        pats=[t for t in self.lib.patterns if t.pattern_id in ids]
        check(len(pats)==len(ids),'图案资源缺失')
        self.meta['patterns']=sorted(ids)
        self.doc.tagged_blocks[PAT]=TaggedBlock(key=PAT,data=Patterns(pats))
        check([p for _,p in tree(self.doc)]==[r['path'] for r in self.rows],'图层排序')
        with (dest/'stage.psd').open('xb') as f:self.doc._record.write(f)
        write(dest/'任务.json',self.meta)
def template(lib,enhanced=False):
    a=Artwork(lib,'莆田标准全效果模板' if enhanced else '莆田标准空白模板',3600,2546,600,'template')
    a.meta['enhanced']=enhanced
    for r in lib.catalog['layers']:
        extra=enhanced and not r['group'] and r['id']!=4 and not r['fx']
        # A multiply layer sampled on its white paper cannot show the north arrow or scale.
        # Mask the ink itself when using the enhanced template.
        overlay=('#000000' if r['id'] in (69,70) else r['rgb']) if extra else None
        a.add(r['path'].rpartition('/')[0],r['id'],group=r['group'],visible=r['visible'],blend=r['blend'],
              mask=None if r['group'] or r['id']==4 else a.empty,role='补配叠色' if extra else '母版原位',
              block=tint(lib,overlay) if extra else None,derived=extra)
    return a
