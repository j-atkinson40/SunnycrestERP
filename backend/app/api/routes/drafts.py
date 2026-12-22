"""Message drafts — a composed surface, filtered per draft by its subject.

⚠️ **NO `area:` TAG ON THE ROUTER, AND THAT IS DELIBERATE.** Drafts span
areas: a payroll report draft is payroll, an invoice reminder is accounting.
Tagging the router would make a platform layer belong to one area; leaving it
untagged relies on `COMPOSED_ROUTES`, where these paths are declared with the
exact place the filtering happens. The same position `tasks` takes — *"Task
substrate — every area creates tasks."*

⚠️ **EVERY DRAFT IS FILTERED BY THE AREA OF ITS SUBJECT**, through
`subject_areas.admits`, which fails closed on a kind nobody mapped — including
for the unlimited role. A new `about_kind` is invisible until somebody maps
it, rather than visible to everybody because nobody did.

⚠️ **AN EMPTY LIST IS A CORRECT ANSWER, NOT A 403.** A user with no drafts in
their areas gets `{"drafts": []}` — the position `/opas/capabilities` takes
for the same reason: a 403 on the entrance makes the shell render an error
where it should render nothing.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.role import Role
from app.models.user import User
from app.services.delivery.delivery_service import RecipientInput
from app.services.drafts import service as drafts
from app.services.drafts import subject_areas

router = APIRouter()


def _grants(db: Session, user: User) -> dict[str, str] | None:
    """The caller's area grants, read FROM THE ROLE.

    ⚠️ Never from the token or the request body: a client that sent its own
    area list would be choosing its own grants. The same note `/opas/
    capabilities` carries.
    """
    role = db.query(Role).filter(Role.id == user.role_id).first()
    from app.core.areas import allowed_area_grants
    return allowed_area_grants(getattr(role, "limited_to_areas", None) if role else None)


def _shape(d) -> dict:
    return {
        "id": d.id,
        "about_kind": d.about_kind,
        "about_id": d.about_id,
        "channel": d.channel,
        "recipient_value": d.recipient_value,
        "recipient_name": d.recipient_name,
        "subject": d.subject,
        "status": d.status,
        "created_at": d.created_at.isoformat() if d.created_at else None,
        "attachments": [
            {"filename": a.filename, "content_type": a.content_type,
             "size_bytes": a.size_bytes, "sha256": a.sha256}
            for a in sorted(d.attachments, key=lambda a: a.filename)
        ],
    }


def _readable(db: Session, user: User, draft_id: str):
    """One draft the caller is allowed to see, or 404.

    ⚠️ **404, NOT 403, FOR A DRAFT IN ANOTHER AREA.** A 403 would confirm the
    draft exists to somebody who may not know that — and the tenant check
    above it already returns 404 for the same reason.
    """
    try:
        draft = drafts.get(db, company_id=user.company_id, draft_id=draft_id)
    except drafts.DraftNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    if not subject_areas.admits(draft.about_kind, _grants(db, user)):
        raise HTTPException(404, f"no draft {draft_id!r}")
    return draft


@router.get("")
def list_drafts(
    about_kind: str | None = None,
    about_id: str | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Drafts waiting for this person, in the areas they are allowed into."""
    grants = _grants(db, current_user)
    found = drafts.open_drafts(db, company_id=current_user.company_id,
                               about_kind=about_kind, about_id=about_id)
    return {"drafts": [_shape(d) for d in found
                       if subject_areas.admits(d.about_kind, grants)]}


@router.get("/{draft_id}")
def get_draft(
    draft_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _shape(_readable(db, current_user, draft_id))


@router.patch("/{draft_id}")
def revise_draft(
    draft_id: str,
    recipient_value: str | None = Form(None),
    recipient_name: str | None = Form(None),
    subject: str | None = Form(None),
    body: str | None = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Let a person change what they are about to send."""
    draft = _readable(db, current_user, draft_id)
    recipient = None
    if recipient_value is not None:
        recipient = RecipientInput(type="email_address", value=recipient_value,
                                   name=recipient_name)
    try:
        drafts.revise(db, draft, recipient=recipient, subject=subject, body=body)
    except drafts.DraftNotSendable as exc:
        raise HTTPException(409, str(exc)) from exc
    db.commit()
    return _shape(draft)


@router.post("/{draft_id}/send", status_code=201)
def send_draft(
    draft_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Send it. **A person's act — this is the only path that reaches the wire.**"""
    draft = _readable(db, current_user, draft_id)
    try:
        delivery = drafts.send(db, draft, sent_by_user_id=current_user.id)
    except drafts.DraftNotSendable as exc:
        # 409: the request is fine and the refusal is a stated one — already
        # sent, or discarded. Never a second email.
        raise HTTPException(409, str(exc)) from exc
    db.commit()
    return {**_shape(draft), "delivery_id": delivery.id}


@router.post("/{draft_id}/discard")
def discard_draft(
    draft_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    draft = _readable(db, current_user, draft_id)
    try:
        drafts.discard(db, draft, by_user_id=current_user.id)
    except drafts.DraftNotSendable as exc:
        raise HTTPException(409, str(exc)) from exc
    db.commit()
    return _shape(draft)
