"""Areas — the vocabulary an area-limited role is limited to.

An **area** is a named slice of the tenant app. A role may declare
`limited_to_areas`; a user on such a role is refused every tenant endpoint that
is not tagged with one of those areas, plus the common set below.

⚠️ **DEFAULT DENY, AND THAT IS THE WHOLE POINT.** An endpoint with no `area:` tag
is refused to a limited user. This is deliberately the opposite of the
platform's historical posture: measured 2026-11-03, 1063 of 1920 tenant
endpoints had no per-user gate, and a per-endpoint fix would have been 886 edits
that could each be forgotten. Default-deny closes all of them for a limited role
in one place, and a NEW untagged endpoint is closed the day it is written rather
than the day someone remembers to gate it.

⚠️ **NULL `limited_to_areas` MEANS NOT LIMITED, AND THAT IS NOT THE SAME AS
EMPTY.** NULL is "no area restriction was ever established for this role" —
today's behaviour, byte for byte, for every existing role. `[]` is "limited to
nothing", which refuses everything except the common set. The distinction is
load-bearing and is why the column is nullable with no backfill (CLAUDE.md §5).

### How an endpoint declares its area

A FastAPI tag of the form `area:<key>`, applied at `include_router()` — the
router registration layer:

    v1_router.include_router(
        payroll_reports.router,
        prefix="/payroll-reports",
        tags=["Payroll Reports", "area:payroll"],
    )

Native tags were chosen over a parallel path→area table because the tag sits at
the registration site, cannot drift from the route it describes, and is readable
in the OpenAPI schema. The cost is one extra tag group in `/docs`, which is
cosmetic and considered paid.
"""
from __future__ import annotations

AREA_TAG_PREFIX = "area:"

#: Every area key that exists. A role may only be limited to keys in here, and
#: an `area:` tag naming something absent from this set is a typo that would
#: silently make a router unreachable — so both directions are test-enforced.
#: ⚠️ **PHASE A, 2026-11-06. TAGGING ONLY — NOTHING IS ENFORCED BY THIS.**
#: Every area below is inert until a role's `limited_to_areas` names it, and
#: only `payroll` does today. Phase B turns the rest on role by role.
#:
#: Derived from the ROUTER LIST (158 routers, 1,932 method+path pairs), not
#: from the menu — the menu was the thing that disagreed with the server.
AREA_DESCRIPTIONS: dict[str, str] = {
    "payroll":        "Weekly hours, union dues, remittance, vacation pay.",
    "accounting":     "The books: GL, AR, AP, statements, reconciliation, tax, the accounting agents.",
    "pricing":        "What things cost: price lists, markups, discounts, charge library, inter-licensee rates.",
    "orders":         "Taking and tracking an order through to invoicing.",
    "catalog":        "What is for sale: products, lines, BOM, the product catalogue.",
    "inventory":      "Stock on hand, transfers between licensees.",
    "production":     "Making it: production log, QC, moulds, equipment, work orders.",
    "scheduling":     "Getting it there: delivery, dispatch, drivers, the calendar, union rotations.",
    "customers":      "Who we sell to: CRM, funeral homes, cemeteries, suppliers, carriers.",
    "cases":          "Funeral-home case work: cases, disinterments, SS certificates.",
    "personalization":"Designing the product: personalization studio, Legacies, programs.",
    "resale":         "The urn resale line, end to end.",
    "safety":         "OSHA compliance, training, incidents, toolbox talks.",
    "documents":      "Document templates, rendering, e-signature, email and intake.",
    "settings":       "Administering the tenant: users, roles, locations, modules, imports.",
    "people":         "HR: employee profiles and performance notes. Split out of `settings` "
                      "by James's ruling of 2026-11-06 — performance notes should not sit "
                      "beside locations and modules.",
}

KNOWN_AREAS: frozenset[str] = frozenset({
    *AREA_DESCRIPTIONS,
    "payroll",
    #: Two-step enrolment (Payroll 2). ⚠️ NOT AN AREA A ROLE IS EVER LIMITED TO
    #: BY AN ADMIN — it is the area a user is TEMPORARILY confined to by the
    #: guard when they require two-step and their token has not passed it. The
    #: distinction matters: `limited_to_areas` is a standing property of a role,
    #: this is a property of a token, and both are enforced by the one guard
    #: rather than by two.
    "mfa_enroll",
})


#: ─────────────────────────────────────────────────────────────── view / change
#:
#: ⚠️ **A GRANT HAS A LEVEL, BECAUSE ALL-OR-NOTHING FORCED OVER-GRANTING.**
#: James's ruling of 2026-11-06: "Production needs to *see* orders without
#: editing them, and drivers need to *see* the schedule." Without levels the
#: only way to let production read an order is to let it rewrite one.
#:
#:     view     admits GET
#:     change   admits everything
#:
#: ⚠️ **A BARE AREA NAME MEANS `change`, WHICH IS WHAT MAKES THIS BACKWARD
#: COMPATIBLE.** `limited_to_areas = ["payroll"]` is live on production today
#: and must keep behaving identically, so a string with no level parses as a
#: full grant. `"orders:view"` is the narrowed form. Nothing about the payroll
#: role changes.
VIEW, CHANGE = "view", "change"
_READ_METHODS = frozenset({"GET"})


