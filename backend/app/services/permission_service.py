"""Permission service — resolution, custom permissions, seeding."""

import json
import logging
import re
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.permissions import (
    PERMISSION_DISPLAY_NAMES,
    get_all_permission_keys,
    get_permissions_by_category,
)
from app.models.audit_log import AuditLog
from app.models.custom_permission import CustomPermission
from app.models.permission_catalog import PermissionCatalog
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User
from app.models.user_permission_override import UserPermissionOverride
from app.services import audit_service

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Permission resolution
# ---------------------------------------------------------------------------


def get_user_permissions(user: User, db: Session) -> set[str]:
    """
    Resolve effective permissions for a user.

    Algorithm:
      1. If user's role is system admin → return ALL permissions (wildcard)
      2. Get all permission_keys from role_permissions for user's role
      3. Apply user overrides: add grants, remove revokes
      4. Return final set
    """
    role = db.query(Role).filter(Role.id == user.role_id).first()

    # Admin shortcut — system admin role gets everything
    if role and role.is_system and role.slug == "admin":
        all_perms = set(get_all_permission_keys())
        # Also include any custom permissions granted explicitly
        custom_grants = (
            db.query(UserPermissionOverride.permission_key)
            .filter(
                UserPermissionOverride.user_id == user.id,
                UserPermissionOverride.granted.is_(True),
                UserPermissionOverride.permission_key.like("custom.%"),
            )
            .all()
        )
        for cg in custom_grants:
            all_perms.add(cg.permission_key)
        return all_perms

    # Get role's base permissions
    role_perms = (
        db.query(RolePermission.permission_key)
        .filter(RolePermission.role_id == user.role_id)
        .all()
    )
    effective = {rp.permission_key for rp in role_perms}

    # Apply user-level overrides
    overrides = (
        db.query(UserPermissionOverride)
        .filter(UserPermissionOverride.user_id == user.id)
        .all()
    )
    for override in overrides:
        if override.granted:
            effective.add(override.permission_key)
        else:
            effective.discard(override.permission_key)

    return effective


def user_has_permission(user: User, db: Session, permission_key: str) -> bool:
    """Check if a user has a specific permission."""
    # Quick admin check to avoid extra DB queries
    role = db.query(Role).filter(Role.id == user.role_id).first()
    if role and role.is_system and role.slug == "admin":
        return True

    permissions = get_user_permissions(user, db)
    return permission_key in permissions


def get_user_permission_details(user: User, db: Session) -> dict:
    """Return full permission breakdown for a user."""
    role = db.query(Role).filter(Role.id == user.role_id).first()

    role_perms = (
        db.query(RolePermission.permission_key)
        .filter(RolePermission.role_id == user.role_id)
        .all()
    )
    role_permission_set = {rp.permission_key for rp in role_perms}

    overrides = (
        db.query(UserPermissionOverride)
        .filter(UserPermissionOverride.user_id == user.id)
        .all()
    )

    # One lookup for every grantor on the page, rather than one per override.
    _actor_ids = {o.granted_by_user_id for o in overrides if o.granted_by_user_id}
    _actor_names: dict[str, str] = {}
    if _actor_ids:
        _actor_names = {
            u.id: f"{u.first_name} {u.last_name}".strip() or u.email
            for u in db.query(User).filter(User.id.in_(_actor_ids)).all()
        }

    explicit_grants = []
    explicit_revokes = []
    for o in overrides:
        entry = {
            "permission_key": o.permission_key,
            "granted_by_user_id": o.granted_by_user_id,
            # ⚠️ **THE NAME, ADDED 2026-12-08.** The screen already showed
            # "Granted 12/8/2026" and had no way to say BY WHOM — only the id
            # came back, and an id is not something an admin can read. James:
            # *"Show it on the user's permissions screen as 'Granted by James,
            # Dec 8'."*
            "granted_by_name": _actor_names.get(o.granted_by_user_id),
            "notes": o.notes,
            "granted_at": o.created_at.isoformat() if o.created_at else None,
        }
        if o.granted:
            explicit_grants.append(entry)
        else:
            explicit_revokes.append(entry)

    effective = get_user_permissions(user, db)

    is_admin = role and role.is_system and role.slug == "admin"

    return {
        "role_slug": role.slug if role else None,
        "role_name": role.name if role else None,
        "is_admin": is_admin,
        "role_permissions": sorted(role_permission_set),
        "explicit_grants": explicit_grants,
        "explicit_revokes": explicit_revokes,
        "effective_permissions": sorted(effective),
    }


