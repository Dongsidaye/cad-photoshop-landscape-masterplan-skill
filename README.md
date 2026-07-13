# CAD Landscape Color Plan Skill

将 AutoCAD 景观总平 DWG 转为 A1/600dpi、可编辑的 Photoshop 景观彩平 PSD。

## What It Produces

- 以 `0000-tukuang` 为唯一打印范围的原生 CAD PDF。
- 对齐的 Photoshop 分组：建筑、硬质三灰、绿化、塑胶、水体、CAD 线稿和选区辅助。
- 独立 `CAD-建筑首层`、`1-排水线` 基础线稿、跑道塑胶填色、草坪和灌木填色。
- 从参考 PSD 复制 Layer Effects，不复制参考项目的像素、蒙版或坐标。

## Run

```powershell
python scripts/run_pipeline.py `
  --dwg "C:\path\project.dwg" `
  --output-dir "C:\path\output" `
  --reference-psd "C:\path\reference.psd" `
  --hard-material-mode visual `
  --execute-photoshop
```

Use `--hard-material-mode hatch` when AutoCAD Hatch metadata is available. Use `visual` when only aligned paving linework can be inspected; it clusters hardscape texture density into light, medium, and dark paving groups before Photoshop Magic Wand fills are made.

See [SKILL.md](SKILL.md) for the full workflow and failure rules.
