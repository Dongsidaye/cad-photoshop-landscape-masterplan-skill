#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

if __package__:
    from ._common import PIPELINE_REQUIRED_EXPORTS
else:
    from _common import PIPELINE_REQUIRED_EXPORTS


EXPORT_META = {
    "select_all": ("统一闭合选区辅助线稿", "Photoshop 魔棒的共同闭合边界，必须覆盖需要填色的全部区域。", True),
    "building_first_floor": ("建筑首层线稿", "作为 CAD-建筑首层 以 100% 不透明度叠加。", False),
    "select_building": ("建筑选区辅助线稿", "仅用于 Photoshop 魔棒生成建筑面。", True),
    "select_hard": ("硬质选区辅助线稿", "仅用于 Photoshop 魔棒生成硬质面。", True),
    "select_green": ("绿化选区辅助线稿", "仅用于 Photoshop 魔棒生成草坪和灌木面。", True),
    "select_water": ("水体选区辅助线稿", "仅用于 Photoshop 魔棒生成水体面。", True),
    "texture_hard": ("硬质铺装排版", "叠加到硬质填色上，或用于三类铺装识别。", False),
    "texture_runway": ("跑道图案", "叠加到跑道塑胶填色上。", False),
    "texture_lawn": ("草坪纹理", "叠加到草坪填色上。", False),
    "texture_shrub": ("灌木纹理", "叠加到灌木填色上。", False),
    "texture_water": ("水体纹理", "叠加到水体填色上。", False),
}


def markdown_cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def write_review(path: Path, plan: dict) -> Path:
    review = path.with_suffix(".md")
    lines = [
        "# CAD 图层导出确认单",
        "",
        f"- DWG: `{plan['dwg']}`",
        f"- 状态: `{plan['status']}`",
        f"- 对齐图框: `{plan['frame_layer']}`",
        f"- 图层总数: {len(plan['all_open_dwg_layers'])}",
        "",
        "## 基础完整线稿",
        "",
    ]
    lines.extend(f"- `{markdown_cell(layer)}`" for layer in plan["base_lineart"]["layers"])
    lines.extend(["", "## 单独导出与辅助线稿", "", "| Role | 名称 | 必需 | 启用 | 图层 |", "|---|---|---:|---:|---|"])
    for item in plan["individual_exports"]:
        layer_text = "<br>".join(f"`{markdown_cell(layer)}`" for layer in item["layers"]) or "（未配置）"
        lines.append(
            f"| `{markdown_cell(item['role'])}` | {markdown_cell(item['label'])} | "
            f"{'是' if item['required_for_pipeline'] else '否'} | {'是' if item['enabled'] else '否'} | {layer_text} |"
        )
    lines.extend(["", "首层默认包含已解析的同名外参。需要排除时，移除相应的完整图层名，并将该项的 `include_xref_equivalents` 设为 `false`。"])
    lines.extend(["", "## 当前 DWG 全部图层", ""])
    lines.extend(f"{index}. `{markdown_cell(layer)}`" for index, layer in enumerate(plan["all_open_dwg_layers"], 1))
    lines.extend(["", "## 未解析的默认图层", ""])
    if plan["unresolved_required_roles"]:
        for item in plan["unresolved_required_roles"]:
            lines.append(f"- `{markdown_cell(item['role'])}`: {', '.join(f'`{markdown_cell(name)}`' for name in item['missing'])}")
    else:
        lines.append("- 无")
    lines.extend(["", "> 修改 JSON 确认单中的 layers/enabled 后，将 status 改为 confirmed；Markdown 文件仅用于阅读。", ""])
    review.write_text("\n".join(lines), encoding="utf-8")
    return review


def main() -> None:
    parser = argparse.ArgumentParser(description="Create the user-confirmed CAD layer export plan.")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--resolved-layers", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    resolved = json.loads(Path(args.resolved_layers).read_text(encoding="utf-8"))
    frame = manifest["frame_layer"]
    roles: dict[str, list[str]] = resolved["roles"]
    exports = []
    for role, layers in roles.items():
        if role == "base_lineart" or not layers:
            if role == "base_lineart":
                continue
        label, purpose, helper = EXPORT_META.get(
            role,
            (role, "供语义识别和 Photoshop 图层构建使用。", True),
        )
        exports.append({
            "role": role,
            "label": label,
            "purpose": purpose,
            "hidden_helper": helper,
            "required_for_pipeline": role in PIPELINE_REQUIRED_EXPORTS,
            "enabled": bool(layers),
            "layers": layers,
            "include_xref_equivalents": role == "building_first_floor",
        })

    plan = {
        "schema_version": 1,
        "status": "pending_user_confirmation",
        "confirmation_note": "请核对全部图层、基础线稿和单独导出项。修改 layers/enabled 后，把 status 改为 confirmed；未经确认不得打印 PDF 或生成 PSD。",
        "dwg": manifest["dwg"],
        "dwg_sha256": manifest.get("dwg_sha256"),
        "frame_layer": frame,
        "all_open_dwg_layers": manifest["layers"],
        "recognized_export_roles": [role for role in roles if role != "base_lineart"],
        "base_lineart": {
            "label": "基础完整线稿（PSD 顶层 CAD 线稿）",
            "purpose": "可见的最终 CAD 线稿。0000-tukuang 会自动附加到每个 PDF，仅用于对齐。",
            "layers": roles.get("base_lineart", []),
        },
        "individual_exports": exports,
        "unresolved_required_roles": resolved.get("errors", []),
    }
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    review = write_review(output, plan)
    print(output)
    print(review)


if __name__ == "__main__":
    main()