# ---------------------------------------------------------------------------
# User permission grant / revoke
# ---------------------------------------------------------------------------


#: The three actions a per-user permission change can be. ⚠️ **THE VERB LIVES
#: IN EXACTLY TWO PLACES AND NOT THREE:** the `action` column, so the history can
#: be filtered without parsing JSON, and `changes.effect`, so a payload dump
#: reads on its own. A third copy — a `granted` boolean alongside both — is
#: deliberately absent, because three descriptions of one fact is three things
#: that can disagree.
PERMISSION_GRANTED = "permission_granted"
PERMISSION_REVOKED = "permission_revoked"
PERMISSION_RESET = "permission_reset"

#: `audit_logs.entity_type` for a per-user permission change. NOT `"user"` — a
#: reader filtering the audit list for what happened to a person should not have
#: to separate "their name was edited" from "they were given payroll access".
PERMISSION_ENTITY = "user_permission"


def _log_permission_change(
    db: Session,
    *,
    action: str,
    effect: str,
    tenant_id: str,
    target: User,
    permission_key: str,
    actor_id: str | None,
    reason: str | None,
    previous: dict | None = None,
) -> None:
    """Write the audit row for one per-user permission change.

    ⚠️ **BEFORE 2026-12-08 THESE THREE OPERATIONS WROTE NO AUDIT ROW AT ALL.**
    The only record that anybody had been granted anything was the
    `user_permission_overrides` row itself — which `reset_permission` DELETES,
    and which `grant_permission` OVERWRITES IN PLACE (it mutates `granted` and
    re-stamps `created_at` on the existing row). So a grant followed by a
    revoke left one row saying "revoked" and no trace that it had ever been
    granted, and a reset left nothing whatsoever.

    Measured on production the same day: four override rows, zero audit rows
    covering them. James ruled this must land before he grants Tom
    `payroll.hours_answer`, so that grant is the first one with a history.

    ⚠️ `target` IS THE USER OBJECT, NOT AN ID, because `subject_label` is the
    one field that stops being recoverable: an id whose user row is later
    deleted leaves an audit entry nobody can read.
    """
    audit_service.log_action(
        db, tenant_id, action, PERMISSION_ENTITY, target.id,
        user_id=actor_id,
        changes={
            "subject_type": "user",
            "subject_id": target.id,
            # Captured at the time, not resolved at read time — see above.
            "subject_label": target.email,
            "permission_key": permission_key,
            "effect": effect,
            "reason": reason or None,
            # ⚠️ Only a reset carries this, and it is the whole point of the
            # row: the override being deleted is the only record of what was
            # overridden, so the audit entry must outlive it.
            **({"previous": previous} if previous is not None else {}),
        },
    )


def grant_permission(
    db: Session,
    user_id: str,
    permission_slug: str,
    tenant_id: str,
    granted_by: str | None = None,
    notes: str | None = None,
) -> UserPermissionOverride:
    """Explicitly grant a permission to a user."""
    _validate_user_tenant(db, user_id, tenant_id)
    _validate_permission_slug(db, permission_slug, tenant_id)

    existing = (
        db.query(UserPermissionOverride)
        .filter(
            UserPermissionOverride.user_id == user_id,
            UserPermissionOverride.permission_key == permission_slug,
        )
        .first()
    )
    if existing:
        existing.granted = True
        existing.granted_by_user_id = granted_by
        existing.notes = notes
        existing.created_at = datetime.now(timezone.utc)
    else:
        existing = UserPermissionOverride(
            user_id=user_id,
            permission_key=permission_slug,
            granted=True,
            granted_by_user_id=granted_by,
            notes=notes,
        )
        db.add(existing)

    _log_permission_change(
        db, action=PERMISSION_GRANTED, effect="granted", tenant_id=tenant_id,
        target=_validate_user_tenant(db, user_id, tenant_id),
        permission_key=permission_slug, actor_id=granted_by, reason=notes,
    )
    db.commit()
    db.refresh(existing)
    return existing


