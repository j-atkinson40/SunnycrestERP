"""
Permission registry — single source of truth for all available permissions.

Each module defines a list of actions. New modules are added here as they're built.
The flat permission key format is "module.action" (e.g., "users.view").

Permissions are grouped by category for the UI.
"""

# ── Permission definitions by category ──────────────────────────────────────

PERMISSION_CATEGORIES: dict[str, dict[str, list[str]]] = {
    "financials": {
        "financials": ["view"],
        "financials.invoices": ["view", "create", "edit", "void"],
        "financials.payments": ["view", "create"],
        "financials.ar": ["view", "action"],
        "financials.statements": ["view", "create"],
        "financials.price_management": ["view", "edit"],
        "financials.ap": ["view", "action"],
        "orders": ["view_from_invoice"],
        "purchase_orders": ["view_from_ap"],
        "invoice": ["approve"],
        "reports": ["view"],
    },
    "operations": {
        "operations": ["view"],
        "orders": ["view", "create", "edit", "edit_status", "edit_scheduling_fields", "view_assigned", "mark_delivered"],
        "order_station": ["view"],
        "operations_board": ["view", "edit"],
        "scheduling_board": ["view"],
        "driver.console": ["view"],
    },
    "production": {
        "production_hub": ["view", "edit"],
        "production_log": ["view", "create", "edit", "delete"],
        "work_orders": ["view", "create", "edit", "delete"],
        "qc": ["view", "create", "edit", "delete"],
        "pour_events": ["view", "create", "edit"],
        "mix_designs": ["view", "create", "edit", "delete"],
        "cure_schedules": ["view", "create", "edit", "delete"],
    },
    "crm": {
        "crm": ["view"],
        "crm.companies": ["create", "edit"],
        "crm.contacts": ["create", "edit"],
        "crm.call_log": ["view"],
    },
    "legacy": {
        "legacy": ["view", "create", "review"],
        "legacy_studio": ["view", "create", "edit", "approve", "send", "delete"],
        "personalization": ["view", "create", "complete", "approve"],
    },
    "disinterment": {
        "disinterments": ["view", "manage", "schedule", "sign"],
        "disinterment_settings": ["manage"],
        "union_rotations": ["view", "manage"],
    },
    "knowledge_training": {
        "knowledge_base": ["view", "edit"],
        "training": ["view", "edit", "admin"],
    },
    # Weekly payroll dues review. A narrow area on purpose: the `payroll` system
    # role is `limited_to_areas=["payroll"]`, so these two keys plus the common
    # shell set are the whole of what that role can reach. See app/core/areas.py.
    "payroll": {
        # ⚠️ `upload` ADDED 2026-11-13. See PAYROLL_DEFAULT_PERMISSIONS below
        # for why the 2026-11-03 admin-only reasoning no longer holds.
        # ⚠️ `hours_answer` ADDED 2026-12-08, AND IT IS THE FIRST PAYROLL KEY
        # THAT IS NOT A SLICE OF `view`. The other three are degrees of the same
        # access: everyone holding them sees the week's rates, wages and dues.
        # `hours_answer` sees HOURS AND PUNCHES for the people in questions put
        # to the holder and nothing else, ever — so it is granted to people who
        # must never see pay (Tom in the yard knows who left early; he has no
        # business knowing what anyone earns).
        #
        # ⚠️ **IT IS IN NO ROLE DEFAULT, DELIBERATELY.** See
        # `PAYROLL_DEFAULT_PERMISSIONS` below. It is granted per user, through
        # `UserPermissionOverride`, on whatever role the person already holds.
        "payroll": ["view", "approve", "upload", "hours_answer"],
    },
    "settings": {
        "settings": ["view"],
        "settings.users": ["manage"],
        "settings.billing": ["view", "edit"],
        "settings.integrations": ["manage"],
        "settings.permissions": ["manage"],
    },
    "other": {
        "dashboard": ["view"],
        "audit": ["view"],
        "company": ["view", "edit"],
        "employees": ["view", "edit", "view_notes"],
        "users": ["view", "create", "edit", "delete"],
        "roles": ["view", "create", "edit", "delete"],
        "departments": ["view", "create", "edit", "delete"],
        "products": ["view", "create", "edit", "delete"],
        "inventory": ["view", "create", "edit", "delete"],
        "equipment": ["view", "create", "edit", "delete"],
        "customers": ["view", "create", "edit", "delete"],
        "vendors": ["view", "create", "edit", "delete"],
        "delivery": ["view", "create", "edit", "delete", "dispatch", "track", "assign_driver", "finalize_schedule", "edit_hole_dug"],
        "drivers": ["view", "create", "edit", "delete"],
        "vehicles": ["view", "create", "edit", "delete"],
        "routes": ["view", "create", "edit", "delete", "dispatch"],
        "carriers": ["view", "create", "edit", "delete"],
        "safety": ["view", "create", "edit", "delete"],
        "safety.trainer": ["view", "generate", "approve"],
        "announcements": ["view", "create", "edit", "delete"],
        # Funeral home modules
        # fh_cases.aftercare — granted to FH-director role at seed; gates
        # funeral_followup_pending §19 notification dispatch. Recipient-grain
        # narrower than fh_cases.edit because aftercare workflows may be
        # delegated to specific staff (per (c) build arc, Lock 1 refinement).
        "fh_cases": ["view", "create", "edit", "delete", "aftercare"],
        "fh_price_list": ["view", "create", "edit"],
        "fh_vault_orders": ["view", "create", "edit"],
        "fh_obituaries": ["view", "create", "edit"],
        "fh_invoices": ["view", "create", "edit", "void"],
        "fh_compliance": ["view"],
        "fh_portal": ["manage"],
        # AP module (legacy keys)
        "ap": [
            "view", "create_po", "receive", "create_bill",
            "approve_bill", "record_payment", "export", "void",
        ],
        # AR module (legacy keys)
        "ar": [
            "view", "create_quote", "create_order", "update_order",
            "create_invoice", "record_payment", "void",
        ],
    },
}

