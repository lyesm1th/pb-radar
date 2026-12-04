import datetime as dt
import tempfile
import unittest
from pathlib import Path

from pbradar.bitrix_sync import SyncError, TODO_TITLE, LEGACY_TODO_TITLE, apply, fingerprint, lookup_phone, normalize_webhook, proposal, target_manager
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
        update = next(p["fields"] for m,p in api.writes if m=="crm.lead.update")
        self.assertEqual(update["COMPANY_TITLE"], row["name"])
        self.assertEqual(update["TITLE"], row["name"])
        self.assertEqual(update["ASSIGNED_BY_ID"], 7)
        self.assertEqual("Запросили КП", api.comments[0]["COMMENT"])
        self.assertEqual(next(p["responsibleId"] for m,p in api.writes if m=="crm.activity.todo.add"), 7)
        self.assertTrue(next(p["deadline"] for m,p in api.writes if m=="crm.activity.todo.add").startswith("2027-01-12T18:00:00"))
        self.assertNotIn("crm.lead.add", [m for m, _ in api.writes])

    def test_timeline_denial_does_not_mutate_existing_lead(self):
        class Denied(FakeAPI):
            def rows(self, method, **params):
                if method == "crm.timeline.comment.list":
                    raise SyncError("ACCESS_DENIED")
                return super().rows(method, **params)
        api = Denied()
        row = sample()
        with self.assertRaisesRegex(SyncError, "Лід #12"):
            apply(api, row, "7", proposal(api, row, "7"))
        self.assertEqual(api.writes, [])

    def test_reassignment_is_last(self):
        api = FakeAPI()
        row = sample()
        apply(api, row, "7", proposal(api, row, "7"))
        self.assertEqual([m for m, _ in api.writes],
                         ["crm.timeline.comment.add", "crm.activity.todo.add", "crm.lead.update"])

    def test_retry_does_not_duplicate_comment_or_active_followup(self):
        api = FakeAPI()
        row = sample()
        for _ in range(2):
            apply(api, row, "7", proposal(api, row, "7"))
        methods = [m for m, _ in api.writes]
        self.assertEqual(methods.count("crm.timeline.comment.add"), 1)
        self.assertEqual(methods.count("crm.activity.todo.add"), 1)
        self.assertEqual(methods.count("crm.activity.todo.update"), 1)

    def test_legacy_reminder_is_updated_in_place_with_new_brand(self):
        api = FakeAPI()
        api.activities = [{"ID": 19, "SUBJECT": LEGACY_TODO_TITLE, "COMPLETED": "N"}]
        row = sample()
        apply(api, row, "7", proposal(api, row, "7"))
        methods = [m for m, _ in api.writes]
        self.assertNotIn("crm.activity.todo.add", methods)
        update = next(params for m, params in api.writes if m == "crm.activity.todo.update")
        self.assertEqual(update["id"], 19)
        self.assertEqual(update["title"], "[LeadHunt] Повторний контакт")
        self.assertEqual(update["description"], "Повторний контакт із LeadHunt")

    def test_only_manager_text_and_blank_notes(self):
        api = FakeAPI()
        row = sample(contact_result="  Перший рядок\nДругий рядок  ", category="Не додавати",
                     region="Львівська", website="https://example.invalid")
        apply(api, row, "7", proposal(api, row, "7"))
        self.assertEqual(api.comments[0]["COMMENT"], "Перший рядок\nДругий рядок")
        row = sample(contact_result="   ")
        apply(api, row, "7", proposal(api, row, "7"))
        self.assertEqual(len(api.comments), 1)

    def test_legacy_comment_not_duplicated_after_upgrade(self):
        api = FakeAPI()
        api.comments.append({"COMMENT": "PB-Radar — результат контакту\nКомпанія: ТОВ Будова\n"
                             "Коментар: Запросили КП\nНаступний контакт: 2027-01-12\n"
                             "PB-Radar:1234567890abcdef12345678"})
        row = sample()
        apply(api, row, "7", proposal(api, row, "7"))
        self.assertEqual(len(api.comments), 1)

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

    def test_explicit_identity_and_manager(self):
        api = FakeAPI()
        row = sample(crm_title="Проєкт готелю", crm_company="ТОВ Будова",
                     crm_first_name="Олена", crm_last_name="Тест", crm_post="Архітектор",
                     crm_target_manager="9", crm_target_portal="example.invalid")
        target = target_manager(row, "example.invalid", "7")
        self.assertEqual(target, "9")
        with self.assertRaises(SyncError):
            target_manager(row, "other.invalid", "7")
        plan = proposal(api, row, target)
        self.assertIn("TITLE", plan["conflicts"])
        apply(api, row, target, plan)
        fields = next(p["fields"] for m,p in api.writes if m=="crm.lead.update")
        self.assertEqual(fields["ASSIGNED_BY_ID"], 9)
        self.assertEqual(fields["TITLE"], "Проєкт готелю")
        self.assertEqual(fields["NAME"], "Олена")
        self.assertEqual(fields["LAST_NAME"], "Тест")
        self.assertEqual(fields["POST"], "Архітектор")
        self.assertEqual(next(p["responsibleId"] for m,p in api.writes if m=="crm.activity.todo.add"), 9)

    def test_empty_fields_do_not_clear_crm(self):
        api = FakeAPI()
        api.lead.update(NAME="Іван", TITLE="Проєкт")
        row = sample(crm_first_name="", crm_title="")
        apply(api, row, "7", proposal(api, row, "7"))
        self.assertEqual(api.lead["NAME"], "Іван")
        self.assertEqual(api.lead["TITLE"], "Проєкт")

    def test_lead_details_persist_in_local_database(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "db.sqlite3"
            phone = sample()["phone"]
            details = {"crm_title": "Проєкт", "crm_company": "ТОВ Будова",
                       "crm_first_name": "Олена", "crm_last_name": "Тест",
                       "crm_post": "Архітектор", "crm_target_manager": "9",
                       "crm_target_portal": "example.invalid"}
            with connect_db(path) as con:
                save_contact(con, "ТОВ Будова", "Забудовники", "Львівська", phone)
                set_work_selected(con, phone, True)
                save_work_result(con, phone, "Зацікавило", "КП", crm_details=details)
            with connect_db(path) as con:
                row = read_work_contacts(con)[0]
                for k, v in details.items():
                    self.assertEqual(row[k], v)
                self.assertEqual(row["crm_ready"], 1)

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


class ReadOnlyLookupAPI:
    def __init__(self):
        self.ids = {"LEAD": [], "CONTACT": [], "COMPANY": []}
        self.error_kinds = set()
        self.fail_cards = set()
        self.cards = {}
        self.user_reads = 0

    def duplicates(self, phone, kind):
        if kind in self.error_kinds:
            raise SyncError("Access denied")
        return self.ids[kind]

    def call(self, method, **params):
        if method == "user.get":
            self.user_reads += 1
            return [{"ID": str(params["filter"]["ID"]), "NAME": "Олена", "LAST_NAME": "Тест"}]
        if method == "crm.activity.list":
            return []
        if method in ("crm.lead.get", "crm.contact.get", "crm.company.get"):
            key = (method.split(".")[1].upper(), params["id"])
            if key in self.fail_cards:
                raise SyncError("Access denied")
            return self.cards[key]
        raise AssertionError("Unexpected write or method: " + method)


class LookupTests(unittest.TestCase):
    def test_green_only_after_all_three_queries_succeed(self):
        api = ReadOnlyLookupAPI()
        self.assertEqual(lookup_phone(api, sample()["phone"], 7)["state"], "new")
        api.error_kinds.add("CONTACT")
        self.assertEqual(lookup_phone(api, sample()["phone"], 7)["state"], "unknown")

    def test_existing_contacts_show_owner_and_communication(self):
        api = ReadOnlyLookupAPI()
        api.ids["LEAD"] = [12]
        api.ids["CONTACT"] = [13]
        for kind, id_ in (("LEAD", 12), ("CONTACT", 13)):
            api.cards[(kind, id_)] = {"ID": id_, "ASSIGNED_BY_ID": 7, "TITLE": "Тест",
                                     "LAST_COMMUNICATION_TIME": "2026-11-20T11:00:00+02:00"}
        result = lookup_phone(api, sample()["phone"], 7)
        self.assertEqual(result["state"], "existing")
        self.assertTrue(result["mine"])
        self.assertEqual(len(result["matches"]), 2)
        self.assertEqual(result["matches"][0]["manager"], "Олена Тест")
        self.assertEqual(result["matches"][0]["last"], "2026-11-20T11:00:00+02:00")
        self.assertEqual(api.user_reads, 1)

    def test_positive_match_stays_red_if_card_is_unreadable(self):
        api = ReadOnlyLookupAPI()
        api.ids["COMPANY"] = [8]
        api.fail_cards.add(("COMPANY", 8))
        result = lookup_phone(api, sample()["phone"], 7)
        self.assertEqual(result["state"], "existing")
        self.assertTrue(result["partial"])
        self.assertFalse(result["mine"])
        self.assertEqual(result["matches"][0]["id"], 8)

    def test_prefill_fields_from_exact_phone(self):
        from pbradar.bitrix_sync import choose_lead, draft_fields
        api = ReadOnlyLookupAPI()
        api.ids["LEAD"] = [12]
        api.cards[("LEAD", 12)] = {"ID":12,"TITLE":"CRM title","COMPANY_TITLE":"CRM company",
                                   "NAME":"Олена","LAST_NAME":"Тест","POST":"Директор",
                                   "STATUS_ID":"IN_PROCESS","STATUS_SEMANTIC_ID":"P","ASSIGNED_BY_ID":8}
        result = lookup_phone(api,sample()["phone"],7)
        item = choose_lead(result)
        self.assertEqual(item["fields"]["crm_first_name"],"Олена")
        self.assertEqual(item["stage"],"IN_PROCESS")
        self.assertEqual(item["owner"],"8")
        self.assertEqual(draft_fields({"crm_title":"CRM title","crm_first_name":"Іван"},item["fields"]),
                         {"crm_title":"","crm_first_name":"Іван"})
        api.ids["LEAD"]=[12,13]
        api.cards[("LEAD",13)]={**api.cards[("LEAD",12)],"ID":13}
        result=lookup_phone(api,sample()["phone"],7)
        self.assertIsNone(choose_lead(result))
        self.assertEqual(choose_lead(result,"13")["id"],13)

    def test_explicit_lead_binding_is_rechecked(self):
        api=FakeAPI()
        api.portal="example.invalid"
        api.ids["LEAD"]=[12,13]
        api.lead["COMPANY_TITLE"]="Existing CRM company"
        row=sample(crm_selected_lead="12",crm_selected_portal=api.portal,crm_first_name="Іван")
        plan=proposal(api,row,"8")
        self.assertEqual(plan["id"],12)
        apply(api,row,"8",plan)
        fields=next(p["fields"] for m,p in api.writes if m=="crm.lead.update")
        self.assertEqual(fields,{"NAME":"Іван"})
        api.ids["LEAD"]=[13]
        self.assertEqual(proposal(api,row,"8")["action"],"skip")

    def test_stage_update_requires_known_portal_stage(self):
        class StageAPI(FakeAPI):
            portal = "example.invalid"
            def rows(self, method, **params):
                if method == "crm.status.list":
                    return iter([{"STATUS_ID":"IN_PROCESS","NAME":"В роботі"}])
                return super().rows(method, **params)
        api=StageAPI()
        row=sample(crm_selected_lead="12",crm_selected_portal=api.portal,
                   crm_stage="IN_PROCESS",status="Не опрацьований",contact_result="")
        plan=proposal(api,row,"8")
        self.assertIn("STATUS_ID",plan["conflicts"])
        apply(api,row,"8",plan)
        self.assertEqual(api.lead["STATUS_ID"],"IN_PROCESS")
        self.assertEqual(proposal(api,{**row,"crm_stage":"UNKNOWN"},"8")["action"],"skip")

    def test_foreign_manager_is_not_marked_mine(self):
        api = ReadOnlyLookupAPI()
        api.ids["LEAD"] = [12]
        api.cards[("LEAD", 12)] = {"ID": 12, "ASSIGNED_BY_ID": 8}
        result = lookup_phone(api, sample()["phone"], 7)
        self.assertEqual(result["state"], "existing")
        self.assertFalse(result["mine"])
        self.assertEqual(result["matches"][0]["owner"], "8")
