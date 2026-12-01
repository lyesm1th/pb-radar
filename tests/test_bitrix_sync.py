import datetime as dt
import tempfile
import unittest
from pathlib import Path

from pbradar.bitrix_sync import SyncError, TODO_TITLE, apply, fingerprint, normalize_webhook, proposal
from pbradar.core import connect_db, read_work_contacts, save_contact, save_work_result, set_work_selected


def sample(**extra):
    return dict({"phone": "+380671234567", "name": "ТОВ Будова", "status": "Зацікавило",
                 "contact_result": "Запросили КП", "next_contact_date": "2027-01-12"}, **extra)


class FakeAPI:
    def __init__(self):
        self.ids = {"LEAD": [12], "CONTACT": [], "COMPANY": []}
        self.lead = {"ID": 12, "STATUS_SEMANTIC_ID": "P", "STATUS_ID": "NEW",
                     "COMPANY_TITLE": "", "TITLE": "Вихідний дзвінок", "ASSIGNED_BY_ID": "8"}
        self.comments = []
        self.activities = []
        self.writes = []

    def duplicates(self, phone, kind):
        return self.ids[kind]

    def rows(self, method, **params):
        if method == "crm.timeline.comment.list":
            return iter(self.comments)
        if method == "crm.activity.list":
            return iter(self.activities)
        raise AssertionError(method)

    def call(self, method, **params):
        if method == "crm.lead.get":
            return self.lead.copy()
        self.writes.append((method, params))
        if method == "crm.lead.update":
            self.lead.update(params["fields"])
            return True
        if method == "crm.lead.add":
            self.ids["LEAD"] = [12]
            self.lead.update(params["fields"])
            return 12
        if method == "crm.timeline.comment.add":
            self.comments.append(params["fields"])
            return 42
        if method == "crm.activity.todo.add":
            self.activities.append({"ID": 19, "SUBJECT": TODO_TITLE, "COMPLETED": "N"})
            return {"id": 19}
        if method == "crm.activity.todo.update":
            return {"id": 19}
        raise AssertionError(method)


class BitrixTests(unittest.TestCase):
    def test_webhook_validation(self):
        self.assertEqual(normalize_webhook("https://example.invalid/rest/12/secret"), "https://example.invalid/rest/12/secret/")
        for url in ("http://example.invalid/rest/1/key/", "https://example.invalid/rest/1/key/profile",
                    "https://example.invalid/rest/1/key/?q=x"):
            with self.assertRaises(SyncError):
                normalize_webhook(url)

    def test_existing_lead_receives_fields_comment_and_followup(self):
        api = FakeAPI()
        row = sample()
        plan = proposal(api, row, "7")
        self.assertEqual(api.writes, [])
        self.assertEqual(apply(api, row, "7", plan), 12)
        update = api.writes[0][1]["fields"]
        self.assertEqual(update["COMPANY_TITLE"], row["name"])
        self.assertEqual(update["TITLE"], row["name"])
        self.assertEqual(update["ASSIGNED_BY_ID"], 7)
        self.assertIn("Запросили КП", api.comments[0]["COMMENT"])
        self.assertEqual(api.writes[-1][1]["responsibleId"], 7)
        self.assertTrue(api.writes[-1][1]["deadline"].startswith("2027-01-12T18:00:00"))
        self.assertNotIn("crm.lead.add", [m for m, _ in api.writes])

    def test_retry_does_not_duplicate_comment_or_active_followup(self):
        api = FakeAPI()
        row = sample()
        for _ in range(2):
            apply(api, row, "7", proposal(api, row, "7"))
        methods = [m for m, _ in api.writes]
        self.assertEqual(methods.count("crm.timeline.comment.add"), 1)
        self.assertEqual(methods.count("crm.activity.todo.add"), 1)
        self.assertEqual(methods.count("crm.activity.todo.update"), 1)

    def test_invalid_multiple_closed_and_other_company_are_skipped(self):
        api = FakeAPI()
        self.assertEqual(proposal(api, sample(crm_invalid=1), "7")["action"], "skip")
        self.assertEqual(proposal(api, sample(status="Не працюють"), "7")["action"], "skip")
        api.ids["LEAD"] = [12, 13]
        self.assertEqual(proposal(api, sample(), "7")["action"], "skip")
        api.ids["LEAD"] = [12]
        api.lead["STATUS_SEMANTIC_ID"] = "F"
        self.assertEqual(proposal(api, sample(), "7")["action"], "skip")
        api.lead["STATUS_SEMANTIC_ID"] = "P"
        api.lead["COMPANY_TITLE"] = "Інша компанія"
        self.assertEqual(proposal(api, sample(), "7")["action"], "skip")
        self.assertEqual(api.writes, [])

    def test_new_lead_needs_explicit_allow_and_no_other_entity(self):
        api = FakeAPI()
        api.ids["LEAD"] = []
        self.assertEqual(proposal(api, sample(), "7")["action"], "skip")
        api.ids["CONTACT"] = [9]
        self.assertEqual(proposal(api, sample(), "7", True)["action"], "skip")
        api.ids["CONTACT"] = []
        guarded = []
        plan = proposal(api, sample(), "7", True)
        self.assertEqual(plan["action"], "create")
        apply(api, sample(), "7", plan, True, lambda: guarded.append(True))
        self.assertEqual(guarded, [True])
        self.assertEqual(api.writes[0][0], "crm.lead.add")

    def test_stale_preview_never_writes(self):
        api = FakeAPI()
        plan = proposal(api, sample(), "7")
        api.lead["ASSIGNED_BY_ID"] = "99"
        with self.assertRaises(SyncError):
            apply(api, sample(), "7", plan)
        self.assertEqual(api.writes, [])

    def test_fingerprint_changes_with_followup_or_account(self):
        row = sample()
        digest = fingerprint(row, "example.invalid", "7")
        self.assertNotEqual(digest, fingerprint(sample(next_contact_date=""), "example.invalid", "7"))
        self.assertNotEqual(digest, fingerprint(row, "example.invalid", "8"))

    def test_local_draft_survives_reopening_and_unchecking(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "db.sqlite3"
            phone = sample()["phone"]
            with connect_db(path) as con:
                save_contact(con, "ТОВ Будова", "Забудовники", "Львівська", phone)
                set_work_selected(con, phone, True)
                save_work_result(con, phone, "Зацікавило", "КП", dt.date.today().isoformat(),
                                 next_contact_date="2027-01-12", crm_invalid=False)
            with connect_db(path) as con:
                row = read_work_contacts(con)[0]
                self.assertEqual(row["next_contact_date"], "2027-01-12")
                self.assertEqual(row["crm_ready"], 1)
                save_work_result(con, phone, "Невалідний лід", "Не працюють",
                                 next_contact_date="", crm_invalid=True)
                row = read_work_contacts(con)[0]
                self.assertTrue(row["crm_invalid"])
                self.assertEqual(row["next_contact_date"], "")
