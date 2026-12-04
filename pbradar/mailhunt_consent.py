"""Consent is recorded only after a person confirms the actual evidence."""
from .mailhunt import normalize_email,save_address,record_permission,now
from .mailhunt_workflow import add_work

def confirm_newsletter(con,email,company,source,method,evidence):
    email=normalize_email(email)
    if method not in ("phone","written","own","manual") or not evidence.strip():
        raise ValueError("Вкажіть джерело фактичної згоди")
    if con.execute("SELECT 1 FROM mh_suppression WHERE email=?",(email,)).fetchone():
        raise ValueError("Адреса у стоп-листі. Відписка зберігається.")
    labels={"phone":"Згода на новини під час дзвінка","written":"Згода на новини у письмовому записі","own":"Власна скринька, дозвіл власника на тест","manual":"Фактичну згоду підтвердив оператор"}
    address=save_address(con,email,company,source)
    record_permission(con,address,"marketing_opt_in",f"{labels[method]} | {now()} | {evidence.strip()}")
    add_work(con,[address])
    return address
