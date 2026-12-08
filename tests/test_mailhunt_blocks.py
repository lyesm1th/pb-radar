import unittest
from email.message import EmailMessage
from email.parser import BytesParser
from email import policy
from pbradar.mailhunt_blocks import encode_blocks,decode_blocks,plain_body,check_images
from pbradar.mailhunt_batch import add_marketing_content
from pbradar.mailhunt_attachments import attach
from pbradar.mailhunt_html_editor import preview_html

class RichEmailTests(unittest.TestCase):
    def test_rich_mime_and_preview(self):
        body=encode_blocks([{"type":"heading","text":"Новинка <script>","align":"center"},
            {"type":"image","index":0},{"type":"button","text":"Детальніше","url":"https://example.com"}])
        files=[("a.jpg","inline:image/jpeg",b"image")]
        msg=EmailMessage()
        add_marketing_content(msg,body,"https://example.com/unsubscribe")
        parsed=BytesParser(policy=policy.default).parsebytes(attach(msg,files))
        html=parsed.get_body(preferencelist=("html",)).get_content()
        self.assertIn("&lt;script&gt;",html)
        self.assertEqual(html.count('src="cid:mailhunt-image-0"'),1)
        self.assertLess(html.index("cid:mailhunt-image-0"),html.index("Детальніше"))
        self.assertIn("https://example.com/unsubscribe",html)
        self.assertNotIn("MAILHUNT-BLOCKS",parsed.get_body(preferencelist=("plain",)).get_content())
        self.assertIn("data:image/jpeg;base64,",preview_html(body,files,None))
    def test_validation(self):
        with self.assertRaises(ValueError):
            encode_blocks([{"type":"button","text":"x","url":"javascript:alert(1)"}])
        with self.assertRaises(ValueError):
            check_images(encode_blocks([{"type":"image","index":1}]),[])
        self.assertEqual(plain_body("plain"),"plain")

    def test_branded_template_and_logo(self):
        import sqlite3
        from pbradar.mailhunt_templates import init_templates,templates
        with sqlite3.connect(":memory:") as con:
            init_templates(con)
            init_templates(con)
            row=next(r for r in templates(con) if r["id"]=="brand-html-v1")
        logo=("logo.png","image/png",b"logo")
        msg=EmailMessage()
        add_marketing_content(msg,row["body"],"https://example.com/unsubscribe")
        parsed=BytesParser(policy=policy.default).parsebytes(attach(msg,[],logo))
        html=parsed.get_body(preferencelist=("html",)).get_content()
        self.assertEqual(html.count('src="cid:mailhunt-signature-logo"'),1)
        self.assertLess(html.index('cid:mailhunt-signature-logo'),html.index("Рішення для вашого проєкту"))
        self.assertIn("wisniowski.pl.ua",html)
        self.assertIn("https://example.com/unsubscribe",html)
        self.assertIn("data:image/png;base64,",preview_html(row["body"],[],logo))

    def test_typography_and_native_starter(self):
        from pbradar.mailhunt_blocks import render_blocks
        from pbradar.mailhunt_native_designer import starter
        doc=starter()
        self.assertEqual(next(b for b in doc if b.get("section","body")=="body")["text"],"")
        doc=[{"type":"hero","text":"Hero","color":"#ffffff"},{"type":"text","text":"Test"}]
        doc[1].update(font="Georgia",size=34,italic=True,underline=True,bold=True)
        rendered=render_blocks(decode_blocks(encode_blocks(doc)))
        for token in ("font-family:Georgia, serif","font-size:34px","font-style:italic","text-decoration:underline","font-weight:bold","border-left:4px solid #b62938"):
            self.assertIn(token,rendered)
        with self.assertRaises(ValueError):
            encode_blocks([{"type":"text","text":"x","font":"bad; css"}])

    def test_fixed_brand_frame(self):
        from pbradar.mailhunt_batch import branded_html
        msg=EmailMessage()
        msg.set_content("Test")
        msg.add_alternative(branded_html("<p>CONTENT_ONLY</p>","https://example.com/unsubscribe"),subtype="html")
        parsed=BytesParser(policy=policy.default).parsebytes(attach(msg,[]))
        html=parsed.get_body(preferencelist=("html",)).get_content()
        self.assertLess(html.index("WIŚNIOWSKI В УКРАЇНІ"),html.index("CONTENT_ONLY"))
        self.assertLess(html.index("CONTENT_ONLY"),html.index("0&nbsp;800&nbsp;603&nbsp;275"))
        self.assertIn("POLSKI<br>BRAMY",html)
        self.assertIn("https://example.com/unsubscribe",html)
        self.assertNotIn("mailhunt-brand-logo",html)

    def test_editable_brand_sections(self):
        from pbradar.mailhunt_blocks import render_blocks,decode_blocks
        body=encode_blocks([{"type":"text","section":"header","text":"Custom header"},
            {"type":"text","text":"Message content"},
            {"type":"text","section":"footer","text":"Custom footer","italic":True}])
        msg=EmailMessage()
        add_marketing_content(msg,body,"https://example.com/unsubscribe")
        html=BytesParser(policy=policy.default).parsebytes(attach(msg,[])).get_body(preferencelist=("html",)).get_content()
        self.assertLess(html.index("Custom header"),html.index("Message content"))
        self.assertLess(html.index("Message content"),html.index("Custom footer"))
        self.assertEqual(html.count("Custom footer"),1)
        self.assertIn("https://example.com/unsubscribe",html)
        self.assertNotIn("14+ років",html)
        with self.assertRaises(ValueError):
            encode_blocks([{"type":"text","section":"header","text":"Header only"}])

    def test_contact_footer(self):
        from pbradar.mailhunt_contacts_footer import defaults,normalize
        from pbradar.mailhunt_blocks import default_brand_blocks
        body=encode_blocks(default_brand_blocks()+[{"type":"text","text":"Content"}])
        msg=EmailMessage()
        add_marketing_content(msg,body,"https://example.com/unsubscribe")
        parsed=BytesParser(policy=policy.default).parsebytes(attach(msg,[]))
        html=parsed.get_body(preferencelist=("html",)).get_content()
        self.assertIn('href="tel:+380800603275"',html)
        self.assertIn("mailhunt-contact-instagram",html)
        self.assertNotIn("mailhunt-contact-tiktok",html)
        self.assertTrue(any(p.get("Content-ID")=="<mailhunt-contact-phone>" for p in parsed.walk()))
        self.assertIn("border-top:2px solid #b62938",html)
        with self.assertRaises(ValueError):
            normalize([{"kind":"instagram","label":"x","url":"javascript:alert(1)"}])

    def test_stable_layout_and_disabled_social(self):
        from pbradar.mailhunt_contacts_footer import render
        from pbradar.mailhunt_blocks import render_blocks
        html=render([{"kind":"phone","label":"0 800 603 275","url":"tel:+380800603275"},
                     {"kind":"instagram","label":"Instagram","url":"https://instagram.com/example","enabled":False}])
        self.assertIn("0&nbsp;800&nbsp;603&nbsp;275",html)
        self.assertIn('nowrap="nowrap"',html)
        self.assertNotIn("instagram.com",html)
        html=render_blocks([{"type":"image","index":0,"width":60,"align":"center"}])
        self.assertIn('width="355"',html)
        self.assertIn("height:auto",html)
        body=encode_blocks([{"type":"text","text":"Content"}])
        html=preview_html(body,[],None)
        self.assertNotIn("#f2f1ef",html)
        self.assertEqual(html.count("border-top:2px solid #b62938"),2)
