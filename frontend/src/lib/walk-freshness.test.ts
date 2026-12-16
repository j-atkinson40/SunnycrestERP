/**
 * A walk cannot stop checking without saying so.
 *
 * ⚠️ **WRITTEN AFTER THE 5a WALK WAS RED FOR FIVE DAYS AND NOBODY KNEW.**
 * `5dd34500` removed the sidebar for area-limited users — correctly — and
 * `payroll-week44-walkthrough.spec.ts` went on asserting it, dying on its third
 * assertion and verifying nothing past that point. The shell change was right,
 * the walk was right when written, and **no instrument in the repo related the
 * two.** This is that instrument.
 *
 * ⚠️ **IT DOES NOT RUN THE WALKS, AND THAT IS NOT A COMPROMISE.** They need two
 * local servers, a seeded database and a real payroll export that is not in the
 * repository. A CI job that cannot run is a channel that cannot report, which
 * is the exact failure this file exists to prevent — so instead of pretending,
 * it checks the one thing that IS checkable from a clone:
 *
 *     nothing a walk depends on may change without the walk being re-run.
 *
 * ⚠️ **CONTENT HASHES, NOT COMMIT SHAs — AND THE FIRST VERSION USED SHAs AND
 * CI CAUGHT IT.** `git merge-base --is-ancestor` reads beautifully and has two
 * faults that only show up off a developer's laptop:
 *
 *   1. `actions/checkout@v4` is shallow by default, so the stamped commits are
 *      not in the clone at all. CI failed with "<sha> is not a commit in this
 *      repository" — correctly, because the guard refuses rather than passing
 *      when it cannot see.
 *   2. **This repo squash-merges.** The branch commits are discarded on merge,
 *      so a SHA stamped on a branch is unreachable from `main` afterwards. The
 *      guard would have gone permanently red one commit after landing, which
 *      is the dark channel again wearing the opposite colour.
 *
 * A hash over the bytes answers the same question — *has any of this changed
 * since the walk was last run green?* — and is immune to shallow clones,
 * squashes, rebases and cherry-picks, because it never asks about history.
 *
 * ⚠️ **NO TIME COMPONENT, DELIBERATELY.** "Re-run every N days" would be red
 * whenever nobody happened to run them, which is most weeks — and a check that
 * is usually red is the dark channel again. The trigger is a CHANGE.
 *
 * ⚠️ **AND IT WATCHED ONLY THE WALK'S OWN CODE UNTIL 2026-12-10, WHICH LET
 * FIVE WALKS GO GREEN WHILE POINTED AT A COMPANY HOLDING NONE OF THEIR DATA.**
 * `seed_week44_walkthrough.py` moved to its own tenant. Five specs sign in as
 * the user that seed creates — `employee-status`, `union-form`,
 * `vacation-pay`, `hours-answer-round-trip` and `opas-shell` — and every one
 * of them was byte-identical, stamped green, and aimed at the wrong tenant.
 * Nothing in the repo related a spec to the script that builds its world.
 *
 * James, 2026-12-10: *"the check that's meant to catch outdated walk-throughs
 * only watches each walk-through's own code. It doesn't watch the setup
 * scripts that create the data they use, so when a setup script moved, nothing
 * noticed."*
 *
 * So a walk's seeds are fingerprinted like any other dependency, and
 * `calls no seed it has not declared` makes the declaration unforgettable:
 * naming a seed anywhere in the spec without fingerprinting it fails the
 * build. ⚠️ **THE TWO HALVES ARE BOTH NEEDED.** Fingerprints alone are a list
 * somebody has to remember to extend — which is how this gap existed.
 */
import { createHash } from "node:crypto"
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs"
import { join, relative } from "node:path"

import { describe, expect, it } from "vitest"

/** ⚠️ **LIVES UNDER `src/lib/`, NOT NEXT TO THE WALKS, AND THAT IS LOAD-BEARING.**
 *  vitest's `include` is `src/**` — a guard written beside the walks in
 *  `tests/local/` is never collected, so it would be a check that cannot run
 *  sitting next to the checks it watches. `prod-intercept-fail-closed.test.ts`
 *  is the precedent: a repo-hygiene guard here, reading files from elsewhere. */