# Backward-compatible flat dict for existing code that uses PERMISSIONS
PERMISSIONS: dict[str, list[str]] = {}
for _cat_modules in PERMISSION_CATEGORIES.values():
    for _module, _actions in _cat_modules.items():
        if _module in PERMISSIONS:
            existing = set(PERMISSIONS[_module])
            existing.update(_actions)
            PERMISSIONS[_module] = sorted(existing)
        else:
            PERMISSIONS[_module] = _actions


def get_all_permission_keys() -> list[str]:
    """Return flat list of all permission keys, e.g. ['dashboard.view', 'users.view', ...]"""
    return [
        f"{module}.{action}"
        for module, actions in PERMISSIONS.items()
        for action in actions
    ]


def get_permissions_by_category() -> dict[str, list[dict]]:
    """Every registered permission, grouped by category, for the UI.

    This is the registry's own account of itself, and it is what the
    permissions screen renders. Four fields per key:

        slug               the permission key, e.g. "payroll.hours_answer"
        display_name       PERMISSION_DISPLAY_NAMES if curated, else the SLUG
        category           the PERMISSION_CATEGORIES key it sits under
        admin_grants_only  whether only an admin may grant it

    ⚠️ THE FALLBACK IS THE RAW SLUG, NOT A GENERATED TITLE, AND THAT IS A
    DELIBERATE CHANGE. This used to return `_slug_to_name(slug)`, which turned
    "users.delete" into "Delete Users" — plausible, authoritative-looking, and
    constructed. **141 of the 209 registered keys have no curated name**, so
    that generator was writing most of what an admin read while granting
    access, and for a three-part slug it DROPPED THE MODULE:
    "financials.invoices.view" rendered as "View Invoices", which collides
    across categories and is exactly the constructed-name hazard CLAUDE.md §11
    describes.

    Ruled by James, 2026-12-11: "display names with slug fallback". An
    uncurated key now shows its key. That is uglier and it is honest — and it
    makes the 141 missing names VISIBLE, so they can be written, rather than
    papered over by a title generator.
    """
    result: dict[str, list[dict]] = {}
    for category, modules in PERMISSION_CATEGORIES.items():
        perms = []
        for module, actions in modules.items():
            for action in actions:
                slug = f"{module}.{action}"
                perms.append({
                    "slug": slug,
                    "display_name": PERMISSION_DISPLAY_NAMES.get(slug, slug),
                    "category": category,
                    "admin_grants_only": slug in ADMIN_GRANTS_ONLY,
                })
        result[category] = perms
    return result


# ── PERMISSION DISPLAY NAMES ────────────────────────────────────────────────
# Used in the UI for human-readable permission names

PERMISSION_DISPLAY_NAMES: dict[str, str] = {
    "payroll.view": "View payroll reports",
    "payroll.approve": "Approve a payroll week",
    "payroll.upload": "Upload payroll hours and registers",
    "payroll.hours_answer": (
        "Answer payroll questions — hours and punches only, never pay"
    ),
    "financials.view": "View Financials",
    "financials.invoices.view": "View Invoices",
    "financials.invoices.create": "Create Invoices",
    "financials.invoices.edit": "Edit Invoices",
    "financials.invoices.void": "Void Invoices",
    "financials.payments.view": "View Payments",
    "financials.payments.create": "Record Payments",
    "financials.ar.view": "View AR",
    "financials.ar.action": "Take Action on AR",
    "financials.statements.view": "View Statements",
    "financials.statements.create": "Create Statements",
    "financials.price_management.view": "View Price Management",
    "financials.price_management.edit": "Edit Price Management",
    "financials.ap.view": "View AP",
    "financials.ap.action": "Take Action on AP",
    "orders.view_from_invoice": "View Orders from Invoice Context",
    "purchase_orders.view_from_ap": "View POs from AP Context",
    "invoice.approve": "Approve Invoices",
    "reports.view": "View Reports",
    "operations.view": "View Operations",
    "orders.view": "View Orders",
    "orders.create": "Create Orders",
    "orders.edit": "Edit Orders",
    "orders.edit_status": "Update Order Status",
    "orders.view_assigned": "View Assigned Orders",
    "orders.mark_delivered": "Mark Orders Delivered",
    "order_station.view": "View Order Station",
    "operations_board.view": "View Operations Board",
    "operations_board.edit": "Edit Operations Board",
    "scheduling_board.view": "View Scheduling Board",
    "driver.console.view": "Access Driver Console",
    "production_hub.view": "View Production Hub",
    "production_hub.edit": "Edit Production Hub",
    "crm.view": "View CRM",
    "crm.companies.create": "Create Companies",
    "crm.companies.edit": "Edit Companies",
    "crm.contacts.create": "Create Contacts",
    "crm.contacts.edit": "Edit Contacts",
    "crm.call_log.view": "View Call Log",
    "legacy.view": "View Legacy Proofs",
    "legacy.create": "Create Legacy Proofs",
    "legacy.review": "Review/Approve Legacy Proofs",
    "knowledge_base.view": "View Knowledge Base",
    "knowledge_base.edit": "Edit Knowledge Base",
    "training.view": "View Training",
    "training.edit": "Edit Training",
    "training.admin": "Administer Training",
    "settings.view": "View Settings",
    "settings.users.manage": "Manage Users",
    "settings.billing.view": "View Billing",
    "settings.billing.edit": "Edit Billing",
    "settings.integrations.manage": "Manage Integrations",
    "settings.permissions.manage": "Manage Permissions",
    # Disinterment
    "disinterments.view": "View Disinterment Cases",
    "disinterments.manage": "Manage Disinterment Cases",
    "disinterments.schedule": "Schedule Disinterments",
    "disinterments.sign": "Sign Disinterment Documents",
    "disinterment_settings.manage": "Manage Disinterment Settings",
    "union_rotations.view": "View Union Rotation Lists",
    "union_rotations.manage": "Manage Union Rotation Lists",
    # Safety trainer
    "safety.trainer.view": "View Safety Programs",
    "safety.trainer.generate": "Generate Safety Programs",
    "safety.trainer.approve": "Approve Safety Programs",
    # Funeral home — aftercare ((c) build arc Lock 1 / Phase A.0)
    "fh_cases.aftercare": "Action Aftercare Follow-Ups",
}


