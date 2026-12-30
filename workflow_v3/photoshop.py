from master import *
from architecture_style import has_white_alternate
STATE="""(function(){var a=[app.version,app.documents.length?app.activeDocument.id:0];
for(var i=0;i<app.documents.length;i++){var d=app.documents[i];a.push([d.id,d.saved,d.layers.length,d.historyStates.length,d.activeLayer.id].join('/'))}
return a.join('|')})()"""
def export_job(p,meta):
    doc=p/(meta['name']+'.psd')
    job=dict(input=str(p/'stage.psd'),psd=str(doc),w=meta['width'],h=meta['height'],dpi=meta['dpi'],
             rows=[[r['name'],r['group'],r['visible'],bool(r['mask']),bool(r['fx']),r['role'],bool(r['pixels'])] for r in meta['layers']])
    if meta['kind']=='surfaces':
        job.update(on=str(doc.with_suffix('.png')),overview=str(p/'快速预览.png'))
        if meta.get('veilRole'):
            job.update(veilRole=meta['veilRole'],unveiled=str(p/'全区正常显示.png'))
    elif meta['kind']!='template':
        job.update(on=str(doc.with_suffix('.png')),off=str(p/'关闭效果.png'))
    if meta['kind']=='project':job['tif']=str(doc.with_suffix('.tif'))
    for k in ('psd','on','tif','off','overview','unveiled'):
        if k in job:check(not Path(job[k]).exists(),'不覆盖已有成品 '+Path(job[k]).name)
    if meta['kind']=='project' and meta.get('gates'):
        job['gate']=str(p/'关闭门头投影.png')
    if has_white_alternate(meta):
        white=p/'建筑门头白底.psd'
        check(white!=doc and not white.exists(),'白底 PSD 路径冲突 '+white.name)
        job['white']=str(white.with_suffix('.png'))
        job['whitePsd']=str(white)
    return job

def host(p):
    from win32com.client import GetActiveObject
    p=p.resolve()
    meta=read(p/'任务.json')
    job=export_job(p,meta)
    ps=GetActiveObject('Photoshop.Application')
    before=ps.DoJavaScript(STATE)
    result=ps.DoJavaScript((BASE/'export.jsx').read_text(encoding='utf8')+'\nexportPutian('+json.dumps(job,ensure_ascii=True)+');')
    same=ps.DoJavaScript(STATE)==before
    print(meta['name'],result,'原会话保持',same,flush=True)
    write(p/'PS会话.json',dict(result=result,unchanged=same))
    check(result.startswith('OK ') and same,result)
if __name__=='__main__':host(Path(sys.argv[1]))
