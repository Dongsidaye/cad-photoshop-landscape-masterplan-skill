app.displayDialogs = DialogModes.NO;
var helperName = __HELPER_NAME__;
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

var helperGroup = findLayer(doc, '选区辅助');
if (!helperGroup) throw new Error('Missing Photoshop group: 选区辅助');
for (var g = 0; g < doc.layerSets.length; g++) {
    doc.layerSets[g].visible = doc.layerSets[g] == helperGroup;
}
helperGroup.visible = true;
for (var i = 0; i < helperGroup.layers.length; i++) {
    helperGroup.layers[i].visible = helperGroup.layers[i].name == helperName;
}
var helper = findLayer(helperGroup, helperName);
if (!helper) throw new Error('Missing helper layer: ' + helperName);
helper.visible = true;
doc.activeLayer = helper;
doc.selection.deselect();
app.currentTool = 'magicWandTool';
