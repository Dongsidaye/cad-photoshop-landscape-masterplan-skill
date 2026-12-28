"""Independent read-back of native Photoshop PSD, not a check of the JSX return value alone."""
from layers import *
from PIL import Image
from studio.common import load

def check_block(native,expected,path):
    check(bool(native)==bool(expected),path+' 缺失或多余的效果')
    if expected is None:return
    check(native.data.version==0 and native.data[b'masterFXSwitch'],path+' 样式总开关')
    # PS rewrites the parent scale from the document DPI. Compare every active effect
    # including its pattern phase, blend options, contour and global-light switch.
    check(summary(native)==summary(expected),path+' 效果参数')
    for (ka,a),(kb,b) in zip(fx_items(native),fx_items(expected),strict=True):
        check(ka==kb,path+' 效果类型')
        if ka==b'SoFi':
            a=copy.deepcopy(a)
            for k in RGB:
                check(abs(float(a[b'Clr '][k])-float(b[b'Clr '][k]))<.0001,path+' 叠加色')
                a[b'Clr '][k].value=b[b'Clr '][k].value
        check(a.tobytes()==b.tobytes(),path+' 效果描述符 '+str(ka))
def check_document(ps,meta,lib,folder=None):
    c=lib.catalog
    check(meta['master']==c['sha256'],'参考版本不匹配')
    check(ps.size==(meta['width'],meta['height']) and ps.has_preview() and ps.depth==8 and ps.color_mode==ColorMode.RGB,'PSD 画布')
    dpi=ps.image_resources.get_data(Resource.RESOLUTION_INFO)
    check(all(abs(x/65536-meta['dpi'])<.0001 for x in (dpi.horizontal,dpi.vertical)),'分辨率')
    check(ps.image_resources.get_data(Resource.ICC_PROFILE)==lib.icc,'色彩配置')
    check([ps.image_resources.get_data(k) for k in LIGHT]==[c['angle'],c['altitude']],'全局光')
    pats=ps.tagged_blocks[PAT].data
    hashes={t.pattern_id:hashlib.sha256(t.tobytes()).hexdigest() for t in pats}
    sources={v['id']:v['sha256'] for v in c['patterns']}
    check(len(hashes)==len(pats) and sorted(hashes)==meta['patterns'] and all(sources.get(k)==v for k,v in hashes.items()),'图案丢失或内容变化')
    rows=meta['layers']
    if meta['kind']=='template':
        check([r['source'] for r in rows]==list(lib.items),'母版 ID 或顺序不一致')
        for r in rows:
            original=lib.items[r['source']]
            check(all(r[k]==original[k] for k in ('path','label','visible','opacity','blend','rgb')),'母版原位错误')
            extra=bool(meta.get('enhanced') and not original['group'] and not original['fx'] and r['source']!=4)
            check(r['fx']==(['颜色叠加'] if extra else original['fx']) and r['derived']==extra,'模板效果分类错误')
    if meta['kind']=='project':
        check(folder is not None and sha(folder/'seal.json')==meta['inputSeal'],'项目版本或校验文件变化')
        specs=read(folder/'layers.json')
        check((specs['projectId'],specs['revision'])==(meta['projectId'],meta['revision']),'输入版本错配')
        keys=[q['id'] for q in specs['layers']]
        check(sorted(r['role'] for r in rows if r['role'] in keys)==sorted(keys),'未能一一映射源图层')
    else:keys=[]
    check(len({r['id'] for r in rows})==len(rows),'重复 ID')
    for (l,path),r in zip(tree(ps),rows,strict=True):
        check(path==r['path'] and l.layer_id==r['id'] and l.is_group()==r['group'],path+' 名称、层级、顺序或 ID')
        check(int(l.tagged_blocks.get_data(LABEL,0))==r['label'],path+' 标签颜色')
        check(l.visible==r['visible'] and l.opacity==r['opacity'] and l.fill_opacity==255 and
              l.blend_mode.name==r['blend'] and not l.clipping,path+' 可见性、混合或透明度')
        check(l.has_mask()==bool(r['mask']) and not l.has_vector_mask(),path+' 蒙版状态')
        if not l.is_group():
            check(l.kind=='solidcolorfill' and rgb_hex(l.data)==r['rgb'],path+' 填充色')
        if r['mask']:
            mask=mask_of(l,ps.size)
            check(digest(mask)==r['mask'] and cv2.countNonZero(mask)==r['pixels'],path+' 蒙版位置或内容')
            if r['role'] in keys:
                check(np.array_equal(mask,load(folder/(r['role']+'.png'))),path+' 原项目蒙版不符')
            if meta['kind']=='project':check(bool(r['fx']),path+' 无效果')
        block=l.tagged_blocks.get(FX)
        check(summary(block)==r['effects'] and (block is None or l.effects.enabled),path+' 效果不符或未启用')
        if r['source'] in lib.fx:
            check_block(block,style(lib,r['source'],meta['scale']),path)
        elif r['fx']:
            check(r['fx']==['颜色叠加'],path+' 衍生效果不符')
            check_block(block,tint(lib,r['effects'][0]['color']),path)
        else:check(block is None,path+' 未知效果')
    return dict(groups=sum(r['group'] for r in rows),layers=sum(not r['group'] for r in rows),
                masks=sum(bool(r['mask']) for r in rows),styled=sum(bool(r['fx']) for r in rows),
                effects=sum(len(r['fx']) for r in rows),sourceMasks=len(keys),patterns=len(hashes),
                visibleStyled=sum(bool(r['fx'] and r['visible'] and r['pixels']) for r in rows),
                visibleEffects=sum(len(r['fx']) for r in rows if r['visible'] and r['pixels']))

