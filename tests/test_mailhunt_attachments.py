import sqlite3
import unittest
from email.message import EmailMessage
from email.parser import BytesParser
from email import policy
from pbradar.mailhunt_attachments import save_files,read_files,attach,validate,signature
from pbradar.mailhunt_batch import add_marketing_content

class AttachmentTests(unittest.TestCase):
    def test_files_persist_and_deduplicate(self):
        con=sqlite3.connect(":memory:")
        files=[("Каталог.pdf","application/pdf",b"%PDF-1.4 test")]
        save_files(con,"template","a",files)
        save_files(con,"draft",1,files)
        self.assertEqual(read_files(con,"template","a"),files)
        self.assertEqual(con.execute("SELECT count(*) FROM mh_file_blobs").fetchone()[0],1)
        save_files(con,"template","a",[])
        self.assertEqual(read_files(con,"draft",1),files)
        con.close()
    def test_mime_contains_inline_logo_and_attachment(self):
        msg=EmailMessage()
        add_marketing_content(msg,"Contact details","https://example.com/u/test")
        files=[("Catalog.pdf","application/pdf",b"%PDF-1.4 test")]
        logo=("logo.png","image/png",b"test image")
        parsed=BytesParser(policy=policy.default).parsebytes(attach(msg,files,logo))
        parts=list(parsed.walk())
        self.assertEqual(next(p for p in parts if p.get_filename()=="Catalog.pdf").get_payload(decode=True),files[0][2])
        self.assertEqual(next(p for p in parts if p.get_filename()=="logo.png").get_content_disposition(),"inline")
        html=next(p.get_content() for p in parts if p.get_content_type()=="text/html")
        self.assertIn("cid:mailhunt-signature-logo",html)
        self.assertIn("https://example.com/u/test",html)
    def test_blocked_and_oversize(self):
        with self.assertRaises(ValueError): validate([("a.exe","application/octet-stream",b"x")])
        with self.assertRaises(ValueError): validate([("a.mp4","video/mp4",b"x"*25_000_001)])
