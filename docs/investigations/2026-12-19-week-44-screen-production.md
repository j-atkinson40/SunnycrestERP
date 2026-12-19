# Week 44 on production: why the screen says what it says

**2026-12-19, read-only against production (`4bed7ea3`).** Week 44 uploaded by
the payroll user at 13:13:30 UTC. Every identifier below is read from the
database. Nothing was written.

## ⚠️ The headline: the week was never CALCULATED, and nothing in the UI can

```
payroll_weeks.status        = 'imported'
payroll_weeks.calculated_at = NULL
payroll_week_results        = 0 rows
```

`POST /weeks/{week_id}/calculate` exists and works. **Its only callers are
tests**: `register-match-walkthrough.spec.ts:325` and
`tests/e2e/payroll-dues-week44.spec.ts`, both of which POST it directly. The
one `/calculate` call in the frontend source is `finance-charges`, a different
feature. **There is no control on any payroll screen that calculates a week.**

⚠️ **THIS IS WHY EVERY WALK WAS GREEN WHILE THE REAL SCREEN IS STUCK.** The
walk reaches the calculated state through the API, which is a path Susan does
not have. CLAUDE.md §11 names this exactly — *complete machinery behind an
unprovisioned entrance*, and *the instrumented path is not where the traffic
goes*. The machinery is correct; nobody can start it.

It explains, on its own:

- **dues $0.00** — dues come from stored results, and there are none
- **"No people on week 44 yet"** — `dues.members.length === 0`, same cause
- **"7 of 7"** — see (c)
- and approval would refuse: `approve_week` requires status `calculated`

## (a) Employee "10" is **Mclaurin, Karl** — ⚠️ NOT Leopardi

| | |
|---|---|
| roster row | `payentry_file_number = '10'`, `display_name = 'Mclaurin,, Karl'` |
| `is_union_member` | **True** |
| `active` | **True** |
| `payroll_status` | **NULL** |
| last paid (register) | **2026-01-29** — 9 months before week 44 |
| hours in week 44 | **none** |

**Leopardi is #38** — `Leopardi,, Mariesa E`, present in the register, **not on
the roster at all**. She is the person with no roster row; she is a different
person from the one the finding names.

**Why a number and not a name:** `validation.py:151` builds the flag as
`ValidationFlag.of("configured_member_missing_from_export", file_number=…,
employee_id=…)`. It carries the file number and the row id and **never the
display name**, so every surface downstream can only print a number.

⚠️ **And the finding is mechanically right and practically useless.** Its rule
is `is_union_member AND active`, minus the export. Mclaurin satisfies it
because nobody recorded that he stopped being paid in January — `payroll_status`
is NULL for **all 30** roster rows. The question Susan is being asked is
"why is this active union member missing?", about somebody who last drew a
cheque nine months ago.

## (b) Union status has exactly ONE source. The data is what differs.

Both readers use `payroll_report_employees.is_union_member`:

- the finding — `validation.py:147-149`
- the dues — `dues_eligibility.py:121`

There is no second source, so the two halves of the screen are not disagreeing
with each other; they are both reporting the same field, which says:

| | roster `is_union_member` |
|---|---|
| **True** | 18 of 30 |
| **False** | 12 of 30 — incl. Sanchez #14, Campanello #18, DiGenova #20, Levine #21, Reilley #22, McAuliffe #31, **Davis #37** |

`union_join_date`, `probation_end_date`, `dues_card_signed_date` and
`payroll_status` are **NULL for all 30**.

### Cross-checked against what Payentry actually deducted

`Union` is the only union-dues code in the register (691 lines, 20 people,
$11,042.57 over 57 check dates). Every one of the 18 roster `True` rows has
Union deductions — **the roster is right about everyone it says yes to**. Two
people have Union deductions and are not marked:

| # | name | Union deductions | first/last |
|---|---|---:|---|
| **37** | Davis, Patrick J | **1** | 2026-12-10 |
| **38** | Leopardi, Mariesa E | **1** | 2026-12-10 |