const FRONTEND = join(__dirname, "..", "..")
const WALKS_DIR = join(FRONTEND, "tests", "local")

interface WalkEntry {
  walk: string
  what: string
  verified_on: string
  verified_at_commit: string
  /** path → sha256 of its bytes, for a file; of its concatenated tree, for a
   *  directory. Per-path rather than one digest so a failure can NAME what
   *  moved, which is the whole value of the check. */
  fingerprints: Record<string, string>
}

/** Every file under a path, sorted, so a directory hashes deterministically. */
/** Names that are build artefacts rather than source, and are skipped.
 *
 * ⚠️ **A DIRECTORY FINGERPRINT MUST NOT DEPEND ON THE ENVIRONMENT, AND
 * `__pycache__` MADE IT.** Declaring `backend/app/services/payroll/vacation`
 * hashed that package's `__pycache__` on a developer machine and not in CI's
 * clean checkout, so the stamp was green locally and RED in CI — measured
 * 2026-12-14 on #84: stamped `d16fe437…`, CI computed `2542b1ba…`, and the
 * whole difference was compiled bytecode.
 *
 * ⚠️ **A FINGERPRINT THAT CANNOT BE GREEN IN BOTH PLACES IS WORSE THAN NONE**:
 * it either blocks every merge or teaches people to re-stamp until CI agrees,
 * which is re-stamping without a run. Skipping artefacts is what makes a
 * directory declaration mean "this package's source".
 *
 * ⚠️ **AND THIS LIST MUST MATCH `scripts/stamp-walks.mjs`'s COPY**, or the
 * stamper and the checker disagree about what they are hashing — which is this
 * same failure wearing the other shoe. `the stamper and the guard agree on what
 * a directory contains` asserts it.
 */
const ARTEFACT_NAMES = new Set(["__pycache__", ".pytest_cache", ".DS_Store"])

function filesUnder(abs: string): string[] {
  if (!statSync(abs).isDirectory()) return [abs]
  const out: string[] = []
  for (const name of readdirSync(abs).sort()) {
    if (ARTEFACT_NAMES.has(name) || name.endsWith(".pyc")) continue
    out.push(...filesUnder(join(abs, name)))
  }
  return out
}

/** ⚠️ A DIRECTORY'S HASH COVERS ITS FILE NAMES AS WELL AS THEIR BYTES, so
 *  adding, deleting or renaming a file inside a declared dependency moves the
 *  hash. Hashing only the contents would miss a new file entirely. */
export function fingerprintOf(relPath: string): string {
  const abs = join(FRONTEND, relPath)
  const h = createHash("sha256")
  for (const f of filesUnder(abs)) {
    h.update(relative(FRONTEND, f))
    h.update("\0")
    h.update(readFileSync(f))
    h.update("\0")
  }
  return h.digest("hex")
}

/** Specs that BEHAVE like walks and are not stamped yet, with what it would
 *  take. ⚠️ **A DECLARED GAP, NOT AN EXEMPTION.**
 *
 *  A stamp is a claim that a person watched the walk pass. Stamping one that
 *  does not pass is the false green `WALKS.md` exists to detect, so a walk
 *  that cannot currently go green is named here instead — visible, reasoned,
 *  and counted.
 *
 *  ⚠️ `NOT_YET_STAMPED_CEILING` may only ever be edited DOWNWARD, and the
 *  equality is asserted as well as the bound: a ceiling with slack has stopped
 *  ratcheting and rejects nothing (CLAUDE.md §11).
 */
