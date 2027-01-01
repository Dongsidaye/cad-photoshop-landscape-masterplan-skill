"""One-way CAD plot to proposal. No training, reference, point or project configuration input."""

import argparse
import hashlib
from pathlib import Path

import cv2
import numpy as np
from cad.plot_roles import extract
from studio.common import CODES, MATERIALS, hash_file, load, read, rgb, save, write
from studio.project import publish
from studio.surfaces import fingerprint
from studio.zero import combine, propose

ROOT = Path(__file__).resolve().parent
FILES = ("zero_sample.py", "cad/plot_roles.py", "studio/zero.py", "studio/common.py", "studio/surfaces.py")
INKS = {
    "structural": (
        "building",
        "wall",
        "kerb",
        "joint",
        "pool",
        "rim",
        "turf",
        "plant",
        "existing",
        "context",
        "residential",
    ),
    "layout": ("deck", "paving", "pool_detail"),
    "detail": ("water", "rubber", "track", "detail"),
    "floor": ("floor",),
}
LEGEND = {0: "纸白", **{v: MATERIALS[k][0] for k, v in CODES.items() if k != "unknown"}}


def drawing(bands):
    inks = {}
    for name, keys in INKS.items():
        if set(keys).intersection(bands):
            # Normalise thin vector strokes for the display layer only.
            raw = combine(bands, (k for k in keys if k != "residential"))
            if name == "structural" and "residential" in bands:
                edge = cv2.morphologyEx(bands["residential"], cv2.MORPH_GRADIENT, np.ones((3, 3), "u1"))
                cv2.max(raw, edge, dst=raw)
            positive = raw[raw > 0]
            if positive.size:
                inks[name] = cv2.convertScaleAbs(
                    raw, alpha=255 / max(20, float(np.percentile(positive, 95)))
                )
    return inks


def preview(material, inks):
    lut = np.full((256, 3), 255, np.uint8)
    for name, code in CODES.items():
        lut[code] = rgb(MATERIALS[name][1])
    lut[255] = rgb(MATERIALS["unknown"][1])
    out = lut[material]
    for name, line in inks.items():
        for top in range(0, len(line), 256):
            sl = slice(top, top + 256)
            opacity = {"layout": 0.27, "detail": 0.49, "floor": 0.79, "structural": 0.66}[name]
            weight = line[sl, :, None].astype("f") * (opacity / 255)
            out[sl] = np.rint(out[sl] * (1 - weight) + np.array([49, 55, 50], np.float32) * weight)
    return out


def version(native):
    extra = (
        ("cad/zero_vectors.py", "cad/extract.py", "cad/geometry.py", "cad/console_session.py")
        if native
        else ()
    )
    return {
        p: hashlib.sha256((ROOT / p).read_text(encoding="utf8").encode("utf8")).hexdigest()
        for p in FILES + extra
    }


def generate(files, out, dpi=200, *, compare=False, frame_layer=None, reference=None):
    with publish(out) as dest:
        native = len(files) == 1 and Path(files[0]).suffix.lower() in (".dwg", ".dxf")
        engine = version(native)
        if native:
            from cad.zero_vectors import extract_vector

            bands, inputs = extract_vector(
                Path(files[0]), dpi, frame_layer=frame_layer, reference=reference
            )
        else:
            if frame_layer or reference:
                raise ValueError("指定图框图层或外参仅适用于单张原生 CAD")
            bands, inputs = extract(files, dpi)
        material, weak, stats, faces = propose(bands, dpi)
        save(dest / "materials.png", material)
        save(dest / "review.png", weak.astype("u1") * 255)
        write(dest / "faces.json", faces)
        inks = drawing(bands)
        for name, a in inks.items():
            save(dest / (name + ".png"), a)
        save(dest / "preview.png", preview(material, inks))
        if compare:
            # Control keeps the same source, georeferencing and structural roles.
            # Only floor-detail, pattern and water-fill signals are withheld.
            stripped = {
                k: v
                for k, v in bands.items()
                if k not in ("floor", "paving", "deck", "pool_detail", "rubber", "track", "water")
            }
            save(dest / "structure_only.png", propose(stripped, dpi)[0])
        if engine != version(native):
            raise ValueError("运行期间程序发生变化")
        report = dict(
            schema="cad-only-v3",
            native=native,
            dpi=dpi,
            size=list(material.shape[::-1]),
            inputs=inputs,
            legend=LEGEND,
            unknown=255,
            engine=engine,
            samples=0,
            trained=False,
            releaseReady=False,
            inks=list(inks),
            materialDigest=fingerprint(material),
            control=compare,
            **stats,
        )
        report["files"] = {p.name: hash_file(p) for p in dest.iterdir()}
        write(dest / "prediction.json", report)
    return report