Both start on the most recent check — consistent with new members who have just
begun paying, which matches what was already known about Davis being a union
hire on probation.

⚠️ **Sanchez #14, Levine #21 and McAuliffe #31 have NEVER had a union
deduction** — not once in 57 check dates. Their deductions are `MedicalPT`,
`Kloan`, `CellReimb`, `Roth401K`. This contradicts "they are members" and the
contradiction is not mine to resolve: either the roster is wrong or Payentry
has been failing to deduct their dues for a year, and those are very different
problems.

## (c) Why 7 in the dues section when 25 loaded

`on_the_week = members_total + len(no_dues)` (`week_focus.py:778`).

- `members_total` comes from stored results → **0**, because the week is not calculated
- `no_dues` is computed from eligibility over the week's lines → **7**

So "7 of 7" is 0 + 7. The 7 are exactly the people with hours whose
`is_union_member` is False: Sanchez, Campanello, DiGenova, Levine, Reilley,
McAuliffe, Davis. **11 union members do have hours this week** and will appear
with dues the moment the week is calculated.

## (d) "No people on week 44 yet" vs "25 people, 708.61 hours"

Both true, about different things, and neither says which:

- **25** is the file's own list — `report.emp_ids` has 25 entries, of which
  **7 are `listed_without_hours`** (Leopardi 38, Thurston 15, Staring 29,
  Atkinson J 24, Stevenson 25, Atkinson B 23, Baran-Corgnell 17), leaving
  **18 with hours**. `payroll_hours_lines` = 170 rows across 18 people;
  `payroll_week_lines` = 18. Consistent.
- **"No people"** is `dues.members.length === 0` — the calculated results,
  which do not exist.

⚠️ Its sentence then says *"Upload the Employee Hours file above to start the
week"* — to somebody who has just uploaded it. The condition is right and the
remedy it names is wrong.

## (e) The doubled comma is in the STORED data, from the REGISTER parser

| | containing `,,` |
|---|---|
| `payroll_report_employees.display_name` | **30 of 30** |
| `payroll_checks.person` | **1,415 of 1,415** |

⚠️ **The hours parser is clean.** The same import's `names_by_emp` holds
`'Sanchez Jr, Roberto'`, `'Leopardi, Mariesa'` — one comma. So the defect is in
the register parser, and the roster inherited it because the roster was built
by reconciling against the register. Fixing the display alone would hide a
parser writing bad data into every new row.

## What the import already found, and nobody was shown

The upload recorded 11 non-blocking findings, including exactly the questions
expected for this week:

```
emp 14 REG: hours file 34.00, register 32.0000  (diff  2.0000)   Sanchez
emp 14 OT1: hours file 0,     register  2.0000  (diff -2.0000)   Sanchez
emp 21 OT1: hours file 5.50,  register  5.0000  (diff  0.5000)   Levine
emp 31 OT1: hours file 2.47,  register  1.9700  (diff  0.5000)   McAuliffe
```

They are in `payroll_hours_imports.report` and reach no surface.

## The exact list, for James to decide on

**Roster data (production writes are his):**

1. `#37 Davis, Patrick J` → `is_union_member = true`. Evidence: Union deduction
   2026-12-10.
2. `#38 Leopardi, Mariesa E` → **no roster row exists**; needs one, with
   `is_union_member = true`. Evidence: Union deduction 2026-12-10.
3. `#10 Mclaurin, Karl` → `payroll_status` recording that he left; last paid
   2026-01-29. Also `#8 Johnson` (2025-12-31), `#33 Pille` (2026-05-14),
   `#34 Reeves` (2026-04-30), `#5 Baran` (2026-06-25), `#19 Klock`
   (2026-10-01) — all active, none paid recently.
4. ⚠️ `#14 Sanchez`, `#21 Levine`, `#31 McAuliffe` → **do not change on my
   word.** The register says they have never paid dues. James says they are
   members. One of those is wrong and it matters either way.

**Code (branch, after his reply):** the calculate entrance is the first thing;
everything else on the screen is downstream of a week that cannot be
calculated.
