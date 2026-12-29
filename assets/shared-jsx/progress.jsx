function progress(message) {
    progressFile.open('a');
    progressFile.writeln(message);
    progressFile.close();
}