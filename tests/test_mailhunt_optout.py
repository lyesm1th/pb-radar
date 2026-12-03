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


    def test_sync_only_known_subscribers_and_preserve_partial_results(self):
        from pbradar.mailhunt_gmail import init_individual_log
        from pbradar.mailhunt_optout import sync_known_subscribers
        init_individual_log(self.con)
        save_address(self.con,"aaa@example.com")
        record_permission(self.con,"aaa@example.com","marketing_opt_in","Confirmed")
        save_address(self.con,"prospect@example.com")
        self.con.commit()
        client=Mock()
        client.blocked.side_effect=[True,OptoutUnavailable("offline")]
        with self.assertRaises(OptoutUnavailable):
            sync_known_subscribers(self.con,client)
        self.assertFalse(eligible(self.con,"aaa@example.com",marketing=True))
        self.assertTrue(eligible(self.con,self.email,marketing=True))
        self.assertEqual([c.args[0] for c in client.blocked.call_args_list],["aaa@example.com",self.email])

    def test_sync_skips_unknown_prospects_and_old_blocks(self):
        from pbradar.mailhunt_gmail import init_individual_log
        from pbradar.mailhunt_optout import sync_known_subscribers
        init_individual_log(self.con)
        save_address(self.con,"prospect@example.com")
        self.con.commit()
        client=Mock()
        client.blocked.return_value=True
        self.assertEqual(sync_known_subscribers(self.con,client),dict(checked=1,blocked=1,complete=True))
        self.assertEqual(sync_known_subscribers(self.con,client),dict(checked=0,blocked=0,complete=True))
        client.blocked.assert_called_once_with(self.email)
