#!/usr/bin/env python3
"""Tests for omk_to_upstream.py. Run: python3 migrate-to-upstream/test_omk_to_upstream.py

Needs upstream's commits and the tag v2.0.1 in this repository, see README.md.
"""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "omk_to_upstream.py"
MIGRATIONS = HERE.parent / "backend/database/migrations"
NOW = "2026-01-02 03:04:05+00:00"


def fork_migrations():
    return sorted((int(p.name[:6]), p.read_text()) for p in MIGRATIONS.glob("*.up.sql"))


FORK = fork_migrations()


class ConvertTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.photos = self.dir / "photos"
        (self.photos / "images/u1").mkdir(parents=True)

    def fork_db(self, version=41):
        db = sqlite3.connect(self.dir / "fork.db", isolation_level=None)
        self.addCleanup(db.close)
        for v, sql in FORK:
            if v <= version:
                db.executescript(f"BEGIN;{sql};COMMIT;")
        db.execute("CREATE TABLE schema_migrations (version uint64, dirty bool)")
        db.execute("INSERT INTO schema_migrations VALUES (?, 0)", (version,))
        db.execute("INSERT INTO users (id, username, password, email, totp_enabled, totp_secret) VALUES (1, 'u', 'hash', 'u@example.com', 1, 's')")
        db.execute("INSERT INTO encryption_key_check VALUES (1, 'check')")
        self.contact(db, 1, note="hello", organization="Acme", anniversary="2010-05-06")
        return db

    def contact(self, db, id, **values):
        values = {"id": id, "user_id": 1, "firstname": f"C{id}", "created_at": NOW, "updated_at": NOW, "vcard_uid": f"uid{id}", **values}
        db.execute(f"INSERT INTO contacts ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", list(values.values()))

    def note(self, db, id, content="text", contact=1):
        db.execute("INSERT INTO notes (id, user_id, contact_id, content, date, created_at) VALUES (?, 1, ?, ?, ?, ?)", (id, contact, content, NOW, NOW))

    def image(self, db, id, position=0, on_disk=True, **owner):
        file = f"images/u1/{id}_image.webp"
        if on_disk:
            (self.photos / file).write_bytes(b"img%d" % id)
        column, value = next(iter(owner.items()))
        db.execute(f"INSERT INTO images (id, user_id, {column}, position, file, thumb_file, mime, width, height, bytes, created_at, updated_at) "
                   "VALUES (?, 1, ?, ?, ?, '', 'image/webp', 9, 9, 9, ?, ?)", (id, value, position, file, NOW, NOW))

    def convert(self, *extra, ok=True, out="out"):
        r = subprocess.run([sys.executable, SCRIPT, "--db", self.dir / "fork.db", "--photos", self.photos, "--out", self.dir / out, *extra],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        if ok:
            self.db = sqlite3.connect(self.dir / out / "data/meerkat.db")
            self.addCleanup(self.db.close)
        return r.stdout + r.stderr

    def rows(self, sql):
        return self.db.execute(sql).fetchall()

    def test_every_supported_fork_schema_reaches_upstream(self):
        for version in (39, 40, 41):
            with self.subTest(version=version):
                self.fork_db(version).close()
                self.convert(out=f"out{version}")
                self.assertGreaterEqual(self.rows("SELECT version FROM schema_migrations WHERE dirty = 0")[0][0], 67)
                self.assertEqual(self.rows("SELECT note FROM contacts"), [("hello",)])
                self.assertEqual(self.rows("SELECT organization FROM employment_histories"), [("Acme",)])
                self.assertEqual(self.rows("SELECT type, date FROM life_events"), [("Anniversary", "2010-05-06")])
                (self.dir / "fork.db").unlink()

    def test_keeps_sync_state_and_secrets(self):
        db = self.fork_db()
        db.execute("INSERT INTO carddav_connections (id, user_id, base_url, address_book_path, password_encrypted, sync_token) VALUES (1, 1, 'b', 'p', 'v2:x', 't')")
        db.execute("INSERT INTO carddav_contact_links (id, connection_id, user_id, contact_id, remote_uid, remote_path, remote_etag, local_hash) VALUES (1, 1, 1, 1, 'uid1', 'p/1', 'e', 'h')")
        db.execute("INSERT INTO carddav_contact_links (id, connection_id, user_id, contact_id, remote_uid, remote_path, purged_at) VALUES (2, 1, 1, 99, 'gone', 'p/2', ?)", (NOW,))
        db.execute("INSERT INTO calendar_subscriptions (id, user_id, name, url, password_encrypted) VALUES (1, 1, 'c', 'u', 'v2:y')")
        db.execute("INSERT INTO ics_feeds (user_id, token_hash) VALUES (1, 'feedhash')")
        self.convert()
        self.assertEqual(self.rows("SELECT password_encrypted, sync_token FROM carddav_connections"), [("v2:x", "t")])
        self.assertEqual(self.rows("SELECT contact_id, remote_uid, remote_etag, local_hash FROM carddav_contact_links ORDER BY id"),
                         [(1, "uid1", "e", "h"), (99, "gone", "", "")])
        self.assertEqual(self.rows("SELECT password_encrypted FROM calendar_subscriptions"), [("v2:y",)])
        self.assertEqual(self.rows("SELECT value FROM encryption_key_check"), [("check",)])
        self.assertEqual(self.rows("SELECT token_hash FROM ics_feeds"), [("feedhash",)])
        self.assertEqual(self.rows("SELECT vcard_uid FROM contacts"), [("uid1",)])

    def test_keeps_end_date_and_delivery_status(self):
        db = self.fork_db()
        db.execute("INSERT INTO activities (id, user_id, title, date, end_date) VALUES (1, 1, 'Trip', ?, '2026-01-05')", (NOW,))
        db.execute("INSERT INTO webhooks (id, user_id, name, url, secret) VALUES (1, 1, 'w', 'u', 's')")
        db.execute("INSERT INTO webhook_deliveries (webhook_id, event_type, payload, status) VALUES (1, 'e', '{}', 'dead')")
        self.convert()
        self.assertEqual(self.rows("SELECT end_date FROM activities"), [("2026-01-05",)])
        self.assertEqual(self.rows("SELECT status FROM webhook_deliveries"), [("dead",)])

    def test_trashed_contact_keeps_its_photo(self):
        db = self.fork_db()
        (self.photos / "p.jpg").write_bytes(b"p")
        self.contact(db, 2, deleted_at=NOW, photo="p.jpg", photo_thumbnail_file="p.jpg")
        self.convert()
        self.assertEqual(self.rows("SELECT photo, photo_thumbnail_file FROM contacts WHERE id = 2"), [("p.jpg", "p.jpg")])
        self.assertTrue((self.dir / "out/photos/p.jpg").is_file())

    def test_search_index_covers_restored_text(self):
        self.fork_db()
        self.convert()
        self.assertEqual(self.rows("SELECT rowid FROM contacts_fts WHERE contacts_fts MATCH 'hello'"), [(1,)])

    def test_image_without_text_keeps_a_note(self):
        db = self.fork_db()
        self.note(db, 1, content="")
        self.image(db, 1, note_id=1)
        out = self.convert()
        self.assertEqual(self.rows("SELECT content, image FROM notes"), [("Photo", "1_image.webp")])
        self.assertEqual((self.dir / "out/photos/1_image.webp").read_bytes(), b"img1")
        self.assertIn("two-factor", out)

    def add_images(self):
        db = self.fork_db()
        self.note(db, 1)
        db.execute("INSERT INTO activities (id, user_id, title, date) VALUES (1, 1, 'Trip', ?)", (NOW,))
        db.execute("INSERT INTO activity_contacts VALUES (1, 1)")
        # The lower position is first, whatever the id.
        self.image(db, 1, position=1, note_id=1)
        self.image(db, 2, position=0, note_id=1)
        self.image(db, 3, position=0, activity_id=1)
        self.image(db, 4, position=1, activity_id=1)
        self.image(db, 5, position=0, contact_id=1)
        self.image(db, 6, position=1, contact_id=1)
        (self.photos / "avatar.jpg").write_bytes(b"a")
        db.execute("UPDATE contacts SET main_image_id = 5, photo = 'avatar.jpg'")
        return db

    def test_every_image_keeps_its_owner_and_order(self):
        self.add_images()
        self.convert()
        self.assertEqual(self.rows("SELECT id, user_id, note_id, activity_id, contact_id, position, file FROM images ORDER BY id"),
                         [(1, 1, 1, None, None, 1, "1_image.webp"), (2, 1, 1, None, None, 0, "2_image.webp"),
                          (3, 1, None, 1, None, 0, "3_image.webp"), (4, 1, None, 1, None, 1, "4_image.webp"),
                          (5, 1, None, None, 1, 0, "5_image.webp"), (6, 1, None, None, 1, 1, "6_image.webp")])
        self.assertEqual(self.rows("SELECT image FROM notes UNION ALL SELECT image FROM activities"), [("2_image.webp",), ("3_image.webp",)])
        for n in range(1, 7):
            self.assertEqual((self.dir / f"out/photos/{n}_image.webp").read_bytes(), b"img%d" % n)

    def test_main_image_stays_the_profile_picture(self):
        self.add_images()
        self.convert()
        self.assertEqual(self.rows("SELECT id, avatar FROM images WHERE contact_id = 1 ORDER BY id"), [(5, "avatar.jpg"), (6, "")])

    def test_unused_upload_and_missing_file_make_no_row(self):
        db = self.fork_db()
        self.note(db, 1)
        self.image(db, 1, on_disk=False, note_id=1)
        db.execute("INSERT INTO images (id, user_id, position, file, thumb_file, mime, width, height, bytes, created_at, updated_at) "
                   "VALUES (2, 1, 0, 'images/u1/none.webp', '', 'image/webp', 9, 9, 9, ?, ?)", (NOW, NOW))
        out = self.convert()
        self.assertIn("missing on disk", out)
        self.assertEqual(self.rows("SELECT image FROM notes"), [("",)])
        self.assertEqual(self.rows("SELECT * FROM images"), [])

    def test_refuses_two_images_with_the_same_file_name(self):
        db = self.fork_db()
        self.note(db, 1)
        self.image(db, 1, note_id=1)
        (self.photos / "images/u2").mkdir()
        (self.photos / "images/u2/1_image.webp").write_bytes(b"other")
        self.image(db, 2, note_id=1)
        db.execute("UPDATE images SET file = 'images/u2/1_image.webp' WHERE id = 2")
        self.assertIn("same file name", self.convert(ok=False))

    def test_trashed_contact_keeps_its_employment(self):
        db = self.fork_db()
        self.contact(db, 2, deleted_at=NOW, organization="Globex", job_title="Chef")
        self.contact(db, 3, deleted_at=NOW)
        self.convert()
        self.assertEqual(self.rows("SELECT contact_id, organization, job_title FROM employment_histories ORDER BY contact_id"),
                         [(1, "Acme", ""), (2, "Globex", "Chef")])

    def test_refuses_an_upstream_without_the_gallery(self):
        self.fork_db()
        self.assertIn("000067 or later", self.convert("--upstream", "v2.0.1", ok=False))

    def test_refuses_what_is_not_a_current_fork_database(self):
        db = self.fork_db()
        before = (self.dir / "fork.db").read_bytes()
        self.convert()
        self.assertEqual((self.dir / "fork.db").read_bytes(), before)
        self.assertIn("exists already", self.convert(ok=False))
        db.execute("UPDATE schema_migrations SET version = 38")
        self.assertIn("schema 38", self.convert(ok=False, out="b"))
        db.execute("UPDATE schema_migrations SET version = 41, dirty = 1")
        self.assertIn("failed migration state", self.convert(ok=False, out="c"))
        db.execute("UPDATE schema_migrations SET dirty = 0")
        db.execute("DROP TABLE images")
        self.assertIn("not one of the fork's", self.convert(ok=False, out="d"))


if __name__ == "__main__":
    unittest.main()
