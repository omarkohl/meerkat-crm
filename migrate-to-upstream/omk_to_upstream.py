#!/usr/bin/env python3
"""Convert a stopped omarkohl/meerkat-crm (omk) instance into one that upstream Meerkat opens.

Works on a copy: rewinds the fork's own schema changes, runs upstream's migrations from a
commit or tag, then puts the fork's values back. The source is only read.
"""

import argparse
import json
import shutil
import sqlite3
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

# Fork migrations 40 and 41 are upstream's 24 and 25; 24 to 39 exist only in the fork.
BASE_VERSION = {39: 23, 40: 24, 41: 25}
KEPT_TABLES = ["ics_feeds", "email_outbox", "encryption_key_check"]
DROPPED_TABLES = ["sessions", "audit_logs", "recovery_codes"]
FORK_COLUMNS = {
    "users": ["token_version", "totp_secret", "totp_enabled", "totp_last_step", "birthday_mail_sent_on"],
    "contacts": ["main_image_id", "photo_dhash", "note", "photo_thumbnail_file"],
    "carddav_contact_links": ["purged_at"],
    "job_executions": ["last_success_at"],
    "webhook_deliveries": ["status", "locked_at"],
    "activities": ["end_date"],
}
KEPT_COLUMNS = {
    "contacts": ["note", "photo_thumbnail_file"],
    "job_executions": ["last_success_at"],
    "webhook_deliveries": ["status"],
    "activities": ["end_date"],
}
# The upstream commit that the migration was tested with.
TESTED_UPSTREAM = "5457b96e"
# The first upstream migration with the complete images table.
MIN_TARGET = 67
# Upstream limits, checked only when a user edits the row.
MAX_NOTE = 5000


class MigrationError(Exception):
    pass


def load_migrations(args):
    """Return [(version, name, sql)] of upstream's up migrations."""
    if args.migrations:
        files = [(p.name, p.read_text()) for p in Path(args.migrations).glob("*.up.sql")]
    else:
        repo = Path(__file__).resolve().parent
        path = "backend/database/migrations"

        def git(*cmd):
            r = subprocess.run(["git", "-C", str(repo), *cmd], capture_output=True, text=True)
            if r.returncode:
                raise MigrationError(f"git {' '.join(cmd)}: {r.stderr.strip()}\nFetch upstream first, see README.md")
            return r.stdout

        top = git("rev-parse", "--show-toplevel").strip()
        names = git("-C", top, "ls-tree", "--name-only", args.upstream, f"{path}/").split()
        files = [(n.rsplit("/", 1)[1], git("show", f"{args.upstream}:{n}")) for n in names if n.endswith(".up.sql")]
    migrations = sorted((int(name.split("_")[0]), name, sql) for name, sql in files)
    if not migrations or migrations[-1][0] < MIN_TARGET:
        raise MigrationError(f"this upstream version has no image gallery (need migration {MIN_TARGET:06d} or later)")
    return migrations


def run_migrations(db, migrations, after, upto=None):
    for version, name, sql in migrations:
        if version <= after or (upto is not None and version > upto):
            continue
        try:
            db.executescript(f"BEGIN;\n{sql}\n;COMMIT;")
        except sqlite3.Error as e:
            raise MigrationError(f"upstream migration {name} failed: {e}") from e


def schema(db):
    """Tables with their columns, plus the names of indexes, triggers and views."""
    out = {}
    for kind, name in db.execute("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' "
                                 "AND tbl_name <> 'schema_migrations'"):
        columns = db.execute(f'PRAGMA table_info("{name}")').fetchall() if kind in ("table", "view") else []
        out[kind, name] = sorted((c[1], c[2].upper(), c[3], c[4], c[5]) for c in columns)
    return out


def check_schema(db, migrations, version):
    fresh = sqlite3.connect(":memory:", isolation_level=None)
    run_migrations(fresh, migrations, 0, version)
    want, got = schema(fresh), schema(db)
    fresh.close()
    diff = [f"{'missing' if k not in got else 'unexpected' if k not in want else 'different'}: {k[0]} {k[1]}"
            for k in sorted(want.keys() | got.keys()) if want.get(k) != got.get(k)]
    if diff:
        raise MigrationError(f"schema is not upstream's version {version}:\n  " + "\n  ".join(diff))


def one(db, sql, *params):
    return db.execute(sql, params).fetchone()[0]


def counts(db):
    tables = [r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
        "AND name NOT LIKE '%\\_fts%' ESCAPE '\\' AND name <> 'schema_migrations'")]
    return {t: one(db, f'SELECT COUNT(*) FROM "{t}"') for t in tables}


def check_source(db):
    try:
        rows = db.execute("SELECT version, dirty FROM schema_migrations").fetchall()
    except sqlite3.OperationalError as e:
        raise MigrationError(f"not a Meerkat database: {e}") from e
    if len(rows) != 1 or rows[0][1]:
        raise MigrationError(f"the database is in a failed migration state: {rows}")
    version = rows[0][0]
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"images", "ics_feeds", "audit_logs"} <= tables or version not in BASE_VERSION:
        raise MigrationError(f"schema {version} is not one of the fork's {sorted(BASE_VERSION)}. "
                             "Start the newest fork release once, stop it, then try again")
    if (problem := one(db, "PRAGMA integrity_check")) != "ok":
        raise MigrationError(f"integrity check failed: {problem}")
    return version


