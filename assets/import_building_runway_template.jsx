app.preferences.rulerUnits = Units.PIXELS;
app.displayDialogs = DialogModes.NO;
var spec = __OVERLAY_SPEC__;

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

function findDoc() {
    for (var i = 0; i < app.documents.length; i++) {
        if (app.documents[i].name.indexOf(spec.documentName) === 0) return app.documents[i];
    }
    throw new Error('Target landscape document is not open');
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

function group(doc, name) {
    var found = findLayer(doc, name);
    if (found) return found;
    var created = doc.layerSets.add();
    created.name = name;
    return created;
}

function importPdf(doc, path, name, groupName, visible, opacity) {
    var old = findLayer(doc, name);
    if (old) old.remove();
    var source = openPdf(path, spec.dpi);
    if (source.width.value != doc.width.value || source.height.value != doc.height.value) {
        source.close(SaveOptions.DONOTSAVECHANGES);
        throw new Error('PDF canvas mismatch: ' + name);
    }
    var layer = source.activeLayer.duplicate(doc, ElementPlacement.PLACEATBEGINNING);
    source.close(SaveOptions.DONOTSAVECHANGES);
    app.activeDocument = doc;
    layer.name = name;
    layer.blendMode = BlendMode.MULTIPLY;
    layer.opacity = opacity;
    layer.move(group(doc, groupName), ElementPlacement.PLACEATBEGINNING);
    layer.visible = visible;
    return layer;
}

var doc = findDoc();
app.activeDocument = doc;
if (spec.buildingPdf) importPdf(doc, spec.buildingPdf, 'CAD-建筑首层', 'CAD线稿', true, 100);
if (spec.runwayPdf) importPdf(doc, spec.runwayPdf, 'CAD-跑道图案纹理', '塑胶', false, 14);
var lineGroup = group(doc, 'CAD线稿');
lineGroup.opacity = 100;
var done = new File(spec.donePath);
done.encoding = 'UTF-8';
if (!done.open('w')) throw new Error('Cannot write overlay import marker');
done.write('ok=true');
done.close();
