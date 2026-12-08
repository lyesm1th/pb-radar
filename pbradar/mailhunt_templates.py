"""Local template library and subscription status. No outbound operations."""
import sqlite3
from .mailhunt import TEMPLATES, normalize_email, now, suppress

DEFAULT_KEYS={"Перше знайомство — після погодження":"introduction","Забудовники":"developers","Промислові підприємства":"industry","Архітектори":"architects"}


def init_templates(con):
    con.execute("""CREATE TABLE IF NOT EXISTS mh_templates (
        id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, subject TEXT NOT NULL,
        body TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS mh_draft_templates (
        draft_id INTEGER PRIMARY KEY, template_id TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS mh_template_delivery (
        email TEXT COLLATE NOCASE NOT NULL, template_id TEXT NOT NULL,
        draft_id INTEGER NOT NULL, status TEXT NOT NULL, updated_at TEXT NOT NULL,
        PRIMARY KEY(email,template_id))""")
    for name,key in DEFAULT_KEYS.items():
        subject,body=TEMPLATES[name]
        con.execute("INSERT OR IGNORE INTO mh_templates VALUES(?,?,?,?,?)",
                    (key,name,subject,body,now()))

    from .mailhunt_blocks import encode_blocks
    brand=encode_blocks([
        {"type":"heading","text":"Рішення для вашого проєкту","color":"#252a32"},
        {"type":"text","text":"Добрий день!\n\nПропонуємо ознайомитися з рішеннями WIŚNIOWSKI для житлових і промислових об’єктів. Допоможемо з підбором, монтажем та сервісом.","color":"#394150"},
        {"type":"button","text":"Переглянути рішення","url":"https://wisniowski.pl.ua/","color":"#b62938","align":"left"},
        {"type":"divider"},
        {"type":"text","text":"З повагою,\nКоманда POLSKI BRAMY","color":"#525966"}])
    con.execute("INSERT OR IGNORE INTO mh_templates VALUES(?,?,?,?,?)",
                ("brand-html-v1","POLSKI BRAMY — універсальний HTML","Рішення WIŚNIOWSKI для вашого проєкту",brand,now()))


def templates(con):
    return [dict(id=r[0],name=r[1],subject=r[2],body=r[3])
            for r in con.execute("SELECT id,name,subject,body FROM mh_templates WHERE id NOT LIKE 'compose:%' ORDER BY name")]


def save_template(con, key, name, subject, body):
    import uuid
    name,subject,body=name.strip(),subject.strip(),body.strip()
    if not all((name,subject,body)) or "\n" in subject or "\r" in subject:
        raise ValueError("Заповніть назву, тему та текст")
    key=key or uuid.uuid4().hex
    con.execute("""INSERT INTO mh_templates VALUES(?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET name=excluded.name,subject=excluded.subject,
        body=excluded.body,updated_at=excluded.updated_at""",(key,name,subject,body,now()))
    return key


def link_draft(con,draft_id,key):
    if key:
        if not con.execute("SELECT 1 FROM mh_templates WHERE id=?",(key,)).fetchone():
            raise ValueError("Шаблон не знайдено")
        con.execute("INSERT INTO mh_draft_templates VALUES(?,?)",(draft_id,key))


def reserve_template(con,draft_id,email,repeat_previous=None):
    row=con.execute("SELECT template_id FROM mh_draft_templates WHERE draft_id=?",(draft_id,)).fetchone()
    if not row:
        return
    if repeat_previous is not None:
        changed=con.execute("""UPDATE mh_template_delivery SET draft_id=?,status='pending',updated_at=?
            WHERE email=? AND template_id=? AND draft_id=? AND status='accepted'""",
            (draft_id,now(),normalize_email(email),row[0],repeat_previous)).rowcount
        if changed!=1: raise ValueError("Історія відправлення змінилася")
        return
    try:
        con.execute("INSERT INTO mh_template_delivery VALUES(?,?,?,'pending',?)",
                    (normalize_email(email),row[0],draft_id,now()))
    except sqlite3.IntegrityError:
        raise ValueError("Цей шаблон уже передавався цій адресі; перевірте історію") from None


def finish_template(con,draft_id,status):
    if status not in ("accepted","unknown"):
        raise ValueError("Некоректний статус")
    con.execute("UPDATE mh_template_delivery SET status=?,updated_at=? WHERE draft_id=?",
                (status,now(),draft_id))


def feedback_rows(con):
    rows=con.execute("""SELECT a.email,a.company,a.basis,a.evidence,
        s.reason, (SELECT COUNT(*) FROM mh_gmail_individual g
        WHERE g.recipient=a.email COLLATE NOCASE AND g.status='accepted'),
        (SELECT COUNT(*) FROM mh_gmail_individual g
        WHERE g.recipient=a.email AND g.status IN ('pending','unknown'))
        FROM mh_addresses a LEFT JOIN mh_suppression s ON s.email=a.email
        UNION ALL SELECT s.email,'','','',s.reason,0,0 FROM mh_suppression s
        WHERE NOT EXISTS(SELECT 1 FROM mh_addresses a WHERE a.email=s.email)
        ORDER BY 1""").fetchall()
    return [dict(email=r[0],company=r[1],status=("Стоп-лист" if r[4] is not None else
        "Погоджені" if r[2]=="marketing_opt_in" and r[3] else
        "Запит на матеріали" if r[2]=="requested_reply" and r[3] else "Очікують згоди"),
        reason=r[4] or "",accepted=r[5],uncertain=r[6]) for r in rows]


def record_optout(con,email,evidence):
    # Store even when the address has not yet been imported.
    suppress(con,normalize_email(email),evidence)
