# V3　从 CAD 材质复核到 Photoshop 分层出图

这套流程根据 CAD 几何生成可复核的对象、材质蒙版和通路检查结果。已确认的对象工坊项目可以直接复用。完整样式导出会生成分层 PSD、合成 PNG、TIFF、效果开关对照、图层清单和读回记录。

先看[真实项目的局部截图](../README.md#项目局部)，对照灌木带、外廊和图层效果。想亲手检查步道是否连通，可以运行[虚构庭院示例](../README.md#庭院示例)。

## 安装与测试

建议使用 Windows、Python 3.12。以下命令从仓库根目录开始。测试在临时目录构造 DXF，不需要原项目、母版、Photoshop 或 AutoCAD。

~~~powershell
Set-Location workflow_v3
python -m pip install -r requirements.txt
python -X utf8 -m unittest -v test_v3
~~~

测试覆盖相邻材质的共同边长、人工改判、真实采光构件、墙体保护、限定范围内的道路连通性，以及明确命名的中空线层。若从 DWG 直接开始，需安装 AutoCAD Core Console，或预先导出 DXF。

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

通用导出不要求门头和植带配置。已登记工程通过本地的 `LANDSCAPE_REVIEW` 文件匹配几何指纹，通过 `LANDSCAPE_GATES` 目录加载对应的门头记录与蒙版。默认位置分别是 `local/review.json` 和 `local/gates`。只有图纸和原版本都匹配时才进行指定的植带拆分。其他项目不得复用旧图的定位点。门头配置匹配时会另存建筑与门头白底的可编辑 PSD 和 PNG。

| 检查环节 | 检查内容 |
| --- | --- |
| 分区 | 对象归属、独立地块范围、相邻材料、蒙版、铺装相位 |
| 植带和道路 | 排除门头和实际铺装，按种子点分离绿带，在限定范围内检查通行面 |
| Photoshop | 分组、标签、填色、可见性、原生效果、图案、ICC、蒙版、合成像素 |
| 输出保护 | 拒绝覆写已有目录，只关闭本次打开的临时文档，核对原会话状态 |

将项目文件和样式资源保存在仓库外或被忽略的本地目录。提交前请检查待提交文件，避免将设计资料混入代码。
