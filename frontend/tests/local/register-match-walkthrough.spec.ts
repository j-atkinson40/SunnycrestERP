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
 * ⚠️ **WHAT THE FIRST GREEN RUN FOUND, 2026-12-15: 3 of 11 match, 8 differ,
 * and NONE of the 8 is explained.** That is not a failure and it is the most
 * useful thing this walk has produced. The attribution looks for the
 * workbook's stale overtime rate in the rate the register PRINTS — and over
 * the whole year register, 0 of the 773 checks printing both a Reg and an OT
 * rate print an OT rate that is anything other than exactly 1.5x the Reg rate.
 * Our own stored rates derive 1.5x too, so the two agree on every real check
 * and the explainer declines, correctly. The workbook's typed rate is in Sue's
 * workbook and nowhere in Bridgeable. `register_match`'s docstring carries the
 * measurement; a reader surprised by `explained: 0` should start there rather
 * than looking for a defect here.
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
 *   uvicorn app.main:app --port 8000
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

    const weekId = sql(py(
      "r = db.execute(text(\"SELECT id FROM payroll_weeks WHERE tenant_id=:c \"\n"
      + "    \"AND week_end_date='2026-10-31'\"), {'c': C}).first()\n"
      + "print(r[0] if r else '')"))
    expect(weekId).not.toBe("")

    const calc = await page.request.post(
      `${API}/api/v1/payroll-reports/weeks/${weekId}/calculate`,
      { headers: { Authorization: `Bearer ${await tokenOf(page)}`,
                   "X-Company-Slug": SLUG } },
    )
    expect(calc.status()).toBe(200)
  })

  test("the Focus shows the comparison, and says only what the server said", async ({
    page,
  }) => {
    await signIn(page, SUSAN)
    await page.goto(`/home?focus=weekly-payroll&week_end=${WEEK_END}`)

    const section = page.getByTestId("register-match")
    await expect(section).toBeVisible({ timeout: 60_000 })
    // ⚠️ **SCROLLED, AND THE FIRST RUN IS WHY.** Playwright's `toBeVisible` is
    // a DOM property, not a viewport one — the section passed it while sitting
    // well below the fold, and `match-03` showed the top of the Focus with
    // none of the comparison on it. A screenshot nobody can read the subject
    // in is the walk reporting green on an instrument that photographed the
    // wrong thing.
    // ⚠️ Two shots, because the Focus scrolls inside a fixed frame and no one
    // position shows both halves: the sentence (which carries the counts) and
    // the rows (which carry the figures and the answers).
    await page.getByTestId("register-match-sentence").scrollIntoViewIfNeeded()
    await shotFull(page, "match-03-the-comparison")

    // ── what the server says ────────────────────────────────────────────────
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
      `[walk] ${served.matched} of ${served.compared} match, `
      + `${served.differing.length} differ (${served.explained} explained), `
      + `${served.incomparable.length} not comparable`,
    )

    // ── and the screen says the same ────────────────────────────────────────
    await expect(page.getByTestId("register-match-sentence")).toContainText(
      `${served.matched} of ${served.compared}`,
    )
    const rows = await page.getByTestId(/^register-difference-/).all()
    expect(rows).toHaveLength(served.differing.length)

    for (const d of served.differing) {
      const row = page.getByTestId(`register-difference-${d.emp_id}`)
      await expect(row).toBeVisible()
      await expect(row).toContainText(d.difference)
      if (d.cause) {
        // The cause the server established, and the two rates behind it.
        await expect(row).toContainText(d.cause)
        await expect(row).toContainText(d.workbook_ot_rate)
        await expect(row).toContainText(d.current_ot_rate)
      } else {
        // ⚠️ **THE ASSERTION THIS WALK IS FOR.** An unexplained difference says
        // it does not match and names no rate. A screen that filled the gap in
        // would be sending Susan to change a rate nothing implicated.
        await expect(row).toContainText(/doesn.t match/i)
        if (d.current_ot_rate) {
          await expect(row).not.toContainText(d.current_ot_rate)
        }
      }
    }

    // Every member the server could not compare is on the screen, said.
    for (const g of served.incomparable) {
      await expect(page.getByTestId(`register-gap-${g.emp_id}`)).toBeVisible()
    }

    // The tail of the list: the last difference and the members that could not
    // be compared, which the first shot cannot reach.
    await page.getByTestId(/^register-gap-/).last().scrollIntoViewIfNeeded()
    await shotFull(page, "match-04-the-tail-and-the-gaps")
  })
})
