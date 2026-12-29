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