def rewind(db):
    """Keep the fork's values in temp tables and take its schema changes out."""
    for table in KEPT_TABLES:
        db.execute(f"CREATE TEMP TABLE keep_{table} AS SELECT * FROM main.{table}")
    for table, columns in KEPT_COLUMNS.items():
        db.execute(f"CREATE TEMP TABLE keep_{table} AS SELECT id, {', '.join(columns)} FROM main.{table}")
    db.execute("CREATE TEMP TABLE keep_trash_photos AS SELECT id, photo, photo_thumbnail, photo_thumbnail_file "
               "FROM main.contacts WHERE deleted_at IS NOT NULL")
    db.execute("CREATE TEMP TABLE keep_images AS SELECT i.*, c.id IS NOT NULL AS is_main "
               "FROM main.images i LEFT JOIN main.contacts c ON c.main_image_id = i.id")

    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE '%\\_fts\\_%' ESCAPE '\\'").fetchall():
        db.execute(f"DROP TRIGGER {name}")
    for table in ("contacts_fts", "notes_fts", "activities_fts"):
        db.execute(f"DROP TABLE {table}")
    db.execute("DROP INDEX idx_webhook_deliveries_status_retry")
    for table, columns in FORK_COLUMNS.items():
        for column in columns:
            db.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    for table in ["images", *KEPT_TABLES, *DROPPED_TABLES]:
        db.execute(f"DROP TABLE {table}")


def put_back(db):
    for table in KEPT_TABLES:
        columns = ", ".join(r[1] for r in db.execute(f"PRAGMA temp.table_info(keep_{table})"))
        db.execute(f"INSERT INTO main.{table} ({columns}) SELECT {columns} FROM temp.keep_{table}")
    for table, columns in KEPT_COLUMNS.items():
        for column in columns:
            db.execute(f"UPDATE main.{table} SET {column} = k.{column} FROM temp.keep_{table} k "
                       f"WHERE k.id = main.{table}.id AND COALESCE(k.{column}, '') <> ''")
    # Upstream's 000047 clears these because its old deletes removed the files. The fork's did not.
    db.execute("UPDATE main.contacts SET photo = k.photo, photo_thumbnail = k.photo_thumbnail, "
               "photo_thumbnail_file = k.photo_thumbnail_file FROM temp.keep_trash_photos k WHERE k.id = main.contacts.id")


def owner_of(image):
    for kind in ("contact", "activity", "note"):
        if image[f"{kind}_id"] is not None:
            return kind, image[f"{kind}_id"]
    return None, None


def move_images(db, source, photos):
    """One row of upstream's images table per fork image; the files go flat into the photo folder."""
    db.row_factory = sqlite3.Row
    images = db.execute("SELECT * FROM temp.keep_images ORDER BY contact_id, activity_id, note_id, position, id").fetchall()
    result, first = Counter(), set()
    for image in images:
        kind, owner = owner_of(image)
        if kind is None:
            result["unused uploads left out"] += 1
            continue
        file = source / image["file"]
        if not file.is_file():
            result["image files missing on disk"] += 1
            continue
        name = file.name
        if (photos / name).exists():
            raise MigrationError(f"two files have the same file name: {name}")
        shutil.copy2(file, photos / name)
        avatar = ""
        if image["is_main"]:
            avatar = db.execute("SELECT COALESCE(photo, '') FROM contacts WHERE id = ?", (owner,)).fetchone()[0]
        db.execute(f"INSERT INTO images (id, user_id, {kind}_id, position, file, avatar, created_at) VALUES (?,?,?,?,?,?,?)",
                   (image["id"], image["user_id"], owner, image["position"], name, avatar, image["created_at"]))
        if kind != "contact" and (kind, owner) not in first:
            first.add((kind, owner))
            db.execute(f"UPDATE {'notes' if kind == 'note' else 'activities'} SET image = ? WHERE id = ?", (name, owner))
        result["images moved"] += 1
    db.row_factory = None
    return result


def keep_trashed_employment(db):
    """Upstream's 000029 skips deleted contacts: a restore would show no job."""
    db.execute("""INSERT INTO employment_histories (created_at, updated_at, user_id, contact_id, organization, department, job_title, role, start_date, end_date, notes)
        SELECT CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, user_id, id, COALESCE(organization, ''), COALESCE(department, ''), COALESCE(job_title, ''), COALESCE(role, ''), '', '', ''
        FROM contacts c WHERE deleted_at IS NOT NULL
          AND (COALESCE(organization, '') != '' OR COALESCE(department, '') != '' OR COALESCE(job_title, '') != '' OR COALESCE(role, '') != '')
          AND NOT EXISTS (SELECT 1 FROM employment_histories h WHERE h.contact_id = c.id)""")


