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
        throw new Error('0000-tukuang registration bounds differ: ' + name + ' = ' + bounds.join(',') + '; expected ' + registrationBounds.join(','));
    }
    registrationRecords.push(name + '=' + bounds.join(','));
    return layer;
}

var job = readJson(__JOB_PATH__);
var base = openPdf(job.pdfs.base_lineart, job.dpi);
var width = base.width.value;
var height = base.height.value;
base.close(SaveOptions.DONOTSAVECHANGES);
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

copyPdfLayer(doc, job.pdfs.base_lineart, 'CAD-基础线稿（8图层+0000-tukuang）', groups['CAD线稿'], job.dpi);
if (job.pdfs.building_first_floor) copyPdfLayer(doc, job.pdfs.building_first_floor, 'CAD-建筑首层', groups['CAD线稿'], job.dpi).opacity = 100;
if (job.pdfs.texture_hard) copyPdfLayer(doc, job.pdfs.texture_hard, 'CAD-铺装排版纹理', groups['硬质'], job.dpi).visible = false;
if (job.pdfs.texture_hard_light) copyPdfLayer(doc, job.pdfs.texture_hard_light, 'CAD-铺装浅灰纹理', hardGroups.light, job.dpi).visible = false;
if (job.pdfs.texture_hard_medium) copyPdfLayer(doc, job.pdfs.texture_hard_medium, 'CAD-铺装中灰纹理', hardGroups.medium, job.dpi).visible = false;
if (job.pdfs.texture_hard_dark) copyPdfLayer(doc, job.pdfs.texture_hard_dark, 'CAD-铺装深灰纹理', hardGroups.dark, job.dpi).visible = false;
if (job.pdfs.texture_runway) copyPdfLayer(doc, job.pdfs.texture_runway, 'CAD-跑道图案纹理', groups['塑胶'], job.dpi).visible = false;
if (job.pdfs.texture_green) copyPdfLayer(doc, job.pdfs.texture_green, 'CAD-等高线草灌纹理', groups['绿化'], job.dpi).visible = false;
if (job.pdfs.texture_lawn) copyPdfLayer(doc, job.pdfs.texture_lawn, 'CAD-草坪纹理', groups['绿化'], job.dpi).visible = false;
if (job.pdfs.texture_shrub) copyPdfLayer(doc, job.pdfs.texture_shrub, 'CAD-灌木纹理', groups['绿化'], job.dpi).visible = false;
if (job.pdfs.texture_water) copyPdfLayer(doc, job.pdfs.texture_water, 'CAD-水景铺装纹理', groups['水体'], job.dpi).visible = false;
var unifiedHelper = copyPdfLayer(doc, job.pdfs.select_all, '魔棒辅助-统一闭合边界', groups['选区辅助'], job.dpi);
unifiedHelper.applyMinimum(4);
unifiedHelper.visible = false;
copyPdfLayer(doc, job.pdfs.select_building, '魔棒辅助-建筑边界', groups['选区辅助'], job.dpi).visible = false;
copyPdfLayer(doc, job.pdfs.select_hard, '魔棒辅助-硬质边界', groups['选区辅助'], job.dpi).visible = false;
copyPdfLayer(doc, job.pdfs.select_green, '魔棒辅助-绿化边界', groups['选区辅助'], job.dpi).visible = false;
if (job.pdfs.select_water) copyPdfLayer(doc, job.pdfs.select_water, '魔棒辅助-水体边界', groups['选区辅助'], job.dpi).visible = false;
groups['选区辅助'].visible = false;

var report = new File(job.registration_report);
report.encoding = 'UTF-8';
if (!report.open('w')) throw new Error('Cannot write registration report: ' + job.registration_report);
report.writeln('ok=true');
report.writeln('canvas=' + Math.round(doc.width.value) + ',' + Math.round(doc.height.value));
report.writeln('registration_layer=0000-tukuang');
report.writeln('registration_bounds=' + registrationBounds.join(','));
for (var r = 0; r < registrationRecords.length; r++) report.writeln(registrationRecords[r]);
report.close();

var saveOptions = new PhotoshopSaveOptions();
saveOptions.embedColorProfile = true;
saveOptions.maximizeCompatibility = true;
doc.saveAs(new File(job.workspace_psd), saveOptions, true);
app.currentTool = 'magicWandTool';
