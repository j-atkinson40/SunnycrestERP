"""Granting a permission leaves a record of who, to whom, which key, and why.

James, 2026-12-08: *"grant_permission and revoke_permission (and role permission
edits) write an audit row: who, whom (user or role), which key, granted or
revoked, when, and an optional reason … this lands before I give Tom
payroll.hours_answer."*

### What was missing, and what was already there

⚠️ **THE PER-USER PATH WROTE NOTHING.** `grant_permission`, `revoke_permission`
and `reset_permission` called `log_action` nowhere. The only record was the
`user_permission_overrides` row — which `grant_permission` OVERWRITES IN PLACE
(mutating `granted` and re-stamping `created_at`) and `reset_permission`
DELETES. So a grant later revoked left one row saying "revoked" with no trace it
had ever been granted, and a reset left nothing at all.

⚠️ **THE ROLE PATH WAS ALREADY AUDITED, AND WELL.** `set_role_permissions` has
written `permissions_changed` on `entity_type='role'` since 2026-11-03, with the
full before/after sets AND per-key `granted`/`revoked` deltas. Who, whom, which
keys, which direction and when were all present. **The only field it lacked was
the reason**, and that is the whole of this change on that side — asserted below
so the distinction is recorded rather than implied by a short diff.

⚠️ **AND THE READER WAS NAMED `get_permission_audit_log` WHILE READING LIVE
STATE.** It listed current override rows. A live-state view wearing an audit
name is worse than none: it looks like the question was answered.
"""
from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text

from app.models.role import Role
from app.models.user import User
from app.services import permission_service as ps
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture

_canonical_tenant = make_canonical_tenant_fixture()

KEY = "payroll.hours_answer"
OTHER_KEY = "payroll.view"

TARGET = "pca-target"
ACTOR = "pca-actor"
ACTOR_ROLE = "pca-actor-role"


@pytest.fixture
def people():
    """An actor and a target, both ours, both cleaned up.

    ⚠️ Created rather than borrowed. A fixture that looks for whichever users a
    seed happens to have made SKIPS where the seed did not run — which is CI,
    where the canonical fixture creates testco with no users at all.
    """
    from app.database import SessionLocal

    db = SessionLocal()

    def wipe():
        for uid in (TARGET, ACTOR):
            db.execute(text(
                "DELETE FROM audit_logs WHERE user_id=:u OR entity_id=:u"),
                {"u": uid})
            db.execute(text(
                "DELETE FROM user_permission_overrides WHERE user_id=:u"),
                {"u": uid})
            db.execute(text("DELETE FROM users WHERE id=:u"), {"u": uid})
        db.execute(text("DELETE FROM role_permissions WHERE role_id=:r"),
                   {"r": ACTOR_ROLE})
        db.execute(text("DELETE FROM roles WHERE id=:r"), {"r": ACTOR_ROLE})
        db.commit()

    try:
        wipe()
        db.add(Role(id=ACTOR_ROLE, company_id=TESTCO_ID, name="PCA Actor",
                    slug="pca-actor", is_system=False, is_active=True))
        db.flush()
        db.add(User(id=ACTOR, email="james@pca.example.com",
                    hashed_password="not-a-credential", first_name="James",
                    last_name="Atkinson", role_id=ACTOR_ROLE,
                    company_id=TESTCO_ID))
        db.add(User(id=TARGET, email="tom@pca.example.com",
                    hashed_password="not-a-credential", first_name="Tom",
                    last_name="Dalton", role_id=ACTOR_ROLE,
                    company_id=TESTCO_ID))
        db.commit()
        yield db
    finally:
        wipe()
        db.close()


def _audit(db, *, entity_type="user_permission", entity_id=TARGET):
    rows = db.execute(text(
        "SELECT action, user_id, entity_type, entity_id, changes, created_at "
        "FROM audit_logs WHERE entity_type=:t AND entity_id=:e "
        "ORDER BY created_at"), {"t": entity_type, "e": entity_id}).fetchall()
    out = []
    for r in rows:
        changes = r[4]
        if isinstance(changes, str):
            changes = json.loads(changes)
        out.append({"action": r[0], "actor": r[1], "entity_type": r[2],
                    "entity_id": r[3], "changes": changes or {}, "at": r[5]})
    return out


# ── the fields James named, one test per field group ────────────────────────


def test_a_grant_records_who_whom_which_key_which_direction_and_why(people):
    db = people
    assert _audit(db) == [], "the fixture did not start clean"

    ps.grant_permission(db, TARGET, KEY, TESTCO_ID, ACTOR,
                        "Tom answers the hours questions")

    rows = _audit(db)
    assert len(rows) == 1, rows
    row = rows[0]

    # WHO
    assert row["actor"] == ACTOR
    # WHOM — and it is a user-permission event, not a generic "user" edit, so
    # a reader filtering the history can tell the two apart.
    assert row["entity_type"] == "user_permission"
    assert row["entity_id"] == TARGET
    assert row["changes"]["subject_type"] == "user"
    assert row["changes"]["subject_id"] == TARGET
    # ⚠️ The LABEL, captured at write time. An id whose user row is later
    # deleted leaves an entry nobody can read.
    assert row["changes"]["subject_label"] == "tom@pca.example.com"
    # WHICH KEY
    assert row["changes"]["permission_key"] == KEY
    # WHICH DIRECTION — in the action and in the payload, and nowhere else.
    assert row["action"] == "permission_granted"
    assert row["changes"]["effect"] == "granted"
    # WHY
    assert row["changes"]["reason"] == "Tom answers the hours questions"
    # WHEN
    assert row["at"] is not None


