---
name: cad-landscape-color-plan
description: 处理景观总平 CAD 彩平、DWG 或 DXF 材质复核、对象工坊分层 PSD、莆田图层样式、绿化灌木与中空线，以及 A1 600 dpi PDF 和 Photoshop 魔棒出图。Use for landscape masterplan review and CAD to Photoshop export.
---

# 景观彩平 · CAD 到 Photoshop

把当前 `SKILL.md` 所在目录作为技能根目录。脚本、配置和说明都从这个目录解析。OpenClaw 可使用 `{baseDir}`。切换目录前，先以用户的项目工作区为基准解析输入图纸和输出目录的绝对路径。把项目文件和成果保留在用户工作区，避免写入安装目录。

## 按需要选择流程

- **初次体验或自检**。在技能根目录用 `python -X utf8 docs/demo_court.py "<新的绝对输出目录>"` 生成虚构庭院。对比两版预览，报告 `routes.json` 与最新 `audit.json` 中的待核项。无须 AutoCAD、Photoshop 或母版。
- **材质复核**。遇到 DXF、DWG 错色、中空线、绿化或路口问题时，按 [材质复核](README.md#材质复核) 先分区、保留初判并检查对象和道路。直接读 DWG 需要 AutoCAD Core Console。仅做复核时无需打开 Photoshop。
- **V3 分层出图**。已有对象工坊项目、指定莆田标准或要求原生效果时，按 [V3 说明](workflow_v3/README.md) 选择项目及版本，校验本机匹配的样式库和 Windows 桌面 Photoshop。使用 `workflow_v3/workflow.py` 和全新输出目录。未配样式库时，说明可完成的分区与检查范围。
- **A1 打印与原生魔棒**。仅在要求 A1、600 dpi、统一 PDF 图框或连续魔棒时，读取 [A1 详细流程](references/a1-workflow.md)。先扫描 DWG，向用户展示图层方案并获得确认。执行或恢复 Photoshop 阶段会关闭全部文档且不保存，必须先确认其他工作已保存并关闭，无法确认时停在生成任务文件这一步。

## 判断与交付

- 几何、对象和定位点来自当前项目。保留已确认及手改的决定。中空示意按相邻地面延续，保留真实墙体、天窗和采光井。植带复核需匹配本项目的范围和版本，检查入户方向的实际连通性。
- 用 [仓库首页](README.md) 的示例解释判定过程。示例铺装范围、阈值与测试坐标仅用于虚构庭院。图纸、母版、门头蒙版和坐标留在本地。
- 说明使用的输入版本、生成位置、实际运行的检查及未决项。分开报告预览、宿主执行、PSD 读回和设计确认。未验证的宿主或图纸不可标为通过。
