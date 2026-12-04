import sqlite3
import unittest
from pbradar.mailhunt import init_schema,save_address,record_permission,save_draft,suppress
from pbradar.mailhunt_templates import init_templates,link_draft,reserve_template,finish_template
from pbradar.mailhunt_workflow import init_workflow,add_work,review_batch

class RepeatTests(unittest.TestCase):
    def test_repeat_only_exact_confirmed_address(self):
        with sqlite3.connect(":memory:") as con:
            init_schema(con);init_templates(con);init_workflow(con)
            ids={}
            for email in ("one@example.com","two@example.com"):
                save_address(con,email)
                record_permission(con,email,"marketing_opt_in","Test consent")
                add_work(con,[email])
                draft=save_draft(con,email,"Test","Body")
                link_draft(con,draft,"introduction")
                reserve_template(con,draft,email)
                finish_template(con,draft,"accepted")
                ids[email]=draft
            a,b=ids
            self.assertEqual(review_batch(con,[a,b],"introduction")["ready"],[])
            review=review_batch(con,[a,b],"introduction",{a:ids[a]})
            self.assertEqual(review["ready"],[a])
            self.assertEqual(review["repeat_approved"],{a:ids[a]})
            new=save_draft(con,a,"Test","Body")
            link_draft(con,new,"introduction")
            reserve_template(con,new,a,ids[a])
            self.assertEqual(review_batch(con,[a],"introduction",{a:ids[a]})["ready"],[])
            finish_template(con,new,"accepted")
            self.assertEqual(review_batch(con,[a],"introduction",{a:ids[a]})["ready"],[])
            suppress(con,b,"Unsubscribe")
            self.assertEqual(review_batch(con,[b],"introduction",{b:ids[b]})["ready"],[])
