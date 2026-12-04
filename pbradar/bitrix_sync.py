"""Opt-in, previewed Bitrix24 synchronization. Never log a webhook URL."""
from __future__ import annotations

import base64
import ctypes
import datetime as dt
import hashlib
import json
import re
import sys
import time
from urllib.parse import urlsplit

import requests

INVALID = {"Номер недійсний", "Не контактувати", "Не працюють", "Невалідний лід"}
TODO_TITLE = "[LeadHunt] Повторний контакт"
LEGACY_TODO_TITLE = "[PB-Radar] Повторний контакт"


class SyncError(Exception):
    pass


def normalize_webhook(value):
    parts = urlsplit(value.strip())
    if (parts.scheme != "https" or not parts.hostname or parts.username
            or parts.password or parts.query or parts.fragment
            or not re.fullmatch(r"/rest/\d+/[A-Za-z0-9_-]+/?", parts.path)):
        raise SyncError("Вставте базовий HTTPS URL вхідного вебхука без назви методу.")
    return value.strip().rstrip("/") + "/"


def _dpapi(data, decrypt=False):
    if sys.platform != "win32":
        raise SyncError("Захищене зберігання ключа доступне у Windows.")

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("data", ctypes.POINTER(ctypes.c_ubyte))]

    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    incoming = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    outgoing = Blob()
    fn = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not fn(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing)):
        raise SyncError("Не вдалося відкрити захищене сховище Windows.")
    try:
        return ctypes.string_at(outgoing.data, outgoing.size)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_void_p
        free(ctypes.cast(outgoing.data, ctypes.c_void_p))


def seal(url):
    return base64.b64encode(_dpapi(normalize_webhook(url).encode())).decode()


def unseal(value):
    try:
        return normalize_webhook(_dpapi(base64.b64decode(value, validate=True), True).decode())
    except (ValueError, UnicodeError):
        raise SyncError("Налаштуйте підключення заново.") from None


class Bitrix:
    def __init__(self, url):
        self.url = normalize_webhook(url)
        self.portal = urlsplit(self.url).netloc.lower()
        self.session = requests.Session()
        self._last_request = 0.0

    def _request(self, method, params):
        try:
            time.sleep(max(0.0, 0.55 - (time.monotonic() - self._last_request)))
            self._last_request = time.monotonic()
            response = self.session.post(self.url + method + ".json", json=params,
                                         timeout=(5, 20), allow_redirects=False)
            data = response.json()
            if response.status_code != 200 or not isinstance(data, dict) or data.get("error") or "result" not in data:
                code = str(data.get("error", "")) if isinstance(data, dict) else ""
                code = code if re.fullmatch(r"[A-Za-z0-9_]{1,80}", code) else "API_ERROR"
                description = str(data.get("error_description", "")).strip().casefold() if isinstance(data, dict) else ""
                if description.rstrip(".") in ("access denied", "доступ запрещен", "доступ запрещён", "доступ заборонено"):
                    code = "ACCESS_DENIED"
                raise SyncError(f"{method}: {code} (HTTP {response.status_code})")
            return data
        except (requests.RequestException, ValueError):
            raise SyncError(f"{method}: немає підтвердженої відповіді. Перевірте CRM перед повтором.") from None

    def call(self, method, **params):
        return self._request(method, params)["result"]

    def rows(self, method, **params):
        start = 0
        for _ in range(200):
            data = self._request(method, dict(params, start=start))
            if not isinstance(data["result"], list):
                raise SyncError(f"{method}: неочікувана структура списку")
            yield from data["result"]
            if "next" not in data:
                return
            new = int(data["next"])
            if new <= start:
                break
            start = new
        raise SyncError(f"{method}: список неповний")

    def profile(self):
        data = self.call("profile")
        if not isinstance(data, dict) or not str(data.get("ID", "")).isdigit():
            raise SyncError("Не вдалося визначити користувача вебхука.")
        return data

    def duplicates(self, phone, kind):
        data = self.call("crm.duplicate.findbycomm", entity_type=kind, type="PHONE", values=[phone])
        if data == []:
            return []
        if not isinstance(data, dict) or not isinstance(data.get(kind, []), list):
            raise SyncError("Неочікуваний результат пошуку дублікатів.")
        return sorted(set(int(x) for x in data.get(kind, [])))


def employee_label(api, owner, cache):
    owner = str(owner or "")
    if not owner.isdigit():
        return "Невідомо"
    if owner not in cache:
        try:
            people = api.call("user.get", filter={"ID": int(owner)})
            person = next((p for p in people if str(p.get("ID")) == owner), {})
            label = " ".join(str(person.get(k) or "").strip() for k in ("NAME", "LAST_NAME")).strip()
            cache[owner] = label or f"ID {owner}"
        except (SyncError, TypeError, AttributeError):
            cache[owner] = f"ID {owner}"
    return cache[owner]


