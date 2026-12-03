import sqlite3
import json
import unittest
from pbradar.local_crm_email import local_email_index,emails_for,queue_known_addresses
from pbradar.mailhunt import init_schema,save_address,record_permission,suppress
from pbradar.mailhunt_workflow import init_workflow

class LocalCRMEmailTests(unittest.TestCase):
    def test_local_matching_and_queue(self):
        with sqlite3.connect(":memory:") as con:
            init_schema(con)
            init_workflow(con)
            self.assertEqual(emails_for({"phone":"+380501234567","name":"Company"},local_email_index(con)),[])
            con.execute("CREATE TABLE mh_crm_clients(payload TEXT)")
            for email in ("yes@example.com","no@example.com","blocked@example.com"):
                con.execute("INSERT INTO mh_crm_clients VALUES(?)",(json.dumps({"email":email,"company":"Company","phones":["+380501234567"]}),))
                save_address(con,email)
            for email in ("yes@example.com","blocked@example.com"):
                record_permission(con,email,"marketing_opt_in","Documented opt-in")
            suppress(con,"blocked@example.com","Unsubscribed")
            index=local_email_index(con)
            addresses=emails_for({"phone":"+380501234567","name":" company "},index)
            self.assertEqual(len(addresses),3)
            self.assertEqual(emails_for({"phone":"+380501234567","name":"Other"},index),[])
            self.assertEqual(queue_known_addresses(con,addresses),1)
            self.assertEqual(queue_known_addresses(con,addresses),0)
            self.assertEqual(con.execute("SELECT email FROM mh_work_email").fetchall(),[("yes@example.com",)])
