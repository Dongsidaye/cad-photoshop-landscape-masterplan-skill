# CAD Landscape Color Plan Skill

Convert an AutoCAD landscape DWG into an aligned A1/600dpi layered Photoshop color plan.

## Required workflow

1. Save the active DWG in AutoCAD, then scan its layer table and generate a review plan:

```powershell
python scripts/run_pipeline.py `
  --dwg "C:\path\project.dwg" `
  --output-dir "C:\path\output"
```

2. Review `C:\path\output\layer-plan.json` with the user. It lists every layer in the DWG, the visible base linework, and each separate semantic PDF. Edit it as agreed and change `status` to `confirmed`.

3. Generate the native PDF, Magic Wand selections, styles, and PSD only after confirmation:

```powershell
python scripts/run_pipeline.py `
  --dwg "C:\path\project.dwg" `
  --output-dir "C:\path\output" `
  --layer-plan "C:\path\output\layer-plan.json" `
  --confirm-layer-plan `
  --reference-psd "C:\path\reference.psd" `
  --hard-material-mode visual `
  --execute-photoshop
```

`0000-tukuang` is locked as the common PDF registration frame. The plan requires nonempty `select_all`, `select_building`, `select_hard`, and `select_green` helpers. The DWG revision fingerprint is checked again before plotting.

Use `--hard-material-mode hatch` when CAD Hatch metadata can distinguish the three hardscape materials; use `visual` when aligned paving linework must be visually clustered.

See [SKILL.md](SKILL.md) for the full workflow, Photoshop layer structure, and failure rules.
