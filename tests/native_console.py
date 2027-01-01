"""Opt-in smoke test using real Core Console on two synthetic drawings.

Use an unused output directory. No client drawings or desktop application
documents are accepted. The default unittest discovery does not run this.
"""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import subprocess
import sys

import ezdxf
import pymupdf as fitz
import numpy as np
import pikepdf
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'docs'),str(ROOT/'workflow_v3')]
from _common import accoreconsole_path, run_accoreconsole, sha256_file
from cad.console_session import file_prompt
from cad.extract import extract
from demo_court import courtyard, registered_case, save_dxf
from registered import run, verify_revision
from studio.common import read, write


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def to_dwg(src, exe):
    before=sha256_file(src)
    drawing=src.with_suffix('.dwg')
    script=src.with_suffix('.scr')
    path=file_prompt(drawing.as_posix())
    script.write_text(f'FILEDIA\n0\n_.SAVEAS\n_2018\n{path}\n_.QUIT\n_Y\n\n',encoding='utf-8-sig')
    run_accoreconsole(src,script,exe,150)
    check(drawing.is_file() and drawing.stat().st_size>0 and sha256_file(src)==before,
          'Core Console must convert the copy and leave the synthetic DXF intact')
    return drawing


def inspect(dwg, exe):
    output=dwg.with_suffix('.json')
    invoke('inspect_dwg',exe,'--dwg',dwg,'--output',output)
    data=read(output)
    check(data['dwg_sha256']==sha256_file(dwg),'Inspection has the wrong drawing')
    return output,data


def invoke(tool, exe, *args):
    proc=subprocess.run([sys.executable,'-X','utf8','-B',str(ROOT/'scripts'/f'{tool}.py'),
                         '--accoreconsole',str(exe),*map(str,args)],capture_output=True)
    check(not proc.returncode,proc.stderr.decode('utf8','replace')[-1500:])


def check_courtyard(folder,exe):
    dxf=folder/'court.dxf'
    save_dxf(dxf,courtyard())
    expected=Counter(e.dxf.layer for e in ezdxf.readfile(dxf).modelspace())
    drawing=to_dwg(dxf,exe)
    before=sha256_file(drawing)
    _,info=inspect(drawing,exe)
    counts={d['name']:d['frame_entity_count'] for d in info['layer_details'] if d['entity_count']}
    check(counts==dict(expected),'Objects were missed in the saved viewport')
    case=registered_case(2400)
    # Give DXFOUT a temporary path with both a space and Chinese characters.
    previous=tempfile.tempdir
    temp=folder/'临时 工作区'
    temp.mkdir()
    try:
        tempfile.tempdir=str(temp)
        extract(drawing,folder/'geometry.json',case['width'],'0000-tukuang',console=exe)
    finally:
        tempfile.tempdir=previous
    results={}
    for name,source in [('dxf',dxf.name),('dwg','geometry.json')]:
        spec=folder/(name+'.json')
        write(spec,case | dict(drawing=source))
        run(spec,folder/name)
        receipt=verify_revision(folder/name)
        check(receipt['failed']==0 and receipt['checks']==6 and not receipt['releaseReady'],
              f'{name} points, paths or review status did not match')
        results[name]=receipt
    files=['owners.npy','materials.png','display.png','disputed.png','ties.png','unresolved.png']
    for name in files:
        check(sha256_file(folder/'dwg'/name)==sha256_file(folder/'dxf'/name),'Different grids: '+name)
    check(sha256_file(drawing)==before,'Source changed during conversion')
    audit=read(folder/'dwg/audit.json')
    return dict(entities=sum(counts.values()), layers=counts, identical=files, receipts=results,
                faces=audit['interiorFaces'],samples=audit['evidenceFaces'],unchanged=True)


def make_paving(dxf):
    doc=ezdxf.new('R2013',units=ezdxf.units.MM)
    space=doc.modelspace()
    for name in ('0000-tukuang','三色铺装','隐蔽灌木','冻结草坪','无关部件'):
        doc.layers.add(name)
    def rect(layer,x,y,w,h):
        space.add_lwpolyline([(x,y),(x+w,y),(x+w,y+h),(x,y+h)],close=True,dxfattribs={'layer':layer})
    rect('0000-tukuang',0,0,10000,6000)
    # Entity visibility survives layer thawing in a real saved DWG.
    hidden={'layer':'0000-tukuang','invisible':1}
    space.add_lwpolyline([(-1100,-1000),(23000,-1000),(23000,14500),(-1100,14500)],
                         close=True,dxfattribs=hidden)
    space.add_circle((-1500,500),400,dxfattribs=hidden)
    rect('无关部件',300,300,9400,5000)
    rect('隐蔽灌木',300,5100,600,600)
    rect('冻结草坪',2800,5100,600,600)
    rect('三色铺装',8500,4900,600,400)
    rect('无关部件',900000,900000,900,900)
    for i,pattern in enumerate(('ANSI31','ANSI32','SOLID')):
        h=space.add_hatch(color=7,dxfattribs={'layer':'三色铺装'})
        if pattern!='SOLID':
            h.set_pattern_fill(pattern,scale=18,color=7)
        x=900+3200*i
        h.paths.add_polyline_path([(x,2000),(x+1800,2000),(x+1800,3600),(x,3600)],is_closed=True)
    # Legends in a layout and an off-frame model-space swatch are not site materials.
    layout=doc.layouts.get('Layout1')
    layout.add_lwpolyline([(-500,-500),(18000,-500),(18000,9000),(-500,9000)],
                          close=True,dxfattribs={'layer':'0000-tukuang'})
    for target,x,pattern in ((layout,1500,'ANSI33'),(space,17000,'ANSI34')):
        h=target.add_hatch(color=7,dxfattribs={'layer':'三色铺装'})
        h.set_pattern_fill(pattern,scale=18,color=7)
        h.paths.add_polyline_path([(x,400),(x+900,400),(x+900,900),(x,900)],is_closed=True)
    doc.layers.get('隐蔽灌木').off()
    doc.layers.get('冻结草坪').freeze()
    doc.layers.get('三色铺装').lock()
    doc.saveas(dxf)


