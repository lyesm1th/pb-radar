"""Persistent test-only delivery audit. Never records credentials."""
import uuid
from .mailhunt import now, normalize_email


def init_testlog(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS mh_self_tests (
        operation_id TEXT PRIMARY KEY, sender TEXT NOT NULL, recipient TEXT NOT NULL,
        status TEXT NOT NULL, message_id TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS mh_self_test_events (
        operation_id TEXT NOT NULL, event TEXT NOT NULL, event_date TEXT NOT NULL,
        PRIMARY KEY(operation_id,event,event_date)
    );
    """)


def reserve_test(con,sender,recipient):
    sender,recipient = normalize_email(sender),normalize_email(recipient)
    con.execute("BEGIN IMMEDIATE")
    try:
        if con.execute("SELECT 1 FROM mh_self_tests WHERE status IN ('pending','unknown') LIMIT 1").fetchone():
            raise ValueError("Є тест із невідомим результатом. Спочатку перевірте журнал Brevo.")
        operation_id = str(uuid.uuid4())
        con.execute("INSERT INTO mh_self_tests VALUES(?,?,?,'pending','',?,?)",
                    (operation_id,sender,recipient,now(),now()))
        con.commit()
        return operation_id
    except Exception:
        con.rollback()
        raise


def finish_test(con,operation_id,message_id=""):
    con.execute("UPDATE mh_self_tests SET status=?,message_id=?,updated_at=? WHERE operation_id=? AND status='pending'",
                ("accepted" if message_id else "unknown",message_id,now(),operation_id))


def resolve_unknown(con,operation_id):
    con.execute("UPDATE mh_self_tests SET status='reviewed',updated_at=? WHERE operation_id=? AND status IN ('pending','unknown')",
                (now(),operation_id))


def record_events(con,operation_id,events):
    if not con.execute("SELECT 1 FROM mh_self_tests WHERE operation_id=? AND status='accepted'",(operation_id,)).fetchone():
        raise ValueError("Немає підтвердженого тесту")
    con.executemany("INSERT OR IGNORE INTO mh_self_test_events VALUES(?,?,?)",
                    [(operation_id,e["event"],e["date"]) for e in events if e["event"]])