def pixels(path,size):
    with Image.open(path) as im:
        check(im.size==size and im.mode in ('RGB','RGBA') and (im.mode=='RGB' or im.getextrema()[3]==(255,255)),path.name+' 画布或通道')
        return np.asarray(im.convert('RGB'))
def changes(a,b):
    check(a.shape==b.shape,'画幅不一致')
    return np.any(a!=b,axis=2)
def evaluate(p,lib,folder=None):
    m=read(p/'任务.json')
    session=read(p/'PS会话.json')
    check(session['unchanged'] and session['result'].startswith('OK '),'Photoshop 会话未验收')
    doc=p/(m['name']+'.psd')
    ps=PSDImage.open(doc)
    stats=check_document(ps,m,lib,folder)
    stats.update(name=m['name'],photoshop=session['result'],size=list(ps.size),master=m['master'])
    image=np.array(ps.topil(apply_icc=False))
    files=[doc]
    if m['kind']=='template':
        check(np.all(image==255),'模板含原项目残像')
    else:
        png=doc.with_suffix('.png')
        off=p/'关闭效果.png'
        files.extend([png,off])
        delta=changes(image,pixels(off,ps.size))
        stats['changed']=int(delta.sum())
        stats['pngDifference']=int(changes(image,pixels(png,ps.size)).sum())
        check(stats['changed'] and not stats['pngDifference'],'特效未生效或 PNG 与 PSD 不一致')
        if m['kind']=='project':
            tif=doc.with_suffix('.tif')
            files.append(tif)
            with Image.open(tif) as t:
                check(t.info.get('icc_profile')==lib.icc and t.mode=='RGB','TIFF 色彩配置')
                check(len(t.info.get('dpi',()))==2 and all(abs(v-m['dpi'])<.002 for v in t.info['dpi']),'TIFF 分辨率')
            stats['tiffDifference']=int(changes(image,pixels(tif,ps.size)).sum())
            check(not stats['tiffDifference'],'TIFF 与 PSD 不一致')
            stats['pendingObjects']=m['audit']['pendingObjects']
            stats['unknownPixels']=m['audit']['unknownPixels']
            stats['sourceChecks']=m['audit']['checks']
            if m.get('gates'):
                whites=p/'建筑门头白底.png'
                white_doc=p/'建筑门头白底.psd'
                casts=p/'关闭门头投影.png'
                files.extend([whites,white_doc,casts])
                white=pixels(whites,ps.size)
                white_rows=[r for r in m['layers'] if r['role']=='white']
                check(len(white_rows)==1 and not white_rows[0]['visible'],'白底图层须唯一且在主 PSD 中关闭')
                white_meta={**m,'layers':[dict(r,visible=True) if r['role']=='white' else r for r in m['layers']]}
                white_ps=PSDImage.open(white_doc)
                check_document(white_ps,white_meta,lib,folder)
                stats['whitePsdDifference']=int(changes(np.array(white_ps.topil(apply_icc=False)),white).sum())
                check(not stats['whitePsdDifference'],'白底 PSD 合成与白底 PNG 不一致')
                changed=changes(image,white)
                cast=changes(image,pixels(casts,ps.size))
                def role_mask(role):
                    l=next(l for (l,_),r in zip(tree(ps),m['layers']) if r['role']==role)
                    return mask_of(l,ps.size)>0
                check(not np.any(cast&~role_mask('gate_cast')) and not np.any(changed&~role_mask('white')),'门头投影或白底越界')
                check(np.array_equal(role_mask('white'),role_mask('gate')|role_mask('building')),'白底缺失')
                stats['gates']=[]
                for g in m['gates']:
                    x,y,u,b=g['bounds']
                    v=int(cast[max(y-32,0):b,max(x-32,0):u].sum())
                    w=int(np.all(white[y:b,x:u]==255,axis=2).sum())
                    check(v and w and changed[y:b,x:u].any(),g['block']+' 门头投影或白底未生效')
                    stats['gates'].append(dict(block=g['block'],shadowPixels=v,whitePixels=w))
                stats['gateShadowPixels']=int(cast.sum())
                stats['gateCount']=len(stats['gates'])
        if m['kind']=='swatches':
            hits={}
            for sample in m['swatches']:
                x,y,u,b=sample['box']
                hits[sample['source']]=int(delta[y:b,x:u].sum())
                delta[y:b,x:u]=False
            check(set(hits)==set(lib.fx) and min(hits.values())>0 and not delta.any(),'色板试片无变化或效果超出样格 '+str(hits))
            stats['swatchChanges']=hits
    stats['files']={f.name:sha(f) for f in files}
    return stats
if __name__=='__main__':
    p=Path(sys.argv[1])
    s=evaluate(p,Library(),Path(sys.argv[2]) if len(sys.argv)>2 else None)
    print(json.dumps(s,ensure_ascii=False,indent=2))
