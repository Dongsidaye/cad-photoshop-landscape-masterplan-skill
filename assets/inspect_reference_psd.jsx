app.displayDialogs = DialogModes.NO;
var outputPath = __OUTPUT_PATH__;
var doc = app.activeDocument;

function stringify(value) {
    if (value === null) return 'null';
    if (typeof value == 'string') return '"' + value.replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\r/g, '\\r').replace(/\n/g, '\\n') + '"';
    if (typeof value == 'number' || typeof value == 'boolean') return String(value);
    if (value instanceof Array) {
        var arrayItems = [];
        for (var i = 0; i < value.length; i++) arrayItems.push(stringify(value[i]));
        return '[' + arrayItems.join(',') + ']';
    }
    var objectItems = [];
    for (var key in value) if (value.hasOwnProperty(key)) objectItems.push(stringify(key) + ':' + stringify(value[key]));
    return '{' + objectItems.join(',') + '}';
}

function effectKeys(layer) {
    var keys = [];
    try {
        var ref = new ActionReference();
        ref.putIdentifier(charIDToTypeID('Lyr '), layer.id);
        var desc = executeActionGet(ref);
        var fxKey = stringIDToTypeID('layerEffects');
        if (!desc.hasKey(fxKey)) return keys;
        var effects = desc.getObjectValue(fxKey);
        for (var i = 0; i < effects.count; i++) {
            var key = effects.getKey(i);
            var name = typeIDToStringID(key);
            if (!name) {
                try { name = typeIDToCharID(key); } catch (ignore) { name = String(key); }
            }
            keys.push(name);
        }
    } catch (error) {}
    return keys;
}

function walk(container, path, output) {
    for (var i = 0; i < container.layers.length; i++) {
        var layer = container.layers[i];
        var itemPath = path ? path + '/' + layer.name : layer.name;
        output.push({
            path: itemPath,
            name: layer.name,
            type: layer.typename,
            visible: layer.visible,
            opacity: layer.opacity,
            blendMode: String(layer.blendMode),
            effects: effectKeys(layer)
        });
        if (layer.typename == 'LayerSet') walk(layer, itemPath, output);
    }
}

var layers = [];
walk(doc, '', layers);
var result = {
    document: doc.name,
    fullName: doc.saved ? doc.fullName.fsName : '',
    width: Math.round(doc.width.value),
    height: Math.round(doc.height.value),
    resolution: doc.resolution,
    layers: layers
};
var file = new File(outputPath);
file.encoding = 'UTF-8';
if (!file.open('w')) throw new Error('Cannot write reference report: ' + outputPath);
file.write(stringify(result));
file.close();
