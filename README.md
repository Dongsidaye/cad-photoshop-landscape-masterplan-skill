# CAD-Photoshop Landscape Masterplan - 景观彩平自动化 Skill

## V3 工作流

[V3 操作说明与测试](workflow_v3/README.md) · [材质判定](workflow_v3/continuity.py) · [Photoshop 导出](workflow_v3/workflow.py)

V3 新增对象工坊项目和 CAD 几何输入。中空线随相邻地面填满，植带沿路缘局部切分。导出时按母版组织图层，保留可编辑填充、蒙版和原生图层效果。材质复核可以独立运行。完整样式导出需要本地授权的匹配样式库和 Photoshop。

## 原有 A1 PDF 与魔棒流程

一套面向景观设计工作流的 Codex Skill：将 AutoCAD DWG 转换为严格对齐、可继续编辑的 A1 600 dpi 分层 Photoshop 彩平 PSD。

它不把参考彩平贴到新项目上，也不依赖手工移动图层对齐。几何来自当前 DWG，所有 PDF 共享 `0000-tukuang` 图框，填色由 Photoshop 原生连续魔棒选区生成，材质只从参考 PSD 复制图层样式。

## 核心功能

1. **先扫描、后确认图层**
   - 读取 DWG 中全部图层、开关/冻结/打印状态、实体数量和图框内实体数量。
   - 生成可编辑的 `layer-plan.json` 和便于人工审核的 `layer-plan.md`。
   - 用户确认基础完整线稿、独立导出图层和语义辅助图层后，流程才允许继续。

2. **保护源 DWG**
   - 检查和打印仅操作与源文件同目录的临时副本，保持相对 Xref 路径可用。
   - 用 SHA-256 指纹校验“确认图层时的 DWG”和“正式打印时的 DWG”是否为同一版本。

3. **AutoCAD 原生 PDF 精确出图**
   - 以 `0000-tukuang` 的矩形作为所有输出的唯一窗口。
   - 使用 AutoCAD PDF 打印器生成 A1 单页、带 OCG 图层信息的主 PDF。
   - 关闭线宽打印，保证 Photoshop 中 100% 不透明度显示时仍是细线稿。

4. **同源语义 PDF 与强制对齐**
   - 从同一主 PDF 切换 OCG 可见性，派生建筑、硬质、绿化、水体、铺装纹理等语义 PDF。
   - 每张 PDF 都保留 `0000-tukuang`；不改变 `MediaBox`、`CropBox`、旋转、比例或坐标。
   - 页面几何或注册图层不一致时立即停止，禁止在 Photoshop 中手工挪动补偿。

5. **建筑/硬质/塑胶/草坪/灌木/水体自动分区**
   - 建筑、跑道塑胶、草坪、灌木和水体生成独立面。
   - 硬质支持按 CAD Hatch 元数据识别，也支持根据铺装排版线稿视觉聚类为浅灰、中灰、深灰三类。
   - 可使用项目红线限制分类范围，避免图框内场外区域被误填为草坪。

6. **Photoshop 原生魔棒填色**
   - 从闭合分析结果生成与 A1 页面完全同尺寸的 600 dpi 二值魔棒辅助 PDF。
   - Photoshop 以 `Tolerance=0`、`Contiguous=true`、`Sample All Layers=false` 执行真实魔棒选择。
   - 每个选区都对比预测边界和 Photoshop 实际边界；不一致的区域只记录，不强制填色。

7. **可编辑的语义分层 PSD**
   - 保留 `建筑`、`硬质/浅灰铺装`、`硬质/中灰铺装`、`硬质/深灰铺装`、`塑胶`、`绿化/草坪`、`绿化/灌木`、`水体`、`CAD线稿`、`选区辅助` 等图层组。
   - `0-建筑首层`、铺装排版、跑道图案、草灌线和水景纹理按 CAD 语义独立叠加。
   - 参考 PSD 只通过 Photoshop `CpFX/PaFX` 复制图层效果，不复制参考项目像素、蒙版或坐标。

8. **长流程检查点与恢复**
   - Photoshop 导入拆成短事务，避免 MCP 单次脚本超时掩盖真实执行状态。
   - 每完成一个分类就保存工作 PSD，并清理历史缓存，降低 A1 600 dpi 文档的内存压力。
   - 样式迁移或收尾失败后可从工作 PSD 继续，无需重新跑 AutoCAD 和 581 个选区。

9. **可审计 QA 输出**
   - 输出图层解析、PDF 对齐、分类预览、每类魔棒接受/拒绝记录、注册检查和样式迁移报告。
   - 空图层、图框外图层、开放边界、跨类污染和参考样式缺失都有明确失败或跳过记录。

## 工作原理

