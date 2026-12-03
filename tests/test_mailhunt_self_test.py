import sqlite3
import unittest
from unittest.mock import Mock

from pbradar.mailhunt_brevo import BrevoClient, BrevoError
from pbradar.mailhunt_testlog import (init_testlog, reserve_test, finish_test,
                                      record_events, resolve_unknown)


def response(code, payload):
    obj = Mock(status_code=code)
    obj.json.return_value = payload
    return obj


class SelfTest(unittest.TestCase):
    def client(self, authenticated=True):
        session = Mock()
        session.get.side_effect = [
            response(200, {"email":"owner@example.net"}),
            response(200, {"senders":[{"email":"news@example.com","active":True}]}),
            response(200, {"domains":[{"domain_name":"example.com","verified":True,
                                       "authenticated":authenticated}]})
        ]
        session.post.return_value = response(201, {"messageId":"test-message"})
        return BrevoClient("test-key",session),session

    def test_self_only(self):
        api,session = self.client()
        self.assertEqual(api.send_self_test("news@example.com","owner@example.net","op"),"test-message")
        payload = session.post.call_args.kwargs["json"]
        self.assertEqual(payload["to"],[{"email":"owner@example.net"}])
        self.assertNotIn("bcc",payload)
        self.assertEqual(payload["headers"]["IdempotencyKey"],"op")
        self.assertFalse(session.post.call_args.kwargs["allow_redirects"])

    def test_block_nonowner_and_unauthenticated_domain(self):
        for auth,recipient in [(True,"customer@example.net"),(False,"owner@example.net")]:
            api,session = self.client(auth)
            with self.assertRaises(BrevoError):
                api.send_self_test("news@example.com",recipient,"op")
            session.post.assert_not_called()

    def test_event_scope(self):
        api,session = self.client()
        session.get.side_effect = None
        session.get.return_value = response(200,{"events":[
            {"messageId":"mid","email":"owner@example.net","event":"delivered","date":"now"},
            {"messageId":"other","email":"owner@example.net","event":"delivered","date":"now"},
            {"messageId":"mid","email":"other@example.net","event":"delivered","date":"now"}]})
        self.assertEqual(api.test_events("mid","owner@example.net"),[{"event":"delivered","date":"now"}])

    def test_persistent_retry_block_and_event_dedup(self):
        with sqlite3.connect(":memory:") as con:
            init_testlog(con)
            first = reserve_test(con,"news@example.com","owner@example.net")
            with self.assertRaises(ValueError):
                reserve_test(con,"news@example.com","owner@example.net")
            finish_test(con,first)
            con.commit()
            with self.assertRaises(ValueError):
                reserve_test(con,"news@example.com","owner@example.net")
            resolve_unknown(con,first)
            con.commit()
            second = reserve_test(con,"news@example.com","owner@example.net")
            finish_test(con,second,"mid")
            event = {"event":"delivered","date":"now"}
            record_events(con,second,[event,event])
            self.assertEqual(con.execute("SELECT COUNT(*) FROM mh_self_test_events").fetchone()[0],1)
