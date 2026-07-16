app.displayDialogs = DialogModes.NO;
var jobFile = new File(__JOB_PATH__);
jobFile.encoding = 'UTF-8';
if (!jobFile.open('r')) throw new Error('Cannot open job file');
var job = eval('(' + jobFile.read() + ')');
jobFile.close();

function findDocumentByPath(path) {
    var normalized = String(path).toLowerCase().replace(/\\/g, '/');
    for (var i = 0; i < app.documents.length; i++) {
        var doc = app.documents[i];
        try {
            if (doc.fullName.fsName.toLowerCase().replace(/\\/g, '/') == normalized) return doc;
        } catch (ignore) {}
    }
    return null;
}

function findTargetDocument() {
    var workspacePath = String(job.workspace_psd).toLowerCase().replace(/\\/g, '/');
    var finalPath = String(job.final_psd).toLowerCase().replace(/\\/g, '/');
    for (var i = 0; i < app.documents.length; i++) {
        try {
            var documentPath = app.documents[i].fullName.fsName.toLowerCase().replace(/\\/g, '/');
            if (documentPath == workspacePath || documentPath == finalPath) return app.documents[i];
        } catch (ignorePath) {}
        if (app.documents[i].name.indexOf(job.document_name) === 0) return app.documents[i];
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

function findPath(doc, path) {
    var parts = path.split('/');
    var container = doc;
    var found = null;
    for (var p = 0; p < parts.length; p++) {
        found = null;
        for (var i = 0; i < container.layers.length; i++) {
            if (container.layers[i].name == parts[p]) {
                found = container.layers[i];
                break;
            }
        }
        if (!found) return null;
        container = found;
    }
    return found;
}

function findLayerByPrefix(container, prefix) {
    for (var i = 0; i < container.layers.length; i++) {
        var layer = container.layers[i];
        if (layer.name.indexOf(prefix) === 0) return layer;
        if (layer.typename == 'LayerSet') {
            var nested = findLayerByPrefix(layer, prefix);
            if (nested) return nested;
        }
    }
    return null;
}

function findReferenceStyle(doc, targetName, sourcePath) {
    var source = findPath(doc, sourcePath);
    if (source) return source;
    // A previous skill output stores reusable effects in a hidden material
    // library instead of preserving the original source hierarchy.
    return findLayerByPrefix(doc, '样式-' + targetName + '-来自-');
}

function copyStyle(sourceDoc, sourceLayer, targetDoc, targetLayer) {
    app.activeDocument = sourceDoc;
    sourceDoc.activeLayer = sourceLayer;
    executeAction(charIDToTypeID('CpFX'), undefined, DialogModes.NO);
    app.activeDocument = targetDoc;
    targetDoc.activeLayer = targetLayer;
    executeAction(charIDToTypeID('PaFX'), undefined, DialogModes.NO);
}

function writeReport(lines) {
    var report = new File(job.style_report);
    report.encoding = 'UTF-8';
    if (!report.open('w')) throw new Error('Cannot write style report');
    report.write(lines.join('\n'));
    report.close();
}

function writeFatalMarker(message) {
    var marker = new File(job.style_done);
    marker.encoding = 'UTF-8';
    if (marker.open('w')) {
        marker.write('fatal=' + message);
        marker.close();
    }
}

function appendFatalReport(message) {
    var report = new File(job.style_report);
    report.encoding = 'UTF-8';
    if (report.open(report.exists ? 'a' : 'w')) {
        report.write((report.length > 0 ? '\n' : '') + 'fatal=' + message);
        report.close();
    }
}

try {
var reference = findDocumentByPath(job.reference_psd);
var openedReference = false;
if (!reference) {
    reference = app.open(new File(job.reference_psd));
    openedReference = true;
}
var target = findTargetDocument();
app.activeDocument = target;
var oldLibrary = findLayer(target, '参考材质库-模型0707');
if (oldLibrary && oldLibrary.typename == 'LayerSet') oldLibrary.remove();
var library = target.layerSets.add();
library.name = '参考材质库-模型0707';
library.visible = false;
var reportLines = ['reference=' + reference.fullName.fsName];
var failures = 0;
writeReport(reportLines);

for (var targetName in job.reference_styles) {
    if (!job.reference_styles.hasOwnProperty(targetName)) continue;
    var sourcePath = job.reference_styles[targetName];
    var sourceLayer = findReferenceStyle(reference, targetName, sourcePath);
    var targetLayer = findLayer(target, targetName);
    if (!sourceLayer || !targetLayer) {
        reportLines.push(targetName + '=missing;source=' + sourcePath);
        failures++;
        continue;
    }
    try {
        copyStyle(reference, sourceLayer, target, targetLayer);
        app.activeDocument = target;
        var template = target.artLayers.add();
        template.name = '样式-' + targetName + '-来自-' + sourcePath.replace(/\//g, '_');
        copyStyle(reference, sourceLayer, target, template);
        template.move(library, ElementPlacement.INSIDE);
        reportLines.push(targetName + '=applied;source=' + sourcePath);
    } catch (styleError) {
        reportLines.push(targetName + '=error;source=' + sourcePath + ';message=' + styleError.message);
        failures++;
    }
    writeReport(reportLines);
}

app.activeDocument = target;
library.visible = false;
writeReport(reportLines);
if (failures > 0) throw new Error('Reference style transfer failed for ' + failures + ' mappings');
var done = new File(job.style_done);
done.encoding = 'UTF-8';
if (!done.open('w')) throw new Error('Cannot write style completion marker');
done.write('ok=true\ncount=' + (reportLines.length - 1));
done.close();
if (openedReference) reference.close(SaveOptions.DONOTSAVECHANGES);
} catch (fatalError) {
    try { appendFatalReport(fatalError.message); } catch (ignoreReportError) {}
    writeFatalMarker(fatalError.message);
    throw fatalError;
}