# ── Default permissions for seeded system roles ──────────────────────────────

ADMIN_DEFAULT_PERMISSIONS: list[str] = []  # Wildcard — handled by permission_service.py

ACCOUNTANT_DEFAULT_PERMISSIONS = [
    "financials.view",
    "financials.invoices.view",
    "financials.invoices.create",
    "financials.invoices.edit",
    "financials.invoices.void",
    "financials.payments.view",
    "financials.payments.create",
    "financials.ar.view",
    "financials.ar.action",
    "financials.statements.view",
    "financials.statements.create",
    "financials.price_management.view",
    "financials.price_management.edit",
    "financials.ap.view",
    "financials.ap.action",
    "crm.view",
    "orders.view_from_invoice",
    "purchase_orders.view_from_ap",
    "reports.view",
    "invoice.approve",
    # Legacy keys kept for backward compat
    "dashboard.view",
    "products.view",
    "inventory.view",
    "audit.view",
    "company.view",
    "departments.view",
    "employees.view",
    "customers.view",
    "vendors.view",
    "ap.view",
    "ap.create_po",
    "ap.create_bill",
    "ap.approve_bill",
    "ap.record_payment",
    "ap.export",
    "ap.void",
    "ar.view",
    "ar.create_quote",
    "ar.create_order",
    "ar.update_order",
    "ar.create_invoice",
    "ar.record_payment",
    "ar.void",
]

# Backward compat alias
#: ⚠️ AN ALIAS, WHICH IS WHY THE PAYROLL KEYS ARE NOT IN THE LIST ABOVE.
#: `accounting` and `accountant` are two different slugs sharing one permission
#: list. The old payroll gate compared the literal string `"accountant"`, so a
#: user on `accounting` was ALREADY refused — and r222 deliberately excluded that
#: slug for exactly that reason.
#:
#: Putting `payroll.view` into the shared list therefore WIDENED access through
#: the alias: measured in CI on a freshly-seeded database, 4 `accounting` roles
#: acquired it, contradicting the migration sitting next to it. My dev database
#: hid this completely, because its roles predate the change and
#: `seed_default_roles` skips roles that already exist — so the grant only
#: appears where roles are created fresh.
#:
#: The keys now hang off the `accountant` ENTRY in `_SYSTEM_ROLES`, not off this
#: list. Test: `test_payroll_role_slice.py::test_r222_granted_accountant_and_
#: deliberately_not_accounting`.
ACCOUNTING_DEFAULT_PERMISSIONS = ACCOUNTANT_DEFAULT_PERMISSIONS

#: The payroll keys an `accountant` gets ON TOP of the shared list, preserving
#: the access the old slug gate gave them. Deliberately NOT part of
#: ACCOUNTANT_DEFAULT_PERMISSIONS, so the `accounting` alias does not inherit it.
ACCOUNTANT_PAYROLL_PERMISSIONS = [
    "payroll.view",
    "payroll.approve",
]

#: ⚠️ **THE ONE ANSWER TO "WHAT DOES AN ACCOUNTANT GET", AND THERE WERE THREE
#: PRODUCERS OF IT.** `_SYSTEM_ROLES` builds the role for new companies and
#: `scripts/seed_staging.py:381` builds it for testco — independently. Moving the
#: payroll keys out of the shared list to un-widen the `accounting` alias fixed
#: the alias and silently stripped payroll from the seed_staging accountant,
#: because that file composes its own list.
#:
#: Measured: CI went red with 28 failures on the accountant identity while the
#: same tests passed locally, because my dev accountant predated the change and
#: the seeder skips roles that already exist. Two defects in one arc from the
#: same cause — one fact with more than one producer.
#:
#: Every producer of the accountant role now reads THIS. The `accounting` slug
#: continues to read `ACCOUNTING_DEFAULT_PERMISSIONS`, which is the base alias
#: and carries no payroll keys. The difference between the two is asserted by
#: `test_payroll_role_slice.py::test_accountant_and_accounting_differ_by_exactly_payroll`.
ACCOUNTANT_FULL_PERMISSIONS = (
    ACCOUNTANT_DEFAULT_PERMISSIONS + ACCOUNTANT_PAYROLL_PERMISSIONS
)