def parse_area_grant(grant: str) -> tuple[str, str]:
    """`"orders:view"` -> `("orders", "view")`; `"payroll"` -> `("payroll", "change")`."""
    if ":" in grant:
        area, _, level = grant.partition(":")
        return area.strip(), (level.strip() or CHANGE)
    return grant.strip(), CHANGE


#: ⚠️ **A FRAGMENT THAT SPANS AREAS AND CANNOT BE ATTRIBUTED TO ONE.**
#:
#: `tasks_due_today` is the live example: every area creates tasks, so its
#: instances are whatever the user happens to own. A composed surface WITHHOLDS
#: a cross-area fragment from a limited role rather than showing it, because
#: the alternative is leaking another area's subject lines through a fragment
#: whose own declaration admits it cannot tell which area it is in.
#:
#: It is a declaration, not a default — `""` still fails registration. The
#: author has to say "this spans areas" out loud, and the cost of saying it is
#: that limited roles stop seeing the fragment.
CROSS_AREA = "cross_area"


def allowed_area_grants(limited_to_areas) -> dict[str, str] | None:
    """A role's areas as `{area: level}` — or `None`, meaning UNLIMITED.

    ⚠️ **THREE OUTCOMES, AND THE CALLER MUST NOT COLLAPSE THEM TO TWO.**

        None   no restriction was ever set. Reaches everything.
        {}     limited to nothing. Reaches NOTHING — a real, deliberate state.
        {...}  limited to these.

    ⚠️ **NEVER `if role.limited_to_areas:`.** `None` and `[]` are both falsey
    and mean OPPOSITE things — "everything" and "nothing". The model comment on
    `Role.limited_to_areas` has warned about this since r221; this function
    exists so the distinction is made once, in code that says so, rather than
    at each call site by an author who may not have read that comment.
    """
    if limited_to_areas is None:
        return None
    return dict(parse_area_grant(g) for g in limited_to_areas)


def area_admits_read(area: str, grants: dict[str, str] | None) -> bool:
    """May a caller holding `grants` READ something belonging to `area`?

    `grants is None` is the unlimited role and admits everything, including
    `CROSS_AREA`. Every other caller is refused `CROSS_AREA` — see the constant.

    Read, not write: a composed surface shows things. `view` is enough, so the
    LEVEL is not consulted here; a surface that offers an action must check the
    level itself with `grant_admits`.
    """
    if grants is None:
        return True
    if area == CROSS_AREA:
        return False
    return area in grants


def grant_admits(level: str, method: str, path: str) -> bool:
    """Does a grant at `level` admit this method on this route?

    ⚠️ **THE METHOD IS THE PROXY FOR MEANING, AND IT IS WRONG SOMETIMES — SO THE
    EXCEPTIONS ARE NAMED RATHER THAN INFERRED.** A POST that only searches is a
    read; `READ_ONLY_WRITE_VERBS` lists those by hand. I tried deriving the
    list and the heuristic was worthless: 559 non-GET handlers show no write in
    their own body because most delegate to a service that writes, and
    read-sounding names lie in both directions — `/alerts/{id}/resolve`,
    `/suggestions/{id}/accept` and `/health/recalculate` all change things.
    So the default is unmoved: **a non-GET is a change unless it is on the
    list**, and the list is reviewed per route.
    """
    if level == CHANGE:
        return True
    m = (method or "").upper()
    if m in _READ_METHODS:
        return True
    return (m, strip_mount_prefix(path)) in READ_ONLY_WRITE_VERBS


#: Write verbs that only read. ⚠️ EACH ONE CONFIRMED INDIVIDUALLY, not generated.
#: A route missing from here is treated as a change, which is the safe default.
READ_ONLY_WRITE_VERBS: frozenset[tuple[str, str]] = frozenset({
    ("POST", "/command-bar/query"),            # search
    ("POST", "/command-bar/quote-preview"),    # priced preview, persists nothing
    ("POST", "/command-bar/price-list-reference"),
    ("POST", "/saved-views/preview"),          # runs a view's query unsaved
    ("POST", "/nl-creation/extract"),          # extraction only; /create persists
    ("POST", "/core/command"),                 # legacy intent classification
    ("POST", "/core/command-bar/extract"),
    ("POST", "/core/command-bar/ai"),
    ("POST", "/ai/parse-filters"),
    ("POST", "/ai/parse-ap"),
    ("POST", "/ai/parse-inventory"),
    ("POST", "/discount/calculate"),           # computes, does not apply
    ("POST", "/delivery/check-conflict"),
    ("POST", "/order-station/parse-order"),
    ("POST", "/journal-entries/entries/parse"),
    ("POST", "/migration/parse"),
    ("POST", "/data-import/match-customers"),
    ("POST", "/data-import/match-products"),
    ("POST", "/legacy/generate-preview"),
    ("POST", "/catalog-pane/resolve"),
    ("POST", "/onboarding-flow/territory/resolve"),
    ("POST", "/cases/extract-first-call"),
})


