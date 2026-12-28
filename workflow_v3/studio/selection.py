"""PS style fixed-range, four-connected local selection, no full-canvas fill."""
import cv2
import numpy as np

def wand(gray,owned,seeds,negative=(),tolerance=12,barriers=()):
    if not 0<=tolerance<=100 or not seeds:raise ValueError('无效容差或缺少种子')
    if gray.ndim!=2 or gray.shape!=owned.shape:raise ValueError('尺寸不匹配')
    h,w=gray.shape
    blocked=np.pad((~owned.astype(bool)).astype('uint8'),1,constant_values=1)
    def point(p):
        if len(p)!=2 or not all(type(n)==int for n in p) or not (0<=p[0]<w and 0<=p[1]<h):
            raise ValueError("种子超出当前选区")
        return tuple(p)
    for path in barriers:
        if not 2<=len(path)<=4096:raise ValueError('阻断线无效')
        cv2.polylines(blocked,[np.asarray([point(p)for p in path],np.int32)+1],False,1,1)
    work=np.ascontiguousarray(gray.copy())
    for p in seeds:
        x,y=point(p)
        if not owned[y,x]:raise ValueError('正种子位于对象外')
        cv2.floodFill(work,blocked,(x,y),0,tolerance,tolerance,flags=4|cv2.FLOODFILL_MASK_ONLY|cv2.FLOODFILL_FIXED_RANGE|(2<<8))
    out=blocked[1:-1,1:-1]==2
    for p in negative:
        x,y=point(p)
        if out[y,x]:raise ValueError("选区连到了负种子，请添加阻断线或减小容差")
    if not out.any():raise ValueError("空选区")
    return out
