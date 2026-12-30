#!/usr/bin/env python3
"""Compare a fork data folder with its converted upstream folder, value by value.

Usage: verify_db.py FORK_DIR CONVERTED_DIR   (each holds data/meerkat.db and photos/)
Run it before the apps start again: they change the data.
"""

import hashlib
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

# Tables the conversion drops on purpose, or that only one side fills.
SKIP_TABLES = {"schema_migrations", "sessions", "audit_logs", "recovery_codes", "images", "trash_epoch"}
# Fork-only columns that upstream has no place for, on purpose.
EXPECTED_LOST = {
    "users": {"token_version", "totp_secret", "totp_enabled", "totp_last_step", "birthday_mail_sent_on"},
    "contacts": {"main_image_id", "photo_dhash"},
    "carddav_contact_links": {"purged_at"},
    "webhook_deliveries": {"locked_at"},
}
# The value moves to life_events; checked below.
EXPECTED_LOST["contacts"].add("anniversary")


SOCIAL = ("X-SOCIALPROFILE", "SOCIALPROFILE")


def without_moved(value):
    """vcard_extra without what upstream moves to fields of their own."""
    data = json.loads(value or "{}")
    for key in ("ANNIVERSARY", *SOCIAL):
        data.get("properties", {}).pop(key, None)
    return data if data.get("properties") else {}


def social_urls(value):
    props = json.loads(value or "{}").get("properties", {})
    return [p["Value"] for key in SOCIAL for p in props.get(key, [])]


def expected(table, column, row, old, new):
    """The changes upstream makes on purpose. Anything else is a problem."""
    if table == "contacts" and column == "vcard_extra" and (row["anniversary"] or social_urls(old)):
        return without_moved(old) == without_moved(new)
    if table == "notes" and column == "content":
        return old == "" and new == "Photo" and row["id"] in PICTURE_NOTES
    # Upstream 000032: a recurring reminder that completing had ended for good is active again.
    if table == "reminders" and column in ("completed", "remind_at", "updated_at"):
        return bool(row["completed"] and row["recurrence"] != "once" and not row["reoccur_from_completion"])
    return False


PICTURE_NOTES = set()


def open_db(folder):
    db = sqlite3.connect(f"file:{folder / 'data/meerkat.db'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '%fts%'")}


