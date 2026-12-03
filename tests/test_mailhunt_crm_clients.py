import sqlite3
import unittest
from unittest.mock import Mock
from pbradar.mailhunt_crm_clients import init_clients,collect_clients,save_snapshot,read_clients

class CRMClientTests(unittest.TestCase):
    def test_directory_and_history(self):
        api=Mock()
        api.portal="crm.example.com"
        api.profile.return_value={"ID":7}
        def rows(method,**kw):
            if method=="crm.status.list": return [{"STATUS_ID":"NEW","NAME":"Новий"}]
            if method=="crm.company.list": return [{"ID":12,"ASSIGNED_BY_ID":7,"TITLE":"Test Co","EMAIL":[{"VALUE":"info@example.com"}],"PHONE":[{"VALUE":"+380671234567"}],"LAST_COMMUNICATION_TIME":"2026-01-01T00:00:00"}]
            if method=="crm.contact.list": return [{"ID":13,"ASSIGNED_BY_ID":7,"NAME":"Test","LAST_NAME":"Contact","COMPANY_ID":12,"EMAIL":[{"VALUE":"person@example.com"}]}]
            return [{"ID":14,"ASSIGNED_BY_ID":8,"TITLE":"Other","EMAIL":[{"VALUE":"other@example.com"}]}]
        api.rows.side_effect=rows
        def call(method,**kw):
            if method=="user.get": return [{"ID":7,"NAME":"Manager"}]
            if method=="crm.activity.list": return []
            raise AssertionError(method)
        api.call.side_effect=call
        data=collect_clients(api)
        self.assertEqual(len(data),2)
        with sqlite3.connect(":memory:") as con:
            init_clients(con)
            save_snapshot(con,api.portal,data)
            self.assertEqual(len(read_clients(con)),1)
            self.assertEqual(len(read_clients(con,"Test Co",False)),2)
            self.assertEqual(read_clients(con)[0]["owner"],"Manager")
            self.assertEqual(read_clients(con,"person@",False)[0]["company"],"Test Co")
            self.assertEqual(con.execute("SELECT name FROM sqlite_master WHERE name='mh_addresses'").fetchall(),[])
            save_snapshot(con,api.portal,data)
            self.assertEqual(len(read_clients(con,contacted_only=False)),2)