def lookup_phone(api, phone, manager, cache=None):
    """Read-only lookup. A positive match survives later read errors.
    'new' means not found among records visible to this API identity.
    CRM communication timestamps are not proof of a successful conversation.
    """
    cache = {} if cache is None else cache
    matches, errors = [], []
    for kind in ("LEAD", "CONTACT", "COMPANY"):
        try:
            ids = api.duplicates(phone, kind)
        except (SyncError, ValueError, TypeError):
            errors.append(kind)
            continue
        for item_id in ids:
            item = {"kind": kind, "id": item_id, "owner": "", "manager": "Невідомо",
                    "title": "", "stage": "", "last": "", "readable": False}
            try:
                row = api.call(f"crm.{kind.lower()}.get", id=item_id)
                if not isinstance(row, dict) or str(row.get("ID")) != str(item_id):
                    raise SyncError("Некоректна картка CRM")
                owner = str(row.get("ASSIGNED_BY_ID") or "")
                item.update(owner=owner, manager=employee_label(api, owner, cache),
                            title=str(row.get("TITLE") or row.get("COMPANY_TITLE")
                                      or row.get("NAME") or ""),
                            stage=str(row.get("STATUS_ID") or ""), readable=True,
                            semantic=str(row.get("STATUS_SEMANTIC_ID") or ""),
                            fields={key: str(row.get(field) or "") for key, field in CRM_FIELDS.items()})
                raw = row.get("LAST_COMMUNICATION_TIME")
                if not raw:
                    # Legacy CRM getters may omit communication time.
                    # A completed call/email activity is evidence of a logged
                    # communication, not of a successful answered call.
                    try:
                        data = api.call("crm.activity.list",
                                        order={"START_TIME": "DESC", "ID": "DESC"},
                                        filter={"OWNER_TYPE_ID": {"LEAD": 1, "CONTACT": 3, "COMPANY": 4}[kind],
                                                "OWNER_ID": item_id, "COMPLETED": "Y", "TYPE_ID": [2, 4]},
                                        select=["ID", "START_TIME", "TYPE_ID", "COMPLETED"])
                        if isinstance(data, list) and data:
                            event = data[0]
                            if str(event.get("TYPE_ID")) in ("2", "4") and event.get("COMPLETED") == "Y":
                                raw = event.get("START_TIME")
                    except (SyncError, TypeError, AttributeError):
                        pass
                if isinstance(raw, str) and raw:
                    try:
                        item["last"] = dt.datetime.fromisoformat(raw.replace("Z", "+00:00")).isoformat()
                    except ValueError:
                        # Some REST versions return a non-ISO portal-local format.
                        if re.fullmatch(r"\d{1,4}[./-]\d{1,2}[./-]\d{1,4} .{3,20}", raw):
                            item["last"] = raw
            except (SyncError, ValueError, TypeError):
                errors.append(f"{kind} #{item_id}")
            matches.append(item)
    if matches:
        state = "existing"
    elif errors:
        state = "unknown"
    else:
        state = "new"
    return {"state": state, "matches": matches, "partial": bool(errors),
            "mine": bool(matches) and not errors and all(m["owner"] == str(manager) for m in matches)}


CRM_FIELDS = {"crm_title": "TITLE", "crm_company": "COMPANY_TITLE",
              "crm_first_name": "NAME", "crm_last_name": "LAST_NAME", "crm_post": "POST"}


def lead_stages(api):
    return {str(r["STATUS_ID"]): str(r.get("NAME") or r["STATUS_ID"])
            for r in api.rows("crm.status.list", filter={"ENTITY_ID": "STATUS"}, order={"SORT": "ASC"})
            if r.get("STATUS_ID")}


def editable_leads(result):
    return [m for m in result.get("matches", []) if m["kind"] == "LEAD" and m.get("readable")]


def choose_lead(result, preferred=""):
    leads = editable_leads(result)
    if preferred:
        return next((m for m in leads if str(m["id"]) == str(preferred)), None)
    if len(leads) == 1 and not result.get("partial") and leads[0].get("semantic") == "P":
        return leads[0]
    return None


def default_lead_title(company, draft="", existing=""):
    """Keep explicit drafts and meaningful CRM titles; replace blank/telephony defaults."""
    if str(draft or "").strip():
        return str(draft).strip()
    title = str(existing or "").strip()
    if title and not re.match(r"^(вхідний|вихідний|incoming|outgoing) (дзвінок|call)(\s|$|:)", title, re.I):
        return title
    return str(company or "").strip()


def draft_fields(values, original):
    return {key: value if value.strip() != original.get(key, "").strip() else ""
            for key, value in values.items()}


