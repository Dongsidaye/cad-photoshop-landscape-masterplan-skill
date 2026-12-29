app.displayDialogs = DialogModes.NO;
var helperName = __HELPER_NAME__;
var doc = app.activeDocument;

__SHARED_JSX_find_item__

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