def revoke_permission(
    db: Session,
    user_id: str,
    permission_slug: str,
    tenant_id: str,
    granted_by: str | None = None,
    notes: str | None = None,
) -> UserPermissionOverride:
    """Explicitly revoke a permission from a user."""
    _validate_user_tenant(db, user_id, tenant_id)
    _validate_permission_slug(db, permission_slug, tenant_id)

    existing = (
        db.query(UserPermissionOverride)
        .filter(
            UserPermissionOverride.user_id == user_id,
            UserPermissionOverride.permission_key == permission_slug,
        )
        .first()
    )
    if existing:
        existing.granted = False
        existing.granted_by_user_id = granted_by
        existing.notes = notes
        existing.created_at = datetime.now(timezone.utc)
    else:
        existing = UserPermissionOverride(
            user_id=user_id,
            permission_key=permission_slug,
            granted=False,
            granted_by_user_id=granted_by,
            notes=notes,
        )
        db.add(existing)

    _log_permission_change(
        db, action=PERMISSION_REVOKED, effect="revoked", tenant_id=tenant_id,
        target=_validate_user_tenant(db, user_id, tenant_id),
        permission_key=permission_slug, actor_id=granted_by, reason=notes,
    )
    db.commit()
    db.refresh(existing)
    return existing


def reset_permission(
    db: Session, user_id: str, permission_slug: str, tenant_id: str,
    actor_id: str | None = None, reason: str | None = None,
) -> bool:
    """Remove explicit grant/revoke, returning to role default.

    ⚠️ `actor_id` AND `reason` ADDED 2026-12-08, BOTH OPTIONAL. Adding a
    REQUIRED parameter to a function whose callers are not all compliant turns a
    latent defect into a live `TypeError` at whatever hour the path next runs
    (CLAUDE.md §11, "removal is the LAST step"). The one production caller is
    filled in the same commit; the default exists so a caller that is not is
    audited anonymously rather than crashing.
    """
    target = _validate_user_tenant(db, user_id, tenant_id)

    # ⚠️ READ BEFORE DELETE. The row is the only record of what was overridden,
    # and after the delete there is nothing left to describe.
    existing = (
        db.query(UserPermissionOverride)
        .filter(
            UserPermissionOverride.user_id == user_id,
            UserPermissionOverride.permission_key == permission_slug,
        )
        .first()
    )
    previous = None if existing is None else {
        "granted": existing.granted,
        "reason": existing.notes or None,
        "granted_by_user_id": existing.granted_by_user_id,
    }

    deleted = (
        db.query(UserPermissionOverride)
        .filter(
            UserPermissionOverride.user_id == user_id,
            UserPermissionOverride.permission_key == permission_slug,
        )
        .delete()
    )

    # ⚠️ ONLY WHEN SOMETHING WAS ACTUALLY REMOVED. A reset of a permission that
    # carried no override changed nothing, and an audit row for it would be a
    # record of an event that did not happen.
    if deleted:
        _log_permission_change(
            db, action=PERMISSION_RESET, effect="reset_to_role_default",
            tenant_id=tenant_id, target=target,
            permission_key=permission_slug, actor_id=actor_id, reason=reason,
            previous=previous,
        )
    db.commit()
    return deleted > 0


def _validate_user_tenant(db: Session, user_id: str, tenant_id: str) -> User:
    user = (
        db.query(User)
        .filter(User.id == user_id, User.company_id == tenant_id)
        .first()
    )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    return user


