# Assessment of upstream

Compared: fork `omk` (`d6663088`) with upstream `v2.0.1` and `main` (`5457b96e`), 2027-01-01.

## Health

| Check                | Result                                                                                                     |
| -------------------- | ---------------------------------------------------------------------------------------------------------- |
| CI on `main`         | unit tests, E2E tests, lint and CodeQL pass                                                                |
| Go test functions    | 1135 (fork: about 950 at the last count)                                                                   |
| Vulnerability checks | `govulncheck` and an image scan now run in CI ([#468](https://github.com/meerkatcrm/meerkat-crm/pull/468)) |
| Upgrade safety       | copies the database before a migration and stops if it cannot                                              |

Coverage, `yarn audit` and a local test run were last done on `d8c62dab` (2026-12-30) and all
passed.

**Points to watch**

- There is no release since `v2.0.1`. Its bugs (CardDAV parameter quoting, loss of the upgrade copy
  in a restart loop) are fixed only on `main`
  ([#446](https://github.com/meerkatcrm/meerkat-crm/pull/446),
  [#445](https://github.com/meerkatcrm/meerkat-crm/pull/445)).
- `main` changed much after `v2.0.1`: CardDAV, circles, contact list, social profiles, images.
- The `v2.0.1` Docker image has system packages with known vulnerabilities
  ([#467](https://github.com/meerkatcrm/meerkat-crm/pull/467)).
- One fuzz test (fork: 8) and no upgrade test with databases of real old releases
  ([#458](https://github.com/meerkatcrm/meerkat-crm/issues/458)).

## Features of the fork in upstream

Source: each entry of [DIFFERENCES.md](../DIFFERENCES.md), checked in upstream's code.
`DIFFERENCES.md` itself is out of date: it was last compared with `b594f82`.

### Merged since 2026-12-30, not released

| Feature                                          | Issue                                                        | PR                                                                                                                     |
| ------------------------------------------------ | ------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------- |
| Several images per note and activity             | [#452](https://github.com/meerkatcrm/meerkat-crm/issues/452) | [#472](https://github.com/meerkatcrm/meerkat-crm/pull/472)                                                             |
| Contact photo gallery and Photos tab             | [#452](https://github.com/meerkatcrm/meerkat-crm/issues/452) | [#473](https://github.com/meerkatcrm/meerkat-crm/pull/473)                                                             |
| Add a contact to existing activities             | [#459](https://github.com/meerkatcrm/meerkat-crm/issues/459) | [#471](https://github.com/meerkatcrm/meerkat-crm/pull/471)                                                             |
| Date of death "today" in time zones ahead of UTC | [#455](https://github.com/meerkatcrm/meerkat-crm/issues/455) | [#462](https://github.com/meerkatcrm/meerkat-crm/pull/462)                                                             |
| `govulncheck`, image scan, pinned actions        | [#457](https://github.com/meerkatcrm/meerkat-crm/issues/457) | [#468](https://github.com/meerkatcrm/meerkat-crm/pull/468), [#469](https://github.com/meerkatcrm/meerkat-crm/pull/469) |

### Missing

None of these blocks the switch.

| Feature                                                                                           | Open issue                                                   |
| ------------------------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| Two-factor login (TOTP, recovery codes)                                                           | [#453](https://github.com/meerkatcrm/meerkat-crm/issues/453) |
| Session list with revoke, audit log                                                               | [#454](https://github.com/meerkatcrm/meerkat-crm/issues/454) |
| WebP and GIF uploads                                                                              | [#456](https://github.com/meerkatcrm/meerkat-crm/issues/456) |
| Upgrade tests with real old databases                                                             | [#458](https://github.com/meerkatcrm/meerkat-crm/issues/458) |
| Admin system status page                                                                          | [#460](https://github.com/meerkatcrm/meerkat-crm/issues/460) |
| A note with images and no text                                                                    | none                                                         |
| No duplicate gallery image when a sync re-encodes the profile picture (from the code, not tested) | none                                                         |
| SBOM and provenance, more fuzz tests                                                              | none                                                         |
| Hexagonal modules, ADRs, npm, Prettier                                                            | none, do not propose                                         |

### Present

- **Contacts:** trash with restore, merge (also a duplicate finder), note field, deceased, FTS5
  search over all fields, search page.
- **Activities and reminders:** date range, one birthday mail a day.
- **Integrations:** ICS feed, CardDAV with `412` on conflicts, CardDAV and calendar sync, sync error
  texts, webhooks and mail with retries.
- **Import and export:** preview filter, sort and bulk action, reasons for skipped rows, vCard
  fixes, restore of deleted contacts, file names with accents.
- **Operations:** backups, Prometheus metrics, `ENCRYPTION_KEY`, `BLOCK_PRIVATE_URLS`, image URL
  guard, CSP, `FAKE_NOW`, thumbnails as files, Vite, OpenAPI with generated types.

### New in upstream

Gifts, life events, employment history, relationship dates, pronouns, "this is me" contact, bulk
edit, circles page, social profiles, Immich, MCP server, device sign-in for apps, API tokens for
CardDAV, sliding sessions, SSO-only mode, import of a data export, `reset-password` command,
Chinese.

### Different behaviour

- A password change ends all other sessions. This replaces a part of "sign out everywhere".
- The contact page has no anniversary field. The value is a life event.
- Organization and job title come from the employment history.
- The ICS feed is at `/ics/<token>.ics`. The fork has it at `/api/v1/ics/<token>.ics`.
- The search box of the contact list finds names, email addresses and phone numbers only. The header
  search covers all fields.
- One container process without nginx, on port 8080.
- New images are JPEG with a long edge of at most 1600 px. The fork makes WebP with at most 2048 px.
  Migrated images stay as they are.
- The fields role and work information are off until a user switches them on in the settings.