#: ─────────────────────────────────────────────── the planned role lists
#:
#: ⚠️ **RECORDED, NOT ENFORCED.** Nothing reads this to make a decision. Phase B
#: copies a role's list into `roles.limited_to_areas`, one role at a time, with
#: a before/after reach comparison each time. Until then every role keeps
#: `limited_to_areas = NULL` and reaches what it reaches today.
#:
#: ⚠️ **NOT WRITTEN TO THE DATABASE, AND THAT IS A DEVIATION FROM THE RULING,
#: FLAGGED RATHER THAN TAKEN QUIETLY.** James asked for the lists "stored on the
#: roles, but NOT enforced yet". `roles.limited_to_areas` is the enforced
#: column — writing them there IS Phase B. A separate `planned_limited_to_areas`
#: column would satisfy both halves and needs a migration, and **the dev
#: database is currently stamped at `r228_capture_prefix_offers`, a revision
#: that no longer exists in the repo**, so `alembic upgrade head` fails locally
#: and a new migration cannot be tested. Keeping the lists here is inert,
#: reviewable in the diff, and per-slug — which is what Phase B wants anyway,
#: since every tenant has its own copy of each role and they all take the same
#: list. Raised for James's call.
#:
#: Each grant is marked where the reasoning was a judgement rather than the job.
PLANNED_ROLE_AREAS: dict[str, tuple[str, ...]] = {
    # driver: sees the run and the safety material. Nothing else.
    "driver":        ("scheduling:view", "safety:view"),
    # office: start narrow per James — widen per person when someone real is
    # invited, because widening later costs nothing and narrowing does not.
    "office":        ("orders:change", "customers:change", "documents:change",
                      "scheduling:view"),
    "office_staff":  ("orders:change", "customers:change", "documents:change",
                      "scheduling:view"),
    # production: `orders:view` is the case that forced levels to exist.
    "production":    ("production:change", "inventory:change", "orders:view",
                      "safety:view", "scheduling:view"),
    "dispatcher":    ("scheduling:change", "orders:view", "customers:view"),
    "director":      ("cases:change", "customers:change", "documents:change",
                      "personalization:change", "scheduling:view"),
    "accountant":    ("accounting:change", "pricing:view", "orders:view",
                      "customers:view"),
    # live today, unchanged by Phase A
    "payroll":       ("payroll:change",),
    # ⚠️ `admin` is DELIBERATELY ABSENT. An unlimited admin is a decision, and
    # its absence here is that decision rather than an oversight: `admin` keeps
    # `limited_to_areas = NULL` and the guard early-returns for it.
}


