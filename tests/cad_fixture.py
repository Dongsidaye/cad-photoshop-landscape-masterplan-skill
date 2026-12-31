"""Small real, deterministic A1 PDFs used by simulated Core Console jobs."""
import io
from functools import lru_cache

import pikepdf


@lru_cache(maxsize=32)
def native_pdf(layers=('F','P'), label=b'', size=(2384,1684), pages=1, blank=False, user_unit=1):
    stream=io.BytesIO()
    with pikepdf.Pdf.new() as pdf:
        names=['/oc'+str(i) for i in range(len(layers))]
        groups=[pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.OCG,Name=key)) for key in layers]
        if groups:
            pdf.Root.OCProperties=pikepdf.Dictionary(OCGs=groups,D=pikepdf.Dictionary(ON=groups))
        pdf.docinfo['/Title']=label.hex()
        for _ in range(pages):
            p=pdf.add_blank_page(page_size=size)
            p.UserUnit=user_unit
            p.Resources=pikepdf.Dictionary(Properties=pikepdf.Dictionary(dict(zip(names,groups))))
            if blank:
                del p.Contents
            else:
                p.Contents=pdf.make_stream(''.join(f'/OC {name} BDC 20 20 10 10 re f EMC\n'
                                                  for name in names).encode('ascii'))
        pdf.save(stream,static_id=True)
    return stream.getvalue()


def file_answer(value):
    if any(c.isspace() for c in value):
        assert value.startswith('"') and value.endswith('"') and value.count('"')==2
        return value[1:-1]
    return value
