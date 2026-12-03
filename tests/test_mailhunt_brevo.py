import unittest
from unittest.mock import Mock

import requests

from pbradar.mailhunt_brevo import BrevoClient, BrevoError


def response(status, payload):
    obj = Mock(status_code=status)
    obj.json.return_value = payload
    return obj


class BrevoTests(unittest.TestCase):
    def test_read_only_inspection(self):
        session = Mock()
        session.get.side_effect = [
            response(200, {"email": "test@example.com", "plan": [{"type": "free", "credits": 300}],
                           "relay": {"secret": "not for UI"}}),
            response(200, {"senders": [{"email": "sender@example.com", "active": True}]})
        ]
        client = BrevoClient("test-key", session)
        data = client.inspect()
        self.assertEqual(data["plans"][0]["credits"], 300)
        self.assertTrue(data["senders"][0]["active"])
        self.assertNotIn("relay", data)
        self.assertEqual([c.args[0] for c in session.get.call_args_list],
                         ["https://api.brevo.com/v3/account", "https://api.brevo.com/v3/senders"])
        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])
        session.post.assert_not_called()
        client.close()
        session.close.assert_called_once()

    def test_no_arbitrary_endpoint(self):
        session = Mock()
        with self.assertRaises(BrevoError):
            BrevoClient("test-key", session)._get("/smtp/email")
        session.get.assert_not_called()

    def test_errors_do_not_include_key(self):
        for code in (301, 401, 403, 429, 500):
            session = Mock()
            session.get.return_value = response(code, {"message": "secret-key"})
            with self.assertRaises(BrevoError) as caught:
                BrevoClient("secret-key", session).inspect()
            self.assertNotIn("secret-key", str(caught.exception))
        session = Mock()
        session.get.side_effect = requests.ConnectionError("secret-key")
        with self.assertRaises(BrevoError) as caught:
            BrevoClient("secret-key", session).inspect()
        self.assertNotIn("secret-key", str(caught.exception))

    def test_missing_key(self):
        with self.assertRaises(BrevoError):
            BrevoClient("   ")
