/**
 * The register match, against week 44's REAL register — Payroll 5a close.
 *
 * admin → card 2 → the real year register → Susan → the real Employee Hours
 * into week 44 → calculate → the Focus → the comparison, read on screen.
 *
 * ⚠️ **THIS WALK EXISTS BECAUSE THE COMPARISON HAD NEVER MET REAL DATA.**
 * `explain_dues_difference` had ten callers and all ten were tests
 * (`test_payroll_hours_followup.py`); the Focus section where the figures
 * belong carried a note saying no endpoint served them. The endpoint and its
 * tests landed with this walk — and a client type plus a render derived from
 * reading the route agree with the route whether or not either is right
 * (CLAUDE.md §11, fixtures modelled on the implementation). Only a real
 * request against a real register closes that.
 *
 * ⚠️ **WHAT IS ASSERTED, AND WHAT DELIBERATELY IS NOT.** The dues arithmetic is
 * hand-proven in `test_payroll_dues_golden.py` and the comparison's four states
 * in `test_payroll_register_match.py`, both against figures derived from the
 * spec. This walk cannot restate those: the figures are real people's pay and
 * never enter the repository. What it asserts is the pair of things only a real
 * run can show —
 *
 *   1. the real register and the real hours produce a comparison AT ALL, with a
 *      matched count that is not zero; and
 *   2. **the screen says exactly what the server said** — same counts, same
 *      members, and no row claiming a cause the server left null.
 *
 * (2) is the one that matters. The discipline this whole module turns on is
 * that a cause is claimed only when the recompute lands exactly, and a screen
 * that embellished an unexplained row would send Susan to change a rate that
 * was not the problem. That cannot be checked from inside the page.
 *
 * ⚠️ **WHAT THE FIRST GREEN RUN FOUND, AND WHAT IT CHANGED.** 2026-12-15: 3 of
 * 11 matching, 8 differing, NONE explained, 7 not comparable. Three findings
 * came out of reading that, and all three are what this walk now asserts.
 *
 *   1. **The stale-overtime attribution could never fire.** It looked for the
 *      workbook's typed rate in the rate the register PRINTS, and over the
 *      whole year register 0 of the 773 checks printing both a Reg and an OT
 *      rate print anything other than exactly 1.5x. It was removed.
 *   2. **The eight differences are 1-16c — 55c across the week** — and every
 *      one of them is Payentry deducting the figure Sue typed. James: eight
 *      decisions a week about pennies is the wrong shape. The week now records
 *      where its deductions came from, and a workbook week is INFORMATION.
 *   3. **Six of the seven gaps are not union members at all.** Bridgeable
 *      calculates dues for every week line with a rate; the register correctly
 *      deducted nothing. The old sentence — "we calculate dues and the
 *      register shows no Union deduction" — was true and buried the finding.
 *
 * ⚠️ **(3) WAS A DEFECT UPSTREAM OF THIS WALK AND IS NOW FIXED** — ruled by
 * James on 2026-12-15: *"Bridgeable has been charging union dues to people who
 * aren't in the union. Fix it before week 50."* `calculate_week` now computes
 * dues only for people who owe them, so a non-member gets no row at all. The
 * goldens this walk asserts, all on the real week-44 data:
 *
 *     members-only total                                    $178.43 / 11 rows
 *     plus Stevenson's 40 REG + 2 OT once entered          +$ 16.05
 *                                                         = $194.48 / 12 rows
 *     and the comparison then reads: the pennies, nothing else
 *
 * $194.48 is the spec's correct-rates golden from before the engine existed,
 * so the fix lands on a figure derived by a route that does not pass through
 * this code. The pre-fix total was $264.13 over 17 rows.
 *
 * ⚠️ **BOTH REAL FILES ARE READ IN PLACE AND NEVER COPIED INTO THE TREE.**
 * `PW_REGISTER_PDF` and `PW_HOURS_PDF` point outside it. The walk prints no
 * name, no file number and no amount from either.
 *
 * ⚠️ Screenshots are taken DELIBERATELY, not only on failure, because the
 * reason this section exists is that somebody reads the sentence on it.
 *
 * Run it with both servers up, after the seed:
 *
 *   SECRET_KEY=… DATABASE_URL=…note5a_clean python scripts/seed_week44_walkthrough.py
 *   uvicorn app.main:app --port 8000 --reload
 *
 * ⚠️ **`--reload`, AND THE FIRST RUN WITHOUT IT COST A SCREENSHOT.** A server
 * started before a service change serves the old words; the walk went GREEN
 * against it, because every assertion compares the screen to what that same
 * server said. Only reading the screenshot showed the stale sentence. A walk
 * cannot detect this — the server is its only source of truth — so the
 * instruction is here rather than in an assertion.
 *   npx vite --port 5199
 *   PW_BASE_URL=http://localhost:5199 \
 *     PW_REGISTER_PDF=~/Downloads/Sunnycrest_Payroll_Register_2025-11-09_to_2026-11-09.pdf \
 *     PW_HOURS_PDF=~/Downloads/Payentry_Employee_Hours_2026-10-25_to_10-31.pdf \
 *     npx playwright test -c playwright.local.config.ts register-match-walkthrough
 *
 * ⚠️ `PW_BASE_URL` is needed because vite binds IPv6 `localhost` and the
 * config's default is `127.0.0.1`, which refuses the connection.
 */
import { execFileSync } from "node:child_process"

import { expect, test, type Page } from "@playwright/test"

import { step } from "./_steps"

// ⚠️ Imported, not retyped. A walk that spelled this class itself would
// go on passing after the product renamed it.
import { ANCESTOR_CLASS } from "../../src/lib/payroll/print"

const SLUG = process.env.PW_SLUG ?? "walk-week44"
const SUSAN = process.env.PW_WALK_EMAIL ?? "susan.walkthrough@week44.example.com"
const ADMIN = process.env.PW_ADMIN_EMAIL ?? "admin@week44.example.com"
const PASSWORD = process.env.PW_WALK_PASSWORD ?? "WalkThrough123!"
const SHOTS = "tests/local/shots"
const API = process.env.PW_API ?? "http://localhost:8000"
const PY =
  process.env.PW_PY ?? "/Users/Jimmy1/Projects/SunnycrestERP-inbound/backend/.venv/bin/python"
const BACKEND =
  process.env.PW_BACKEND ?? "/Users/Jimmy1/Projects/SunnycrestERP-inbound/backend"
const DB =
  process.env.PW_DB ?? "postgresql://localhost:5432/note5a_clean"

/** The real year register. Read in place; never committed. */
const REGISTER_PDF = process.env.PW_REGISTER_PDF ?? ""
/** The real week-44 Employee Hours export. Read in place; never committed. */
const HOURS_PDF = process.env.PW_HOURS_PDF ?? ""
/** Susan's real workbook. ⚠️ Read in place; never committed, never quoted. */
const WORKBOOK = process.env.PW_WORKBOOK ?? ""

const WEEK_END = "2026-10-31"

test.describe.configure({ mode: "serial" })

test.beforeAll(() => {
  expect(
    REGISTER_PDF,
    "PW_REGISTER_PDF must point at the real Payroll Register PDF, outside the repo",
  ).not.toBe("")
  expect(
    HOURS_PDF,
    "PW_HOURS_PDF must point at the real Employee Hours PDF, outside the repo",
  ).not.toBe("")
})

/** Run a snippet against the walk database. Same shape as the week-44 walk's. */
function py(body: string): string {
  return execFileSync(
    PY,
    ["-c",
      "from sqlalchemy import text\n"
      + "from app.database import SessionLocal\n"
      + "db = SessionLocal()\n"
      + `C = ${JSON.stringify(SLUG)}\n`
      + body],
    { cwd: BACKEND, env: { ...process.env, DATABASE_URL: DB }, encoding: "utf8" },
  ).trim()
}

