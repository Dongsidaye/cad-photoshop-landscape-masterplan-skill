app.preferences.rulerUnits = Units.PIXELS;
app.displayDialogs = DialogModes.NO;
var jobFile = new File(__JOB_PATH__);
jobFile.encoding = 'UTF-8';
if (!jobFile.open('r')) throw new Error('Cannot open job');
var job = eval('(' + jobFile.read() + ')');
jobFile.close();

function findTarget() {
    for (var i = 0; i < app.documents.length; i++) {
        if (app.documents[i].name.indexOf(job.document_name) === 0) return app.documents[i];
    }
    throw new Error('Target landscape document is not open');
}

function findFill(groupName, layerName) {
    var group = null;
    for (var i = 0; i < doc.layerSets.length; i++) if (doc.layerSets[i].name == groupName) group = doc.layerSets[i];
    if (!group) throw new Error('Missing group: ' + groupName);
    for (var j = 0; j < group.layers.length; j++) if (group.layers[j].name == layerName) return group.layers[j];
    throw new Error('Missing fill layer: ' + groupName + '/' + layerName);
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

function white() {
    var value = new SolidColor();
    value.rgb.red = 255; value.rgb.green = 255; value.rgb.blue = 255;
    return value;
}

var doc = findTarget();
app.activeDocument = doc;
var fills = [
    ['建筑', '建筑填色'], ['硬质', '硬质填色'], ['绿化', '草坪填色'],
    ['绿化', '灌木填色'], ['塑胶', '跑道塑胶填色'], ['水体', '水体填色']
];
for (var f = 0; f < fills.length; f++) {
    var layer = findFill(fills[f][0], fills[f][1]);
    loadTransparency(layer);
    doc.selection.expand(1);
    doc.activeLayer = layer;
    doc.selection.fill(white());
    doc.selection.deselect();
}

var outputDir = new File(job.final_psd).parent;
var outputPsd = new File(outputDir.fsName + '/landscape_color_plan_magic_wand_final_thinline_runway.psd');
var outputPreview = new File(outputDir.fsName + '/landscape_color_plan_magic_wand_preview_thinline_runway.jpg');
var doneFile = new File(outputDir.fsName + '/photoshop-thinline-runway-no-halo.done');
var options = new PhotoshopSaveOptions();
options.embedColorProfile = true;
options.maximizeCompatibility = true;
doc.saveAs(outputPsd, options, true);
var preview = doc.duplicate('Landscape_Color_Plan_No_Halo_Preview', true);
if (preview.width.value > 2400) preview.resizeImage(UnitValue(2400, 'px'), null, null, ResampleMethod.BICUBICSHARPER);
var jpeg = new JPEGSaveOptions();
jpeg.quality = 9;
preview.saveAs(outputPreview, jpeg, true);
preview.close(SaveOptions.DONOTSAVECHANGES);
doneFile.encoding = 'UTF-8';
if (!doneFile.open('w')) throw new Error('Cannot write completion marker');
doneFile.write('ok=true\nfillUnderlayExpandPx=1\ncadLineOpacity=100');
doneFile.close();
