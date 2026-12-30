"""Optional, opt-in review of off-site connections. Selection never supplies a material."""
import cv2
import numpy as np

from studio.common import write
from studio.ground import PENDING, source_key
from studio.surfaces import bind_review, fingerprint, partition


def candidates(site, protected, lines, frame, settings,*,ignored_ink=None):
    """Clip only the exterior. A sheet edge is a barrier, never a land-use polygon."""
    scope=~site
    if protected is not None:
        scope &= ~protected
    if frame is not None:
        scope[frame!=0]=False
    n,ids,stats,_=partition({'structural_detail':lines},site.shape,scope=scope,
                            threshold=settings['threshold'],radius=settings['radius'])
    if n>1000001:
        raise ValueError('外部候选过多，请排除装饰性线稿')
    # Exterior background may have several components. Exclude every one
    # connected to the physical image edge, even if it is not the largest.
    keep=np.ones(n,bool)
    keep[0]=False
    for side in (ids[0],ids[-1],ids[:,0],ids[:,-1]):
        keep[side]=False
    if not keep.any():
        raise ValueError('没有不触边的接驳候选，请核对图框、地块和结构线')
    lut=np.zeros(n,np.int32)
    lut[keep]=np.arange(1,1+int(keep.sum()))
    for y in range(0,len(ids),384):
        ids[y:y+384]=lut[ids[y:y+384]]
    rows=stats[np.r_[True,keep[1:]]]
    rows[0]=[0,0,site.shape[1],site.shape[0],site.size-int(rows[1:,4].sum())]
    masks={'site':site,'lines':lines}
    if frame is not None:
        masks['frameInk']=frame
    if protected is not None:
        masks['protected']=protected
    if ignored_ink is not None:
        masks['administrative_ink']=ignored_ink
    rule={k:settings[k] for k in ('cuts','radius','threshold','cad')}
    key=source_key(masks,dict(purpose='exterior-1',geometry=rule))
    return ids, rows, dict(source=key,owners=fingerprint(ids),samples=[])


def decide(ids,stats,identity,selection):
    """Only an explicit include is a positive. Unreviewed and excluded components stay out."""
    if not isinstance(selection,dict) or not isinstance(selection.get('samples'),list):
        raise ValueError('缺少接驳范围选择')
    values,marked=bind_review(ids,identity['source'],[0,1],np.zeros(len(stats),np.uint8),selection)
    summary=dict(source=identity['source'],owners=identity['owners'],candidates=len(stats)-1,
                 selected=np.flatnonzero(values==1).tolist(),
                 excluded=np.flatnonzero(marked & (values==0)).tolist(),
                 pixels=int(stats[values==1,4].sum()))
    return values,marked,summary


def verify_selection(root,summary,owners,domain,site,selection):
    """Rebind the clicked points to the candidate map, independently of the material owners."""
    from studio.common import load
    packed=load(root/'exterior-ids.png')
    if packed.dtype!=np.uint8 or packed.shape!=(*owners.shape,3):
        raise ValueError('接驳候选面图尺寸不符')
    ids=packed[:,:,0].astype(np.int32)
    for channel in (1,2):
        ids<<=8
        ids|=packed[:,:,channel]
    del packed
    n=int(ids.max())
    if (not 1<=n<=1000000 or not isinstance(selection,dict) or selection.get('owners')!=summary.get('owners')
            or selection.get('source')!=summary.get('source') or type(summary.get('candidates')) is not int
            or type(summary.get('pixels')) is not int or any(not isinstance(summary.get(k),list)
            or not all(type(v) is int for v in summary[k]) for k in ('selected','excluded'))):
        raise ValueError('接驳候选面编号超出范围')
    stats=np.zeros((n+1,5),np.int64)
    for start in range(0,len(ids),384):
        stats[:,4]+=np.bincount(ids[start:start+384].ravel(),minlength=n+1)
    if (stats[1:,4]==0).any() or any(np.any(side) for side in (ids[0],ids[-1],ids[:,0],ids[:,-1])):
        raise ValueError('接驳候选面缺号或触边')
    values,_,bound=decide(ids,stats,summary,selection)
    if summary!=bound:
        raise ValueError('接驳范围记录与候选面选择不一致')
    for start in range(0,len(ids),384):
        s=slice(start,start+384)
        if np.any((ids[s]!=0)&site[s]) or not np.array_equal(values[ids[s]]!=0,domain[s]&~site[s]):
            raise ValueError('接驳像素与实际选择不一致')


def page(dest,lines,frame,ids,stats,identity,selection):
    from registered_review import write_review
    from studio.descriptors import _interiors
    xy,_,_=_interiors(ids,stats,1)
    values,marked,receipt=decide(ids,stats,identity,selection)
    values[~marked]=PENDING
    queue=np.flatnonzero(~marked)[1:]
    queue=queue[np.argsort(-stats[queue,4],kind='stable')]
    # Show adjacent candidates in different colours to expose a leaking face.
    # This private display palette has no entry in the actual material legend.
    preview=np.zeros(len(stats),np.uint8)
    preview[1:]=1+np.arange(len(stats)-1)%239
    preview[marked & (values==1)]=240
    preview[marked & (values==0)]=0
    ink=lines if frame is None else cv2.max(lines,frame)
    audit=dict(**receipt,mode='exterior',status='scope-review',releaseReady=False,
               missingCodes=[],missingRequired=[],checks=[],reviewCues=[],ties=0,
               unknownPixels=int(stats[queue,4].sum()))
    write_review(dest,ink,ids,values,preview[ids],{0:'排除',1:'允许显示'},xy,stats,queue,selection,audit)
    write(dest/'review-template.json',identity)
    write(dest/'scope.json',audit)
    return audit


def append_faces(owners,stats,features,xy,depth,extra,scale):
    """Join disjoint *indices*, never the masks. A one-pixel connection remains selectable."""
    from studio.descriptors import _interiors
    count,ids,rows,_=cv2.connectedComponentsWithStats(extra.astype(np.uint8),connectivity=4)
    if count+len(stats)-1>1000001 or not count>1:
        raise ValueError('接驳面数量无效')
    anchors,distances,_=_interiors(ids,rows,scale)
    for y in range(0,len(ids),384):
        s=slice(y,y+384)
        if np.any((owners[s]!=0)&extra[s]):
            raise ValueError('接驳范围与内部面重叠')
        owners[s][extra[s]]=ids[s][extra[s]]+len(stats)-1
    combined=np.vstack((stats,rows[1:]))
    combined[0,4]-=int(rows[1:,4].sum())
    padding=np.zeros((count-1,features.shape[1]),features.dtype)
    return (combined,np.vstack((features,padding)),np.vstack((xy,anchors[1:])),
            np.concatenate((depth,distances[1:])))