function sql(out: string): string {
  return out.split("\n").pop() ?? ""
}

async function signIn(page: Page, email: string) {
  await page.goto(`/?slug=${SLUG}`)
  await page.getByLabel(/email/i).fill(email)
  await page.getByLabel(/password/i).fill(PASSWORD)
  await page.getByRole("button", { name: /sign in/i }).click()
  await page.waitForURL(/\/(home|note)/, { timeout: 30_000 })
}

async function tokenOf(page: Page): Promise<string> {
  return (await page.evaluate(() => localStorage.getItem("access_token"))) ?? ""
}

async function shot(page: Page, name: string) {
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: false })
}

/** For the comparison itself, which sits below the fold in a scrolling Focus. */
async function shotFull(page: Page, name: string) {
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true })
}

test.describe("week 44's real register, compared with what Susan approved", () => {
  test("card 2 loads the real register and writes its rates", async ({ page }) => {
    // ⚠️ **THE ROSTER COMES FIRST, AND THE ORDER IS LOAD-BEARING.**
    // `rate_writer.write_rates` looks every register employee up in
    // `payroll_report_employees` and REPORTS the ones it cannot find rather
    // than inventing a row — so a register loaded against a four-person roster
    // writes zero rates, `calculate_week` then flags `missing_rate` for
    // everybody, and the comparison has nothing on our side to compare. The
    // first run of this walk did exactly that: 24 checks on the check date, 12
    // Union deductions, 0 week lines, 0 matched. Nothing was broken; the walk
    // had staged a world the importer refuses.
    //
    // ⚠️ IDS ONLY. The display names are placeholders — nothing here writes a
    // real employee's name into the database or into this file.
    console.log(`[walk] roster: ${sql(py(
      "import uuid, pathlib, pdfplumber\n"
      + "from app.models.payroll_report import PayrollReportEmployee\n"
      + "from app.services.payroll.hours_parser import parse_employee_hours\n"
      + `with pdfplumber.open(pathlib.Path(${JSON.stringify(HOURS_PDF)}).expanduser()) as f:\n`
      + "    ids = sorted(parse_employee_hours(f).emp_ids)\n"
      + "made = 0\n"
      + "for e in ids:\n"
      + "    if db.query(PayrollReportEmployee).filter(\n"
      + "            PayrollReportEmployee.tenant_id==C,\n"
      + "            PayrollReportEmployee.payentry_file_number==e).first():\n"
      + "        continue\n"
      + "    db.add(PayrollReportEmployee(id=str(uuid.uuid4()), tenant_id=C,\n"
      + "        payentry_file_number=e, display_name=f'Walk {e}',\n"
      + "        is_union_member=False))\n"
      + "    made += 1\n"
      + "db.commit()\n"
      + "print(f'{len(ids)} ids, {made} added')",
    ))}`)

    await signIn(page, ADMIN)
    await page.goto("/payroll/setup")
    const file = page.getByTestId("register-file")
    await expect(file).toBeVisible({ timeout: 30_000 })

    await file.setInputFiles(REGISTER_PDF)
    await page.getByTestId("register-upload").click()
    await page.getByTestId("register-upload-yes").click()

    // ⚠️ **THE TEST BUDGET, RAISED BECAUSE 58.6s OF 60s IS NOT A MARGIN.**
    // The suite-wide budget in `playwright.local.config.ts` is 60 s. This step
    // parses a YEAR of register checks and was measured at 58.6 s on an idle
    // machine — 1.4 s of headroom, so any noise tips it. It did: on 2026-12-21
    // it went red at exactly 60 s because a backend gate was running alongside
    // and competed for the CPU and the database, which reads as a product
    // failure and is not one.
    //
    // ⚠️ Raised HERE rather than in the config, because the config's 60 s is a
    // ceiling on a HANG for every other walk and should stay tight. This one
    // step is legitimately slow, and the assertion below already allows 300 s
    // — it was the test budget killing it first, so the two were in conflict.
    test.setTimeout(360_000)

    const result = page.getByTestId("register-result")
    // A year of checks. The parse is the slow part, not the page.
    await expect(result).toBeVisible({ timeout: 300_000 })
    await shot(page, "match-01-register-loaded")

    // ⚠️ **ASSERTED AGAINST THE DATABASE, NOT THE SENTENCE.** The screen
    // renders whatever it is given; the question here is whether checks dated
    // the week's own check date exist for the comparison to read.
    const onCheckDate = sql(py(
      "n = db.execute(text(\"SELECT count(*) FROM payroll_checks WHERE \"\n"
      + "    \"tenant_id=:c AND check_date='2026-11-05'\"), {'c': C}).scalar()\n"
      + "print(n)"))
    console.log(`[walk] checks dated 2026-11-05: ${onCheckDate}`)
    expect(Number(onCheckDate)).toBeGreaterThan(0)

    // ⚠️ **RATES ARE THE OTHER HALF OF "LOADED".** A register that inserted
    // checks and wrote no rates leaves `calculate_week` with nothing to
    // compute from — which is a green upload and an empty comparison, the
    // shape this walk exists to rule out. The page reports the count; this
    // asserts against the table, because the page renders what it is given.
    const rateRows = sql(py(
      "n = db.execute(text('SELECT count(*) FROM payroll_rates r JOIN '\n"
      + "    'payroll_report_employees e ON e.id = r.employee_id '\n"
      + "    'WHERE e.tenant_id = :c'), {'c': C}).scalar()\n"
      + "print(n)"))
    console.log(`[walk] stored rates: ${rateRows}`)
    expect(Number(rateRows)).toBeGreaterThan(4)   // more than the seed's four


    // ⚠️ **THE SEED'S OWN SYNTHETIC CHECKS ARE REMOVED, AND THAT IS A CHOICE
    // THIS WALK STATES.** `seed_week44_walkthrough` writes its four invented
    // people a check on this same date, with a deliberate one-cent
    // disagreement for the union form. Left in place they are two populations
    // on one check date: every seeded person becomes "a deduction for somebody
    // we have no figure for" once the real hours replace the invented week
    // lines, and three rows of that would bury the real comparison. Deleting
    // them is cheaper and more honest than asserting around them.
    console.log(`[walk] seed checks cleared: ${sql(py(
      "ids = [r[0] for r in db.execute(text(\"SELECT id FROM payroll_checks \"\n"
      + "    \"WHERE tenant_id=:c AND check_number LIKE 'WALK-%'\"), {'c': C})]\n"
      + "if ids:\n"
      + "    db.execute(text('DELETE FROM payroll_check_lines WHERE check_id = ANY(:i)'),\n"
      + "               {'i': ids})\n"
      + "    db.execute(text('DELETE FROM payroll_checks WHERE id = ANY(:i)'), {'i': ids})\n"
      + "db.commit()\n"
      + "print(f'{len(ids)} synthetic check(s)')"))}`)

    // ⚠️ **AFTER the seed's own checks are gone, and THE ORDER WAS WRONG
    // ON THE FIRST RUN.** Computed before the delete, this counted the
    // seed's three synthetic union people too — so the walk reported 16
    // members where the real register has 13, and three roster rows were
    // left marked union with no check behind them, landing in the
    // comparison as gaps the data does not contain. A setup step that
    // reads state another setup step is about to delete is measuring a
    // world that will not exist.
    //
    // ⚠️ **UNION MEMBERSHIP IS A ROSTER FACT THE REGISTER ESTABLISHES.** Who
    // pays dues is who the register deducted them from; setting it from the
    // register is what the tenant does on the roster card, and without it the
    // comparison would be over a roster that says nobody is a member.
    console.log(`[walk] union members: ${sql(py(
      "n = db.execute(text(\"UPDATE payroll_report_employees SET \"\n"
      + "    \"is_union_member = true WHERE tenant_id = :c AND \"\n"
      + "    \"payentry_file_number IN (SELECT DISTINCT c.emp_id FROM \"\n"
      + "    \"payroll_check_lines l JOIN payroll_checks c ON c.id = l.check_id \"\n"
      + "    \"WHERE c.tenant_id = :c AND l.kind = 'deduction' AND \"\n"
      + "    \"l.code = 'Union')\"), {'c': C}).rowcount\n"
      + "db.commit()\n"
      + "print(n)"))}`)
  })

  test("the real hours go into week 44 and the week calculates", async ({ page }) => {
    await signIn(page, SUSAN)

    // The register upload put the real people on the roster and wrote their
    // rates. The week row the seed built is removed so the Focus is back at the
    // upload card — which is why the seed must be re-run before another pass.
    console.log(`[walk] week 44 cleared: ${sql(py(
      "w = [r[0] for r in db.execute(text(\"SELECT id FROM payroll_weeks WHERE \"\n"
      + "    \"tenant_id=:c AND week_end_date='2026-10-31'\"), {'c': C})]\n"
      + "if w:\n"
      + "    db.execute(text('DELETE FROM payroll_week_results WHERE week_id = ANY(:w)'),\n"
      + "               {'w': w})\n"
      + "    db.execute(text('DELETE FROM payroll_week_lines WHERE week_id = ANY(:w)'),\n"
      + "               {'w': w})\n"
      + "    db.execute(text('DELETE FROM payroll_weeks WHERE id = ANY(:w)'), {'w': w})\n"
      + "db.execute(text(\"DELETE FROM payroll_hours_imports WHERE tenant_id=:c \"\n"
      + "    \"AND week_end_date='2026-10-31'\"), {'c': C})\n"
      + "db.commit()\n"
      + "print(f'{len(w)} week row(s)')"))}`)

    await page.goto(`/home?focus=weekly-payroll&week_end=${WEEK_END}`)
    await expect(page.getByTestId("upload-card")).toBeVisible({ timeout: 20_000 })
    await page.getByTestId("hours-file").setInputFiles(HOURS_PDF)
    await page.getByTestId("upload-hours").click()

    const said = page.getByTestId("focus-error")
    await expect(said).toBeVisible({ timeout: 120_000 })
    await expect(said).toHaveAttribute("data-ok", "yes")
    await shot(page, "match-02-hours-loaded")

    /* ⚠️ **THE UPLOAD CALCULATES THE WEEK. NOTHING IS POSTED HERE.**
       This step used to end by POSTing `/weeks/{id}/calculate` directly —
       and that was the bug, not a shortcut. Production, 2026-12-19: week 44
       was uploaded by hand and sat at `status='imported'` with no results,
       dues reading $0.00, because NO CONTROL ON ANY SCREEN CALLED THAT
       ENDPOINT. Its only callers were this line and one e2e spec.

       So the walk was green and the product was broken, by the same fact:
       the walk reached the calculated state through a door Susan does not
       have. James's rule, 2026-12-19: *"a walk reaches every state only
       through controls a person has."*

       The week now calculates as part of the upload, and the screen says so.
       That sentence IS the assertion. */
    await expect(page.getByTestId("week-recalc-done")).toBeVisible({
      timeout: 120_000 })
    const figures = await page.getByTestId("week-recalc-done").textContent()
    console.log(`[walk] after the upload, with no further click: ${figures?.trim()}`)
  })

  test("the Focus shows the comparison, and says only what the server said", async ({
    page,
  }) => {
    await signIn(page, SUSAN)
    await page.goto(`/home?focus=weekly-payroll&week_end=${WEEK_END}`)
    // ⚠️ The register comparison moved onto the CHECKS step on 2026-12-23,
    // with the week table and approval it belongs beside. Pressed, not
    // assumed — that press is part of what this walk proves.
    await step(page, "checks")

    const section = page.getByTestId("register-match")
    await expect(section).toBeVisible({ timeout: 60_000 })
    // ⚠️ **SCROLLED, AND THE FIRST RUN IS WHY.** Playwright's `toBeVisible` is
    // a DOM property, not a viewport one — the section passed it while sitting
    // well below the fold, and `match-03` showed the top of the Focus with
    // none of the comparison on it. A screenshot nobody can read the subject
    // in is the walk reporting green on an instrument that photographed the
    // wrong thing.
    await page.getByTestId("register-match-sentence").scrollIntoViewIfNeeded()
    await shotFull(page, "match-03-a-workbook-week")

    const weekId = sql(py(
      "r = db.execute(text(\"SELECT id FROM payroll_weeks WHERE tenant_id=:c \"\n"
      + "    \"AND week_end_date='2026-10-31'\"), {'c': C}).first()\n"
      + "print(r[0] if r else '')"))
    const served = await (await page.request.get(
      `${API}/api/v1/payroll-reports/weeks/${weekId}/register-match`,
      { headers: { Authorization: `Bearer ${await tokenOf(page)}`,
                   "X-Company-Slug": SLUG } },
    )).json()

    // ⚠️ **A COMPARISON HAPPENED.** `imported` false, or a matched count of
    // zero, is what a week whose register never joined looks like — which is
    // the state this walk is here to rule out. No figure is printed.
    expect(served.imported).toBe(true)
    expect(served.matched).toBeGreaterThan(0)
    console.log(
      `[walk] ${served.mode}: ${served.matched} of ${served.compared} match, `
      + `${served.differing.length} differ, `
      + `${served.incomparable.length} not comparable`,
    )

    // ── the goldens, on the real data ───────────────────────────────────────
    // ⚠️ **THE FIGURES ARE JAMES'S AND THEY WERE DERIVED OUTSIDE THIS CODE.**
    // $178.43 is week 44's members-only total; $194.48 is the spec's
    // correct-rates golden from before the engine existed. Asserting them
    // here is the only place either meets the real register, the real hours
    // and the real roster at once.
    const detail = await (await page.request.get(
      `${API}/api/v1/payroll-reports/weeks/${weekId}/reports/weekly_dues_detail`,
      { headers: { Authorization: `Bearer ${await tokenOf(page)}`,
                   "X-Company-Slug": SLUG } },
    )).json()
    console.log(`[walk] members-only total $${detail.totals.dues} across `
      + `${detail.totals.row_count} rows`)
    expect(detail.totals.dues).toBe("178.43")
    expect(detail.totals.row_count).toBe(11)

    // ⚠️ **AND THE PEOPLE WHO OWE NOTHING ARE COUNTED, NOT VANISHED.** A
    // report that silently went from 17 rows to 11 is the same failure as one
    // that silently included six people who owe nothing.
    const focus = await (await page.request.get(
      `${API}/api/v1/payroll-reports/weeks/${weekId}/focus`,
      { headers: { Authorization: `Bearer ${await tokenOf(page)}`,
                   "X-Company-Slug": SLUG } },
    )).json()
    console.log(`[walk] ${focus.dues.no_dues.length} of `
      + `${focus.dues.on_the_week} on the week owe no dues`)
    expect(focus.dues.no_dues.length).toBeGreaterThan(0)
    expect(focus.dues.on_the_week).toBe(
      detail.totals.row_count + focus.dues.no_dues.length)
    // ⚠️ The approve step — on CHECKS since 2026-12-23.
    await step(page, "checks")
    await expect(page.getByTestId("owes-no-dues")).toContainText(
      "not on the roster as a union member")

    // ── a workbook week is information ──────────────────────────────────────
    // ⚠️ The week is unanswered, which READS as the workbook. The real weeks
    // Susan has run so far are all this.
    expect(served.dues_source).toBe("workbook")
    expect(served.dues_source_answered).toBe(false)
    expect(served.mode).toBe("information")
    expect(served.answers).toEqual([])
    expect(served.group).toBeNull()
    await expect(page.getByTestId("register-match-sentence")).toContainText(
      "Payentry deducted the workbook's figures",
    )
    await expect(page.getByTestId("register-match-group")).toHaveCount(0)
    expect(await page.getByTestId(/^register-group-answer-/).count()).toBe(0)
    expect(await page.getByTestId(/^register-answer-/).count()).toBe(0)

    // ── and the screen says what the server said ────────────────────────────
    const rows = await page.getByTestId(/^register-difference-/).all()
    expect(rows).toHaveLength(served.differing.length)
    for (const d of served.differing) {
      const row = page.getByTestId(`register-difference-${d.emp_id}`)
      await expect(row).toBeVisible()
      await expect(row).toContainText(d.difference)
      // ⚠️ The cause is DECLARED on a workbook week — it comes from the week's
      // own answer, not from a recompute — so the row states it flatly.
      expect(d.cause).toBeTruthy()
      await expect(row).toContainText(d.cause)
      await expect(row).not.toContainText("Most likely")
    }

    // ── the gaps, each with the reason that is actually true of it ──────────
    for (const g of served.incomparable) {
      await expect(page.getByTestId(`register-gap-${g.emp_id}`)).toBeVisible()
      await expect(
        page.getByTestId(`register-gap-reason-${g.reason}`),
      ).toBeVisible()
    }
    // ⚠️ **THE FINDING FROM THE FIRST RUN, AND WHERE IT WENT.** Six of the
    // seven gaps were people not in the union, reported here as members the
    // register had failed to deduct from. They now have no dues row at all,
    // so they are not in this comparison's population — and the fact has
    // moved to the week's own denominator, where it belongs. Asserted in both
    // directions, because "gone from here" and "said over there" are
    // different claims and only the pair rules out a silent drop.
    expect(served.incomparable.filter(
      (g: { reason: string }) => g.reason === "not_a_union_member")).toEqual([])
    const nonMembers = focus.dues.no_dues.filter(
      (n: { reason: string }) => n.reason === "not_a_union_member")
    expect(nonMembers.length).toBeGreaterThan(0)
    console.log(`[walk] ${nonMembers.length} non-members, now excluded from `
      + `dues rather than reported as unmatched`)
    await page.getByTestId(/^register-gap-reason-/).last().scrollIntoViewIfNeeded()
    await shotFull(page, "match-04-the-tail-and-the-gaps")
  })

  test("entering Stevenson's hours lands on the spec's correct-rates golden", async ({
    page,
  }) => {
    // ⚠️ **THE SECOND GOLDEN, AND IT CLOSES THE LAST GAP.** One union member
    // paid dues on the register and has no week line, because the Employee
    // Hours export does not list him — the Stevenson shape, which is the
    // finding this whole arc started from. Entering his 40 REG + 2 OT brings
    // the week to $194.48, which is the spec's correct-rates figure derived
    // before the engine existed, and leaves the comparison with the pennies
    // and nothing else.
    //
    // The line is written directly rather than through the hours upload
    // because the real export does not contain him — that is the point.
    const weekId = sql(py(
      "r = db.execute(text(\"SELECT id FROM payroll_weeks WHERE tenant_id=:c \"\n"
      + "    \"AND week_end_date='2026-10-31'\"), {'c': C}).first()\n"
      + "print(r[0] if r else '')"))

    const before = sql(py(
      "import json\n"
      + "from app.models.payroll_report import PayrollWeek\n"
      + "from app.services.payroll import register_match\n"
      + `w = db.get(PayrollWeek, ${JSON.stringify(weekId)})\n`
      + "m = register_match.build(db, w)\n"
      + "print(json.dumps({'gaps': [g['emp_id'] for g in m['incomparable']]}))"))
    const missing = JSON.parse(before).gaps
    console.log(`[walk] gaps before entering his hours: ${missing.join(", ")}`)
    expect(missing).toHaveLength(1)

    console.log(`[walk] entered 40 REG + 2 OT: ${sql(py(
      "import uuid\n"
      + "from decimal import Decimal as D\n"
      + "from app.models.payroll_report import PayrollReportEmployee, PayrollWeek, PayrollWeekLine\n"
      + "from app.services.payroll import service\n"
      + `w = db.get(PayrollWeek, ${JSON.stringify(weekId)})\n`
      + `e = db.query(PayrollReportEmployee).filter(\n`
      + "    PayrollReportEmployee.tenant_id==C,\n"
      + `    PayrollReportEmployee.payentry_file_number==${JSON.stringify(missing[0])}).first()\n`
      + "db.add(PayrollWeekLine(id=str(uuid.uuid4()), week_id=w.id,\n"
      + "    employee_id=e.id, reg_hrs=D('40'), ot_hrs=D('2')))\n"
      + "db.flush()\n"
      + "service.calculate_week(db, w, persist=True)\n"
      + "db.commit()\n"
      + "print(e.payentry_file_number)"))}`)

    await signIn(page, SUSAN)
    await page.goto(`/home?focus=weekly-payroll&week_end=${WEEK_END}`)
    // ⚠️ On the CHECKS step since 2026-12-23.
    await step(page, "checks")
    await expect(page.getByTestId("register-match")).toBeVisible({
      timeout: 60_000,
    })

    const detail = await (await page.request.get(
      `${API}/api/v1/payroll-reports/weeks/${weekId}/reports/weekly_dues_detail`,
      { headers: { Authorization: `Bearer ${await tokenOf(page)}`,
                   "X-Company-Slug": SLUG } },
    )).json()
    console.log(`[walk] after: $${detail.totals.dues} across `
      + `${detail.totals.row_count} rows`)
    expect(detail.totals.dues).toBe("194.48")
    expect(detail.totals.row_count).toBe(12)

    // ⚠️ **"THE PENNIES PLUS NOTHING ELSE"** — James's own test of the fix.
    const served = await (await page.request.get(
      `${API}/api/v1/payroll-reports/weeks/${weekId}/register-match`,
      { headers: { Authorization: `Bearer ${await tokenOf(page)}`,
                   "X-Company-Slug": SLUG } },
    )).json()
    expect(served.incomparable).toEqual([])
    expect(served.sentence).toBe(
      "Payentry deducted the workbook's figures. 8 members differ by "
      + "1\u201316\u00a2 ($0.55 total).")
    await page.getByTestId("register-match-sentence").scrollIntoViewIfNeeded()
    await shotFull(page, "match-06-the-pennies-and-nothing-else")
  })

  test("the union member pane records a probation end, and dues then start on their own", async ({
    page,
  }) => {
    // ⚠️ **THE ENTRANCE `r249` SHIPPED WITHOUT, WALKED.** James, about Patrick
    // Davis: *"open his union member pane and set his probation end date. Then
    // dues and the $10 initiation start on their own the week after it ends,
    // instead of someone having to remember."* There was no such pane and no
    // route behind one — the columns were added for a rule that charges dues
    // and nothing could fill them, and card 3 could not either, because it
    // marks a union member from a dues deduction and his dues have not
    // started.
    //
    // This walks the whole claim on the real week: open a non-member's pane,
    // record membership and a probation end, and read back that the week
    // still owes nothing and the week after owes dues.
    const target = sql(py(
      "from app.models.payroll_report import PayrollReportEmployee as E\n"
      + "e = db.query(E).filter(E.tenant_id==C, E.is_union_member==False)\\\n"
      + "    .order_by(E.payentry_file_number).first()\n"
      + "print(f'{e.id}|{e.payentry_file_number}')"))
    const [employeeId, fileNumber] = target.split("|")
    console.log(`[walk] a non-member to record: #${fileNumber}`)

    await signIn(page, SUSAN)
    const token = `Bearer ${await tokenOf(page)}`
    const headers = { Authorization: token, "X-Company-Slug": SLUG }

    // ⚠️ Read first, so the walk knows the starting state rather than
    // assuming it — the roster is built from a real register.
    const before = await (await page.request.get(
      `${API}/api/v1/payroll-reports/employees/${employeeId}/union`,
      { headers })).json()
    expect(before.is_union_member).toBe(false)
    expect(before.probation_end_date).toBeNull()

    /* ⚠️ **RECORDED THROUGH THE CONTROL, NOT BY PUTTING TO THE ENDPOINT.**
       This step used to PUT `/employees/{id}/union` directly. That hid the
       defect the same day's investigation found: the only screen carrying
       this control opened from the week table, which lists people with hours
       THIS week — so for a person with no hours, which is most of the people
       whose membership needs recording, there was no way to reach it.

       The person pane owns it now and needs no week, which is why the walk
       can get there by URL with nothing uploaded. */
    await page.goto(`/payroll/people/${employeeId}`)
    await expect(page.getByTestId("person-pane")).toBeVisible({ timeout: 20_000 })
    const named = await page.getByTestId("person-name").textContent()
    console.log(`[walk] opened the person directly: ${named?.trim()}`)

    /* ⚠️ **THE TOGGLES SAVE IMMEDIATELY; ONLY THE DATES NEED `union-save`,
       AND IT APPEARS ONLY WHILE A DATE IS DIRTY.** The first ordering filled
       the date, then clicked the fee toggle — whose save re-read the record
       and reset the draft, so the date was no longer dirty and the save
       button was gone. Toggles first, date last. */
    await expect(page.getByTestId("union-row")).toBeVisible({ timeout: 20_000 })
    await page.getByTestId("union-toggle").click()
    await page.getByTestId("union-fee-toggle").click()
    await page.getByTestId("union-probation_end_date").fill("2026-12-18")
    await page.getByTestId("union-save").click()
    await expect(page.getByTestId("union-row-said")).toBeVisible({
      timeout: 20_000 })
    console.log(`[walk] recorded: `
      + `${(await page.getByTestId("union-row-said").textContent())?.trim()}`)

    try {
      // ⚠️ **AND THE RULE THEN DOES IT ON ITS OWN.** Probation ends Friday
      // 2026-12-18, inside the week ending Saturday 2026-12-19 — so that week
      // owes nothing, and the week after owes dues.
      const verdicts = JSON.parse(sql(py(
        "import json\n"
        + "from datetime import date\n"
        + "from app.models.payroll_report import PayrollReportEmployee\n"
        + "from app.services.payroll.dues_eligibility import dues_eligibility\n"
        + `e = db.get(PayrollReportEmployee, ${JSON.stringify(employeeId)})\n`
        + "db.refresh(e)\n"
        + "print(json.dumps({\n"
        + "  'during': dues_eligibility(e, date(2026,12,19)).reason,\n"
        + "  'after': dues_eligibility(e, date(2026,12,26)).eligible,\n"
        + "}))")))
      console.log(`[walk] week ending 12-19: ${verdicts.during}; `
        + `week ending 12-26 owes dues: ${verdicts.after}`)
      expect(verdicts.during).toBe("still_on_probation")
      expect(verdicts.after).toBe(true)

      // ⚠️ **AND THE PANE SHOWS IT, WHERE JAMES SAID TO LOOK.** Reached the
      // way Susan reaches it: the week table, then the person's name. The
      // first version of this step clicked the dues chip and screenshotted
      // the Focus — the pane was never on screen, and only reading the image
      // said so.
      // ⚠️ **FROM THE "owes no dues" LINE, NOT THE WEEK TABLE, AND WALKING IT
      // IS WHAT FOUND THAT.** The first version clicked `week-row-14` and
      // timed out after fifteen seconds: a non-member has no dues row, so he
      // is absent from the week table — which is where every other route to a
      // member pane starts. His name on the approve step is the only entrance
      // he has, and it did not exist until this walk asked for it.
      await page.goto(`/home?focus=weekly-payroll&week_end=${WEEK_END}`)
      // ⚠️ The approve step — on CHECKS since 2026-12-23.
      await step(page, "checks")
      await expect(page.getByTestId("owes-no-dues")).toBeVisible({
        timeout: 60_000,
      })
      await page.getByTestId(`no-dues-${fileNumber}`).click()
      const row = page.getByTestId("union-row")
      await expect(row).toBeVisible({ timeout: 20_000 })
      // ⚠️ **THE DATE IS AN INPUT VALUE, NOT TEXT.** A `toContainText` on the
      // row cannot see it — `textContent` skips form values — and the failure
      // read as "the pane did not load" when the pane had loaded and was
      // showing the date. Assert the control, not the prose around it.
      await expect(row.getByTestId("union-probation_end_date"))
        .toHaveValue("2026-12-18")
      await expect(row).toContainText("Yes — change to no")
      await row.scrollIntoViewIfNeeded()
      await shotFull(page, "match-07-the-union-member-pane")
    } finally {
      // ⚠️ Put the roster back: this walk's tenant is re-seeded between runs,
      // but a walk that leaves a person a union member changes what the
      // comparison above reports on a re-run inside one seeding.
      sql(py(
        "from app.models.payroll_report import PayrollReportEmployee\n"
        + `e = db.get(PayrollReportEmployee, ${JSON.stringify(employeeId)})\n`
        + "e.is_union_member = False\n"
        + "e.probation_end_date = None\n"
        + "e.initiation_fee_due = False\n"
        + "db.commit()\n"
        + "print('restored')"))
    }
  })

  test("the input sheet matches the workbook's Input tab, line by line", async ({
    page,
  }) => {
    // ⚠️ **THE WORKBOOK IS READ IN PLACE AND NEVER COPIED INTO THE TREE.** It
    // is a real payroll file: real names, real pay, real commission. This step
    // compares against it and prints only counts and the CLASS of each
    // difference — never a name, never a figure.
    test.skip(WORKBOOK === "",
      "PW_WORKBOOK must point at Payroll 2026 INPUT.xlsx, outside the repo")

    const weekId = sql(py(
      "r = db.execute(text(\"SELECT id FROM payroll_weeks WHERE tenant_id=:c \"\n"
      + "    \"AND week_end_date='2026-10-31'\"), {'c': C}).first()\n"
      + "print(r[0] if r else '')"))

    // Reilley's commission, which only Susan can know.
    const emp = sql(py(
      "from app.models.payroll_report import PayrollCheck, PayrollCheckLine\n"
      + "r = db.execute(text(\"SELECT DISTINCT c.emp_id FROM payroll_checks c \"\n"
      + "    \"JOIN payroll_check_lines l ON l.check_id=c.id WHERE \"\n"
      + "    \"c.tenant_id=:c AND l.kind='earning' AND l.code='Sal' \"\n"
      + "    \"AND c.check_date='2026-11-05' ORDER BY c.emp_id LIMIT 1\"),\n"
      + "    {'c': C}).first()\n"
      + "print(r[0] if r else '')"))
    expect(emp).not.toBe("")

    await signIn(page, SUSAN)
    const headers = { Authorization: `Bearer ${await tokenOf(page)}`,
                      "X-Company-Slug": SLUG }
    /* ⚠️ **TYPED ON THE SHEET, NOT POSTED.** `/weeks/{id}/misc` has a control
       — the `misc $` button on the input sheet — so the walk uses it. A walk
       that posts what a person types is a walk that would stay green if the
       button stopped working. */
    await page.goto(`/home?focus=weekly-payroll&week_end=${WEEK_END}`)
    await page.getByTestId("open-dues-pane").click()
    await expect(page.getByTestId("input-sheet")).toBeVisible({ timeout: 20_000 })
    await page.getByTestId(`input-misc-${emp}`).click()
    await page.getByTestId("input-misc-amount").fill("3500.00")
    await page.getByTestId("input-misc-note").fill("Commission")
    await page.getByTestId("input-misc-save").click()
    /* ⚠️ **WAIT FOR THE SHEET TO SHOW IT, OR THE PYTHON BELOW READS THE
       DATABASE MID-WRITE.** The direct POST this replaced was awaited and its
       201 was the signal; a button click is not. The first run after the
       change read `misc_total = 0.00` — a real race, and one that would have
       been intermittent rather than reliably red if the click had been a
       touch faster. */
    /* ⚠️ **WAIT FOR EITHER OUTCOME, AND REPORT WHICHEVER ARRIVES.** Checking
       the failure slot once, immediately after the click, reads it before
       React has rendered anything into it — so a refused save looked like a
       silent one and the walk spent twenty seconds waiting for a total that
       was never coming, then said only "expected 3500". */
    const outcome = await Promise.race([
      page.getByTestId("input-sheet-totals")
        .filter({ hasText: "3500" }).first()
        .waitFor({ timeout: 25_000 }).then(() => "recorded"),
      page.getByTestId("input-sheet-failed").first()
        .waitFor({ timeout: 25_000 })
        .then(async () => `refused: ${(await page.getByTestId(
          "input-sheet-failed").textContent())?.trim()}`),
    ])
    console.log(`[walk] the misc entry was ${outcome}`)
    expect(outcome).toBe("recorded")

    // ── the comparison, in Python, against the real file ──────────────────
    const verdict = JSON.parse(sql(py(
      "import json, os, re\n"
      + "import openpyxl\n"
      + "from datetime import date\n"
      + "from decimal import Decimal as D\n"
      + "from app.models.payroll_report import PayrollWeek\n"
      + "from app.services.payroll import input_sheet\n"
      + `wb = openpyxl.load_workbook(os.path.expanduser(${JSON.stringify(WORKBOOK)}), data_only=True)\n`
      + "ws = wb['Input']\n"
      + "book = []\n"
      + "for r in range(4, 31):\n"
      + "    n = ws.cell(r, 3).value\n"
      + "    if not n: continue\n"
      + "    book.append({'name': str(n).strip().upper(),\n"
      + "                 'dept': str(ws.cell(r,1).value or ''),\n"
      + "                 'reg': ws.cell(r,4).value, 'ot': ws.cell(r,6).value or 0,\n"
      + "                 'dues': ws.cell(r,17).value or 0})\n"
      + "w = db.query(PayrollWeek).filter(PayrollWeek.tenant_id==C,\n"
      + "    PayrollWeek.week_end_date==date(2026,10,31)).first()\n"
      + "s = input_sheet.build(db, w)\n"
      + "mine = [x for x in s['rows'] if x['dept'] != 'PRECAST']\n"
      + "out = {'book_rows': len(book), 'sheet_rows': len(mine),\n"
      // ⚠️ PRECAST is this walk tenant's four seeded people, not a real
      // Sunnycrest department. Filtered here rather than asserted around, so
      // the order below is a claim about the product.
      + "       'dept_order': [g['dept'] for g in s['groups']\n"
      + "                      if g['dept'] != 'PRECAST'],\n"
      + "       'no_dept': len(s['unplaced']),\n"
      + "       'unplaced': s['unplaced'],\n"
      + "       'week_number': s['week_number'],\n"
      + "       'misc_total': s['totals']['misc_amt'],\n"
      + "       'book_misc': ws.cell(31,13).value,\n"
      + "       'book_reg': str(ws.cell(31,4).value),\n"
      + "       'book_dues': str(ws.cell(31,17).value),\n"
      + "       'dues_total': s['totals']['union_dues']}\n"
      + "print(json.dumps(out))")))

    console.log(`[walk] workbook rows ${verdict.book_rows}, sheet rows `
      + `${verdict.sheet_rows}; ${verdict.no_dept} without a department`)
    console.log(`[walk] departments in order: ${verdict.dept_order.join(", ")}`)
    // ⚠️ **EVERYONE IS PLACED NOW** — the department comes off the register's
    // own running section header since r251, so somebody with no hours this
    // week still has one. Before the ruling, seven of twenty-five had none;
    // the one that can remain is the new hire the register has never paid.
    expect(verdict.no_dept).toBeLessThanOrEqual(1)
    // ⚠️ **AND EACH ONE CARRIES A REASON THE SERVER WORKED OUT.** The page
    // used to pair this count with a hardcoded sentence — "the roster does
    // not carry a department for anybody yet" — which was true before r251
    // and went on printing underneath a sheet showing seven departments.
    for (const u of verdict.unplaced) {
      expect(u.reason).toMatch(/register|check/)
      expect(u.display_name).toBeTruthy()
    }
    console.log(`[walk] misc total ${verdict.misc_total} `
      + `(workbook ${verdict.book_misc})`)

    // ⚠️ **THE DEPARTMENT ORDER IS THE WORKBOOK'S, NOT NUMERIC** — 201 between
    // 101 and 103, 111 last. The real roster only reaches a subset each week,
    // so this asserts the ORDER of what it did reach rather than a fixed list.
    const order = ["101", "201", "103", "106", "107", "108", "111"]
    // Only the departments the workbook lists — a new one is real and sorts
    // after them, which is a different claim and not this one's.
    const known = verdict.dept_order.filter((d: string) => order.includes(d))
    expect(known).toEqual(
      [...known].sort((a: string, b: string) =>
        order.indexOf(a) - order.indexOf(b)))
    expect(verdict.dept_order[verdict.dept_order.length - 1]).toBe("not recorded")

    // Susan's typed commission lands on the sheet and in its total, and it is
    // the workbook's own figure.
    expect(verdict.misc_total).toBe("3500.00")
    expect(String(verdict.book_misc)).toBe("3500")

    // ⚠️ **THE DUES TOTAL IS BRIDGEABLE'S, AND IT IS NOT THE WORKBOOK'S.**
    // $194.48 against $193.93: the correct overtime rates, plus Stevenson,
    // less the pennies. That difference is the point of the week, not a
    // failure of this comparison.
    expect(verdict.dues_total).toBe("194.48")
    expect(verdict.book_dues).toBe("193.93")

    await page.goto(`/home?focus=weekly-payroll&week_end=${WEEK_END}`)
    await expect(page.getByTestId("open-dues-pane")).toBeVisible({
      timeout: 60_000,
    })
    await page.getByTestId("open-dues-pane").click()
    const sheet = page.getByTestId("input-sheet")
    await expect(sheet).toBeVisible({ timeout: 20_000 })
    await sheet.scrollIntoViewIfNeeded()

    // ⚠️ **READ ON THE PAGE, NOT ONLY IN THE PAYLOAD.** The sentence that
    // expired was a literal in the component; a server field nothing renders
    // would have been the same defect wearing a different hat.
    if (verdict.unplaced.length > 0) {
      const note = page.getByTestId("input-no-dept")
      await expect(note).toContainText(verdict.unplaced[0].display_name)
      await expect(note).toContainText(verdict.unplaced[0].reason)
      await expect(note).not.toContainText("for anybody yet")
    } else {
      await expect(page.getByTestId("input-no-dept")).toHaveCount(0)
    }

    // ⚠️ Each sheet names itself. The pane above them names neither.
    await expect(page.getByTestId("input-sheet-heading")).toHaveText(
      `Week ${verdict.week_number} payroll input`)
    await expect(page.getByTestId("weekly-dues-heading")).toHaveText(
      `Week ${verdict.week_number} dues`)
    await shotFull(page, "match-08-the-input-sheet")

    sql(py("db.execute(text(\"DELETE FROM payroll_week_misc WHERE "
           + "tenant_id=:c\"), {'c': C})\ndb.commit()\nprint('cleared')"))
  })

  test("both sheets print whole — every column on the paper, no blank pages", async ({
    page,
  }) => {
    // ⚠️ **THE DEFECT THIS ASSERTS WAS FOUND BY MEASURING A PRINTOUT, NOT BY
    // ANY TEST.** `.dues-sheet.printing` was `position: absolute; width:
    // 100%`, which resolves against the nearest POSITIONED ancestor — the
    // pane. The pane gave 378px to a table needing 596px, so six of the input
    // sheet's thirteen columns and four of the dues sheet's eleven were
    // painted past the page edge and clipped. **UNION DUES $ and DUES were
    // among them**: a dues report with no dues column.
    //
    // ⚠️ **AND NOTHING ON SCREEN OR IN A WALK COULD HAVE SHOWN IT.** jsdom has
    // no print dialog, Playwright renders none, and every component test
    // asserts the DOM, which was correct the whole time. The only instrument
    // that sees this is a real PDF, so this test makes one and reads it.
    //
    // ⚠️ **IT READS FIGURES, NOT HEADERS, AND TWO FALSE ALARMS FORCED THAT.**
    // Headers wrap on paper and pdfplumber reads a wrapped header row across
    // its lines, so "FILE #" arrives as "FILE" then "#" and never appears
    // contiguously. Both earlier checks reported columns missing that were
    // plainly on the page. The right-most column's FIGURES are what Susan and
    // Tom read, and they are unambiguous.
    await signIn(page, SUSAN)
    await page.goto(`/home?focus=weekly-payroll&week_end=${WEEK_END}`)
    await page.getByTestId("open-dues-pane").click()
    await expect(page.getByTestId("input-sheet")).toBeVisible({
      timeout: 20_000,
    })

    for (const [testid, orientation, wide] of [
      // ⚠️ Thirteen columns do not fit portrait and this is measured, not
      // assumed: printed portrait, the real week loses VAC $, VAC HRS and
      // UNION DUES $ off the right edge.
      ["input-sheet", "landscape", true],
      // ⚠️ Eleven columns DO fit portrait at 9pt — James's rule, and the
      // answer came from reading the PDF rather than from a width sum.
      ["weekly-dues-sheet", "portrait", false],
    ] as const) {
      // ⚠️ **PUTS THE PAGE IN THE STATE `printOnly` PUTS IT IN, BECAUSE THE
      // REAL BUTTON OPENS A DIALOG THAT BLOCKS.** The division is deliberate
      // and each half is asserted where it can be: that `printOnly` marks the
      // sheet, marks every ancestor and injects the `@page` rule is asserted
      // in `input-sheet.test.tsx`, which can observe them mid-dialog. What
      // only a real PDF can show — that the CSS keyed on those marks puts
      // every column on the paper — is asserted here.
      await page.evaluate(([id, o, ancestorClass]) => {
        document
          .querySelectorAll(`.dues-sheet, .${ancestorClass}`)
          .forEach((e) => e.classList.remove("printing", ancestorClass))
        document.getElementById("payroll-print-page")?.remove()
        const el = document.querySelector(`[data-testid="${id}"]`)
        const sheet = (el?.closest(".dues-sheet") ?? el) as HTMLElement | null
        sheet?.classList.add("printing")
        for (let a = sheet?.parentElement; a && a !== document.documentElement;
             a = a.parentElement) {
          a.classList.add(ancestorClass)
        }
        const style = document.createElement("style")
        style.id = "payroll-print-page"
        style.textContent =
          `@media print { @page { size: ${o}; margin: 12mm; } }`
        document.head.appendChild(style)
      }, [testid, orientation, ANCESTOR_CLASS] as [string, string, string])

      // ⚠️ ABSOLUTE. `page.pdf` writes relative to the frontend; `py()` runs
      // with the backend as its working directory, so a relative path is two
      // different files and the reader finds nothing.
      const pdf = `${process.cwd()}/tests/local/output/print-${testid}.pdf`
      await page.pdf({ path: pdf, printBackground: true,
                       preferCSSPageSize: true })

      const verdict = JSON.parse(py(
        "import json, logging\n"
        + "logging.disable(logging.WARNING)\n"
        + "import pdfplumber\n"
        + `with pdfplumber.open(${JSON.stringify(pdf)}) as f:\n`
        + "    pages = [(p.extract_text() or '').strip() for p in f.pages]\n"
        + "    w, h = f.pages[0].width, f.pages[0].height\n"
        + "whole = ' '.join(pages)\n"
        + "print(json.dumps({'pages': len(pages),\n"
        + "    'blank': sum(1 for t in pages if not t),\n"
        + "    'landscape': w > h,\n"
        + "    'has_dues_total': '194.48' in whole,\n"
        + "    'row_pages': sum(1 for t in pages if 'Walk' in t)}))"))

      console.log(`[walk] ${testid} printed ${orientation}: `
        + `${verdict.pages} page(s), ${verdict.blank} blank, `
        + `dues total on the paper: ${verdict.has_dues_total}`)

      expect(verdict.landscape).toBe(wide)
      // ⚠️ **NO BLANK PAGES.** `visibility: hidden` leaves every hidden
      // element its full box, so the rest of the Focus went on occupying the
      // document's height: the first real PDF of this sheet was SEVEN pages,
      // five of them empty. Susan takes those off the tray.
      expect(verdict.blank).toBe(0)
      expect(verdict.pages).toBeGreaterThan(0)
      expect(verdict.row_pages).toBeGreaterThan(0)
      // ⚠️ The week's dues total is the LAST column of both sheets. If it is
      // on the paper, the right-hand edge of the table is on the paper.
      expect(verdict.has_dues_total).toBe(true)
    }

    // ⚠️ **LANDSCAPE IS JAMES'S RULING, NOT A MEASURED NECESSITY, AND AN
    // ASSERTION HERE WAS WRITTEN AND THEN WITHDRAWN.** It claimed portrait
    // must still lose the right-hand columns. It does not: once the figures
    // take only the width they need and the name column absorbs the slack,
    // thirteen columns fit portrait too — on THIS tenant, whose names are
    // "Walk 1". Real names are far longer and would take that slack back, so
    // the assertion was measuring the fixture's names rather than the
    // product. Landscape is the ruling; `verdict.landscape` above is what
    // holds it. See `InputSheet` for where the orientation is chosen.

    await page.evaluate((ancestorClass) => {
      document
        .querySelectorAll(`.dues-sheet, .${ancestorClass}`)
        .forEach((e) => e.classList.remove("printing", ancestorClass))
      document.getElementById("payroll-print-page")?.remove()
    }, ANCESTOR_CLASS)
  })

  test("the weekly 40 with paid time catches Sanchez, with the fix worked out", async ({
    page,
  }) => {
    // ⚠️ **THE RULING OF 2026-12-16, ON THE REAL WEEK.** James: *"He worked 34
    // hours and took 8 sick, 42 paid in all… paid time counted toward the 40,
    // which is what the registers showed across the year. Payentry's time
    // system doesn't apply that, so Sue fixes it by hand. Bridgeable should
    // catch it as a question in the week, with the fix worked out."*
    //
    // ⚠️ `overtime_rules.check_overtime_split` had NO production caller: the
    // rule was written on 2026-11-10, is correct, and had never once been run
    // against a real week, so this disagreement went to the accountant's hand
    // instead of to the Focus.
    await signIn(page, SUSAN)
    await page.goto(`/home?focus=weekly-payroll&week_end=${WEEK_END}`)
    await step(page, "checks")
    await expect(page.getByTestId("payentry-checklist")).toBeVisible({
      timeout: 60_000,
    })

    const weekId = sql(py(
      "r = db.execute(text(\"SELECT id FROM payroll_weeks WHERE tenant_id=:c \"\n"
      + "    \"AND week_end_date='2026-10-31'\"), {'c': C}).first()\n"
      + "print(r[0] if r else '')"))
    const served = await (await page.request.get(
      `${API}/api/v1/payroll-reports/weeks/${weekId}/focus`,
      { headers: { Authorization: `Bearer ${await tokenOf(page)}`,
                   "X-Company-Slug": SLUG } })).json()

    const ot = served.findings.filter(
      (f: { code: string }) => f.code === "weekly_overtime_short")
    console.log(`[walk] ${ot.length} weekly-overtime finding(s) on week 44`)
    // ⚠️ EXACTLY ONE on the real week — the rule change adds a question, not
    // noise. Twenty-five people on the export and one disagreement.
    expect(ot).toHaveLength(1)
    expect(ot[0].message).toContain("34 worked + 8 sick = 42 paid in all")
    expect(ot[0].message).toContain("2 hours should be overtime")
    expect(ot[0].message).not.toContain("4E+1")

    const proposed = served.payentry_checklist.filter(
      (i: { kind?: string }) => i.kind === "weekly_overtime_short")
    expect(proposed).toHaveLength(1)
    // The workbook's own figures: 32 REG + 2 OT + 8 sick.
    expect(proposed[0].proposal.after).toEqual({ reg_hrs: "32", ot_hrs: "2" })
    console.log(`[walk] proposed: ${proposed[0].title}`)

    const item = page.getByTestId("payentry-checklist-item").filter({
      hasText: "Move 2 hours from REG to OT",
    })
    await expect(item).toBeVisible()
    await item.scrollIntoViewIfNeeded()
    await shotFull(page, "match-09-the-weekly-overtime-question")
  })

  test("the two 0.50s are the missing Friday lunch", async () => {
    // ⚠️ **CONFIRMED, WHICH IS WHAT JAMES ASKED FOR.** Levine and McAuliffe
    // are each exactly 0.50 of overtime above the workbook, both in dept 108,
    // and both have a 9.50-hour Friday with no `-0.50` line. Asserted against
    // the REAL export rather than a fixture, because the claim is about what
    // that file contains.
    const verdict = JSON.parse(sql(py(
      "import json, os, pathlib, pdfplumber\n"
      + "from decimal import Decimal as D\n"
      + "from app.services.payroll.hours_parser import parse_employee_hours\n"
      + "from app.services.payroll.overtime_rules import (\n"
      + "    AUTO_LUNCH_HOURS, WEEKLY_OT_THRESHOLD, check_auto_lunch)\n"
      + `with pdfplumber.open(pathlib.Path(os.path.expanduser(${JSON.stringify(HOURS_PDF)}))) as f:\n`
      + "    r = parse_employee_hours(f)\n"
      + "lunches = check_auto_lunch(r)\n"
      + "out = {'lunches': [[x.emp_id, str(x.on_date)] for x in lunches],\n"
      + "       'after': {}}\n"
      + "for emp in ('21', '31'):\n"
      + "    ls = [l for l in r.lines if l.emp_id == emp]\n"
      + "    worked = sum((l.hours for l in ls if l.pay_type in ('REG','OT1')), D(0))\n"
      + "    n = len([x for x in lunches if x.emp_id == emp])\n"
      + "    after = worked + AUTO_LUNCH_HOURS * n\n"
      + "    out['after'][emp] = [str(sum((l.hours for l in ls if l.pay_type=='OT1'), D(0))),\n"
      + "                         str(max(D(0), after - WEEKLY_OT_THRESHOLD))]\n"
      + "print(json.dumps(out))")))

    console.log(`[walk] ${verdict.lunches.length} missing-lunch finding(s)`)
    expect(verdict.lunches).toHaveLength(2)
    expect(verdict.lunches.every((l: string[]) => l[1] === "2026-10-30")).toBe(true)

    // ⚠️ The workbook's figures, to the cent.
    expect(verdict.after["21"]).toEqual(["5.50", "5.00"])
    expect(verdict.after["31"]).toEqual(["2.47", "1.97"])
    console.log("[walk] with Friday's lunch taken: #21 5.50 -> 5.00, "
      + "#31 2.47 -> 1.97 — the workbook's figures")
  })

  test("answering Bridgeable's list turns every difference into one decision", async ({
    page,
  }) => {
    // ⚠️ **THE SWITCH-OVER, ON REAL DATA.** Written straight to the row rather
    // than through the approve screen because this week is deliberately left
    // unapproved — approval is a one-way lock and the walk above has to be
    // able to re-read it. What the approve screen does with the answer is held
    // by the component tests and by
    // `test_payroll_register_match.py::test_the_answer_is_recorded_when_the_week_is_approved`.
    console.log(`[walk] switched to Bridgeable's list: ${sql(py(
      "n = db.execute(text(\"UPDATE payroll_weeks SET \"\n"
      + "    \"dues_source='bridgeable_list' WHERE tenant_id=:c AND \"\n"
      + "    \"week_end_date='2026-10-31'\"), {'c': C}).rowcount\n"
      + "db.commit()\n"
      + "print(f'{n} week')"))}`)

    try {
      await signIn(page, SUSAN)
      await page.goto(`/home?focus=weekly-payroll&week_end=${WEEK_END}`)
      // ⚠️ On the CHECKS step since 2026-12-23.
      await step(page, "checks")
      await expect(page.getByTestId("register-match")).toBeVisible({
        timeout: 60_000,
      })

      const group = page.getByTestId("register-match-group")
      await group.scrollIntoViewIfNeeded()
      await expect(group).toBeVisible()
      await expect(group).toContainText("don't match what you approved")
      await shotFull(page, "match-05-a-bridgeable-week")

      // One decision for the week, with the three answers on it.
      for (const id of ["catch_up", "payentry_is_right", "ask_hr_one"]) {
        await expect(page.getByTestId(`register-group-answer-${id}`)).toBeVisible()
      }

      // ⚠️ **AND A PER-MEMBER OVERRIDE UNDERNEATH** — "plus per-member override
      // if she wants", James. Keyed on the member, not on the week.
      const first = await page.getByTestId(/^register-difference-/).first()
      const empId = (await first.getAttribute("data-testid"))!
        .replace("register-difference-", "")
      await expect(
        page.getByTestId(`register-answer-${empId}-catch_up`),
      ).toBeVisible()

      // The declared cause is gone: Payentry deducted what she approved.
      await expect(first).toContainText("this is a real difference")
      await expect(first).not.toContainText("typed from the workbook")
    } finally {
      sql(py(
        "db.execute(text(\"UPDATE payroll_weeks SET dues_source=NULL \"\n"
        + "    \"WHERE tenant_id=:c AND week_end_date='2026-10-31'\"), {'c': C})\n"
        + "db.commit()\n"
        + "print('restored')"))
    }
  })
})
