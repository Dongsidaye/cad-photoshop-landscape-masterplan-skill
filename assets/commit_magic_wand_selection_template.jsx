app.preferences.rulerUnits = Units.PIXELS;
app.displayDialogs = DialogModes.NO;
var spec = __FILL_SPEC__;

function color(hex) {
    var value = new SolidColor();
    value.rgb.red = parseInt(hex.substr(1, 2), 16);
    value.rgb.green = parseInt(hex.substr(3, 2), 16);
    value.rgb.blue = parseInt(hex.substr(5, 2), 16);
    return value;
}

function groupByName(doc, name) {
    for (var i = 0; i < doc.layerSets.length; i++) {
        if (doc.layerSets[i].name == name) return doc.layerSets[i];
    }
    throw new Error('Layer group not found: ' + name);
}

function addMaskFromSelection(layer) {
    app.activeDocument.activeLayer = layer;
    var desc = new ActionDescriptor();
    desc.putClass(charIDToTypeID('Nw  '), charIDToTypeID('Chnl'));
    var ref = new ActionReference();
    ref.putEnumerated(charIDToTypeID('Chnl'), charIDToTypeID('Chnl'), charIDToTypeID('Msk '));
    desc.putReference(charIDToTypeID('At  '), ref);
    desc.putEnumerated(charIDToTypeID('Usng'), charIDToTypeID('UsrM'), charIDToTypeID('RvlS'));
    executeAction(charIDToTypeID('Mk  '), desc, DialogModes.NO);
}

function applyColorOverlay(layer, hex) {
    var c = color(hex).rgb;
    app.activeDocument.activeLayer = layer;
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
    rgb.putDouble(charIDToTypeID('Rd  '), c.red);
    rgb.putDouble(charIDToTypeID('Grn '), c.green);
    rgb.putDouble(charIDToTypeID('Bl  '), c.blue);
    overlay.putObject(charIDToTypeID('Clr '), charIDToTypeID('RGBC'), rgb);
    effects.putObject(charIDToTypeID('SoFi'), charIDToTypeID('SoFi'), overlay);
    desc.putObject(charIDToTypeID('T   '), charIDToTypeID('Lefx'), effects);
    executeAction(charIDToTypeID('setd'), desc, DialogModes.NO);
}

var doc = app.activeDocument;
try { var selectionBounds = doc.selection.bounds; } catch (error) { throw new Error('Magic Wand selection is empty'); }
doc.selection.expand(1);
var layer = doc.artLayers.add();
layer.name = spec.name;
doc.selection.fill(color('#FFFFFF'));
addMaskFromSelection(layer);
applyColorOverlay(layer, spec.color);
layer.move(groupByName(doc, spec.group), ElementPlacement.INSIDE);
doc.selection.deselect();
