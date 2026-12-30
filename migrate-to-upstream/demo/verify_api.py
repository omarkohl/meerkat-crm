#!/usr/bin/env python3
"""Compare what the two running instances show a user: API, images, calendar feed and CardDAV.

Usage: ./ctl verify
"""

import base64
import hashlib
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

import seed  # noqa: E402  (HTTP client and TOTP)

FORK, UP = seed.BASE.removesuffix("/api/v1"), seed.UPSTREAM.removesuffix("/api/v1")
SECRETS = json.loads((seed.ROOT / "fork/secrets.json").read_text())
problems = defaultdict(list)
notes = defaultdict(int)
checked = 0
revived_ids = set()


class Side:
    def __init__(self, url, user):
        self.url, self.user, self.client = url, user, seed.Client()
        body = {"identifier": user, "password": seed.PASSWORD}
        if url == FORK and user == "ben":
            body["totp_code"] = seed.totp(SECRETS["ben_totp_secret"])
        self.get("/api/v1/login", body=body, method="POST")

    def get(self, path, body=None, method="GET"):
        seed.BASE = self.url
        return self.client.call(method, path, body)

    def api(self, path):
        return self.get("/api/v1" + path)

    def pages(self, path, key):
        out, page = [], 1
        while True:
            data = self.api(f"{path}{'&' if '?' in path else '?'}page={page}&limit=100")
            out += data[key] or []
            if len(data[key] or []) < 100:
                return out
            page += 1


def same(area, what, a, b):
    global checked
    checked += 1
    if a != b:
        problems[area].append(f"{what}: {json.dumps(a, ensure_ascii=False, default=str)[:200]} -> {json.dumps(b, ensure_ascii=False, default=str)[:200]}")


def scalar(record, keys):
    return {k: record.get(k) or None for k in keys}


def by_id(rows):
    return {r.get("ID", r.get("id")): r for r in rows}


def compare_rows(area, owner, fork_rows, up_rows, keys):
    a, b = by_id(fork_rows), by_id(up_rows)
    same(area, f"{owner} ids", sorted(a), sorted(b))
    for i in sorted(a.keys() & b.keys()):
        same(area, f"{owner} #{i}", scalar(a[i], keys), scalar(b[i], keys))


CONTACT_KEYS = ("firstname lastname nickname gender emails phones addresses urls impps birthday circles custom_fields how_we_met "
                "food_preference contact_information work_information prefix middle_name suffix note archived vcard_uid UpdatedAt CreatedAt").split()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def revived(row):
    return row.get("completed") and row.get("recurrence") != "once" and not row.get("reoccur_from_completion")


def expect_upstream(path, fork_rows, up_rows):
    """Rewrite fork rows to what upstream changes on purpose; count each rewrite."""
    after = by_id(up_rows)
    for row in fork_rows:
        if path == "notes" and not row.get("content"):
            row["content"] = "Photo"
            notes["notes without text now say 'Photo'"] += 1
        if path == "reminders" and revived(row):
            new = after.get(row["ID"], {})
            if not new.get("completed") and new.get("remind_at", "") > row["remind_at"]:
                row.update(completed=False, remind_at=new["remind_at"])
                revived_ids.add(row["ID"])
    return fork_rows


def contacts(f, u):
    a, b = by_id(f.pages("/contacts", "contacts")), by_id(u.pages("/contacts", "contacts"))
    same("contact list", f"{f.user} ids", sorted(a), sorted(b))
    for i in sorted(a.keys() & b.keys()):
        x, y = f.api(f"/contacts/{i}"), u.api(f"/contacts/{i}")
        x, y = x.get("contact", x), y.get("contact", y)
        same("contact", f"#{i}", scalar(x, CONTACT_KEYS), scalar(y, CONTACT_KEYS))
        job = u.api(f"/contacts/{i}/employment-history")["employment_history"] or []
        keys = ("organization", "department", "job_title", "role")
        want = scalar(x, keys)
        same("employment", f"#{i}", [want] if any(want.values()) else [], [scalar(h, keys) for h in job])
        events = u.api(f"/contacts/{i}/life-events")["life_events"] or []
        same("anniversary", f"#{i}", [x["anniversary"]] if x.get("anniversary") else [], [e["date"] for e in events if e["type"] == "Anniversary"])
        for path, key, fields in (("notes", "notes", ("content", "date", "CreatedAt")),
                                  ("activities", "activities", ("title", "description", "location", "date", "end_date")),
                                  ("reminders", "reminders", ("message", "remind_at", "recurrence", "completed", "by_mail", "reoccur_from_completion", "email_sent")),
                                  ("relationships", "relationships", ("name", "type", "birthday", "gender", "related_contact_id")),
                                  ("incoming-relationships", "incoming_relationships", ("type", "contact_id")),
                                  ("reminder-completions", "completions", ("message", "completed_at", "reminder_id"))):
            x_rows, y_rows = f.api(f"/contacts/{i}/{path}")[key] or [], u.api(f"/contacts/{i}/{path}")[key] or []
            compare_rows(path, f"contact {i} {path}", expect_upstream(path, x_rows, y_rows), y_rows, fields)
        if x.get("photo"):
            same("profile picture", f"#{i}", sha(f.api(f"/contacts/{i}/profile_picture")), sha(u.api(f"/contacts/{i}/profile_picture")))
        gallery = u.api(f"/contacts/{i}/images")
        own = [img["id"] for img in x.get("images") or []]
        same("gallery", f"#{i} order", own, gallery["image_ids"])
        main = x.get("main_image_id") or (x.get("main_image") or {}).get("image_id")
        if main:
            same("gallery", f"#{i} profile image", main, gallery["profile_image_id"])
        shared = f.pages(f"/contacts/{i}/related_images", "images")
        same("gallery", f"#{i} from notes and activities", sorted(s["image"]["id"] for s in shared), sorted(s["image_id"] for s in gallery["shared"]))
    return len(a)


