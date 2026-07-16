app.preferences.rulerUnits = Units.PIXELS;
app.displayDialogs = DialogModes.NO;
var spec = __CLASS_SPEC__;
var doc = app.activeDocument;

function writeFatalReport(message) {
    var fatal = new File(spec.reportPath);
    fatal.encoding = 'UTF-8';
    if (fatal.open('w')) {
        fatal.write(['class=' + spec.className, 'requested=' + spec.regions.length, 'fatal=' + message].join('\n'));
        fatal.close();
    }
}

function color(hex) {
    var value = new SolidColor();
    value.rgb.red = parseInt(hex.substr(1, 2), 16);
    value.rgb.green = parseInt(hex.substr(3, 2), 16);
    value.rgb.blue = parseInt(hex.substr(5, 2), 16);
    return value;
}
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
function groupByName(name) {
    var parts = name.split('/');
    var container = doc;
    for (var p = 0; p < parts.length; p++) {
        var found = null;
        for (var i = 0; i < container.layerSets.length; i++) if (container.layerSets[i].name == parts[p]) found = container.layerSets[i];
        if (!found) throw new Error('Layer group not found: ' + name);
        container = found;
    }
    return container;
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
    desc.putInteger(charIDToTypeID('Tlrn'), spec.tolerance || 0);
    desc.putBoolean(charIDToTypeID('AntA'), true);
    desc.putBoolean(charIDToTypeID('Cntg'), true);
    executeAction(charIDToTypeID('setd'), desc, DialogModes.NO);
}
function selectionBounds() {
    var b = doc.selection.bounds;
    return [Math.round(b[0].value), Math.round(b[1].value), Math.round(b[2].value), Math.round(b[3].value)];
}
function closeBounds(actual, expected, tolerance) {
    for (var i = 0; i < 4; i++) if (Math.abs(actual[i] - expected[i]) > tolerance) return false;
    return true;
}
function addMaskFromSelection(layer) {
    doc.activeLayer = layer;
    var desc = new ActionDescriptor();
    desc.putClass(charIDToTypeID('Nw  '), charIDToTypeID('Chnl'));
    var ref = new ActionReference();
    ref.putEnumerated(charIDToTypeID('Chnl'), charIDToTypeID('Chnl'), charIDToTypeID('Msk '));
    desc.putReference(charIDToTypeID('At  '), ref);
    desc.putEnumerated(charIDToTypeID('Usng'), charIDToTypeID('UsrM'), charIDToTypeID('RvlS'));
    executeAction(charIDToTypeID('Mk  '), desc, DialogModes.NO);
}
function loadTransparency(layer) {
    var desc = new ActionDescriptor();
    var target = new ActionReference();
    target.putProperty(charIDToTypeID('Chnl'), charIDToTypeID('fsel'));
    desc.putReference(charIDToTypeID('null'), target);
    var source = new ActionReference();
    source.putEnumerated(charIDToTypeID('Chnl'), charIDToTypeID('Chnl'), charIDToTypeID('Trsp'));
    source.putIdentifier(charIDToTypeID('Lyr '), layer.id);
    desc.putReference(charIDToTypeID('T   '), source);
    executeAction(charIDToTypeID('setd'), desc, DialogModes.NO);
}
function applyColorOverlay(layer, hex) {
    var c = color(hex).rgb;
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
    rgb.putDouble(charIDToTypeID('Rd  '), c.red);
    rgb.putDouble(charIDToTypeID('Grn '), c.green);
    rgb.putDouble(charIDToTypeID('Bl  '), c.blue);
    overlay.putObject(charIDToTypeID('Clr '), charIDToTypeID('RGBC'), rgb);
    effects.putObject(charIDToTypeID('SoFi'), charIDToTypeID('SoFi'), overlay);
    desc.putObject(charIDToTypeID('T   '), charIDToTypeID('Lefx'), effects);
    executeAction(charIDToTypeID('setd'), desc, DialogModes.NO);
}

try {
var helperGroup = groupByName('选区辅助');
for (var g = 0; g < doc.layerSets.length; g++) doc.layerSets[g].visible = doc.layerSets[g] == helperGroup;
for (var h = 0; h < helperGroup.layers.length; h++) helperGroup.layers[h].visible = false;
var helper = findLayer(helperGroup, spec.helper);
if (!helper) throw new Error('Missing helper layer: ' + spec.helper);
helper.visible = true;
app.currentTool = 'magicWandTool';
var existingFill = findLayer(doc, spec.layerName);
if (existingFill && existingFill.typename == 'ArtLayer') existingFill.remove();
var fill = doc.artLayers.add();
fill.name = spec.layerName;
var reportLines = ['class=' + spec.className, 'requested=' + spec.regions.length];
var acceptedCount = 0;
app.purge(PurgeTarget.HISTORYCACHES);
for (var p = 0; p < spec.regions.length; p++) {
    var region = spec.regions[p];
    try {
        var offsets = [[0,0], [0,-4], [0,4], [-4,0], [4,0], [0,-8], [0,8], [-8,0], [8,0]];
        var actual = null;
        var valid = false;
        var chosenOffset = offsets[0];
        for (var attempt = 0; attempt < offsets.length; attempt++) {
            try { doc.selection.deselect(); } catch (ignoreAttempt) {}
            doc.activeLayer = helper;
            var candidate = [region.seed_600dpi[0] + offsets[attempt][0], region.seed_600dpi[1] + offsets[attempt][1]];
            magicWand(candidate);
            actual = selectionBounds();
            if (closeBounds(actual, region.bounds_600dpi, spec.bounds_tolerance)) {
                valid = true;
                chosenOffset = offsets[attempt];
                break;
            }
        }
        reportLines.push(region.id + '=' + (valid ? 'accepted' : 'rejected') + ';actual=' + (actual ? actual.join(',') : 'none') + ';expected=' + region.bounds_600dpi.join(',') + ';offset=' + chosenOffset.join(','));
        if (valid) {
            doc.activeLayer = fill;
            if (spec.fillUnderlayExpandPx > 0) doc.selection.expand(spec.fillUnderlayExpandPx);
            doc.selection.fill(color('#FFFFFF'));
            acceptedCount++;
            if (acceptedCount % 10 == 0) app.purge(PurgeTarget.HISTORYCACHES);
        }
    } catch (error) {
        reportLines.push(region.id + '=error;' + error.message);
    }
    try { doc.selection.deselect(); } catch (ignore) {}
}
app.purge(PurgeTarget.HISTORYCACHES);
if (acceptedCount > 0 || spec.keepEmptyLayer) {
    applyColorOverlay(fill, spec.color);
    fill.move(groupByName(spec.group), ElementPlacement.INSIDE);
    if (spec.textureLayer) {
        loadTransparency(fill);
        var texture = findLayer(doc, spec.textureLayer);
        if (texture) {
            texture.visible = true;
            texture.opacity = spec.textureOpacity || 45;
            addMaskFromSelection(texture);
        }
    }
} else {
    fill.remove();
}
doc.selection.deselect();
helper.visible = false;
helperGroup.visible = false;
doc.save();
var report = new File(spec.reportPath);
report.encoding = 'UTF-8';
if (report.open('w')) {
    reportLines.push('accepted=' + acceptedCount);
    reportLines.push('completed=true');
    report.write(reportLines.join('\n'));
    report.close();
}
} catch (fatalError) {
    writeFatalReport(fatalError.message);
    throw fatalError;
}
