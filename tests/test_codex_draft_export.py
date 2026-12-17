"""Exercise the DOCX exporters and the app's offline reader with synthetic text."""

from io import BytesIO
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from document_ingestion import native_text
from draft_export import letter_docx, plan_docx


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class DraftExportTests(unittest.TestCase):
    def document(self, data):
        self.assertIsInstance(data, bytes)
        with ZipFile(BytesIO(data)) as archive:
            self.assertIsNone(archive.testzip())
            parts = {name: ET.fromstring(archive.read(name)) for name in archive.namelist()}
        self.assertIn("[Content_Types].xml", parts)
        self.assertEqual(parts["_rels/.rels"][0].get("Target"), "word/document.xml")
        body = parts["word/document.xml"].find(W + "body")
        section = body.find(W + "sectPr")
        size = section.find(W + "pgSz")
        self.assertEqual((size.get(W + "w"), size.get(W + "h")), ("11906", "16838"))
        for edge in ("top", "right", "bottom", "left"):
            self.assertEqual(section.find(W + "pgMar").get(W + edge), "1417")
        return body

    def assert_rtl(self, paragraph):
        self.assertIsNotNone(paragraph.find(f"{W}pPr/{W}bidi"))
        self.assertIsNotNone(paragraph.find(f"{W}r/{W}rPr/{W}rtl"))

    def test_letter_round_trip(self):
        data = letter_docx("A & B < C > D\r\n\r\nVisit القاهرة\x00\x0b!\ud800\uffff", "خطاب")
        title, english, mixed = self.document(data).findall(W + "p")
        self.assert_rtl(title)
        self.assert_rtl(mixed)
        self.assertIsNone(english.find(".//" + W + "bidi"))
        self.assertIsNotNone(title.find(".//" + W + "b"))
        self.assertGreater(int(mixed.find(".//" + W + "spacing").get(W + "before")), 0)
        props = mixed.find(".//" + W + "rPr")
        self.assertEqual(props.find(W + "rFonts").get(W + "cs"), "Calibri")
        self.assertEqual(props.find(W + "sz").get(W + "val"), "22")
        self.assertEqual(native_text("draft.docx", data),
                         ("خطاب\nA & B < C > D\nVisit القاهرة!", []))

    def test_plan_round_trip(self):
        days = [{"date": "1 May", "city": "القاهرة", "plan": "A & <B>\x01", "transport": None},
                {"transport": "Train", "overnight": "Hotel"}]
        data = plan_docx(days, "Trip", ["ملاحظات", "Bring ID"])
        body = self.document(data)
        table = body.find(W + "tbl")
        self.assertEqual(len(table.find(".//" + W + "tblBorders")), 6)
        header, first, second = table.findall(W + "tr")
        for row in (header, first, second):
            self.assertEqual(len(row.findall(W + "tc")), 5)
        self.assert_rtl(first.findall(W + "tc")[1].find(W + "p"))
        self.assert_rtl(body.findall(W + "p")[1])
        text, images = native_text("plan.docx", data)
        self.assertEqual(images, [])
        self.assertEqual(text, "Trip\nDate | City | Plan | Transport | Overnight\n"
                               "1 May | القاهرة | A & <B> |  | \n"
                               " |  |  | Train | Hotel\nملاحظات\nBring ID")

    def test_optional_fields(self):
        self.assertEqual(native_text("letter.docx", letter_docx("Hello")), ("Hello", []))
        self.assertEqual(native_text("plan.docx", plan_docx([])),
                         ("Date | City | Plan | Transport | Overnight", []))


if __name__ == "__main__":
    unittest.main()
