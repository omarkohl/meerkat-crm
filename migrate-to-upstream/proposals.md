# Proposals for upstream

State: 2027-01-01. The drafts are now upstream issues. This page has their status and the notes for
the fork's code.

## Done

| Proposal                             | Issue                                                        | PR                                                                                                                     |
| ------------------------------------ | ------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------- |
| Several images and photo gallery     | [#452](https://github.com/meerkatcrm/meerkat-crm/issues/452) | [#472](https://github.com/meerkatcrm/meerkat-crm/pull/472), [#473](https://github.com/meerkatcrm/meerkat-crm/pull/473) |
| Add a contact to existing activities | [#459](https://github.com/meerkatcrm/meerkat-crm/issues/459) | [#471](https://github.com/meerkatcrm/meerkat-crm/pull/471)                                                             |
| Date of death in all time zones      | [#455](https://github.com/meerkatcrm/meerkat-crm/issues/455) | [#462](https://github.com/meerkatcrm/meerkat-crm/pull/462)                                                             |
| CI scans and pinned actions          | [#457](https://github.com/meerkatcrm/meerkat-crm/issues/457) | [#468](https://github.com/meerkatcrm/meerkat-crm/pull/468), [#469](https://github.com/meerkatcrm/meerkat-crm/pull/469) |

## Open

| Proposal               | Issue                                                        | Notes                                                 |
| ---------------------- | ------------------------------------------------------------ | ----------------------------------------------------- |
| Two-factor login       | [#453](https://github.com/meerkatcrm/meerkat-crm/issues/453) | Source: fork migration 28 and the `users` module      |
| Sessions and audit log | [#454](https://github.com/meerkatcrm/meerkat-crm/issues/454) | Source: fork migration 27. Two PRs                    |
| WebP and GIF uploads   | [#456](https://github.com/meerkatcrm/meerkat-crm/issues/456) | The WebP decoder is already a dependency              |
| Upgrade tests          | [#458](https://github.com/meerkatcrm/meerkat-crm/issues/458) | Open point: in this repository or in `meerkat-chores` |
| Status page for admins | [#460](https://github.com/meerkatcrm/meerkat-crm/issues/460) |                                                       |

No PR is open for these.

- **Two-factor login:** check the CardDAV rule in the issue against the fork. It is a proposal, not
  a description of the fork.
- **Sessions:** they must work with the sliding refresh
  ([#280](https://github.com/meerkatcrm/meerkat-crm/issues/280)) and with `password_changed_at`,
  which the fork does not have.

## Found in the migration test

These would help, but none blocks the switch. No issue exists for them yet (checked 2027-01-01).

| Priority | Change                                  | Why                                                                                                                                                                                  |
| -------- | --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 1        | Publish a release or pre-release        | `main` has the gallery, `v2.0.1` does not. Without a release you must build the image yourself                                                                                       |
| 2        | Allow a note with images and no text    | The fork allows it. The conversion must write "Photo" into such notes. Do it before the switch to avoid that                                                                         |
| 3        | Employment history for trashed contacts | Upstream bug without the fork: delete a contact in `v1.7.0`, upgrade, restore. Organization and job title show, but the Employment tab is empty. Migration 29 skips deleted contacts |

For 3, the fix is a new migration that adds the missing rows. The conversion already does this for
fork data.

Two-factor login ([#453](https://github.com/meerkatcrm/meerkat-crm/issues/453)) is the only
protection that a switch removes.

## Related

[#256](https://github.com/meerkatcrm/meerkat-crm/issues/256) (merge the fork) is still open.
