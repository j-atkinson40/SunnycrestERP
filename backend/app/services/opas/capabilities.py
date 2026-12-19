"""What Opas can do for the signed-in user, composed per AREA on the server.

⚠️ **WHY THIS IS NOT A CLIENT CONSTANT.** Opas's idle offerings have been
client-side strings since the capture arc — `IDLE_PILL_LABEL = "New order"` in
`components/opas/opas-prompts.ts`. For an unlimited user that is harmless. For
Susan it is wrong in the way that matters: her role is limited to payroll, and
an Opas that offers to start an order is offering a thing the server will refuse
and that she should never have been shown. The list has to be composed where the
areas are known, which is here.

⚠️ **THE AREA PREDICATE IS THE NOTE'S, NOT A SECOND ONE.** `allowed_area_grants`
+ `area_admits_read` are the same two functions `fragments/emission.py` calls to
decide which note fragments exist for a caller. A second implementation would be
a second thing to keep in step, and the note already proved these two handle the
three-outcome case (`None` / `[]` / `{...}`) correctly.

⚠️ **AND `area_admits_read` IS DELIBERATELY NOT ENOUGH ON ITS OWN HERE.** Its own
docstring says so: *"a surface that offers an action must check the level itself"*.
Opas offers ACTIONS, not just sightings — "upload this week's hours" is a write.
So an entry declares the LEVEL it needs, and a `view`-only grant is offered only
the `view` entries. A payroll role that can see the week but not approve it must
not be offered approval, because an offer that 403s is worse than no offer.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import areas as _areas
from app.core.areas import (
    CROSS_AREA,
    GRANT_SCOPED_PERMISSION,
    allowed_area_grants,
    area_admits_read,
    is_grant_scoped_capability,
)
from app.models.payroll_report import PayrollWeek
from app.services.payroll import hours_questions
from app.services.payroll.r115_schedule import current_form_period
from app.services.payroll.week_calendar import current_week_end, week_number_for
from app.services.payroll import people
from app.services.payroll.person_phrase import resolve_person_phrase
from app.services.payroll.week_phrase import resolve_week_phrase
from app.services.permission_service import user_has_permission
from app.models.user import User

#: The two levels an entry can require. Mirrors `areas.py`'s grant vocabulary
#: rather than inventing a parallel one.
VIEW = "view"
CHANGE = "change"


@dataclass(frozen=True)
class OpasCapability:
    """One thing Opas can do, and everything needed to decide who may see it.

    `id` is the TYPED ACT and is stable — the client switches on it and tests
    assert on it, so renaming one is a contract change, not a copy edit.

    `phrases` is what the user can type to reach this entry. It lives on the
    server with the entry rather than in a client matcher, because the client
    must not hold a phrase for an entry it was never given: that is how a
    payroll user ends up with a working shortcut to an order.
    """

    id: str
    label: str
    area: str
    level: str
    permission: str | None
    phrases: tuple[str, ...]
    #: Where it opens. A Focus id (`focus:weekly-payroll`) or a route
    #: (`/payroll`).
    #:
    #: ⚠️ **MAY CARRY `{week_end}`, WHICH THE ENDPOINT FILLS — AND AN UNSCOPED
    #: TARGET OPENED NOTHING.** Found in the PR C walk-through: picking "This
    #: week's payroll" navigated to `/home?focus=weekly-payroll` and the Focus
    #: did not render at all. The page showed only the note under a URL that
    #: claimed a Focus. The working shape is the one the note's own line already
    #: uses — `?focus=weekly-payroll&week_end=<date>` — so the week entries
    #: declare the placeholder and `capabilities_for` substitutes the current
    #: payroll week. An entry whose placeholder cannot be filled is DROPPED
    #: rather than offered unscoped.
    target: str
    #: One line under the label. Absent rather than empty when there is nothing
    #: to add — the client renders only what exists.
    hint: str | None = None


#: ──────────────────────────────────────────────────────────────── the registry
#:
#: ⚠️ **ONE ENTRY PER THING A USER WOULD ASK FOR, NOT ONE PER ROUTE.** The
#: catalogue is Opas's vocabulary, so it is written in her words ("this week's
#: payroll"), and several entries can open the same surface with different
#: scope. `weekly-payroll` appears twice for exactly that reason: reviewing the
#: week and uploading its hours are different requests that happen to land in
#: the same Focus.
#:
#: ⚠️ **PAYROLL ONLY, DELIBERATELY, AND THE EMPTINESS ELSEWHERE IS THE POINT.**
#: This ships with the payroll area populated because that is the area a limited
#: role is live on today. Adding `orders` entries without the area tags and
#: level checks that go with them would hand an unlimited user a list and a
#: limited user a silent over-grant; see the warning on `COMPOSED_ROUTES`. Other
#: areas earn entries when their own shell work lands.
CAPABILITIES: tuple[OpasCapability, ...] = (
    #: ⚠️ **FIRST, AND THE POSITION IS THE POINT.** For the answerer this is
    #: the ONLY entry he is given — he holds no `payroll.view` — so it is the
    #: top of a list of one either way. It is first because `match_phrase`'s
    #: containment pass walks the registry in order, and `payroll_hours_upload`
    #: declares the phrase `"hours"`: for an unlimited admin, "the hours
    #: questions" would otherwise resolve to the UPLOAD. Exact matching still
    #: wins for both, so "upload hours" is unaffected.
    OpasCapability(
        id="payroll_questions_for_me",
        label="Questions for me",
        # ⚠️ **FILLED PER CALLER, AND ABSENT WHEN THERE ARE NONE.** See
        # `capabilities_for`. "0 questions waiting" is a sentence nobody needs,
        # and the dataclass's own rule is absent-rather-than-empty.
        hint="{open_questions}",
        area="payroll",
        # VIEW: answering is a write, but being shown the way to the page is
        # not, and the page's own routes refuse without an open grant.
        level=VIEW,
        # ⚠️ **THE ANSWERER'S PERMISSION, NOT `payroll.view`.** The only entry
        # in the catalogue whose holder may never see pay. Gating it on
        # `payroll.view` would have offered it to Susan, who is the one
        # waiting, and left Tom with nothing to type.
        permission=GRANT_SCOPED_PERMISSION,
        #: ⚠️ **"QUESTIONS" ALONE IS HERE, UNLIKE "FORM" ON THE UNION ENTRY.**
        #: The union note refuses `"form"` because it is ambiguous across the
        #: whole platform. `"questions"` is not: nothing else in the catalogue
        #: is about questions, and for this entry's audience there is nothing
        #: else in the catalogue at all. James named these five.
        phrases=(
            "questions",
            "my questions",
            "payroll questions",
            "hours questions",
            "questions from susan",
        ),
        #: A route, not a Focus. `weekly-payroll` needs `payroll.view`, which
        #: this audience must not hold — PR B's reason for the note line being
        #: `window` rather than `focus`, and the same reason here.
        target="/payroll/questions",
    ),
    OpasCapability(
        id="payroll_week_review",
        label="This week's payroll",
        hint="Hours, questions and dues for the week being processed",
        area="payroll",
        level=VIEW,
        permission="payroll.view",
        phrases=(
            "this week's payroll",
            "this weeks payroll",
            "weekly payroll",
            "payroll",
            "the week",
            "review the week",
            "dues",
            "union dues",
        ),
        target="focus:weekly-payroll?week_end={week_end}",
    ),
    OpasCapability(
        id="payroll_hours_upload",
        label="Upload hours",
        hint="The Employee Hours file from Payentry",
        area="payroll",
        level=CHANGE,
        permission="payroll.upload",
        phrases=(
            "upload hours",
            "upload the hours",
            "upload employee hours",
            "hours",
            "employee hours",
            "add hours",
            "upload this week's hours",
        ),
        target="focus:weekly-payroll?week_end={week_end}#upload",
    ),
    OpasCapability(
        id="payroll_dues_report",
        label="Dues reports",
        hint="Past weeks, and the monthly union figures",
        area="payroll",
        level=VIEW,
        permission="payroll.view",
        phrases=(
            "dues report",
            "dues reports",
            "past weeks",
            "previous weeks",
            "monthly dues",
            "union report",
            "reports",
        ),
        target="/payroll",
    ),
    OpasCapability(
        id="payroll_union_form",
        label="Union form",
        hint="The R-115 for the month being remitted",
        area="payroll",
        level=VIEW,
        permission="payroll.view",
        #: ⚠️ **"FORM" IS DELIBERATELY NOT HERE.** It is the first word a
        #: person reaches for and it is ambiguous across the whole platform —
        #: an intake form, a correction form, this. The phrases that resolve
        #: are the ones that name the UNION or the R-115, and the matcher's
        #: containment pass then catches "the union form" and "r115 form"
        #: without "form" alone pulling this entry out of nowhere.
        phrases=(
            "union form",
            "r115",
            "r-115",
            "the r115",
            "union remittance",
            "remittance",
            "monthly union form",
            "union dues form",
        ),
        target="focus:union-form?period={form_period}",
    ),
)


def _validate_registry() -> None:
    """Checked at IMPORT, so a bad entry fails in CI rather than in front of a user.

    ⚠️ **THE GRANT-SCOPED EXEMPTION IS NOT SELF-SERVICE**, exactly as on the
    fragment registry. An entry listed in `GRANT_SCOPED_CAPABILITIES` skips the
    area gate, so the only thing then narrowing it is its PERMISSION. Adding a
    `payroll.view` id to that tuple would otherwise be a one-line edit that
    offers a payroll surface to a production-limited role, with the list still
    reading as narrow.

    ⚠️ **AND A TYPO IN THE TUPLE IS INVISIBLE WITHOUT THE SECOND CHECK**: it
    matches no entry, the entry keeps being filtered by area, and the list
    still reads as if it had been extended.
    """
    # ⚠️ **READ THROUGH THE MODULE, NOT THROUGH AN IMPORTED NAME.** The loop
    # below uses `is_grant_scoped_capability`, which reads the areas module's
    # global at call time; an imported copy of the tuple here would make the
    # two halves of this function disagree about what is exempt. The first
    # draft did exactly that, and only one of the two checks could be tested.
    exempt = _areas.GRANT_SCOPED_CAPABILITIES
    ids = {e.id for e in CAPABILITIES}
    for cid, reason in exempt:
        if cid not in ids:
            raise ValueError(
                f"GRANT_SCOPED_CAPABILITIES names {cid!r}, which is not an "
                f"entry in CAPABILITIES. Known: {sorted(ids)}"
            )
        if not reason.strip():
            raise ValueError(f"{cid} is exempt from the area gate with no stated reason")
    for entry in CAPABILITIES:
        if is_grant_scoped_capability(entry.id) \
                and entry.permission != GRANT_SCOPED_PERMISSION:
            raise ValueError(
                f"{entry.id}: listed in GRANT_SCOPED_CAPABILITIES, which "
                "exempts it from the AREA gate — but it requires "
                f"{entry.permission!r} rather than {GRANT_SCOPED_PERMISSION!r}. "
                "The exemption exists because a grant (one person, one week, "
                "open while the question is) is narrower than any area. An "
                "entry with a different permission has no grant to be narrowed "
                "by, so exempting it would widen the area rules rather than "
                "bypass them."
            )
        if "{open_questions}" in (entry.hint or "") \
                and entry.permission != GRANT_SCOPED_PERMISSION:
            raise ValueError(
                f"{entry.id}: its hint counts the CALLER's open questions, "
                "which is only meaningful for the answerer's permission."
            )


_validate_registry()


def _level_admits(entry: OpasCapability, grants: dict[str, str] | None) -> bool:
    """Does the caller's grant on this entry's area reach the entry's level?

    `grants is None` is the unlimited role and reaches everything. Otherwise a
    `view` entry needs the area present at any level, and a `change` entry needs
    that area's grant to actually be `change`.

    ⚠️ `area_admits_read` is called first and separately, so `CROSS_AREA` is
    already refused for every limited caller by the time this runs. It is not
    re-checked here; one refusal in one place.
    """
    if grants is None:
        return True
    if entry.level == VIEW:
        return True
    return grants.get(entry.area) == CHANGE


def capabilities_for(db: Session, user: User, *, limited_to_areas) -> list[OpasCapability]:
    """The entries this user may be offered, in registry order.

    Three gates, each of which can only remove entries:

        area        `area_admits_read` — the note's own predicate
        level       a `view` grant is not offered a write
        permission  the existing permission check, unchanged

    ⚠️ **ORDER IS THE REGISTRY'S ORDER AND IS NOT RANKED.** Nothing here knows
    what the user is in the middle of, so any ranking would be invented. The
    note is what says what needs doing today; this list says what can be asked
    for at all.
    """
    grants = allowed_area_grants(limited_to_areas)

    #: The week being PROCESSED today, which is not the calendar week — see
    #: `week_calendar.current_payroll_week`. Computed once per request.
    week_end = current_week_end(date.today()).isoformat()

    out: list[OpasCapability] = []
    for entry in CAPABILITIES:
        # ⚠️ **THE AREA GATE, AND ONE HATCH THROUGH IT.** An entry whose scope
        # is the caller's own open questions belongs to the caller whatever
        # their role is limited to — `GRANT_SCOPED_CAPABILITIES` names which,
        # exactly. The LEVEL and PERMISSION gates below are unmoved, and the
        # permission is what makes the grant-scoped claim mean anything.
        if (
            not area_admits_read(entry.area, grants)
            and not is_grant_scoped_capability(entry.id)
        ):
            continue
        if not _level_admits(entry, grants):
            continue
        if entry.permission and not user_has_permission(user, db, entry.permission):
            continue
        if "{form_period}" in entry.target:
            # ⚠️ FILLED BY THE SERVER, for the same reason `{week_end}` is: an
            # unscoped `focus:union-form` opens a Focus that does not know
            # which month it is about, and the walk-through of 2026-11-18
            # caught exactly that shape on the week entry — a URL that claims
            # a surface and renders nothing.
            y, m = current_form_period(date.today())
            entry = replace(entry, target=entry.target.format(
                form_period=f"{y}-{m:02d}"))
        if entry.hint and "{open_questions}" in entry.hint:
            # ⚠️ **COMPUTED ONLY AFTER THE GATES, NOT BEFORE.** The same
            # "non-existence, not inert" discipline the note's emission order
            # keeps: a caller who is not offered this entry must not cause a
            # payroll read on its behalf.
            n = hours_questions.open_count_for_user(
                db, tenant_id=user.company_id, user_id=user.id)
            entry = replace(
                entry,
                hint=(f"{n} question{'' if n == 1 else 's'} waiting"
                      if n else None),
            )
        if "{week_end}" in entry.target:
            # ⚠️ REPLACED, NOT APPENDED. The entry is frozen, so this produces a
            # new one; the registry keeps its placeholder and stays declarative.
            entry = replace(entry, target=entry.target.format(week_end=week_end))
        out.append(entry)
    return out


#: The entry a resolved week opens. ⚠️ Named rather than matched on a string:
#: the week resolver RE-SCOPES this entry, so if its id ever changes the
#: resolver must fail loudly rather than quietly stop offering past weeks.
WEEK_REVIEW_ID = "payroll_week_review"

#: What a resolved PERSON is reported as. ⚠️ Its own id rather than the week's:
#: the client switches on this, and a person is not a week.
PERSON_ID = "payroll_person"


@dataclass(frozen=True)
class Resolution:
    """What Opas understood, and where it sends her."""

    target: str
    label: str
    #: The capability this came from, so the client can treat it as one.
    id: str
    #: ⚠️ **SHOWN TO THE USER.** A resolver that reads "Nov 3" as week 45 and
    #: says nothing has opened the wrong week and looks right doing it. The
    #: week a date falls in is not always the week the asker had in mind.
    understood_as: str | None = None


def resolve_text(db: Session, user: User, *, text: str, limited_to_areas,
                 today: date) -> Resolution | None:
    """Resolve typed text to one target, for THIS caller.

    Three passes, and the order is the point:

        1. the catalogue        static phrases, exactly as the client matches
        2. a specific week      "week 44", "Nov 3", "last week"
        3. a person             "Mclaurin", "#10", "Leopardi, J"

    ⚠️ **THE PERSON PASS IS LAST BECAUSE A SURNAME IS THE WEAKEST MATCH.** A
    week phrase is a shape ("week 44", a date); a name is whatever somebody
    typed. If a surname could win over "week 44" the resolution would stop
    being predictable from the list the user was shown.

    ⚠️ **THE WEEK PASS IS GATED BY THE CATALOGUE, NOT BY ITS OWN CHECK.** It
    runs only if `payroll_week_review` survived `capabilities_for` for this
    caller — so the area gate, the level gate and `payroll.view` all apply to
    past weeks exactly as they apply to the current one, and there is one
    place where that is decided. A second permission check here would be a
    second answer to the same question, and the two would drift.

    ⚠️ **THE CATALOGUE WINS WHEN BOTH MATCH.** "payroll" is a phrase on the
    week entry and would also parse as nothing; but "last week" must not be
    shadowed by a future catalogue phrase containing "week". Static first
    keeps the resolution a user can predict from the list they were shown.
    """
    entries = capabilities_for(db, user, limited_to_areas=limited_to_areas)

    hit = match_phrase(text, entries)
    if hit is not None:
        return Resolution(target=hit.target, label=hit.label, id=hit.id)

    week_entry = next((e for e in entries if e.id == WEEK_REVIEW_ID), None)
    if week_entry is None:
        # ⚠️ Not an error. A caller who may not review a week may not review
        # an older one either, and saying so with a silent None is the same
        # answer the catalogue gives by omitting the entry.
        return None

    known = tuple(
        db.execute(
            select(PayrollWeek.week_end_date)
            .where(PayrollWeek.tenant_id == user.company_id)
        ).scalars().all()
    )
    found = resolve_week_phrase(text, today=today, known_week_ends=known)
    if found is not None:
        return Resolution(
            target=f"focus:weekly-payroll?week_end={found.week_end.isoformat()}",
            label=f"Week {week_number_for(found.week_end)}",
            id=WEEK_REVIEW_ID,
            understood_as=found.understood_as,
        )

    # ⚠️ **A PERSON, LAST, AND GATED BY THE SAME ENTRY.** "Mclaurin" and "#10"
    # reached nothing until 2026-12-19: the roster controls opened only from a
    # week the person worked, and the eight people whose records needed
    # changing are on no week by definition. Who is on the roster is DATA, so
    # the catalogue cannot hold them either.
    #
    # ⚠️ Gated on `payroll_week_review` surviving, exactly as the week is —
    # one gate, one place. A caller who may not review payroll may not open a
    # pay record by typing a surname.
    person = resolve_person_phrase(
        text, people.listing(db, tenant_id=user.company_id))
    if person is None:
        return None

    return Resolution(
        target=f"/payroll/people/{person.employee_id}",
        label=person.display_name,
        id=PERSON_ID,
        understood_as=person.understood_as,
    )


def match_phrase(text: str, entries: list[OpasCapability]) -> OpasCapability | None:
    """Resolve typed text against the entries THIS CALLER WAS GIVEN.

    ⚠️ **THE CANDIDATE SET IS THE COMPOSED LIST, NEVER `CAPABILITIES`.** Matching
    against the whole registry would re-open on the typing path exactly what the
    area gates just closed on the listing path — the user would be shown three
    entries and be able to type her way into a fourth.

    Exact normalised match first, then a whole-phrase containment, so "payroll"
    does not beat "upload hours" when the user typed the latter. No fuzzy
    matching: a wrong guess here opens the wrong surface, and Opas asking is
    cheaper than Opas being wrong.
    """
    norm = " ".join((text or "").strip().lower().replace("’", "'").split())
    if not norm:
        return None
    for entry in entries:
        if norm in entry.phrases:
            return entry
    for entry in entries:
        for phrase in entry.phrases:
            if phrase in norm:
                return entry
    return None
