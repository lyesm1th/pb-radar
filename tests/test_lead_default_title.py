import unittest
from pbradar.bitrix_sync import default_lead_title

class LeadDefaultTitleTests(unittest.TestCase):
    def test_company_default(self):
        self.assertEqual(default_lead_title("Будівельна компанія"),"Будівельна компанія")
        self.assertEqual(default_lead_title("Будівельна компанія",existing="Вхідний дзвінок: +380"),"Будівельна компанія")
    def test_preserves_edits_and_existing(self):
        self.assertEqual(default_lead_title("Компанія","Мій заголовок","Старий"),"Мій заголовок")
        self.assertEqual(default_lead_title("Компанія",existing="Проєкт складу"),"Проєкт складу")
