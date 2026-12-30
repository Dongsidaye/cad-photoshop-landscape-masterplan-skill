"""Create a fictional courtyard DXF and run the public V3 material checks offline."""
from pathlib import Path
import sys
import argparse

import ezdxf
import numpy as np
import shapely as sg
from shapely import affinity, union_all
from shapely.geometry import LineString, Point, Polygon, box

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "workflow_v3"))
from checks import check_map
from continuity import build_cad
from studio.audit import verify
from studio.common import CODES, load, read, write
from studio.project import revise


def rounded(shape, r):
    return shape.buffer(-r).buffer(r, quad_segs=9)


def pieces(g):
    if g.is_empty:
        return
    if hasattr(g, "geoms"):
        for part in g.geoms:
            yield from pieces(part)
    else:
        yield g


def courtyard():
    """Design units run right and down. DXF coordinates are in millimetres."""
    frame = box(0, 0, 1440, 680)
    site = rounded(box(18, 18, 1422, 662), 32)
    shapes = [("0000-tukuang", frame), ("0-红线", site)]
    buildings = []
    roads = [box(0, 313, 1440, 367), box(695, 0, 745, 680)]
    shrubs = []
    for side in (0, 1):
        for row in (0, 1):
            def mirror(g):
                return affinity.scale(g, -1 if side else 1, -1 if row else 1, origin=(720, 340))

            roof = union_all([box(93, 96, 390, 194), box(137, 84, 177, 203),
                              box(306, 84, 346, 203), box(212, 183, 271, 220)])
            buildings.append(mirror(roof))
            shapes.append(("建筑轮廓线", mirror(roof)))
            for x in [93, 177, 262, 346]:
                shapes.append(("建筑首层", mirror(box(x+5, 101, x+39, 189))))
            for x in [142, 311]:
                shapes.append(("建筑首层", mirror(box(x, 90, x+30, 197))))
                for y in range(105, 177, 6):
                    shapes.append(("建筑首层", mirror(LineString([(x, y), (x+30, y)]))))
            for x in (120, 197, 286, 363):
                shapes.append(("建筑首层", mirror(LineString([(x-19, 151), (x+19, 151)]))))
            shapes.append(("建筑首层", mirror(box(226, 102, 257, 214))))
            for y in [123, 164, 194]:
                shapes.append(("建筑首层", mirror(LineString([(226, y), (257, y)]))))
            roads.append(mirror(box(223, 197, 260, 340)))
            roads.append(mirror(box(208, 217, 275, 247)))
            for x, u in ((70, 204), (279, 409)):
                shrubs.append(mirror(rounded(box(x, 272, u, 309), 12)))
            shrubs.append(mirror(rounded(box(52, 59, 74, 237), 10)))
            shapes.append(("中空线-建筑首层", mirror(box(105, 197, 167, 254))))
            shapes.append(("中空线-建筑首层", mirror(LineString([(105, 197), (167, 254)]))))
    # A loop around a plaza with two ponds flanking the promenade.
    ring = rounded(box(450, 64, 990, 616), 164)
    roads += [ring.exterior.buffer(14), Point(720, 340).buffer(80, quad_segs=36)]
    water = []
    for side in (0, 1):
        pool = rounded(box(504, 157, 676, 296), 63)
        pool = pool.difference(Point(684, 324).buffer(104))
        pool = rounded(pool, 17)
        bed = rounded(box(492, 390, 663, 538), 54).difference(Point(720, 340).buffer(106))
        bed = rounded(bed, 22)
        if side:
            pool = affinity.rotate(pool, 180, origin=(720, 340))
            bed = affinity.rotate(bed, 180, origin=(720, 340))
        water.append(pool)
        shrubs.append(bed)
        shrubs.append(rounded(box(540+226*side, 104, 673+226*side, 129), 11))
        shrubs.append(rounded(box(540+226*side, 551, 673+226*side, 576), 11))
    for g in water:
        shapes.append(("水池边界", g))
        roads.append(g.exterior.buffer(9))
    roads = union_all(roads).intersection(site).difference(union_all(water + buildings))
    grass = site.difference(union_all([roads, *water, *buildings]))
    for g in pieces(roads):
        shapes.append(("铺装边界", g))
    for g in pieces(grass):
        shapes.append(("草坪边界", g))
    inner_grass = grass.buffer(-2)
    for g in shrubs:
        for clipped in pieces(g.intersection(inner_grass)):
            if clipped.area > 20:
                shapes.append(("灌木边界", clipped))
    for x in range(28, 1421, 21):
        cut = LineString([(x, 0), (x, 680)])
        for seg in pieces(cut.intersection(roads)):
            if seg.length > 1:
                shapes.append(("铺装分隔", seg))
    for y in range(28, 662, 21):
        cut = LineString([(0, y), (1440, y)])
        for seg in pieces(cut.intersection(roads)):
            if seg.length > 1:
                shapes.append(("铺装分隔", seg))
    return shapes


def save_dxf(path, shapes):
    doc = ezdxf.new("R2013", units=ezdxf.units.MM)
    space = doc.modelspace()
    for layer, geom in shapes:
        if layer not in doc.layers:
            doc.layers.add(layer)
        polygon = isinstance(geom, Polygon)
        rings = [geom.exterior, *geom.interiors] if polygon else [geom]
        for line in rings:
            xy = list(line.coords)[:-1] if polygon else list(line.coords)
            space.add_lwpolyline([(round(100*x, 4), round(100*(680-y), 4)) for x, y in xy],
                                 close=polygon, dxfattribs={"layer": layer})
    doc.saveas(path)


