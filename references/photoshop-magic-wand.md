# Photoshop Magic Wand Procedure

Use this reference only during the Photoshop interaction phase.

## Setup

1. Open the generated workspace PSD in Photoshop.
2. Fit the full canvas to screen and verify the A1 page edge is visible.
3. Keep `CAD线稿` visible.
4. Expand `选区辅助`; show one helper layer at a time.
5. Activate Magic Wand (`W`). In the options bar set:
   - Tolerance: start at `0`; increase only to `8` or `16` for antialiased white regions.
   - Anti-alias: on.
   - Contiguous: on.
   - Sample All Layers: off.

## Selection passes

- Building: use `魔棒辅助-建筑边界`; click inside each building footprint and Shift-click to add footprints.
- Hardscape: use `魔棒辅助-硬质边界`; click only inside paving, road, or runway regions.
- Green: use `魔棒辅助-绿化边界`; click grass/planting regions after building and hardscape are committed.
- Water: use `魔棒辅助-水体边界` when available.

After each pass, run a generated commit JSX. Do not paint or paste a premade colored PNG.

## Verification

- Inspect at 100% zoom with the fill layer at 50% opacity temporarily.
- The fill edge must sit directly below the visible PDF line with no translation.
- Toggle the helper layer and base lineart alternately. Their page edges and line intersections must remain stationary.
- If a selection reaches the page border unexpectedly, the CAD boundary is open. Cancel the selection and repair the DWG.

## Computer-control guidance

Use the Windows computer-control capability for actual Magic Wand clicks. Take a fresh Photoshop window snapshot before clicking. Use Shift-click to add regions and verify the marching-ants boundary before executing the commit JSX.

When desktop scaling makes screen coordinates unstable, render `assets/magic_wand_points_template.jsx` with Photoshop document-pixel points. The template still invokes Photoshop's native Magic Wand Action Manager event; it stores each seed selection temporarily, checks it against the A1 page edge, unions valid selections, and removes the temporary channels.