def columns(db, table):
    info = db.execute(f'PRAGMA table_info("{table}")').fetchall()
    return [c["name"] for c in info], [c["name"] for c in sorted(info, key=lambda c: c["pk"]) if c["pk"]]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(fork_dir, up_dir):
    fork, up = open_db(fork_dir), open_db(up_dir)
    problems, notes = [], []
    PICTURE_NOTES.update(r[0] for r in fork.execute("SELECT note_id FROM images WHERE note_id IS NOT NULL"))
    wanted = defaultdict(int)
    compared = 0

    for table in sorted(tables(fork) - SKIP_TABLES):
        if table not in tables(up):
            problems.append(f"table {table} is missing")
            continue
        fork_cols, key = columns(fork, table)
        up_cols, _ = columns(up, table)
        key = key or fork_cols
        lost = set(fork_cols) - set(up_cols) - EXPECTED_LOST.get(table, set())
        if lost:
            problems.append(f"{table}: columns gone: {sorted(lost)}")
        shared = [c for c in fork_cols if c in up_cols]
        index = {tuple(r[k] for k in key): r for r in up.execute(f'SELECT * FROM "{table}"')}
        changed = defaultdict(list)
        rows = fork.execute(f'SELECT * FROM "{table}"').fetchall()
        for row in rows:
            other = index.pop(tuple(row[k] for k in key), None)
            if other is None:
                problems.append(f"{table}: row {[row[k] for k in key]} is missing")
                continue
            for c in shared:
                compared += 1
                a, b = row[c], other[c]
                if a != b and expected(table, c, row, a, b):
                    wanted[f"{table}.{c}"] += 1
                elif a != b and not (a in (None, "") and b in (None, "")):
                    changed[c].append(([row[k] for k in key], a, b))
        for c, cases in changed.items():
            k, a, b = cases[0]
            problems.append(f"{table}.{c}: {len(cases)} values differ, e.g. row {k}: {str(a)[:150]!r} -> {str(b)[:150]!r}")
        if index:
            notes.append(f"{table}: {len(index)} rows only upstream")
    for table in sorted(tables(up) - tables(fork)):
        n = up.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        if n:
            notes.append(f"new upstream table {table}: {n} rows")

    fork_photos, up_photos = fork_dir / "photos", up_dir / "photos"
    owned = fork.execute("SELECT * FROM images WHERE COALESCE(contact_id, activity_id, note_id) IS NOT NULL").fetchall()
    converted = {r["id"]: r for r in up.execute("SELECT * FROM images")}
    for image in owned:
        other = converted.pop(image["id"], None)
        if other is None:
            problems.append(f"image {image['id']} is missing")
            continue
        for c in ("user_id", "contact_id", "activity_id", "note_id", "position", "created_at"):
            if image[c] != other[c]:
                problems.append(f"image {image['id']}.{c}: {image[c]!r} -> {other[c]!r}")
        if not (up_photos / other["file"]).is_file() or sha(up_photos / other["file"]) != sha(fork_photos / image["file"]):
            problems.append(f"image {image['id']}: file differs or is missing")
    if converted:
        problems.append(f"{len(converted)} images only upstream")
    for r in fork.execute("SELECT id, photo, main_image_id FROM contacts WHERE main_image_id IS NOT NULL AND COALESCE(photo, '') <> ''"):
        row = up.execute("SELECT avatar FROM images WHERE id = ?", (r["main_image_id"],)).fetchone()
        if not row or row["avatar"] != r["photo"]:
            problems.append(f"contact {r['id']}: profile picture is not linked to its gallery image")
    avatars = [p for p in fork_photos.iterdir() if p.is_file()]
    for p in avatars:
        if not (up_photos / p.name).is_file() or sha(up_photos / p.name) != sha(p):
            problems.append(f"photo file {p.name} differs or is missing")

    for r in fork.execute("SELECT id, vcard_extra FROM contacts"):
        urls = social_urls(r["vcard_extra"])
        if urls:
            moved = up.execute("SELECT social_profiles FROM contacts WHERE id = ?", (r["id"],)).fetchone()[0]
            if sorted(urls) != sorted(p["value"] for p in json.loads(moved or "[]")):
                problems.append(f"contact {r['id']}: social profiles {urls} -> {moved}")
    for kind, sql in (("organization", "SELECT c.id, c.organization, c.department, c.job_title, c.role FROM contacts c "
                                       "WHERE COALESCE(c.organization,'')||COALESCE(c.department,'')||COALESCE(c.job_title,'')||COALESCE(c.role,'') <> ''"),):
        for r in fork.execute(sql):
            h = up.execute("SELECT organization, department, job_title, role FROM employment_histories WHERE contact_id = ?", (r["id"],)).fetchone()
            if not h or tuple(h) != tuple(x or "" for x in tuple(r)[1:]):
                problems.append(f"contact {r['id']}: no employment history for its {kind}")
    for r in fork.execute("SELECT id, anniversary FROM contacts WHERE COALESCE(anniversary,'') <> ''"):
        if not up.execute("SELECT 1 FROM life_events WHERE contact_id = ? AND type = 'Anniversary' AND date = ?", (r["id"], r["anniversary"])).fetchone():
            problems.append(f"contact {r['id']}: anniversary is no life event")

    print(f"{compared} database values, {len(owned)} images and {len(avatars)} photo files compared")
    for key, n in wanted.items():
        print(f"  expected change: {n} x {key}")
    for n in notes:
        print("  note:", n)
    for p in problems[:60]:
        print("  PROBLEM:", p)
    print(f"{len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
