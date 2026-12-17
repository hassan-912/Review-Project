"""Repeated OCR of the same bytes returns identical results without running the engine again."""
import offline_ocr


def test_same_page_is_read_once_and_results_are_identical(monkeypatch):
    offline_ocr.clear_cache()
    calls=[]
    def engine(pixels,**kwargs):
        calls.append(1)
        return [([[0,0],[10,0],[10,5],[0,5]],'PASSPORT A1234567',0.98)],None
    monkeypatch.setattr(offline_ocr,'_engine',lambda:engine)
    from io import BytesIO
    from PIL import Image
    buffer=BytesIO();Image.new('RGB',(40,20),'white').save(buffer,'PNG');raw=buffer.getvalue()
    first=offline_ocr.image_lines(raw);second=offline_ocr.image_lines(raw)
    assert first==second and len(calls)==1
    first[0]['text']='changed by a caller'
    assert offline_ocr.image_lines(raw)[0]['text']=='PASSPORT A1234567'


def test_a_different_engine_never_reuses_cached_text(monkeypatch):
    offline_ocr.clear_cache()
    from io import BytesIO
    from PIL import Image
    buffer=BytesIO();Image.new('RGB',(40,20),'white').save(buffer,'PNG');raw=buffer.getvalue()
    box=[[0,0],[10,0],[10,5],[0,5]]
    one=lambda pixels,**k:([(box,'ONE',0.9)],None);two=lambda pixels,**k:([(box,'TWO',0.9)],None)
    monkeypatch.setattr(offline_ocr,'_engine',lambda:one)
    assert offline_ocr.image_lines(raw)[0]['text']=='ONE'
    monkeypatch.setattr(offline_ocr,'_engine',lambda:two)
    assert offline_ocr.image_lines(raw)[0]['text']=='TWO'
