app.displayDialogs = DialogModes.NO;
var spec = __MAGIC_SPEC__;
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

function magicWand(point) {
    var desc = new ActionDescriptor();
    var ref = new ActionReference();
    ref.putProperty(charIDToTypeID('Chnl'), charIDToTypeID('fsel'));
    desc.putReference(charIDToTypeID('null'), ref);
    var position = new ActionDescriptor();
    position.putUnitDouble(charIDToTypeID('Hrzn'), charIDToTypeID('#Pxl'), point[0]);
    position.putUnitDouble(charIDToTypeID('Vrtc'), charIDToTypeID('#Pxl'), point[1]);
    desc.putObject(charIDToTypeID('T   '), charIDToTypeID('Pnt '), position);
    desc.putInteger(charIDToTypeID('Tlrn'), spec.tolerance);
    desc.putBoolean(charIDToTypeID('AntA'), true);
    desc.putBoolean(charIDToTypeID('Cntg'), true);
    executeAction(charIDToTypeID('setd'), desc, DialogModes.NO);
}

var helperGroup = findLayer(doc, '选区辅助');
if (!helperGroup) throw new Error('Missing Photoshop group: 选区辅助');
for (var g = 0; g < doc.layerSets.length; g++) doc.layerSets[g].visible = doc.layerSets[g] == helperGroup;
for (var h = 0; h < helperGroup.layers.length; h++) helperGroup.layers[h].visible = false;
var helper = findLayer(helperGroup, spec.helper);
if (!helper) throw new Error('Missing helper layer: ' + spec.helper);
helper.visible = true;
doc.activeLayer = helper;
doc.selection.deselect();
app.currentTool = 'magicWandTool';

var width = doc.width.value;
var height = doc.height.value;
var channels = [];
for (var p = 0; p < spec.points.length; p++) {
    magicWand(spec.points[p]);
    var b = doc.selection.bounds;
    if (b[0].value <= 0 || b[1].value <= 0 || b[2].value >= width || b[3].value >= height) {
        doc.selection.deselect();
        for (var c = channels.length - 1; c >= 0; c--) channels[c].remove();
        throw new Error('Magic Wand seed ' + p + ' leaked to the page edge; repair CAD boundaries or change the seed point.');
    }
    var channel = doc.channels.add();
    channel.name = '__CPV2_MAGIC_' + p;
    doc.selection.store(channel);
    channels.push(channel);
}
doc.selection.deselect();
for (var c = 0; c < channels.length; c++) {
    doc.selection.load(channels[c], c == 0 ? SelectionType.REPLACE : SelectionType.EXTEND);
}
for (var c = channels.length - 1; c >= 0; c--) channels[c].remove();
