import base64
import sqlite3
import unittest
from email import message_from_bytes
from email.utils import parseaddr
from unittest.mock import Mock

from pbradar.mailhunt import init_schema,save_address,record_permission,save_draft,suppress
from pbradar.mailhunt_gmail import init_gmail_log,init_individual_log,send_self_test,send_requested_draft


class GmailTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(":memory:")
        init_schema(self.con)
        init_gmail_log(self.con)
        init_individual_log(self.con)
        self.sender="owner@example.com"
        self.email=save_address(self.con,"customer@example.com")
        record_permission(self.con,self.email,"requested_reply","Requested catalogue")
        self.reviewed=(self.email,"Catalogue","Requested information")
        self.draft=save_draft(self.con,*self.reviewed)
        self.con.commit()
        self.session=Mock()
        self.session.get.return_value=Mock(status_code=200)
        self.session.get.return_value.json.return_value={"email":self.sender,"email_verified":True}
        self.session.post.return_value=Mock(status_code=200)
        self.session.post.return_value.json.return_value={"id":"test-message"}

    def tearDown(self):
        self.con.close()

    def send(self):
        return send_requested_draft(self.con,None,self.sender,self.draft,self.reviewed,self.session)

    def test_self_test(self):
        self.assertEqual(send_self_test(self.con,None,self.sender,self.session),"test-message")
        msg=message_from_bytes(base64.urlsafe_b64decode(self.session.post.call_args.kwargs["json"]["raw"]))
        self.assertEqual(msg["To"],self.sender)
        self.assertEqual(parseaddr(msg["From"]),("POLSKI BRAMY",self.sender))

    def test_requested_reply_and_duplicate(self):
        self.assertEqual(self.send(),"test-message")
        msg=message_from_bytes(base64.urlsafe_b64decode(self.session.post.call_args.kwargs["json"]["raw"]))
        self.assertEqual(parseaddr(msg["From"]),("POLSKI BRAMY",self.sender))
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(self.session.post.call_count,1)

    def test_optout(self):
        suppress(self.con,self.email,"optout")
        self.con.commit()
        with self.assertRaises(ValueError):
            self.send()
        self.session.post.assert_not_called()

    def test_no_marketing_in_individual_path(self):
        record_permission(self.con,self.email,"marketing_opt_in","record")
        self.con.commit()
        with self.assertRaises(ValueError):
            self.send()
        self.session.post.assert_not_called()

    def test_wrong_account(self):
        self.session.get.return_value.json.return_value={"email":"wrong@example.com","email_verified":True}
        with self.assertRaises(ValueError):
            self.send()
        self.session.post.assert_not_called()


    def test_setup_error_does_not_expose_secrets(self):
        from pbradar.mailhunt_gmail import setup_error,GmailSetupError
        error=ValueError("secret access_token=abc")
        self.assertNotIn("abc",setup_error("OAuth JSON",error))
        self.assertIn("ValueError",setup_error("OAuth JSON",error))
        self.assertEqual(setup_error("Підключення",GmailSetupError("Безпечна помилка")),"Безпечна помилка")
        error.error="access_denied"
        self.assertIn("Test users",setup_error("Авторизація Google",error))