OFFICE_STAFF_DEFAULT_PERMISSIONS = [
    "operations.view",
    "orders.view",
    "orders.create",
    "orders.edit",
    "order_station.view",
    "scheduling_board.view",
    "crm.view",
    "crm.companies.create",
    "crm.companies.edit",
    "crm.contacts.create",
    "crm.contacts.edit",
    "crm.call_log.view",
    "knowledge_base.view",
    "training.view",
    # Legacy keys kept for backward compat
    "dashboard.view",
    "customers.view",
    "customers.create",
    "customers.edit",
    "products.view",
    "ar.view",
    "ar.create_quote",
    "ar.create_order",
    "ar.update_order",
    "ar.create_invoice",
    "ar.record_payment",
    "delivery.view",
    "drivers.view",
    "routes.view",
    "safety.view",
    "announcements.view",
    "announcements.create",
    "legacy_studio.view",
    "legacy_studio.create",
    "legacy_studio.edit",
    "inventory.view",
    "equipment.view",
    "work_orders.view",
    "personalization.view",
    # Disinterment
    "disinterments.view",
    "disinterments.manage",
]

# Optional toggles for office_staff (off by default, can be granted per-user)
OFFICE_STAFF_OPTIONAL_TOGGLES = [
    "financials.view",
    "financials.ar.view",
    "financials.ar.action",
    "financials.invoices.view",
    "financials.invoices.create",
    "operations_board.view",
    "invoice.approve",
    "legacy.create",
    "legacy.review",
]

PRODUCTION_DEFAULT_PERMISSIONS = [
    "operations_board.view",
    "operations_board.edit",
    "scheduling_board.view",
    "production_hub.view",
    "production_hub.edit",
    "orders.view",
    "orders.edit_status",
    "crm.view",
    "knowledge_base.view",
    "training.view",
    # Legacy keys kept for backward compat
    "dashboard.view",
    "ar.view",
    "ar.update_order",
    "production_log.view",
    "production_log.create",
    "production_log.edit",
    "work_orders.view",
    "work_orders.create",
    "qc.view",
    "qc.create",
    "safety.view",
    "safety.create",
    "equipment.view",
    "inventory.view",
    "announcements.view",
    "personalization.view",
    # Disinterment
    "disinterments.view",
    "disinterments.manage",
    "disinterments.schedule",
    "union_rotations.view",
]

# Optional toggles for production (off by default)
PRODUCTION_OPTIONAL_TOGGLES = [
    "order_station.view",
]

# Dispatcher — Phase B Session 1. Scheduling-focused role for the
# Dispatch Monitor + Scheduling Focus workflow. Manages driver
# assignments, delivery schedules, and hole-dug status. Read access
# to orders and related customer/cemetery records; no financial
# permissions. Explicitly NOT admin.
DISPATCHER_DEFAULT_PERMISSIONS = [
    # Dashboard + core navigation
    "dashboard.view",
    # Delivery operations — primary role focus
    "delivery.view",
    "delivery.edit",
    "delivery.create",
    "delivery.dispatch",
    "delivery.track",
    "delivery.assign_driver",
    "delivery.finalize_schedule",
    "delivery.edit_hole_dug",
    # Routes + drivers — need to see + assign
    "routes.view",
    "routes.edit",
    "routes.dispatch",
    "drivers.view",
    "vehicles.view",
    # Orders — read access + scheduling-field edits only
    "orders.view",
    "orders.edit_scheduling_fields",
    "orders.view_assigned",
    # Scheduling board + operations board for context
    "scheduling_board.view",
    "operations_board.view",
    # Customers + CRM read access for context
    "customers.view",
    "crm.view",
    # Legacy delivery-module keys kept for backward compat
    "ar.view",
    "ar.update_order",
]

DRIVER_DEFAULT_PERMISSIONS = [
    "driver.console.view",
    "orders.view_assigned",
    "orders.mark_delivered",
    # Legacy keys kept for backward compat
    "dashboard.view",
    "ar.view",
    "ar.update_order",
    "orders.view",
    "delivery.view",
    # ⚠️ **`delivery.update_status` AND `delivery.mark_delivered` REMOVED
    # 2026-12-08.** Neither was ever a registered permission: they were in this
    # list and nowhere else in `app/` or `frontend/src`, no endpoint gated on
    # either, and `_validate_permission_slug` would have refused both for a
    # per-user grant. The real key is `orders.mark_delivered`, three lines up —
    # these read as that key written under the wrong module.
    #
    # ⚠️ **PRODUCTION STILL HOLDS 4 `role_permissions` ROWS FOR EACH**, measured
    # 2026-12-08 read-only. They are not deleted here: a seed skips roles that
    # already exist, so this change stops them being created and leaves the
    # existing rows alone. They grant nothing, because nothing reads them.
    "routes.view",
    "drivers.view",
    "safety.view",
]

EMPLOYEE_DEFAULT_PERMISSIONS = [
    "dashboard.view",
    "delivery.view",
    "drivers.view",
    "routes.view",
    "safety.view",
    "work_orders.view",
]

