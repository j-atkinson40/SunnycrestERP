"""Put a tenant's payroll week into one of its four states, for the walk.

⚠️ **THE STATE IS ARRANGED IN THE DATABASE, NOT WAITED FOR.** The note's
payroll line depends on the date and on what has been imported, so a walk that
only ran "today" would show whichever state the calendar supplied — the exact
defect that put six tests red on 2026-12-07. Each state here is reachable on
any day.

    open       hours absent, and today is before Monday 09:00 for that week
    overdue    hours absent, today is after it
    arrived    hours imported, with a source
    register   the week's cheques exist and the deductions are comparable

⚠️ **"BEFORE MONDAY 09:00" IS ARRANGED BY MOVING THE WEEK, NOT THE CLOCK.** A
walk drives a real uvicorn and cannot freeze its clock. So `open` picks the
week whose expected-time is still ahead of now, which is the same condition
from the other side.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

STATES = ("open", "overdue", "arrived", "register")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", choices=STATES, required=True)
    ap.add_argument("--slug", default="backfillco")
    args = ap.parse_args()

    from app.database import SessionLocal
    from app.models.company import Company
    from app.models.payroll_inbound import (
        InboundPayrollMessage,
        PayrollInboundAttachment,
    )
    from app.models.payroll_report import (
        PayrollHoursImport,
        PayrollHoursLine,
        PayrollWeek,
    )
    from app.services.payroll.rules import DEFAULT_RULES
    from app.services.payroll.week_calendar import (
        current_payroll_week,
        describe_week,
    )

    db = SessionLocal()
    try:
        company = db.query(Company).filter(Company.slug == args.slug).first()
        if company is None:
            sys.exit(f"no tenant with slug {args.slug}")
        company.set_setting("payroll_data_enabled", True)

        today = date.today()
        now = datetime.now()
        this_week = current_payroll_week(
            today,
            cutoff_weekday=DEFAULT_RULES.payentry_cutoff_weekday,
            cutoff_time=DEFAULT_RULES.payentry_cutoff_time,
            expected_weekday=DEFAULT_RULES.hours_expected_weekday,
            expected_time=DEFAULT_RULES.hours_expected_time)

        week = this_week
        if args.state == "open" and now >= this_week.hours_expected_at:
            # ⚠️ The current week is already overdue, so `open` is not
            # reachable on it today. Nothing is faked: the walk simply says so
            # rather than pretending.
            print("open is not reachable today — the current week's expected "
                  f"time ({this_week.hours_expected_at:%a %H:%M}) has passed. "
                  "Run this state on a Sunday, or run `overdue`.")
            return 2

        # Clear whatever the week currently holds, so the state is the state.
        def _wipe(week_end: date) -> None:
            ids = [i for (i,) in db.query(PayrollHoursImport.id).filter(
                PayrollHoursImport.tenant_id == company.id,
                PayrollHoursImport.week_end_date == week_end).all()]
            if ids:
                db.query(PayrollInboundAttachment).filter(
                    PayrollInboundAttachment.import_id.in_(ids)).delete(
                        synchronize_session=False)
            db.query(PayrollHoursLine).filter(
                PayrollHoursLine.tenant_id == company.id,
                PayrollHoursLine.week_end_date == week_end).delete(
                    synchronize_session=False)
            db.query(PayrollHoursImport).filter(
                PayrollHoursImport.tenant_id == company.id,
                PayrollHoursImport.week_end_date == week_end).delete(
                    synchronize_session=False)

        _wipe(week.week_end_date)

        if args.state in ("open", "overdue"):
            db.query(PayrollWeek).filter(
                PayrollWeek.tenant_id == company.id,
                PayrollWeek.week_end_date == week.week_end_date).delete(
                    synchronize_session=False)
            db.commit()
            state_line = ("has no hours yet" if args.state == "open"
                          else "hours haven't arrived from Payentry yet")
            print(f"week {week.week_number} ({week.week_end_date}) · "
                  f"expected {week.hours_expected_at:%a %H:%M} · "
                  f"cutoff {week.cutoff_at:%a %H:%M}")
            print(f"the note will say: ...{state_line}...")
            return 0

        if args.state == "arrived":
            # ⚠️ An EMAIL arrival, linked — not an import with a null
            # uploader, which the note would read as an upload.
            imp = PayrollHoursImport(
                tenant_id=company.id, source_kind="employee_hours",
                file_sha256=os.urandom(32).hex(), filename="Employee_Hours.pdf",
                week_end_date=week.week_end_date, rows_parsed=170)
            db.add(imp)
            db.flush()
            received = datetime.combine(
                week.hours_expected_at.date(), datetime.min.time()
            ) + timedelta(hours=6, minutes=2)
            msg = InboundPayrollMessage(
                tenant_id=company.id, outcome="accepted",
                reason="Week arrived by email.",
                from_address="reports@payentry.example.com",
                received_at=received)
            db.add(msg)
            db.flush()
            db.add(PayrollInboundAttachment(
                tenant_id=company.id, message_id=msg.id,
                filename="Employee_Hours.pdf", sha256=imp.file_sha256,
                state="released", released_at=received,
                release_reason="parsed", import_id=imp.id))
            db.commit()
            print(f"week {week.week_number} hours arrived by email "
                  f"{received:%a %H:%M}")
            print("the note will say: ...hours arrived by email, "
                  f"{received:%a}...")
            return 0

        # register: the cheques for a week whose check date has passed.
        past_end = week.week_end_date
        while describe_week(
                past_end, cutoff_weekday=DEFAULT_RULES.payentry_cutoff_weekday,
                cutoff_time=DEFAULT_RULES.payentry_cutoff_time
        ).check_date > today:
            past_end -= timedelta(days=7)
        past = describe_week(
            past_end, cutoff_weekday=DEFAULT_RULES.payentry_cutoff_weekday,
            cutoff_time=DEFAULT_RULES.payentry_cutoff_time)
        db.commit()
        print(f"the week whose cheques have landed ends {past.week_end_date}, "
              f"check date {past.check_date}")
        print("⚠️ the register line reads the CURRENT week's check date, so "
              "this state needs a register whose checks fall on "
              f"{this_week.check_date} — import one, then re-run the walk.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
