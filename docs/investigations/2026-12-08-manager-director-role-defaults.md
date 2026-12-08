# Who holds manager and director on production, and has anyone edited a role?

**2026-12-08. Read-only against production.** Commissioned by James before moving
`settings.permissions.manage` out of the manager and director defaults: *"first
check who has the manager role on production, read-only, and whether anyone has
used it … unless that shows a real manager relying on it; if one does, stop and
tell me."*

## Method

`railway run --service Postgres` in the `production` environment, with
`PGOPTIONS=-c default_transaction_read_only=on` and an explicit
`BEGIN; SET TRANSACTION READ ONLY;` around every statement. The connection
string was expanded inside the `railway run` child process and never printed —
no credential transits a session (CLAUDE.md §7).

⚠️ **CONTROL FIRST, BECAUSE AN EMPTY ANSWER AND A BLIND PROBE READ THE SAME.**
The probe's first statement counts rows so a zero further down can be
distinguished from an instrument that cannot see:

    database `railway` · 4 companies · 19 users · 52 roles
    4,526 audit_logs rows · 4 user_permission_overrides rows

## Findings

### 1. Nobody holds `manager`. Anywhere.

Zero users on the `manager` role across all four tenants — `hopkins-fh`,
`st-marys`, `sunnycrest`, `testco`. The role exists on each (it is a system
role, seeded) and has never been assigned.

### 2. Two users hold `director`, and neither is a real person

| tenant | role | email | active | created |
|---|---|---|---|---|
| hopkins-fh | director | director1@hopkinsfh.example.com | yes | 2026-05-06 |
| hopkins-fh | director | director2@hopkinsfh.example.com | yes | 2026-05-06 |

Both are `seed_fh_demo` rows on `hopkins-fh`, which CLAUDE.md §7 names as the
**canonical synthetic funeral-home dev tenant** — not a customer. The
`.example.com` domain is the RFC 2606 documentation TLD the seed uses
deliberately.

### 3. No role has ever been edited

`audit_logs` where `entity_type = 'role'`: **0 rows.** Role writes are audited
as `created` / `updated` / `deleted` / `permissions_changed`
(`role_service.py:289,363,398,461`), so all four would appear here.

⚠️ Against 4,526 audit rows overall, this is a measured zero rather than a dark
channel — the instrument is demonstrably writing.

### 4. The per-user grant path, which is **not** audited

⚠️ `permission_service.grant_permission` / `revoke_permission` write
`user_permission_overrides` rows and call `log_action` **nowhere**. The rows are
the only record, so they were read directly:

| tenant | granted to | key | by | granter's role | date |
|---|---|---|---|---|---|
| testco | office_finance@testco.com | financials.view | admin@testco.com | admin | 2026-08-20 |
| testco | office_finance@testco.com | financials.ar.view | admin@testco.com | admin | 2026-08-20 |
| testco | office_finance@testco.com | financials.invoices.view | admin@testco.com | admin | 2026-08-20 |
| testco | office_finance@testco.com | invoice.approve | admin@testco.com | admin | 2026-08-20 |

All four by an **admin**, none by a manager or director, none of
`settings.permissions.manage`.

### 5. Which roles hold `settings.permissions.manage` today

`manager` and `director` on `hopkins-fh`, `st-marys` and `sunnycrest` — six
role rows, of which only the two Hopkins director rows have any user at all.

## Conclusion

**No real manager or director relies on `settings.permissions.manage`.** The
precondition James set for stopping is not met; the key moves to
`ADMIN_GRANTS_ONLY`.

⚠️ **AND THAT CHANGES THE SEED, NOT PRODUCTION.** `seed_default_roles` skips
roles that already exist, so the six existing `role_permissions` rows survive
this change. Deleting them needs a migration, which is not written here: the
only rows with a user behind them are two demo accounts on a synthetic tenant.

## A sixth answer, taken in the same pass

The two unregistered driver keys from PR #63 **do have production rows**:

    delivery.mark_delivered   4 role_permissions rows
    delivery.update_status    4 role_permissions rows
    orders.mark_delivered    10 role_permissions rows   (the real, registered key)

So removing them from `DRIVER_DEFAULT_PERMISSIONS` stops them being seeded onto
new roles and leaves the eight existing rows in place. They grant nothing —
nothing in `backend/app` or `frontend/src` reads either string, confirmed with
positive controls:

| key | backend files | frontend files |
|---|---|---|
| payroll.view | 7 | 5 | ← control |
| delivery.view | 5 | 5 | ← control |
| settings.permissions.manage | 2 | 1 | ← control |
| orders.mark_delivered | 1 | 0 |
| **delivery.mark_delivered** | **1** (its own definition) | **0** |
| **delivery.update_status** | **1** (its own definition) | **0** |

⚠️ Note in passing, not acted on: `orders.mark_delivered` is registered and
gated on by nothing either. It is a real permission nobody checks, which is a
lesser problem than a key that does not exist, and is not in this change's
scope.