# Manager — everything except user/role deletion
#: ⚠️ **PERMISSION KEYS THAT BELONG TO NO ROLE BY DEFAULT.** An admin grants
#: these per user, through `UserPermissionOverride`, on whatever role the person
#: already holds. The admin role itself reaches them through the wildcard branch
#: of `get_user_permissions`, not through a default list —
#: `ADMIN_DEFAULT_PERMISSIONS` is `[]`.
#:
#: ⚠️ **THIS SET IS A DECLARATION, NOT A DUMPING GROUND.** `test_permission_
#: coverage.py` requires every registered key to be in some role's default OR in
#: here, and separately requires every key in here to be genuinely absent from
#: every role default — so it cannot be used to silence a key that IS assigned.
#: Each entry carries its reason:
ADMIN_GRANTS_ONLY: frozenset[str] = frozenset({
    # Destructive and irreversible. Pre-dates this set; it was one of the two
    # names in the old derived expression's exclusion tuple.
    "users.delete",
    # Same. Deleting a role silently re-resolves every user on it.
    "roles.delete",
    # ⚠️ Holding it is a STATEMENT that this person is asked payroll questions
    # (James, 2026-12-08). It sees hours and punches for the people in questions
    # put to them and never pay, and the scope comes from being asked, not from
    # the role — see `app/services/payroll/hours_answer.py`.
    "payroll.hours_answer",
    # ⚠️ **MOVED HERE 2026-12-08.** It gates every endpoint in
    # `api/routes/permissions.py`, including `POST /users/{id}/grant` — so a
    # holder can grant themselves anything in the registry. It was reaching
    # manager and director through the old derived list, which nobody chose.
    #
    # ⚠️ **MEASURED ON PRODUCTION BEFORE MOVING IT, READ-ONLY, 2026-12-08**, per
    # James's instruction to stop if a real manager relied on it:
    #   · `manager` is held by ZERO users across all four tenants;
    #   · `director` is held by TWO, both seeded demo users on `hopkins-fh`
    #     (the synthetic FH dev tenant), `@hopkinsfh.example.com`;
    #   · `audit_logs` has **0 rows** with `entity_type='role'` — out of 4,526
    #     audit rows, so the instrument is alive and the zero is a finding;
    #   · the 4 `user_permission_overrides` rows were all granted by
    #     `admin@testco.com`, an admin, and none is this key.
    # Nobody real relies on it.
    #
    # ⚠️ **THIS CHANGES THE SEED, NOT EXISTING ROWS.** `seed_default_roles`
    # skips roles that already exist, so `hopkins-fh`'s director role keeps the
    # `role_permissions` row it has. Removing those would need a migration and
    # is not done here — the only holders are two demo users on a synthetic
    # tenant.
    "settings.permissions.manage",
})

