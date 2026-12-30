#!/usr/bin/env python3
"""Use migrated data in the upstream instance. This changes it: run `./ctl migrate` afterwards."""

import sqlite3
import sys

import seed

ROOT = seed.ROOT
seed.BASE = seed.UPSTREAM
db = sqlite3.connect(f"file:{ROOT}/upstream/data/meerkat.db?mode=ro", uri=True)
one = lambda sql, *a: db.execute(sql, a).fetchone()
api = seed.Client()
api.call("POST", "/login", {"identifier": "demo", "password": seed.PASSWORD})
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print("ok  " if ok else "FAIL", name, detail)


cid, org = one("SELECT id, organization FROM contacts WHERE user_id = 1 AND deleted_at IS NOT NULL AND organization <> '' LIMIT 1")
api.call("POST", f"/trash/contacts/{cid}/restore")
jobs = api.call("GET", f"/contacts/{cid}/employment-history")["employment_history"]
check("restored contact shows its job", [j["organization"] for j in jobs] == [org], org)

cid = one("SELECT contact_id FROM images WHERE user_id = 1 AND contact_id IS NOT NULL GROUP BY contact_id HAVING COUNT(*) > 30")[0]
image = one("SELECT id FROM images WHERE contact_id = ? AND avatar = '' AND file LIKE '%.webp'", cid)[0]
api.call("PUT", f"/contacts/{cid}/profile_image", {"image_id": image, "crop": {"x": 0.1, "y": 0.1, "width": 0.5}})
picture = api.call("GET", f"/contacts/{cid}/profile_picture")
check("profile picture from a migrated WebP image", picture[:2] == b"\xff\xd8", f"{len(picture)} bytes")

note, count = one("SELECT note_id, COUNT(*) FROM images WHERE user_id = 1 AND note_id IS NOT NULL GROUP BY note_id HAVING COUNT(*) BETWEEN 2 AND 5 LIMIT 1")
added = api.call("POST", f"/notes/{note}/images", files={"image": ("n.jpg", seed.scene("new"), "image/jpeg")})
ids = api.call("GET", f"/notes/{note}")["image_ids"]
check("add a picture to a migrated note", len(ids) == count + 1, f"{count} -> {len(ids)}")
api.call("PUT", f"/notes/{note}/images", {"image_ids": ids[::-1]})
check("reorder", api.call("GET", f"/notes/{note}")["image_ids"] == ids[::-1])
api.call("DELETE", f"/images/{ids[0]}")
check("delete a migrated picture", ids[0] not in api.call("GET", f"/notes/{note}")["image_ids"])

rid = one("SELECT r.id FROM reminders r JOIN contacts c ON c.id = r.contact_id WHERE r.user_id = 1 AND r.recurrence = 'monthly' AND r.deleted_at IS NULL AND c.deleted_at IS NULL LIMIT 1")[0]
old = api.call("GET", f"/reminders/{rid}")
old = old.get("reminder", old)["remind_at"]
api.call("POST", f"/reminders/{rid}/complete")
new = api.call("GET", f"/reminders/{rid}")
check("complete a reminder", new.get("reminder", new)["remind_at"] > old)

api.call("POST", "/contacts", {"firstname": "Webhook", "lastname": "Test"})
import time
time.sleep(8)
log = ROOT / "upstream/sink/webhooks.jsonl"
check("webhook arrives", "Webhook" in log.read_text().splitlines()[-1])

ben = seed.Client()
answer = ben.call("POST", "/login", {"identifier": "ben", "password": seed.PASSWORD})
check("ben signs in with the password alone (two-factor is gone)", ben.call("GET", "/users/me")["username"] == "ben")
sys.exit(0 if all(results) else 1)
