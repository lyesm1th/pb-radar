import unittest
from urllib.parse import urlsplit,parse_qs
from pbradar.mailhunt_contact_research import public_source,company_search_url

class ContactResearchTests(unittest.TestCase):
    def test_public_source(self):
        self.assertEqual(public_source("https://example.com/contact"),"https://example.com/contact")
        for url in ("https://example.com/rest/1/secret/","https://user:password@example.com/","file:///C:/secret","https://example.com/?token=secret"):
            self.assertEqual(public_source(url),"")
    def test_search(self):
        url=company_search_url("Компанія А")
        self.assertEqual(parse_qs(urlsplit(url).query)["q"],["Компанія А офіційний сайт контакти"])
        with self.assertRaises(ValueError):
            company_search_url("")