def timeline(f, u):
    seen = []
    for path, key, fields in (("/notes", "notes", ("content", "date", "contact_id")),
                              ("/activities", "activities", ("title", "description", "location", "date", "end_date"))):
        a, b = by_id(f.pages(path, key)), by_id(u.pages(path, key))
        same(key, f"{f.user} ids", sorted(a), sorted(b))
        for i in sorted(a.keys() & b.keys()):
            x, y = f.api(f"{path}/{i}"), u.api(f"{path}/{i}")
            x, y = x.get(key[:-1] if key == "notes" else "activity", x), y
            want = scalar(x, fields)
            if key == "notes" and not want["content"]:
                want["content"] = "Photo"
                notes["notes without text now say 'Photo'"] += 1
            same(key, f"#{i}", want, scalar(y, fields))
            ids = [img["id"] for img in x.get("images") or []]
            same(f"{key} images", f"#{i}", ids, y.get("image_ids") or [])
            if key == "activities":
                same("participants", f"#{i}", sorted(c["ID"] for c in x.get("contacts") or []), sorted(c["ID"] for c in y.get("contacts") or []))
            for image in ids:
                seen.append(image)
    return seen


def images(f, u, ids):
    for i in ids:
        data = u.api(f"/images/{i}")
        same("image bytes", f"#{i}", sha(f.api(f"/images/{i}/image")), sha(data))
        thumb = u.api(f"/images/{i}?thumbnail=true")
        same("image thumbnail works", f"#{i}", True, 0 < len(thumb) < len(data) and thumb[:2] == b"\xff\xd8")


def lists(f, u):
    same("circles", f.user, sorted(f.api("/contacts/circles")), sorted(u.api("/contacts/circles")))
    for path, key in (("/trash/contacts", "contacts"), ("/webhooks", "webhooks"), ("/calendars", "calendars"), ("/api-tokens", "tokens")):
        a, b = f.api(path), u.api(path)
        a = a if isinstance(a, list) else a.get(key, a.get("api_tokens"))
        b = b if isinstance(b, list) else b.get(key)
        fields = {"contacts": ("firstname", "lastname", "deleted_at"), "webhooks": ("name", "url", "events", "is_active"),
                  "calendars": ("name", "url", "username", "has_password"), "tokens": ("name", "revoked_at")}[key]
        compare_rows(path, f"{f.user} {path}", a or [], b or [], fields)
    for term in ("Müller", "anna", "Lake", "garden", "cello", "Imported", "Globex", "linkedin"):
        a, b = f.api(f"/search?q={urllib.request.quote(term)}"), u.api(f"/search?q={urllib.request.quote(term)}")
        for group in ("contacts", "notes", "activities"):
            x, y = (a.get(group) or {}).get("total"), (b.get(group) or {}).get("total")
            if term == "linkedin" and group == "contacts" and x == 0 and y:
                notes[f"search '{term}' now finds {y} contacts by social profile"] += 1
                continue
            same("search", f"{f.user} '{term}' {group}", x, y)


def events(text):
    text = re.sub(r"\r?\n[ \t]", "", text)
    out = []
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S):
        fields = dict(re.findall(r"^(UID|SUMMARY|DTSTART|RRULE)[^:\r\n]*:([^\r\n]*)", block, re.M))
        out.append(tuple(sorted(fields.items())))
    return sorted(out)


def feeds():
    for user, key in (("demo", "ics"), ("ben", "ben_ics")):
        a = urllib.request.urlopen(f"{FORK}/api/v1/ics/{SECRETS[key]}.ics").read().decode()
        b = urllib.request.urlopen(f"{UP}/ics/{SECRETS[key]}.ics").read().decode()
        a, b = events(a), events(b)
        gained = {e for e in set(b) - set(a) if any(f"reminder-{i}@meerkat-crm" == dict(e)["UID"] for i in revived_ids)}
        notes[f"calendar feed of {user}: {len(gained)} revived reminders are back"] += 1
        b = sorted(set(b) - gained)
        same("calendar feed", f"{user}: events only in the fork", sorted(set(a) - set(b))[:5], [])
        same("calendar feed", f"{user}: events only upstream", sorted(set(b) - set(a))[:5], [])
        notes[f"calendar feed of {user}: {len(a)} events"] += 1


