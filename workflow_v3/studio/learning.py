"""Supervised proposals for independent interiors. No image copying, location keys or unsafe deserialization."""
import numpy as np


def split_blocks(xy, width, height, folds=5):
    """A whole face stays in one fold. Nearby points in the same block stay together."""
    if any(type(d) is not int or d < 1 for d in (width,height,folds)) or folds<2:
        raise ValueError("Invalid holdout layout")
    if xy.ndim!=2 or xy.shape[1]!=2 or xy.dtype.kind not in "iu" or np.any(xy<0):
        raise ValueError("Invalid centers")
    x,y=xy.astype(np.int64).T
    return (x//width + (folds-2 if folds>3 else 1)*(y//height)) % folds


def propose(train, labels, target, *, seed=4307, trees=120, weights=None):
    """Optional learner. Training labels are always external to target features."""
    from sklearn.ensemble import ExtraTreesClassifier
    if (train.ndim!=2 or target.ndim!=2 or train.shape[1]!=target.shape[1] or labels.ndim!=1
            or len(labels)!=len(train) or labels.dtype.kind not in "iu" or not len(target)
            or not np.isfinite(train).all() or not np.isfinite(target).all()
            or np.unique(labels).size<2):
        raise ValueError("Two or more reviewed classes and finite compatible feature arrays required")
    if weights is not None and (weights.shape!=labels.shape or not np.isfinite(weights).all() or np.any(weights<=0)):
        raise ValueError("Positive face weights required")
    model=ExtraTreesClassifier(n_estimators=trees,n_jobs=4,max_features="sqrt",random_state=seed)
    model.fit(train,labels,sample_weight=weights)
    prob=model.predict_proba(target)
    return model.classes_,prob


def cross_predict(features, labels, groups, *, trees=120, weights=None):
    """Leave out complete groups. Unknown training classes cannot get probability by looking at validation data."""
    if (len(labels)!=len(features) or groups.shape!=labels.shape or groups.dtype.kind not in "iu"
            or np.unique(groups).size<2):
        raise ValueError("Need at least two independent holdout groups")
    if weights is not None and weights.shape!=labels.shape:
        raise ValueError("Check weights")
    classes=np.unique(labels)
    all_prob=np.zeros((len(labels),len(classes)),np.float32)
    counts=np.zeros(len(labels),np.uint8)
    records=[]
    for g in np.unique(groups):
        train=np.flatnonzero(groups!=g)
        test=np.flatnonzero(groups==g)
        observed,p=propose(features[train],labels[train],features[test],seed=4307+int(g),trees=trees,
                           weights=None if weights is None else weights[train])
        all_prob[np.ix_(test,np.searchsorted(classes,observed))]=p
        counts[test]+=1
        records.append(dict(group=int(g),train=len(train),held=len(test),absent=np.setdiff1d(classes,observed).tolist()))
    if not (counts==1).all() or not np.allclose(all_prob.sum(1),1):
        raise ValueError("Incomplete held-out predictions")
    return classes,all_prob,records


def decide(classes, probabilities):
    """No order-dependent winner when multiple classes receive the same vote."""
    if (classes.ndim!=1 or probabilities.ndim!=2 or probabilities.shape[1]!=len(classes)
            or len(classes)<2 or len(np.unique(classes))!=len(classes)
            or not np.isfinite(probabilities).all() or np.any(probabilities<0)
            or not np.allclose(probabilities.sum(1),1)):
        raise ValueError("Invalid vote table")
    order=classes.argsort()
    p=probabilities[:,order]
    sorted_votes=np.partition(p,-2,axis=1)
    margin=sorted_votes[:,-1]-sorted_votes[:,-2]
    # The stable low code is a display choice. Exact ties ALWAYS require review.
    return classes[order[p.argmax(1)]],margin


def review_order(area, known, margin):
    """Prioritise contested, high-area faces. Never consume the validation labels."""
    if (area.ndim != 1 or area.shape != known.shape or area.shape != margin.shape
            or known.dtype != np.bool_ or np.any(area < 0) or not np.isfinite(area).all()
            or not np.isfinite(margin).all() or np.any(margin < 0) or np.any(margin > 1)):
        raise ValueError("Invalid review priority")
    remaining=np.flatnonzero(~known & (area > 0))
    risk=area[remaining]*(1.05-margin[remaining])
    return remaining[np.argsort(-risk,kind="stable")]


def from_samples(features, area, labels, known, *, trees=120, seed=4307):
    """Classify only the unreviewed rows. Masked-out entries in labels are ignored."""
    if (labels.ndim!=1 or labels.shape!=area.shape or labels.shape!=known.shape or known.dtype!=np.bool_
            or not known.any() or len(features)!=len(labels) or labels.dtype.kind not in "iu"
            or not np.isfinite(area).all() or (area<0).any()):
        raise ValueError("Invalid training selection")
    values=np.zeros_like(labels)
    values[known]=labels[known]
    margin=np.ones(len(labels),np.float32)
    if not known.all():
        classes,p=propose(features[known],values[known],features[~known],trees=trees,seed=seed,
                          weights=np.log1p(np.maximum(1,area[known])))
        values[~known],margin[~known]=decide(classes,p)
    return values,margin,review_order(area,known,margin)
