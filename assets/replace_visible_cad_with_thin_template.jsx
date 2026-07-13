app.preferences.rulerUnits = Units.PIXELS;
app.displayDialogs = DialogModes.NO;
var spec = __THIN_SPEC__;

function openPdf(path, dpi) {
    var options = new PDFOpenOptions();
    options.antiAlias = true;
    options.bitsPerChannel = BitsPerChannelType.EIGHT;
    options.cropPage = CropToType.MEDIABOX;
    options.mode = OpenDocumentMode.RGB;
    options.resolution = dpi;
    options.suppressWarnings = true;
    return app.open(new File(path), options);
}

function findLayer(container, name) {
    for (var i = 0; i < container.layers.length; i++) {
        var layer = container.layers[i];
        if (layer.name == name) return layer;
        if (layer.typename == 'LayerSet') {
            var nested = findLayer(layer, name);
            if (nested) return nested;
        }
    }
    return null;
}

function findTarget() {
    for (var i = 0; i < app.documents.length; i++) {
        if (app.documents[i].name.indexOf(spec.documentName) === 0) return app.documents[i];
    }
    throw new Error('Target landscape document is not open');
}

function loadMask(layer, doc) {
    try {
        var desc = new ActionDescriptor();
        var target = new ActionReference();
        target.putProperty(charIDToTypeID('Chnl'), charIDToTypeID('fsel'));
        desc.putReference(charIDToTypeID('null'), target);
        var source = new ActionReference();
        source.putEnumerated(charIDToTypeID('Chnl'), charIDToTypeID('Chnl'), charIDToTypeID('Msk '));
        source.putIdentifier(charIDToTypeID('Lyr '), layer.id);
        desc.putReference(charIDToTypeID('T   '), source);
        executeAction(charIDToTypeID('setd'), desc, DialogModes.NO);
        var bounds = doc.selection.bounds;
        return true;
    } catch (error) {
        try { doc.selection.deselect(); } catch (ignore) {}
        return false;
    }
}

function addMaskFromSelection(layer, doc) {
    doc.activeLayer = layer;
    var desc = new ActionDescriptor();
    desc.putClass(charIDToTypeID('Nw  '), charIDToTypeID('Chnl'));
    var ref = new ActionReference();
    ref.putEnumerated(charIDToTypeID('Chnl'), charIDToTypeID('Chnl'), charIDToTypeID('Msk '));
    desc.putReference(charIDToTypeID('At  '), ref);
    desc.putEnumerated(charIDToTypeID('Usng'), charIDToTypeID('UsrM'), charIDToTypeID('RvlS'));
    executeAction(charIDToTypeID('Mk  '), desc, DialogModes.NO);
}

function replaceLayer(doc, item) {
    var oldLayer = findLayer(doc, item.name);
    if (!oldLayer) throw new Error('Visible CAD layer not found: ' + item.name);
    app.activeDocument = doc;
    var hadMask = item.preserveMask && loadMask(oldLayer, doc);
    var oldOpacity = oldLayer.opacity;
    var oldVisible = oldLayer.visible;
    var source = openPdf(item.pdf, spec.dpi);
    if (source.width.value != doc.width.value || source.height.value != doc.height.value) {
        source.close(SaveOptions.DONOTSAVECHANGES);
        throw new Error('Thin PDF canvas mismatch: ' + item.name);
    }
    var replacement = source.activeLayer.duplicate(doc, ElementPlacement.PLACEATBEGINNING);
    source.close(SaveOptions.DONOTSAVECHANGES);
    app.activeDocument = doc;
    replacement.name = item.name;
    replacement.blendMode = BlendMode.MULTIPLY;
    replacement.opacity = item.opacity === undefined ? oldOpacity : item.opacity;
    replacement.visible = oldVisible;
    replacement.move(oldLayer, ElementPlacement.PLACEBEFORE);
    if (hadMask) addMaskFromSelection(replacement, doc);
    oldLayer.remove();
    doc.selection.deselect();
}

var doc = findTarget();
for (var i = 0; i < spec.layers.length; i++) replaceLayer(doc, spec.layers[i]);
var legacyGreen = findLayer(doc, 'CAD-等高线草灌纹理');
if (legacyGreen) legacyGreen.visible = false;
var lineGroup = findLayer(doc, 'CAD线稿');
if (lineGroup) lineGroup.opacity = 82;

var psdOptions = new PhotoshopSaveOptions();
psdOptions.embedColorProfile = true;
psdOptions.maximizeCompatibility = true;
doc.saveAs(new File(spec.outputPsd), psdOptions, true);
var preview = doc.duplicate('Landscape_Color_Plan_ThinLine_Preview', true);
if (preview.width.value > 2400) preview.resizeImage(UnitValue(2400, 'px'), null, null, ResampleMethod.BICUBICSHARPER);
var jpeg = new JPEGSaveOptions();
jpeg.quality = 9;
preview.saveAs(new File(spec.outputPreview), jpeg, true);
preview.close(SaveOptions.DONOTSAVECHANGES);
var done = new File(spec.donePath);
done.encoding = 'UTF-8';
if (!done.open('w')) throw new Error('Cannot write thin-line marker');
done.write('ok=true\nlineweights=false');
done.close();
