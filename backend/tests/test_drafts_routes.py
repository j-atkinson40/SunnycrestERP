"""Drafts routes — a composed surface, filtered per draft by its subject.

⚠️ **THESE ASSERT WHAT COMES BACK, NOT THE STATUS CODE.** James, 2026-12-22:
*"Tests assert what comes back for a payroll-only user, not just the status."*
A 200 is what a correctly-filtered surface returns AND what an unfiltered one
returns; only the ids distinguish them. The same position
`test_opas_capabilities.py::test_payroll_limited_gets_ONLY_payroll` takes.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.security import create_access_token
from app.database import SessionLocal
from app.main import app
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User
from app.services.delivery.delivery_service import (
    AttachmentInput, RecipientInput, SendParams,
)
from app.services.drafts import service as drafts

TESTCO_ID = "staging-test-001"
PFX = "draftrt-"
HEADERS = {"X-Company-Slug": "testco"}

#: suffix -> limited_to_areas
PROBES = {
    "payroll": ["payroll"],
    "accounting": ["accounting"],
    "nothing": [],
}


def _purge(db) -> None:
    db.execute(text("DELETE FROM message_draft_attachments WHERE draft_id IN "
                    "(SELECT id FROM message_drafts WHERE about_id LIKE :p)"),
               {"p": f"{PFX}%"})
    db.execute(text("DELETE FROM message_drafts WHERE about_id LIKE :p"),
               {"p": f"{PFX}%"})
    db.execute(text("DELETE FROM role_permissions WHERE role_id LIKE :p"),
               {"p": f"{PFX}%"})
    db.execute(text("DELETE FROM users WHERE id LIKE :p"), {"p": f"{PFX}%"})
    db.execute(text("DELETE FROM roles WHERE id LIKE :p"), {"p": f"{PFX}%"})


@pytest.fixture(scope="module")
def world():
    db = SessionLocal()
    try:
        _purge(db)
        db.commit()
        tokens = {}
        for suffix, areas in PROBES.items():
            rid, uid = f"{PFX}role-{suffix}", f"{PFX}user-{suffix}"
            db.add(Role(id=rid, company_id=TESTCO_ID, name=f"Draft {suffix}",
                        slug=f"{PFX}{suffix}", is_system=False, is_active=True,
                        limited_to_areas=areas))
            db.flush()
            db.add(RolePermission(role_id=rid, permission_key="payroll.view"))
            db.add(User(id=uid, email=f"{PFX}{suffix}@testco.example.com",
                        hashed_password="x", is_active=True, first_name="Draft",
                        last_name=suffix.title(), role_id=rid,
                        company_id=TESTCO_ID))
            tokens[suffix] = create_access_token(
                {"sub": uid, "company_id": TESTCO_ID})

        subj = f"{PFX}{uuid.uuid4().hex[:8]}"
        made = {}
        for kind in ("payroll_week", "invoice", "statement"):
            d = drafts.compose(
                db, company_id=TESTCO_ID, about_kind=kind, about_id=subj,
                params=SendParams(
                    company_id=TESTCO_ID, channel="email",
                    recipient=RecipientInput(type="email_address",
                                             value=f"{kind}@example.com"),
                    subject=f"{kind} draft",
                    attachments=[AttachmentInput(
                        filename=f"{kind}.pdf", content_type="application/pdf",
                        content=b"%PDF- " + kind.encode())]))
            made[kind] = d.id
        # ⚠️ An UNMAPPED kind, seeded on purpose: nobody may see it, not even
        # the unlimited role. Without this row the fail-closed branch is never
        # exercised and the test would pass against a permissive default.
        made["nonesuch"] = drafts.compose(
            db, company_id=TESTCO_ID, about_kind="nonesuch", about_id=subj,
            params=SendParams(company_id=TESTCO_ID, channel="email",
                              recipient=RecipientInput(type="email_address",
                                                       value="x@example.com"),
                              subject="unmapped")).id
        db.commit()

        # Control: all four really exist, or every "not visible" assertion
        # below would pass over an absent row.
        n = db.execute(text("SELECT count(*) FROM message_drafts "
                            "WHERE about_id = :s"), {"s": subj}).scalar()
        assert n == 4, f"expected 4 seeded drafts, found {n}"

        yield {"tokens": tokens, "ids": made, "subject": subj}
    finally:
        _purge(db)
        db.commit()
        db.close()


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def _listed(client, token, subject) -> set[str]:
    r = client.get(f"/api/v1/drafts?about_id={subject}",
                   headers={"Authorization": f"Bearer {token}", **HEADERS})
    assert r.status_code == 200, (r.status_code, r.text[:300])
    return {d["about_kind"] for d in r.json()["drafts"]}


def test_a_payroll_only_user_sees_ONLY_payroll_drafts(world, client):
    """⚠️ **THE IDS, NOT THE STATUS.** An unfiltered surface also returns 200."""
    got = _listed(client, world["tokens"]["payroll"], world["subject"])
    assert got == {"payroll_week"}, got


def test_an_accounting_only_user_sees_ONLY_the_AR_drafts(world, client):
    got = _listed(client, world["tokens"]["accounting"], world["subject"])
    assert got == {"invoice", "statement"}, got


def test_a_user_limited_to_nothing_sees_an_empty_list_not_a_403(world, client):
    """⚠️ An empty list is a correct answer. A 403 on the entrance makes the
    shell render an error where it should render nothing."""
    r = client.get(f"/api/v1/drafts?about_id={world['subject']}",
                   headers={"Authorization": f"Bearer {world['tokens']['nothing']}",
                            **HEADERS})
    assert r.status_code == 200, r.text[:200]
    assert r.json()["drafts"] == []


def test_an_UNMAPPED_kind_is_invisible_to_everyone(world, client):
    """⚠️ **THE FAIL-CLOSED CASE, AND THE PERMISSIVE DEFAULT IS THE DANGEROUS
    ONE.** A new `about_kind` must not become visible to every role because
    nobody mapped it. Checked for all three probes."""
    for who in PROBES:
        assert "nonesuch" not in _listed(client, world["tokens"][who],
                                         world["subject"]), who


def test_a_draft_outside_your_areas_is_404_not_403(world, client):
    """⚠️ A 403 confirms the draft exists to somebody who may not know that."""
    r = client.get(f"/api/v1/drafts/{world['ids']['invoice']}",
                   headers={"Authorization": f"Bearer {world['tokens']['payroll']}",
                            **HEADERS})
    assert r.status_code == 404, (r.status_code, r.text[:200])


def test_your_own_areas_draft_opens_with_its_attachment_named(world, client):
    r = client.get(f"/api/v1/drafts/{world['ids']['payroll_week']}",
                   headers={"Authorization": f"Bearer {world['tokens']['payroll']}",
                            **HEADERS})
    assert r.status_code == 200, r.text[:200]
    body = r.json()
    assert body["about_kind"] == "payroll_week"
    assert [a["filename"] for a in body["attachments"]] == ["payroll_week.pdf"]
    # ⚠️ The digest travels so "is this the file they reviewed" is answerable
    # from the screen, and the BYTES do not — a list must not ship megabytes.
    assert len(body["attachments"][0]["sha256"]) == 64
    assert "content" not in body["attachments"][0]


def test_sending_someone_elses_area_draft_is_refused(world, client):
    """⚠️ The write path takes the same filter as the read path. A surface
    that hides a thing but lets you act on it by id is not filtered."""
    r = client.post(f"/api/v1/drafts/{world['ids']['invoice']}/send",
                    headers={"Authorization": f"Bearer {world['tokens']['payroll']}",
                             **HEADERS})
    assert r.status_code == 404, (r.status_code, r.text[:200])
