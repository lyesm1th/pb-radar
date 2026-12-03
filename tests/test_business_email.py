import sqlite3
import unittest
from bs4 import BeautifulSoup
from pbradar.business_email import read_business_emails,store_business_emails
from pbradar.local_crm_email import local_email_index,emails_for,queue_discovered_for_review
from pbradar.mailhunt import init_schema,eligible,record_permission
from pbradar.mailhunt_workflow import init_workflow

class BusinessEmailTests(unittest.TestCase):
    def test_public_role_mailboxes(self):
        class Reader:
            def get(self,url):
                html='<a href="mailto:info@example.com">Email</a> <a href="/contacts">Contacts</a>' if url.endswith("/") else '<p>office@example.com staff.name@example.com info@other.com</p>'
                return url,BeautifulSoup(html,"html.parser")
        found,ok=read_business_emails("https://example.com/",Reader())
        self.assertTrue(ok)
        self.assertEqual(set(found),{"info@example.com","office@example.com"})
        self.assertEqual(read_business_emails("https://lun.ua/profile",Reader()),({},False))

    def test_queue_needs_permission_and_keeps_old_results_when_unavailable(self):
        with sqlite3.connect(":memory:") as con:
            init_schema(con)
            init_workflow(con)
            con.execute("CREATE TABLE companies(id INTEGER PRIMARY KEY,website TEXT)")
            con.execute("INSERT INTO companies VALUES(1,'https://example.com/')")
            store_business_emails(con,1,"https://example.com/",{"info@example.com":"https://example.com/contacts"},True)
            store_business_emails(con,1,"https://example.com/",{},False)
            row={"company_id":1,"name":"Example","phone":"+380501234567"}
            self.assertEqual(emails_for(row,local_email_index(con)),["info@example.com"])
            self.assertEqual(queue_discovered_for_review(con,row),1)
            self.assertEqual(queue_discovered_for_review(con,row),0)
            self.assertFalse(eligible(con,"info@example.com",marketing=True))
            record_permission(con,"info@example.com","marketing_opt_in","Phone consent confirmed")
            self.assertTrue(eligible(con,"info@example.com",marketing=True))