#: Manager, and Director — both system roles bind this list in
#: `role_service._SYSTEM_ROLES`, so a key added here is granted to BOTH.
#:
#: ⚠️ **AN EXPLICIT LIST SINCE 2026-12-08, AND THAT IS THE WHOLE POINT OF THE
#: CHANGE.** It used to read:
#:
#:     MANAGER_DEFAULT_PERMISSIONS = [
#:         k for k in get_all_permission_keys()
#:         if k not in ("users.delete", "roles.delete")
#:     ]
#:
#: — so **every new permission key landed on manager and director at seed time
#: without anybody deciding.** Found on 2026-12-08 when a test asserting
#: `payroll.hours_answer` was in no role default went red, correctly, for a
#: reason nobody had in mind. James ruled the list explicit: *"Any new permission
#: then has to be deliberately given to a role, and a test fails if a permission
#: isn't assigned anywhere and isn't marked 'admin grants only'."*
#:
#: ⚠️ **WHAT THIS LIST ASSERTS, AND WHAT IT DOES NOT.** It is a MEASURED SNAPSHOT
#: of the 206 keys the derived expression granted on 2026-12-08 — so no existing
#: manager or director loses or gains anything, which is the only safe way to
#: change the shape of a grant list. It does **NOT** assert that each of the 206
#: was reviewed and wanted; nobody has done that, and saying otherwise would be
#: the `is_manufactured` defect of §5 — a plausible value nobody measured,
#: written as though somebody had. The per-category reasons below describe why
#: the GROUP is plausible for these two roles, not that each key was weighed.
#:
#: ⚠️ Reviewing it per key is real work and is NOT done here. Two entries are
#: flagged inline as the ones most worth a second look.
MANAGER_DEFAULT_PERMISSIONS: list[str] = [
    # ── financials (19)
    #   A manager signs off invoices, payments and statements; a
    #   director bills the family.
    "financials.ap.action",
    "financials.ap.view",
    "financials.ar.action",
    "financials.ar.view",
    "financials.invoices.create",
    "financials.invoices.edit",
    "financials.invoices.view",
    "financials.invoices.void",
    "financials.payments.create",
    "financials.payments.view",
    "financials.price_management.edit",
    "financials.price_management.view",
    "financials.statements.create",
    "financials.statements.view",
    "financials.view",
    "invoice.approve",
    "orders.view_from_invoice",
    "purchase_orders.view_from_ap",
    "reports.view",

    # ── operations (13)
    #   Orders and the boards are the daily job of both roles.
    "driver.console.view",
    "operations.view",
    "operations_board.edit",
    "operations_board.view",
    "order_station.view",
    "orders.create",
    "orders.edit",
    "orders.edit_scheduling_fields",
    "orders.edit_status",
    "orders.mark_delivered",
    "orders.view",
    "orders.view_assigned",
    "scheduling_board.view",

    # ── production (25)
    #   A manager covers the plant when the production lead is out.
    "cure_schedules.create",
    "cure_schedules.delete",
    "cure_schedules.edit",
    "cure_schedules.view",
    "mix_designs.create",
    "mix_designs.delete",
    "mix_designs.edit",
    "mix_designs.view",
    "pour_events.create",
    "pour_events.edit",
    "pour_events.view",
    "production_hub.edit",
    "production_hub.view",
    "production_log.create",
    "production_log.delete",
    "production_log.edit",
    "production_log.view",
    "qc.create",
    "qc.delete",
    "qc.edit",
    "qc.view",
    "work_orders.create",
    "work_orders.delete",
    "work_orders.edit",
    "work_orders.view",

    # ── crm (6)
    #   Both roles talk to funeral homes and cemeteries directly.
    "crm.call_log.view",
    "crm.companies.create",
    "crm.companies.edit",
    "crm.contacts.create",
    "crm.contacts.edit",
    "crm.view",

    # ── legacy (13)
    #   Legacy and personalization work is the director's own.
    "legacy.create",
    "legacy.review",
    "legacy.view",
    "legacy_studio.approve",
    "legacy_studio.create",
    "legacy_studio.delete",
    "legacy_studio.edit",
    "legacy_studio.send",
    "legacy_studio.view",
    "personalization.approve",
    "personalization.complete",
    "personalization.create",
    "personalization.view",

    # ── disinterment (7)
    #   Disinterments are scheduled and signed by these two roles.
    "disinterment_settings.manage",
    "disinterments.manage",
    "disinterments.schedule",
    "disinterments.sign",
    "disinterments.view",
    "union_rotations.manage",
    "union_rotations.view",

    # ── knowledge_training (5)
    #   Both maintain the knowledge base and training content.
    "knowledge_base.edit",
    "knowledge_base.view",
    "training.admin",
    "training.edit",
    "training.view",

    # ── payroll (3)
    #   ⚠️ view/approve/upload ONLY. `payroll.hours_answer` is NOT here
    #   — it is ADMIN_GRANTS_ONLY. These two roles already see the week's
    #   rates and dues through `payroll.view`.
    "payroll.approve",
    "payroll.upload",
    "payroll.view",

    # ── settings (6)
    #   ⚠️ **`settings.permissions.manage` IS NO LONGER HERE — REMOVED
    #   2026-12-08.** It gates `POST /permissions/users/{id}/grant`, so a holder
    #   could grant themselves any permission in the registry, including every
    #   payroll key. James: *"that lets a manager give themselves any
    #   permission, including payroll. I'd make it admin-only."* It is now in
    #   ADMIN_GRANTS_ONLY. Measured on production first — see that set's note.
    "settings.billing.edit",
    "settings.billing.view",
    "settings.integrations.manage",
    "settings.users.manage",
    "settings.view",

    # ── other (109)
    #   Everything the registry did not file elsewhere. ⚠️ The bulk of
    #   the list, and the part least likely to have been reviewed per key.
    "announcements.create",
    "announcements.delete",
    "announcements.edit",
    "announcements.view",
    "ap.approve_bill",
    "ap.create_bill",
    "ap.create_po",
    "ap.export",
    "ap.receive",
    "ap.record_payment",
    "ap.view",
    "ap.void",
    "ar.create_invoice",
    "ar.create_order",
    "ar.create_quote",
    "ar.record_payment",
    "ar.update_order",
    "ar.view",
    "ar.void",
    "audit.view",
    "carriers.create",
    "carriers.delete",
    "carriers.edit",
    "carriers.view",
    "company.edit",
    "company.view",
    "customers.create",
    "customers.delete",
    "customers.edit",
    "customers.view",
    "dashboard.view",
    "delivery.assign_driver",
    "delivery.create",
    "delivery.delete",
    "delivery.dispatch",
    "delivery.edit",
    "delivery.edit_hole_dug",
    "delivery.finalize_schedule",
    "delivery.track",
    "delivery.view",
    "departments.create",
    "departments.delete",
    "departments.edit",
    "departments.view",
    "drivers.create",
    "drivers.delete",
    "drivers.edit",
    "drivers.view",
    "employees.edit",
    "employees.view",
    "employees.view_notes",
    "equipment.create",
    "equipment.delete",
    "equipment.edit",
    "equipment.view",
    "fh_cases.aftercare",
    "fh_cases.create",
    "fh_cases.delete",
    "fh_cases.edit",
    "fh_cases.view",
    "fh_compliance.view",
    "fh_invoices.create",
    "fh_invoices.edit",
    "fh_invoices.view",
    "fh_invoices.void",
    "fh_obituaries.create",
    "fh_obituaries.edit",
    "fh_obituaries.view",
    "fh_portal.manage",
    "fh_price_list.create",
    "fh_price_list.edit",
    "fh_price_list.view",
    "fh_vault_orders.create",
    "fh_vault_orders.edit",
    "fh_vault_orders.view",
    "inventory.create",
    "inventory.delete",
    "inventory.edit",
    "inventory.view",
    "products.create",
    "products.delete",
    "products.edit",
    "products.view",
    "roles.create",
    "roles.edit",
    "roles.view",
    "routes.create",
    "routes.delete",
    "routes.dispatch",
    "routes.edit",
    "routes.view",
    "safety.create",
    "safety.delete",
    "safety.edit",
    "safety.trainer.approve",
    "safety.trainer.generate",
    "safety.trainer.view",
    "safety.view",
    "users.create",
    "users.edit",
    "users.view",
    "vehicles.create",
    "vehicles.delete",
    "vehicles.edit",
    "vehicles.view",
    "vendors.create",
    "vendors.delete",
    "vendors.edit",
    "vendors.view",
]

LEGACY_DESIGNER_DEFAULT_PERMISSIONS = [
    "legacy.view",
    "legacy.create",
    "legacy.review",
    # Legacy keys kept for backward compat
    "dashboard.view",
    "legacy_studio.view",
    "legacy_studio.create",
    "legacy_studio.edit",
    "legacy_studio.approve",
    "legacy_studio.send",
    "ar.view",
    "customers.view",
    "delivery.view",
    "announcements.view",
    "personalization.view",
]

