import sqlite3
import unittest
from unittest.mock import Mock
from pbradar.mailhunt import init_schema,save_address,record_permission,eligible
from pbradar.mailhunt_optout import OptoutClient,OptoutUnavailable,sync_one


class OptoutTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(":memory:")
        init_schema(self.con)
        self.email=save_address(self.con,"info@example.com")
        record_permission(self.con,self.email,"marketing_opt_in","Documented consent")
        self.session=Mock()
        self.client=OptoutClient("https://example.com","x"*32,self.session)
        self.session.post.return_value.status_code=200

    def tearDown(self):
        self.con.close()

    def test_persistent_optout(self):
        self.session.post.return_value.json.return_value={"suppressed":True}
        self.assertTrue(sync_one(self.con,self.client,self.email))
        self.assertFalse(eligible(self.con,self.email,marketing=True))
        self.session.post.return_value.json.return_value={"suppressed":False}
        self.assertTrue(sync_one(self.con,self.client,self.email))
        self.assertFalse(eligible(self.con,self.email,marketing=True))

    def test_service_failure_not_permission(self):
        self.session.post.return_value.status_code=503
        with self.assertRaises(OptoutUnavailable):
            sync_one(self.con,self.client,self.email)

    def test_invalid_response_not_permission(self):
        self.session.post.return_value.json.return_value={"suppressed":"false"}
        with self.assertRaises(OptoutUnavailable):
            self.client.blocked(self.email)

    def test_insecure_endpoint_rejected(self):
        with self.assertRaises(ValueError):
            OptoutClient("http://example.com","x"*32)
