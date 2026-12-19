# Why the week picker shows only week 50: no hours file has ever reached production

**2026-12-18, read-only against production (`4bed7ea3`).** Raised by James
after #92 deployed: as the payroll-only user, Opas `week 44` opened the right
header (*Week 44 · 2026-10-25 to 2026-10-31*) but said *"No hours for week 44
yet"*, and the picker listed only *Week 50 · this week · no hours*.

He named three possibilities. It is **none of them**, and the fourth is
simpler: **the hours upload never happened in production.**

## ⚠️ The read-only control was wrong TWICE before it was right

Recorded first because the findings are worth nothing without it, and because
both wrong versions *looked* like working controls.

1. **`CREATE TEMP TABLE` as the probe.** PostgreSQL ALLOWS temporary tables
   inside a read-only transaction — a read-only transaction forbids changes to
   *non-temporary* tables, not every write to disk. The probe reported "a write
   SUCCEEDED — this session is NOT read-only" about a session that may well
   have been locked down. It condemned the session for doing a permitted thing.
2. **`SET default_transaction_read_only = on` through the connection.**
   SQLAlchemy had already auto-begun a transaction, and that setting governs
   transactions begun *afterwards*. `SHOW default_transaction_read_only`
   returned `on` — agreeing with the intent, and **the session could still
   write**: an `UPDATE` on a real table succeeded.

The working form sets it at **connection startup**, before any transaction can
exist, and proves it with an `UPDATE` on a real table that must be refused:

```python
create_engine(url, connect_args={"options": "-c default_transaction_read_only=on"})
# then, and only then:
UPDATE companies SET name = name WHERE 1 = 0   -- must raise
```

⚠️ **`SHOW` returning the value you wanted is not evidence the value is in
force.** That is the whole lesson of (2), and it is the one that would have let
a write through.

## What production actually holds

| table | Sunnycrest rows |
|---|---:|
| `payroll_checks` | **1,415** |
| `payroll_check_lines` | **12,858** |
| `payroll_register_imports` | **4** |
| `payroll_report_employees` | 30 |
| `payroll_rule_sets` | 2 |
| `payroll_rates` | 55 (all tenants) |
| **`payroll_weeks`** | **0** |
| `payroll_week_lines` · `payroll_week_results` · `payroll_week_decisions` · `payroll_week_misc` | **0** |
| `payroll_hours_imports` · `payroll_hours_lines` · `payroll_hours_questions` | **0** |
| `payroll_punches` · `payroll_punch_changes` | **0** |

`payroll_weeks` is empty **across every tenant**, not just Sunnycrest.

## The four imports are all REGISTERS. None is an Employee Hours file.

| filename | pages | parsed | inserted | duplicate |
|---|---:|---:|---:|---:|
| `Sunnycrest_Payroll_Register_2025-11-09_to_2026-11-09.pdf` | 262 | 1275 | **1275** | 0 |
| `Sunnycrest_Payroll_Register_2025-11-09_to_2026-11-09.pdf` | 262 | 1275 | 0 | 1275 |
| `ReportFile.pdf` | 36 | 164 | **140** | 24 |
| `Sunnycrest_Payroll_Register_2025-11-09_to_2026-11-09.pdf` | 262 | 1275 | 0 | 1275 |

⚠️ **A register and an Employee Hours export do different things.** A register
upload writes `payroll_checks` — what Payentry *paid*, historically. Only an
**Employee Hours** upload creates a `payroll_weeks` row, and that row is what
the Focus and the picker are about. Card 2 has been used four times; the weekly
hours upload has been used zero times.

## It was not deleted

Six payroll audit rows exist in total, all `payroll_register_imported`,
`payroll_register_people_reconciled` or `payroll_data_enabled_changed`. There is
no week creation and no week deletion, so there is nothing for #81 to have
removed. The register covers **57 distinct check dates, 2025-11-13 to
2026-12-10** — a year of pay history, untouched.

## Where the $178.43 came from

The week-44 dues work — `$178.43` members-only, Sanchez, the two lunches,
Stevenson — ran against the **local walk tenant** (`walk-week44`, database
`note5a_clean`), using the real export files read in place and never committed.
That is what those PRs always said. None of it was ever production data.

⚠️ This is the part worth being blunt about: *"Claude Code worked through its
dues"* and *"you uploaded a week's Payentry data"* are both true, and they
happened in **different databases**. Nothing is missing.

## Is the picker or its permissions at fault? No.

`weeks_for_picker(tenant=sunnycrest, today=2026-12-18)` run against production
read-only returns exactly one entry:

