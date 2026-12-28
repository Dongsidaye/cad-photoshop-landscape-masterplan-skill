"""Compose the editable Putian style comparison sheet."""

import os
from itertools import groupby
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from layers import Artwork


WIDTH = 3400
MARGIN = 90
COLUMNS = 5
GAP = 20
CARD_WIDTH = (WIDTH - MARGIN * 2 - (COLUMNS - 1) * GAP) // COLUMNS
CARD_HEIGHT = 407
HEADER_HEIGHT = 203
ACCENTS = ("#696F70", "#AC4242", "#D5893C", "#C69D20", "#548449", "#4776A2", "#70568E", "#737471")
LABELS = ("无", "红", "橙", "黄", "绿", "蓝", "紫", "灰")


def _font(size, bold=False):
    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    names = ("msyhbd.ttc", "simhei.ttf") if bold else ("msyh.ttc", "simhei.ttf")
    for name in names:
        if (fonts / name).is_file():
            return ImageFont.truetype(str(fonts / name), size)
    raise FileNotFoundError("找不到可用的中文色板字体")


def _text(draw, at, content, size, bounds, *, bold=False):
    font = _font(size, bold)
    ink = draw.textbbox(at, content, font=font, anchor="lt")
    if not (bounds[0] <= ink[0] <= ink[2] <= bounds[2]
            and bounds[1] <= ink[1] <= ink[3] <= bounds[3]):
        raise ValueError(f"色板文字超出范围：{content} {ink} / {bounds}")
    draw.text(at, content, fill=255, font=font, anchor="lt")


def _specimen(draw, row, box):
    left, top, right, bottom = box
    x, y = (left + right) // 2, (top + bottom) // 2
    if row["path"].startswith("乔木/"):
        x += 20
        y += 19
        for u,v,r in [(-104,14,48),(7,-5,69),(120,15,39)]:
            draw.ellipse((x+u-r,y+v-r,x+u+r,y+v+r),fill=255)
    elif row["id"] in (37, 56, 296):
        y += 17
        draw.line([(x - 203, y + 46), (x - 100, y - 36), (x + 90, y - 36),
                   (x + 198, y + 42)], fill=255, width=16, joint="curve")
        draw.line([(x - 103, y + 39), (x + 90, y + 39)], fill=255, width=10)
    elif row["id"] in (144,168):
        draw.polygon([(x+u,y+v) for u,v in ((-201,-62),(-64,-62),(-64,-31),(69,-31),(69,-62),
                     (201,-62),(201,65),(124,65),(124,38),(-119,38),(-119,65),(-201,65))],fill=255)
    else:
        draw.rounded_rectangle((x - 235, y - 84, x + 235, y + 84), radius=36, fill=255)
        draw.ellipse((x + 120, y - 29, x + 178, y + 29), fill=0)


def swatches(lib):
    """Build one independent geometry test for each native layer effect source."""
    rows = [row for row in lib.catalog["layers"] if row["id"] in lib.fx]
    if len(rows) != 35 or any(row["group"] or not row["rgb"] for row in rows):
        raise ValueError("母版须提供 35 套具有底色的原生样式")
    categories = [(key, list(rows)) for key, rows in
                  groupby(rows, key=lambda row: row["path"].split("/", 1)[0])]
    height = HEADER_HEIGHT + MARGIN + ((len(rows)+COLUMNS-1)//COLUMNS)*(CARD_HEIGHT+GAP)
    art = Artwork(lib, "样式色板", WIDTH, height, 600, "swatches")
    art.meta["swatches"] = []

    def plane():
        image = Image.new("L", (WIDTH, height))
        return image, ImageDraw.Draw(image)

    def add_mask(parent, name, rgb, image, role):
        art.add(parent, name=name, label=0, rgb=rgb, mask=np.asarray(image), role=role)

    title, title_draw = plane()
    subtitle, subtitle_draw = plane()
    cards, card_draw = plane()
    fields, field_draw = plane()
    board = (MARGIN, 36, WIDTH - MARGIN, height - MARGIN)
    _text(title_draw, (MARGIN, 51), "莆田标准样式色板", 64, board, bold=True)
    _text(subtitle_draw, (MARGIN + 2, 128), "35 套原生图层样式   /   59 项效果   /   14 个内嵌图案", 28, board)
    _text(subtitle_draw, (WIDTH-1210, 111), "色值取自底层像素采样。几何试片展示样式，乔木仅示意投影与叠色。", 31, board)
    subtitle_draw.rectangle((MARGIN, 178, WIDTH - MARGIN - 1, 179), fill=255)

    layout = []
    stripes = {k:plane() for k in {r["label"] for r in rows}}
    offset = 0
    for category, rows in categories:
        placements = []
        for slot, row in enumerate(rows,offset):
            x = MARGIN + slot % COLUMNS * (CARD_WIDTH + GAP)
            top = HEADER_HEIGHT + slot // COLUMNS * (CARD_HEIGHT + GAP)
            box = (x + 21, top + 101, x + CARD_WIDTH - 21, top + CARD_HEIGHT - 49)
            card = (x, top, x + CARD_WIDTH, top + CARD_HEIGHT)
            card_draw.rounded_rectangle((x, top, card[2] - 1, card[3] - 1), radius=15, fill=255)
            field_draw.rounded_rectangle((box[0], box[1], box[2] - 1, box[3] - 1), radius=10, fill=255)
            local = (x + 20, top + 15, card[2] - 20, card[3] - 6)
            _text(title_draw, (x + 21, top + 17), row["name"], 36, local, bold=True)
            _text(subtitle_draw, (x + 21, top + 62), " · ".join(row["fx"]), 25, local)
            group = " / ".join(row["path"].split("/")[:-1])
            _text(subtitle_draw, (x + CARD_WIDTH - 285, top + 24), group, 25, local)
            tag = f"底色 {row['rgb']}     /     {LABELS[row['label']]}色标签     /     ID {row['id']}"
            _text(subtitle_draw, (x + 22, top + CARD_HEIGHT - 38), tag, 24, local)
            stripes[row["label"]][1].rounded_rectangle((x+CARD_WIDTH-35,top+20,x+CARD_WIDTH-22,top+51),4,fill=255)
            placements.append((row, box))
        layout.append((category, placements))
        offset += len(rows)

    print_group = art.add("", name="色板文字", label=0, group=True)
    add_mask(print_group, "标题与样式名称", "#27302D", title, "色板文字")
    add_mask(print_group, "效果与底色标签", "#4F5653", subtitle, "色板文字")
    for k,(im,_) in sorted(stripes.items()):
        add_mask(print_group, LABELS[k]+"色标签", ACCENTS[k], im, "色板图例")
    specimen, specimen_draw = plane()
    groups = {r["path"]:r["id"] for r in lib.items.values() if r["group"]}
    for category, placements in layout:
        art.add("",groups[category],group=True)
        for row, box in placements:
            category_group=row["path"].rsplit("/",1)[0]
            if category_group not in art.parents:
                art.add(category,groups[category_group],group=True)
            _specimen(specimen_draw, row, box)
            art.add(category_group, row["id"], mask=np.asarray(specimen), role="母版样式试片",
                    blend=row["blend"])
            specimen_draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=0)
            art.meta["swatches"].append({"source": row["id"], "box": list(box)})
    add_mask("", "效果测试底色", "#9CA3A0", fields, "色板衬底")
    add_mask("", "分区底纸", "#F8F7F3", cards, "色板衬底")
    art.add("", name="色板底纸", label=0, rgb="#E6E7E0", role="色板衬底")
    return art
