"""Seed the week-44 walkthrough fixture — LOCAL ONLY, for the Playwright walk.

⚠️ **NOT A DEPLOY SEED, AND DELIBERATELY NOT IN THE SEED MANIFEST.** It turns
the payroll data switch ON and creates a user. Both are correct for a throwaway
local database and wrong everywhere else, so it is a script run by hand with an
explicit database in the environment.

⚠️ **NO REAL CREDENTIAL IS CREATED OR USED.** Nothing here touches Payentry or
a real identity.

⚠️ **CHANGED 2026-11-18 (PR C): THE USER CAN NOW SIGN IN, WITH A PUBLISHED
LOCAL-DEV PASSWORD.** The original wording is kept above because its intent is
unchanged, and here is what moved and why. It read: "The test user's password
hash is a literal that cannot be signed in with; the walk establishes its
session by injecting a token minted with the app's own signing key."

The PR C walk is *from sign-in* — the shell a user gets is chosen from the
`/auth/me` payload, and a walk that injects a token proves the shell works for a
session somebody else established. So this user now carries a hash of
`WALKTHROUGH_PASSWORD` below.

That constant is a LOCAL-DEV CONVENTION, not a secret: CLAUDE.md §7 already
publishes `admin@testco.com / TestAdmin123!` for exactly this purpose, this
script refuses to run with `ENVIRONMENT=production`, and the account exists only
in a throwaway database on `.example.com`. Token injection still works and the
older walk still uses it; this adds a door rather than removing one.

The fixture is built to produce the finding the walk is about: a union member
who is configured and active but absent from the hours export, which is
`configured_member_missing_from_export` — Stevenson's case.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date
from decimal import Decimal as D

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal                                  # noqa: E402
from app.models.company import Company                                 # noqa: E402
from app.models.payroll_report import (
    PayrollCheck,
    PayrollCheckLine,                                # noqa: E402
    PayrollHoursImport,
    PayrollHoursLine,
    PayrollRate,
    PayrollReportEmployee,
    PayrollRuleSet,
    PayrollWeek,
    PayrollWeekLine,
)
from app.models.role import Role                                       # noqa: E402
from app.models.role_permission import RolePermission                  # noqa: E402
from app.models.user import User                                       # noqa: E402
from app.core.security import hash_password                        # noqa: E402

#: ⚠️ A PUBLISHED LOCAL-DEV CREDENTIAL, in the same category as CLAUDE.md §7's
#: `admin@testco.com / TestAdmin123!`. It is in the repository on purpose: the
#: walk has to sign in, and a value generated at seed time would have to be
#: carried to the test runner by hand — which is the shape the credentials rule
#: exists to prevent. Guarded by this script's production refusal.
WALKTHROUGH_EMAIL = "susan.walkthrough@week44.example.com"
#: ⚠️ **AN ADMIN FOR THIS TENANT, BECAUSE A WALK NEEDS BOTH IDENTITIES.**
#: `focus-contrast.spec.ts` opens eleven Focus types: two as the payroll user
#: and nine `as: "admin"`. While this seed wrote into `testco` it borrowed that
#: tenant's `admin@testco.com`; on its own tenant there was no admin at all, so
#: the admin cases signed in nowhere and the kanban case timed out waiting for
#: a URL that never came. A fixture tenant standing in for testco needs
#: testco's shapes, not just its payroll user.
ADMIN_EMAIL = "admin@week44.example.com"
ADMIN_ID = "walk-week44-admin"
ADMIN_ROLE_ID = "walk-week44-admin-role"
WALKTHROUGH_PASSWORD = "WalkThrough123!"
from app.services.payroll import service as payroll_service            # noqa: E402
from app.services.payroll.data_gate import PAYROLL_DATA_ENABLED        # noqa: E402
from sqlalchemy import text                                            # noqa: E402

#: ⚠️ **ITS OWN TENANT, NOT `testco`.**
#:
#: James, 2026-12-10: *"The walk-through's demo seed shouldn't write into the
#: same test company the tests use, and money tests shouldn't share a company
#: with anything."*
#:
#: This script does two things no shared company should suffer: it **wipes** its
#: tenant's payroll rows — including `payroll_rule_sets`, the accountant's
#: rulebook — and it **commits** a register containing a deliberate one-cent
#: disagreement on `#9003`. Pointed at `testco`, the second half broke three
#: money tests in `test_payroll_note_lines.py` on every correctly-seeded
#: database (green in CI only because CI runs no seeds), and the first left
#: testco's rule-set state depending on whether a walk had been staged.
#:
#: A FIXED id and slug: the walk signs in by slug, the script is re-run between
#: attempts, and a per-run slug would be unfindable by the next run's wipe.
TENANT = "walk-week44"
SLUG = "walk-week44"
USER_ID = "walk-payroll-user"
ROLE_ID = "area-probe-walk-payroll"   # `area-probe-` is exempt from the
                                      # undeclared-areas membership test
WEEK_END = date(2026, 10, 31)
CHECK_DATE = date(2026, 11, 5)
IN_WEEK = date(2026, 10, 28)

#: (file number, name, reg, ot, rate, in the export?)
PEOPLE = [
    ("9001", "Coyne, Daniel",     "40.00", "0.00", "22.50", True),
    ("9002", "Hunt, Nikolas",     "32.00", "6.00", "24.00", True),
    ("9003", "Thurston, Raymond", "40.00", "2.00", "23.25", True),
    # ⚠️ The finding the walk is about: configured, active, union — and absent
    # from the hours export. No week line, no hours line.
    ("12008", "Stevenson, Marcus", None, None, "16.05", False),
]


#: ⚠️ **ADDED 2026-11-18, BECAUSE A DOCSTRING I WROTE CLAIMED IT ALREADY
#: EXISTED.** The PR C note above said "this script refuses to run with
#: `ENVIRONMENT=production`" as part of the argument for publishing a dev
#: password. It did not refuse anything — the claim was false when written, and
#: it was load-bearing for the decision it was justifying. Caught by grepping
#: for the guard the sentence named.
def _refuse_production() -> None:
    env = (os.environ.get("ENVIRONMENT") or "").strip().lower()
    if env == "production":
        raise SystemExit(
            "seed_week44_walkthrough refuses to run with ENVIRONMENT=production: "
            "it turns the payroll data switch on and creates a signable user."
        )


def main() -> int:
    _refuse_production()
    db = SessionLocal()
    try:
        # ⚠️ **ENSURES ITS OWN TENANT RATHER THAN REQUIRING ONE**, and sets
        # `vertical`. Omitting the vertical left it NULL, and
        # `edge_panel_templates` are keyed per vertical — so
        # `GET /edge-panel/resolve` 404'd and the walk failed its
        # no-unexpected-failed-requests assertion five steps in, looking like a
        # product bug. testco is `manufacturing`; this tenant stands in for it.
        co = db.query(Company).filter(Company.id == TENANT).first()
        if co is None:
            co = Company(id=TENANT, name="Week 44 Walkthrough", slug=SLUG,
                         vertical="manufacturing")
            db.add(co)
            db.flush()
            print(f"created tenant {SLUG}")

        # ── wipe anything this script made before ────────────────────────
        db.execute(text("DELETE FROM payroll_hour_corrections WHERE tenant_id=:t"), {"t": TENANT})
        db.execute(text("DELETE FROM payroll_week_decisions WHERE tenant_id=:t"), {"t": TENANT})
        db.execute(text("DELETE FROM payroll_week_results WHERE week_id IN "
                        "(SELECT id FROM payroll_weeks WHERE tenant_id=:t)"), {"t": TENANT})
        db.execute(text("DELETE FROM payroll_week_lines WHERE week_id IN "
                        "(SELECT id FROM payroll_weeks WHERE tenant_id=:t)"), {"t": TENANT})
        db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t"), {"t": TENANT})
        db.execute(text("DELETE FROM payroll_hours_lines WHERE tenant_id=:t"), {"t": TENANT})
        db.execute(text("DELETE FROM payroll_hours_imports WHERE tenant_id=:t"), {"t": TENANT})
        db.execute(text("DELETE FROM payroll_rates WHERE employee_id IN "
                        "(SELECT id FROM payroll_report_employees WHERE tenant_id=:t)"), {"t": TENANT})
        db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id=:t"), {"t": TENANT})
        db.execute(text("DELETE FROM outgoing_copies WHERE tenant_id=:t"), {"t": TENANT})
        db.execute(text("DELETE FROM payroll_union_forms_r115 WHERE tenant_id=:t"), {"t": TENANT})
        db.execute(text("DELETE FROM payroll_check_lines WHERE tenant_id=:t"), {"t": TENANT})
        db.execute(text("DELETE FROM payroll_checks WHERE tenant_id=:t"), {"t": TENANT})
        db.execute(text("DELETE FROM payroll_rule_sets WHERE tenant_id=:t"), {"t": TENANT})
        db.execute(text("DELETE FROM note_fragment_renders WHERE user_id=:u"), {"u": USER_ID})
        db.execute(text("DELETE FROM daily_notes WHERE user_id=:u"), {"u": USER_ID})
        db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": USER_ID})
        db.execute(text("DELETE FROM users WHERE id=:u"), {"u": USER_ID})
        db.execute(text("DELETE FROM note_fragment_renders WHERE user_id=:u"), {"u": ADMIN_ID})
        db.execute(text("DELETE FROM daily_notes WHERE user_id=:u"), {"u": ADMIN_ID})
        db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": ADMIN_ID})
        db.execute(text("DELETE FROM users WHERE id=:u"), {"u": ADMIN_ID})
        db.execute(text("DELETE FROM role_permissions WHERE role_id=:r"), {"r": ADMIN_ROLE_ID})
        db.execute(text("DELETE FROM roles WHERE id=:r"), {"r": ADMIN_ROLE_ID})
        db.execute(text("DELETE FROM role_permissions WHERE role_id=:r"), {"r": ROLE_ID})
        db.execute(text("DELETE FROM roles WHERE id=:r"), {"r": ROLE_ID})
        db.commit()

        # ── the switch, on for this tenant only ──────────────────────────
        co.set_setting(PAYROLL_DATA_ENABLED, True)

        # ── Susan's role: area-limited to payroll, change level ──────────
        db.add(Role(id=ROLE_ID, company_id=TENANT, name="Payroll (walkthrough)",
                    slug="area-probe-walk-payroll", is_system=False, is_active=True,
                    limited_to_areas=["payroll"]))
        db.flush()
        for key in ("payroll.view", "payroll.approve", "payroll.upload"):
            db.add(RolePermission(role_id=ROLE_ID, permission_key=key))
        db.add(User(id=USER_ID, email=WALKTHROUGH_EMAIL,
                    hashed_password=hash_password(WALKTHROUGH_PASSWORD),
                    first_name="Susan", last_name="Walkthrough",
                    role_id=ROLE_ID, company_id=TENANT))

        # ⚠️ **`slug="admin"` AND `is_system=True` ARE WHAT MAKE IT AN ADMIN.**
        # `permission_service` resolves the wildcard on exactly that pair
        # (`role.is_system and role.slug == "admin"`), not on a permission row
        # — so a role named "Admin" with every key listed would still not be
        # one. Read off the resolver rather than guessed.
        db.add(Role(id=ADMIN_ROLE_ID, company_id=TENANT, name="Admin",
                    slug="admin", is_system=True, is_active=True,
                    limited_to_areas=None))
        db.flush()
        db.add(User(id=ADMIN_ID, email=ADMIN_EMAIL,
                    hashed_password=hash_password(WALKTHROUGH_PASSWORD),
                    first_name="Admin", last_name="Walkthrough",
                    role_id=ADMIN_ROLE_ID, company_id=TENANT))

        db.add(PayrollRuleSet(id=str(uuid.uuid4()), tenant_id=TENANT,
                              effective_date=date(2026, 1, 1)))

        emp_ids = {}
        for fn, name, _reg, _ot, rate, _in_export in PEOPLE:
            e = PayrollReportEmployee(
                id=str(uuid.uuid4()), tenant_id=TENANT, payentry_file_number=fn,
                display_name=name, dept="PRECAST", is_union_member=True,
                active=True, initiation_fee_due=False,
            )
            db.add(e)
            db.flush()
            emp_ids[fn] = e.id
            db.add(PayrollRate(id=str(uuid.uuid4()), employee_id=e.id,
                               reg_rate=D(rate), ot_rate=D(rate) * D("1.5"),
                               effective_date=date(2026, 1, 1)))

        # ── Payroll 5b: a register month for the union form ─────────────
        #
        # ⚠️ **THE MONTH IS DERIVED FROM TODAY, NOT TYPED.** The note line and
        # the Opas entry both open `current_form_period(today)` — the latest
        # month whose last check has been issued. A fixed month would stop
        # matching them the moment the calendar moved past it, and the walk
        # would open a form with no data while every assertion still passed.
        from app.services.payroll.r115_schedule import (
            check_dates_in,
            current_form_period,
        )

        form_year, form_month = current_form_period(date.today())
        check_dates = check_dates_in(form_year, form_month)
        # ⚠️ **THE FIXTURE'S SIZE IS A FUNCTION OF THE CALENDAR**, so the seed
        # states its own totals rather than leaving a walk to hard-code them.
        # October 2026 has five check dates and November has four; the
        # union-form walk asserted `13950.00` from a run stamped in a
        # five-date month and went red on 2026-12-09 in a four-date one
        # (13950 / 5 * 4 = 11160 exactly). Same class as the six
        # calendar-dependent backend tests fixed in #56: a check that reads
        # today's date passes or fails on which month somebody runs it in.
        _expect_earnings = D("0.00")
        _expect_dues = D("0.00")
        # Three of the four are paid every check date with dues deducted;
        # Stevenson is on the roster and not paid, so line 1 and line 2 differ
        # and the walk can see a real unit count rather than two equal numbers.
        for fn, _name, _reg, _ot, rate, in_export in PEOPLE:
            if not in_export:
                continue
            for i, when in enumerate(check_dates):
                cid = str(uuid.uuid4())
                db.add(PayrollCheck(
                    id=cid, tenant_id=TENANT, emp_id=fn,
                    person=dict((p[0], p[1]) for p in PEOPLE)[fn],
                    check_number=f"WALK-{fn}-{i}", check_date=when,
                    source_page=0))
                db.add(PayrollCheckLine(
                    id=str(uuid.uuid4()), tenant_id=TENANT, check_id=cid,
                    kind="earning", code="Reg", hours=D("40.00"),
                    amount=D(rate) * D("40.00")))
                # Dues as the rules would take them: min(a,b) + c.
                wage = D(rate) * D("40.00")
                a = (wage * D("0.0145")).quantize(D("0.01"))
                b = ((wage / D("40.00")) * D("0.6461")).quantize(D("0.01"))
                c = (D("40.00") * D("0.02")).quantize(D("0.01"))
                db.add(PayrollCheckLine(
                    id=str(uuid.uuid4()), tenant_id=TENANT, check_id=cid,
                    kind="deduction", code="Union", amount=min(a, b) + c))
                _expect_earnings += wage
                _expect_dues += min(a, b) + c

        # ⚠️ **SOMEBODY THE REGISTER HAS PAID WITH NO ROSTER ROW, ON PURPOSE.**
        # This is the subject `person-walkthrough` step 6 needs, and it is
        # seeded HERE rather than in the walk's shell so the fixture cannot go
        # missing from one caller and not another — the gap that reproduced
        # itself an hour later the last time a harness was patched where it
        # happened to be standing.
        #
        # Deliberately NOT added to `payroll_report_employees`: the whole
        # point of the control is to create that row. The seed's own cleanup
        # deletes every check for this tenant, so re-runs start clean.
        for i, when in enumerate(check_dates):
            cid = str(uuid.uuid4())
            db.add(PayrollCheck(
                id=cid, tenant_id=TENANT, emp_id="WALK-REG",
                person="Walkregister, Pat", check_number=f"WALK-REG-{i}",
                check_date=when, source_page=0))
            db.add(PayrollCheckLine(
                id=str(uuid.uuid4()), tenant_id=TENANT, check_id=cid,
                kind="earning", code="Reg", hours=D("40.00"),
                amount=D("800.00")))
            # ⚠️ A Union deduction on the LAST check only — the real shape
            # #38 Leopardi has on production, where one dues line out of six
            # checks is what proves membership.
            if i == len(check_dates) - 1:
                db.add(PayrollCheckLine(
                    id=str(uuid.uuid4()), tenant_id=TENANT, check_id=cid,
                    kind="deduction", code="Union", amount=D("12.40")))
                # ⚠️ **ONLY THE DUES-BEARING CHECK COUNTS TOWARD LINE 4, AND
                # THIS FIXTURE IS THE FIRST THAT CAN SHOW IT.** R-115 line 4 is
                # "sum of dues WAGE", not sum of earnings. Every other seeded
                # person has dues on EVERY check, so for them the two are the
                # same number and no fixture could tell them apart. This person
                # has dues on one check of four — and counting all four put the
                # seed 2,400 above what the form reports, which is how the rule
                # surfaced at all.
                _expect_earnings += D("800.00")
                _expect_dues += D("12.40")

        hours_import = PayrollHoursImport(
            id=str(uuid.uuid4()), tenant_id=TENANT, source_kind="employee_hours",
            file_sha256="0" * 64, filename="walkthrough-employee-hours.pdf",
            week_end_date=WEEK_END, rows_parsed=3, report={},
        )
        db.add(hours_import)
        db.flush()

        week = PayrollWeek(id=str(uuid.uuid4()), tenant_id=TENANT, week_number=44,
                           week_end_date=WEEK_END, check_date=CHECK_DATE,
                           status="imported")
        db.add(week)
        db.flush()

        for fn, name, reg, ot, _rate, in_export in PEOPLE:
            if not in_export:
                continue
            db.add(PayrollWeekLine(id=str(uuid.uuid4()), week_id=week.id,
                                   employee_id=emp_ids[fn],
                                   reg_hrs=D(reg), ot_hrs=D(ot)))
            db.add(PayrollHoursLine(
                id=str(uuid.uuid4()), tenant_id=TENANT, import_id=hours_import.id,
                week_end_date=WEEK_END, emp_id=fn, name=name,
                work_date=IN_WEEK, pay_type="REG", hours=D("8.00")))
        db.commit()

        payroll_service.calculate_week(db, week)
        db.commit()

        # ⚠️ Checked through `week_focus`, which is what the SCREEN reads —
        # not through `calculate_week`, which does not raise the roster
        # mismatch at all. Checking the wrong source is how this control first
        # reported "(none)" for a fixture that was correct.
        from app.services.payroll import week_focus as wf

        focus = wf.week_focus(db, week)
        codes = sorted({f["code"] for f in focus["findings"]})

        # ⚠️ **AND READING THE FOCUS DESTROYED THE WEEK'S STORED RESULTS, SO
        # THEY ARE RECOMPUTED HERE. THIS IS A WORKAROUND FOR A PRODUCT DEFECT,
        # NOT A FIX — see the report that goes with this commit.**
        #
        # Measured 2026-12-10: 3 rows in `payroll_week_results` immediately
        # after `calculate_week(... persist=True)`, **0** immediately after
        # `wf.week_focus(db, week)`, still 0 after a commit and in a fresh
        # session. The cause is in `payroll_service.calculate_week`: the
        # `DELETE FROM payroll_week_results WHERE week_id = …` sits OUTSIDE the
        # `if persist:` guard that controls the re-INSERT. So the read-only
        # path — which `week_focus` runs on EVERY open of the weekly-payroll
        # Focus — clears the stored results and writes nothing back.
        #
        # The consequence for this fixture: `weekly_dues_detail` had no rows,
        # so the note's dues line was absent and the walk failed on it. The
        # consequence in production is the same line disappearing from Susan's
        # note once anybody opens the Focus, which is why this is reported
        # rather than patched behind a seed.
        #
        # Re-persisting is safe here and is NOT a substitute for the fix: a
        # seed may legitimately leave its fixture calculated.
        payroll_service.calculate_week(db, week)
        db.commit()
        _results = db.execute(text(
            "SELECT count(*) FROM payroll_week_results WHERE week_id=:w"),
            {"w": week.id}).scalar()
        assert _results > 0, (
            "the week has no stored results, so the dues line will be absent "
            "from the note — see the comment above")
        print(f"week_results={_results}")
        print(f"week_id={week.id}")
        print(f"user_id={USER_ID}")
        print(f"company_id={TENANT}")
        print(f"slug={SLUG}")
        print(f"admin_email={ADMIN_EMAIL}")
        print(f"status={week.status}")
        print(f"flag_codes={','.join(codes) or '(none)'}")
        # ⚠️ The R-115 figures this fixture implies, stated by the thing that
        # built it. The union-form walk reads these instead of hard-coding
        # them — see the note by `check_dates` above for what that cost.
        print(f"expect_total_earnings={_expect_earnings:.2f}")
        print(f"expect_total_remittance={_expect_dues:.2f}")
        print(f"check_dates={len(check_dates)}")

        # ── the CURRENT week, awaiting its hours ─────────────────────────
        #
        # James, 2026-12-10: *"Make the seed also create the current week
        # awaiting hours."*
        #
        # ⚠️ **AND "AWAITING HOURS" IS THE ABSENCE OF A ROW, NOT A ROW WITH
        # THAT STATUS.** My first version added a `payroll_weeks` row with
        # `status="awaiting_hours"` and the insert was REFUSED:
        # `ck_payroll_week_status` admits only `imported`, `calculated`,
        # `approved`. The week row is CREATED BY THE UPLOAD — which is what
        # `_payroll_week_open_condition` already says of its subject ("that
        # week has no row — the row is created by the upload the line is
        # asking for").
        #
        # ⚠️ **SO THE FRAGMENT'S OWN GUARD HAS AN UNREACHABLE BRANCH, AND IT
        # IS NOT THIS SCRIPT'S TO FIX.** `platform_defaults.py:691` reads
        # `row.status not in ("awaiting_hours", "created")` — neither value is
        # writable, nothing in `app/` or `alembic/` writes either, and the
        # database holds none. The comment above it describes a row with no
        # lines still meaning "no hours", which cannot exist. Reported rather
        # than changed here.
        #
        # What this block therefore does is ASSERT the awaiting state rather
        # than construct it: no row and no import for the current payroll week,
        # which is what a tenant mid-week actually looks like and what makes
        # the note's open-week line render and the Focus offer the upload.
        from app.services.payroll.rules import DEFAULT_RULES
        from app.services.payroll.week_calendar import current_payroll_week

        _cur = current_payroll_week(
            date.today(),
            cutoff_weekday=DEFAULT_RULES.payentry_cutoff_weekday,
            cutoff_time=DEFAULT_RULES.payentry_cutoff_time,
            expected_weekday=DEFAULT_RULES.hours_expected_weekday,
            expected_time=DEFAULT_RULES.hours_expected_time,
        )
        if _cur.week_end_date == WEEK_END:
            # ⚠️ Said out loud rather than skipped silently: for one week a
            # year the historical fixture IS the current week, and a reader
            # seeing no `current_week_end` line needs to know why.
            print("current_week_end=(week 44 IS the current week today)")
        else:
            db.execute(text(
                "DELETE FROM payroll_hours_lines WHERE tenant_id=:t "
                "AND week_end_date=:w"), {"t": TENANT, "w": _cur.week_end_date})
            db.execute(text(
                "DELETE FROM payroll_hours_imports WHERE tenant_id=:t "
                "AND week_end_date=:w"), {"t": TENANT, "w": _cur.week_end_date})
            db.execute(text(
                "DELETE FROM payroll_week_lines WHERE week_id IN (SELECT id "
                "FROM payroll_weeks WHERE tenant_id=:t AND week_end_date=:w)"),
                {"t": TENANT, "w": _cur.week_end_date})
            db.execute(text(
                "DELETE FROM payroll_weeks WHERE tenant_id=:t "
                "AND week_end_date=:w"), {"t": TENANT, "w": _cur.week_end_date})
            db.commit()
            # The control: it really is absent, so the walk is not told a state
            # the database does not hold.
            left = db.execute(text(
                "SELECT count(*) FROM payroll_weeks WHERE tenant_id=:t "
                "AND week_end_date=:w"),
                {"t": TENANT, "w": _cur.week_end_date}).scalar()
            assert left == 0, f"current week still has {left} row(s)"
            print(f"current_week_end={_cur.week_end_date.isoformat()}")
            print("current_week_state=awaiting_hours (no row, no import)")
        if "configured_member_missing_from_export" not in codes:
            # ⚠️ A control. The walk is ABOUT this finding; if the fixture
            # stopped producing it the walk would still pass while testing
            # nothing, so the seed refuses instead.
            print("FAIL: the fixture did not produce "
                  "configured_member_missing_from_export")
            return 1
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
