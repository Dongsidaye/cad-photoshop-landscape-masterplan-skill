# 景观彩平工作流 · 从 CAD 总平到可编辑 PSD

> 从 DWG、DXF、同图框单色线稿或对象工坊项目出发，逐面核对铺装、绿化与水景，按图层标准生成带蒙版和原生效果的 Photoshop 彩平。支持 Antigravity、Codex、Claude Code 和 OpenClaw 的 Agent Skill 格式。

[![version V3](docs/badges/version.svg)](workflow_v3/README.md)
[![canvas 3600 px 或 A1 600 dpi](docs/badges/canvas.svg)](#选择入口)
[![input DWG 和 DXF](docs/badges/input.svg)](#材质复核)
[![export PSD PNG TIFF](docs/badges/export.svg)](#分层出图)
[![license 未指定](docs/badges/license.svg)](#使用与授权)

[![Antigravity](docs/badges/antigravity.svg)](#antigravity)
[![Codex](docs/badges/codex.svg)](#codex)
[![Claude Code](docs/badges/claudecode.svg)](#claude-code)
[![OpenClaw](docs/badges/openclaw.svg)](#openclaw)

> **快速导航**　[一、项目局部](#项目局部) · [二、选择入口](#选择入口) · [三、安装到智能助手](#安装到智能助手) · [四、庭院示例](#庭院示例) · [五、材质复核](#材质复核) · [六、分层出图](#分层出图) · [七、A1 魔棒流程](#a1-魔棒流程) · [八、仓库导航](#仓库导航) · **[Skill 执行说明](SKILL.md)**

## 新项目从 CAD 零样本初判开始

准备 DWG、DXF 或同框分层矢量 PDF 即可。程序只从当前 CAD 判断材质，先保存预测，再独立应用 Photoshop 样式。看图时请先检查外围道路、建筑首层、绿带和水岸。

~~~powershell
python -m pip install -r workflow_v3/requirements.txt
python -B -X utf8 workflow_v3/zero_sample.py "总平.dwg" --xref "建筑底图.dwg" --out "输出/初判" --compare
python -B -X utf8 workflow_v3/zero_sample.py --verify "输出/初判"
~~~

没有外参时去掉 `--xref`。打开 `preview.png` 看初判，`review.png` 的白色标出需复核位置。命令、边界情况和分层导出见[零样本工作流](workflow_v3/README.md#新项目零样本初判)。逐面校准保留为独立入口。

## 项目局部

![住宅巷道局部，灰色铺装穿过十字路口，深绿灌木带沿着转角和白色门头展开](docs/images/site-lane.png)

*建筑白底版局部。顺着中间的灰色步道看，深绿色的灌木带沿路缘转弯，在白色门头前让出入口。*

### 中空线下的草坪怎样接回去

![同位置上下对照。修正前，两处下沉庭院和一处临院外廊出现石材纹理。修正后，草坪接回建筑边，墙线和投影仍然清晰](docs/images/site-voids.png)

注意中间一列的两块灰色区域。右侧梯形是下沉庭院的中空示意，左侧小矩形是采光天窗。修正后，草坪覆盖了梯形区域，天窗、院墙和建筑投影都保留下来。这一版共有 10 处延续草坪，另有 2 处外廊靠着道路，延续的是铺装。

### 为什么三处灌木会被判成硬地

![十字路口南侧、两门之间和东侧门旁的修正前后对照。下排补齐三段灌木，门下通路和铺装分缝继续贯通](docs/images/site-shrubs.png)

初判时，三处绿带和实际路面被分进了同一个硬地对象。整块改成灌木会截断转弯通路。复核时只沿路缘拆出三段植带。

| 图中位置 | 误判原因 | 复核处理 |
| --- | --- | --- |
| ① 十字路口南侧 | 路缘和圆形水景相接处有两个微小缺口，绿带连到了铺装 | 在分区计算时接合缺口，保留水面与转角通路 |
| ② 两门之间 | 原来的区域大半已是绿地，按多数材质判断时漏掉了西半段 | 只补上门柱之间遗漏的灌木 |
| ③ 东侧门旁 | 端部未闭合，连到了旁边的庭院 | 按墙端与路缘端点推定收口。这个位置仍需设计师确认 |

这次修正通过了 **35 个材质点和 17 段通路**的局部检查。检查范围之外的待核对象仍保留原状态。换一张图时，需要依据新图的边界重新判断。

### 关掉图层效果会看到什么

![同一段巷道的深灰建筑版。分界线左侧开启图层效果，右侧关闭效果后保留底色与轮廓](docs/images/site-effects.png)

这张截图来自同一路口的深灰建筑版。看分界线两侧的草坪与步道，左侧可以看到纹理和分缝，右侧显示关闭 `fx` 后的底色。修改绿带宽度时，编辑 `水体&配景 → 地被 → gm1` 的蒙版。要调整灌木颜色或纹理，展开这个图层的颜色叠加和图案叠加。

[查看图层与样式说明](#分层出图) · [用自建庭院练习复核](#庭院示例)

## 选择入口

| 手头有什么 | 建议从哪里开始 | 需要的软件或资料 | 可以得到什么 |
| --- | --- | --- | --- |
| 陌生项目，只有 CAD 或分层 PDF | [零样本初判](workflow_v3/README.md#新项目零样本初判) | Python，直接读 DWG 时还需要 AutoCAD Core Console | 材质、线稿、待核图、证据清单、可选 PSD |
| 刚下载仓库，想看一次完整的材质复核 | [庭院示例](#庭院示例) | Python 和 V3 依赖 | 虚构 DXF、预览、分区与通路检查结果 |
| 想点选纠错、校准本项目，或有已配准的分层线稿 | [逐面复核](#逐面复核) | Python 与本项目图例，出图另配本地样式和 Photoshop | 离线复核页、可复用样本、争议蒙版、可选分层 PSD |
| 有自己的 DXF 或 DWG，想查漏填、错色 | [V3 材质复核](#材质复核) | Python。直接读 DWG 还需 AutoCAD Core Console | 对象、材质蒙版、预览和审查记录 |
| 有对象工坊项目或 CAD，要沿用莆田标准 | [V3 分层出图](#分层出图) | Windows 桌面版 Photoshop、匹配的本地样式库 | 可编辑 PSD、PNG、TIFF 和效果对照 |
| 要从 DWG 制作 A1、600 dpi 正式图纸 | [A1 魔棒流程](#a1-魔棒流程) | AutoCAD、Photoshop、Node.js，可另配参考 PSD | 同源 PDF、分层 PSD、JPG 和选区记录 |

**真实项目仅展示局部截图。** 项目总图、可编辑图纸、工程坐标、门头蒙版、母版 PSD 和图案库均未随仓库分发。没有这些资料，也能完成庭院示例和自有 DXF 的材质复核。V3 直接读取 CAD 时生成宽 3,600 像素的复核稿，A1 打印请走独立的高分辨率流程。

## 安装到智能助手

四个平台使用同一个 [SKILL.md](SKILL.md)，技能名为 `cad-landscape-color-plan`。下载仓库并解压，或用 Git 克隆。在仓库根目录打开 PowerShell，用实际项目目录替换下方的 `D:\项目\景观总平`。如果只想在终端使用 Python，可以直接跳到[庭院示例](#庭院示例)。

~~~powershell
$project = 'D:\项目\景观总平'
python -X utf8 .\scripts\install_skill.py --workspace $project --agent all
python -X utf8 .\scripts\install_skill.py --workspace $project --agent all --check
~~~

[安装器](scripts/install_skill.py)使用 Python 标准库，按[文件清单](agents/skill-files.txt)复制技能。`all` 会在现有项目下创建两份独立目录，不修改个人设置。Antigravity、Codex 和 OpenClaw 共用 `.agents/skills/cad-landscape-color-plan/`，Claude Code 读取 `.claude/skills/cad-landscape-color-plan/`。

只用一个平台时，把两条命令里的 `all` 都换成对应参数。安装后用助手打开 `$project`，新建会话，按下方示例试用。首次运行前，在助手使用的 Python 环境中安装 [V3 依赖](#在本机复现)或 [A1 依赖](#a1-魔棒流程)。

**验证范围**　测试项目中的 Antigravity CLI 1.6.4、Codex CLI 0.179.0、Claude Code 2.1.215 和 OpenClaw 2026.12.22 均能发现该技能。客户端能列出技能，只说明入口已加载。CAD 和 Photoshop 出图仍取决于本机软件及项目资源。

### Antigravity

`--agent antigravity` · [官方技能目录](https://antigravity.google/docs/skills/)

在项目中输入 `/cad-landscape-color-plan 运行庭院示例，告诉我西侧环路为什么断开。` 也可以描述图纸和复核目标，让助手匹配技能。

### Codex

`--agent codex` · [官方技能目录](https://developers.openai.com/codex/skills/) · [显示名称、图标与默认提示](agents/openai.yaml)

在 Codex CLI 中输入 `$cad-landscape-color-plan 检查总平.dxf 的中空线和灌木边界，先输出复核预览。` 也可从 `/skills` 查找技能。

### Claude Code

`--agent claude-code` · [官方技能目录](https://code.claude.com/docs/en/skills)

在项目根目录启动 Claude Code，输入 `/cad-landscape-color-plan 读取总平.dwg，先列出 A1 出图需要确认的图层。` 图层确认前只做扫描。

### OpenClaw

`--agent openclaw` · [工作区技能目录](https://docs.openclaw.ai/tools/skills) · [命令用法](https://docs.openclaw.ai/tools/slash-commands)

把 `--workspace` 指向该智能体实际使用的工作区。输入 `/skill cad-landscape-color-plan 运行庭院自检，列出仍需人工复核的对象数量。` 如果助手运行在远程或隔离环境，先确认它能访问脚本、图纸和 Python 环境。Photoshop 导出需要能操作相应的 Windows 桌面。

<details>
<summary>更新、重复安装和旧版 V2</summary>

`--check` 仅核对已安装文件与当前仓库副本是否一致。重复安装相同内容会显示 `Verified`。如果目标已有不同版本或改动，安装器会停止并指出文件。先把旧技能文件夹备份到技能搜索目录之外，保留项目输出和个人配置，再运行安装命令。旧标识 `cad-landscape-color-plan-v2` 不会被自动删除，调用新版时请使用上方的新名称。

</details>

## 庭院示例

下面用一座虚构庭院练习通路检查，脚本会在本地生成独立的 DXF。先看两张图里的 A、B 两点。**如果只能沿西侧弧形步道走，能从 A 到 B 吗？**

![初判中一段绿地横穿西侧环路。按设计铺装范围复核后，灰色步道在 A、B 两点之间重新连通](docs/images/02-check.png)

*这是早期版本留下的反例。左图的浅绿区域截断了步道，右图的灰色铺装已经接通。当前版本利用独立铺装分隔线、共边另一侧归属和闭合铺装范围，首次分区已能通过这段检查。*

### 在本机复现

建议使用 Windows 和 Python 3.12。以下 PowerShell 命令都从仓库根目录运行。示例会在本地生成 DXF，全程无需启动 AutoCAD 或 Photoshop。

~~~powershell
python -m pip install -r .\workflow_v3\requirements.txt
python -X utf8 -m unittest discover -s .\workflow_v3 -p "test_v3.py" -v
python -X utf8 .\docs\demo_court.py .\outputs\court
Get-Content -Encoding utf8 .\outputs\court\routes.json
~~~

`outputs\court` 必须是新目录。再次试跑可改用 `outputs\court-02`。打开生成的 `court.dxf`，可以对着铺装边界、灌木边界和首层中空线逐处检查。

| 打开 `outputs\court` 下的文件 | 重点看哪里 |
| --- | --- |
| `project\v0001\preview.png` | 检查环路西侧和水池边缘的铺地连续性 |
| `routes.json` | 当前示例初判与复查均为 3 点、3 路通过，两组 `brokenRoutes` 均为空 |
| `project\v0001\audit.json` | 查看 `pendingObjects`、`failedChecks` 和 `releaseReady`，了解整图还有哪些待核项 |
| `case.json` | 同一份 DXF 的逐面复核配置。示例检查点按输出宽度换算 |

**历史反例如何复查？** [示例脚本](docs/demo_court.py)在绘制 DXF 时保留了设计者指定的铺装范围。复查时，只对尚未手改、仍待核的地面对象做判断。对象至少有 95% 的像素落在这片铺装内，才将它改判为硬质。没有需要修改的对象时沿用原版本。这个范围和阈值只用于示例。

本例的水池、北侧绿篱、外廊下草坪三个采样点均通过检查。修正后，西侧环路、西北入户和东西主路也全部连通。**这六项局部检查通过，整图仍有待核对象。** `routes.json` 记录示例中指定的点和路段，整图状态要另看 `audit.json`。

## 逐面复核

先按上节生成庭院。下面的入口只读取配置列出的 CAD 和本轮样本。用浏览器打开 `review.html` 即可离线操作。点选图面、按编号定位或在局部原图中检查狭窄绿带。选定材质后点击“下载已选样本”，保存为 `outputs\court\review.json`。

~~~powershell
python -X utf8 -B workflow_v3/registered.py outputs/court/case.json --out outputs/court/first
Start-Process outputs/court/first/review.html
~~~

保存样本后重算到新目录。原图、图例和分面保持一致时，已采样面的决定会被保留。跨过路缘的混合面应先修正分界。添加、修改或撤销样本后，须重算才能更新建议和通路。

~~~powershell
python -X utf8 -B workflow_v3/registered.py outputs/court/case.json --review outputs/court/review.json --out outputs/court/second
~~~

如果只想改点过的面，给上面的命令加 `--local-from outputs/court/first`，另选一个新输出目录。局部模式冻结其余面的材质，按相邻决定重算接缝，记录改变的面和像素。需要全图重新学习时，沿用上面的普通命令。

已有独立手填分层的项目，可在出图后运行 [差异评估](workflow_v3/README.md#局部改判与独立评估)，区分混合面、未采样面、线下补色和范围以外的损失。参考图只进入独立评估程序。

检查 `audit.json` 的 `failed`、`missingRequired`、`blockedCadFaces` 和 `unknownPixels`。配置好 Photoshop 和莆田样式库后，使用新目录并追加 `--photoshop`，可在复核页切换到真实出图效果。当前版本始终保留未审签状态。

道路需要伸出红线时，用[场外接驳复核](workflow_v3/README.md#地块与场外接驳)先选显示范围，再给道路确认材质。这样可以保留铺装与入口的关系，场外采样也不会改变地块内训练。导出时核对主图、预览和可选的淡显对照图是否沿用 PSD 的 RGB 色彩配置。

要验证缩放是否引起材质跳变，运行 `python -X utf8 -B docs/demo_court.py outputs/scales --check-scales`。它从同一份虚构 DXF 独立计算五个图宽，出图后才使用示例设计几何统计整图和 30 项局部检查。结果可在 `scales.json` 查看。该试验只检验这份合成设计的重复性。

[输入格式、样式和验收口径](workflow_v3/README.md#逐面复核与分层输出) · [回归台账](tests/REGRESSIONS.md) · [不变量与反例](tests/INVARIANTS.md)

## 材质复核

### 先看哪些线会切分地面

把自己的 CAD 按图框和地块边界整理好。图框默认使用 `0000-tukuang`。红线限定场地，建筑轮廓、路缘、种植和水池边界帮助区分地面。遇到错色，先叠看 CAD 边界与材质预览，找出是**边界缺口**，还是**闭合区域被分错类**。

| 看到的现象 | 先检查 | 处理建议 |
| --- | --- | --- |
| 草坪穿过路缘，延伸到道路中央 | 路缘是否断开，铺装边界是否映射正确 | 修正边界再分区，避免整片改色 |
| 入口两侧狭长的绿带被并入硬质 | 灌木线、门头轮廓和实际通行面 | 沿路缘拆分植带，再验证入户通路 |
| 首层外廊出现一块独立的材质 | 线名与实际用途，尤其是采光构件 | 仅让中空示意范围延续周边地面 |
| 图框外或场地外也被填色 | 图框和地块边界是否各自闭合 | 确认图框与红线分别承担的作用 |

### 中空线怎样消失

[对照项目中的下沉庭院与外廊](#中空线下的草坪怎样接回去)

![左图的中空示意线把外廊圈成独立区域，右图用周边草坪连续覆盖，保留实体墙、采光井与铺装](docs/images/03-void.png)

新导入的 CAD 会跳过明确命名的中空线层，例如 `中空线-建筑首层`。已有项目可能已经把外廊、下沉庭院等存成独立对象。[相邻材质判断](workflow_v3/continuity.py)只处理其中符合条件、未手改的待核对象。

假设一块中空面沿草坪接触 18 个像素边，沿铺装接触 8 个，草坪就会延续进去。即使铺装被切成很多小格，程序也按**同种材质的共同边长之和**计算。占比必须超过一半，且接触长度至少为 3。持平、缺少有效邻边、已确认或已手改时，保留原决定。实体墙、采光井、天窗和独立平台另行保留。

### 灌木该停在哪里

[对照项目中的三处误判](#为什么三处灌木会被判成硬地)

![两张通路示意图。左图灌木止于路缘，框内 A、B 连通。右图灌木截断步道，绕到框外也不能通过检查](docs/images/04-route.png)

在路口，单看两点都落在铺装上，很容易漏掉中间那一截绿带。[通路检查](workflow_v3/checks.py)先裁出要检查的路段，再沿上下左右相接的硬质像素寻找路径。仅靠对角接触、绕到框外或借旁边广场走通，都不能证明这一段连续。它检查的是材质连通性，道路净宽和无障碍条件仍需单独核对。

有明确设计依据时，可为项目登记[植带复核范围](workflow_v3/planting.py)和门头蒙版。配置按图纸几何指纹和原版本校验。新项目需要自己的定位依据，不能套用另一个项目的点位。

### 用自己的 DXF 试一次

安装上面的 V3 依赖，把 `D:\项目\总平.dxf` 换成实际路径。下面的命令只做分区和检查，保留初版。若有符合条件的修正，会另建衍生项目。没有变化时返回原版本。

~~~powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
@'
import sys
from pathlib import Path
sys.path.insert(0, "workflow_v3")
from continuity import build_cad, prepare
from studio.audit import verify

src = Path(r"D:\项目\总平.dxf")
out = Path("outputs/my-site")
out.mkdir(parents=True, exist_ok=False)
settings = {"layers": {"总图-绿地": "lawn", "总图-路缘": "kerb"}}
v = build_cad(src, out / "initial", "0000-tukuang", settings)
v = prepare(v, out / "reviewed")
audit = verify(v.parent, v)
print(v / "preview.png")
print(audit["pendingObjects"], audit["failedChecks"])
'@ | python -X utf8 -
~~~

`settings` 中的两个图层名仅为示例。使用[默认图层规则](workflow_v3/studio/source.py)时可写 `settings = None`。第一行设置管道使用 UTF-8，避免 Windows PowerShell 5.1 传给 Python 的中文图层名变成问号。

## 分层出图

### 打开 PSD 后怎样继续改图

[查看同一路口的效果开关对照](#关掉图层效果会看到什么)

![图层面板示意。水体与配景下含地被，灌木图层由填充、蒙版和原生效果组成。右下展示图层、效果与合成像素三项检查](docs/images/05-layers.png)

*图为图层结构示意。面板里的彩色标签用来找图层，画面中的底色来自填充，范围由蒙版控制，质感由原生 `fx` 决定。*

例如，把一段灌木收窄时，可以编辑 `水体&配景 → 地被 → gm1` 的蒙版。要让水面边缘更柔和，可以展开水体图层的内发光。V3 按母版保留层序、标签颜色和样式，项目新增内容也归入相应分组。

| 图层位置 | 主要内容 | 继续编辑时注意 |
| --- | --- | --- |
| 图注信息、建筑信息 | 红线、消防车道、建筑首层、填充与投影 | 首层线稿与建筑填充分开，门头资料按项目选配 |
| 乔木、线稿 | 预留的树木层，紫色标签的地面线稿和构筑细节 | 没有可靠树冠范围时保留空层，供后续补绘 |
| 水体&配景 | 黄色分组下的水体、墙体和地被 | 墙体沿用母版的蓝色标签，水体保留内发光、颜色叠加和图案叠加 |
| 水体&配景 → 地被 | 绿色标签的 `gm1` 对应灌木，`草` 对应草坪 | 单独改灌木范围时，同时核对相邻草坪与铺装 |
| 硬质 → 铺装、塑胶 | 蓝色标签的铺地、排版、跳色、坡道和运动场地 | 铺装分缝与底色分开，方便局部调色 |

### 使用匹配的本地样式库

V3 会校验母版文件指纹、图层 ID 和效果结构。导出需要 Windows 桌面版 Photoshop、`pywin32` 以及与当前版本匹配的授权样式库。目录中应有 `母版清单.json` 和 `assets`。首次从匹配的原始 PSD 建库，见 [V3 安装与建库说明](workflow_v3/README.md)。任意参考 PSD 无法直接替代该库。

~~~powershell
$env:LANDSCAPE_STYLE_LIBRARY = 'D:\本地资料\莆田标准'

# 可选，先检查模板、样式和色板
python -X utf8 .\workflow_v3\workflow.py --templates

# 复用已复核项目，读取最新封存版本
python -X utf8 .\workflow_v3\workflow.py "D:\项目\对象工坊\project.json" --out "D:\出图\复核稿"

# 或直接读取新 CAD，重新分区
python -X utf8 .\workflow_v3\workflow.py "D:\项目\总平.dxf" --frame "0000-tukuang" --out "D:\出图\新图"
~~~

每次使用新的输出目录。要固定某次复核结果，可以选择版本目录中的 `studio.json` 或 `layers.json`，并保留完整项目目录。直接读取 CAD 时，可用 `--settings "D:\项目\settings.json"` 传入与上文同结构的图层映射。工程独有的 `LANDSCAPE_REVIEW` 和 `LANDSCAPE_GATES` 配置见 [V3 工程说明](workflow_v3/README.md)。

### 导出后怎样验收

1. 打开 `莆田标准对照.html`，切换效果图与 `关闭效果.png`，放大查看水边、铺装和建筑投影。
2. 对照 `图层清单.json` 打开 PSD，检查层级、标签、蒙版和可见性。启用匹配的门头配置后，另有建筑门头白底 PSD 和 PNG。
3. 查看 `读回验收.json`。项目稿的 `changed` 应大于零，表示开关效果改变了画面。`pngDifference` 和 `tiffDifference` 应为零，表示 PNG、TIFF 与 PSD 合成像素一致。再核对 `pendingObjects`，避免把输出一致误当作设计已经确认。

## A1 魔棒流程

![A1 出图五步。确认图层、派生同源分层 PDF、以 150 dpi 分析、以 600 dpi 连续魔棒选区、迁移样式并保存 PSD 和 JPG](docs/images/06-a1.png)

需要把 DWG 按图框精确打印时，先在 AutoCAD 生成一张 A1 分层 PDF，再通过 PDF 可选内容组（OCG）切换可见性，分出建筑、铺装、绿化等语义图。所有图共用图框、页面尺寸和坐标。**150 dpi 用于分析闭合关系和种子点，600 dpi 用于最终线稿、魔棒辅助图和 PSD。**

准备 Windows、Python、带 `accoreconsole.exe` 和 PDF 打印机的 AutoCAD、兼容的桌面版 Photoshop、Node.js 及 `npx.cmd`。Photoshop 阶段通过 `@alisaitteke/photoshop-mcp` 执行。

### 1. 保存 DWG，先确认图层

~~~powershell
python -m pip install -r .\requirements.txt
$dwg = 'D:\项目\总平.dwg'
$out = 'D:\出图\A1'
python .\scripts\run_pipeline.py --dwg $dwg --output-dir $out
~~~

首次运行在 `Layer confirmation required` 处停下是预期行为。打开 `layer-plan.md`，逐项核对 `all_open_dwg_layers`、`base_lineart`、`individual_exports`。把选择写回 `layer-plan.json`，确认后将 `status` 设为 `confirmed`。

扫描和打印使用与源 DWG 同目录的临时副本，以保留相对外参路径。确认后若 DWG 变更，请重新扫描。若项目采用 `000-tukuang` 等图框别名，两次命令都要带相同的 `--frame-layer "000-tukuang"`。

**先验图框和材料范围。** 工具在临时控制台配置中切回模型空间，按世界坐标俯视图框。布局里的同名图框和图例、模型框外不相交的样块不参与三档铺装统计。打印后先核对分层 PDF 和本次图层操作回执，再替换同名 PDF。若设备关闭了输出图层信息，需换用支持分层的预设。可先按[原生打印验收](tests/VERIFICATION.md#可选的真实-autocad-验收)跑两张合成图，排除本机打印配置问题。

### 2. 生成 PDF 和分类预览

~~~powershell
python .\scripts\run_pipeline.py `
  --dwg $dwg --output-dir $out `
  --layer-plan "$out\layer-plan.json" --confirm-layer-plan `
  --reference-psd "D:\资料\参考样式.psd" --hard-material-mode visual
~~~

有稳定的 CAD 填充信息时可选 `hatch`。`visual` 按排版线密度估计浅灰、中灰、深灰铺装，需再对照材料表。无需迁移样式时可省略 `--reference-psd`。此步暂不启动 Photoshop。

先对照 `cad-master-a1.pdf`、`semantic-pdfs/` 和 `pdf-alignment-report.json`。若图框或页面不一致，回到打印和图层设置检查。随后查看 `region-classification-preview.png`，使用 `visual` 时另查 `region-classification-three-gray-visual-preview.png`。

### 3. 运行或恢复 Photoshop

> [!WARNING]
> **请先保存并关闭 Photoshop 中的全部文档。** A1 新建和恢复会先检查会话，Photoshop 有其他文档时停止执行，保留已有文档。

~~~powershell
python .\scripts\run_photoshop_pipeline.py --job "$out\photoshop-job.json" --output-dir $out
~~~

Photoshop 在 `magic-wand-helper.pdf` 上以容差 0、连续选取、关闭“对所有图层取样”的方式建立选区。实际边界与预测不一致时跳过，原因记在 `photoshop-classification-reports/`。参考 PSD 只提供图层样式。完成后打开 `landscape_color_plan_magic_wand_final.psd` 和 `landscape_color_plan_magic_wand_preview.jpg` 复核。

<details>
<summary>中断后怎样选择恢复参数</summary>

先保存并关闭其他 Photoshop 文档。核对 `landscape_color_plan_magic_wand_workspace.psd`、任务文件和分类报告来自同一次运行，再给上面的 Photoshop 命令追加一个参数。

| 当前进度 | 追加参数 |
| --- | --- |
| 已保存工作 PSD，仍有分类未完成 | `--resume-workspace`，先核对分类报告和目标图层，避免重复填充 |
| 分类全部完成，只需重试样式和最终保存 | `--resume-finalize`，跳过分类阶段 |

大尺寸 PSD 同时打开会占用较多内存和暂存盘。A1 样式迁移可以使用只保留所需样式层的轻量参考 PSD。

</details>

## 仓库导航

| 想了解什么 | 从这里读 |
| --- | --- |
| 示例如何造图、改判和检查通路 | [庭院示例源码](docs/demo_court.py) · [V3 回归测试](workflow_v3/test_v3.py) |
| V3 如何识别 CAD 并生成新版本 | [操作指南](workflow_v3/README.md) · [图层映射](workflow_v3/studio/source.py) · [中空线处理](workflow_v3/continuity.py) · [植带复核](workflow_v3/planting.py) |
| 分层 PSD 如何组织和验收 | [项目图层](workflow_v3/projects.py) · [出图入口](workflow_v3/workflow.py) · [读回检查](workflow_v3/verify.py) |
| A1 的图层与选区规则 | [默认配置](assets/default-config.json) · [图层语义](references/layer-semantics.md) · [魔棒说明](references/photoshop-magic-wand.md) |
| 智能助手执行时有哪些限制 | [Skill 执行说明](SKILL.md) · [A1 详细流程](references/a1-workflow.md) · [风险与边界检查](references/adversarial-review.md) |

## 使用与授权

本仓库尚未指定项目许可证。徽章中的四个平台图标来自 [Lobe Icons](docs/badges/NOTICE.md)，图标许可仅适用于相应素材。母版、图案和真实项目文件请使用自己获授权的本地资料。