# ── Role slug → default permissions mapping ──────────────────────────────────

#: The payroll role holds payroll and nothing else. `dashboard.view` is NOT here:
#: the area guard refuses /dashboard anyway (it carries no area tag), so granting
#: the permission would be a grant that reads as access and produces none.
#:
#: ⚠️ **`payroll.upload` ADDED 2026-11-13, AND IT REVERSES PART OF THE
#: 2026-11-03 RULING DELIBERATELY.** That ruling made loading hours admin-only
#: on an explicit premise: *"Loading hours is the act that brings pay data into
#: existence, and the payroll reviewer never needs to do it: in the finished
#: shape it is the background payroll job running under its own system actor."*
#: The premise was that Opas would pull the hours. It is no longer true — the
#: Monday pull is designed and NOT built, and until it exists Susan runs her own
#: week from uploads, which is what she was asked to do.
#:
#: ⚠️ **THE "BRINGS PAY DATA INTO EXISTENCE" GATE HAS NOT BEEN GIVEN AWAY — IT
#: MOVED TO THE RIGHT CONTROL.** That gate is now the payroll DATA SWITCH, which
#: stays admin-only: it is tenant-wide, off by default, and while it is off no
#: upload works for anyone including an admin. Uploading a week's hours against
#: a tenant whose switch is already on is Susan doing her job, not bringing the
#: data regime into being. She pulls the Check Register from Payentry today.
#:
#: ⚠️ **NOT GRANTED TO `accountant`.** r222 exists to preserve the access the
#: old slug gate gave that role, and that gate never reached the uploads — they
#: were admin-only. Granting upload here would WIDEN the accountant rather than
#: preserve it, which is the exact mistake r222's comment documents for the
#: `accounting` alias.
#: ⚠️ **`payroll.hours_answer` IS NOT HERE, AND NOT IN ANY OTHER ROLE DEFAULT.**
#: James, 2026-12-08: *"Tom keeps his normal role (not area-limited); he gets
#: this one added permission."* So it travels as a per-user grant on an existing
#: role, through `UserPermissionOverride` — not as a new role somebody has to be
#: moved onto, and not bundled into `payroll` (Susan does not need it; she asks
#: the questions).
#:
#: ⚠️ It would be harmless ON the `payroll` role and still wrong to put it
#: there: a default is a statement about who needs a thing, and a default list
#: that accumulates keys nobody uses is how the next reader learns the wrong
#: shape. `test_payroll_hours_answer_permission.py::
#: test_hours_answer_is_in_no_role_default` pins the absence, with
#: `payroll.view` as its positive control.
PAYROLL_DEFAULT_PERMISSIONS = [
    "payroll.view",
    "payroll.approve",
    "payroll.upload",
]


