import hashlib
import json
from .mailhunt import now
from .mailhunt_attachments import signature,save_files,read_files,validate

def composer_key(con,subject,body,files,template_id=None):
    subject=subject.strip()
    body=body.strip()
    if not subject or not body or "\r" in subject or "\n" in subject:
        raise ValueError("Вкажіть тему та текст листа")
    validate(files)
    from .mailhunt_blocks import check_images
    check_images(body,files)
    if template_id:
        row=con.execute("SELECT subject,body FROM mh_templates WHERE id=?",(template_id,)).fetchone()
        if row and tuple(row)==(subject,body) and signature(read_files(con,"template",template_id))==signature(files):
            return template_id
    digest=hashlib.sha256(json.dumps([subject,body,signature(files)],ensure_ascii=False).encode()).hexdigest()
    key="compose:"+digest
    con.execute("INSERT OR IGNORE INTO mh_templates VALUES(?,?,?,?,?)",(key,"Лист "+digest,subject,body,now()))
    save_files(con,"template",key,files)
    return key
