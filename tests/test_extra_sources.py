import unittest
from bs4 import BeautifulSoup
from openpyxl import Workbook
from pbradar.extra_sources import bud_profiles, rab_profiles, exhibitor_rows, park_rows, BUDMAPA, RABOTNIKI, PARKS
from pbradar.new_sources import region_from_text

def soup(html):
    return BeautifulSoup(html,"html.parser")

class ExtraSourceTests(unittest.TestCase):
    def test_budmapa_ignores_directory_telephone(self):
        html='<article><h3><a href="/budivnytstvo-budynkiv/lviv/demo/">Демо</a></h3>Львів</article><footer><a href="tel:+380671234567">Телефон</a></footer>'
        rows=list(bud_profiles(soup(html),BUDMAPA,region_from_text))
        self.assertEqual(len(rows),2)
        self.assertTrue(all(not r["phones"] for r in rows))
        self.assertTrue(all(r["region"]=="Львівська" for r in rows))

    def test_rab_public_company_only(self):
        html='''<article><a href="/uk/123">Компанія Демо</a> Львів Зареєстрований 5 років тому Телефон: 067_123_45_67</article>
        <article><a href="/uk/456">Майстер Демо</a> Львів Телефон: +380501234567</article>'''
        rows=list(rab_profiles(soup(html),RABOTNIKI,"Монтажні організації",region_from_text))
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["phones"],["+380671234567"])

    def test_exhibitor_website_country(self):
        html='<table><tr><td>Демо</td><td>1</td><td>Україна</td><td>Демо</td><td><a href="https://example.org/">сайт</a></td></tr><tr><td>Інша</td><td>2</td><td>Польща</td><td>Бренд</td><td><a href="https://example.com/">сайт</a></td></tr></table>'
        self.assertEqual(list(exhibitor_rows(soup(html))),[("Демо","https://example.org/")])

    def test_parks_only_manager_contact_column(self):
        book=Workbook()
        sheet=book.active
        sheet.append(["Назва парку","Місцезнаходження","Керуюча компанія","Ініціатор"])
        sheet.append(["Парк","Львівська область","ТОВ Демо\nТелефон: +380671234567","Телефон: +380501234567"])
        rows=list(park_rows(book,region_from_text,PARKS))
        self.assertEqual(len(rows),2)
        self.assertTrue(all(r["phones"]==["+380671234567"] for r in rows))
        self.assertTrue(all(r["name"]=="ТОВ Демо" for r in rows))
        book.close()
