app.displayDialogs = DialogModes.NO;
var file = new File(__JOB_PATH__);
file.encoding = 'UTF-8';
file.open('r');
var job = eval('(' + file.read() + ')');
file.close();
var doc = app.activeDocument;

function findLayer(container, name) {
    for (var i = 0; i < container.layers.length; i++) {
        var item = container.layers[i];
        if (item.name == name) return item;
        if (item.typename == 'LayerSet') {
            var nested = findLayer(item, name);
            if (nested) return nested;
        }
    }
    return null;
}

var helper = findLayer(doc, '选区辅助');
if (helper) helper.visible = false;
var visibleGroups = ['建筑', '硬质', '绿化', '塑胶', '水体', 'CAD线稿'];
for (var i = 0; i < visibleGroups.length; i++) {
    var group = findLayer(doc, visibleGroups[i]);
    if (group) group.visible = true;
}
var hardTexture = findLayer(doc, 'CAD-铺装排版纹理');
var hasSpecializedHard = findLayer(doc, 'CAD-铺装浅灰纹理') || findLayer(doc, 'CAD-铺装中灰纹理') || findLayer(doc, 'CAD-铺装深灰纹理');
if (hardTexture && !hasSpecializedHard) {
    hardTexture.visible = true;
    hardTexture.opacity = 13;
    hardTexture.move(findLayer(doc, '硬质'), ElementPlacement.PLACEATBEGINNING);
}
if (hardTexture && hasSpecializedHard) hardTexture.visible = false;
var hardTextures = [
    ['CAD-铺装浅灰纹理', '浅灰铺装'],
    ['CAD-铺装中灰纹理', '中灰铺装'],
    ['CAD-铺装深灰纹理', '深灰铺装']
];
for (var h = 0; h < hardTextures.length; h++) {
    var materialTexture = findLayer(doc, hardTextures[h][0]);
    var materialGroup = findLayer(doc, hardTextures[h][1]);
    if (materialTexture && materialGroup) {
        materialTexture.visible = true;
        materialTexture.opacity = 24;
        materialTexture.move(materialGroup, ElementPlacement.PLACEATBEGINNING);
    }
}
var runwayTexture = findLayer(doc, 'CAD-跑道图案纹理');
if (runwayTexture) {
    runwayTexture.visible = true;
    runwayTexture.opacity = 14;
    runwayTexture.move(findLayer(doc, '塑胶'), ElementPlacement.PLACEATBEGINNING);
}
var greenTexture = findLayer(doc, 'CAD-等高线草灌纹理');
var hasSpecializedGreen = findLayer(doc, 'CAD-草坪纹理') || findLayer(doc, 'CAD-灌木纹理');
if (greenTexture && !hasSpecializedGreen) {
    greenTexture.visible = true;
    greenTexture.opacity = 12;
    greenTexture.move(findLayer(doc, '绿化'), ElementPlacement.PLACEATBEGINNING);
}
if (greenTexture && hasSpecializedGreen) greenTexture.visible = false;
var lawnTexture = findLayer(doc, 'CAD-草坪纹理');
if (lawnTexture) {
    lawnTexture.visible = true;
    lawnTexture.opacity = 12;
    lawnTexture.move(findLayer(doc, '绿化'), ElementPlacement.PLACEATBEGINNING);
}
var shrubTexture = findLayer(doc, 'CAD-灌木纹理');
if (shrubTexture) {
    shrubTexture.visible = true;
    shrubTexture.opacity = 16;
    shrubTexture.move(findLayer(doc, '绿化'), ElementPlacement.PLACEATBEGINNING);
}
var waterTexture = findLayer(doc, 'CAD-水景铺装纹理');
if (waterTexture) {
    waterTexture.visible = true;
    waterTexture.opacity = 12;
    waterTexture.move(findLayer(doc, '水体'), ElementPlacement.PLACEATBEGINNING);
}
var lineGroup = findLayer(doc, 'CAD线稿');
if (lineGroup) {
    lineGroup.opacity = 100;
    lineGroup.move(doc, ElementPlacement.PLACEATBEGINNING);
}
var styleLibrary = findLayer(doc, '参考材质库-模型0707');
if (styleLibrary) styleLibrary.visible = false;

var options = new PhotoshopSaveOptions();
options.embedColorProfile = true;
options.maximizeCompatibility = true;
doc.saveAs(new File(job.final_psd), options, true);
var preview = doc.duplicate('Landscape_Color_Plan_Preview', true);
if (preview.width.value > 2400) preview.resizeImage(UnitValue(2400, 'px'), null, null, ResampleMethod.BICUBICSHARPER);
var jpeg = new JPEGSaveOptions();
jpeg.quality = 9;
preview.saveAs(new File(job.preview_jpg), jpeg, true);
preview.close(SaveOptions.DONOTSAVECHANGES);
