# V3　从 CAD 材质复核到 Photoshop 分层出图

这套流程根据 CAD 几何生成可复核的对象、材质蒙版和通路检查结果。已确认的对象工坊项目可以直接复用。完整样式导出会生成分层 PSD、合成 PNG、TIFF、效果开关对照、图层清单和读回记录。

先看[真实项目的局部截图](../README.md#项目局部)，对照灌木带、外廊和图层效果。想亲手检查步道是否连通，可以运行[虚构庭院示例](../README.md#庭院示例)。

## 新项目零样本初判

在仓库根目录运行。第一步只用当前图纸，直接读 DWG 需要本机 AutoCAD Core Console，在副本上转换。DXF 和 CAD 分层 PDF 无需 CAD 宿主。建议使用 Python 3.12。

~~~powershell
python -m pip install -r workflow_v3/requirements.txt
python -B -X utf8 workflow_v3/zero_sample.py "景观.dwg" --xref "建筑.dwg" --out "输出/原图" --compare
python -B -X utf8 workflow_v3/zero_sample.py "总平.dxf" --frame-layer "出图框" --out "输出/模型"
python -B -X utf8 workflow_v3/zero_sample.py "总平.pdf" "排版.pdf" --dpi 200 --out "输出/分层图"
python -B -X utf8 workflow_v3/zero_sample.py --verify "输出/原图"
~~~

以上三种预测方式任选其一。没有外参时去掉 `--xref`。每次写新目录。程序只配入显式提供的单个同名直属插入，应用图层开关、基点和插入矩阵。存在同名多处插入、裁剪或嵌套时先在副本上处理。留意 `inputs[].omitted` 中的 `xref`、异常填充与不可见图元。外参缺失、重名同范围的旧版、过远的合法图元或图幅截断都可能影响范围。

| 打开文件 | 如何使用 |
| --- | --- |
| `preview.png`、`materials.png` | 前者是带线稿的平色草案。后者是材质编号，0 是纸白，255 是未决，见 `prediction.json` 的图例。 |
| `review.png`、`faces.json` | 白色为冲突、弱证据或未决处。逐面记录保存修边前的编号、矩形和判断依据。核对最终像素请读取材质图。 |
| `structure_only.png` | 加 `--compare` 生成。保留结构规则，去掉首层、排版、运动图案、水面及池底细节等信号。它和正式候选都不使用样本。 |
| `prediction.json` | 记录源文件摘要、参与和忽略的图层、尺寸、程序文件与产物摘要。摘要校验用于发现文件变化，不具备签名的身份保证。 |

**成图**　在 Windows 桌面 Photoshop 和本地模板样式库可用时运行。样式库只在导出时加载。检查 `成图/photoshop/读回验收.json`、PSD 与 PNG。重开和蒙版检查证明交付与预测一致，最终仍需核对设计语义。

~~~powershell
$env:LANDSCAPE_STYLE_LIBRARY = "D:\样式库\莆田标准"
python -B -X utf8 workflow_v3/zero_sample.py --render "输出/原图" --out "输出/成图"
~~~

**判断边界**

- 图层按[可见角色表](cad/plot_roles.py)匹配。中空线不切割地面，消防图示不提供铺装证据。排版参与判材质，线条自身不分割每一块砖。未知层、隐藏层不会回退为铺地。图层命名与此表不符时先核对图层语义。
- PDF 必须是单页、无光栅底图、有可独立开关图层的矢量出图。补图检查页框、方向、裁剪与可见框线。相同纸型和边框无法保证内容未移位。范围 96 至 600 dpi，默认 200。原生 CAD 以 841 mm 作为名义图宽，缺框时按可见范围定位，不能据此推算实际出图比例。超出画布限制时应降低分辨率。
- 缺草坪层时，闭合的用地、建筑与路缘等信号仅支持暂定绿化。双重边界还需大范围闭合、路缘重合和独立建筑核心才推断外环。外部道路需要图边开口等证据。缺少独立建筑轮廓时首层闭合房间辅助分区，有轮廓时首层缺墨仅作提示。水岸局部补全保护建筑和明确排版。具体反例与证明范围见[回归登记](../tests/regressions.json)中的 `zero-` 条目。
- 需要评估时，先封存本次预测，再由独立流程读取参考。用线稿核对配准，按相同坐标、同一图例和同一有效标签范围比较。漏填计错，无标签区单报，逐类报告召回和交并比。整图首次结果、修正后复测、同地块新方案和样本校准必须分开。没有独立标签时只报告覆盖与诊断。

## 安装与测试

建议使用 Windows、Python 3.12。以下命令从仓库根目录开始。测试在临时目录构造 DXF，不需要原项目、母版、Photoshop 或 AutoCAD。

~~~powershell
Set-Location workflow_v3
python -m pip install -r requirements.txt
python -X utf8 -m unittest -v test_v3
~~~

测试覆盖相邻材质的共同边长、人工改判、真实采光构件、墙体保护、限定范围内的道路连通性，以及明确命名的中空线层。若从 DWG 直接开始，需安装 AutoCAD Core Console，或预先导出 DXF。

## 逐面复核与分层输出

这一节的命令从 `workflow_v3` 目录执行，适用于新图和有同图框单色线稿的项目。项目文件放在技能目录以外。以下示例沿用首页生成的虚构庭院，配置也可以自行建立。

~~~powershell
$case = '..\outputs\court'
python -X utf8 -B registered.py "$case\case.json" --out "$case\draft"
Start-Process "$case\draft\review.html"
python -X utf8 -B registered.py --verify "$case\draft"
~~~

点图选面，用橙色局部图检查分界。局部图的每一格都取自原始分面，编号定位也可以访问缩略图看不清的面。先检查建筑、灌木、水景和硬地是否各有代表，再判断含义不明的小面。若内部跨越两种用途，先修正原始边界重建分面。下载样本至输出目录外的 `review.json`，保留原版目录用于核验。

~~~powershell
python -X utf8 -B registered.py "$case\case.json" --review "$case\review.json" --out "$case\second"
python -X utf8 -B registered.py --verify "$case\second"
~~~

使用下面两种配置之一。文件名均相对配置所在目录，文件必须在该目录树内。JSON 可用 UTF-8 或 UTF-8 BOM。输出必须是新目录。

**矢量图。** 单独确认图框和地块边界，在 `mapping` 中使用原始图层全名。DXF 可直接读，DWG 走本机 Core Console，`drawing` 也可指向 [提取器](cad/extract.py) 的 JSON。设定的 `width` 与现有提取结果必须相同。

检查取框结果中的 `frame_entity`、原点与比例。指定图框层时，隐藏实体及隐藏块内的矩形不参与选框。同一名称优先启用的实例，再按面积选取。制图时关闭或冻结的唯一注册框仍可用于定位。若同层有多个启用的图框，应先在项目副本中明确要用的那一幅。曾使用隐藏框的旧 JSON 需要从源图重新提取，不能沿用旧样本坐标。

直接读取 DWG 时每次转换使用独立配置。提取器先记录源图和配套 DXF 的摘要，写好临时几何后再查一次，输入发生变化就保留原有 JSON。新转换记录使用 `autocad_dxfout` 或 `autocad_audit_copy_dxfout` 表示处理步骤，避免把其他版本一律写成 2024。详见[合成图复验](../tests/VERIFICATION.md#可选的真实-autocad-验收)和[不变量与反例](../tests/INVARIANTS.md)。

~~~json
{
  "schema": 1, "title": "庭院复核", "drawing": "court.dxf",
  "width": 2400, "frame": "0000-tukuang",
  "mapping": {"0-红线": "site", "灌木边界": "shrub", "路缘线": "kerb"}
}
~~~

`modelUnits` 记录 DXF 头的单位声明及每模型单位对应像素数。旧版、无单位、缺失或未知声明不能用来计算工程量。即使状态为 `declared`，仍需核对已知长度。提取器的默认 DPI 沿用历史图宽换算，`dpi` 是输出分辨率，`unit` 是特征计算尺度。它们不能替代真实测量或证明画幅满足 A1。

**单色图层。** 必须先从同一图框注册的 CAD 或制图线稿分离角色。用控制点检查原点、方向、比例和像素误差。所有输入为相同尺寸的单通道 8 位灰度 PNG 或 uint8 NPY，墨线非零。以下文件名与点位只示范格式。

~~~json
{
  "schema": 1, "dpi": 600, "siteMask": "site.png",
  "bands": {"structural_detail": "outline.png", "water": "pool.png", "joint": "joints.png"},
  "cuts": ["structural_detail", "water"], "evidence": ["water", "joint"],
  "legend": {"0": "纸白", "1": "种植", "2": "铺装", "3": "水景"},
  "requiredCodes": [1,2,3],
  "reviewCues": {"水池细部": "water-grid.png"}, "inks": {"floor": "floor.png"},
  "threshold": 1, "radius": 0, "hops": 3, "closeArea": 0,
  "checks": [
    {"name":"核对水池","points":[[64,32]],"codes":[3]},
    {"name":"入口至步道","clip":[0,0,200,150],"points":[[10,10],[90,10]],"codes":[2]}
  ]
}
~~~

| 数据 | 作用与边界 |
| --- | --- |
| `siteMask`、`extension`、`protected` | 地块和保护范围使用二值 0/255。允许着色范围等于地块加已确认的延伸区，再扣保护范围。外延有独立选面与连续延伸两种输入，下文给出选择方法。 |
| `bands`、`cuts` | 只有选用的[结构角色](studio/surfaces.py)可以切面。默认取存在的结构角色。阈值、膨胀半径要结合图宽，默认半径 0。核实过的手补线可另设 `reviewed_boundary`。 |
| `evidence` | 仅允许[角色描述符](studio/descriptors.py)定义的上下文和细节层。几何特征、角色墨量、邻接与分面有关。坐标用于定位，参考彩图和材质真值不得作为输入。 |
| `inks`、`reviewCues` | 前者用于最终线稿，后者只调整复核顺序。提示不能直接给面上色。建筑内部线、铺装纹理和中空示意不应混进结构底稿。 |
| `legend`、`requiredCodes` | 0 表示纸白，1–254 是定义明确的材质，255 保留为未决。自定义图例默认必采全部非白类。自定义编号与内置语义分开，几何冲突继续保留。 |
| `hops`、`closeArea` | 前者限制线下四邻传播距离，显式范围 0–256，自动值按 `10 × unit` 舍入后限制在 1–256。后者限制单个封闭小孔的修补面积，默认不补孔。异材平票、争议、超距和修补区域不参加通路证明。 |
| `checks` | 左上角为原点，整数点位按 x、y 排列。校核框取左上含、右下不含。单点核色，多点须在允许材质并集内四邻连通，不能经过纸白。 |

**重新计算。** 初次以 `review-template.json` 为空样本模板。离线页下载 `{ "source": "来源指纹", "owners": "分面指纹", "samples": [[x,y,材质编号]] }`。同面冲突、线上的点、过期图例和过期分面会拒绝导入。请保留原点记录，不要手改指纹来复用旧图。只观察到一个类别、缺少必采类别或模型平票时不采用对应模型外推。默认图例中的可靠 CAD 证据独立保留。水岸与通路共边、孤立路缘以及用途交叉的明确拒判不可被其他面的样本覆盖。

**输出。** `materials.png` 为编号图，`owners.npy` 为独立分面，`faces.npz` 记录面积、内部点、样本、建议、票差与复核顺序。用 `audit.json`、`disputed.png`、`unresolved.png` 查看误填风险。票差不能当作经过校准的正确率。建议图展示分类色，未配置真实图样时不代表最终材质。离线复核需保留 `review.html`、`preview.png`、`boundaries.png` 和出图时的 `appearance.png`。原始图层与样本属于项目资料。

**原生出图。** 按下节配置样式库，给重算命令追加 `--photoshop`，指定新目录。指定点位或通路未通过会阻止导出。内置图例使用莆田分组、色标与效果。自定义图例需提供 `layout` 指向版式 JSON 数组，按图层面板从上到下排列，详见 [版式校验](surface_output.py)。每个材质编号只出现一次并指定原生效果。可用 `styleAssets` 指向经核对的[项目样式清单](project_styles.py)，混用不同全局光或 ICC 的原生效果会被拦截。需要淡显对照时设置 `veilRole` 为已注册的 `ink:名称`。分层 PSD、PNG、预览和读回凭据保存在 `photoshop` 子目录。

逐面出图时，程序把文档的 RGB ICC 写入缺少标签的新 PNG，保留原始像素和已有元数据。若已有色彩声明与输入冲突，流程停止。主 PNG 与 PSD 合成图逐像素核对。宽度超过 3,600 px 的缩图只检比例和大色块。关闭淡显时，所有变化必须落在指定的淡显蒙版内。历史无标签稿保留原记录，不能按当前标准宣称其色彩配置已通过。

`--verify` 会核对封存文件、样本、分面、域外纸白、未决和平票蒙版、限定通路以及宿主成品集合。离线核验使用已有 Photoshop 回执，不启动宿主、不验证签名，也不替代设计审签。逐面复核始终输出 `releaseReady=false`。任何真实新图都需单独评估配准、覆盖、错填、漏填和未采样面。

## 局部改判与独立评估

离线核验会按分面决定重放接缝传播，独立检查平票、不可达格、补孔和几何争议的范围。新版本保留 `source-inputs.json` 和启用补孔时实际用到的 `protect-*.png`，绑定建筑、地块线、洞口、墙体的原输入。它们也属于项目资料。回执 `strokeReplay=complete` 指具备这些核验依据。旧包缺少静态保护证据时返回 `legacy-geometry`，只能重算传播并核对所报补孔的几何条件。对旧包需要同等核实时，从原输入生成新目录。

先用同一项目的离线页下载完整样本。只修改现场指出的面时选局部模式。原版和新版的来源、分面、必采类、传播、补孔和检查项须一致。旧格式可追加样本，修改旧决定需使用带版本信息的复核页。保留所有已采样面。需要撤销旧样本、调整几何或重新训练时用前一节的普通重算流程。

~~~powershell
python -X utf8 -B registered.py "$case\case.json" --review "$case\review.json" --local-from "$case\draft" --out "$case\local"
python -X utf8 -B registered.py --verify "$case\local"
~~~

局部模式不拟合新模型。只覆盖样本明确指定的面，其他面内部材质按原版冻结。线下补色随相邻决定更新，争议面和相关接缝不能作为连通证据。若原来一个面就同时跨了两种材质，仍先补边界。新目录的 `audit.json` 中 `localEdit` 分开记录新增采样面、实际改色面、变化像素与其中的接缝像素。封存同时保留父版决定表、材质图、审计和摘要，供离线复核。同样本重复执行可以没有变化。其他图层、样式和效果的改变需另外审查。

**已封存的出图才进入误差分析。** 以下命令将配置和报告写到版本目录外。PowerShell 用 UTF-8 保存 JSON。评估文件中的 truth 路径相对于配置文件。先把真正独立的参考编号图放入该目录，确认图框、版本、比例和图例，模板不会自动完成几何配准。

~~~powershell
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
python -X utf8 -B evaluate_revision.py "$case\local" --template | Set-Content -Encoding utf8 "$case\evaluation.json"
python -X utf8 -B evaluate_revision.py "$case\local" --reference "$case\evaluation.json" | Set-Content -Encoding utf8 "$case\loss.json"
~~~

参考图为同尺寸单通道 uint8 的 PNG 或 NPY，使用本项目的材质编号。0 代表确知的留白，255 代表参考未知。未知处不计命中，另列是否发生着色。不能直接拿 RGB 合成效果图评分。程序拒绝把本版文件直接用作真值，完全相同的外部内容会标记 `identicalToOutput`。来源指纹、图例和像素摘要都无法证明外部参考是独立制作的，因此 `independenceVerified` 和 `releaseReady` 保持为假。

| 项目 | 口径 |
| --- | --- |
| total | 材质命中除以实材和多填之和。无分母时留空。始终单列错、漏、多填面积。 |
| regions | 显示范围外、地块与延伸范围内各自的线下、已采样、未采样区域。七组互斥。 |
| interiors | 按是否采样统计整个面。一个面只能给一种材质时，已知像素减去最多的类别像素是最小错误数。 |
| decomposition | 范围外损失、线稿带损失、面内最少损失、已采样和未采样面可通过改判减少的额外损失。五项相加严格等于总错误数。 |
| worst | 已知参考中损失最大的 20 个面，按编号回到离线页检查。程序不会自动将参考写回项目。 |

对比两次复核时，要固定同一批未参与两次取样的面再比较。只从新版未采样集合中移除困难面，就可能产生误导性的提升。分割、图层效果、打印尺寸、实际通行宽度和设计签认仍应分开验收。

## 地块与场外接驳

从矢量图开始时，`site` 可包含多个闭合多段线及独立线段围合的地块、孔洞和内岛。相同边界只计一次，嵌套按深度奇偶交替填充。纯线段沿用节点容差，混合输入的松散线段需自行闭合。独立地块可共边，冲突的重叠圈或孔洞会阻止生成。若旧图曾漏算地块或孔洞，应从源图重建并复核样本。

各地块先扣除本地孔洞，再合并为总范围。共同斜边在 CAD 导出时可能多出一个四位小数的舍入分点。仅允许原始共边上无法在该精度分辨的局部残差，继续按原始顶点绘制。真实交叠、无关的远处共边、冲突的孔洞仍会拦截。详见 [地块反例](../tests/INVARIANTS.md)。

**道路跨越地界时**，先复核范围，再确认材质。现场道路和墙体保留各自的结构线。图框仅用于封住图幅开口。候选图会去掉仍然接触图像边缘的每个外部区域，避免把纸白并入道路。保持底图、原点、单位与线宽一致。

1. 在原配置增加 `"extension": {"frameInk":"frame.png"}`。图框线为配准单通道图，非零为界。已有完整封口的地块可以省略 `frameInk`。不要混入铺装纹理、坐标标注或整幅实色遮罩。
2. 运行以下命令，在接驳页点选允许显示的面。用缩放和分面线排除误连的留白。把下载的 `extension.json` 放到配置目录中。未选择的外部面保持空白。

~~~powershell
python -X utf8 -B registered.py "$case\case.json" --exterior --out "$case\outside"
Start-Process "$case\outside\review.html"
~~~

3. 把配置改为 `"extension": {"frameInk":"frame.png","selection":"extension.json"}`，运行下一组的第一条命令。外部面与内部面编号独立。只选范围的外部面仍未决，须在新材质页另选用途并下载 `review.json`，再运行后两条命令。

~~~powershell
python -X utf8 -B registered.py "$case\case.json" --out "$case\proposal"
python -X utf8 -B registered.py "$case\case.json" --review "$case\review.json" --out "$case\checked"
python -X utf8 -B registered.py --verify "$case\checked"
~~~

4. 复核 `siteFaces`、`siteEvidence`、`exteriorFaces`、`exteriorEvidence`。兼容字段 `interiorFaces` 与 `evidenceFaces` 含内外两类。核验会从 `exterior-ids.png` 重新绑定 `exterior.json`，逐像素检查显示范围。外部样本不会进入地块内模型，也不能抵消地块内缺失的类别。范围候选页没有材质成品，`--verify` 用于后续材质目录。

若红线笔宽在道路接头形成留白，先核实独立 `site` 角色只含地界示意。确认后可在 `extension` 对象中增加 `"ignoreSiteStroke":true`，从第二步重选。仅在生成外围候选时忽略该笔画，原地块范围、实体墙、路缘和保护区仍生效。不得用此选项代替修正误合并的 CAD 图层。

**同一材质需要跨界连续延伸时**，旧输入 `"extension":"continuous.png"` 仍接受 0/255 二值蒙版。它允许在整个显示域里共同分面、训练和补色。只在设计师已确认跨界同用途时使用。独立的接驳道路使用上面的对象方式。

## 先看材质

下面的命令只运行分区与检查。将自己的图纸放在本地 `local` 目录，按需修改文件名和图框名。选用全新的输出目录。

~~~powershell
@'
from pathlib import Path
from continuity import build_cad, prepare
from studio.audit import verify

v = build_cad(Path("local/site.dxf"), Path("local/initial"), "0000-tukuang", None)
v = prepare(v, Path("local/reviewed"))
audit = verify(v.parent, v)
print(v / "preview.png")
print(audit["pendingObjects"], audit["failedChecks"])
'@ | python -X utf8 -
~~~

- 图纸需要可用图框与独立闭合的地块边界。默认语义映射见 [studio/source.py](studio/source.py)。输入层名不同时，可通过设置 JSON 的 `layers` 字段指定角色。
- 新图导入时忽略明确命名的中空线层。已有项目只处理符合条件的中空对象、下沉庭院与外廊，按各材质共享边长之和选择占多数的一侧。无有效邻接、边长持平、已确认或手改的对象保留原决定。天窗、采光井、实体墙和独立休息平台单独保留。
- 有修改时输出独立项目并重新封存，保持原版可回看。无修改时返回原版本。检查 `audit.json` 和 `preview.png`，结合 CAD 核对边界。通过局部检查不代表整图已签发。

## 用匹配的样式库导出

原生出图需要 Windows 桌面版 Photoshop、pywin32 和本地授权的莆田标准库。此版本绑定已核对的母版 ID、结构和效果。公开仓库不分发母版图像、图案资源、工程坐标、门头蒙版或成品。没有匹配库时仍可执行上面的测试与材质复核。

已有样式库时，设置 `LANDSCAPE_STYLE_LIBRARY` 指向包含 `母版清单.json` 与 `assets` 的目录。也可运行 `python -X utf8 master.py "D:\本地资料\原始母版.psd"`，从匹配的原 PSD 首次提取。沿用母版原始文件名及版本。默认新库位于本目录的 `莆田标准` 下。

~~~powershell
$env:LANDSCAPE_STYLE_LIBRARY = 'D:\本地资料\莆田标准'
python -X utf8 workflow.py --templates
python -X utf8 workflow.py "D:\项目\对象工坊\project.json" --out "D:\出图\复核稿"
python -X utf8 workflow.py "D:\项目\总平.dxf" --frame "0000-tukuang" --out "D:\出图\新图"
~~~

也可双击 `启动莆田标准导出.cmd`。选择项目清单时复用最新封存版，选择 CAD 时重新识别。CAD 入口生成 3,600 像素宽的复核稿。需要 A1 600 dpi PDF 工作流时，参见[A1 魔棒流程](../README.md#a1-魔棒流程)。

## 工程独立配置与验收

### 提示图层是否命中了实际分面

打开复核页的“提示图层”查看每张图的面内像素和总墨迹。若顶部显示未命中，可点提示定位。空图层没有坐标，需检查导出通道。紫圈只定位原线，重新选面后才可修改样本。不要为提高命中数而扩大地界或同时给路缘两侧填色。

| `reviewCues[].placement` | 观察结果 | 建议处理 |
| --- | --- | --- |
| `empty` | 没有非零墨迹 | 核对透明度、灰度通道和图层开关 |
| `outside` | 有墨迹，全部在显示范围外 | 核对图框、图例与场地配准 |
| `stroke` | 范围内全部在无面号位置 | 查看真实分界，确认排版线是否误入结构底图 |
| `face` | 至少一个正面号被命中 | 复核代表面和周边。之前已采样的面仍保留原决定 |

`audit.json` 中的 `inkPixels`、`inScopePixels` 和 `facePixels` 依次统计所有提示像素、显示域内的提示像素及真正进入分面的提示像素。运行摘要在有未命中提示时另列 `inactiveReviewCues`。早期版本没有这些诊断字段，仍可原样核验。

通用导出不要求门头和植带配置。已登记工程通过本地的 `LANDSCAPE_REVIEW` 文件匹配几何指纹，通过 `LANDSCAPE_GATES` 目录加载对应的门头记录与蒙版。默认位置分别是 `local/review.json` 和 `local/gates`。只有图纸和原版本都匹配时才进行指定的植带拆分。其他项目不得复用旧图的定位点。门头配置匹配时会另存建筑与门头白底的可编辑 PSD 和 PNG。

| 检查环节 | 检查内容 |
| --- | --- |
| 分区 | 对象归属、独立地块范围、相邻材料、蒙版、铺装相位 |
| 植带和道路 | 排除门头和实际铺装，按种子点分离绿带，在限定范围内检查通行面 |
| Photoshop | 分组、标签、填色、可见性、原生效果、图案、ICC、蒙版、合成像素 |
| 输出保护 | 拒绝覆写已有目录，只关闭本次打开的临时文档，核对原会话状态 |

将项目文件和样式资源保存在仓库外或被忽略的本地目录。提交前请检查待提交文件，避免将设计资料混入代码。
