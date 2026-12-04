"""User-selected history removal from UI; retain audit, consent and suppression."""
from .mailhunt import now,eligible

def init_history_reset(con):
    con.execute("""CREATE TABLE IF NOT EXISTS mh_history_hidden (
        draft_id INTEGER PRIMARY KEY, hidden_at TEXT NOT NULL)""")

def hide_history(con,drafts):
    init_history_reset(con)
    count=0
    for draft in set(int(x) for x in drafts):
        row=con.execute("SELECT recipient,status FROM mh_gmail_individual WHERE draft_id=?",(draft,)).fetchone()
        if not row or row[1]!="accepted":
            continue
        changed=con.execute("INSERT OR IGNORE INTO mh_history_hidden VALUES(?,?)",(draft,now())).rowcount
        if not changed: continue
        # Only a confirmed historical send can be explicitly reopened. Never
        # unlock a newer or uncertain transmission or change consent/stop-list.
        if eligible(con,row[0],marketing=True):
            con.execute("DELETE FROM mh_template_delivery WHERE draft_id=? AND status='accepted'",(draft,))
        count+=1
    return count
