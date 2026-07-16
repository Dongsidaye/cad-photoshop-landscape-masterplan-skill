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

function openPdf(path, dpi, antiAlias) {
    var options = new PDFOpenOptions();
    options.antiAlias = antiAlias !== false;
    options.bitsPerChannel = BitsPerChannelType.EIGHT;
    options.cropPage = CropToType.MEDIABOX;
    options.mode = OpenDocumentMode.RGB;
    options.resolution = dpi;
    options.suppressWarnings = true;
    return app.open(new File(path), options);
}

var registrationBounds = null;
var registrationRecords = [];

function pixelBounds(layer) {
    var bounds = layer.bounds;
    return [
        Math.round(bounds[0].value),
        Math.round(bounds[1].value),
        Math.round(bounds[2].value),
        Math.round(bounds[3].value)
    ];
}

function sameBounds(a, b) {
    if (!a || !b || a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) if (a[i] != b[i]) return false;
    return true;
}

function copyPdfLayer(target, path, name, group, dpi) {
    var source = openPdf(path, dpi);
    if (source.width.value != target.width.value || source.height.value != target.height.value) {
        source.close(SaveOptions.DONOTSAVECHANGES);
        throw new Error('PDF canvas differs from target: ' + name);
    }
    var layer = source.activeLayer.duplicate(target, ElementPlacement.PLACEATBEGINNING);
    source.close(SaveOptions.DONOTSAVECHANGES);
    app.activeDocument = target;
    layer.name = name;
    layer.blendMode = BlendMode.MULTIPLY;
    if (group) layer.move(group, ElementPlacement.INSIDE);
    var bounds = pixelBounds(layer);
    if (registrationBounds === null) registrationBounds = bounds;
    if (!sameBounds(bounds, registrationBounds)) {
        layer.remove();
        throw new Error(job.registration_layer + ' registration bounds differ: ' + name + ' = ' + bounds.join(',') + '; expected ' + registrationBounds.join(','));
    }
    registrationRecords.push(name + '=' + bounds.join(','));
    return layer;
}

function copyHelperLayer(target, path, name, group, dpi) {
    var source = openPdf(path, dpi, false);
    if (source.width.value != target.width.value || source.height.value != target.height.value) {
        source.close(SaveOptions.DONOTSAVECHANGES);
        throw new Error('Magic-wand helper canvas differs from target: ' + name);
    }
    var layer = source.activeLayer.duplicate(target, ElementPlacement.PLACEATBEGINNING);
    source.close(SaveOptions.DONOTSAVECHANGES);
    app.activeDocument = target;
    layer.name = name;
    layer.blendMode = BlendMode.NORMAL;
    if (group) layer.move(group, ElementPlacement.INSIDE);
    registrationRecords.push(name + '=full-canvas-binary-helper');
    return layer;
}

var job = readJson(__JOB_PATH__);
var progressFile = new File(job.workspace_psd + '.progress.txt');
progressFile.encoding = 'UTF-8';
function progress(message) {
    progressFile.open('a');
    progressFile.writeln(message);
    progressFile.close();
}
progress('start');
var base = openPdf(job.pdfs.base_lineart, job.dpi);
var width = base.width.value;
var height = base.height.value;
var doc = app.documents.add(width, height, job.dpi, job.document_name, NewDocumentMode.RGB, DocumentFill.WHITE);
var groups = {};
for (var i = job.groups.length - 1; i >= 0; i--) {
    var set = doc.layerSets.add();
    set.name = job.groups[i];
    groups[job.groups[i]] = set;
}
function addSubgroup(parent, name) {
    var set = parent.layerSets.add();
    set.name = name;
    return set;
}
var hardGroups = {
    light: addSubgroup(groups['硬质'], '浅灰铺装'),
    medium: addSubgroup(groups['硬质'], '中灰铺装'),
    dark: addSubgroup(groups['硬质'], '深灰铺装')
};

app.activeDocument = base;
var baseLayer = base.activeLayer.duplicate(doc, ElementPlacement.PLACEATBEGINNING);
base.close(SaveOptions.DONOTSAVECHANGES);
app.activeDocument = doc;
baseLayer.name = 'CAD-基础线稿（8图层+0000-tukuang）';
baseLayer.blendMode = BlendMode.MULTIPLY;
baseLayer.move(groups['CAD线稿'], ElementPlacement.INSIDE);
registrationBounds = pixelBounds(baseLayer);
registrationRecords.push(baseLayer.name + '=' + registrationBounds.join(','));
groups['选区辅助'].visible = false;

var report = new File(job.registration_report);
report.encoding = 'UTF-8';
if (!report.open('w')) throw new Error('Cannot write registration report: ' + job.registration_report);
report.writeln('ok=true');
report.writeln('canvas=' + Math.round(doc.width.value) + ',' + Math.round(doc.height.value));
report.writeln('registration_layer=' + job.registration_layer);
report.writeln('registration_bounds=' + registrationBounds.join(','));
for (var r = 0; r < registrationRecords.length; r++) report.writeln(registrationRecords[r]);
report.close();

var done = new File(job.workspace_open_done);
done.encoding = 'UTF-8';
done.open('w');
done.writeln('ok=true');
done.close();
progress('opened');
app.currentTool = 'magicWandTool';