```mermaid
flowchart LR
    A[DWG 图层扫描] --> B[用户确认 layer-plan]
    B --> C[同目录安全副本]
    C --> D[AutoCAD 原生 A1 主 PDF]
    D --> E[同源 OCG 语义 PDF]
    E --> F[150 dpi 分析与分类]
    F --> G[600 dpi 魔棒辅助 PDF]
    G --> H[Photoshop 魔棒填色]
    H --> I[参考 PSD 图层样式]
    I --> J[分层 PSD 与 QA 报告]
```

150 dpi 栅格只用于拓扑分析和种子点计算；最终线稿、魔棒辅助和 PSD 均按 A1 600 dpi 生成。

## 运行环境

- Windows 10/11
- AutoCAD，包含 `accoreconsole.exe`
- Adobe Photoshop 2025 或兼容版本
- Python 3.10+
- Node.js / `npx.cmd`
- Photoshop MCP：`@alisaitteke/photoshop-mcp`

安装 Python 依赖：

```powershell
python -m pip install -r requirements.txt
```

## 使用方法

### 1. 扫描并确认图层

先保存 DWG，然后运行：

```powershell
python scripts/run_pipeline.py `
  --dwg "C:\path\project.dwg" `
  --output-dir "C:\path\output"
```

若项目图框使用显式别名，例如 `000-tukuang`，在扫描和正式生成两次命令中都加入 `--frame-layer "000-tukuang"`。该参数必须经过图层确认，并会成为所有 PDF 的统一注册图层；不得在两次运行之间更换。

打开 `C:\path\output\layer-plan.md` 与用户逐项确认。按确认结果编辑 `layer-plan.json`，并将 `status` 改为 `confirmed`。

### 2. 生成完整彩平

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

当 DWG 中的 Hatch 元数据能稳定区分三种铺装时，将 `visual` 改为 `hatch`。

### 3. 从已保存 PSD 恢复

完整分类已完成、只需重试样式迁移和最终保存时：

```powershell
python scripts/run_photoshop_pipeline.py `
  --job "C:\path\output\photoshop-job.json" `
  --output-dir "C:\path\output" `
  --resume-finalize
```

若工作 PSD 已创建，但分类尚未全部完成，使用 `--resume-workspace`。已存在的分类报告用于判断应该从哪个阶段继续；重跑前请检查目标图层，避免重复填充同一类别。

## 主要输出

| 文件 | 用途 |
| --- | --- |
| `layer-plan.md/json` | 用户确认的 CAD 图层方案 |
| `dwg-manifest.json` | DWG 指纹、图层状态和实体统计 |
| `cad-master-a1.pdf` | AutoCAD 原生 A1 分层主 PDF |
| `semantic-pdfs/` | 与主 PDF 同坐标的语义线稿 |
| `pdf-alignment-report.json` | 页面尺寸与注册检查 |
| `region-classification*.json/png` | 分区结果与预览 |
| `magic-wand-helper.pdf` | Photoshop 600 dpi 魔棒闭合辅助 |
| `photoshop-classification-reports/` | 每类魔棒选区验收记录 |
| `landscape_color_plan_magic_wand_workspace.psd` | 可恢复工作文件 |
| `landscape_color_plan_magic_wand_final.psd` | 最终分层 PSD |
| `landscape_color_plan_magic_wand_preview.jpg` | 最终预览 |

## 已验证范围

该流程已在实际项目 DWG 上完成图层扫描、A1 原生主 PDF、24 个 OCG 图层解析、同源语义 PDF、场地边界裁切、三灰铺装视觉分类和 Photoshop 魔棒验收。测试样本共识别 581 个区域，所有非空类别的 Photoshop 实际边界均通过预测边界校验；样本中的灌木证据图层为空，因此灌木类按规则保持为空。

参考 PSD 的七类图层效果迁移已在独立完整 PSD 流程中验证。超大参考 PSD 与超大目标 PSD 同时打开仍可能受 Photoshop 内存和暂存盘限制，因此当前版本保留逐分类保存与 `--resume-finalize` 恢复能力；生产环境建议准备只含所需样式图层的轻量参考 PSD。

## 设计边界

- 分类质量依赖 CAD 闭合边界和项目图层语义；工具不会用移动图层、扩张大选区或参考图像覆盖错误。
- `visual` 三灰分类依据铺装线稿密度聚类，不能替代设计师对真实材料语义的最终确认。
- 空图层不会虚构内容。例如灌木证据为空时，PSD 会保留空的灌木语义层，而不会把草坪自动改判为灌木。
- 不同项目的图层命名应在 `assets/default-config.json` 中配置，并通过 `layer-plan` 人工确认。
- 仓库未附带商业字体、DWG、参考 PSD 或项目成果文件；这些文件始终留在本地输出目录。

Codex 的执行契约和失败规则见 [SKILL.md](SKILL.md)，魔棒细节与风险清单见 [references/photoshop-magic-wand.md](references/photoshop-magic-wand.md) 和 [references/adversarial-review.md](references/adversarial-review.md)。
