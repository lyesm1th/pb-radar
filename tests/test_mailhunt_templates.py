import sqlite3
import unittest
from pbradar.mailhunt import init_schema,save_address,record_permission,eligible,save_draft
from pbradar.mailhunt_gmail import init_individual_log
from pbradar.mailhunt_templates import (init_templates,templates,save_template,link_draft,
    reserve_template,finish_template,record_optout,feedback_rows)


class TemplateTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(":memory:")
        init_schema(self.con)
        init_individual_log(self.con)
        init_templates(self.con)
        self.email=save_address(self.con,"info@example.com")
        record_permission(self.con,self.email,"requested_reply","Requested materials")
        self.con.commit()

    def tearDown(self):
        self.con.close()

    def test_stable_id_and_duplicate_after_edit(self):
        a=save_draft(self.con,self.email,"First","Body")
        link_draft(self.con,a,"introduction")
        reserve_template(self.con,a,self.email)
        finish_template(self.con,a,"accepted")
        save_template(self.con,"introduction","Renamed","New subject","New text")
        init_templates(self.con)
        self.assertEqual(next(r for r in templates(self.con) if r["id"]=="introduction")["name"],"Renamed")
        b=save_draft(self.con,self.email,"New subject","New text")
        link_draft(self.con,b,"introduction")
        with self.assertRaises(ValueError):
            reserve_template(self.con,b,self.email.upper())

    def test_uncertain_delivery_cannot_repeat(self):
        a=save_draft(self.con,self.email,"First","Body")
        link_draft(self.con,a,"industry")
        reserve_template(self.con,a,self.email)
        finish_template(self.con,a,"unknown")
        b=save_draft(self.con,self.email,"Second","Body")
        link_draft(self.con,b,"industry")
        with self.assertRaises(ValueError):
            reserve_template(self.con,b,self.email)

    def test_optout_before_import_and_reimport(self):
        record_optout(self.con,"new@example.com","Explicit reply")
        save_address(self.con,"new@example.com","Company","CRM")
        record_permission(self.con,"new@example.com","marketing_opt_in","Old evidence")
        self.assertFalse(eligible(self.con,"new@example.com",marketing=True))
        self.assertEqual(next(r for r in feedback_rows(self.con) if r["email"]=="new@example.com")["status"],"Стоп-лист")

    def test_silence_is_not_permission(self):
        save_address(self.con,"silent@example.com")
        self.assertFalse(eligible(self.con,"silent@example.com",marketing=True))
        self.assertEqual(next(r for r in feedback_rows(self.con) if r["email"]=="silent@example.com")["status"],"Очікують згоди")
