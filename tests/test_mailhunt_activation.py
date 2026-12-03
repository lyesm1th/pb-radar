import io
import sqlite3
import unittest
from unittest.mock import Mock
from datetime import datetime,timezone,timedelta

from pbradar.mailhunt import init_schema,save_address,record_permission,suppress,eligible
from pbradar.mailhunt_campaigns import init_campaigns,save_campaign,save_details,get_campaign
from pbradar.mailhunt_testlog import init_testlog,reserve_test,finish_test,record_events
from pbradar.mailhunt_activation import init_activation,approved_addresses,schedule_campaign,cancel_campaign
from pbradar.mailhunt_import import consent_csv_rows,import_consents
from pbradar.mailhunt_brevo import BrevoError
from pbradar.mailhunt_provider_lists import init_lists,stage_list,verify_staged_list


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(":memory:")
        init_schema(self.con)
        init_campaigns(self.con)
        init_testlog(self.con)
        init_activation(self.con)
        self.address=save_address(self.con,"customer@example.com")
        record_permission(self.con,self.address,"marketing_opt_in","confirmed")
        self.cid,_=save_campaign(self.con,"Plan","Title","Text")
        self.sender="sender@example.net"
        self.owner="owner@example.net"
        future=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()
        save_details(self.con,self.cid,"Plan","Title","Text",scheduled=future)
        self.con.commit()
        op=reserve_test(self.con,self.sender,self.owner)
        finish_test(self.con,op,"test-id")
        record_events(self.con,op,[{"event":"delivered","date":"today"}])
        self.con.commit()
        self.api=Mock()
        self.api.test_target.return_value=self.owner
        self.api.suppression_snapshot.return_value={}
        self.api._session.get.return_value=Mock(status_code=200)
        self.api._session.get.return_value.json.return_value={"contacts":[{"email":self.address,"emailBlacklisted":False}],"count":1}
        self.api._session.post.return_value=Mock(status_code=201)
        self.api._session.post.return_value.json.return_value={"id":45}
        self.item=get_campaign(self.con,self.cid)
        self.audience=approved_addresses(self.con,self.cid)

    def tearDown(self):
        self.con.close()

    def schedule(self):
        return schedule_campaign(self.con,self.cid,self.api,1,self.sender,self.owner,
                                 "Company, Ukraine",self.item,self.audience)

    def test_native_schedule_once(self):
        self.assertEqual(self.schedule(),45)
        payload=self.api._session.post.call_args.kwargs["json"]
        self.assertEqual(payload["recipients"],{"listIds":[1]})
        self.assertEqual(payload["scheduledAt"],self.item["scheduled_utc"])
        self.assertIn("{{ unsubscribe }}",payload["htmlContent"])
        with self.assertRaises(ValueError):
            self.schedule()
        self.assertEqual(self.api._session.post.call_count,1)

    def test_changed_audience_and_provider_block(self):
        self.api.suppression_snapshot.return_value={self.address:"blocked"}
        with self.assertRaises(ValueError):
            self.schedule()
        self.api.suppression_snapshot.return_value={}
        self.api._session.get.return_value.json.return_value={"contacts":[{"email":"other@example.com","emailBlacklisted":False}],"count":1}
        with self.assertRaises(ValueError):
            self.schedule()
        self.api._session.post.assert_not_called()

    def test_unknown_is_not_retried(self):
        self.api._session.post.return_value.status_code=500
        with self.assertRaises(BrevoError):
            self.schedule()
        with self.assertRaises(ValueError):
            self.schedule()
        self.assertEqual(self.api._session.post.call_count,1)

    def test_missing_test_blocks(self):
        self.con.execute("DELETE FROM mh_self_test_events")
        self.con.commit()
        with self.assertRaises(ValueError):
            self.schedule()
        self.api._session.post.assert_not_called()

    def test_consent_import_preserves_optout(self):
        other=save_address(self.con,"other@example.com")
        suppress(self.con,self.address,"unsubscribed")
        rows=consent_csv_rows(io.StringIO("email,consent,evidence\ncustomer@example.com,marketing_opt_in,proof\nother@example.com,marketing_opt_in,proof\nnew@example.com,marketing_opt_in,proof\n"))
        result=import_consents(self.con,rows)
        self.assertEqual(result["confirmed"],1)
        self.assertEqual(result["blocked"],1)
        self.assertEqual(result["missing"],1)
        self.assertFalse(eligible(self.con,self.address,marketing=True))
        self.assertTrue(eligible(self.con,other,marketing=True))


    def test_cancel_known_campaign(self):
        self.schedule()
        self.api._session.put.return_value=Mock(status_code=204)
        self.assertEqual(cancel_campaign(self.con,self.api,self.cid),45)
        self.assertEqual(self.api._session.put.call_args.kwargs["json"],{"status":"cancel"})
        with self.assertRaises(ValueError):
            self.schedule()

    def test_stage_list_and_no_attribute_updates(self):
        init_lists(self.con)
        first=Mock(status_code=201)
        first.json.return_value={"id":7}
        second=Mock(status_code=202)
        second.json.return_value={"processId":8}
        self.api._session.post.side_effect=[first,second]
        self.assertEqual(stage_list(self.con,self.api,self.cid,3,self.audience),(7,8))
        payload=self.api._session.post.call_args.kwargs["json"]
        self.assertEqual(payload["jsonBody"],[{"email":self.address}])
        self.assertIs(payload["updateExistingContacts"],False)
        self.assertNotIn("emailBlacklist",payload)
        self.assertEqual(verify_staged_list(self.con,self.api,self.cid),7)
        with self.assertRaises(ValueError):
            stage_list(self.con,self.api,self.cid,3,self.audience)
        self.assertEqual(self.api._session.post.call_count,2)
