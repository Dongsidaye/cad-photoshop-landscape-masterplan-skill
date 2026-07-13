app.displayDialogs = DialogModes.NO;
var file = new File(__JOB_PATH__);
file.encoding = 'UTF-8';
if (!file.open('r')) throw new Error('Cannot open job: ' + file.fsName);
var job = eval('(' + file.read() + ')');
file.close();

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

function applyColorOverlay(layer, red, green, blue) {
    var doc = app.activeDocument;
    doc.activeLayer = layer;
    var desc = new ActionDescriptor();
    var ref = new ActionReference();
    ref.putProperty(charIDToTypeID('Prpr'), charIDToTypeID('Lefx'));
    ref.putEnumerated(charIDToTypeID('Lyr '), charIDToTypeID('Ordn'), charIDToTypeID('Trgt'));
    desc.putReference(charIDToTypeID('null'), ref);
    var effects = new ActionDescriptor();
    effects.putUnitDouble(charIDToTypeID('Scl '), charIDToTypeID('#Prc'), 100);
    var overlay = new ActionDescriptor();
    overlay.putBoolean(charIDToTypeID('enab'), true);
    overlay.putBoolean(stringIDToTypeID('present'), true);
    overlay.putBoolean(stringIDToTypeID('showInDialog'), true);
    overlay.putEnumerated(charIDToTypeID('Md  '), charIDToTypeID('BlnM'), charIDToTypeID('Nrml'));
    overlay.putUnitDouble(charIDToTypeID('Opct'), charIDToTypeID('#Prc'), 100);
    var rgb = new ActionDescriptor();
    rgb.putDouble(charIDToTypeID('Rd  '), red);
    rgb.putDouble(charIDToTypeID('Grn '), green);
    rgb.putDouble(charIDToTypeID('Bl  '), blue);
    overlay.putObject(charIDToTypeID('Clr '), charIDToTypeID('RGBC'), rgb);
    effects.putObject(charIDToTypeID('SoFi'), charIDToTypeID('SoFi'), overlay);
    desc.putObject(charIDToTypeID('T   '), charIDToTypeID('Lefx'), effects);
    executeAction(charIDToTypeID('setd'), desc, DialogModes.NO);
}

var qa = app.activeDocument.duplicate('CPV2_Registration_QA', false);
for (var g = 0; g < qa.layerSets.length; g++) qa.layerSets[g].visible = false;
var lineGroup = findLayer(qa, 'CAD线稿');
var hardGroup = findLayer(qa, '硬质');
if (!lineGroup || !hardGroup) throw new Error('Missing QA layer groups');
lineGroup.visible = true;
hardGroup.visible = true;
for (var h = 0; h < hardGroup.layers.length; h++) hardGroup.layers[h].visible = false;
var base = findLayer(qa, 'CAD-基础线稿（8图层+0000-tukuang）');
var paving = findLayer(qa, 'CAD-铺装排版纹理');
if (!base || !paving) throw new Error('Missing QA line layers');
base.visible = true;
paving.visible = true;
base.blendMode = BlendMode.NORMAL;
paving.blendMode = BlendMode.NORMAL;
base.opacity = 72;
paving.opacity = 72;
applyColorOverlay(base, 255, 0, 180);
applyColorOverlay(paving, 0, 180, 255);
lineGroup.move(qa, ElementPlacement.PLACEATBEGINNING);
if (qa.width.value > 2400) qa.resizeImage(UnitValue(2400, 'px'), null, null, ResampleMethod.BICUBICSHARPER);
var jpeg = new JPEGSaveOptions();
jpeg.quality = 10;
qa.saveAs(new File(job.registration_preview), jpeg, true);
qa.close(SaveOptions.DONOTSAVECHANGES);
