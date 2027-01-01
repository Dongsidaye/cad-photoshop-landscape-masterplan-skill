"""Read vector CAD PDF optional-content groups without rendering a colour plan."""

import re
import unicodedata
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
from studio.common import hash_file

# Exact, intentionally small vocabulary. In particular, water paving is not
# paving, an architectural outline is not a basement, and fire access is not
# evidence of a finished road. Unknown layers are never used as default cuts.
NAMES = {
    "frame": "tk tukuang 彩平出图框 出图图框",
    "context": "现状综合",
    "existing": "现状道路 市政道路",
    "residential": "填充户型 建筑填充",
    "kerb": "c-road 铺装边界 景观道路 小区道路 路缘线 道路边界 kerb curb",
    "joint": "铺装分隔 铺装分割 铺装分割线 铺装分隔线",
    "paving": "铺装排版 铺装填充线 pavinghatch",
    "turf": "草坪边界 草灌线 草坪分界 草灌分界线",
    "plant": "草坪 草坪填充 绿化范围 模纹绿篱 花境 种植范围",
    "wall": "构筑物(墙体) 围墙 景墙 墙体",
    "building": "建筑轮廓线 建筑轮廓 建筑外轮廓",
    "floor": "户型1 户型2 建筑首层 首层平面 建筑首层平面",
    "pool": "水池边界 水面边界 水体边界",
    "water": "水 水面 水体 景观水系",
    "rim": "构筑物(水景) 水景边界",
    "pool_detail": "水景铺装排版 水景铺装填充 水池铺装排版 池底排版",
    "deck": "木铺装 木平台",
    "rubber": "塑胶图案 塑胶面层",
    "track": "跑道图案 跑道标线",
    "site": "a-红线 红线 用地红线 地块红线",
    "detail": "喷泉 设施点位(器械) 景石 置石 家具设施 设施点位(家具) 构筑物(廊架)",
}
ROLE = {name: key for key, names in NAMES.items() for name in names.split()}


def role(name):
    token = unicodedata.normalize("NFKC", name).casefold().split("|")[-1]
    token = re.split(r"\$[0-9]+\$", token)[-1]
    token = re.sub(r"\s+", "", token)
    return ROLE.get(re.sub(r"^\d+[-_.]", "", token))


def isolate(doc, names, dpi):
    import pymupdf as pdf

    for row in doc.layer_ui_configs():
        on = row["text"] in names
        if bool(row["on"]) != on:
            doc.set_layer_ui_config(row["number"], 0 if on else 2)
    if {r["text"] for r in doc.layer_ui_configs() if r["on"]} != set(names):
        raise ValueError("无法隔离 CAD 图层，请检查嵌套图层与可见性")
    pix = doc[0].get_pixmap(dpi=dpi, colorspace=pdf.csGRAY, alpha=False, annots=False)
    return np.frombuffer(pix.samples_mv, np.uint8).reshape(pix.height, pix.width).copy()


def extract(files, dpi):
    import pymupdf as pdf

    if not files or type(dpi) is not int or not 96 <= dpi <= 600:
        raise ValueError("需提供原生 CAD 分层 PDF，分辨率 96 至 600 dpi")
    bands, records, frame = {}, [], None
    plot_box = None
    for name in files:
        path = Path(name)
        if path.suffix.lower() != ".pdf" or not path.is_file():
            raise ValueError("仅接受原生 CAD 分层 PDF")
        digest = hash_file(path)
        with pdf.open(path) as doc:
            if not doc.is_pdf or len(doc) != 1 or doc.needs_pass or doc[0].get_images():
                raise ValueError("需单页、无底图的矢量 CAD 图纸")
            page = doc[0]
            size = tuple(page.rect) + tuple(page.cropbox) + (page.rotation,)
            if frame is not None and frame != size:
                raise ValueError("补图的图框、裁剪或方向不一致")
            frame = size
            proposed = np.ceil(np.array(page.rect[2:]) * dpi / 72)
            if proposed.prod() > 60000000 or proposed.max() > 20000:
                raise ValueError("图框过大，请降低 dpi 后再试")
            groups = defaultdict(set)
            skipped = []
            for item in doc.layer_ui_configs():
                layer = item["text"]
                category = role(layer)
                if category and item["on"]:
                    groups[category].add(layer)
                else:
                    skipped.append(layer)
            if not groups:
                raise ValueError("未找到支持的 CAD 可见图层")
            blank = isolate(doc, set(), dpi)
            used = {}
            for key, layers in sorted(groups.items()):
                ink = cv2.absdiff(blank, isolate(doc, layers, dpi))
                if not cv2.countNonZero(ink):
                    continue
                if key == "frame":
                    box = cv2.boundingRect(ink)
                    if plot_box and max(abs(a - b) for a, b in zip(plot_box, box)) > max(
                        2, round(dpi / 50)
                    ):
                        raise ValueError("同纸型的图框位置或范围不一致，请核对视口")
                    plot_box = box
                if key in bands:
                    cv2.max(bands[key], ink, dst=bands[key])
                else:
                    bands[key] = ink
                used[key] = sorted(layers)
            if not used or hash_file(path) != digest:
                raise ValueError("图层为空或读取期间图纸发生变化")
            records.append(dict(sha256=digest, layers=used, ignored=sorted(skipped)))
    if not {"kerb", "building", "turf", "joint", "wall", "residential"}.intersection(bands):
        raise ValueError("缺少可用于围合的轮廓图层")
    return bands, records