#: Routers that span several areas and are NOT tagged with one.
#:
#: ⚠️ **THESE BECOME "COMPOSED" SURFACES: each must filter what it returns to
#: the caller's allowed areas.** James's ruling of 2026-11-06. Until a surface
#: does that, a limited role stays refused there — which is today's behaviour,
#: so nothing regresses by waiting. One tag would either over-grant (the note
#: shows everything) or break the surface (the note shows nothing).
#:
#: In the order they matter, which is the order they should be built:
COMPOSED_SURFACES: tuple[tuple[str, str], ...] = (
    ("drafts",      "Message drafts — composed by any area, sent by a "
                    "person. A draft's area is the area of its SUBJECT, not "
                    "of the router: `about_kind` -> area in "
                    "`services/drafts/subject_areas.py`. The same position "
                    "`tasks` takes. BUILT — see COMPOSED_ROUTES."),
    ("note",        "The daily note. First thing after sign-in — the payroll "
                    "user's error page IS this surface refusing."),
    # ⚠️ **[SUPERSEDED 2026-11-17 — NOT NEEDED, AND THE ROUTE IS ALREADY
    # DENIED.]** The original wording is kept below because its reasoning is
    # sound and was overtaken by a product ruling rather than shown wrong.
    #
    # TWO CORRECTIONS. First, `POST /command-bar/query` is NOT and never was in
    # `COMMON_ROUTES` — a Phase 0 report claimed it was, having read the
    # `command-bar` entries in `READ_ONLY_WRITE_VERBS` (which POSTs are reads)
    # and attributed them to this file's other tuple by line position. The
    # guard denies it as untagged today: a payroll-limited caller gets 403
    # `area_restricted`, pinned by four tests in `test_area_limited_roles.py`.
    #
    # Second, James's ruling 2 of 2026-11-17: Susan gets Opas's own command
    # line and NEVER the platform command bar, so no area-limited role has a
    # reachable caller for this route. Per-RESULT filtering inside
    # `services/command_bar/` is therefore not built — and `services/command_bar/`
    # does contain no area predicate at all, which was the true half of that
    # report.
    #
    # ⚠️ **IT BECOMES NECESSARY THE DAY A LIMITED ROLE IS GIVEN THE PLATFORM
    # BAR.** One response mixes eight entity types, so the filter would belong
    # on each ROW and cannot be a router tag — which is what the sentence below
    # already says, and why it is kept rather than deleted.
    ("command-bar", "Opas. The stated primary entrance; Sue's Opas should know "
                    "payroll and nothing else. Must resolve per RESULT."),
    # ⚠️ **THE ONLY ENTRY ON THIS PLAN WHOSE FILTERING IS ACTUALLY BUILT, AND
    # IT IS LISTED HERE BECAUSE THE ROUTER-LEVEL RATCHET REQUIRES IT.** The
    # two tuples answer different questions and both have to be satisfied:
    # this one declares that the ROUTER spans areas and is therefore allowed
    # to carry no `area:` tag, which is what
    # `test_every_tenant_route_carries_exactly_one_area_or_is_declared_composed`
    # checks; `COMPOSED_ROUTES` below declares the exact method+path where the
    # filtering exists, and is what the guard reads. Declaring only the second
    # left the route untagged and undeclared at the router level, and that
    # ratchet caught it — correctly.
    ("opas",        "Opas's own capability list. Composed per area in "
                    "`services/opas/capabilities.py`: each entry declares its "
                    "area and the level it needs, so Susan's Opas offers "
                    "payroll and nothing else. BUILT — see COMPOSED_ROUTES."),
    ("core",        "The legacy command/search endpoints Opas still calls."),
    ("briefings",   "Composed from orders, invoices, safety and cases."),
    ("widget-data", "28 pairs, one per widget, each reading a different area. "
                    "Needs per-route tags, not a router tag."),
    ("widgets",     "As widget-data."),
    ("widget-definitions", "As widget-data."),
    ("tasks",       "Task substrate — every area creates tasks."),
    ("vault",       "The cross-cutting hub by definition: documents, CRM, "
                    "intelligence, notifications and accounting under one roof."),
    ("operations-board", "A board composed from production, delivery and orders."),
    ("reports",     "Spans accounting, production and safety."),
    ("report-intelligence", "As reports."),
    ("saved-views", "A saved view's area is its query's area."),
    ("focus",       "The Focus kind decides the area, not the router."),
    ("peek",        "Previews six entity types across areas."),
    ("nl-creation", "Creates entities in several areas from one sentence."),
    ("triage",      "Queues are per-domain; the ROUTER is cross-area."),
    ("intelligence","Cross-system synthesis by definition."),
    ("behavioral",  "Analytics over everyone's activity."),
    ("completeness","Data-quality checks across areas."),
    ("knowledge-base", "Reference content spanning areas."),
    ("announcements", "Tenant-wide messages; not obviously any one area."),
    ("ai",          "Generic AI helpers used by several areas."),
    ("workflows",   "Workflow definitions span areas; the steps decide."),
    ("workflow-authoring", "As workflows."),
    # ⚠️ **THESE FIVE ARE THE COMMON SET'S OWN ROUTERS.** `is_common` matches
    # EXACT routes, so `/auth/me` is common while the `auth` SEGMENT is not —
    # which means the segment needs declaring here or the tagging rule demands
    # an area for a shell router that must not have one. My first version of
    # that rule failed on exactly these five.
    ("auth",        "Identity and session; the common set's own router."),
    ("themes",      "Design tokens; common set."),
    ("edge-panel",  "Shell panel; common set."),
    ("health",      "Liveness; no tenant data."),
    ("operator-profile", "Her own profile."),
    ("two-step",    "Already `area:mfa_enroll` — a token property, not an "
                    "administrable area."),
    ("spaces",      "Her own workspace config; common set."),
    ("notifications", "Her own notifications; common set."),
    ("feature-flags", "`/feature-flags/me` is common; the matrix is admin."),
    ("locations",   "`GET /locations` is common (boot chain); the rest is settings."),
    # ⚠️ `driver` AND `admin` ARE DECLARED, NOT `driver-announcements` — the
    # module name is not a path segment, and my own stale-entry test caught
    # that on its first run. `driver_announcements` mounts with prefix="" and
    # serves BOTH /driver/announcements and /admin/announcements.
    ("admin",       "The other half of the driver_announcements split "
                    "(/admin/announcements), plus assorted admin sub-trees. "
                    "Needs per-route tagging, not a segment tag."),
    ("driver",      "⚠️ ONE ROUTER, TWO AREAS, found by deriving "
                    "segments from where routes LAND rather than from the "
                    "prefix string: it mounts with prefix=\"\" and serves "
                    "/driver/announcements AND /admin/announcements. Split it "
                    "or tag per route; do not pick one."),
)