def dav(url, auth, method, body):
    req = urllib.request.Request(url, body.encode(), {"Authorization": auth, "Depth": "1", "Content-Type": "application/xml"}, method=method)
    return ET.fromstring(urllib.request.urlopen(req, timeout=120).read())


def carddav(url, user, password):
    auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
    book = f"{url}/carddav/addressbooks/{user}/contacts/"
    listing = dav(book, auth, "PROPFIND", '<?xml version="1.0"?><propfind xmlns="DAV:"><prop><getetag/></prop></propfind>')
    hrefs = [h.text for h in listing.iter("{DAV:}href") if h.text.endswith(".vcf")]
    tree = dav(book, auth, "REPORT", '<?xml version="1.0"?><C:addressbook-multiget xmlns="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav">'
               "<prop><getetag/><C:address-data/></prop>" + "".join(f"<href>{h}</href>" for h in hrefs) + "</C:addressbook-multiget>")
    cards = {}
    for node in tree.iter("{urn:ietf:params:xml:ns:carddav}address-data"):
        lines = re.sub(r"\r?\n[ \t]", "", node.text).split("\n")
        lines = [l.strip("\r") for l in lines if l.strip()]
        uid = next(l.split(":", 1)[1] for l in lines if l.startswith("UID:"))
        cards[uid] = sorted(l for l in lines if not l.startswith(("BEGIN", "END", "PRODID", "REV", "VERSION")))
    return cards


def normalise(lines):
    """Both spellings of the same information, as one. Only upstream-only GENDER is dropped."""
    out = set()
    for line in lines:
        head, value = line.split(":", 1)
        if head.upper().endswith("X-ABLABEL"):
            head = head.upper()
        if head == "BDAY" and value.startswith("--"):
            head, value = "BDAY;X-APPLE-OMIT-YEAR=1604", "1604-" + value[2:]
        if head.startswith("IMPP;X-SERVICE-TYPE="):
            value = value.removeprefix(head.split("=", 1)[1] + ":").removeprefix("x-apple:")
        if head.startswith("X-SOCIALPROFILE"):
            head = re.sub(r";X-USER=[^;]*", "", head).upper()
        if head == "CATEGORIES":
            out |= {f"CATEGORIES:{v}" for v in re.split(r"\\?,", value)}
            continue
        out.add(f"{head}:{value}")
    return out


def carddav_server():
    # A token on upstream, the password on the fork; ben's fork login also has two-factor.
    for user, secret in (("demo", SECRETS["Phone (DAVx5)"]["token"]), ("ben", SECRETS["ben_token"]["token"])):
        a = carddav(FORK, user, seed.PASSWORD)
        b = carddav(UP, user, secret)
        same("CardDAV server", f"{user} cards", sorted(a), sorted(b))
        kinds = defaultdict(list)
        for uid in a.keys() & b.keys():
            if set(a[uid]) != set(b[uid]):
                notes[f"CardDAV cards of {user} written in a different form"] += 1
            x, y = normalise(a[uid]), normalise(b[uid])
            lost, new = x - y, {l for l in y - x if not l.startswith("GENDER:")}
            for line in new:
                if not any(l.split(":")[0] == line.split(":")[0] for l in lost):
                    kinds[("only upstream", re.split("[:;]", line)[0])].append((uid, line, []))
            for line in lost:
                kinds[("only fork", re.split("[:;]", line)[0])].append((uid, line, [l for l in new if l.split(":")[0].split(";")[0] == line.split(":")[0].split(";")[0]]))
        for (side, prop), cases in kinds.items():
            uid, line, new = cases[0]
            problems["CardDAV properties"].append(f"{user} {prop}: {len(cases)} lines changed, e.g. {uid}: {line[:100]!r} -> {str(new)[:150]}")
        notes[f"CardDAV server of {user}: {len(a)} cards"] += 1


def main():
    for user in ("demo", "ben"):
        f, u = Side(FORK, user), Side(UP, user)
        n = contacts(f, u)
        image_ids = timeline(f, u)
        for c in f.pages("/contacts", "contacts"):
            detail = f.api(f"/contacts/{c['ID']}")
            image_ids += [i["id"] for i in detail.get("contact", detail).get("images") or []]
        images(f, u, sorted(set(image_ids)))
        lists(f, u)
        notes[f"{user}: {n} contacts, {len(set(image_ids))} images"] += 1
    for name, secret in (("demo API token", SECRETS["Home script"]["token"]),):
        for url in (FORK, UP):
            urllib.request.urlopen(urllib.request.Request(url + "/api/v1/contacts?limit=1", headers={"Authorization": f"Bearer {secret}"}))
        notes[f"{name} works on both"] += 1
    feeds()
    carddav_server()
    print(f"{checked} comparisons")
    for n, count in notes.items():
        print("  note:", n, f"(x{count})" if count > 1 else "")
    for area, found in problems.items():
        print(f"PROBLEM {area}: {len(found)}")
        for line in found[:4]:
            print("    ", line)
    print(f"{sum(map(len, problems.values()))} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