def review_demo(v, shapes):
    # Only the author of this synthetic example knows the intended pavement in advance.
    # This is a second, explicit design input, not an inference rule for unrelated CAD.
    paving = union_all([g for layer, g in shapes if layer == "铺装边界"])
    sg.prepare(paving)
    project = read(v / "studio.json")
    owners = load(v / "owners.png")
    scale = project["width"] / 1440
    changes = []
    for item in project["objects"]:
        if item["role"] != "ground" or item["status"] != "review" or item.get("edited"):
            continue
        if item["material"] == "hard":
            continue
        x, y, u, b = item["bbox"]
        yy, xx = np.where(owners[y:b, x:u] == item["index"])
        coverage = sg.contains_xy(paving, (xx+x)/scale, (yy+y)/scale).mean()
        if coverage >= .95:
            changes.append(dict(id=item["id"], geometryHash=item["geometryHash"],
                                material="hard", reason="演示图设计者指定的铺装范围覆盖至少 95% 的对象像素"))
    if not changes:
        return v
    request = {k: project[k] for k in ("schema", "projectId", "revision")}
    return revise(v.parent, dict(request, decisions=changes), study=True)


def probe_rules():
    # The west arc must be passable without a detour into the central plaza.
    return dict(width=3600, height=1700, checks=[
        dict(name="水池", points=[[1430, 550]], materials=["water"]),
        dict(name="北侧绿篱", points=[[350, 725]], materials=["shrub"]),
        dict(name="外廊下的草坪", points=[[330, 568]], materials=["lawn"])],
        routes=[
            dict(name="西侧环路", clip=[1080, 440, 1170, 1260],
                 points=[[1125, 550], [1125, 850], [1125, 1150]]),
            dict(name="西北入户", clip=[550, 555, 660, 881],
                 points=[[605, 575], [605, 850]]),
            dict(name="东西主路", clip=[90, 780, 3510, 920],
                 points=[[125, 850], [1800, 850], [3475, 850]])])


def route_report(v):
    return check_map(load(v / "materials.png"), probe_rules())


def registered_case(width):
    rules = probe_rules()
    checks = []
    def scale(pt):
        return [round(v * width / rules['width']) for v in pt]
    for item in rules['checks'] + rules['routes']:
        check = dict(name=item['name'], points=[scale(p) for p in item['points']],
                     codes=[CODES[key] for key in item.get('materials', ['hard'])])
        if 'clip' in item:
            check['clip'] = scale(item['clip'])
        checks.append(check)
    return dict(schema=1, drawing='court.dxf', title='四庭院复核', width=width, checks=checks)


def check_scales(out, design):
    """Run CAD inference before looking up material truth from the original design."""
    from registered import run
    from studio.surfaces import assess_area
    results = []
    for width in (1200, 1800, 2400, 3000, 3600):
        case = out / f'case-{width}.json'
        write(case, registered_case(width))
        folder = out / f'check-{width}'
        audit = run(case, folder)
        actual = load(folder / 'materials.png')
        truth = np.zeros_like(actual)
        step = 1440 / width
        for layer, key in [('草坪边界', 'lawn'), ('铺装边界', 'hard'), ('水池边界', 'water'),
                           ('灌木边界', 'shrub'), ('建筑轮廓线', 'building')]:
            shape = union_all([g for name, g in design if name == layer])
            sg.prepare(shape)
            truth[sg.contains_xy(shape, np.arange(width)[None, :] * step,
                                 np.arange(len(actual))[:, None] * step)] = CODES[key]
        scores = assess_area(truth, actual, np.ones_like(actual, dtype=bool))
        results.append(dict(width=width, checks=audit['checks'], failed=audit['failed'],
                            samples=audit['evidenceFaces'], **scores))
        print(width, 'matchOnUnion', scores['matchOnUnion'], 'failed', audit['failed'])
    write(out / 'scales.json', results)
    if any(r['failed'] or r['samples'] or r['matchOnUnion'] < .98 for r in results):
        raise SystemExit('Synthetic courtyard changed. Inspect scales.json and material boundaries.')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for DXF and project")
    parser.add_argument('--check-scales', action='store_true', help='Test this synthetic design at five widths')
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    design = courtyard()
    save_dxf(out / "court.dxf", design)
    write(out / 'case.json', registered_case(2400))
    if args.check_scales:
        check_scales(out, design)
    v = build_cad(out / "court.dxf", out / "project", "0000-tukuang", None)
    first = route_report(v)
    v = review_demo(v, design)
    second = route_report(v)
    write(out / "routes.json", dict(first=first, reviewed=second))
    print("Before:", first)
    print("After:", second)
    report = verify(v.parent, v)
    print(v / "preview.png")
    print("Objects:", report["objectCount"], "Pending:", report["pendingObjects"])
    print("Unassigned pixels:", report["unassignedPixels"], "Duplicate pixels:", report["duplicatePixels"])
    if not second["passed"]:
        raise SystemExit("Demo checks failed. Inspect routes.json.")
