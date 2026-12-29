function openPdf(path, dpi) {
    var options = new PDFOpenOptions();
    options.antiAlias = true;
    options.bitsPerChannel = BitsPerChannelType.EIGHT;
    options.cropPage = CropToType.MEDIABOX;
    options.mode = OpenDocumentMode.RGB;
    options.resolution = dpi;
    options.suppressWarnings = true;
    return app.open(new File(path), options);
}