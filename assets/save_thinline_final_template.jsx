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

var outputDir = new File(job.final_psd).parent;
var outputPsd = new File(outputDir.fsName + '/landscape_color_plan_magic_wand_final_thinline.psd');
var outputPreview = new File(outputDir.fsName + '/landscape_color_plan_magic_wand_preview_thinline.jpg');
var doneFile = new File(outputDir.fsName + '/photoshop-thinline.done');
var errorFile = new File(outputDir.fsName + '/photoshop-thinline.error.txt');

try {
    var doc = findTarget();
    app.activeDocument = doc;
    var options = new PhotoshopSaveOptions();
    options.embedColorProfile = true;
    options.maximizeCompatibility = true;
    doc.saveAs(outputPsd, options, true);
    var preview = doc.duplicate('Landscape_Color_Plan_ThinLine_Preview', true);
    if (preview.width.value > 2400) preview.resizeImage(UnitValue(2400, 'px'), null, null, ResampleMethod.BICUBICSHARPER);
    var jpeg = new JPEGSaveOptions();
    jpeg.quality = 9;
    preview.saveAs(outputPreview, jpeg, true);
    preview.close(SaveOptions.DONOTSAVECHANGES);
    doneFile.encoding = 'UTF-8';
    if (!doneFile.open('w')) throw new Error('Cannot write completion marker');
    doneFile.write('ok=true\nlineweights=false');
    doneFile.close();
} catch (error) {
    errorFile.encoding = 'UTF-8';
    if (errorFile.open('w')) {
        errorFile.write(error.message + '\nline=' + error.line);
        errorFile.close();
    }
    throw error;
}
