import sqlite3
import unittest
from unittest.mock import Mock
from pbradar.mailhunt_gmail import init_individual_log
from pbradar.mailhunt_replies import init_replies,sync_replies,reply_rows

class ReplyTests(unittest.TestCase):
    def test_existing_thread_only(self):
        with sqlite3.connect(":memory:") as con:
            init_individual_log(con)
            init_replies(con)
            con.execute("INSERT INTO mh_gmail_individual VALUES(1,'owner@example.com','client@example.com','accepted','sent1','today')")
            con.commit()
            creds=Mock()
            session=Mock()
            def get(url,**kwargs):
                r=Mock(status_code=200)
                def message(mid,from_,date,labels):
                    return {"id":mid,"internalDate":str(date),"labelIds":labels,"payload":{"headers":[{"name":"From","value":from_},{"name":"Subject","value":"Re: Materials"}]}}
                if "userinfo" in url: data={"email":"owner@example.com","email_verified":True}
                elif "/messages/" in url: data={"threadId":"thread1"}
                else: data={"messages":[message("sent1","owner@example.com",1,["SENT"]),message("r1","client@example.com",2,["INBOX"]),message("r2","other@example.com",3,["INBOX"])]}
                r.json.return_value=data
                return r
            session.get.side_effect=get
            self.assertEqual(sync_replies(con,creds,"owner@example.com",session),1)
            self.assertEqual(sync_replies(con,creds,"owner@example.com",session),0)
            self.assertEqual(len(reply_rows(con,"owner@example.com")),1)
            session.post.assert_not_called()