```
week 50  end=2026-12-12  status=awaiting_hours  week_id=None  is_current=True
```

Which is correct: zero rows, plus the synthesised current week. **The function
takes a tenant and a date — not a user — so every caller gets the same list.**
Area and permission decide only whether the *route* answers at all, and the
payroll role clears both:

| role | areas | payroll permissions |
|---|---|---|
| `payroll` (ssbball40@gmail.com) | `['payroll']` | `payroll.view`, `payroll.upload`, `payroll.approve` |
| `admin` (jim.atkinson@sunnycrest.com) | `None` | **none** |

⚠️ **The admin role holds no payroll permissions at all**, so `/weeks/index`
would refuse *him* and answer *her*. That is the opposite of the suspected bug,
and it is working as designed — but it means "check it as admin" is not a
comparison that can be made.

## The smallest fix

**None in code.** Upload a week of Employee Hours as the payroll user, and the
week row, the Focus and the picker entry all follow. #92 behaved correctly
throughout; it was reporting an empty table accurately.

The one honest gap is that *"No hours for week 44 yet"* does not distinguish
**"this week has not been uploaded"** from **"no week has ever been uploaded"**,
and on a tenant with a year of register history that reads like loss. If
anything changes, that sentence is the candidate — not the picker.

## Week numbering: the workbook agrees with Bridgeable

- Susan's `Input` tab: `WEEK NO: 44`, `WEEK END: 2026-10-31`, `CHECK DATE:
  2026-11-05`. Bridgeable derives 44 for that Saturday. **They agree.**
- ⚠️ **The workbook cannot answer for Nov 7.** It is a single-week template,
  overwritten each week — the only 2026 dates anywhere in the file are
  `2026-10-31` (Input, Dues, Emp'ee Dues) and the `2026-11-05` check date.
  There is no Nov 7 row to read.
- It is bracketed by James's own two anchors, which agree with Bridgeable at
  both ends: week **44** ends Oct 31, and he independently called Nov 8–14
  week **46**. That leaves Nov 1–7 as week **45**, which is what Bridgeable
  says. No discrepancy to fix.

---

## Proposed canon: a read-only control is a write that must fail

**Set it at connection START, and prove it with a write to a real table. A
`SHOW` that agrees with you is not proof.**

Three forms were tried here. Two looked like working controls:

| form | what it actually tested | verdict |
|---|---|---|
| `CREATE TEMP TABLE` | something PostgreSQL **permits** read-only | condemned a possibly-fine session |
| `SET default_transaction_read_only = on` through the connection | the flag's **value**, not its force | `SHOW` said `on`; an `UPDATE` **succeeded** |
| `connect_args={"options": "-c default_transaction_read_only=on"}` + `UPDATE … WHERE 1=0` | whether a write **raises** | the only one that discriminates |

⚠️ **The second is the dangerous one, and it is dangerous for a reason that
generalises past Postgres.** The setting governs transactions begun *after* it
is applied; SQLAlchemy had already auto-begun one. So the system reported the
value that had been asked for, truthfully, while the behaviour it names was not
in force. **Reading back a setting confirms the setting was accepted. It says
nothing about whether it applies to the work you are about to do.**

⚠️ **And the first is the shape §11 already names**: a control that cannot
distinguish itself from a failure. "A write succeeded" and "a permitted write
succeeded" are the same observation.

**The test, before trusting any read-only session:**

> Did something I was not allowed to do actually RAISE — on a real table, in
> this connection, just now?

If the answer is a flag's value rather than a refusal, there is no control.

⚠️ **The control must also be harmless if it runs**, because the whole premise
is that it might. `UPDATE companies SET name = name WHERE 1 = 0` is a write the
server must refuse, that matches no row, and whose value is each row's own.
Proven afterwards by reading `xmin` — every row was last written 202,494
transactions earlier. A control that would do damage in the world where it
succeeds is a gamble, not a check.

Kin to §11 *Absent signal* and *An instrument that cannot see returns what a
true absence returns*: here the instrument reported the answer it was given
rather than the state of the world.

---

## Proposed change, and nothing else

**"No hours for week N yet" does not distinguish a single missing week from a
tenant that has never uploaded one.** A week row is created BY the hours
upload, so zero rows means no week has ever been uploaded — and on a tenant
with a year of register history that reads as loss. It read that way twice.

When no week row exists at all:

> No weekly hours have been uploaded yet. Upload this week's Employee Hours
> from Payentry to start.

The per-week sentence stays for a single missing week. ⚠️ An **unread** list
keeps the per-week wording: claiming "nothing has ever been uploaded" from a
failed read would be the strongest available sentence on the weakest available
evidence.