def _validate_permission_slug(db: Session, slug: str, tenant_id: str) -> None:
    """Validate that the permission slug is either a system permission or a custom one for this tenant."""
    all_system = set(get_all_permission_keys())
    if slug in all_system:
        return

    if slug.startswith("custom."):
        custom = (
            db.query(CustomPermission)
            .filter(CustomPermission.tenant_id == tenant_id, CustomPermission.slug == slug)
            .first()
        )
        if custom:
            return

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Invalid permission slug: {slug}",
    )


# ---------------------------------------------------------------------------
# Custom permissions CRUD
# ---------------------------------------------------------------------------


def _slugify(name: str) -> str:
    """Convert a human name to a slug: 'Approve Spring Burials' → 'approve_spring_burials'."""
    s = name.lower().strip()
    s = re.sub(r"[^a-z0-9\s]", "", s)
    s = re.sub(r"\s+", "_", s)
    return s


def get_custom_permissions(db: Session, tenant_id: str) -> list[CustomPermission]:
    return (
        db.query(CustomPermission)
        .filter(CustomPermission.tenant_id == tenant_id)
        .order_by(CustomPermission.name)
        .all()
    )


def create_custom_permission(
    db: Session,
    tenant_id: str,
    name: str,
    description: str | None,
    notification_routing: bool,
    access_gating: bool,
    created_by: str | None,
) -> CustomPermission:
    slug = f"custom.{_slugify(name)}"

    existing = (
        db.query(CustomPermission)
        .filter(CustomPermission.tenant_id == tenant_id, CustomPermission.slug == slug)
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Custom permission '{slug}' already exists",
        )

    perm = CustomPermission(
        tenant_id=tenant_id,
        slug=slug,
        name=name,
        description=description,
        notification_routing=notification_routing,
        access_gating=access_gating,
        created_by_user_id=created_by,
    )
    db.add(perm)
    db.commit()
    db.refresh(perm)
    return perm


def update_custom_permission(
    db: Session,
    perm_id: str,
    tenant_id: str,
    name: str | None = None,
    description: str | None = None,
    notification_routing: bool | None = None,
    access_gating: bool | None = None,
) -> CustomPermission:
    perm = (
        db.query(CustomPermission)
        .filter(CustomPermission.id == perm_id, CustomPermission.tenant_id == tenant_id)
        .first()
    )
    if not perm:
        raise HTTPException(status_code=404, detail="Custom permission not found")

    if name is not None:
        perm.name = name
        perm.slug = f"custom.{_slugify(name)}"
    if description is not None:
        perm.description = description
    if notification_routing is not None:
        perm.notification_routing = notification_routing
    if access_gating is not None:
        perm.access_gating = access_gating

    db.commit()
    db.refresh(perm)
    return perm


def delete_custom_permission(db: Session, perm_id: str, tenant_id: str) -> None:
    perm = (
        db.query(CustomPermission)
        .filter(CustomPermission.id == perm_id, CustomPermission.tenant_id == tenant_id)
        .first()
    )
    if not perm:
        raise HTTPException(status_code=404, detail="Custom permission not found")

    # Check if any users have this permission
    assigned = (
        db.query(UserPermissionOverride)
        .filter(UserPermissionOverride.permission_key == perm.slug)
        .count()
    )
    if assigned > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete: {assigned} user(s) have this permission assigned. Remove assignments first.",
        )

    db.delete(perm)
    db.commit()


# ---------------------------------------------------------------------------
# Permission audit log
# ---------------------------------------------------------------------------


#: What `effect` reads as on screen. One place, so the three strings and the
#: three sentences cannot drift.
_EFFECT_WORDS = {
    "granted": "Granted",
    "revoked": "Revoked",
    "reset_to_role_default": "Reset to role default",
}


