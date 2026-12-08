import sqlite3
import unittest
from email.message import EmailMessage
from email.parser import BytesParser
from email import policy
from pbradar.mailhunt_attachments import attach
from pbradar.mailhunt_templates import init_templates,templates
from pbradar.mailhunt_composer import composer_key

class ComposerTests(unittest.TestCase):
    def test_inline_and_regular(self):
        msg=EmailMessage()
        msg.set_content("Hello")
        parsed=BytesParser(policy=policy.default).parsebytes(attach(msg,[("a.jpg","inline:image/jpeg",b"image"),("a.pdf","application/pdf",b"pdf")]))
        html=parsed.get_body(preferencelist=("html",)).get_content()
        self.assertIn("cid:mailhunt-image-0",html)
        self.assertEqual(next(p for p in parsed.walk() if p.get_filename()=="a.jpg").get_content_disposition(),"inline")
        self.assertEqual(next(p for p in parsed.walk() if p.get_filename()=="a.pdf").get_content_disposition(),"attachment")
    def test_stable_campaign(self):
        with sqlite3.connect(":memory:") as con:
            init_templates(con)
            a=composer_key(con,"Subject","Body",[])
            self.assertEqual(a,composer_key(con,"Subject","Body",[]))
            self.assertNotEqual(a,composer_key(con,"Subject","Changed",[]))
            self.assertFalse(any(r["id"]==a for r in templates(con)))
