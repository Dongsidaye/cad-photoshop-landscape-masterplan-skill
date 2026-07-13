var bounds = app.activeDocument.selection.bounds;
[
    Math.round(bounds[0].value),
    Math.round(bounds[1].value),
    Math.round(bounds[2].value),
    Math.round(bounds[3].value)
].join(',');
