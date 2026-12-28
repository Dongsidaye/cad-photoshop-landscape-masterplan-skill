from __future__ import annotations
import hashlib, json
from pathlib import Path
import numpy as np
import cv2

MATERIALS={
 "unknown":("未决地面","#E3DDD1"), "hard":("硬质铺地","#C8C9C3"),
 "terrace":("平台与外廊","#E4E1D8"),"ramp":("坡道","#858987"),
 "lawn":("草坪","#C8DFA5"),"shrub":("灌木","#789D72"),
 "water":("水景","#86C1CD"),"track":("跑道","#C79878"),
 "rubber":("塑胶场地","#80AEA0"),"court":("羽毛球场","#598FA2"),
 "skylight":("采光天窗","#CCDEE4"),"well":("采光井","#A0B6BC"),
 "wall":("墙体","#EBE5D8"),"building":("建筑白底","#FFFFFF")}
CODES={k:i+1 for i,k in enumerate(MATERIALS)}
def read(p):
    return json.loads(Path(p).read_bytes())

def write(p,v):
    Path(p).write_text(json.dumps(v,ensure_ascii=False,separators=(',',':'),allow_nan=False),encoding='utf8')

def digest(b):
    return hashlib.sha256(b).hexdigest()

def hash_file(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def save(p,a,quality=91):
    ext=Path(p).suffix
    args=[cv2.IMWRITE_PNG_COMPRESSION,2] if ext=='.png' else [cv2.IMWRITE_JPEG_QUALITY,quality]
    ok,b=cv2.imencode(ext,a,args)
    if not ok: raise OSError(str(p))
    b.tofile(str(p))

def load(p):
    a=cv2.imdecode(np.fromfile(str(p),np.uint8),cv2.IMREAD_UNCHANGED)
    if a is None: raise ValueError(f"无法读取 {p}")
    return a

def rgb(hexcolor):
    return tuple(bytes.fromhex(hexcolor[1:])[::-1])

def pts(seq):
    a=np.asarray(seq,dtype=np.float64)
    if a.ndim!=2 or a.shape[1]!=2 or not np.isfinite(a).all() or np.max(np.abs(a))>1e8:
        raise ValueError("源坐标越界或非有限数")
    return np.rint(a).astype(np.int32)

def ring(a,e,value=255):
    cv2.fillPoly(a,[pts(e['points']),*(pts(x) for x in e.get("holes",[]) if len(x)>2)],int(value))

def draw(a,es,color=255,thickness=1,aa=False):
    buckets={True:[],False:[]}
    for e in es:
        if len(e["points"])<2: continue
        # Chunk dense first-floor linework to bound transient RAM.
        b=buckets[bool(e.get("closed"))]
        b.append(np.rint(e["points"]).astype(np.int32))
        if len(b)>=4096:
            cv2.polylines(a,b,bool(e.get("closed")),color,thickness,cv2.LINE_AA if aa else cv2.LINE_8)
            b.clear()
    for closed,b in buckets.items():
        if b: cv2.polylines(a,b,closed,color,thickness,cv2.LINE_AA if aa else cv2.LINE_8)

def identity(mask,bb):
    return digest(np.asarray(bb,dtype='<i4').tobytes()+np.packbits(mask).tobytes())

def image_codes(labels,objects):
    lut=np.zeros(int(labels.max())+1,np.uint8)
    for o in objects: lut[o["index"]]=CODES[o["material"]]
    return lut[labels]