def test_a_revoke_records_the_other_direction(people):
    db = people
    ps.grant_permission(db, TARGET, KEY, TESTCO_ID, ACTOR, "first")
    ps.revoke_permission(db, TARGET, KEY, TESTCO_ID, ACTOR, "second thoughts")

    rows = _audit(db)
    assert [r["action"] for r in rows] == [
        "permission_granted", "permission_revoked"]
    assert [r["changes"]["effect"] for r in rows] == ["granted", "revoked"]
    assert rows[-1]["changes"]["reason"] == "second thoughts"


def test_the_reason_is_optional_and_absent_reads_as_absent(people):
    """⚠️ `None`, not `""`. "No reason was given" and "the reason was empty
    string" must not render identically, and a screen showing `""` looks like
    a bug rather than a choice."""
    db = people
    ps.grant_permission(db, TARGET, KEY, TESTCO_ID, ACTOR, None)
    assert _audit(db)[0]["changes"]["reason"] is None

    ps.revoke_permission(db, TARGET, OTHER_KEY, TESTCO_ID, ACTOR, "")
    revoked = [r for r in _audit(db) if r["action"] == "permission_revoked"]
    assert revoked[0]["changes"]["reason"] is None, "empty string leaked through"


# ── the history is APPEND-ONLY, which is the thing that was missing ─────────


def test_a_regrant_does_not_overwrite_the_history(people):
    """⚠️ **THE DEFECT THIS CHANGE EXISTS TO CLOSE.**

    `grant_permission` mutates the EXISTING override row — `granted = True`,
    `created_at` re-stamped. So before this change, grant → revoke → grant left
    exactly ONE row, saying "granted", dated today, with no sign of the two
    earlier decisions. Three events, one record, and the record was of the last
    one only.
    """
    db = people
    ps.grant_permission(db, TARGET, KEY, TESTCO_ID, ACTOR, "one")
    ps.revoke_permission(db, TARGET, KEY, TESTCO_ID, ACTOR, "two")
    ps.grant_permission(db, TARGET, KEY, TESTCO_ID, ACTOR, "three")

    # The live row is still a single row — that part is unchanged.
    live = db.execute(text(
        "SELECT count(*) FROM user_permission_overrides "
        "WHERE user_id=:u AND permission_key=:k"),
        {"u": TARGET, "k": KEY}).scalar()
    assert live == 1

    # The history is three.
    rows = _audit(db)
    assert [r["changes"]["reason"] for r in rows] == ["one", "two", "three"]


def test_a_reset_is_recorded_and_carries_what_it_deleted(people):
    """A reset DELETES the override, so the audit row is the only survivor.

    ⚠️ Without `previous`, "Tom's payroll access was reset" would be in the
    history and *what he had been given* would not be anywhere.
    """
    db = people
    ps.grant_permission(db, TARGET, KEY, TESTCO_ID, ACTOR, "granted for week 49")
    ps.reset_permission(db, TARGET, KEY, TESTCO_ID, actor_id=ACTOR,
                        reason="back to his role")

    assert db.execute(text(
        "SELECT count(*) FROM user_permission_overrides "
        "WHERE user_id=:u AND permission_key=:k"),
        {"u": TARGET, "k": KEY}).scalar() == 0, "the override should be gone"

    row = _audit(db)[-1]
    assert row["action"] == "permission_reset"
    assert row["changes"]["effect"] == "reset_to_role_default"
    assert row["changes"]["reason"] == "back to his role"
    prev = row["changes"]["previous"]
    assert prev["granted"] is True
    assert prev["reason"] == "granted for week 49"
    assert prev["granted_by_user_id"] == ACTOR


def test_a_reset_of_nothing_records_nothing(people):
    """An event that did not happen must not appear to have happened."""
    db = people
    removed = ps.reset_permission(db, TARGET, KEY, TESTCO_ID, actor_id=ACTOR)
    assert removed is False
    assert _audit(db) == []


# ── the reader ──────────────────────────────────────────────────────────────


def test_the_history_reads_back_newest_first_with_its_actor_named(people):
    db = people
    ps.grant_permission(db, TARGET, KEY, TESTCO_ID, ACTOR, "because week 49")
    ps.reset_permission(db, TARGET, KEY, TESTCO_ID, actor_id=ACTOR)

    log = ps.get_permission_audit_log(db, TARGET, TESTCO_ID)
    assert [e["change"] for e in log] == ["Reset to role default", "Granted"]
    assert all(e["granted_by"] == "James Atkinson" for e in log)
    assert log[-1]["notes"] == "because week 49"
    # ⚠️ Three states: a reset is neither granted nor revoked.
    assert [e["granted"] for e in log] == [None, True]


