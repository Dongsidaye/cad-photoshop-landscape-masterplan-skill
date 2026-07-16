app.preferences.rulerUnits = Units.PIXELS;
app.displayDialogs = DialogModes.NO;

function readJson(path) {
    var file = new File(path);
    file.encoding = 'UTF-8';
    if (!file.open('r')) throw new Error('Cannot open job: ' + path);
    var data = eval('(' + file.read() + ')');
    file.close();
    return data;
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

function pixelBounds(layer) {
    var bounds = layer.bounds;
    return [Math.round(bounds[0].value), Math.round(bounds[1].value), Math.round(bounds[2].value), Math.round(bounds[3].value)];
}

function sameBounds(a, b) {
    for (var i = 0; i < a.length; i++) if (a[i] != b[i]) return false;
    return true;
}

function openPdf(path, dpi, antiAlias) {
    var options = new PDFOpenOptions();
    options.antiAlias = antiAlias;
    options.bitsPerChannel = BitsPerChannelType.EIGHT;
    options.cropPage = CropToType.MEDIABOX;
    options.mode = OpenDocumentMode.RGB;
    options.resolution = dpi;
    options.suppressWarnings = true;
    return app.open(new File(path), options);
}

var job = readJson(__JOB_PATH__);
var spec = __WORKSPACE_IMPORT_SPEC__;
var progressFile = new File(spec.marker + '.progress.txt');
progressFile.encoding = 'UTF-8';
function progress(message) {
    progressFile.open('a');
    progressFile.writeln(message);
    progressFile.close();
}
progress('start');
try {
if (!spec.path) throw new Error('Missing workspace import path for ' + spec.role);
var target = app.activeDocument;
var existing = findLayer(target, spec.name);
if (existing && existing.typename == 'ArtLayer') existing.remove();
var source = openPdf(spec.path, job.dpi, spec.antiAlias);
progress('opened=' + Math.round(source.width.value) + ',' + Math.round(source.height.value));
if (Math.round(source.width.value) != Math.round(target.width.value) || Math.round(source.height.value) != Math.round(target.height.value)) {
    source.close(SaveOptions.DONOTSAVECHANGES);
    throw new Error('Workspace import canvas differs: ' + spec.role);
}
app.activeDocument = source;
var layer = source.activeLayer.duplicate(target, ElementPlacement.PLACEATBEGINNING);
progress('duplicated');
source.close(SaveOptions.DONOTSAVECHANGES);
app.activeDocument = target;
layer.name = spec.name;
layer.blendMode = spec.role == 'magic_wand_helper' ? BlendMode.NORMAL : BlendMode.MULTIPLY;
layer.visible = spec.visible;
var group = findLayer(target, spec.group);
if (!group) throw new Error('Workspace group not found: ' + spec.group);
layer.move(group, ElementPlacement.INSIDE);
progress('moved');
if (spec.role == 'magic_wand_helper') {
    group.visible = false;
} else {
    var base = findLayer(target, 'CAD-基础线稿（8图层+0000-tukuang）');
    if (!base) throw new Error('Base CAD linework is missing while importing ' + spec.role);
}

var report = new File(job.registration_report);
report.encoding = 'UTF-8';
report.open('a');
report.writeln(spec.name + '=' + (spec.role == 'magic_wand_helper' ? 'full-canvas-binary-helper' : 'canvas-match=true;content_bounds=' + pixelBounds(layer).join(',')));
report.close();

if (spec.saveWorkspace) {
    var saveOptions = new PhotoshopSaveOptions();
    saveOptions.embedColorProfile = true;
    saveOptions.maximizeCompatibility = true;
    // Bind the active document to the workspace file. Saving as a copy leaves
    // a newly-created Photoshop document without a path, so later doc.save()
    // calls fail even though a PSD exists on disk.
    target.saveAs(new File(job.workspace_psd), saveOptions, false);
    progress('saved');
}

var marker = new File(spec.marker);
marker.encoding = 'UTF-8';
marker.open('w');
marker.writeln('ok=true');
marker.close();
app.currentTool = 'magicWandTool';
progress('done');
} catch (error) {
    progress('error=' + error.message);
    throw error;
}