def verify(root):
    root = Path(root)
    doc = read(root / "prediction.json")
    names = {"materials.png", "review.png", "faces.json", "preview.png"}
    if doc["control"]:
        names.add("structure_only.png")
    layers = doc["inks"]
    if not layers or not set(layers) <= INKS.keys() or "structural" not in layers:
        raise ValueError("线稿清单无效")
    names.update(k + ".png" for k in layers)
    if (
        doc["schema"] != "cad-only-v3"
        or doc["samples"] != 0
        or doc["trained"] is not False
        or doc["releaseReady"] is not False
        or set(doc["files"]) != names
        or doc["legend"] != {str(k): v for k, v in LEGEND.items()}
        or doc["engine"] != version(doc["native"])
    ):
        raise ValueError("版本、图例或零样本声明不匹配")
    if any(
        (root / p).resolve().parent != root.resolve() or hash_file(root / p) != doc["files"][p]
        for p in names
    ):
        raise ValueError("封存文件变化")
    mat = load(root / "materials.png")
    if (
        mat.dtype != np.uint8
        or list(mat.shape[::-1]) != doc["size"]
        or fingerprint(mat) != doc["materialDigest"]
        or not set(np.unique(mat)) <= set(LEGEND) | {255}
    ):
        raise ValueError("材质图不一致")
    return doc, mat


def render(root, out):
    """Render a separately sealed proposal. The style library cannot affect inference."""
    from surface_output import export_registered

    root = Path(root)
    doc, mat = verify(root)
    inks = {k: load(root / (k + ".png")) for k in doc["inks"]}
    if any(a.shape != mat.shape or a.dtype != np.uint8 for a in inks.values()):
        raise ValueError("墨迹与材质不同框")
    with publish(out) as dest:
        digest = hash_file(root / "prediction.json")
        write(dest / "observations.json", dict(samples=[], prediction=digest))
        audit = dict(
            source=digest,
            owners=hash_file(root / "faces.json"),
            settings={"dpi": doc["dpi"]},
            materialDigest=doc["materialDigest"],
        )
        line = inks.pop("structural")
        export_registered(dest, root, dict(title="零样本彩平"), mat, LEGEND, inks, line, audit, None, None)
        if digest != hash_file(root / "prediction.json") or verify(root)[0] != doc:
            raise ValueError("出图期间预测发生变化")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("sheets", nargs="*", type=Path)
    option = parser.add_mutually_exclusive_group()
    option.add_argument("--render", type=Path)
    option.add_argument("--verify", type=Path)
    parser.add_argument("--dpi", type=int, default=200)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--frame-layer")
    parser.add_argument("--xref", type=Path, help="主图中唯一匹配的直属 CAD 外参")
    parser.add_argument("--compare", action="store_true")
    a = parser.parse_args()
    cv2.setNumThreads(3)
    if a.render or a.verify:
        if a.sheets or a.compare or a.frame_layer or a.xref:
            parser.error("复核和渲染不能引入新图纸")
        if a.verify:
            print(verify(a.verify)[0]["materialDigest"])
        elif a.out:
            render(a.render, a.out)
        else:
            parser.error("渲染须提供新的 --out")
    elif a.sheets and a.out:
        doc = generate(
            a.sheets, a.out, a.dpi, compare=a.compare, frame_layer=a.frame_layer, reference=a.xref
        )
        print(doc["size"], doc["faces"], doc["materialDigest"], flush=True)
    else:
        parser.error("需提供源 DWG、DXF 或同框分层 PDF 及新的 --out")


if __name__ == "__main__":
    main()
