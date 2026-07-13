app.displayDialogs = DialogModes.NO;

var outputDir = new Folder(__OUTPUT_DIR__);
if (!outputDir.exists) outputDir.create();
var source = app.activeDocument;

function findTopLevel(name) {
    for (var i = 0; i < source.layers.length; i++) {
        if (source.layers[i].name == name) return source.layers[i];
    }
    return null;
}

function setVisible(doc, name, visible) {
    for (var i = 0; i < doc.layers.length; i++) {
        if (doc.layers[i].name == name) doc.layers[i].visible = visible;
    }
}

function exportIsolation(name, groups) {
    var copy = source.duplicate('halo-' + name, false);
    var allGroups = ['建筑', '硬质', '绿化', '塑胶', '水体', 'CAD线稿', '选区辅助', '参考材质库-模型0707'];
    for (var i = 0; i < allGroups.length; i++) setVisible(copy, allGroups[i], false);
    for (var j = 0; j < groups.length; j++) setVisible(copy, groups[j], true);
    // Diagnostic exports only: reduce the duplicated canvas before flattening.
    copy.resizeImage(UnitValue(4967, 'px'), undefined, 150, ResampleMethod.BICUBIC);
    copy.flatten();
    var file = new File(outputDir.fsName + '/' + name + '.png');
    var options = new PNGSaveOptions();
    copy.saveAs(file, options, true, Extension.LOWERCASE);
    copy.close(SaveOptions.DONOTSAVECHANGES);
}

exportIsolation('cad-only', ['CAD线稿']);
exportIsolation('hard-only', ['硬质']);
exportIsolation('plastic-only', ['塑胶']);
exportIsolation('green-only', ['绿化']);
exportIsolation('water-only', ['水体']);
exportIsolation('hard-with-cad', ['硬质', 'CAD线稿']);
exportIsolation('plastic-with-cad', ['塑胶', 'CAD线稿']);

var done = new File(outputDir.fsName + '/halo-diagnosis.done');
done.encoding = 'UTF-8';
done.open('w');
done.write('ok');
done.close();
