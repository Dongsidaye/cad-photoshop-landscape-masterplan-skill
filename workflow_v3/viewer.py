"""Build the self-contained PSD style acceptance viewer."""

import base64
import json
from pathlib import Path


def _embedded_png(filename: str) -> str:
    data = Path(filename).read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"预览文件必须为 PNG：{filename}")
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def build(out: Path, catalog: dict, results: list[dict]) -> Path:
    """Embed previews and return the path to the generated HTML file."""
    samples = [{**sample, **{k:_embedded_png(sample[k]) for k in ("on","off","white") if sample.get(k)}} for sample in results]
    if catalog.get("preview"):
        catalog = {**catalog, "preview":_embedded_png(catalog["preview"])}
    payload = json.dumps(
        {"catalog": catalog, "samples": samples}, ensure_ascii=False, allow_nan=False
    ).replace("<", "\\u003c")
    target = out / "莆田标准对照.html"
    target.write_text(_PAGE.replace("<!--PAYLOAD-->", payload, 1), encoding="utf-8")
    return target


_PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>莆田标准对照</title>
<style>
:root{color-scheme:dark;--bg:#13171a;--panel:#1d2327;--stroke:#333d43;--ink:#edf2f3;--muted:#aab8bf;--accent:#9de1ca;font-family:"Microsoft YaHei",system-ui,sans-serif}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);min-height:100vh}
button,input{font:inherit}
button{color:inherit;cursor:pointer}
button:focus-visible,input:focus-visible,summary:focus-visible,.divider:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.header,.shell{max-width:1640px;margin:auto}
.header{padding:28px 28px 17px;display:flex;align-items:end;justify-content:space-between;gap:18px;flex-wrap:wrap}
h1,h2,p{margin:0}
h1{font-size:clamp(26px,4vw,40px);letter-spacing:.035em}
h2{font-size:15px}
.caption{font-size:13px;color:var(--muted);margin-top:6px}
.nav,.toolbar,.controls,.search-row{display:flex;align-items:center;gap:7px;flex-wrap:wrap}
.nav button,.toolbar button,.search-row button{background:#252d32;border:1px solid var(--stroke);border-radius:6px;padding:7px 11px;font-size:13px}
button[aria-pressed=true],.sample[aria-current=true]{color:var(--accent);border-color:var(--accent)}
.shell{padding:0 28px 24px;display:grid;grid-template-columns:minmax(0,1fr) minmax(300px,365px);gap:14px}
.card{min-width:0;border:1px solid var(--stroke);background:var(--panel);border-radius:12px;overflow:hidden}
.bar{padding:12px 14px;min-height:57px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
.meta,.zoom,.hint{font-size:12px;color:var(--muted)}
.zoom{min-width:48px;text-align:center;font-variant-numeric:tabular-nums}
.stage,#overlay{background-color:#22292d;background-image:conic-gradient(#293238 25%,transparent 0 50%,#293238 0 75%,transparent 0);background-size:24px 24px}
.stage{position:relative;height:clamp(300px,65vh,860px);overflow:hidden;touch-action:none;cursor:grab}
.stage.panning{cursor:grabbing}
.pane{position:absolute;inset:0;pointer-events:none;overflow:hidden}
.pane img{position:absolute;left:0;top:0;max-width:none;transform-origin:top left;user-select:none}
.divider{position:absolute;top:0;bottom:0;left:50%;width:28px;transform:translateX(-50%);display:grid;place-items:center;cursor:col-resize;z-index:2;touch-action:none}
.divider::before{content:"";position:absolute;top:0;bottom:0;width:2px;background:#fff;box-shadow:0 0 4px #23282b}
.divider span{position:relative;padding:5px 7px;border-radius:5px;background:#f0f4ef;color:#192024;font-size:14px;font-weight:bold}
.controls button{color:#d4e7e4;background:#243338;border:1px solid #415957;border-radius:5px;padding:5px 9px}
.badge{position:absolute;z-index:1;top:12px;background:#161d22eb;color:#fff;border:1px solid #516069;border-radius:5px;padding:5px 8px;font-size:12px;pointer-events:none}
.badge.left{left:12px}.badge.right{right:12px}
.controls{padding:10px 14px;border-top:1px solid var(--stroke);font-size:12px}
.controls input{min-width:96px;width:170px;max-width:55%;accent-color:var(--accent)}
.controls output{min-width:36px}.hint{margin-left:auto}
.side{display:flex;flex-direction:column}
.side-head{padding:12px 12px 10px;border-bottom:1px solid var(--stroke)}
.side-head h2{margin-bottom:9px}
.search-row{flex-wrap:nowrap}
.search-row input{width:100%;min-width:0;border-radius:5px;border:1px solid var(--stroke);background:#141a1e;color:var(--ink);padding:7px 9px;font-size:13px}
.search-row button{white-space:nowrap}
.tree{overflow:auto;height:clamp(230px,43vh,570px);padding:6px 0}
.tree ul{margin:0;padding:0;list-style:none}
.tree ul ul{padding-left:13px}
.node{display:flex;align-items:center;gap:3px}
.node{box-shadow:inset 5px 0 var(--layer-label,transparent);padding-left:3px}
.node.selected{background:#2b4846}
.node .toggle{flex:0 0 22px;border:0;background:none;color:var(--muted);padding:5px 2px;font-size:12px}
.node .pick{display:flex;align-items:center;gap:6px;background:none;border:0;min-width:0;flex:1;text-align:left;padding:6px 8px 6px 0;font-size:12px}
.node .pick:hover{background:#ffffff13}
.swatch{width:11px;height:11px;border:1px solid #ffffff55;border-radius:2px;flex:none}
.layer-icon{color:var(--muted);width:14px;text-align:center;flex:none}
.layer-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1}
.layer-tags{font-size:10px;color:var(--muted);white-space:nowrap}
.detail{margin:0;padding:13px 14px;border-top:1px solid var(--stroke);min-height:105px;font-size:12px;overflow-wrap:anywhere}
.detail dl{display:grid;grid-template-columns:max-content 1fr;gap:6px 11px;margin:8px 0 0}
.detail dt{color:var(--muted)}.detail dd{margin:0}
.reference{background:var(--panel);border:1px solid var(--stroke);color:var(--ink);padding:15px;max-width:96vw;border-radius:12px}
.reference::backdrop{background:#080e11db}
.reference img{display:block;max-height:80vh;max-width:90vw;object-fit:contain}
.reference button,.detail button{border:1px solid #54857f;border-radius:5px;padding:6px 10px;font-size:12px;background:#2b4846;color:#d9f6f1}
.reference .toolbar{justify-content:space-between;margin:0 0 12px}
.detail button{margin-top:12px}
.tag-fx{font:italic 600 13px Georgia,serif;color:#b0c8cc}
.explain{font-size:12px;line-height:1.7;color:var(--muted);padding:8px 14px 14px;margin:0}
.master .empty{overflow-wrap:anywhere}
.master{grid-column:1/-1}
.master summary{cursor:pointer;padding:13px 14px;font-size:14px}
.inventory{overflow:auto;max-height:430px}
table{width:100%;border-collapse:collapse;font-size:12px}
th,td{padding:7px 12px;text-align:left;border-top:1px solid var(--stroke)}
th{background:var(--panel);position:sticky;top:0}
.empty{padding:12px;color:var(--muted);font-size:12px}
[hidden]{display:none!important}
@media(max-width:850px){.shell{grid-template-columns:minmax(0,1fr)}.header,.shell{padding-left:12px;padding-right:12px}.stage{height:clamp(320px,55vh,640px)}.tree{height:310px}}
</style>
</head>
<body>
<header class="header">
  <div><h1>莆田标准对照</h1><p id="catalog-meta" class="caption"></p></div>
  <nav class="nav"><button type="button" id="reference" hidden>莆田原图</button><div id="samples" class="nav" aria-label="验收样稿"></div></nav>
</header>
<dialog class="reference" id="preview"><div class="toolbar"><h2>莆田母版 · 原文件合成缩览</h2><button id="dismiss" type="button">关闭</button></div>
<img id="origin" alt="莆田母版原图"></dialog>
<main class="shell">
  <section class="card" aria-label="开关效果对照">
    <div class="bar">
      <div><h2 id="sample-title">预览</h2><p id="sample-meta" class="meta"></p></div>
      <div class="toolbar" aria-label="缩放">
        <button id="alternate" type="button" hidden aria-pressed="false">对比建筑白底</button>
        <button id="zoom-out" type="button" aria-label="缩小">−</button>
        <output id="zoom" class="zoom"></output>
        <button id="zoom-in" type="button" aria-label="放大">＋</button>
        <button id="fit" type="button">适合窗口</button>
      </div>
    </div>
    <div id="stage" class="stage">
      <div class="pane"><img id="off" alt="关闭图层效果"></div>
      <div id="overlay" class="pane"><img id="on" alt="开启图层效果"></div>
      <span id="label-on" class="badge left">效果开启</span><span id="label-off" class="badge right">效果关闭</span>
      <div id="divider" class="divider" aria-hidden="true"><span>↔</span></div>
    </div>
    <div class="controls">
      <label for="split">开关分界</label>
      <input id="split" type="range" min="0" max="100" value="50">
      <output id="split-value" for="split">50%</output>
      <button type="button" id="complete">只看成图</button>
      <button type="button" id="half">对半比较</button>
      <span class="hint">滚轮缩放 · 拖动画布平移 · 拖动分界线比较</span>
    </div>
    <p class="explain" id="scope"></p>
  </section>
  <aside class="side card" aria-label="图层检查">
    <div class="side-head">
      <h2>图层</h2>
      <div class="search-row">
        <input id="filter" type="search" placeholder="搜索名称、路径、效果或角色" aria-label="搜索图层">
        <button id="master-toggle" type="button" aria-pressed="false">查看母版</button>
      </div>
    </div>
    <div id="tree" class="tree" aria-label="图层层级"></div>
    <section id="detail" class="detail" aria-live="polite"></section>
  </aside>
  <details class="master card">
    <summary>母版清单</summary>
    <div id="patterns" class="empty"></div>
    <div class="inventory">
      <table>
        <thead><tr><th>ID</th><th>路径</th><th>可见</th><th>标签</th><th>底色采样</th><th>效果</th></tr></thead>
        <tbody id="inventory"></tbody>
      </table>
    </div>
  </details>
</main>
<script id="payload" type="application/json"><!--PAYLOAD--></script>
<script>
"use strict";
const {catalog, samples} = JSON.parse(document.getElementById("payload").textContent);
const $ = id => document.getElementById(id);
function element(tag, value, className) {
  const node = document.createElement(tag);
  if (value != null) node.textContent = value;
  if (className) node.className = className;
  return node;
}
const format = value => value == null ? "—" : value.toLocaleString("zh-CN");
const effects = layer => (layer.fx || []).join("、") || "—";
const sourceById = new Map(catalog.layers.map(layer => [layer.id, layer]));
const labels = ["", "#ca6269", "#dc9560", "#e6cc69", "#83bb87", "#71a9d6", "#b28ed3", "#929a9f"];
const labelNames = ["无单独标签", "红", "橙", "黄", "绿", "蓝", "紫", "灰"];
if(catalog.preview){
  $("reference").hidden=false;
  $("reference").onclick=()=>{$("origin").src=catalog.preview;$("preview").showModal()};
  $("dismiss").onclick=()=>$("preview").close();
}
const stage = $("stage");
const images = [$("on"), $("off")];
const divider = $("divider");
let current, showMaster = false, selected = null, collapsed = new Set();
let scale = 1, x = 0, y = 0, fitted = true, pan = null, activeDivider = null;

function setSplit(value) {
  value = Math.round(Math.max(0, Math.min(100, value)));
  $("split").value = value;
  $("split-value").value = value + "%";
  $("overlay").style.clipPath = "inset(0 " + (100 - value) + "% 0 0)";
  divider.style.left = value + "%";
  divider.hidden=value===100||value===0;
  $("label-on").hidden = value === 0;
  $("label-off").hidden = value === 100;
}
function draw() {
  for (const img of images) img.style.transform = "translate(" + x + "px," + y + "px) scale(" + scale + ")";
  $("zoom").value = Math.round(scale * 100) + "%";
}
function fitScale() {
  return Math.min(stage.clientWidth / current.width, stage.clientHeight / current.height, 1);
}
function fit() {
  if (!current) return;
  scale = fitScale();
  x = (stage.clientWidth - current.width * scale) / 2;
  y = (stage.clientHeight - current.height * scale) / 2;
  fitted = true;
  draw();
}
function zoom(factor, cx = stage.clientWidth / 2, cy = stage.clientHeight / 2) {
  if (!current) return;
  const next = Math.max(fitScale() / 2, Math.min(12, scale * factor));
  x = cx - (cx - x) * next / scale;
  y = cy - (cy - y) * next / scale;
  scale = next;
  fitted = false;
  draw();
}
$("split").addEventListener("input", event => setSplit(Number(event.target.value)));
$("complete").onclick=()=>setSplit(100);
$("half").onclick=()=>setSplit(50);
$("zoom-in").onclick = () => zoom(1.35);
$("zoom-out").onclick = () => zoom(1 / 1.35);
$("fit").onclick = fit;
new ResizeObserver(() => { if (fitted) fit(); }).observe(stage);
stage.addEventListener("wheel", event => {
  if (!current) return;
  event.preventDefault();
  const bounds = stage.getBoundingClientRect();
  zoom(event.deltaY < 0 ? 1.12 : 1 / 1.12, event.clientX - bounds.left, event.clientY - bounds.top);
}, {passive:false});
stage.addEventListener("pointerdown", event => {
  if (!current || pan || event.button !== 0 || event.target.closest(".divider")) return;
  pan = {id:event.pointerId, left:event.clientX - x, top:event.clientY - y};
  stage.setPointerCapture(event.pointerId);
  stage.classList.add("panning");
});
stage.addEventListener("pointermove", event => {
  if (!pan || event.pointerId !== pan.id) return;
  x = event.clientX - pan.left;
  y = event.clientY - pan.top;
  fitted = false;
  draw();
});
stage.addEventListener("lostpointercapture", event => {
  if (!pan || event.pointerId !== pan.id) return;
  pan = null;
  stage.classList.remove("panning");
});
divider.addEventListener("pointerdown", event => {
  if (!current || activeDivider != null || event.button !== 0) return;
  activeDivider = event.pointerId;
  divider.setPointerCapture(event.pointerId);
});
divider.addEventListener("pointermove", event => {
  if (activeDivider !== event.pointerId) return;
  const bounds = stage.getBoundingClientRect();
  setSplit(100 * (event.clientX - bounds.left) / bounds.width);
});
divider.addEventListener("lostpointercapture", event => {
  if (activeDivider === event.pointerId) activeDivider = null;
});

function labelLayer(layer) {
  if (layer.group) return "组";
  if (showMaster) return "";
  if (!layer.mask) return "底纸";
  if (!layer.pixels) return "空位";
  if (current.kind==="swatches") return layer.fx.length ? "试片" : "图例";
  return layer.derived ? "衍生" : "母版";
}
function showDetail(layer) {
  const detail = $("detail");
  detail.replaceChildren(element("h2", layer ? layer.name : "图层详情"));
  if (!layer) {
    detail.append(element("p", "点击图层查看底色、来源与效果参数。彩色竖线对应 Photoshop 标签，色块显示未叠加效果的填充底色。", "caption"));
    return;
  }
  const fields = [
    ["路径", layer.path], ["状态", [layer.visible ? "可见" : "隐藏", labelLayer(layer)].filter(Boolean).join(" · ")],
    ["标签", labelNames[layer.label]], [showMaster ? "底色采样" : "填充底色", layer.rgb || "—"],
    ["不透明度", Math.round(layer.opacity*100/255)+"%"],
  ];
  for(const fx of layer.effects || []){
    const info = [fx.texture,fx.color,fx.opacity!=null ? fx.opacity+"%" : "",
      fx.scale!=null ? "缩放 "+fx.scale+"%" : "",fx.stroke!=null ? fx.stroke+" px" : "",
      fx.distance!=null ? "距离 "+fx.distance+" px" : "",fx.size!=null ? "大小 "+fx.size+" px" : "",
      fx.global?"全局光 "+catalog.angle+"°":fx.angle!=null?fx.angle+"°":""].filter(Boolean);
    fields.push([fx.name,info.join(" · ")||"已开启"]);
  }
  if(!layer.fx.length&&!layer.group)fields.push(["效果","无"]);
  if (!showMaster) {
    const source = sourceById.get(layer.source);
    fields.push(["来源", source ? "#" + source.id + " " + source.path : layer.source == null ? "—" : "#" + layer.source]);
    if (layer.mask) fields.push(["蒙版像素", format(layer.pixels)]);
  }else fields.push(["母版编号","#"+layer.id]);
  const list = element("dl");
  for (const [key, value] of fields) list.append(element("dt", key), element("dd", value));
  detail.append(list);
  const src=showMaster?layer.id:layer.source;
  const index=samples.findIndex(s=>s.swatches?.some(q=>q.source===src));
  if(index>=0){
    const jump=element("button","放大查看母版试片");
    jump.onclick=()=>{
      choose(index);
      setSplit(50);
      const [a,b,c,d]=current.swatches.find(q=>q.source===src).box;
      scale=Math.min(stage.clientWidth/(c-a+100),stage.clientHeight/(d-b+210));
      x=stage.clientWidth/2-(a+c)*scale/2;
      y=stage.clientHeight/2-((b+d)/2-25)*scale;
      fitted=false;draw();
      selected=current.layers.find(l=>l.source===src);
      renderTree();showDetail(selected);
      $("tree").querySelector(".selected")?.scrollIntoView({block:"nearest"});
      stage.scrollIntoView({block:"nearest"});
    };
    detail.append(jump);
  }
}
function makeTree(layers) {
  const roots = [], parents = [];
  for (const layer of layers) {
    while (parents.length && !layer.path.startsWith(parents.at(-1).layer.path + "/")) parents.pop();
    const node = {layer, children:[]};
    (parents.length ? parents.at(-1).children : roots).push(node);
    if (layer.group) parents.push(node);
  }
  return roots;
}
function matching(nodes, query) {
  return nodes.flatMap(({layer, children}) => {
    const haystack = [layer.path, layer.name, effects(layer), layer.role, layer.rgb, labelLayer(layer),labelNames[layer.label]+"色标签",layer.effects.map(f=>f.color||f.texture).join(" ")].join(" ").toLowerCase();
    const matches = matching(children, query);
    return haystack.includes(query) ? [{layer, children}] : matches.length ? [{layer, children:matches}] : [];
  });
}
function renderNodes(nodes, query) {
  const list = element("ul");
  for (const {layer, children} of nodes) {
    const item = element("li");
    const row = element("div", null, layer === selected ? "node selected" : "node");
    const marker = element("span", "", "toggle");
    const color = element("span", "", "swatch");
    const label = labels[layer.label];
    if (label) row.style.setProperty("--layer-label", label);
    const rgb = /^#[0-9a-f]{6}$/i.test(layer.rgb || "") ? layer.rgb : "";
    if (rgb) color.style.backgroundColor = rgb;
    const pick = element("button", null, "pick");
    pick.type = "button";
    pick.title = layer.path;
    pick.setAttribute("aria-pressed", String(layer === selected));
    pick.append(element("span", layer.visible ? "●" : "○", "layer-icon"), color,
      element("span", layer.name, "layer-name"), element("span", labelLayer(layer), "layer-tags"),element("span",layer.fx.length?"fx":"","tag-fx"));
    pick.onclick = () => {
      $("tree").querySelector(".selected")?.classList.remove("selected");
      $("tree").querySelector('.pick[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
      selected = layer;
      row.classList.add("selected");
      pick.setAttribute("aria-pressed", "true");
      showDetail(selected);
    };
    row.append(marker, pick);
    item.append(row);
    if (children.length) {
      const nested = renderNodes(children, query);
      nested.hidden = !query && collapsed.has(layer.id);
      const toggle = element("button", nested.hidden ? "▸" : "▾", "toggle");
      toggle.type = "button";
      toggle.setAttribute("aria-label", layer.name + "子图层");
      toggle.setAttribute("aria-expanded", String(!nested.hidden));
      toggle.disabled = Boolean(query);
      toggle.onclick = () => {
        nested.hidden = !nested.hidden;
        toggle.textContent = nested.hidden ? "▸" : "▾";
        toggle.setAttribute("aria-expanded", String(!nested.hidden));
        if (nested.hidden) collapsed.add(layer.id);
        else collapsed.delete(layer.id);
      };
      marker.replaceWith(toggle);
      item.append(nested);
    }
    list.append(item);
  }
  return list;
}
function renderTree() {
  const query = $("filter").value.trim().toLowerCase();
  const roots = makeTree(showMaster ? catalog.layers : current?.layers || []);
  const nodes = query ? matching(roots, query) : roots;
  $("tree").replaceChildren(nodes.length ? renderNodes(nodes, query) : element("p", "没有匹配的图层", "empty"));
}
function switchTree(master) {
  showMaster = master;
  const button = $("master-toggle");
  button.setAttribute("aria-pressed", String(master));
  button.textContent = master ? "返回样稿" : "查看母版";
  selected = null;
  collapsed = new Set();
  $("filter").value = "";
  $("tree").scrollTop = 0;
  renderTree();
  showDetail();
}
$("filter").addEventListener("input", renderTree);
$("master-toggle").onclick = () => switchTree(!showMaster);

function choose(index) {
  current = samples[index];
  $("alternate").hidden=!current.white;
  $("alternate").setAttribute("aria-pressed","false");
  $("alternate").textContent="对比建筑白底";
  $("label-on").textContent="效果开启";
  $("label-off").textContent="效果关闭";
  $("scope").textContent=current.kind==="swatches" ?
    "35 套母版样式 · 点击右侧图层可放大试片。试片只展示图层效果，多色树冠以采样色示意。" :
    "实绘可见 "+current.visibleStyled+" 个效果层，含 "+current.visibleEffects+" 项效果。空位保留样式，未参与画面。"+(current.pendingObjects?"原项目仍有 "+current.pendingObjects+" 个对象待核。":"")+
    (current.white?"建筑和门头可一起切换白底，投影保持独立。":"");
  $("sample-title").textContent = current.name;
  $("sample-meta").textContent = format(current.width) + " × " + format(current.height)
    + " px · 效果变化 " + format(current.changed) + " 像素";
  for (const [i, button] of Array.from($("samples").children).entries()) button.setAttribute("aria-current", String(i === index));
  for (const img of images) {
    img.width = current.width;
    img.height = current.height;
    img.src = current[img.id];
  }
  setSplit(current.kind==="swatches"?100:50);
  fit();
  switchTree(false);
}
$("alternate").onclick=()=>{
  const alt=$("alternate").getAttribute("aria-pressed")!=="true";
  $("alternate").setAttribute("aria-pressed",String(alt));
  $("alternate").textContent=alt?"返回效果对照":"对比建筑白底";
  $("label-on").textContent=alt?"莆田深灰":"效果开启";
  $("label-off").textContent=alt?"建筑白底":"效果关闭";
  $("off").src=alt?current.white:current.off;
  setSplit(50);
};
for (const [index, sample] of samples.entries()) {
  const button = element("button", sample.name, "sample");
  button.type = "button";
  button.onclick = () => choose(index);
  $("samples").append(button);
}
$("catalog-meta").textContent = catalog.name + " · " + format(catalog.width) + " × " + format(catalog.height)
  + " px · " + format(catalog.dpi) + " dpi";
$("patterns").textContent = "内嵌图案 "+catalog.patterns.length+" 个 · " + catalog.patterns.map(t=>t.name||t).join("、")
  + " · 全局光角度 " + format(catalog.angle) + "° · 高度 " + format(catalog.altitude) + "°";
for (const layer of catalog.layers) {
  const row = element("tr");
  for (const value of [layer.id, layer.path, layer.visible ? "可见" : "隐藏",labelNames[layer.label], layer.rgb || "—", effects(layer)]) row.append(element("td", value));
  $("inventory").append(row);
}
if (samples.length) {
  const preferred = samples.findIndex(sample => sample.white);
  choose(Math.max(preferred, 0));
} else {
  $("sample-meta").textContent = "没有可用的样稿";
  setSplit(50);
  switchTree(true);
}
</script>
</body>
</html>
"""
