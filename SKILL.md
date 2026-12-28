---
name: cad-landscape-color-plan-v2
description: Convert an AutoCAD landscape DWG into an aligned A1 600 dpi layered Photoshop color-plan PSD. Use for CAD 景观彩平、DWG 转 PSD、建筑/硬质/塑胶/草坪/灌木/水体自动分区、三灰铺装识别、参考 PSD 图层样式迁移，以及要求以 0000-tukuang 为统一图框并用 Photoshop 原生魔棒填色的工作流。
---

# CAD-Photoshop Landscape Masterplan - 景观彩平自动化 Skill

## 选择入口

用户指定 V3、对象工坊、莆田模板或中空线连续填充时，先读 [V3 说明](workflow_v3/README.md)，从 `workflow_v3` 运行。区分材质预览与 Photoshop 实际导出，保留人工确认和待核状态。图纸、门头、复核坐标与母版素材仅从本地加载。

下文适用于原有的 A1 PDF 与 Photoshop 魔棒流程。

从同一个 AutoCAD 原生主 PDF 构建全部交付物。只把当前 DWG 的几何用于新项目；禁止把参考彩图、参考项目像素或外部彩色蒙版作为填色结果。

## 不可破坏的约束

- 把 `0000-tukuang` 作为唯一打印窗口，并让它出现在每个语义 PDF 中。
- 使用 AutoCAD PDF 打印器生成带 OCG 图层信息的 A1 单页主 PDF。
- 设置 `PlotWithLineweights=false`；保持 Photoshop 线稿图层 100% 不透明。
- 只修改主 PDF 的 OCG 可见性来生成语义 PDF；不得改变页面盒、旋转、比例或坐标。
- 在 Photoshop 以 600 dpi、`MediaBox` 导入；不得裁剪、适配、平移或通过剪贴板粘贴稀疏图层。
- 仅使用 Photoshop 原生连续魔棒选区生成填色。
- 从参考 PSD 只复制 Layer Effects，保留目标 CAD 生成的像素和选区。
- PDF 对齐、Photoshop 注册或选区边界验收失败时停止，不得手工挪动图层补偿。

## 阶段一：扫描并让用户确认图层

先要求用户保存当前 DWG，再运行：

```powershell
python scripts/run_pipeline.py `
  --dwg "C:\path\project.dwg" `
  --output-dir "C:\path\output"
```

该命令只能生成 `dwg-manifest.json`、`resolved-layers.json`、`layer-plan.json` 和 `layer-plan.md`，然后停止。

向用户展示 `layer-plan.md` 中的完整图层列表、基础完整线稿、单独导出图层和未解析必需角色。逐项确认需要保留、删除或新增的图层。将确认结果写回 JSON，并把 `status` 改为 `confirmed`。不得把默认配置视为用户已经批准。

`select_all`、`select_building`、`select_hard` 和 `select_green` 必须启用且非空。`0000-tukuang` 固定加入所有导出，不能从方案中删除。

若实际项目明确使用不同名称的单一闭合图框，例如 `000-tukuang`，允许在扫描和正式生成时都显式传入 `--frame-layer "000-tukuang"`。把该真实图层写入 manifest、layer-plan 和每个语义 PDF 的注册元数据；不得静默猜测别名，也不得在确认后更换图框。

检查器记录 DWG SHA-256、图层状态、总实体数和图框内实体数。确认后再次扫描并核对哈希；DWG 发生变化时废弃旧方案并重新确认。

## 阶段二：生成 PDF、选区和 PSD

```powershell
python scripts/run_pipeline.py `
  --dwg "C:\path\project.dwg" `
  --output-dir "C:\path\output" `
  --layer-plan "C:\path\output\layer-plan.json" `
  --confirm-layer-plan `
  --reference-psd "C:\path\reference-style.psd" `
  --hard-material-mode visual `
  --execute-photoshop
