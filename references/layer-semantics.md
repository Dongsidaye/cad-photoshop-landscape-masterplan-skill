# Layer Semantics

The exact base-line requirement is:

- `1-跑道图案`
- `1-铺装边界`
- `1-铺装分隔`
- `0-建筑轮廓线`
- `1-构筑物（墙体）`
- `1-草坪边界`

Treat ASCII and full-width parentheses as aliases only for `1-构筑物（墙体）`. Do not silently alias unrelated layer names.

Role guidance:

- Building selection: building outline plus wall layers.
- Hardscape selection: runway, paving boundary, paving division, and lawn boundary lines.
- Green selection: lawn, paving, and building boundaries.
- Hard texture: paving layout/pattern layers.
- Green texture: contour, grass/shrub, groundcover, hedge, flower-border, and terrain layers.
- Water selection: water feature, water body, pool boundary, or explicitly named water layers.

Resolve names from the actual DWG manifest before plotting. Report missing required layers rather than guessing.
