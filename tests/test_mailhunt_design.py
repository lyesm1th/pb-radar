import unittest
from email.message import EmailMessage
from email.parser import BytesParser
from email import policy
from pbradar.mailhunt_design import encode,render,plain
from pbradar.mailhunt_attachments import attach

class DesignTests(unittest.TestCase):
    def test_position_and_escaping(self):
        body=encode([{"kind":"heading","text":"<Hello>"},{"kind":"image","index":0,"text":"Photo"},{"kind":"text","text":"After"},{"kind":"button","text":"Open","url":"https://example.com"}])
        html=render(body,"https://example.com/u",1,True)
        self.assertIn("&lt;Hello&gt;",html)
        self.assertLess(html.index("mailhunt-image-0"),html.index("After"))
        self.assertIn("https://example.com/u",html)
        self.assertIn("After",plain(body))
        msg=EmailMessage()
        msg.set_content(plain(body))
        msg.add_alternative(html,subtype="html")
        parsed=BytesParser(policy=policy.default).parsebytes(attach(msg,[("photo.jpg","inline:image/jpeg",b"photo")],("logo.png","image/png",b"logo"),positioned=True))
        actual=parsed.get_body(preferencelist=("html",)).get_content()
        self.assertEqual(actual.count("cid:mailhunt-image-0"),1)
        self.assertEqual(actual.count("cid:mailhunt-signature-logo"),1)
        self.assertEqual(next(p for p in parsed.walk() if p.get_filename()=="photo.jpg").get_content_disposition(),"inline")
    def test_unsafe_link(self):
        html=render(encode([{"kind":"button","text":"Click","url":"javascript:alert(1)"}]),"https://example.com/u")
        self.assertNotIn("javascript:",html)
