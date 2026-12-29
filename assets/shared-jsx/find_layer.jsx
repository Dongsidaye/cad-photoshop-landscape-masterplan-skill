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