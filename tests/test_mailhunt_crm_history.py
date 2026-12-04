import sqlite3
import unittest
from unittest.mock import Mock
from pbradar.mailhunt_crm_history import init_crm_history,sync_draft
from pbradar.mailhunt import init_schema,save_address,save_draft,record_permission
from pbradar.mailhunt_gmail import init_individual_log
from pbradar.mailhunt_templates import init_templates,link_draft,reserve_template,finish_template

class CRMHistoryTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(":memory:")
        init_schema(self.con); init_individual_log(self.con)
        init_templates(self.con); init_crm_history(self.con)
        save_address(self.con,"office@example.com")
        record_permission(self.con,"office@example.com","marketing_opt_in","Documented test consent")
        self.draft=save_draft(self.con,"office@example.com","News","Text")
        link_draft(self.con,self.draft,"introduction")
        reserve_template(self.con,self.draft,"office@example.com")
        finish_template(self.con,self.draft,"accepted")
        self.con.execute("INSERT INTO mh_gmail_individual VALUES(?,?,?,?,?,?)",(self.draft,"sender@example.com","office@example.com","accepted","abc","2026-12-04"))
        self.con.execute("INSERT INTO mh_crm_history(draft_id,status,updated_at) VALUES(?,'pending','2026-12-04')",(self.draft,))
        self.con.commit()
        self.api=Mock()
        self.api.portal="crm.example.com"
        self.matches=[42]
        self.email="office@example.com"
        self.comments=[]
        self.api.rows.side_effect=lambda *a,**k: iter(self.comments)
        self.api.call.side_effect=self.call
    def tearDown(self): self.con.close()
    def call(self,method,**kwargs):
        if method=="crm.duplicate.findbycomm": return {"LEAD":self.matches}
        if method=="crm.lead.get": return {"ID":kwargs["id"],"EMAIL":[{"VALUE":self.email}]}
        if method=="crm.timeline.comment.add":
            self.comments.append({"ID":8,"COMMENT":kwargs["fields"]["COMMENT"]})
            return 8
        raise AssertionError(method)
    def test_matching_lead_once(self):
        self.assertEqual(sync_draft(self.con,self.api,self.draft),"synced")
        self.assertEqual(sync_draft(self.con,self.api,self.draft),"synced")
        self.assertEqual(len(self.comments),1)
        self.assertIn("office@example.com",self.comments[0]["COMMENT"])
    def test_no_lead(self):
        self.matches=[]
        self.assertEqual(sync_draft(self.con,self.api,self.draft),"no_lead")
        self.assertFalse(self.comments)
    def test_exact_address(self):
        self.email="different@example.com"
        self.assertEqual(sync_draft(self.con,self.api,self.draft),"no_lead")
        self.assertFalse(self.comments)
    def test_ambiguous(self):
        self.matches=[42,43]
        self.assertEqual(sync_draft(self.con,self.api,self.draft),"ambiguous")
        self.assertFalse(self.comments)
    def test_uncertain_write_reconcile(self):
        def lost(method,**kwargs):
            result=self.call(method,**kwargs)
            if method=="crm.timeline.comment.add": raise RuntimeError("timeout")
            return result
        self.api.call.side_effect=lost
        self.assertEqual(sync_draft(self.con,self.api,self.draft),"unknown")
        self.assertEqual(sync_draft(self.con,self.api,self.draft),"synced")
        self.assertEqual(len(self.comments),1)
    def test_unaccepted(self):
        self.con.execute("UPDATE mh_gmail_individual SET status='unknown'")
        self.con.commit()
        self.assertEqual(sync_draft(self.con,self.api,self.draft),"not_accepted")
        self.api.call.assert_not_called()