def target_manager(row, portal, default):
    target = str(row.get("crm_target_manager") or "")
    if target:
        if row.get("crm_target_portal") != portal or not target.isdigit() or int(target) <= 0:
            raise SyncError("Перевиберіть відповідального: інший портал або некоректний ID.")
        return target
    return str(default)


def explicit_fields(row):
    fields = {field: str(row.get(key) or "").strip() for key, field in CRM_FIELDS.items()
              if str(row.get(key) or "").strip()}
    if row.get("crm_stage"):
        fields["STATUS_ID"] = str(row["crm_stage"])
    return fields


def fingerprint(row, portal, manager):
    keys = ("phone", "name", "category", "region", "website", "source_url", "status",
            "contact_result", "last_contact_date", "next_contact_date", "crm_invalid")
    payload = [portal, manager, [row.get(k) for k in keys]]
    extra = explicit_fields(row)
    if extra or row.get("crm_target_manager"):
        payload.append([extra, row.get("crm_target_manager"), row.get("crm_target_portal")])
    if row.get("crm_selected_lead"):
        payload.append([row["crm_selected_lead"], row.get("crm_selected_portal")])
    return hashlib.sha256(json.dumps(payload,
                                     ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def invalid(row):
    return bool(row.get("crm_invalid")) or row["status"] in INVALID


def proposal(api, row, manager, allow_create=False):
    """Read-only plan; ambiguous results are never written automatically."""
    if invalid(row):
        return {"action": "skip", "reason": "Невалідний / не контактувати; CRM без змін"}
    if row["status"] == "Не опрацьований" and not row.get("contact_result") and not (
            explicit_fields(row) or row.get("crm_target_manager")):
        return {"action": "skip", "reason": "Немає результату контакту або змінених полів CRM"}
    ids = api.duplicates(row["phone"], "LEAD")
    selected = str(row.get("crm_selected_lead") or "")
    if selected:
        if (row.get("crm_selected_portal") != getattr(api, "portal", None)
                or not selected.isdigit() or int(selected) not in ids):
            return {"action": "skip", "reason": "Вибраний лід більше не підтверджений за номером або порталом"}
        ids = [int(selected)]
    elif len(ids) > 1:
        return {"action": "skip", "reason": "Кілька лідів з номером: оберіть потрібну картку"}
    if not ids:
        if row.get("crm_stage") and row["crm_stage"] not in lead_stages(api):
            return {"action":"skip","reason":"Обрана стадія CRM більше недоступна"}
        if api.duplicates(row["phone"], "CONTACT") or api.duplicates(row["phone"], "COMPANY"):
            return {"action": "skip", "reason": "Є контакт/компанія CRM; потрібна ручна прив'язка"}
        return {"action": "create", "reason": "Створити новий лід"} if allow_create else {
            "action": "skip", "reason": "Лід не знайдено; створення вимкнене"}
    lead = api.call("crm.lead.get", id=ids[0])
    if not isinstance(lead, dict) or str(lead.get("ID")) != str(ids[0]) or lead.get("STATUS_SEMANTIC_ID") != "P":
        return {"action": "skip", "reason": "Лід закритий або статус не підтверджено"}
    name = str(lead.get("COMPANY_TITLE") or "").strip()
    company_names = {row["name"].strip().casefold(), str(row.get("crm_company") or "").strip().casefold()}
    if not selected and name and name.casefold() not in company_names:
        return {"action": "skip", "reason": "Інша назва компанії в CRM: " + name}
    old = str(lead.get("ASSIGNED_BY_ID") or "")
    if not old.isdigit():
        return {"action": "skip", "reason": "Не вдалося перевірити відповідального"}
    if row.get("crm_stage") and row["crm_stage"] not in lead_stages(api):
        return {"action": "skip", "reason": "Обрана стадія CRM більше недоступна"}
    previous = {field: str(lead.get(field) or "") for field in explicit_fields(row)}
    conflicts = [field for field, value in explicit_fields(row).items()
                 if previous[field].strip() and previous[field].strip() != value]
    return {"action": "update", "selected": bool(selected), "id": ids[0], "owner": old, "company": name,
            "title": str(lead.get("TITLE") or ""), "status": lead.get("STATUS_ID"),
            "previous": previous, "conflicts": conflicts,
            "reason": f"Лід #{ids[0]} · відповідальний {old} → {manager}"}


def note_text(row, manager):
    """Only manager-authored text belongs in a timeline comment."""
    return str(row.get("contact_result") or "").strip()


def comment_matches(comment, note):
    text = str(comment or "").replace("\r\n", "\n").strip()
    normalized = note.replace("\r\n", "\n").strip()
    if text == normalized:
        return True
    # Recognize old PB-Radar comments without editing or deleting them.
    if not text.startswith("PB-Radar — результат контакту\n"):
        return False
    match = re.search(r"(?:^|\n)Коментар: (.*?)\n(?:Наступний контакт: [^\n]*\n)?PB-Radar:[0-9a-f]{24}$",
                      text, flags=re.S)
    return bool(match and match.group(1).strip() == normalized)


def positive_id(value):
    if isinstance(value, bool) or not str(value).isdigit() or int(value) <= 0:
        raise SyncError("Не підтверджено ідентифікатор запису CRM.")
    return int(value)


def apply(api, row, manager, approved, allow_create=False, before_create=None):
    """Re-read the CRM before writes; never trust a stale preview."""
    fresh = proposal(api, row, manager, allow_create)
    if fresh != approved or fresh["action"] == "skip":
        raise SyncError("Дані змінилися після перегляду; виконайте SYNC ще раз.")
    fields = {"ASSIGNED_BY_ID": int(manager)}
    if fresh["action"] == "create":
        fields.update(TITLE=row["name"], COMPANY_TITLE=row["name"],
                      PHONE=[{"VALUE": row["phone"], "VALUE_TYPE": "WORK"}])
        fields.update(explicit_fields(row))
        if before_create is not None:
            before_create()
        lead_id = positive_id(api.call("crm.lead.add", fields=fields))
    else:
        lead_id = fresh["id"]
        if not fresh["selected"] and not fresh["company"]:
            fields["COMPANY_TITLE"] = row["name"]
        # A generic telephony title can be replaced, but meaningful titles stay intact.
        title = fresh["title"].strip().casefold()
        if not fresh["selected"] and (not title or re.match(r"^(вхідний|вихідний|incoming|outgoing) (дзвінок|call)(\s|$|:)", title)):
            fields["TITLE"] = row["name"]
        fields.update({key: value for key, value in explicit_fields(row).items()
                       if fresh["previous"].get(key) != value})
        if fresh["owner"] == str(manager):
            fields.pop("ASSIGNED_BY_ID")
    note = note_text(row, manager)
    needs_comment = False
    if note:
        try:
            comments = list(api.rows("crm.timeline.comment.list", filter={"ENTITY_ID": lead_id, "ENTITY_TYPE": "lead"},
                                select=["ID", "COMMENT"]))
        except SyncError as exc:
            raise SyncError(f"Лід #{lead_id}: не вдалося прочитати таймлайн. Перевірте права користувача вебхука на цей лід. Поля наявного ліда цією спробою не змінено. {exc}") from None
        needs_comment = not any(comment_matches(c.get("COMMENT", ""), note) for c in comments)
    # Keep recognizing active reminders from older installations; update in place.
    activities_by_id = {}
    for subject in (TODO_TITLE, LEGACY_TODO_TITLE):
        for activity in api.rows("crm.activity.list",
                                 filter={"OWNER_TYPE_ID": 1, "OWNER_ID": lead_id,
                                         "COMPLETED": "N", "SUBJECT": subject},
                                 select=["ID", "SUBJECT", "RESPONSIBLE_ID", "DEADLINE", "COMPLETED"]):
            if activity.get("SUBJECT") == subject and activity.get("COMPLETED") == "N":
                activities_by_id[str(activity["ID"])] = activity
    activities = list(activities_by_id.values())
    if len(activities) > 1:
        raise SyncError(f"Лід #{lead_id}: кілька нагадувань LeadHunt; перевірте вручну.")
    followup = row.get("next_contact_date")
    if not followup and activities:
        raise SyncError(f"Лід #{lead_id}: раніше запланований контакт не видалено; перевірте його в CRM.")
    if needs_comment:
        positive_id(api.call("crm.timeline.comment.add", fields={"ENTITY_ID": lead_id, "ENTITY_TYPE": "lead", "COMMENT": note}))
    if followup:
        # Date-only UI; use the workstation's local timezone and end of workday.
        deadline = dt.datetime.combine(dt.date.fromisoformat(followup), dt.time(18)).astimezone().isoformat()
        params = dict(ownerTypeId=1, ownerId=lead_id, deadline=deadline, title=TODO_TITLE,
                      responsibleId=int(manager), description="Повторний контакт із LeadHunt", pingOffsets=[0])
        if activities:
            result = api.call("crm.activity.todo.update", id=int(activities[0]["ID"]), **params)
        else:
            result = api.call("crm.activity.todo.add", **params)
        if not isinstance(result, dict):
            raise SyncError("Не підтверджено запис нагадування.")
        positive_id(result.get("id"))
    # Reassignment can remove the webhook user's access. Write fields and owner last.
    if fresh["action"] == "update" and fields:
        if api.call("crm.lead.update", id=lead_id, fields=fields) is not True:
            raise SyncError(f"Лід #{lead_id}: коментар / нагадування могли бути записані; оновлення полів не підтверджено.")
    return lead_id
