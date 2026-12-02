import tempfile
import unittest
from pathlib import Path
from bs4 import BeautifulSoup
from pbradar.core import connect_db, save_contact, read_contacts, set_work_selected, set_phone_status
from pbradar.new_sources import decor_profiles, kbu_profiles, ria_profiles, ria_official_site, DECOR, RIA


class NewSourcesTests(unittest.TestCase):
    def test_decor_scoped_card(self):
        soup=BeautifulSoup('''<div><article>Львів <h2><a href="/ua/f/one/">Студія А</a></h2>
        Тел. +380671234567 <p>Підрозділи: Дизайн</p></article>
        <article>Київ <h2><a href="/ua/f/two/">Студія Б</a></h2>Тел. +380501234567
        <p>Підрозділи: Дизайн</p></article></div><footer>+380931234567</footer>''',"html.parser")
        rows=decor_profiles(soup,DECOR)
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]["phones"],["+380671234567"])
        self.assertEqual(rows[0]["region"],"Львівська")

    def test_kbu_and_ria_do_not_guess_phones(self):
        soup=BeautifulSoup('''<table><tr><td>ТОВ Буд</td><td>Генпідрядники</td>
        <td>м. Львів, 79000</td></tr></table>''',"html.parser")
        rows=list(kbu_profiles(soup))
        self.assertEqual(rows[0]["category"],"Генпідрядні організації")
        self.assertEqual(rows[0]["phones"],[])
        soup=BeautifulSoup('<a href="/uk/zastroishchik-avalon-5239625/">Avalon</a><button>(063) xxx xx xx</button>',"html.parser")
        rows=list(ria_profiles(soup,RIA,"Львівська"))
        self.assertEqual(rows[0]["phones"],[])

    def test_official_website_only(self):
        soup=BeautifulSoup('<a href="https://example.org/">Сайт забудовника</a><a href="https://unrelated.org/">Реклама</a>',"html.parser")
        self.assertEqual(ria_official_site(soup),"https://example.org/")
        soup=BeautifulSoup('<a href="https://dom.ria.com/api/phone">Сайт забудовника</a>',"html.parser")
        self.assertEqual(ria_official_site(soup),"")

    def test_cross_source_normalization_and_history(self):
        with tempfile.TemporaryDirectory() as folder:
            with connect_db(Path(folder)/"test.sqlite3") as con:
                self.assertTrue(save_contact(con,"Бюро","Архітектори","Львівська","067 123 45 67",
                                             source_url="https://lun.ua/uk/test"))
                set_phone_status(con,"+380671234567","Зацікавило")
                set_work_selected(con,"+380671234567",True)
                self.assertFalse(save_contact(con,"Бюро","Архітектори","Львівська","+38 (067) 123-45-67",
                                              source_url="https://www.decor.ua/ua/f/test/"))
                rows=read_contacts(con)
                self.assertEqual(len(rows),1)
                self.assertEqual(rows[0]["status"],"Зацікавило")
                self.assertTrue(rows[0]["in_work"])
                self.assertEqual(con.execute("SELECT COUNT(*) FROM contact_sources").fetchone()[0],2)
