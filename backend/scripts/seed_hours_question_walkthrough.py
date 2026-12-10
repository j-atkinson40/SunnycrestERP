"""Seed one open hours question, so the answerer's phone screen has something.

⚠️ **BUILT ON TOP OF `seed_week44_walkthrough.py`, NOT INSTEAD OF IT.** That
seed owns the tenant, the week and the finding; this one adds the two people
PR B introduces — somebody who asks and somebody who answers — and puts one
question between them. Run it second.

Prints what the walk needs:

    answerer_email=   answerer_password=   question_id=   week_id=   emp_id=

⚠️ **IT REFUSES TO RUN AGAINST PRODUCTION**, like every walkthrough seed.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models.payroll_report import PayrollWeek  # noqa: E402
from app.models.role import Role  # noqa: E402
from app.models.role_permission import RolePermission  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services.payroll import hours_answer, hours_questions  # noqa: E402

#: ⚠️ Follows `seed_week44_walkthrough` onto its own tenant. This script reads
#: the week, the finding and the asker that one created, so the two must name
#: the same company or this exits 1 having found nothing.
TENANT = "walk-week44"
SLUG = "walk-week44"

ANSWERER_ID = "walk-hq-answerer"
ANSWERER_ROLE = "walk-hq-answerer-role"
ANSWERER_EMAIL = "tom.walkthrough@week44.example.com"
#: ⚠️ A FIXED, PUBLISHED, LOCAL-ONLY WALK CREDENTIAL — the same shape the other
#: walkthrough seeds use. It is in the repository on purpose: a generated one
#: would have to be carried from this script's output into the walk, and a
#: credential that has to be carried is one that ends up in a transcript.
ANSWERER_PASSWORD = "WalkThrough123!"

ASKER_EMAIL = "susan.walkthrough@week44.example.com"


def main() -> int:
    if os.environ.get("ENVIRONMENT") == "production":
        sys.exit("refusing to seed a walkthrough against production")

    db = SessionLocal()
    try:
        week = db.execute(
            text("SELECT id, week_end_date FROM payroll_weeks "
                 "WHERE tenant_id=:t ORDER BY week_end_date DESC LIMIT 1"),
            {"t": TENANT}).first()
        if week is None:
            sys.exit("no payroll week — run seed_week44_walkthrough.py first")
        week_id, week_end = week

        asker = db.execute(
            text("SELECT id FROM users WHERE company_id=:t AND email=:e"),
            {"t": TENANT, "e": ASKER_EMAIL}).scalar()
        if asker is None:
            sys.exit("no walkthrough payroll user — run seed_week44_walkthrough.py")

        emp_id = db.execute(
            text("SELECT emp_id FROM payroll_hours_lines WHERE tenant_id=:t "
                 "AND week_end_date=:w ORDER BY emp_id LIMIT 1"),
            {"t": TENANT, "w": week_end}).scalar()
        if emp_id is None:
            sys.exit("no hours lines on that week — re-run the week seed")

        # ── the answerer: an ordinary, UNLIMITED role plus the one permission
        db.execute(text("DELETE FROM payroll_hours_questions WHERE tenant_id=:t"),
                   {"t": TENANT})
        db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"),
                   {"t": TENANT})
        # ⚠️ **AUDIT ROWS FIRST.** Answering a question writes one against the
        # answerer, and `audit_logs.user_id` is a plain FK with no cascade — so
        # a second run of this seed failed on
        # `audit_logs_user_id_fkey` while deleting the user it had just made
        # answer something. The walk then timed out looking for a question that
        # had never been created, which reads as a broken page rather than a
        # broken seed.
        db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"),
                   {"u": ANSWERER_ID})
        db.execute(text("DELETE FROM users WHERE id=:u"), {"u": ANSWERER_ID})
        db.execute(text("DELETE FROM role_permissions WHERE role_id=:r"),
                   {"r": ANSWERER_ROLE})
        db.execute(text("DELETE FROM roles WHERE id=:r"), {"r": ANSWERER_ROLE})
        db.commit()

        db.add(Role(id=ANSWERER_ROLE, company_id=TENANT, name="Yard (walk)",
                    slug=ANSWERER_ROLE, is_system=False, is_active=True,
                    limited_to_areas=None))
        db.flush()
        db.add(RolePermission(id=str(uuid.uuid4()), role_id=ANSWERER_ROLE,
                              permission_key=hours_answer.HOURS_ANSWER))
        db.add(User(id=ANSWERER_ID, email=ANSWERER_EMAIL,
                    hashed_password=hash_password(ANSWERER_PASSWORD),
                    first_name="Tom", last_name="Dalton",
                    role_id=ANSWERER_ROLE, company_id=TENANT, is_active=True))
        db.commit()

        # ⚠️ **`--unanswered` LEAVES THE QUESTION OPEN AND SAYS WHEN IT IS
        # DUE BACK.** The deadline path cannot be walked by waiting until
        # Wednesday; the walk freezes its own clock and needs the two
        # timestamps this fixture implies. Printing them here is the same
        # discipline the union-form seed now follows — the fixture states what
        # it built rather than a spec file hard-coding a date that drifts.
        # ⚠️ **THE FINDING IS READ FROM THE WEEK, NOT INVENTED.** The first
        # version asked about `clustered_early_departure::<week_end>` — a key
        # the week44 fixture never produces. Tom's own list did not care (it
        # renders the question, not the finding), so the phone walk passed;
        # Susan's side joins answers to findings BY KEY, so her card showed
        # "Ask someone" instead of "Waiting on Tom" and the round-trip walk
        # timed out on a locator that was correct.
        #
        # A fixture that names something the system does not produce is the
        # same defect as a test asserting a route that was never registered.
        from app.models.payroll_report import PayrollWeek
        from app.services.payroll import week_focus as wf

        week_row = db.get(PayrollWeek, week_id)
        focus = wf.week_focus(db, week_row)
        finding = next((f for f in focus["findings"] if f.get("file_number")), None)
        if finding is None:
            sys.exit("the week has no finding naming a person — re-run the week seed")

        row = hours_questions.ask(
            db, tenant_id=TENANT, week_end_date=week_end,
            finding_key=finding["key"],
            finding_code=finding["code"],
            question_text=finding["message"],
            why_lines=[
                "Opas flagged this when the week was calculated.",
                "You were asked because you were on the floor that week.",
            ],
            emp_id=finding["file_number"], asked_by_user_id=asker,
            asked_of_user_id=ANSWERER_ID)
        db.commit()

        # ⚠️ Controls. The walk is ABOUT an open question with a live grant; if
        # either were missing the walk would fail somewhere less obvious.
        grants = db.execute(text(
            "SELECT count(*) FROM payroll_question_grants WHERE tenant_id=:t "
            "AND user_id=:u AND revoked_at IS NULL"),
            {"t": TENANT, "u": ANSWERER_ID}).scalar()
        assert grants == 1, f"the ask opened {grants} grants, not 1"

        print(f"answerer_email={ANSWERER_EMAIL}")
        print(f"answerer_password={ANSWERER_PASSWORD}")
        print(f"question_id={row.id}")
        print(f"week_id={week_id}")
        print(f"emp_id={row.emp_id}")
        print(f"finding_code={row.finding_code}")
        # ⚠️ **WHICH NUMBERED ANSWER SETTLES, 1-BASED, STATED BY THE FIXTURE.**
        # The round-trip walk needs the option that produces Susan's one-press
        # decision. My first version clicked option 1 and justified it with
        # "the first option is always the settling one" — which is FALSE:
        # `clustered_early_departure`'s settling answer is the SECOND, and two
        # of the five codes have none at all. A confident wrong sentence in a
        # comment is worse than no comment, because it is the thing the next
        # reader checks against instead of the data.
        opts = hours_questions.ANSWER_OPTIONS.get(row.finding_code, ())
        settling = next((i for i, o in enumerate(opts, 1) if o.settles), None)
        print(f"settling_option={settling if settling else ''}")
        print(f"slug={SLUG}")
        print(f"week_end_date={week_end.isoformat()}")
        print(f"reminder_at={hours_questions.reminder_due_at(week_end).isoformat()}")
        print(f"return_at={hours_questions.return_due_at(week_end).isoformat()}")
        print(f"asker_email={ASKER_EMAIL}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
