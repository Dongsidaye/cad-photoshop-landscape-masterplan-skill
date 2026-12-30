"""Load a project look without changing the Putian taxonomy or mixing layer IDs."""
import hashlib
from pathlib import Path
from layers import Library, Patterns, TaggedBlock, summary, check, read


def style_id(project, source):
    if (type(source) is not int or source<1 or not isinstance(project,str)
            or len(project)!=64 or set(project)-set('0123456789abcdef')):
        raise ValueError("Invalid style namespace")
    return f"{project}/{source}"


def merge_patterns(*banks):
    indexed={}
    for bank in banks:
        for pattern in bank:
            existing=indexed.get(pattern.pattern_id)
            if existing is not None and existing.tobytes()!=pattern.tobytes():
                raise ValueError("Pattern UUID has inconsistent content")
            indexed[pattern.pattern_id]=pattern
    return Patterns(list(indexed.values()))


def with_styles(root, manifest, *, library=None):
    """Only native style blocks, ICC and named patterns are imported, never old fill pixels."""
    bank = Library() if library is None else library
    root=Path(root)
    if not isinstance(manifest,dict):
        manifest=read(Path(manifest))
    project=manifest['project']
    assets=manifest['assets']
    sources=manifest['labels']
    check(len(sources)==len(set(sources)) and len(sources)>0,"样式源编号重复或为空")
    for i in sources:
        style_id(project,i)
    def asset(f):
        buf=(root/f).read_bytes()
        check(f in assets and hashlib.sha256(buf).hexdigest()==assets[f],"样式资源变动 "+f)
        return buf
    patterns=Patterns.frombytes(asset('patterns.bin'))
    expected={p.pattern_id:hashlib.sha256(p.tobytes()).hexdigest() for p in patterns}
    check(len(expected)==len(patterns) and manifest['patterns']==expected,"项目图案清单不符")
    merged=merge_patterns(bank.patterns,patterns)
    effects=dict(bank.fx)
    for i in sources:
        block=TaggedBlock.frombytes(asset(str(i)+'.bin'))
        active=summary(block)
        check(block.data.version==0 and block.data.data_version==16 and block.data[b'masterFXSwitch']
              and active and all(e['pattern'] in expected for e in active if 'pattern' in e),"图层效果缺失")
        key=style_id(project,i)
        check(key not in effects or effects[key].tobytes()==block.tobytes(),"同名样式内容冲突")
        effects[key]=block
    light=manifest['light']
    check(set(light)=={"angle","altitude"} and all(type(v) is int for v in light.values())
          and -360<=light['angle']<=360 and 0<=light['altitude']<=90,"无效项目全局光")
    profile=asset('profile.icc')
    changed=bank.icc!=profile or any(bank.catalog[k]!=v for k,v in light.items())
    # A PSD has exactly one global light and one ICC profile. A first project
    # may replace the template context, but cannot then use its native styles.
    check(not changed or not any(type(k) is str for k in bank.fx),
          '不能覆盖已导入项目的全局光或 ICC 色彩配置')
    from copy import copy
    result=copy(bank)
    result.templateContextChanged=changed or getattr(bank,'templateContextChanged',False)
    result.icc=profile
    result.patterns=merged
    result.fx=effects
    result.catalog=dict(bank.catalog, **light, patterns=[
        dict(id=p.pattern_id,sha256=hashlib.sha256(p.tobytes()).hexdigest()) for p in merged])
    return result
