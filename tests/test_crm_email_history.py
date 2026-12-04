import sqlite3
import unittest
from unittest.mock import Mock
from pbradar.mailhunt_crm_clients import collect_clients,init_clients,save_snapshot,read_clients
from pbradar.mailhunt import init_schema,record_permission,eligible,suppress
from pbradar.mailhunt_workflow import init_workflow,import_crm_contacts,work_rows

class CRMEmailHistory(unittest.TestCase):
    def test_historical_email_and_scoped_sync(self):
        api=Mock(portal="crm.example.com")
        api.profile.return_value={"ID":7}
        api.call.return_value=[]
        def rows(method,**params):
            if method=="crm.lead.list":
                return [{"ID":"1","ASSIGNED_BY_ID":"7","TITLE":"Old client","EMAIL":[{"VALUE":"info@example.com"},{"VALUE":"office@example.com"}],"LAST_COMMUNICATION_TIME":"2022-01-01"},
                        {"ID":"2","ASSIGNED_BY_ID":"8","TITLE":"Other","EMAIL":[{"VALUE":"other@example.com"}],"LAST_COMMUNICATION_TIME":"2022-01-01"}]
            if method=="crm.activity.list":
                return [{"ID":"11","OWNER_ID":"1","OWNER_TYPE_ID":"1","TYPE_ID":"4","DIRECTION":"2","COMPLETED":"Y","START_TIME":"2022-02-01","COMMUNICATIONS":[{"TYPE":"EMAIL","VALUE":"info@example.com"}]},
                        {"ID":"12","OWNER_ID":"1","OWNER_TYPE_ID":"1","TYPE_ID":"2","DIRECTION":"2","COMPLETED":"Y","START_TIME":"2023-01-01","COMMUNICATIONS":[{"TYPE":"EMAIL","VALUE":"office@example.com"}]}]
            return []
        api.rows.side_effect=rows
        data=collect_clients(api,False)
        with sqlite3.connect(":memory:") as con:
            init_schema(con);init_clients(con);init_workflow(con)
            save_snapshot(con,api.portal,data)
            import_crm_contacts(con,data)
            self.assertEqual(len(work_rows(con)),3)
            h={r["email"]:r["last_email"] for r in work_rows(con)}
            self.assertEqual(h["info@example.com"],"2022-02-01")
            self.assertEqual(h["office@example.com"],"")
            self.assertFalse(eligible(con,"info@example.com",marketing=True))
            record_permission(con,"info@example.com","marketing_opt_in","CRM consent note")
            suppress(con,"office@example.com","Opted out")
            mine=collect_clients(api,True)
            save_snapshot(con,api.portal,mine,mine=True,manager=7)
            import_crm_contacts(con,mine)
            self.assertEqual(len(read_clients(con,contacted_only=False)),3)
            self.assertTrue(eligible(con,"info@example.com",marketing=True))
            self.assertFalse(eligible(con,"office@example.com",marketing=True))
