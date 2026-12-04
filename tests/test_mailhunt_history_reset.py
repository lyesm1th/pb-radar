import sqlite3
import unittest
from pbradar.mailhunt import init_schema,save_address,record_permission,save_draft,suppress
from pbradar.mailhunt_gmail import init_individual_log
from pbradar.mailhunt_templates import init_templates,link_draft,reserve_template,finish_template
from pbradar.mailhunt_workflow import init_workflow,add_work,review_batch
from pbradar.mailhunt_history_reset import hide_history

class HistoryResetTests(unittest.TestCase):
    def test_reset_only_selected_accepted_send(self):
        with sqlite3.connect(":memory:") as con:
            init_schema(con);init_individual_log(con);init_templates(con);init_workflow(con)
            ids=[]
            for address,status in [("one@example.com","accepted"),("two@example.com","unknown"),("three@example.com","accepted")]:
                save_address(con,address)
                record_permission(con,address,"marketing_opt_in","Test consent")
                add_work(con,[address])
                draft=save_draft(con,address,"Test","Body")
                ids.append(draft)
                link_draft(con,draft,"introduction")
                reserve_template(con,draft,address)
                finish_template(con,draft,status)
                con.execute("INSERT INTO mh_gmail_individual VALUES(?,?,?,?,?,?)",(draft,"sender@example.com",address,status,"mid"+str(draft),"2026-12-04"))
            suppress(con,"three@example.com","Unsubscribe")
            self.assertEqual(hide_history(con,ids),2)
            self.assertEqual(hide_history(con,ids),0)
            result=review_batch(con,["one@example.com","two@example.com","three@example.com"],"introduction")
            self.assertEqual(result["ready"],["one@example.com"])
            self.assertEqual(con.execute("SELECT COUNT(*) FROM mh_gmail_individual").fetchone()[0],3)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM mh_template_delivery").fetchone()[0],2)
