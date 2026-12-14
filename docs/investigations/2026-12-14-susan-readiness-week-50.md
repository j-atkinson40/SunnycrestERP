# Susan readiness: what stops week 50 running end to end today

**Read-only audit of production, 2026-12-14.** Tenant `sunnycrest`
(`090e7eeb-3fa4-4268-8d4a-a4602c61196f`), target week **50 — Saturday
2026-12-12** (Dec 6–12).

⚠️ **NOTHING WAS CHANGED, AND THAT IS ENFORCED RATHER THAN INTENDED.** The
connection sets `default_transaction_read_only = on`, and a **positive control
runs before a single row is read**: it attempts a write and requires it to
raise. Every run below reported

```
CONTROL OK — a write raised: 25006 cannot execute CREATE TABLE in a read-only transaction
```

A script that merely promised not to write would make "nothing was changed" an
absence, and an absence looks identical whether the guard works or not. No
credential was printed, formatted or returned at any point; the production
`DATABASE_URL` was injected into the subprocess by `railway run` and never
read into the session.

⚠️ **COLUMN AND TABLE NAMES WERE READ FROM `information_schema`, NOT GUESSED** —
after two queries failed on names I had assumed (`payroll_union_form_r115`
singular, `total_remittance`, `outgoing_copies.kind`). Each correction is noted
where it matters below.

---

## Where production is

| | |
|---|---|
| alembic head | **`r245_payroll_punch_changes`** |
| `payroll_hours_imports.superseded_at` | **absent** — `r246`/`r247` are unmerged (#81, #82) |
| `payroll_punch_changes` | present (#80 deployed) |

## What is already right

- **The payroll data switch is on.** `payroll_data_enabled: True`.
- **Two rule sets**, effective `2025-01-01` and `2026-11-09`; both cover week 50.
- **The payroll-only sign-in exists and is correct.** Role `payroll`,
  `limited_to_areas = ['payroll']`, permissions `payroll.view`,
  `payroll.approve`, `payroll.upload`. Held by **`ssbball40@gmail.com`** — your
  second account, not Susan's. The only other user is
  `jim.atkinson@sunnycrest.com` (admin).
- **The roster is loaded:** 30 people, 18 of them union members.

## What stops week 50

Every one of these is empty, not wrong:

| | measured |
|---|---|
| payroll weeks on record | **none at all** |
| Employee Hours imports | **none at all** |
| Punch Location imports | **none at all** |
| `payroll_hours_lines` | **0** |
| `payroll_punches` | **0** |
| **pay rates** | **0 rate rows for the tenant** |
| `payroll_status` set | **0 of 30** |
| union form settings (card 4) | all three **absent** |
| R‑115 filings | **none** |
| `outgoing_copies` | **0** |
| vacation entitlements | **0** |

**Register coverage.** One import, `Sunnycrest_Payroll_Register_2025-11-09_to_2026-11-09.pdf`,
loaded 2026‑11‑17, 1,275 checks. Check dates run **2025‑11‑13 → 2026‑11‑05**,
and November is partial — 24 checks against ~100/month before it:

```
2026-11  24      <- partial
2026-10 117
2026-09  98
2026-08  94
2026-07 126
2026-06  94
```

⚠️ **The 0 rates and the register are one fact, not two.** Card 2 writes rates
from the register as it loads it; the register on record was loaded before that
path existed, so the rates were never written. Re-loading it is what fills them.

⚠️ **"The six statuses" is 30 unset, not six.** `employee_status.py`'s own
docstring records *"measured on production 2026-11-21, 0 of 30"* — it is still
0 of 30. A NULL status does not crash anything: the R‑115's line 1 falls back
to counting checks **and warns that it did**, and `roster_coverage`'s
`if status in EXCUSED_STATUSES: continue` has still never once been taken. So
strictly only the people who are *not* active need a value — but line 1 keeps
warning until the rest are set too. **Which of the 30 need which status is
yours to say; the audit can only report that none of them has one.**

---

## The checklist, in order

Each step names the surface. Steps 1–2 are mine; 3 onward are yours.

| # | Do | Where | Why it is here |
|---|---|---|---|
| 1 | Merge **#81**, then **#82** | GitHub | #82 is the re-import fix and is stacked on #81. Without it, uploading a week twice doubles its hours on every pane. |
| 2 | Let the deploy land, confirm head is `r247` | Railway | `r246`/`r247` add the tick columns and the supersede. |
| 3 | **Re-upload the existing register** | Setup → **2 · Load the payroll register** | Writes the 30 missing pay rates. Nothing else resolves a rate, and every week with hours will otherwise show `missing_rate` for everybody. |
| 4 | **Upload a newer register, Nov 9 → now** | Setup → **2 · Load the payroll register** | Check dates stop at 2026‑11‑05 and November is partial. Without it Bridgeable does not know November's checks, new hires or current rates. |
| 5 | **Fill the union form's header** | Setup → **4 · The union form's header** | `payroll_union_local`, `payroll_union_plant`, `payroll_form_completed_by` are all absent. R‑115 cannot be filed without them. |
| 6 | **Set a payroll status** for everyone who is not active | A person's **member** or **timecard pane**, opened from the week table or the Focus | 0 of 30 set. Until then R‑115 line 1 counts checks and says so, and the excused-status branch never fires. |
| 7 | **Upload Employee Hours for weeks 49 and 50** | Weekly Focus → upload card | No week exists on production at all. Week 49 first, so week 50 has a prior week to compare against. |
| 8 | **Upload Punch Location for weeks 49 and 50** | Weekly Focus → upload card | 0 punches on record, so no early-departure or missed-punch finding can fire — and the clock-out changes depend on them. |
| 9 | Optional: **set who hours questions go to** | Setup → **6 · Hours questions go to** | `payroll_hours_questions_to` is absent, which means "Susan picks each time". That is a real configuration, not a gap — leave it unless you want Tom as the default. |
| 10 | **Run week 50 end to end as `ssbball40@gmail.com`** | the payroll-only sign-in | Nobody has run a current week on production as the payroll user. |
| 11 | **Invite Susan** | Admin → users | Only after 10 is clean. |

### Not blocking

- **Email intake** (card 5) — manual upload works.
- **Vacation entitlements** — 0 rows, and 2026's are entered by hand from the
  Vac Calc tab; next year's derive from the registers.
- **R‑115 October at $979.73** — ⚠️ there are **no filings on production**. That
  figure was matched elsewhere; filing October here needs steps 3–6 first.

---

## For the dues report (part 1)

`outgoing_copies` exists and is empty. Its column is **`document_kind`**, not
`kind`:

```
id, tenant_id, document_kind, subject, content, renderer, renderer_version,
made_by_user_id, made_at, left_as, sent_how, email_to, email_status
```

So the weekly dues copy is `document_kind = 'weekly_dues'`, alongside whatever
the union form already uses.