#: ─────────────────────────────────────────────────────────────────────────────
#: THE COMMON SET — reachable by every signed-in user regardless of area.
#:
#: ⚠️ **EXACT (METHOD, PATH) PAIRS, NOT PREFIXES, AND THAT CHANGE HAS A CAUSE.**
#: James's ruling of 2026-11-06, after a probe found `GET /locations/users`
#: reachable by a payroll-limited user on production. It returned another user's
#: location-access row — `access_level='admin'` — and it was admitted by the
#: `/locations` entry, whose own stated reason reads "the tenant's facility list
#: — organisational configuration, not business records". That reason describes
#: `GET /locations`. It says nothing about the per-user access table.
#:
#: ⚠️ **THE DEFECT WAS PREFIX BREADTH, NOT SLOPPY MATCHING.** `is_common` already
#: respected segment boundaries, and a test pinned that. The hole was that a
#: prefix admits every SIBLING route somebody adds under it later — including
#: routes that did not exist when the reason was written, and including writes.
#: Measured before the change: **7 prefixes admitted 39 method+path pairs**, of
#: which 17 were writes nobody had reviewed against any stated reason. The
#: listing below is 21 pairs, each one named by the reason beside it.
#:
#: Adding a route here is now a per-route decision that shows up in a diff. A
#: new sibling endpoint is denied by default, which is the direction the
#: asymmetry should point: forgetting to add something costs a 403 and a bug
#: report, where forgetting to remove something costs a disclosure nobody sees.
#:
#: Entries were DERIVED, not guessed: `TenantProviders.tsx` declares the boot
#: provider chain and each provider's fetch was traced to its path.
#:
#: Three tests hold this: `test_common_routes_are_real_routes` (no stale entry
#: granting nothing), `test_common_set_admits_only_what_it_lists` (no sibling
#: creeps back), and `test_locations_users_is_not_reachable` (the specific
#: disclosure, pinned by name).
#:
#: Matched EXACTLY against the route's method and PATH TEMPLATE, after the
#: /api/v1 (or /api) mount prefix is stripped.
COMMON_ROUTES: tuple[tuple[str, str, str], ...] = (
    # ── identity and session ──────────────────────────────────────────────
    (
        "GET", "/auth/me",
        "Supplies the user, permissions, modules and — since 2026-11-06 — the "
        "allowed AREAS the shell is built from. Without it nothing renders at "
        "all. This is also the single source of truth the frontend nav reads, "
        "so that the menu is filtered by the same rule the server enforces "
        "rather than by a second list that drifts.",
    ),
    (
        "POST", "/auth/refresh",
        "Called by the api-client interceptor. Without it she is signed out "
        "the moment her access token expires.",
    ),
    (
        "POST", "/auth/change-password",
        "She must be able to rotate her own password.",
    ),
    (
        "POST", "/auth/login",
        "⚠️ KEPT DELIBERATELY, AND THE PREVIOUS REASON DID NOT NAME IT. An "
        "AUTHENTICATION endpoint must never be refused by an AUTHORIZATION "
        "guard. The guard returns early when there is no authenticated tenant "
        "user, so in the ordinary flow login never reaches it — but a browser "
        "holding a stale-yet-decodable token that posts to login would get a "
        "403 on the one request that could fix its state, and a lockout whose "
        "cause is invisible from the sign-in page. Carries no tenant data.",
    ),
    # ⚠️ `POST /auth/register` IS DELIBERATELY ABSENT. It was admitted by the
    # old `/auth` prefix and named by nothing. It creates a user and is gated
    # by `get_current_company` alone — which is its own question, raised
    # separately and NOT fixed here, because a guard entry is the wrong place
    # to fix an endpoint's own authorization.

    # ── shell boot chain ──────────────────────────────────────────────────
    (
        "GET", "/feature-flags/me",
        "`FeatureFlagProvider` is the second provider in the boot chain and "
        "fetches this on mount. Scoped to the caller. Deliberately NOT the "
        "whole `/feature-flags` router — the matrix and audit-log endpoints "
        "are admin surfaces and stay denied.",
    ),
    (
        "GET", "/themes/resolve",
        "`PresetThemeProvider` resolves the tenant's design tokens. Read-only "
        "presentation values; an unstyled app is not a usable one.",
    ),
    (
        "GET", "/edge-panel/preferences",
        "`EdgePanelProvider` mounts at the app root, outside the route tree, "
        "so a refusal here throws above every page rather than degrading one. "
        "Per-user.",
    ),
    (
        "PATCH", "/edge-panel/preferences",
        "Her own panel preferences. Per-user, and named by the original "
        "reason's phrase `preferences is per-user`.",
    ),
    (
        "GET", "/edge-panel/resolve",
        "Shell configuration for the edge panel. Read-only.",
    ),
    (
        "GET", "/edge-panel/tenant-config",
        "Shell configuration for the edge panel. Read-only.",
    ),
    (
        "GET", "/locations",
        "`LocationProvider` is in the boot chain above the route tree. Returns "
        "the tenant's facility list — organisational configuration, not "
        "business records.\n"
        "⚠️ THIS IS THE ONLY `/locations` ROUTE ADMITTED. The nine siblings the "
        "old prefix also granted are denied: `GET /locations/users` "
        "(company-wide user access-level rows — the disclosure that prompted "
        "this change), `GET /locations/overview`, `GET /locations/{id}`, "
        "`GET /locations/{id}/summary`, and the five writes. The four writes "
        "remain gated by `require_admin` at the endpoint, unchanged; they now "
        "also no longer reach it, which is defence in depth rather than a "
        "replacement for it.",
    ),
    # ── the notification bell, mounted for every user by app-layout.tsx ───
    (
        "GET", "/notifications",
        "The notification bell in the header. Her own notifications.\n"
        "⚠️ This entry read `/vault/notifications` in the first draft, taken "
        "from that string in `notification-dropdown.tsx` — which is a "
        "client-side `navigate()` target, NOT an API path. It matched no route, "
        "so it granted nothing while reading as protection.",
    ),
    (
        "GET", "/notifications/unread-count",
        "The unread badge on the bell. Her own count.",
    ),
    (
        "PATCH", "/notifications/{notification_id}/read",
        "Marking her own notification read.",
    ),
    (
        "PATCH", "/notifications/read-all",
        "Marking all of her own notifications read.",
    ),
    # ── spaces: the sidebar's DotNav and the affinity signal ──────────────
    #
    # ⚠️ READ AND ACTIVATE ONLY. Every `spaces` row is per-user and scoped by
    # `user_id`, so the old prefix disclosed nothing — but it admitted nine
    # writes (create, rename, delete, reorder, reapply-defaults, and four pin
    # mutations) that the stated reason never named. An area-limited user's
    # pin and space-editing controls are hidden by the same area rule as the
    # nav itself, so those endpoints are not something her shell calls.
    (
        "GET", "/spaces",
        "`SpaceProvider` plus the DotNav at the bottom of the sidebar. "
        "Per-user rows, scoped by `user_id`.",
    ),
    (
        "GET", "/spaces/{space_id}",
        "One of her own spaces, read by the DotNav.",
    ),
    (
        "POST", "/spaces/{space_id}/activate",
        "Switching between her own spaces — the DotNav's only write.",
    ),
    (
        "GET", "/spaces/affinity/count",
        "The 'N tracked signals' counter. Her own count.",
    ),
    (
        "POST", "/spaces/affinity/visit",
        "The affinity write, named explicitly by the original reason. "
        "Per-user, fire-and-forget.",
    ),
    (
        "DELETE", "/spaces/affinity",
        "'Clear my learning history' — a privacy action over her own rows.",
    ),
)

