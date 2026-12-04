import base64
from email import policy
from email.parser import BytesParser
import sqlite3
import unittest
from unittest.mock import Mock
from pbradar.mailhunt import init_schema,save_address,record_permission,eligible
from pbradar.mailhunt_templates import init_templates
from pbradar.mailhunt_gmail import init_individual_log
from pbradar.mailhunt_workflow import init_workflow,add_work,review_batch,import_crm_contacts
from pbradar.mailhunt_batch import send_reviewed_batch

class BatchTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(":memory:")
        init_schema(self.con);init_individual_log(self.con)
        init_templates(self.con);init_workflow(self.con)
        for a in ("yes@example.com","no@example.com"):
            save_address(self.con,a)
        record_permission(self.con,"yes@example.com","marketing_opt_in","Documented consent")
        add_work(self.con,["yes@example.com","no@example.com"])
        self.con.commit()
        self.session=Mock()
        self.session.get.return_value.status_code=200
        self.session.get.return_value.json.return_value={"email":"owner@example.com","email_verified":True}
        self.session.post.return_value.status_code=200
        self.session.post.return_value.json.return_value={"id":"message1"}
        self.client=Mock()
        self.client.blocked.return_value=False
        self.client.unsubscribe_url.return_value="https://example.com/u/"+"a"*64
    def tearDown(self): self.con.close()
    def review(self): return review_batch(self.con,["yes@example.com","no@example.com"],"introduction")
    def test_only_documented_consent_and_no_duplicate(self):
        r=self.review()
        self.assertEqual(r["ready"],["yes@example.com"])
        self.assertEqual(len(r["excluded"]),1)
        result=send_reviewed_batch(self.con,None,"owner@example.com",r,self.client,self.session)
        self.assertEqual(result,[("yes@example.com","Gmail прийняв")])
        self.assertEqual(self.session.post.call_count,1)
        raw=self.session.post.call_args.kwargs["json"]["raw"]
        message=BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw))
        url=self.client.unsubscribe_url.return_value
        self.assertEqual(str(message["List-Unsubscribe"]),"<"+url+">")
        self.assertEqual(str(message["List-Unsubscribe-Post"]),"List-Unsubscribe=One-Click")
        self.assertTrue(message.is_multipart())
        plain=message.get_body(preferencelist=("plain",)).get_content()
        html=message.get_body(preferencelist=("html",)).get_content()
        self.assertIn(url,plain)
        self.assertIn("Відписатись від маркетингових повідомлень</a>",html)
        self.assertIn('href="'+url+'"',html)
        self.assertNotIn(">"+url+"<",html)
        self.assertEqual(self.review()["ready"],[])
    def test_remote_optout_blocks(self):
        self.client.blocked.return_value=True
        send_reviewed_batch(self.con,None,"owner@example.com",self.review(),self.client,self.session)
        self.session.post.assert_not_called()
        self.assertFalse(eligible(self.con,"yes@example.com",marketing=True))
    def test_failed_sync_blocks(self):
        self.client.blocked.side_effect=RuntimeError("Offline")
        with self.assertRaises(RuntimeError):
            send_reviewed_batch(self.con,None,"owner@example.com",self.review(),self.client,self.session)
        self.session.post.assert_not_called()
    def test_crm_import_does_not_create_consent(self):
        r=dict(email="crm@example.com",company="Client",kind="contact",entity_id=1,portal="crm.example.com")
        self.assertEqual(import_crm_contacts(self.con,[r,r]),1)
        self.assertFalse(eligible(self.con,r["email"],marketing=True))
    def test_uncertain_result_not_retried(self):
        self.session.post.side_effect=RuntimeError("Timeout")
        result=send_reviewed_batch(self.con,None,"owner@example.com",self.review(),self.client,self.session)
        self.assertIn("Невизначено",result[0][1])
        self.assertEqual(self.review()["ready"],[])