def get_permission_audit_log(
    db: Session, user_id: str, tenant_id: str, limit: int = 50
) -> list[dict]:
    """The real change history for one user's permissions.

    ⚠️ **THIS FUNCTION WAS NAMED `audit_log` AND READ LIVE STATE.** Until
    2026-12-08 it listed the user's CURRENT `user_permission_overrides` rows —
    so a grant later revoked showed only as "Revoked" (the row is overwritten
    in place), and a reset made the entire entry vanish, history included. A
    live-state view wearing an audit name is worse than no audit view: it looks
    like the question was answered.

    It now reads `audit_logs`, which is append-only.

    ⚠️ **AND IT WILL BE SHORTER THAN THE OLD ONE FOR ANY CHANGE MADE BEFORE
    2026-12-08 — CORRECTLY.** Production holds four override rows with no audit
    row behind them; those four now return NOTHING here, because no history was
    ever recorded for them. Who currently holds what is still shown on the
    permissions screen itself, from the live row. An empty history is the honest
    answer to "what happened", and inventing entries from current state is how
    the old function came to mislead.
    """
    _validate_user_tenant(db, user_id, tenant_id)

    rows = (
        db.query(AuditLog)
        .filter(
            AuditLog.company_id == tenant_id,
            AuditLog.entity_type == PERMISSION_ENTITY,
            AuditLog.entity_id == user_id,
        )
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .all()
    )

    actor_ids = {r.user_id for r in rows if r.user_id}
    actors = {}
    if actor_ids:
        found = db.query(User).filter(User.id.in_(actor_ids)).all()
        actors = {u.id: f"{u.first_name} {u.last_name}".strip() or u.email
                  for u in found}

    out = []
    for r in rows:
        changes = r.changes
        if isinstance(changes, str):
            try:
                changes = json.loads(changes)
            except (ValueError, TypeError):
                changes = {}
        changes = changes or {}
        effect = changes.get("effect", "")
        key = changes.get("permission_key", "")
        out.append({
            "permission_key": key,
            "permission_name": PERMISSION_DISPLAY_NAMES.get(key, key),
            # ⚠️ `granted` is None for a reset, which is neither. The screen
            # renders a third badge rather than folding it into "revoked" — a
            # reset returns somebody to their ROLE's answer, which may be
            # either.
            "granted": True if effect == "granted" else (
                False if effect == "revoked" else None),
            "effect": effect,
            "change": _EFFECT_WORDS.get(effect, effect or "Changed"),
            # ⚠️ The LABEL captured at write time wins over a live lookup, so an
            # entry survives the actor's user row being deleted.
            "granted_by": actors.get(r.user_id) or "System",
            "granted_at": r.created_at.isoformat() if r.created_at else None,
            "notes": changes.get("reason"),
            "previous": changes.get("previous"),
        })
    return out


# ---------------------------------------------------------------------------
# Seed permission catalog
# ---------------------------------------------------------------------------


def seed_permission_catalog(db: Session) -> int:
    """Seed the permission_catalog table from the registry. Idempotent."""
    from app.core.permissions import PERMISSION_CATEGORIES, ROLE_DEFAULTS

    created = 0
    for category, modules in PERMISSION_CATEGORIES.items():
        for module, actions in modules.items():
            for action in actions:
                slug = f"{module}.{action}"
                existing = (
                    db.query(PermissionCatalog)
                    .filter(PermissionCatalog.slug == slug)
                    .first()
                )
                if existing:
                    continue

                # Determine which roles get this by default
                default_roles = []
                for role_slug, perms in ROLE_DEFAULTS.items():
                    if slug in perms:
                        default_roles.append(role_slug)

                name = PERMISSION_DISPLAY_NAMES.get(slug, slug.replace(".", " ").replace("_", " ").title())

                perm = PermissionCatalog(
                    slug=slug,
                    name=name,
                    description=None,
                    category=category,
                    is_system=True,
                    is_toggle=True,
                    default_for_roles=",".join(default_roles) if default_roles else None,
                )
                db.add(perm)
                created += 1

    if created:
        db.commit()
        logger.info(f"Seeded {created} permission catalog entries")
    return created