```

按顺序执行：

1. 在源 DWG 同目录创建唯一临时副本，使相对 Xref 仍可解析；始终保留源文件不变。
2. 解析确认后的图层角色和兼容别名。
3. 以 `0000-tukuang` 打印一个 AutoCAD 原生 A1 主 PDF。
4. 通过 OCG 可见性生成同坐标语义 PDF，并验证页面盒和注册图层。
5. 以 150 dpi 栅格进行拓扑分析、场地范围裁切和种子点分类。
6. 生成与 A1 页面相同的 600 dpi 二值魔棒辅助 PDF。
7. 在一个持久 Photoshop MCP 会话中分批导入 PDF，每个导入作为短事务执行。
8. 对建筑、浅灰硬质、中灰硬质、深灰硬质、普通硬质、跑道塑胶、草坪、灌木和水体逐类执行原生魔棒。
9. 比较 Photoshop 实际选区边界和预测边界，只提交通过验收的区域；每类结束后保存工作 PSD。
10. 从参考 PSD 复制图层效果，保存最终 PSD、预览和 QA 报告。

让分类事务只创建语义填色层。铺装、跑道和水景纹理使用已经按 CAD 语义隔离的同源 PDF，在最终化阶段独立叠加和控制透明度；不要让纹理蒙版失败回滚一整类已验收魔棒选区。

使用 `--hard-material-mode hatch` 读取可用的 Hatch `PatternName` 和样式。无法稳定读取 Hatch 对象时使用 `visual`：在每个硬质魔棒区域内计算同源铺装线稿密度，聚类为浅灰、中灰和深灰，并保留聚类报告供设计师确认。

## 默认 CAD 语义

基础可见线稿默认包含：

- `0`
- `1-跑道图案`
- `1-铺装边界`
- `1-铺装分隔`
- `1-排水线`
- `0-建筑轮廓线`
- `1-构筑物（墙体）`
- `1-草坪边界`
- `0000-tukuang`

将 `0-建筑首层` 作为独立线稿导出。将铺装排版、跑道/塑胶图案、草坪线、草灌线、水底铺装等放入独立纹理或隐藏证据 PDF。把项目特有名称放在 `assets/default-config.json`，不要写死在 JSX 中。

分类优先级：建筑、跑道塑胶、水体、草坪/灌木、硬质、回退。铺装排版证据表示硬质，水底铺装证据表示水体。使用 `site_boundary` 限制项目范围；场外区域不得使用绿化回退。

## Photoshop 图层结构

创建并保留：

- `建筑`
- `硬质/浅灰铺装`
- `硬质/中灰铺装`
- `硬质/深灰铺装`
- `塑胶/跑道塑胶填色`
- `绿化/草坪填色`
- `绿化/灌木填色`
- `水体`
- `CAD线稿`
- `选区辅助`
- 隐藏的 `参考材质库-模型0707`

保持 `CAD-基础线稿（0图层+0000-tukuang）` 在最上层。以 100% 不透明度显示细线；线条粗细必须通过 AutoCAD 的无打印线宽 PDF 解决。

## 魔棒规则

在执行某一类时，只显示 `魔棒辅助-统一闭合边界`，使用：

- Tolerance: `0`
- Anti-alias: 开
- Contiguous: 开
- Sample All Layers: 关

对每个 600 dpi 种子点尝试中心点及最多 8 个小范围偏移，解决种子落在线条抗锯齿边缘的问题。只有实际边界与预测边界一致时才填色。记录种子、选中偏移、预测边界、实际边界、面积和拒绝原因。

不得用扩大大选区、移动 PDF 或降低线稿透明度掩盖开放边界。宽边界造成白缝时，使用独立的中心线/闭合辅助层做魔棒，完整边界只用于可见 `CAD线稿`。

## 参考样式

`photoshop-apply-reference-styles.jsx` 使用 Photoshop `CpFX/PaFX`。默认把参考 PSD 中的七类材质映射到草坪、灌木、浅灰铺装、中灰铺装、深灰铺装、跑道塑胶和水体。

不复制源图层像素、蒙版、变换或坐标。每个样式还应在隐藏材质库中建立空白模板层。`photoshop-reference-style-report.txt` 必须显示全部映射为 `applied`，否则停止最终交付。

超大参考 PSD 可能与 A1 600 dpi 目标文档共同耗尽 Photoshop 内存。优先准备只保留上述样式图层的轻量参考 PSD，并保证图层路径不变。

## 恢复长流程

每完成一个分类，`apply_classification_template.jsx` 都保存工作 PSD 并清理历史缓存。

样式迁移或最终保存失败，而分类已全部完成时运行：

```powershell
python scripts/run_photoshop_pipeline.py `
  --job "C:\path\output\photoshop-job.json" `
  --output-dir "C:\path\output" `
  --resume-finalize
```

工作 PSD 已存在但需要继续分类时可使用 `--resume-workspace`。先读取 `photoshop-classification-reports`，避免重复创建已完成类别。

## 必须检查的输出

- `layer-plan.md/json`
- `dwg-manifest.json`
- `skipped-semantic-layers.json`
- `pdf-alignment-report.json`
- `region-classification*.json` 和预览图
- `photoshop-registration-report.txt`
- `photoshop-classification-reports/*.txt`
- `photoshop-reference-style-report.txt`
- 工作 PSD、最终 PSD 和最终预览

## 失败规则

- 缺少 `0000-tukuang` 或必需语义角色：停止并报告精确图层名。
- 用户尚未确认图层方案：只生成审核文件并停止。
- DWG 哈希变化：废弃确认结果并重新扫描。
- 有图框内实体的图层未出现在主 PDF OCG：停止；只有图框内实体数为零时才能记录后跳过。
- PDF 页面盒、旋转或 600 dpi Photoshop 画布尺寸不一致：丢弃 Photoshop 文档，不允许手工对齐。不要比较不同语义图层的整体非透明像素外包框；内容范围不同是正常现象，坐标注册由同源页面盒、共同图框和直接图层复制共同保证。
- 魔棒到达页面外部或合并意外区域：拒绝并报告 CAD 闭合问题。
- 参考样式源层缺失：停止，不得用相似名称静默替代。
- 灌木等证据为空：保留空语义层并报告，不得凭空推断内容。
- 即使灌木证据为空，也要保留可承载参考图层样式的空 `灌木填色` 层，使 PSD 语义结构和样式合同完整。
- Photoshop MCP 传输超时：等待 JSX 标记文件；不得立即重复启动同一阶段。
- 样式阶段内存不足：从已保存工作 PSD 恢复，并改用轻量参考 PSD。

执行 Photoshop 阶段前读取 [references/photoshop-magic-wand.md](references/photoshop-magic-wand.md)。排查风险或发布前读取 [references/adversarial-review.md](references/adversarial-review.md)。
