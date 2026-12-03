import sqlite3
import unittest
from unittest.mock import Mock

from pbradar.mailhunt import init_schema,save_address,record_permission,suppress
from pbradar.mailhunt_campaigns import init_campaigns,save_campaign,get_campaign,save_details
from pbradar.mailhunt_marketing import (marketing_payload,init_exports,reserve_export,
    finish_export,create_remote_draft,campaign_report)
from pbradar.mailhunt_brevo import BrevoError


class MarketingTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(":memory:")
        init_schema(self.con)
        init_campaigns(self.con)
        init_exports(self.con)
        self.email=save_address(self.con,"optin@example.com")
        record_permission(self.con,self.email,"marketing_opt_in","consent record")
        self.cid,_=save_campaign(self.con,"Plan","Subject","Hello <script> {{ contact.EMAIL }}")
        save_details(self.con,self.cid,"Plan","Subject","Hello <script> {{ contact.EMAIL }}","Website","https://wisniowski.pl.ua/")
        self.item=get_campaign(self.con,self.cid)
        self.payload=marketing_payload(self.item,"sender@example.com","reply@example.com","Company, Ukraine")
        self.con.commit()

    def tearDown(self):
        self.con.close()

    def test_content(self):
        self.assertIn("{{ unsubscribe }}",self.payload["htmlContent"])
        self.assertIn("&lt;script&gt;",self.payload["htmlContent"])
        self.assertNotIn("{{ contact.EMAIL }}",self.payload["htmlContent"])
        self.assertNotIn("recipients",self.payload)
        self.assertNotIn("scheduledAt",self.payload)

    def test_reservation_and_duplicate(self):
        eid=reserve_export(self.con,self.cid,self.payload,self.item)
        with self.assertRaises(ValueError):
            reserve_export(self.con,self.cid,self.payload,self.item)
        finish_export(self.con,eid,123)
        self.con.commit()
        with self.assertRaises(ValueError):
            reserve_export(self.con,self.cid,self.payload,self.item)

    def test_suppressed_audience_cannot_export(self):
        suppress(self.con,self.email,"unsubscribe")
        self.con.commit()
        with self.assertRaises(ValueError):
            reserve_export(self.con,self.cid,self.payload,self.item)

    def test_provider_only_draft(self):
        api=Mock()
        api._session.post.return_value=Mock(status_code=201)
        api._session.post.return_value.json.return_value={"id":123}
        self.assertEqual(create_remote_draft(api,self.payload),123)
        self.assertEqual(api._session.post.call_args.args[0],"https://api.brevo.com/v3/emailCampaigns")
        with self.assertRaises(ValueError):
            create_remote_draft(api,dict(self.payload,scheduledAt="2026-12-04T10:00:00Z"))
        self.assertEqual(api._session.post.call_count,1)

    def test_report_missing_metrics_not_zero(self):
        api=Mock()
        api._session.get.return_value=Mock(status_code=200)
        api._session.get.return_value.json.return_value={"id":123,"status":"sent","statistics":{"globalStats":{"sent":10,"delivered":9}}}
        data=campaign_report(api,123)
        self.assertEqual(data["delivered"],9)
        self.assertIsNone(data["complaints"])
        with self.assertRaises(BrevoError):
            campaign_report(api,124)
