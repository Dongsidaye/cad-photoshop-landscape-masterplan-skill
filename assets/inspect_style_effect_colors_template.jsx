app.displayDialogs = DialogModes.NO;
var outputPath = __OUTPUT_PATH__;
var doc = app.activeDocument;

function stringify(value) {
    if (value === null) return 'null';
    if (typeof value == 'string') return '"' + value.replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"';
    if (typeof value == 'number' || typeof value == 'boolean') return String(value);
    if (value instanceof Array) {
        var values = [];
        for (var i = 0; i < value.length; i++) values.push(stringify(value[i]));
        return '[' + values.join(',') + ']';
    }
    var pairs = [];
    for (var key in value) if (value.hasOwnProperty(key)) pairs.push(stringify(key) + ':' + stringify(value[key]));
    return '{' + pairs.join(',') + '}';
}

function findLayer(container, groupName, layerName) {
    for (var i = 0; i < container.layers.length; i++) {
        var layer = container.layers[i];
        if (layer.typename == 'LayerSet' && layer.name == groupName) {
            for (var j = 0; j < layer.layers.length; j++) {
                if (layer.layers[j].name == layerName) return layer.layers[j];
            }
        }
    }
    return null;
}

function colorOf(desc) {
    if (!desc.hasKey(stringIDToTypeID('color'))) return null;
    var color = desc.getObjectValue(stringIDToTypeID('color'));
    return {
        red: color.getDouble(charIDToTypeID('Rd  ')),
        green: color.getDouble(charIDToTypeID('Grn ')),
        blue: color.getDouble(charIDToTypeID('Bl  '))
    };
}

function strokesFor(layer) {
    var result = [];
    var ref = new ActionReference();
    ref.putIdentifier(charIDToTypeID('Lyr '), layer.id);
    var layerDesc = executeActionGet(ref);
    var effectsKey = stringIDToTypeID('layerEffects');
    if (!layerDesc.hasKey(effectsKey)) return result;
    var effects = layerDesc.getObjectValue(effectsKey);
    var key = stringIDToTypeID('frameFXMulti');
    if (!effects.hasKey(key)) return result;
    var list = effects.getList(key);
    for (var i = 0; i < list.count; i++) {
        var stroke = list.getObjectValue(i);
        result.push({
            enabled: stroke.hasKey(charIDToTypeID('enab')) ? stroke.getBoolean(charIDToTypeID('enab')) : true,
            size: stroke.hasKey(stringIDToTypeID('size')) ? stroke.getUnitDoubleValue(stringIDToTypeID('size')) : null,
            opacity: stroke.hasKey(charIDToTypeID('Opct')) ? stroke.getUnitDoubleValue(charIDToTypeID('Opct')) : null,
            color: colorOf(stroke)
        });
    }
    return result;
}

var items = [
    ['硬质', '硬质填色'],
    ['绿化', '草坪填色'],
    ['绿化', '灌木填色'],
    ['塑胶', '跑道塑胶填色'],
    ['水体', '水体填色']
];
var result = [];
for (var i = 0; i < items.length; i++) {
    var layer = findLayer(doc, items[i][0], items[i][1]);
    result.push({group: items[i][0], layer: items[i][1], strokes: layer ? strokesFor(layer) : []});
}
var file = new File(outputPath);
file.encoding = 'UTF-8';
file.open('w');
file.write(stringify(result));
file.close();
