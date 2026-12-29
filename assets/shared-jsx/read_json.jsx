function readJson(path) {
    var file = new File(path);
    file.encoding = 'UTF-8';
    if (!file.open('r')) throw new Error('Cannot open job: ' + path);
    var data = eval('(' + file.read() + ')');
    file.close();
    return data;
}