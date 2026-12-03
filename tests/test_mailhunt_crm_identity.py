import sqlite3
import unittest
from unittest.mock import Mock
from pbradar.mailhunt_crm_identity import (lookup_identity,init_identity,save_identity,
    identity_rows,identity_status)


class IdentityTests(unittest.TestCase):
    def test_independent_matches(self):
        api=Mock()
        def call(method,**kw):
            self.assertEqual(method,"crm.duplicate.findbycomm")
            if kw["type"]=="PHONE" and kw["entity_type"]=="COMPANY":
                return {"COMPANY":[4,4]}
            return []
        api.call.side_effect=call
        result=lookup_identity(api,"info@example.com","+380671234567")
        self.assertEqual(result["phone_matches"]["COMPANY"],[4])
        self.assertEqual(api.call.call_count,6)
        with sqlite3.connect(":memory:") as con:
            init_identity(con)
            save_identity(con,result)
            save_identity(con,result)
            rows=identity_rows(con)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]["status"],"Можливий клієнт CRM — телефон")

    def test_email_only_is_not_complete(self):
        api=Mock()
        api.call.return_value=[]
        result=lookup_identity(api,"info@example.com")
        self.assertEqual(api.call.call_count,3)
        self.assertIn("телефон не перевірено",identity_status(result["email_matches"],result["phone_matches"],result["phone"]))

    def test_error_does_not_create_false_negative(self):
        api=Mock()
        api.call.side_effect=RuntimeError("CRM unavailable")
        with self.assertRaises(RuntimeError):
            lookup_identity(api,"info@example.com")

    def test_unknown_response_rejected(self):
        api=Mock()
        api.call.return_value={"unexpected":[]}
        with self.assertRaises(ValueError):
            lookup_identity(api,"info@example.com")
