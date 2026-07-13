app.displayDialogs = DialogModes.NO;
var jobFile = new File(__JOB_PATH__);
jobFile.encoding = 'UTF-8';
if (!jobFile.open('r')) throw new Error('Cannot open job');
var job = eval('(' + jobFile.read() + ')');
jobFile.close();

function findDoc() {
    for (var i = 0; i < app.documents.length; i++) {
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
var doc = findDoc();
app.activeDocument = doc;
var visibleGroups = ['建筑', '硬质', '绿化', '塑胶', '水体', 'CAD线稿'];
for (var i = 0; i < visibleGroups.length; i++) {
    var group = findLayer(doc, visibleGroups[i]);
    if (group) group.visible = true;
}
var helper = findLayer(doc, '选区辅助');
if (helper) helper.visible = false;
var library = findLayer(doc, '参考材质库-模型0707');
if (library) library.visible = false;
var lineGroup = findLayer(doc, 'CAD线稿');
if (lineGroup) lineGroup.opacity = 100;
var done = new File(new File(job.final_psd).parent.fsName + '/photoshop-runway-visibility.done');
done.encoding = 'UTF-8';
if (!done.open('w')) throw new Error('Cannot write visibility marker');
done.write('ok=true');
done.close();