#: ⚠️ Kept as an alias so a stale import fails LOUDLY at the name rather than
#: silently iterating two-tuples as three-tuples. Remove once nothing imports
#: it.
COMMON_PREFIXES = None  # noqa: N816 — intentionally un-iterable; see above


EXCLUDED_FROM_COMMON: tuple[str, ...] = ("/focus", "/companies/settings")


def area_for_tags(tags) -> str | None:
    """The area a route declares, or None if it declares none."""
    for tag in tags or ():
        if isinstance(tag, str) and tag.startswith(AREA_TAG_PREFIX):
            return tag[len(AREA_TAG_PREFIX):]
    return None


def strip_mount_prefix(path: str) -> str:
    """Normalise `/api/v1/foo` and `/api/foo` to `/foo`.

    The v1 router is mounted twice — at `/api/v1` and at the deprecated `/api`
    alias — so the guard must see the same path either way or the alias becomes
    a way around it.
    """
    for mount in ("/api/v1", "/api"):
        if path.startswith(mount + "/"):
            return path[len(mount):]
        if path == mount:
            return "/"
    return path


#: ─────────────────────────────────────────────── composed surfaces, built
#:
#: ⚠️ **ROUTES THAT FILTER THEIR OWN OUTPUT TO THE CALLER'S AREAS.**
#:
#: `COMPOSED_SURFACES` above is the PLAN — the routers that must eventually do
#: this. This is the much shorter list of routes where it is actually BUILT, and
#: the guard reads this one. The two are deliberately separate: being on the
#: plan must not let anything through, or every surface would open the day
#: somebody listed it.
#:
#: ⚠️ **AN ENTRY HERE IS A PROMISE, AND A WRONG ONE IS A LEAK.** The guard stops
#: refusing the route; the handler becomes the only thing standing between a
#: limited role and another area's data. Add an entry only together with the
#: filtering it claims, and with a test that a limited caller gets ONLY their
#: own areas back — not merely that the route returns 200. A 200 full of
#: somebody else's work is the failure this is most likely to produce.
COMPOSED_ROUTES: tuple[tuple[str, str, str], ...] = (
    (
        "GET", "/drafts",
        "Message drafts. A draft's area is the area of its SUBJECT, not of "
        "this router: a payroll report draft is payroll, an invoice reminder "
        "is accounting. `services/drafts/subject_areas.py` maps `about_kind` "
        "-> area and the route drops every draft the caller's grants do not "
        "admit, so a payroll-limited user sees her week's drafts and no "
        "invoice ones. ⚠️ An UNMAPPED kind is refused — including for the "
        "unlimited role — because the permissive default is how a new kind "
        "would become visible to everybody by nobody mapping it. Held by "
        "`test_drafts_routes.py::test_a_payroll_only_user_sees_ONLY_payroll_"
        "drafts`, which asserts the ids returned rather than the status code.",
    ),
    (
        "GET", "/drafts/{draft_id}",
        "As `GET /drafts`. A draft outside the caller's areas is 404, not "
        "403 — a 403 would confirm it exists to somebody who may not know "
        "that, which is the position the tenant check above it already takes.",
    ),
    (
        "PATCH", "/drafts/{draft_id}",
        "As `GET /drafts/{draft_id}`: the same per-subject filter decides "
        "whether this draft is reachable at all, before anything is changed.",
    ),
    (
        "POST", "/drafts/{draft_id}/send",
        "As above, and the only path in the platform that sends a held "
        "message. Refuses a draft already sent or discarded with 409, so a "
        "second press is never a second email.",
    ),
    (
        "POST", "/drafts/{draft_id}/discard",
        "As `PATCH /drafts/{draft_id}`.",
    ),
    (
        "GET", "/note/today",
        "Payroll 5a. The note composes fragments, and each fragment declares "
        "its AREA; `emit_for_user` drops the ones the caller's areas do not "
        "admit, before running their conditions. A payroll-limited user gets "
        "her payroll fragments and an otherwise empty note — which is the "
        "surface working, not failing. Before this she got a 403 on the first "
        "screen after sign-in.",
    ),
    (
        "GET", "/opas/capabilities",
        "PR C. Opas's own list of what she can do. Each entry declares its "
        "AREA and the LEVEL it needs; `capabilities_for` drops the ones the "
        "caller's grants do not admit, using the note's own "
        "`area_admits_read`, and then drops the ones her permissions do not "
        "admit. A payroll-limited user gets her three payroll entries and "
        "nothing else — held by "
        "`test_opas_capabilities.py::test_payroll_limited_gets_ONLY_payroll`, "
        "which asserts the ids returned rather than the status code.",
    ),
    (
        "GET", "/opas/resolve",
        "Typed text that the static catalogue cannot hold — "
        "\"week 44\", \"Nov 3\", \"last week\". Composed exactly as the list "
        "above is: `resolve_text` calls `capabilities_for` FIRST and resolves "
        "a week only if the week entry survived that caller's gates, so area, "
        "level and permission apply to a past week exactly as they do to the "
        "current one. It cannot reach anything the list would not have "
        "offered, which is the property "
        "`test_opas_capabilities.py::test_a_caller_who_cannot_review_the_week"
        "_cannot_resolve_one` holds. Added 2026-12-18, after the payroll-only "
        "user was found to have no way back to any past week at all.",
    ),
)


