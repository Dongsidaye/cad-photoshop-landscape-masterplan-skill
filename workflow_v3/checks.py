"""Test local material probes and bounded road connectivity."""
from studio.audit import route_matches
from studio.common import CODES


def check_map(codes, rules):
    h, w = codes.shape
    if (h, w) != (rules['height'], rules['width']):
        raise ValueError('巷道检查点与画布不符')
    if not rules['checks'] or not rules['routes']:
        raise ValueError('缺少材质或通路检查')
    misses = []
    breaks = []
    for rule in rules['checks']:
        (x, y), = rule['points']
        if not (0 <= x < w and 0 <= y < h):
            raise ValueError('巷道材质点越界')
        if codes[y, x] not in {CODES[k] for k in rule['materials']}:
            misses.append(rule['name'])
    for rule in rules['routes']:
        x, y, r, b = rule['clip']
        points = rule['points']
        if not (0 <= x < r <= w and 0 <= y < b <= h and len(points) >= 2
                and all(x <= u < r and y <= v < b for u, v in points)):
            raise ValueError('通路或检查范围越界')
        if not route_matches(codes,points,['hard'],rule['clip']):
            breaks.append(rule['name'])
    return dict(points=len(rules['checks']), routes=len(rules['routes']),
                failedPoints=misses, brokenRoutes=breaks, passed=not (misses or breaks))
