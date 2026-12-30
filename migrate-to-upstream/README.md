# Switch from this fork to upstream Meerkat

The plan is to archive this fork. This folder moves an instance of the fork (`omarkohl/meerkat-crm`)
to [upstream Meerkat](https://github.com/meerkatcrm/meerkat-crm).

> [!WARNING]
>
> The migration is still being tested. It worked in a first test with demo data and upstream `main`
> at `5457b96e` (2027-01-01). Nobody has migrated real data yet. Keep a backup.

- **Use `main`, not a release.** The latest release, `v2.0.1`, has no photo gallery. The script
  refuses it.
- **Never start upstream on the fork's database.** The migration numbers are the same but the
  contents are not. Upstream stops with an error and leaves the database half migrated.
- **Two-factor login is lost** until upstream adds it
  ([#453](https://github.com/meerkatcrm/meerkat-crm/issues/453)). After the switch, a password alone
  is enough. Single sign-on with `DISABLE_PASSWORD_LOGIN=true` is an alternative.

More: [assessment of upstream](assessment.md), [features that are still missing](proposals.md).

## What happens to the data

| Data                                              | Result                                                                                          |
| ------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| Contacts, notes, activities, relationships, trash | kept, with the same IDs                                                                         |
| Images of notes, activities and galleries         | kept, same files, IDs and order                                                                 |
| Profile pictures                                  | kept, still linked to the gallery image                                                         |
| CardDAV and calendar connections, sync state      | kept, if `ENCRYPTION_KEY` stays the same                                                        |
| Users, passwords, SSO links, API tokens, webhooks | kept                                                                                            |
| Anniversary                                       | becomes a life event                                                                            |
| Social profiles from imports and CardDAV          | become a field of the contact                                                                   |
| Note with an image and no text                    | gets the text "Photo" (upstream needs text)                                                     |
| Recurring reminders that completing had ended     | active again at the next date (upstream fix)                                                    |
| ICS feed                                          | token kept, **address changes**                                                                 |
| Image crop values, unused uploads                 | dropped. The cut profile picture stays                                                          |
| Two-factor login, recovery codes                  | **lost**, see [#453](https://github.com/meerkatcrm/meerkat-crm/issues/453)                      |
| Sessions, audit log                               | lost: all users sign in again, see [#454](https://github.com/meerkatcrm/meerkat-crm/issues/454) |

Images stay WebP, although upstream writes JPEG. Upstream shows them, makes thumbnails and cuts
profile pictures from them.

## Get the tools

You need git, Python 3 with SQLite 3.46 or later, Docker with Compose, and the `sqlite3` command.

```sh
git clone https://github.com/omarkohl/meerkat-crm.git
cd meerkat-crm
git fetch https://github.com/meerkatcrm/meerkat-crm.git main tag v2.0.1
python3 migrate-to-upstream/test_omk_to_upstream.py
```

Upstream has no image for `5457b96e`, so build it (on the computer that runs it):

```sh
git archive 5457b96e | docker build -t meerkat-upstream:5457b96e -
```

## Migrate your data

[omk_to_upstream.py](omk_to_upstream.py) reads a stopped fork instance and writes a new folder that
upstream can open. It never changes the source. It needs the fork's release `v1.7.0-omk.5` or newer:
for an older one, start `v1.7.0-omk.5` once first.

Do steps 1 to 6 as a dry run first.

1. On the server, stop the fork and back up the data and photo folders and `.env`.
2. Copy both folders (with `meerkat.db-wal`, if it exists) into an empty folder `original/`, as
   `original/data` and `original/photos`. Convert them:

   ```sh
   python3 migrate-to-upstream/omk_to_upstream.py \
     --db original/data/meerkat.db --photos original/photos --out converted
   ```

   Read each `NOTE` line.

3. Compare the two, before anything starts on them. It reports the intended changes as
   `expected change` and all others as `PROBLEM`:

   ```sh
   python3 migrate-to-upstream/verify_db.py original converted
   ```

   An image file that was already missing in the fork is also a `PROBLEM`.

4. Change `.env`:
   - Keep `JWT_SECRET_KEY` and `ENCRYPTION_KEY` **unchanged**.
   - `FRONTEND_URL` must not be blank.
   - Remove `AUDIT_LOG_RETENTION_DAYS`.
   - With a reverse proxy, set `TRUSTED_PROXIES`. Without it, all users share one rate limit.
5. **Dry run only:** switch off the connections in the converted copy, and remove the mail settings
   from `.env`. Otherwise the test instance syncs with your real CardDAV server and sends mails and
   webhooks.

   ```sh
   sqlite3 converted/data/meerkat.db "UPDATE carddav_connections SET sync_enabled = 0;
     UPDATE calendar_subscriptions SET sync_enabled = 0; UPDATE webhooks SET is_active = 0;"
   ```

6. Start upstream on `converted/data` and `converted/photos`: use upstream's `docker-compose.yml`
   with the image `meerkat-upstream:5457b96e`. Sign in and look at contacts, photos, search and
   trash.
7. For the real switch, stop the dry run, then do steps 1 to 4 and 6 again with new copies.
8. Update calendar apps from `/api/v1/ics/<token>.ics` to `/ics/<token>.ics`, or redirect that path.
9. Start a CardDAV sync and read the counts. Upstream sends **every** contact again one time,
   because it writes cards differently. Expect no new, deleted or conflicting contacts.

**Go back:** stop upstream and start the fork on the old folders. Changes made in upstream are then
lost.

## Try it with demo data

[demo/ctl](demo/ctl) runs the fork and upstream side by side on your computer, with about 1100
invented contacts, a CardDAV server and a mail catcher. It does not touch your instance. It needs
`curl`, `openssl` and the ports 7300, 7301, 5232, 5233, 8025 and 8026.

```sh
cd migrate-to-upstream/demo
./ctl seed      # start the fork and generate the data, about 10 minutes
./ctl migrate   # convert, compare the databases, start upstream
./ctl verify    # compare what both show: API, images, calendar feed, CardDAV
```

| Instance | Address               | Mail                  |
| -------- | --------------------- | --------------------- |
| Fork     | http://localhost:7300 | http://localhost:8025 |
| Upstream | http://127.0.0.1:7301 | http://localhost:8026 |

Log in as `demo` or `ben` with the password `Demo-Meerkat-2027!`. Use the two addresses as written,
so that your browser keeps two separate logins. `ben` uses German and has two-factor login on the
fork (`./ctl totp`).

The data is in `~/meerkat-demo/`. `./ctl` lists all commands. If you break the fork instance, run
`./ctl restore fork seeded`. To test your own changes on the fork, make them and run `./ctl migrate`
again. Run `./ctl verify` directly after a migration: later changes show as differences.

To stop: `./ctl down fork` and `./ctl down upstream`.

## How the script works

Reading the database keeps what the API does not give: stored passwords, sync state, IDs and contact
UIDs.

1. Copy the database. Keep the fork's values aside and remove its schema changes. The result must be
   exactly upstream's schema 23, 24 or 25.
2. Run upstream's own migrations.
3. Put the kept values back, fill upstream's `images` table and set the schema version.
4. Add employment history for contacts in the trash (upstream skips them).
5. Check the schema against a new upstream database, the row counts and the database integrity.

## What was tested

2027-01-01, demo data: `v1.7.0-omk.5` with 2 users, 1125 contacts, 808 notes, 225 activities, 158
reminders, 758 images, trash, tokens, webhooks, ICS feeds, a calendar and a two-way sync with
Radicale. Migrated to `5457b96e`.

- 75,383 database values, all image rows and all photo files compared: only the changes above.
- 17,639 comparisons through both APIs, images byte by byte, the calendar feeds and the CardDAV
  server: no other differences.
- CardDAV sync after the migration: 912 updates, 0 conflicts, no new or deleted items. The second
  sync changed nothing.
- On the migrated data: restore from trash, add, order and delete images, cut a profile picture,
  complete a reminder, webhook, login without the second factor.

Not tested: real data, Nextcloud, real phones, SSO, mail delivery, and the unreleased fork schemas
40 and 41 with this amount of data (the script tests cover them).

Did you try it? Report the result or a problem in an
[issue of the fork](https://github.com/omarkohl/meerkat-crm/issues/new/choose). Do not attach your
data.
