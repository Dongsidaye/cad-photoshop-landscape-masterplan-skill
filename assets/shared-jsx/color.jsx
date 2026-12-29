function color(hex) {
    var value = new SolidColor();
    value.rgb.red = parseInt(hex.substr(1, 2), 16);
    value.rgb.green = parseInt(hex.substr(3, 2), 16);
    value.rgb.blue = parseInt(hex.substr(5, 2), 16);
    return value;
}