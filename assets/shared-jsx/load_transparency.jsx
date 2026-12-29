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