def copy_photos(source, target):
    for entry in source.iterdir():
        if entry.is_file():
            shutil.copy2(entry, target / entry.name)


def verify(db, before, photos, images):
    if (result := one(db, "PRAGMA integrity_check")) != "ok":
        raise MigrationError(f"integrity check failed after the migration: {result}")
    after = counts(db)
    for table, n in before.items():
        if table in DROPPED_TABLES or table == "images":
            continue
        if after.get(table) != n:
            raise MigrationError(f"{table}: {n} rows expected, {after.get(table)} found")
    if after["images"] != images:
        raise MigrationError(f"images: {images} rows expected, {after['images']} found")
    named = [r[0] for r in db.execute("SELECT photo FROM contacts UNION SELECT photo_thumbnail_file FROM contacts "
                                      "UNION SELECT image FROM notes UNION SELECT image FROM activities "
                                      "UNION SELECT file FROM images UNION SELECT avatar FROM images") if r[0]]
    missing = [n for n in named if not n.startswith("data:") and not (photos / n).is_file()]
    orphans = Counter((r[0], r[2]) for r in db.execute("PRAGMA foreign_key_check"))
    return after, missing, orphans


def convert(args, migrations, out):
    source_db, source_photos = Path(args.db), Path(args.photos)
    if not source_db.is_file() or not source_photos.is_dir():
        raise MigrationError("--db must be a file and --photos a directory")
    source = sqlite3.connect(f"{source_db.resolve().as_uri()}?mode=ro", uri=True)
    version = check_source(source)
    data, photos = out / "data", out / "photos"
    data.mkdir(parents=True)
    photos.mkdir()
    db = sqlite3.connect(data / "meerkat.db", isolation_level=None)
    source.backup(db)
    source.close()

    before = counts(db)
    lost_2fa = one(db, "SELECT COUNT(*) FROM users WHERE totp_enabled = 1")
    done_before = one(db, "SELECT COUNT(*) FROM reminders WHERE completed = 1")
    base, target = BASE_VERSION[version], migrations[-1][0]
    rewind(db)
    check_schema(db, migrations, base)
    run_migrations(db, migrations, base)
    check_schema(db, migrations, target)

    copy_photos(source_photos, photos)
    db.execute("BEGIN")
    put_back(db)
    images = move_images(db, source_photos, photos)
    keep_trashed_employment(db)
    no_text = db.execute("UPDATE notes SET content = 'Photo' WHERE content = '' AND image <> ''").rowcount
    db.execute("UPDATE schema_migrations SET version = ?, dirty = 0", (target,))
    db.execute("COMMIT")
    after, missing, orphans = verify(db, before, photos, images["images moved"])

    print(f"Schema: fork {version} -> upstream {target}")
    for table in sorted(after):
        if after[table] and table not in ("trash_epoch", "encryption_key_check"):
            print(f"  {table:<28}{before.get(table, 0):>7} ->{after[table]:>7}")
    for text, n in images.items():
        print(f"  {n} {text}")
    revived = done_before - one(db, "SELECT COUNT(*) FROM reminders WHERE completed = 1")
    long_notes = one(db, "SELECT COUNT(*) FROM contacts WHERE LENGTH(note) > ?", MAX_NOTE)
    for n, text in [
        (no_text, "notes had an image and no text; upstream needs text, so they now say 'Photo'"),
        (revived, "completed recurring reminders are active again (upstream migration 000032)"),
        (lost_2fa, "users had two-factor login. Upstream has none: their password alone is now enough"),
        (long_notes, f"contacts have a note of more than {MAX_NOTE} characters; upstream refuses edits until it is shorter"),
        (len(missing), f"photo files are missing: {', '.join(missing[:5])}"),
        (sum(orphans.values()), f"rows point at a parent that is gone: {dict(orphans)}"),
    ]:
        if n:
            print(f"NOTE: {n} {text}")
    db.execute("VACUUM")
    db.close()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", required=True, help="the fork's meerkat.db (stop Meerkat first)")
    p.add_argument("--photos", required=True, help="the fork's photo directory")
    p.add_argument("--out", required=True, help="new directory for data/ and photos/")
    p.add_argument("--upstream", default=TESTED_UPSTREAM, help="upstream commit or tag to migrate to; the image you start must not be older (default: %(default)s)")
    p.add_argument("--migrations", help="directory with upstream's migration files, instead of reading them from this repository")
    args = p.parse_args()

    out = Path(args.out)
    partial = out.with_name(out.name + ".partial")
    try:
        if sqlite3.sqlite_version_info < (3, 46, 0):
            raise MigrationError(f"needs SQLite 3.46 or later, this Python has {sqlite3.sqlite_version}")
        if out.exists() or partial.exists():
            raise MigrationError(f"{out} or {partial} exists already")
        convert(args, load_migrations(args), partial)
        partial.rename(out)
    except MigrationError as e:
        sys.exit(f"ERROR: {e}\nNothing was changed in the source." + (f" Incomplete output: {partial}" if partial.exists() else ""))
    print(f"Done: {out} ({datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC)")


if __name__ == "__main__":
    main()