def test_the_reader_no_longer_invents_history_from_live_state(people):
    """⚠️ **THE OLD READER WOULD HAVE RETURNED AN ENTRY HERE AND THIS ONE DOES
    NOT, WHICH IS THE CORRECTION.**

    An override row written without going through `grant_permission` — as every
    pre-2026-12-08 row on production was — has no history behind it. The old
    function listed the row anyway and called it a change record. This returns
    nothing, because nothing was recorded.
    """
    db = people
    from app.models.user_permission_override import UserPermissionOverride

    db.add(UserPermissionOverride(user_id=TARGET, permission_key=KEY,
                                  granted=True, granted_by_user_id=ACTOR))
    db.commit()

    # The live row exists and the screen still shows it...
    details = ps.get_user_permission_details(
        db.query(User).filter(User.id == TARGET).first(), db)
    assert any(g["permission_key"] == KEY for g in details["explicit_grants"])
    # ...and the HISTORY is honestly empty.
    assert ps.get_permission_audit_log(db, TARGET, TESTCO_ID) == []


def test_the_screen_can_say_who_granted_it(people):
    """"Granted by James, Dec 8" — the name, which only the id used to carry."""
    db = people
    ps.grant_permission(db, TARGET, KEY, TESTCO_ID, ACTOR, "for the hours questions")

    details = ps.get_user_permission_details(
        db.query(User).filter(User.id == TARGET).first(), db)
    grant = next(g for g in details["explicit_grants"]
                 if g["permission_key"] == KEY)
    assert grant["granted_by_name"] == "James Atkinson"
    assert grant["granted_by_user_id"] == ACTOR
    assert grant["granted_at"] is not None
    assert grant["notes"] == "for the hours questions"


def test_the_history_does_not_cross_tenants(people):
    db = people
    ps.grant_permission(db, TARGET, KEY, TESTCO_ID, ACTOR, "ours")
    assert ps.get_permission_audit_log(db, TARGET, TESTCO_ID), "control: ours is readable"
    with pytest.raises(Exception):
        # A user who is not of that tenant is refused before any row is read.
        ps.get_permission_audit_log(db, TARGET, "some-other-company")


# ── the role path: the one field it was missing ─────────────────────────────


def test_a_role_permission_edit_records_the_reason(people):
    """⚠️ **EVERYTHING ELSE HERE WAS ALREADY CORRECT**, since 2026-11-03.

    This asserts the full payload rather than only the new field, so the test
    records what the role path already guaranteed — otherwise a later reader
    sees a one-field test and assumes one field is all that is audited.
    """
    db = people
    from app.services import role_service

    role_service.set_role_permissions(
        db, ACTOR_ROLE, [OTHER_KEY], TESTCO_ID, actor_id=ACTOR,
        reason="Susan needs to read the week",
    )

    rows = _audit(db, entity_type="role", entity_id=ACTOR_ROLE)
    assert len(rows) == 1, rows
    row = rows[0]
    assert row["action"] == "permissions_changed"     # WHICH DIRECTION
    assert row["actor"] == ACTOR                      # WHO
    assert row["entity_id"] == ACTOR_ROLE             # WHOM (a role)
    assert row["changes"]["granted"] == [OTHER_KEY]   # WHICH KEY, granted
    assert row["changes"]["revoked"] == []
    assert row["changes"]["permission_keys"]["before"] == []
    assert row["changes"]["permission_keys"]["after"] == [OTHER_KEY]
    assert row["changes"]["reason"] == "Susan needs to read the week"  # WHY
    assert row["at"] is not None


def test_a_role_edit_without_a_reason_still_records_everything_else(people):
    db = people
    from app.services import role_service

    role_service.set_role_permissions(
        db, ACTOR_ROLE, [OTHER_KEY], TESTCO_ID, actor_id=ACTOR)
    row = _audit(db, entity_type="role", entity_id=ACTOR_ROLE)[0]
    assert row["changes"]["reason"] is None
    assert row["changes"]["granted"] == [OTHER_KEY]


def test_a_role_edit_that_changes_nothing_records_nothing(people):
    """Pre-existing behaviour, pinned because this change touches the payload.

    ⚠️ A no-op write that logged would fill the history with entries saying
    nothing happened, which is how an audit list stops being read.
    """
    db = people
    from app.services import role_service

    role_service.set_role_permissions(
        db, ACTOR_ROLE, [OTHER_KEY], TESTCO_ID, actor_id=ACTOR, reason="first")
    before = len(_audit(db, entity_type="role", entity_id=ACTOR_ROLE))
    role_service.set_role_permissions(
        db, ACTOR_ROLE, [OTHER_KEY], TESTCO_ID, actor_id=ACTOR, reason="again")
    after = len(_audit(db, entity_type="role", entity_id=ACTOR_ROLE))
    assert before == 1 and after == 1
