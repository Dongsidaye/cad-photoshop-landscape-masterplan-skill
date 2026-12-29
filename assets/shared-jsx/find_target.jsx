function findTarget() {
    for (var i = 0; i < app.documents.length; i++) {
        if (app.documents[i].name.indexOf(job.document_name) === 0) return app.documents[i];
    }
    throw new Error('Target landscape document is not open');
}