#: ⚠️ **THE ANSWERER'S ROUTES, WHICH A GRANT ADMITS RATHER THAN AN AREA.**
#:
#: James, 2026-12-09: *"The answerer routes … are grant-scoped. They pass the
#: area guard for any holder of payroll.hours_answer with an open grant,
#: because the grant is narrower than any area."*
#:
#: The problem these solve: `payroll.hours_answer` is granted to somebody who
#: does a different job — Tom is in the yard. His role today is unlimited, so
#: the guard never looks at him. A future yard lead's role might be limited to
#: `production`, and the guard would then refuse him the payroll-tagged routes
#: and the permission would read as access while producing none — the exact
#: shape `PAYROLL_DEFAULT_PERMISSIONS` already records for `dashboard.view`.
#:
#: ⚠️ **THIS WIDENS NOTHING, AND THE ARGUMENT IS NOT "THEY ARE READ-ONLY".** It
#: is that every route here refuses without an OPEN GRANT, and a grant is one
#: person's hours for one week, opened by somebody being asked and revoked when
#: they answer. That is strictly narrower than the `payroll` area, which is a
#: whole tenant's payroll. The guard steps aside and the ROUTE does the
#: narrowing, which is the same bargain `COMPOSED_ROUTES` strikes.
#:
#: ⚠️ **EXACT (METHOD, TEMPLATE) PAIRS, NOT A PREFIX.** A prefix on
#: `/payroll-reports/hours-answer` would admit every sibling anybody adds under
#: it later. The guard's own history says what that costs: the common set was
#: a prefix until 2026-11-06, admitted 17 unreviewed writes, and that is how
#: `GET /locations/users` disclosed another user's access level.
GRANT_SCOPED_ROUTES: tuple[tuple[str, str, str], ...] = (
    (
        "GET", "/payroll-reports/hours-answer/scope",
        "Whose hours this answerer may read right now. Returns only rows from "
        "their own open grants, so a holder with none gets an empty list.",
    ),
    (
        "GET", "/payroll-reports/hours-answer/questions",
        "The questions waiting on them. Filtered to `asked_of_user_id = "
        "caller` in the query, not after it.",
    ),
    (
        "GET", "/payroll-reports/hours-answer/weeks/{week_id}/timecard/{emp_id}",
        "One person's week — days, hours, punch counts. Refuses without an "
        "open grant for exactly that person and week, and the payload is "
        "re-checked for pay-bearing keys before it is sent.",
    ),
    (
        "POST", "/payroll-reports/hours-answer/questions/{question_id}/answer",
        "Answering closes the question and revokes the grant. Refuses a "
        "question that is not open WITH THE CALLER.",
    ),
    (
        "POST", "/payroll-reports/hours-answer/questions/{question_id}/pass",
        "Handing the question on. Same refusal, and the grant moves with it.",
    ),
    (
        "GET", "/payroll-reports/hours-answer/can-pass-to",
        "Names of other people who hold the permission, so a question can be "
        "handed on. Carries no payroll data and no employee at all — the "
        "narrowest thing on this list, and here because without it the Pass "
        "button has nothing to offer an area-limited answerer.",
    ),
)

#: The permission that makes the hatch above available at all. A caller without
#: it falls through to the ordinary area rules.
GRANT_SCOPED_PERMISSION = "payroll.hours_answer"


#: ⚠️ **THE SAME BARGAIN, ONE LAYER UP: FRAGMENTS A GRANT ADMITS RATHER THAN AN
#: AREA.**
#:
#: James, 2026-12-09: *"A reminder about your own open question belongs to you,
#: whatever area your role is limited to. It's the same reasoning as the
#: question routes."*
#:
#: `GRANT_SCOPED_ROUTES` opened the answerer's PAGE to an area-limited holder
#: and stopped there, and PR C shipped saying so in terms — the note filters by
#: area, `CROSS_AREA` is MORE restrictive rather than less, so a yard lead
#: limited to `production` would get his questions at `/payroll/questions` and
#: no reminder that they were waiting. The permission would read as access
#: while the surface that tells him to use it stayed silent.
#:
#: ⚠️ **AND `CROSS_AREA` IS NOT THE FIX, WHICH IS WHY THIS LIST EXISTS.** The
#: obvious move is to retag the fragment cross-area. That makes it worse:
#: `area_admits_read` refuses `CROSS_AREA` to every limited role by design,
#: because a fragment that cannot say which area it is in cannot be shown to
#: someone who may only see one. Retagging would have hidden the reminder from
#: the limited answerer AND from the payroll-limited one.
#:
#: ⚠️ **EXACT FRAGMENT IDS, FOR THE REASON THE ROUTES ARE EXACT PAIRS.** Not a
#: prefix, not a flag on the declaration that any author can set. A fragment
#: reaches a note; "payroll_*" or `grant_scoped=True` would let the next
#: payroll fragment acquire the exemption by being named well or by being
#: copy-pasted from this one.
#:
#: ⚠️ **AN ENTRY HERE IS A PROMISE THAT THE CONDITION FILTERS TO THE CALLER.**
#: The area check is what otherwise stops a payroll query from running for a
#: production-limited user at all, so the fragment's own condition becomes the
#: only narrowing left. Every entry's condition must scope by the CALLER's open
#: questions in the query — and `_validate` refuses an entry whose audience is
#: not `GRANT_SCOPED_PERMISSION`, so the exemption cannot be handed to a
#: `payroll.view` fragment by editing one line here.
GRANT_SCOPED_FRAGMENTS: tuple[tuple[str, str], ...] = (
    (
        "payroll_question_for_you",
        "The answerer's Tuesday reminder. `needs_reminder` filters to "
        "`asked_of_user_id = caller` and to questions still open, in the "
        "query — so the instance it yields is one of his own questions or "
        "there is no instance. Nothing else from payroll reaches him: the "
        "other payroll fragments are `payroll.view`, which this audience "
        "must never hold.",
    ),
)