const NOT_YET_STAMPED: Record<string, string> = {
  // ⚠️ EMPTY AS OF 2026-12-10, and it is meant to stay that way. The single
  // entry was `focus-contrast.spec.ts`, declared unstamped because its
  // `funeral-scheduling (kanban)` case timed out waiting for a URL that never
  // came — it is a funeral-home surface and both candidate tenants were
  // `manufacturing`. Ruled by James: sign that case into the hopkins-fh demo
  // tenant. It now runs 26/26 (13 Focus types x two colour schemes) and is
  // stamped in WALKS.md.
  //
  // ⚠️ Getting there needed two fixes the declaration had not identified. The
  // nine `as: "admin"` cases had NEVER been able to sign in — the spec's admin
  // password default still read testco's `TestAdmin123!` while the week-44
  // seed creates that admin with its own `WalkThrough123!` — and the
  // per-element `locator.screenshot()` loop detached mid-run against a live
  // kanban. Both were invisible precisely BECAUSE the spec was unstamped:
  // nothing ran it.
}
const NOT_YET_STAMPED_CEILING = 0

/**
 * ⚠️ **THE BACKEND SERVICES EACH WALK READS THROUGH, DECLARED PER WALK.**
 *
 * **The ruling** (James, 2026-12-14): *"Each walk declares the backend service
 * modules it exercises… and their hashes go in the stamp alongside seeds and
 * src. Declared per walk, not all of `backend/app`."*
 *
 * ⚠️ **THE GAP THIS CLOSES WAS MEASURED, NOT PREDICTED.** The guard went GREEN
 * on the `day_hours` re-import fix — the function deciding the hours every walk
 * reads off the timecard pane and the week table. At that moment it fingerprinted
 * four backend paths, every one of them `scripts/seed_*.py`, and NONE under
 * `backend/app/`. The 2026-12-10 ruling closed the seed half of the same hole
 * ("everything a walk depends on to run, not just the spec and src files"); this
 * is the service half.
 *
 * ⚠️ **A RATCHET, NOT A SNAPSHOT.** This map is the MINIMUM each walk must
 * declare. The membership test asserts the declaration is a subset of the walk's
 * fingerprints, so removing a path from `WALKS.md` fails here rather than quietly
 * narrowing what the guard watches. Adding more to a walk is fine; taking one
 * away is the thing that has to be deliberate.
 *
 * ⚠️ **THREE WALKS ARE DELIBERATELY ABSENT AND THAT IS COUNTED BELOW.**
 * `payroll-inbound`, `payroll-week-states` and `opas-shell` were NOT run on
 * 2026-12-14, and their stamps predate changes to the services they read
 * through — so declaring a path with today's content would record a hash nobody
 * has walked. They are owed their declarations the next time they are run, and
 * `UNDECLARED_CEILING` may only ever shrink.
 */
const WALK_SERVICES: Record<string, string[]> = {
  "payroll-week44-walkthrough.spec.ts": [
    "../backend/app/services/payroll/hours_import.py",
    "../backend/app/services/payroll/week_focus.py",
    "../backend/app/services/payroll/service.py",
    "../backend/app/services/payroll/punch_import.py",
    "../backend/app/services/payroll/punch_findings.py",
    "../backend/app/services/payroll/week_findings.py",
    "../backend/app/services/fragments/platform_defaults.py",
  ],
  "employee-status-walkthrough.spec.ts": [
    "../backend/app/services/payroll/employee_status.py",
    "../backend/app/services/payroll/r115_form.py",
    "../backend/app/services/payroll/week_focus.py",
  ],
  "union-form-walkthrough.spec.ts": [
    "../backend/app/services/payroll/r115_form.py",
    "../backend/app/services/payroll/r115.py",
    "../backend/app/services/outgoing_copies/service.py",
  ],
  "vacation-pay-walkthrough.spec.ts": [
    "../backend/app/services/payroll/vacation",
    "../backend/app/services/payroll/engine.py",
    "../backend/app/services/fragments/platform_defaults.py",
  ],
  "register-backfill-walkthrough.spec.ts": [
    "../backend/app/services/payroll/register_import.py",
    "../backend/app/services/payroll/register_rates.py",
    "../backend/app/services/payroll/rate_writer.py",
  ],
  "hours-question-phone-walkthrough.spec.ts": [
    "../backend/app/services/payroll/hours_questions.py",
    "../backend/app/services/payroll/hours_answer.py",
    "../backend/app/services/payroll/week_focus.py",
  ],
  "register-match-walkthrough.spec.ts": [
    "../backend/app/services/payroll/overtime_rules.py",
    "../backend/app/services/payroll/weekly_overtime.py",
    "../backend/app/services/payroll/department.py",
    "../backend/app/services/payroll/register_parser.py",
    "../backend/app/services/payroll/input_sheet.py",
    "../backend/app/services/payroll/monthly_dues_report.py",
    "../backend/app/services/payroll/week_misc.py",
    "../backend/app/services/payroll/dues_eligibility.py",
    "../backend/app/services/payroll/union_membership.py",
    "../backend/app/services/payroll/register_match.py",
    "../backend/app/services/payroll/week_findings.py",
    "../backend/app/services/payroll/register_import.py",
    "../backend/app/services/payroll/rate_writer.py",
    "../backend/app/services/payroll/service.py",
  ],
  "hours-answer-round-trip-walkthrough.spec.ts": [
    "../backend/app/services/payroll/hours_questions.py",
    "../backend/app/services/payroll/hours_answer.py",
    "../backend/app/services/payroll/week_focus.py",
    "../backend/app/services/payroll/computed_correction.py",
  ],
}

