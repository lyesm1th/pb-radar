import sqlite3
import unittest

from pbradar.mailhunt import init_schema, save_address, record_permission, suppress
from pbradar.mailhunt_campaigns import (init_campaigns, save_campaign, get_campaign,
                                       save_details, preview_html, readiness)


class CampaignEditorTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        init_schema(self.con)
        init_campaigns(self.con)
        self.email = save_address(self.con, "customer@example.com", "Example")
        record_permission(self.con, self.email, "marketing_opt_in", "confirmed")
        self.cid, _ = save_campaign(self.con, "Plan", "Title", "Body")

    def tearDown(self):
        self.con.close()

    def test_edit_and_schedule(self):
        save_details(self.con,self.cid,"Updated","Subject","Text","Catalogue",
                     "https://wisniowski.pl.ua/","2026-12-10T10:00+02:00")
        item = get_campaign(self.con,self.cid)
        self.assertEqual(item["scheduled_utc"],"2026-12-10T08:00:00+00:00")
        self.assertEqual(item["name"],"Updated")
        before = readiness(self.con,self.cid,"2026-12-10T07:59:59+00:00")
        after = readiness(self.con,self.cid,"2026-12-10T08:00:00+00:00")
        self.assertFalse(before["due"])
        self.assertTrue(after["due"])
        self.assertFalse(after["delivery_enabled"])
        suppress(self.con,self.email,"unsubscribe")
        self.assertEqual(readiness(self.con,self.cid)["eligible"],0)

    def test_reject_unsafe_link_and_naive_time(self):
        for url in ("http://wisniowski.pl.ua/", "https://evil.example/", "https://wisniowski.pl.ua@evil.example/"):
            with self.assertRaises(ValueError):
                save_details(self.con,self.cid,"Plan","Subject","Body","Click",url)
        with self.assertRaises(ValueError):
            save_details(self.con,self.cid,"Plan","Subject","Body",scheduled="2026-12-10T10:00")

    def test_preview_escapes_markup(self):
        save_details(self.con,self.cid,"Plan","<script>","<img src=x>\nHello","<b>",
                     "https://wisniowski.pl.ua/")
        html = preview_html(get_campaign(self.con,self.cid))
        self.assertNotIn("<script>",html)
        self.assertNotIn("<img",html)
        self.assertIn("&lt;script&gt;",html)
        self.assertIn("Не для відправлення",html)

    def test_existing_plan_without_details(self):
        item = get_campaign(self.con,self.cid)
        self.assertEqual(item["scheduled_utc"],"")
        self.assertFalse(readiness(self.con,self.cid)["due"])
