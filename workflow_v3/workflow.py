"""One-way native PSD export. Never writes to Studio's revision folder or the reference PSD."""
from projects import BASE, Library, Path, check, sha, read, write, project, template
from verify import evaluate
from studio.project import version
from continuity import prepare, build_cad
from swatches import swatches
from architecture_style import MODES, WHITE, has_white_alternate
import viewer
import re, argparse, datetime, shutil, os
from tempfile import TemporaryDirectory
from pathlib import PureWindowsPath

def existing(path):
    src=path.resolve(strict=True)
    if src.is_file():
        check(src.name in ('project.json','studio.json','layers.json'),'请选择 project.json 或版本目录内的 layers.json 或 studio.json')
        src=src.parent
    if (src/'project.json').is_file():src=version(src)
    check((src/'seal.json').is_file() and (src.parent/'project.json').is_file(),'缺少完整对象工坊项目或版本')
    return src
def safe_name(title):
    check(isinstance(title,str) and 0<len(title)<=100 and not re.search(r'[<>:"/\\|?*\x00-\x1f]',title)
          and title==title.strip(' .'),'项目名无法作为本地文件名')
    reserved=os.path.isreserved(title) if hasattr(os.path,'isreserved') else PureWindowsPath(title).is_reserved()
    check(not reserved and title.lower() not in ('stage','关闭效果','关闭门头投影','建筑门头白底'),'与系统或校验文件重名')
    return title
def choose():
    import tkinter as tk
    from tkinter import filedialog
    app=tk.Tk();app.withdraw();app.attributes('-topmost',True)
    try:
        f=filedialog.askopenfilename(title="莆田标准出图 · 选择对象工坊项目或图纸",
             filetypes=[('项目与图纸','project.json studio.json layers.json *.dwg *.dxf')])
    finally:app.destroy()
    return Path(f) if f else None
def export_copy(src,dst):
    with src.open('rb') as a,dst.open('xb') as b:shutil.copyfileobj(a,b,1024*1024)
    check(sha(src)==sha(dst),'复制校验失败 '+src.name)

def publish(out,lib,jobs):
    """Validate all jobs before publishing the first PSD."""
    verified=[]
    for p,folder in jobs:
        m=read(p/'任务.json')
        safe_name(m['name'])
        stats=evaluate(p,lib,folder)
        if (p/'对象工坊').is_dir():
            check(folder is not None and folder.parent==p/'对象工坊','衍生项目目录不一致')
        verified.append((p,m,stats,folder))
        print(m['name'],'已复核',stats['styled'],'个样式层',stats['effects'],'项效果',flush=True)
    out.mkdir(parents=True,exist_ok=False)
    for p,m,stats,folder in verified:
        dest=out/m['name'];dest.mkdir()
        for f,digest in stats['files'].items():
            export_copy(p/f,dest/f)
            check(sha(dest/f)==digest,'导出时文件变化')
        export_copy(p/'任务.json',dest/'图层清单.json')
        export_copy(p/'PS会话.json',dest/'PS会话.json')
        if (p/'对象工坊').is_dir():
            shutil.copytree(folder.parent,dest/'对象工坊')
            from studio.audit import verify
            derived=dest/'对象工坊'/folder.name
            check(sha(derived/'seal.json')==m['inputSeal'] and
                  not verify(derived.parent,derived)['failedChecks'],'衍生项目复制失败')
        write(dest/'读回验收.json',stats)
    write(out/'莆田图层标准.json',lib.catalog)
    make_view(out,lib)
    print('输出目录',out,flush=True)
    return out

def make_view(out,lib):
    results=[]
    for index in sorted(out.glob('*/图层清单.json')):
        dest=index.parent
        m=read(index)
        if m['kind']=='template':continue
        stats=read(dest/'读回验收.json')
        check(m['master']==lib.catalog['sha256'] and m['name']==stats['name']==dest.name,'图层清单版本不一致')
        for file,h in stats['files'].items():
            check((dest/file).resolve().parent==dest.resolve() and sha(dest/file)==h,'成品与验收记录不一致 '+file)
        r={k:m[k] for k in ('name','width','height','kind','layers','swatches') if k in m}
        r.update({k:stats[k] for k in ('changed','visibleStyled','visibleEffects','pendingObjects') if k in stats})
        r.update(on=str(dest/(m['name']+'.png')),off=str(dest/'关闭效果.png'))
        if has_white_alternate(m):r['white']=str(dest/'建筑门头白底.png')
        results.append(r)
    catalog=dict(lib.catalog)
    preview=BASE/'母版合成核对.png'
    if preview.exists():catalog['preview']=str(preview)
    if results:viewer.build(out,catalog,sorted(results,key=lambda x:x['kind']=='swatches'))

def main():
    ap=argparse.ArgumentParser(description="莆田标准 · 对象工坊项目、DWG 或 DXF 转 Photoshop 分层效果稿")
    ap.add_argument('source',type=Path,nargs='?')
    ap.add_argument('--out',type=Path,help='新建成果目录，已有目录不写入')
    ap.add_argument('--name',help='自定义项目文件名')
    ap.add_argument('--frame',default='0000-tukuang',help='直接读取 CAD 时指定图框层')
    ap.add_argument('--settings',type=Path,help='直接读取 CAD 时的对象工坊设置 JSON')
    ap.add_argument('--templates',action='store_true',help='同时生成全效果模板、原位模板和样式色板')
    ap.add_argument('--architecture',choices=MODES,default=WHITE,help='建筑外观。white 为白底，legacy 为历史灰底和线色')
    args=ap.parse_args()
    if not (args.source or args.templates):
        args.source=choose()
        if not args.source:return
    out=(args.out or BASE/'导出'/datetime.datetime.now().strftime('%Y%m%d-%H%M%S')).resolve()
    check(not out.exists(),'请选择新的输出位置')
    lib=Library()
    jobs=[]
    targets=[]
    if args.source:
        src=args.source.resolve(strict=True)
        if src.suffix.lower() in ('.dwg','.dxf'):
            root=out.parent/(out.name+'-对象工坊项目')
            check(not root.exists(),'已有同名中间项目')
            settings=read(args.settings) if args.settings else None
            build_cad(src,root,args.frame,settings)
            folder=version(root)
        else:folder=existing(src)
        title=args.name or read(folder.parent/'project.json')['title']
        targets.append((folder,safe_name(title)))
    from photoshop import host
    from win32com.client import Dispatch, GetActiveObject
    from pywintypes import com_error
    # Hold COM reference between jobs. Existing documents remain open.
    try:ps=GetActiveObject('Photoshop.Application')
    except com_error:ps=Dispatch('Photoshop.Application')
    print('Photoshop',ps.Version,flush=True)
    scratch=BASE/'work';scratch.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=scratch,prefix='export-') as tmp:
        def run(art=None,folder=None,title=None):
            work=Path(tmp)/str(len(jobs));work.mkdir()
            if folder is not None:
                folder=prepare(folder,work/'对象工坊')
                art=project(lib,folder,title,architecture_mode=args.architecture)
            art.save(work)
            host(work)
            jobs.append((work,folder))
        for folder,title in targets:
            print('读取项目',folder,flush=True)
            run(folder=folder,title=title)
        if args.templates:
            run(template(lib,True));run(template(lib));run(swatches(lib))
        publish(out,lib,jobs)
if __name__=='__main__':main()
