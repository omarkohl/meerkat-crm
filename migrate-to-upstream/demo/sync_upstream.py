#!/usr/bin/env python3
"""Run a CardDAV sync on the migrated instance and show what it changed."""

import sqlite3
import sys

import seed

ROOT = seed.ROOT
seed.BASE = seed.UPSTREAM


def snapshot():
    db = sqlite3.connect(f"file:{ROOT}/upstream/data/meerkat.db?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    out = {t: {r["id"]: dict(r) for r in db.execute(f"SELECT * FROM {t}")} for t in ("contacts", "images", "employment_histories", "life_events")}
    db.close()
    return out


before = snapshot()
api = seed.Client()
api.call("POST", "/login", {"identifier": "demo", "password": seed.PASSWORD})
for run in (1, 2):
    seed.sync_carddav(api)
    after = snapshot()
    for table, rows in after.items():
        new, gone = rows.keys() - before[table].keys(), before[table].keys() - rows.keys()
        changed = {}
        for i in rows.keys() & before[table].keys():
            for column, value in rows[i].items():
                if value != before[table][i][column] and column != "updated_at":
                    changed.setdefault(column, []).append((i, before[table][i][column], value))
        print(f"sync {run} {table}: {len(new)} new, {len(gone)} gone, changed: " + (", ".join(f"{c} x{len(v)}" for c, v in changed.items()) or "nothing"))
        for column, cases in changed.items():
            print("     e.g.", column, cases[0][0], repr(cases[0][1])[:150], "->", repr(cases[0][2])[:150])
    before = after