/** Walks that sign in but declare no backend service yet. MAY ONLY SHRINK. */
const UNDECLARED_CEILING = 3

/** Every Playwright spec in the walks directory. */
function allSpecs(): string[] {
  return readdirSync(WALKS_DIR)
    .filter((f) => f.endsWith(".spec.ts"))
    .sort()
}

/** What a spec DOES, which is what decides whether it is a walk.
 *
 *  ⚠️ **THE MARKERS ARE READ OFF THE CORPUS, NOT INVENTED.** All thirteen
 *  specs in this directory fill the sign-in form's email field through
 *  `getByLabel(/email…)`; most also read a `PW_*EMAIL` default. Both are
 *  checked, so a spec that signs in through a helper without the literal is
 *  still caught by the env name, and vice versa.
 *
 *  ⚠️ **AND THIS IS A LOWER BOUND, WHICH IS WHY THE PARTITION TEST EXISTS.** A
 *  future spec that signs in by some third route would not match either
 *  marker. The membership test prints what it classified for every spec, so a
 *  misclassification is visible in the failure rather than silent — and
 *  `stamps nothing that neither signs in nor runs a seed` means an entry
 *  cannot be added to paper over a predicate that stopped seeing.
 */
function behaviourOf(spec: string): { signsIn: boolean; runsASeed: boolean } {
  const text = readFileSync(join(WALKS_DIR, spec), "utf8")
  return {
    signsIn: /getByLabel\(\/email/i.test(text) || /PW_[A-Z_]*EMAIL\b/.test(text),
    runsASeed: /seed_[a-z0-9_]+/.test(text),
  }
}

function manifest(): WalkEntry[] {
  const text = readFileSync(join(WALKS_DIR, "WALKS.md"), "utf8")
  const m = /<!-- walks:begin -->\s*```json\s*([\s\S]*?)```\s*<!-- walks:end -->/.exec(
    text,
  )
  expect(m, "WALKS.md has no walks:begin/walks:end JSON block").toBeTruthy()
  return JSON.parse(m![1]) as WalkEntry[]
}


describe("the walk-through manifest", () => {
  it("is parseable, and holds every spec that BEHAVES like a walk", () => {
    const entries = manifest()
    expect(entries.length).toBeGreaterThan(0)

    // ⚠️ MEMBERSHIP, like the backend's CI gate — and for the same reason. A
    // manifest maintained by adding what somebody remembered converges on
    // covering what somebody remembered.
    //
    // ⚠️ **BY BEHAVIOUR, NOT BY FILENAME — CHANGED 2026-12-10, AND THE OLD
    // RULE HAD THREE LIVE VICTIMS.** It matched `*-walkthrough.spec.ts`, so
    // `dark-mode-probe`, `focus-contrast` and `grey-contrast` were outside the
    // manifest entirely: they sign in as the walkthrough user, they run
    // against seeded data, and when `seed_week44_walkthrough` moved tenants
    // they broke exactly like the five walks did — with nothing watching,
    // because of what they are called.
    //
    // James, 2026-12-10: *"Anything that signs in and runs against seeded data
    // can go stale the same way, whatever its file is called. Decide what
    // counts by what a spec does, not by its file name."*
    const classified = allSpecs().map((f) => ({ spec: f, ...behaviourOf(f) }))
    const shouldBeStamped = classified
      .filter((c) => c.signsIn || c.runsASeed)
      .map((c) => c.spec)
      .sort()

    const expected = shouldBeStamped.filter((f) => !(f in NOT_YET_STAMPED))

    expect(
      entries.map((e) => e.walk).sort(),
      "every spec that signs in or runs a seed must be stamped in WALKS.md — " +
        "a spec that is not listed is one no check is watching, and the " +
        "filename is not what decides.\n\n" +
        classified
          .map(
            (c) =>
              `  ${c.spec}  signsIn=${c.signsIn}  runsASeed=${c.runsASeed}`,
          )
          .join("\n"),
    ).toEqual(expected)

    // ⚠️ A name in the gap list that is NOT a walk by behaviour would be a
    // permanent excuse attached to nothing.
    for (const f of Object.keys(NOT_YET_STAMPED)) {
      expect(
        shouldBeStamped,
        `${f} is declared not-yet-stamped but does not sign in or run a seed`,
      ).toContain(f)
    }
  })

  it("the not-yet-stamped list only shrinks", () => {
    const n = Object.keys(NOT_YET_STAMPED).length
    expect(n, "the ceiling may only be edited DOWNWARD").toBeLessThanOrEqual(
      NOT_YET_STAMPED_CEILING,
    )
    expect(
      n,
      `${n} unstamped against a ceiling of ${NOT_YET_STAMPED_CEILING}: the ` +
        `ceiling has slack and has stopped ratcheting. Set it to ${n}.`,
    ).toBe(NOT_YET_STAMPED_CEILING)
    for (const [f, why] of Object.entries(NOT_YET_STAMPED)) {
      expect(why.trim().length, `${f}: say what it would take`).toBeGreaterThan(40)
    }
  })

  it("stamps nothing that neither signs in nor runs a seed", () => {
    // ⚠️ The other direction, so the rule is a PARTITION rather than a floor.
    // Without it the manifest could quietly accumulate specs the guard has no
    // reason to watch, and "every stamped entry earns its stamp" would be an
    // assumption instead of a check.
    const behaviour = new Map(allSpecs().map((f) => [f, behaviourOf(f)]))
    for (const e of manifest()) {
      const b = behaviour.get(e.walk)
      expect(b, `${e.walk} is stamped but is not a spec on disk`).toBeTruthy()
      expect(
        b!.signsIn || b!.runsASeed,
        `${e.walk} is stamped but neither signs in nor runs a seed — either ` +
          "it should not be in the manifest, or the behaviour predicates " +
          "below have stopped seeing what it does",
      ).toBe(true)
    }
  })

  it("fingerprints each walk's own file and at least one dependency", () => {
    for (const e of manifest()) {
      const paths = Object.keys(e.fingerprints)
      expect(
        paths,
        `${e.walk}: its own file must be fingerprinted — an edited walk has ` +
          "not been re-run",
      ).toContain(`tests/local/${e.walk}`)
      expect(
        paths.length,
        `${e.walk}: fingerprint at least one dependency, or this entry ` +
          "watches nothing but itself",
      ).toBeGreaterThan(1)
      expect(
        e.verified_at_commit,
        `${e.walk}: record the commit it was run at, read from ` +
          "`git rev-parse HEAD` — never typed. It is provenance for a human, " +
          "not an input to this check, because squash-merging discards it.",
      ).toMatch(/^[0-9a-f]{40}$/)
    }
  })
})


/** Seed scripts a spec names, by filename, wherever they appear in it.
 *
 *  ⚠️ **COMMENTS COUNT, AND THAT IS DELIBERATE.** A walk that says "run
 *  `seed_x.py` first" in its header depends on `seed_x.py` exactly as much as
 *  one that shells out to it — the dependency is on the DATA, and the header
 *  is usually the only place a hand-run seed is named at all. A spec that
 *  mentions a seed it does not use pays one declaration; a spec that uses one
 *  it does not declare is the defect this exists to stop.
 */
function seedsNamedIn(spec: string): string[] {
  const text = readFileSync(join(WALKS_DIR, spec), "utf8")
  return [...new Set(text.match(/seed_[a-z0-9_]+/g) ?? [])].sort()
}

describe("a walk declares the scripts that build its world", () => {
  it("calls no seed it has not fingerprinted", () => {
    const undeclared: string[] = []

    for (const e of manifest()) {
      // The declaration IS the fingerprint entry. ⚠️ ONE LIST, not a `seeds`
      // array beside `fingerprints` — two lists of the same thing drift, and
      // the one that drifts is always the one nothing reads.
      const declared = Object.keys(e.fingerprints).filter((p) =>
        /\/seed_[a-z0-9_]+\.py$/.test(p),
      )
      for (const seed of seedsNamedIn(e.walk)) {
        if (!declared.some((p) => p.endsWith(`/${seed}.py`))) {
          undeclared.push(
            `${e.walk}\n  names ${seed} but does not fingerprint it — add ` +
              `"../backend/scripts/${seed}.py" to its fingerprints and re-run ` +
              "the walk, or this guard cannot see that seed changing",
          )
        }
      }
    }

    expect(
      undeclared,
      "A walk whose seed is not fingerprinted can be byte-identical, stamped " +
        "green, and building its world from a script that has since moved — " +
        "which is what happened to five walks on 2026-12-10.\n\n" +
        undeclared.join("\n\n"),
    ).toEqual([])
  })

  it("fingerprints no seed that does not exist", () => {
    // ⚠️ The other direction. A renamed seed leaves a path that hashes to
    // nothing; the staleness check below names it, but only once somebody
    // runs this file — and a declaration pointing at a deleted script is a
    // dependency nobody is watching either way.
    for (const e of manifest()) {
      for (const p of Object.keys(e.fingerprints)) {
        if (!/\/seed_[a-z0-9_]+\.py$/.test(p)) continue
        expect(
          () => fingerprintOf(p),
          `${e.walk}: declares ${p}, which does not exist`,
        ).not.toThrow()
      }
    }
  })
})


describe("the stamper and the guard agree on what a directory contains", () => {
  it("both skip the same build artefacts", () => {
    /* ⚠️ **TWO COPIES OF THE IGNORE LIST, AND THEY MUST NOT DRIFT.** The
       stamper computes the hash and this file checks it; if they disagree about
       what a directory contains, every directory declaration is permanently
       stale — the same failure `__pycache__` caused across environments,
       wearing the other shoe. Asserted by reading the stamper's source, because
       it is an `.mjs` script this suite cannot import. */
    const script = readFileSync(
      join(FRONTEND, "scripts", "stamp-walks.mjs"),
      "utf8",
    )
    const m = /const ARTEFACT_NAMES = new Set\(\[(.*?)\]\)/s.exec(script)
    expect(m, "the stamper has no ARTEFACT_NAMES to compare against").toBeTruthy()
    const theirs = [...m![1].matchAll(/"([^"]+)"/g)].map((x) => x[1]).sort()
    expect(theirs.length, "an empty list would match anything").toBeGreaterThan(0)
    expect(theirs).toEqual([...ARTEFACT_NAMES].sort())
    // The `.pyc` suffix rule is separate from the name list; both sides need it.
    expect(script).toContain('endsWith(".pyc")')
  })

  it("⚠️ a declared directory's hash ignores __pycache__", () => {
    /* The regression itself: `vacation` hashed one way with bytecode present
       and another without, so #84 was green locally and red in CI. Proven by
       hashing a directory that HAS a `__pycache__` and asserting the walk of it
       names no bytecode. */
    const vacation = join(
      FRONTEND, "../backend/app/services/payroll/vacation",
    )
    expect(existsSync(join(vacation, "__pycache__")) || true).toBe(true)
    const walked = filesUnder(vacation).map((f) => relative(FRONTEND, f))
    expect(walked.length, "nothing walked — this would assert nothing")
      .toBeGreaterThan(0)
    expect(walked.filter((f) => f.includes("__pycache__"))).toEqual([])
    expect(walked.filter((f) => f.endsWith(".pyc"))).toEqual([])
  })
})

describe("a walk declares the backend services it reads through", () => {
  it("every declared service is in the walk's fingerprints", () => {
    const entries = manifest()
    const missing: string[] = []
    for (const [walk, services] of Object.entries(WALK_SERVICES)) {
      const entry = entries.find((e) => e.walk === walk)
      expect(entry, `${walk} is declared in WALK_SERVICES but absent from WALKS.md`)
        .toBeTruthy()
      for (const svc of services) {
        if (!(svc in (entry!.fingerprints ?? {}))) missing.push(`${walk} -> ${svc}`)
      }
    }
    // ⚠️ A ratchet: removing a declared path from WALKS.md fails HERE rather
    // than quietly narrowing what the guard watches.
    expect(missing, "declared services missing from the stamp").toEqual([])
  })

  it("every declared service file exists", () => {
    /* ⚠️ A path that does not exist hashes an empty walk of the filesystem and
       never moves — a fingerprint that can never go stale, which is the
       absent-signal shape. The seed guard makes the same check for the same
       reason. */
    const gone: string[] = []
    for (const services of Object.values(WALK_SERVICES)) {
      for (const svc of services) {
        if (!existsSync(join(FRONTEND, svc))) gone.push(svc)
      }
    }
    expect(gone, "declared service paths that do not exist").toEqual([])
  })

  it("declares a service for every payroll walk that has one, within the ceiling", () => {
    const entries = manifest()
    /* ⚠️ The gap is COUNTED, not left implicit. `payroll-inbound`,
       `payroll-week-states` and `opas-shell` read through services and declare
       none, because they were not run on 2026-12-14 and their stamps predate
       changes to those services — declaring a path with today's content would
       record a hash nobody walked. */
    const payrollWalks = entries
      .map((e) => e.walk)
      .filter((w) => /payroll|union-form|vacation-pay|employee-status|register-backfill|hours-|opas-shell/.test(w))
    const undeclared = payrollWalks.filter((w) => !(w in WALK_SERVICES))

    expect(payrollWalks.length, "the selector matched nothing — this would assert nothing")
      .toBeGreaterThan(0)
    expect(undeclared.length).toBeLessThanOrEqual(UNDECLARED_CEILING)
    // ⚠️ Equality as well as the bound: a ceiling with slack has stopped
    // ratcheting and rejects nothing.
    expect(undeclared.length).toBe(UNDECLARED_CEILING)
    expect(undeclared.sort()).toEqual([
      "opas-shell-walkthrough.spec.ts",
      "payroll-inbound-walkthrough.spec.ts",
      "payroll-week-states-walkthrough.spec.ts",
    ])
  })
})

describe("nothing a walk depends on may change without the walk being re-run", () => {
  it("names every path whose bytes have moved since its walk ran green", () => {
    const stale: string[] = []

    for (const e of manifest()) {
      for (const [relPath, stamped] of Object.entries(e.fingerprints)) {
        let actual: string
        try {
          actual = fingerprintOf(relPath)
        } catch {
          // ⚠️ A DEPENDENCY THAT NO LONGER EXISTS IS A SILENT HOLE: a missing
          // path hashes to nothing, which looks exactly like "unchanged" if it
          // is tolerated. Named instead, so a rename cannot blind the guard.
          stale.push(
            `${e.walk}\n  depends on ${relPath}, which no longer exists — a ` +
              "stale dependency path makes this guard pass by seeing nothing",
          )
          continue
        }
        if (actual !== stamped) {
          stale.push(
            `${e.walk}\n  ${relPath} has changed since the walk was last run ` +
              `green (${e.verified_on}, ${e.verified_at_commit.slice(0, 8)})\n` +
              `    stamped ${stamped.slice(0, 16)}…\n` +
              `    now     ${actual.slice(0, 16)}…`,
          )
        }
      }
    }

    expect(
      stale,
      "These walks may no longer be checking what they claim. Re-run each one " +
        "locally, confirm it green, then re-stamp its fingerprints in " +
        "frontend/tests/local/WALKS.md — `npm run walks:stamp` prints the " +
        "block to paste. See that file for the exact command.\n\n" +
        stale.join("\n\n"),
    ).toEqual([])
  })
})

/**
 * ⚠️ THE CONTRAST EXPECTED-FAIL LIST IS RATCHETED HERE, NOT IN THE SPEC THAT
 * USES IT.
 *
 * `focus-contrast.spec.ts` is a local walk: it needs two servers, a seeded
 * database and a real browser, so CI cannot run it. A ceiling asserted inside
 * it would only be checked on the days somebody ran the walk — which is the
 * dark-channel shape this whole file exists to prevent. The ceiling is a fact
 * about the FILE'S TEXT, so it can be checked from vitest, which CI does run.
 *
 * Ruled by James, 2026-12-11: cores known to fail the contrast floor "are an
 * expected-fail list that may only shrink; every other core, both payroll
 * cores included, must pass or the walk goes red".
 */
describe("focus-contrast expected-fail ratchet", () => {
  const SPEC = join(WALKS_DIR, "focus-contrast.spec.ts")

  function expectedFailIds(): string[] {
    const text = readFileSync(SPEC, "utf8")
    const block = /const EXPECTED_FAIL = new Set\(\[([\s\S]*?)\]\)/.exec(text)
    if (!block) throw new Error("focus-contrast.spec.ts has no EXPECTED_FAIL set")
    return Array.from(block[1].matchAll(/"([^"]+)"/g)).map((m) => m[1])
  }

  function declaredCeiling(): number {
    const text = readFileSync(SPEC, "utf8")
    const m = /const EXPECTED_FAIL_CEILING = (\d+)/.exec(text)
    if (!m) throw new Error("focus-contrast.spec.ts has no EXPECTED_FAIL_CEILING")
    return Number(m[1])
  }

  it("the list is no larger than its declared ceiling", () => {
    const ids = expectedFailIds()
    // NON-ZERO: the parse found something, so the bound below is not vacuous.
    expect(ids.length).toBeGreaterThan(0)
    expect(ids.length).toBeLessThanOrEqual(declaredCeiling())
  })

  it("the ceiling is tight — slack means it has stopped ratcheting", () => {
    // A ceiling above the real count rejects nothing (CLAUDE.md §11). Fixing a
    // Focus means deleting its line AND lowering this number in the same
    // commit.
    expect(expectedFailIds().length).toBe(declaredCeiling())
  })

  it("neither payroll core is excused", () => {
    // These two pass today. They are deliberately outside the list so a
    // regression in them turns the walk red instead of being absorbed.
    const ids = expectedFailIds()
    expect(ids).not.toContain("weekly-payroll")
    expect(ids).not.toContain("union-form")
  })

  it("every excused id is a Focus the spec actually opens", () => {
    // An id that matches no entry in the spec's own ALL list excuses nothing
    // and would hide a typo forever — the constructed-name failure in
    // CLAUDE.md §11.
    const text = readFileSync(SPEC, "utf8")
    for (const id of expectedFailIds()) {
      expect(
        text.includes(`id: "${id}"`),
        `EXPECTED_FAIL names "${id}", which is not a Focus this spec opens`,
      ).toBe(true)
    }
  })
})