#: Funeral director — **its own list since 2026-12-08**, seeded by
#: `role_service._SYSTEM_ROLES`.
#:
#: ⚠️ **IT USED TO BE `MANAGER_DEFAULT_PERMISSIONS`, THE SAME LIST OBJECT.** So
#: anything added for a manufacturing licensee's manager was granted to every
#: funeral director at the same moment, and nothing said so. James, 2026-12-08:
#: *"give directors their own list, copied as it stands today. Then something
#: added for Sunnycrest's managers can't quietly reach funeral directors."*
#:
#: ⚠️ **A BYTE-FOR-BYTE COPY OF THE MANAGER LIST AS IT STANDS AFTER THIS CHANGE
#: — 205 KEYS, INCLUDING THE SAME REMOVAL OF `settings.permissions.manage`.**
#: Copied, not reviewed: the two roles are genuinely different jobs and this
#: list is almost certainly too wide for a funeral director, but narrowing it is
#: a decision about what a director does, not about decoupling the two. Nobody
#: has made that decision, and a list that pretended otherwise would be the same
#: unmeasured assertion the manager snapshot's docstring warns about.
#:
#: ⚠️ The two lists are now SEPARATE OBJECTS and `test_permission_coverage.py`
#: asserts it. Keeping them equal in CONTENT is not the point and is expected to
#: stop being true; keeping them separate in IDENTITY is.
DIRECTOR_DEFAULT_PERMISSIONS: list[str] = [
    # ── financials (19)
    "financials.ap.action",
    "financials.ap.view",
    "financials.ar.action",
    "financials.ar.view",
    "financials.invoices.create",
    "financials.invoices.edit",
    "financials.invoices.view",
    "financials.invoices.void",
    "financials.payments.create",
    "financials.payments.view",
    "financials.price_management.edit",
    "financials.price_management.view",
    "financials.statements.create",
    "financials.statements.view",
    "financials.view",
    "invoice.approve",
    "orders.view_from_invoice",
    "purchase_orders.view_from_ap",
    "reports.view",

    # ── operations (13)
    "driver.console.view",
    "operations.view",
    "operations_board.edit",
    "operations_board.view",
    "order_station.view",
    "orders.create",
    "orders.edit",
    "orders.edit_scheduling_fields",
    "orders.edit_status",
    "orders.mark_delivered",
    "orders.view",
    "orders.view_assigned",
    "scheduling_board.view",

    # ── production (25)
    "cure_schedules.create",
    "cure_schedules.delete",
    "cure_schedules.edit",
    "cure_schedules.view",
    "mix_designs.create",
    "mix_designs.delete",
    "mix_designs.edit",
    "mix_designs.view",
    "pour_events.create",
    "pour_events.edit",
    "pour_events.view",
    "production_hub.edit",
    "production_hub.view",
    "production_log.create",
    "production_log.delete",
    "production_log.edit",
    "production_log.view",
    "qc.create",
    "qc.delete",
    "qc.edit",
    "qc.view",
    "work_orders.create",
    "work_orders.delete",
    "work_orders.edit",
    "work_orders.view",

    # ── crm (6)
    "crm.call_log.view",
    "crm.companies.create",
    "crm.companies.edit",
    "crm.contacts.create",
    "crm.contacts.edit",
    "crm.view",

    # ── legacy (13)
    "legacy.create",
    "legacy.review",
    "legacy.view",
    "legacy_studio.approve",
    "legacy_studio.create",
    "legacy_studio.delete",
    "legacy_studio.edit",
    "legacy_studio.send",
    "legacy_studio.view",
    "personalization.approve",
    "personalization.complete",
    "personalization.create",
    "personalization.view",

    # ── disinterment (7)
    "disinterment_settings.manage",
    "disinterments.manage",
    "disinterments.schedule",
    "disinterments.sign",
    "disinterments.view",
    "union_rotations.manage",
    "union_rotations.view",

    # ── knowledge_training (5)
    "knowledge_base.edit",
    "knowledge_base.view",
    "training.admin",
    "training.edit",
    "training.view",

    # ── payroll (3)
    "payroll.approve",
    "payroll.upload",
    "payroll.view",

    # ── settings (5)
    "settings.billing.edit",
    "settings.billing.view",
    "settings.integrations.manage",
    "settings.users.manage",
    "settings.view",

    # ── other (109)
    "announcements.create",
    "announcements.delete",
    "announcements.edit",
    "announcements.view",
    "ap.approve_bill",
    "ap.create_bill",
    "ap.create_po",
    "ap.export",
    "ap.receive",
    "ap.record_payment",
    "ap.view",
    "ap.void",
    "ar.create_invoice",
    "ar.create_order",
    "ar.create_quote",
    "ar.record_payment",
    "ar.update_order",
    "ar.view",
    "ar.void",
    "audit.view",
    "carriers.create",
    "carriers.delete",
    "carriers.edit",
    "carriers.view",
    "company.edit",
    "company.view",
    "customers.create",
    "customers.delete",
    "customers.edit",
    "customers.view",
    "dashboard.view",
    "delivery.assign_driver",
    "delivery.create",
    "delivery.delete",
    "delivery.dispatch",
    "delivery.edit",
    "delivery.edit_hole_dug",
    "delivery.finalize_schedule",
    "delivery.track",
    "delivery.view",
    "departments.create",
    "departments.delete",
    "departments.edit",
    "departments.view",
    "drivers.create",
    "drivers.delete",
    "drivers.edit",
    "drivers.view",
    "employees.edit",
    "employees.view",
    "employees.view_notes",
    "equipment.create",
    "equipment.delete",
    "equipment.edit",
    "equipment.view",
    "fh_cases.aftercare",
    "fh_cases.create",
    "fh_cases.delete",
    "fh_cases.edit",
    "fh_cases.view",
    "fh_compliance.view",
    "fh_invoices.create",
    "fh_invoices.edit",
    "fh_invoices.view",
    "fh_invoices.void",
    "fh_obituaries.create",
    "fh_obituaries.edit",
    "fh_obituaries.view",
    "fh_portal.manage",
    "fh_price_list.create",
    "fh_price_list.edit",
    "fh_price_list.view",
    "fh_vault_orders.create",
    "fh_vault_orders.edit",
    "fh_vault_orders.view",
    "inventory.create",
    "inventory.delete",
    "inventory.edit",
    "inventory.view",
    "products.create",
    "products.delete",
    "products.edit",
    "products.view",
    "roles.create",
    "roles.edit",
    "roles.view",
    "routes.create",
    "routes.delete",
    "routes.dispatch",
    "routes.edit",
    "routes.view",
    "safety.create",
    "safety.delete",
    "safety.edit",
    "safety.trainer.approve",
    "safety.trainer.generate",
    "safety.trainer.view",
    "safety.view",
    "users.create",
    "users.edit",
    "users.view",
    "vehicles.create",
    "vehicles.delete",
    "vehicles.edit",
    "vehicles.view",
    "vendors.create",
    "vendors.delete",
    "vendors.edit",
    "vendors.view",
]

ROLE_DEFAULTS: dict[str, list[str]] = {
    "admin": ADMIN_DEFAULT_PERMISSIONS,
    "accountant": ACCOUNTANT_DEFAULT_PERMISSIONS,
    "office_staff": OFFICE_STAFF_DEFAULT_PERMISSIONS,
    "production": PRODUCTION_DEFAULT_PERMISSIONS,
    "dispatcher": DISPATCHER_DEFAULT_PERMISSIONS,
    "driver": DRIVER_DEFAULT_PERMISSIONS,
    "employee": EMPLOYEE_DEFAULT_PERMISSIONS,
    "manager": MANAGER_DEFAULT_PERMISSIONS,
    # ⚠️ ADDED 2026-12-08 WITH THE SPLIT. `director` was seeded by
    # `_SYSTEM_ROLES` and absent from this dict, so the catalog's
    # `default_for_roles` never listed it and `test_the_two_grant_authorities_
    # agree_on_registered_keys` had nothing to compare. Harmless while director
    # shared manager's object; a silent gap the moment it stopped.
    "director": DIRECTOR_DEFAULT_PERMISSIONS,
    "legacy_designer": LEGACY_DESIGNER_DEFAULT_PERMISSIONS,
}