def read_page(path,keep):
    with pikepdf.Pdf.open(path) as pdf:
        check(len(pdf.pages)==1,'Expected a single A1 page')
        layers=[str(o.Name) for o in pdf.Root.OCProperties.OCGs]
        check(set(layers)==keep,'Missing or unexpected plotted layers: '+str(layers))
        media=[float(v)*25.4/72 for v in pdf.pages[0].MediaBox]
        check(np.allclose(media,[0,0,841,594],rtol=0,atol=.5),'Unexpected native A1 canvas')
    with fitz.open(path) as pdf:
        page=pdf[0]
        scale=page.rect.width/10000
        pix=page.get_pixmap(colorspace=fitz.csGRAY,alpha=False)
        gray=np.frombuffer(pix.samples,'u1').reshape(pix.height,pix.width)
        ink=gray<245
        def area(x,y,w,h):
            left,right=[round(t*scale) for t in (x,x+w)]
            top,bottom=[round(page.rect.height/2+(3000-t)*scale) for t in (y+h,y)]
            return gray[top-2:bottom+2,left-2:right+2].copy()
        patches=[area(x,2000,1800,1600) for x in (900,4100,7300)]
        cells=[int((p<245).sum()) for p in patches]
        extra=int(ink[180:-180,20:-20].sum())-sum(cells)
        return dict(layers=layers, paperMM=media, inkPerCell=cells, otherInteriorInk=extra,
                    sha256=sha256_file(path)),patches


def check_paving(folder,exe):
    dxf=folder/'三色样例.dxf'
    make_paving(dxf)
    drawing=to_dwg(dxf,exe)
    before=sha256_file(drawing)
    path,info=inspect(drawing,exe)
    check(info['frame']==[0,0,10000,6000],'A layout or hidden entity changed the model-space window')
    check(sorted(h['pattern'] for h in info['hatches'])==['ANSI31','ANSI32','SOLID'],
          'A legend or outside-frame style entered the paving evidence')
    per_layer={d['name']:d for d in info['layer_details']}
    check(per_layer['0000-tukuang']['entity_count']==3,'The hidden model-space controls were not saved')
    for name,n in [('隐蔽灌木',1),('冻结草坪',1),('三色铺装',4),('无关部件',1)]:
        check(per_layer[name]['frame_entity_count']==n,'Wrong in-frame count: '+name)
    check(per_layer['冻结草坪']['flags']&1 and per_layer['三色铺装']['flags']&4,
          'The original layer flags were lost')
    check(per_layer['无关部件']['entity_count']==2,'The outside-frame control is missing')
    order=('light','medium','dark')
    target=folder/'原生分层.pdf'
    invoke('plot_master_pdf',exe,'--manifest',path,'--output',target)
    keep={'0000-tukuang','三色铺装'}
    master,reference=read_page(target,keep|{'隐蔽灌木','冻结草坪','无关部件'})
    check(all(master['inkPerCell']),'One or more native Hatches were not plotted')
    cfg=dict(source_layer='三色铺装',require_exactly_three_hatch_styles=True)
    for key,style,color in zip(order,('ANSI31','ANSI32','SOLID'),('#eeeeee','#999999','#444444')):
        cfg[key]=dict(patterns=[style],reference_style=key,color=color)
    write(folder/'config.json',{'hard_materials':cfg})
    config=folder/'buckets.json'
    subprocess.run([sys.executable,'-X','utf8','-B',str(ROOT/'scripts/resolve_hard_materials.py'),
                   '--manifest',str(path),'--config',str(folder/'config.json'),'--output',str(config)],check=True)
    invoke('plot_hard_material_pdfs',exe,'--manifest',path,'--hard-material-manifest',config,'--output-dir',folder)
    reports={}
    for i,key in enumerate(order):
        report,patches=read_page(folder/f'hard_{key}.pdf',keep)
        report['grayDifference']=int(np.count_nonzero(patches[i]!=reference[i]))
        check(not report['grayDifference'],f'{key} moved or changed inside its cell')
        expected=[v if j==i else 0 for j,v in enumerate(master['inkPerCell'])]
        check(report['inkPerCell']==expected and report['otherInteriorInk']==0,
              f'{key} includes unrelated geometry or has lost its own patterned area')
        reports[key]=report
    check(sha256_file(drawing)==before,'Native plotting modified the source DWG')
    return dict(master=master, split=reports, originalFlags=True, outsideExcluded=True, layoutExcluded=True,
                hiddenFramesExcluded=True, modelFrameEntities=per_layer['0000-tukuang']['entity_count'],
                modelFrame=info['frame'], inFrameStyles=sorted(h['pattern'] for h in info['hatches']), unchanged=True)


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('destination',type=Path,help='A new local test directory')
    parser.add_argument('--accoreconsole',type=Path)
    args=parser.parse_args()
    out=args.destination.resolve()
    exe=accoreconsole_path(args.accoreconsole)
    out.mkdir(parents=True,exist_ok=False)
    results={}
    for name,fn in [('庭院复算',check_courtyard),('分层打印',check_paving)]:
        case=out/(name+' 样图')
        case.mkdir()
        results[name]=fn(case,exe)
        write(out/'native-results.json',results)
        print(name,'OK',flush=True)
