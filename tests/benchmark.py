"""Time fresh CLI processes. Compare the full output digests between revisions."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import numpy as np
from PIL import Image


def paving(root, cols, rows, inset):
    """A1-scale grid at 150 dpi. Edge seeds may coincide unless --inset is used."""
    w, h = 3508, 2480
    gx = np.linspace(10, w-11, cols+1, dtype=int)
    gy = np.linspace(10, h-11, rows+1, dtype=int)
    closure = np.full((h,w), 255, np.uint8)
    closure[gy, gx[0]:gx[-1]+1] = 0
    closure[gy[0]:gy[-1]+1, gx] = 0
    texture = np.full_like(closure, 255)
    regions = []
    for y, b in zip(gy.tolist(), gy[1:].tolist()):
        for x, r in zip(gx.tolist(), gx[1:].tolist()):
            i = len(regions)
            texture[y:b,x:r] = [248,210,120][i%3]
            texture[y:b:5,x:r:5] = 237
            regions.append(dict(id=str(i), seed_600dpi=[4*((x+r)//2)+2,4*((y+b)//2)+2]))
    if inset:
        closure[0,0] = closure[-1,-1] = 0
    Image.fromarray(closure).save(root/'closure.png')
    Image.fromarray(texture).save(root/'texture.png')
    size = (w,h) if inset else (gx[-1]-gx[0]+1,gy[-1]-gy[0]+1)
    Image.new('RGB',size,'white').save(root/'source.png')
    (root/'raster.json').write_text(json.dumps(dict(roles=dict(
        select_all=dict(png=str(root/'closure.png')),texture_hard=dict(png=str(root/'texture.png'))))))
    (root/'source.json').write_text(json.dumps(dict(scale=4,preview=str(root/'source.png'),
        classes=dict(hard=dict(regions=regions)))))


def run(repo, args):
    with TemporaryDirectory() as td:
        root=Path(td)
        if not args.demo:
            paving(root,args.cols,args.rows,args.inset)
        times=[]
        hashes=[]
        for i in range(args.repeat):
            if args.demo:
                out=root/f'demo-{i}'
                command=['docs/demo_court.py',out]
            else:
                command=['scripts/split_hard_materials_visual.py','--config','assets/default-config.json',
                         '--classification',root/'source.json','--raster-manifest',root/'raster.json',
                         '--output',root/'classes.json','--preview',root/'preview.png']
            start=time.perf_counter()
            subprocess.run([sys.executable,'-X','utf8','-B',*command],cwd=repo,check=True,stdout=subprocess.DEVNULL)
            times.append(time.perf_counter()-start)
            digest=hashlib.sha256()
            if args.demo:
                digest.update((out/'routes.json').read_bytes())
                for rev in ('v0001','v0002'):
                    folder=out/'project'/rev
                    for f in sorted(folder.glob('*.png')):
                        digest.update(f.name.encode())
                        digest.update(f.read_bytes())
                    digest.update((folder/'audit.json').read_bytes())
            else:
                data=json.loads((root/'classes.json').read_text(encoding='utf8'))
                del data['preview']
                digest.update(json.dumps(data,sort_keys=True).encode())
                digest.update((root/'preview.png').read_bytes())
            hashes.append(digest.hexdigest())
            print(repo.name, i+1, round(times[-1],4), hashes[-1],flush=True)
        if len(set(hashes))!=1:
            raise AssertionError('Inconsistent outputs')
        return dict(seconds=times,median=median(times),sha256=hashes[0])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('repo',type=Path)
    parser.add_argument('--demo',action='store_true')
    parser.add_argument('--inset',action='store_true',help='insulate every cell from the crop edge')
    parser.add_argument('--cols',type=int,default=28)
    parser.add_argument('--rows',type=int,default=21)
    parser.add_argument('--repeat',type=int,default=3)
    args=parser.parse_args()
    print(json.dumps(run(args.repo.resolve(),args)))
