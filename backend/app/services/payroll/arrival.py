"""How a week's hours got here, and when.

⚠️ **THE SOURCE IS READ FROM THE LINK, NOT INFERRED FROM AN ABSENCE.** The
tempting shortcut is `uploaded_by_user_id IS NULL → it came by email`, and it
is wrong in the quiet direction: NULL also means a seed, a backfill, or a
future system actor, and every one of those would be reported to Susan as
"arrived by email" on a morning when no email arrived. The link exists —
`payroll_inbound_attachments.import_id` — and it is the only thing that
actually knows.

⚠️ **AND THE TIME IS THE MESSAGE'S, NOT THE IMPORT'S.** "Arrived Mon 6:02am"
is about when Payentry sent it, which is `received_at` on the message. The
import row's `created_at` is when we got round to reading it; on a redelivery
or a retry those differ, and the second one is not what the sentence claims.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy.orm import Session


@dataclass(frozen=True)
class Arrival:
    """Where a week's hours came from."""

    source: str                 # "email" | "upload"
    at: datetime
    #: Who uploaded it, when somebody did. None for email.
    by_name: str | None = None
    #: The address it was sent from, when it arrived by email.
    from_address: str | None = None

    @property
    def is_email(self) -> bool:
        return self.source == "email"

    def as_dict(self) -> dict:
        return {"source": self.source, "at": self.at.isoformat(),
                "by_name": self.by_name, "from_address": self.from_address}


def describe_hours_arrival(db: Session, *, tenant_id: str,
                           week_end_date: date) -> Arrival | None:
    """How this week's hours arrived, or None if they have not.

    ⚠️ **THE LATEST IMPORT, because a corrected file is a new import.** A week
    re-sent on Tuesday after a bad Monday send should say Tuesday; reporting
    the first arrival would describe a file that is no longer the one in use.
    """
    from app.models.payroll_inbound import (
        InboundPayrollMessage,
        PayrollInboundAttachment,
    )
    from app.models.payroll_report import PayrollHoursImport
    from app.models.user import User

    imp = (db.query(PayrollHoursImport)
           .filter(PayrollHoursImport.tenant_id == tenant_id,
                   PayrollHoursImport.week_end_date == week_end_date,
                   PayrollHoursImport.source_kind == "employee_hours")
           .order_by(PayrollHoursImport.created_at.desc())
           .first())
    if imp is None:
        return None

    attachment = (db.query(PayrollInboundAttachment)
                  .filter(PayrollInboundAttachment.import_id == imp.id)
                  .first())
    if attachment is not None:
        message = db.get(InboundPayrollMessage, attachment.message_id)
        if message is not None and message.received_at is not None:
            return Arrival(source="email", at=message.received_at,
                           from_address=message.from_address or None)

    # ⚠️ Not an else-of-the-above: an import with no attachment row is an
    # upload, and one whose message lost its timestamp is still an arrival we
    # can date from the import. Both fall here deliberately.
    who = None
    if imp.uploaded_by_user_id:
        user = db.get(User, imp.uploaded_by_user_id)
        if user is not None:
            who = (f"{user.first_name or ''} {user.last_name or ''}".strip()
                   or user.email)
    return Arrival(source="upload", at=imp.created_at, by_name=who)


def arrival_words(arrival: Arrival) -> str:
    """"by email, Mon 6:02am" — the tail of the sentence that names the source.

    ⚠️ NO `%-I` OR `%-M`. glibc extensions; `%-I` is not portable and a
    strftime that raises inside a fragment condition is SWALLOWED by emission
    ("fragment condition failed, skipping"), which renders an empty note —
    the exact failure the payroll fragments were already bitten by once.
    """
    at = arrival.at
    hour = at.hour % 12 or 12
    clock = f"{hour}:{at:%M}{'am' if at.hour < 12 else 'pm'}"
    when = f"{at:%a} {clock}"
    if arrival.is_email:
        return f"by email, {when}"
    if arrival.by_name:
        return f"uploaded by {arrival.by_name}, {when}"
    return f"uploaded {when}"