def is_grant_scoped_fragment(fragment_id: str) -> bool:
    """Is this fragment one a holder's own open question admits, regardless of area?

    Exact id matching, like `is_grant_scoped` on routes, and for the reason
    recorded there.

    ⚠️ This answers only the AREA question. The caller still checks the
    fragment's audience, so a user without `GRANT_SCOPED_PERMISSION` gets
    nothing from this — and gets it without the condition running, which is the
    property the area check was ordered first to preserve.
    """
    return any(fragment_id == fid for fid, _reason in GRANT_SCOPED_FRAGMENTS)


#: ⚠️ **AND THE SAME BARGAIN ON OPAS'S CATALOGUE — THE THIRD AND LAST SURFACE.**
#:
#: James, 2026-12-09: *"add one. When Tom opens Opas and types 'questions', he
#: should get his questions."* and, on the entry: *"Grant-scoped like the
#: routes."*
#:
#: The routes opened the page, `GRANT_SCOPED_FRAGMENTS` opened the reminder that
#: the page has something on it, and this opens the way to ASK for the page. An
#: answerer whose role is limited to `production` would otherwise have the
#: permission, the page, and the note line — and no way to summon it, because
#: `capabilities_for` filters by area with the note's own predicate.
#:
#: ⚠️ **THREE NARROW LISTS RATHER THAN ONE CLEVER ONE, DELIBERATELY.** A route
#: template, a fragment id and a capability id are different kinds of name, and
#: a single list keyed by kind would be matched by a single predicate — which is
#: how one surface's entry silently admits another's. What they share is the
#: PERMISSION below, and each list's own validation asserts its members require
#: exactly that.
GRANT_SCOPED_CAPABILITIES: tuple[tuple[str, str], ...] = (
    (
        "payroll_questions_for_me",
        "Opens `/payroll/questions`, which is one of the grant-scoped routes "
        "and refuses everything the caller holds no open grant for. The entry "
        "carries no payroll data itself; its hint is a COUNT of the caller's "
        "own open questions, which is zero for a holder nobody has asked.",
    ),
)


def is_grant_scoped_capability(capability_id: str) -> bool:
    """Is this Opas entry one a holder's own open question admits, whatever their area?

    Exact id matching, like `is_grant_scoped` on routes and
    `is_grant_scoped_fragment` on fragments, and for the reason recorded there.

    ⚠️ Answers only the AREA question. `capabilities_for` still applies the
    LEVEL and PERMISSION gates afterwards, and the permission is what makes the
    grant-scoped claim mean anything.
    """
    return any(capability_id == cid for cid, _reason in GRANT_SCOPED_CAPABILITIES)


def is_grant_scoped(method: str, path: str) -> bool:
    """Is this exact (method, route template) one the answerer's grant admits?

    Exact matching, like `is_common` and `is_composed`, and for the reason
    recorded on both.
    """
    rel = strip_mount_prefix(path)
    m = (method or "").upper()
    return any(m == gm and rel == gp for gm, gp, _reason in GRANT_SCOPED_ROUTES)


def is_composed(method: str, path: str) -> bool:
    """Is this exact (method, route template) a surface that filters itself?

    Exact matching, like `is_common` and for the same reason: a prefix here
    would admit every sibling route anyone later adds under `/note`, including
    writes, none of which filter anything.
    """
    rel = strip_mount_prefix(path)
    m = (method or "").upper()
    return any(m == cm and rel == cp for cm, cp, _reason in COMPOSED_ROUTES)


def is_common(method: str, path: str) -> bool:
    """Is this exact (method, route template) in the common set?

    ⚠️ **EXACT, NOT PREFIX.** The signature changed on 2026-11-06 and the method
    parameter is not optional, deliberately: a caller that still passes one
    argument fails with a TypeError rather than silently treating a path as a
    method and admitting nothing — or worse, admitting everything. The old
    prefix form admitted 39 method+path pairs across 7 entries; this admits the
    21 that are named.
    """
    rel = strip_mount_prefix(path)
    m = (method or "").upper()
    return any(m == cm and rel == cp for cm, cp, _reason in COMMON_ROUTES)
