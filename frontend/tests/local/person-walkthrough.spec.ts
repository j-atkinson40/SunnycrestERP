/**
 * Reaching a person with no week in sight, and recording what is true of them.
 *
 * ⚠️ **THE GAP THIS WALKS, MEASURED ON PRODUCTION 2026-12-19.**
 * `EmployeeStatusRow` and `UnionMembershipRow` were both built, tested and
 * shipped — and both lived inside a pane that opens only from the week table,
 * which renders only once the week is CALCULATED and lists only people with
 * hours THAT week.
 *
 * So the eight people whose records needed changing could be reached by no
 * route at all: six who had not been paid for months, one on workers' comp,
 * and one who was never on the roster. **A control for "this person has left"
 * that requires them to be on this week's payroll cannot be used for its own
 * purpose.**
 *
 * ⚠️ **NO WEEK IS INVOLVED IN THIS WALK, DELIBERATELY.** It never uploads
 * anything. If any step here needed a week, the surface would not have fixed
 * the thing it exists to fix.
 *
 * ⚠️ **AND IT MOVES STATE ONLY THROUGH CONTROLS.** James's rule, 2026-12-19:
 * *"a walk reaches every state only through controls a person has."* Today's
 * bug passed every test because the walks skipped the one step nobody could
 * click.
 *
 * Run it with both servers up, after the seed:
 *
 *   SECRET_KEY=… DATABASE_URL=…note5a_clean python scripts/seed_week44_walkthrough.py
 *   PW_BASE_URL=http://localhost:5199 \
 *     npx playwright test -c playwright.local.config.ts person-walkthrough
 */
import { execFileSync } from "node:child_process"

import { expect, test, type Page } from "@playwright/test"

const SLUG = process.env.PW_SLUG ?? "walk-week44"
const SUSAN = process.env.PW_WALK_EMAIL ?? "susan.walkthrough@week44.example.com"
const PASSWORD = process.env.PW_WALK_PASSWORD ?? "WalkThrough123!"
const SHOTS = "tests/local/shots"

test.describe.configure({ mode: "serial" })

const PY = process.env.PW_PY ?? ""
const BACKEND = process.env.PW_BACKEND ?? ""

function sql(snippet: string): string {
  return execFileSync(PY, ["-c", snippet], {
    cwd: BACKEND, encoding: "utf8", env: { ...process.env },
  }).trim()
}

/** ⚠️ The tenant is DERIVED from SLUG, never typed — see the note in
 *  `employee-status-walkthrough`, where a constructed id had the instrument
 *  writing to one company while the browser watched another. */
const PRELUDE = [
  "from sqlalchemy import text",
  "from app.database import SessionLocal",
  "db = SessionLocal()",
  `C = db.execute(text("SELECT id FROM companies WHERE slug=:s"), {"s": ${JSON.stringify(SLUG)}}).scalar()`,
  `assert C, "no company with slug ${SLUG}"`,
].join("\n")

function py(body: string): string {
  return `${PRELUDE}\ntry:\n${body.split("\n").map((l) => `    ${l}`).join("\n")}\nfinally:\n    db.close()`
}

async function signIn(page: Page) {
  await page.goto(`/?slug=${SLUG}`)
  await page.getByLabel(/email/i).fill(SUSAN)
  await page.getByLabel(/password/i).fill(PASSWORD)
  await page.getByRole("button", { name: /sign in/i }).click()
  await page.waitForURL(/\/(home|note)/, { timeout: 30_000 })
}

/** Type into Opas and press Enter. ⚠️ Real keystrokes: `fill()` sets a value
 *  without the key events the bar listens for, and ⌘K toggles. */
async function askOpas(page: Page, phrase: string) {
  const line = page.getByTestId("opas-command-line")
  await page.locator("body").click({ position: { x: 5, y: 5 } })
  if (await line.count() === 0) await page.keyboard.press("Meta+k")
  await expect(line).toBeVisible({ timeout: 10_000 })
  const input = page.getByTestId("opas-input")
  await input.click()
  await input.press("ControlOrMeta+a")
  await page.keyboard.type(phrase, { delay: 15 })
  await page.keyboard.press("Enter")
}

/** ⚠️ **NO ID MAY STAND IN FOR A NAME.** James, 2026-12-19. Asserted on every
 *  screen this walk visits, because an id is exactly what the week Focus was
 *  showing — "Open 10's timecard" — about a person nobody could identify. */
async function nothingIsNamedByIdAlone(page: Page, where: string) {
  const text = (await page.locator("main, body").first().innerText()) ?? ""
  // A bare "#10" or "Open 10's" with no name beside it.
  const bare = text.match(/Open\s+#?\d+['’]s/g) ?? []
  expect(bare, `${where}: an id is standing in for a name — ${bare.join(", ")}`)
    .toEqual([])
}

test("1 · the roster lists everyone, including people on no week", async ({
  page,
}) => {
  await signIn(page)
  await page.goto("/payroll/people")

  const list = page.getByTestId("people-list")
  await expect(list).toBeVisible({ timeout: 20_000 })
  const rows = await list.locator("tbody tr").count()
  console.log(`[walk] the roster lists ${rows} people`)
  expect(rows).toBeGreaterThan(0)

  await nothingIsNamedByIdAlone(page, "the people list")
  await page.screenshot({ path: `${SHOTS}/pp01-people-list.png`, fullPage: true })
})

test("2 · Opas opens a person by NAME, with no week involved", async ({ page }) => {
  await signIn(page)

  // The name of somebody the seed puts on the roster, read off the list
  // rather than typed into this file — a walk that hard-coded a name would
  // break on a reseed and would prove nothing about the search.
  await page.goto("/payroll/people")
  await expect(page.getByTestId("people-list")).toBeVisible({ timeout: 20_000 })
  const first = page.getByTestId("people-list").locator("tbody tr button").first()
  const label = ((await first.textContent()) ?? "").trim()
  const surname = label.split(",")[0].trim()
  console.log(`[walk] asking Opas for: ${surname}`)

  await askOpas(page, surname)
  await page.waitForURL(/\/payroll\/people\//, { timeout: 20_000 })
  await expect(page.getByTestId("person-pane")).toBeVisible({ timeout: 20_000 })
  const named = (await page.getByTestId("person-name").textContent()) ?? ""
  console.log(`[walk] Opas opened: ${named.trim()}`)
  // ⚠️ The NAME, then the number — never the number alone.
  expect(named).toContain(surname)
  expect(named).toMatch(/#\d+/)
  await page.screenshot({ path: `${SHOTS}/pp02-opas-by-name.png`, fullPage: true })
})

test("3 · recording that somebody LEFT, with its date, from the person", async ({
  page,
}) => {
  /* ⚠️ **THE THING THAT COULD NOT BE DONE AT ALL.** Six people on production
     had not been paid for months and were still `active` with no status,
     because the only control was behind a week they were not on. */
  await signIn(page)
  await page.goto("/payroll/people")
  await expect(page.getByTestId("people-list")).toBeVisible({ timeout: 20_000 })

  const row = page.getByTestId("people-list").locator("tbody tr").first()
  const who = ((await row.locator("button").textContent()) ?? "").trim()
  await row.locator("button").click()
  await expect(page.getByTestId("person-pane")).toBeVisible({ timeout: 20_000 })

  await page.getByTestId("employee-status-change").click()
  await page.getByTestId("employee-status-select").selectOption("left")
  await page.getByTestId("employee-status-since").fill("2026-01-29")
  /* ⚠️ **A REASON IS REQUIRED, AND THE WALK FOUND THAT BY BEING REFUSED.**
     The first run left it blank and timed out on a button that stays
     disabled without one. That is the control working: recording that
     somebody left is a claim about a person, and the screen asks what it
     rests on. Filled here rather than relaxed. */
  await page.getByTestId("employee-status-reason").fill("last paid 2026-01-29")
  await page.getByTestId("employee-status-save").click()

  const said = page.getByTestId("employee-status-value")
  await expect(said).toContainText(/Left/i, { timeout: 20_000 })
  console.log(`[walk] recorded for ${who}: ${(await said.textContent())?.trim()}`)
  await page.screenshot({ path: `${SHOTS}/pp03-left-recorded.png`, fullPage: true })

  // ⚠️ **AND THE LIST SHOWS IT**, which is the half that proves the write
  // reached the roster rather than only the pane it was typed into.
  await page.getByTestId("back-to-people").click()
  await expect(page.getByTestId("people-list")).toBeVisible({ timeout: 20_000 })
  await expect(
    page.getByTestId("people-list").locator("tbody tr").first(),
  ).toContainText("Left", { timeout: 20_000 })
  console.log(`[walk] the people list shows it too`)
})

test("4 · union membership, recorded both ways, from the person", async ({
  page,
}) => {
  /* ⚠️ **THE WALK MAKES ITS OWN PRECONDITION, THROUGH THE CONTROL.** Every
     person the seed creates is already a member, so "record a non-member as a
     member" had nobody to act on — and the first version of this step picked
     a member anyway, pressed the controls, and went green while the screen
     replied "Nothing was different, so nothing was recorded." A no-op and a
     change are indistinguishable to an assertion that does not read the
     words.

     So membership is turned OFF and then ON. Both are real changes, both go
     through the control a person uses, and the list is read after each —
     which is what proves the write reached the roster rather than the pane
     it was typed into. */
  await signIn(page)
  await page.goto("/payroll/people")
  await expect(page.getByTestId("people-list")).toBeVisible({ timeout: 20_000 })

  const rows = page.getByTestId("people-list").locator("tbody tr")
  // Columns: name, dept, union, status, last paid.
  const unionCell = (i: number) => rows.nth(i).locator("td").nth(2)
  let target = -1
  const n = await rows.count()
  for (let i = 0; i < n; i++) {
    if (((await unionCell(i).textContent()) ?? "").trim() === "Yes") {
      target = i
      break
    }
  }
  expect(target, "the seed must include a union member").toBeGreaterThanOrEqual(0)
  const who = ((await rows.nth(target).locator("button").textContent()) ?? "").trim()

  async function setMembership(expected: "Yes" | "No") {
    await rows.nth(target).locator("button").click()
    await expect(page.getByTestId("person-pane")).toBeVisible({ timeout: 20_000 })

    /* ⚠️ **THE TOGGLE IS ITSELF THE WRITE; `union-save` IS ONLY FOR THE
       DATES.** The first version clicked the toggle and then waited for a
       save button that never appeared — it renders only when a DATE is
       dirty. Two controls, not one, and the walk had assumed one. */
    /* ⚠️ **WAIT FOR THE ROW'S OWN DATA, AND READ IT BEFORE CLICKING.** The
       toggle sends the OPPOSITE of what it currently holds, so clicking it
       before its fetch lands sends the opposite of a default — and the server
       answers "Nothing was different." The walk went green-ish on that once;
       the label is the positive control that the state is loaded. */
    await expect(page.getByTestId("union-row")).toBeVisible({ timeout: 20_000 })
    const toggle = page.getByTestId("union-toggle")
    await expect(toggle).toHaveText(
      expected === "No" ? /change to no/i : /change to yes/i, { timeout: 20_000 })
    await toggle.click()
    if (expected === "Yes") {
      await page.getByTestId("union-union_join_date").fill("2026-12-10")
      await page.getByTestId("union-save").click()
    }
    const said = page.getByTestId("union-row-said")
    await expect(said).toBeVisible({ timeout: 20_000 })
    const words = ((await said.textContent()) ?? "").trim()
    console.log(`[walk] ${who} → union ${expected}: ${words}`)
    expect(words).not.toMatch(/nothing was different/i)

    await page.getByTestId("back-to-people").click()
    await expect(page.getByTestId("people-list")).toBeVisible({ timeout: 20_000 })
    await expect(unionCell(target)).toHaveText(expected, { timeout: 20_000 })
  }

  await setMembership("No")
  await setMembership("Yes")
  await page.screenshot({ path: `${SHOTS}/pp04-union-recorded.png`, fullPage: true })
})

test("5 · the person shows what a decision needs, not just fields", async ({
  page,
}) => {
  /* ⚠️ "Has this person left?" is not answerable from a status column nobody
     has filled in. It is answerable from what they were last paid. */
  await signIn(page)
  await page.goto("/payroll/people")
  await expect(page.getByTestId("people-list")).toBeVisible({ timeout: 20_000 })
  await page.getByTestId("people-list").locator("tbody tr button").first().click()

  const pane = page.getByTestId("person-pane")
  await expect(pane).toBeVisible({ timeout: 20_000 })
  await expect(pane).toContainText("Last paid")
  await expect(pane).toContainText("Union member")
  await expect(page.getByTestId("person-recent")).toBeVisible()
  console.log(`[walk] the person shows: `
    + `${(await page.getByTestId("person-recent").innerText()).split("\\n")[0]}`)

  await nothingIsNamedByIdAlone(page, "the person pane")
})


/**
 * 6 · Somebody the register has paid who is on no roster — added from the
 * people list, through a control.
 *
 * ⚠️ **THIS IS THE DEFECT THE WALK EXISTS TO HOLD, NOT A NEW FEATURE.** `#38
 * Leopardi` sat on production for six days with six checks and no roster row:
 * in no people list, resolving to nothing in Opas, no pane to open. TWO
 * mechanisms could have created her. One was behind a full reconcile costing
 * 111 seconds that had last run four weeks before her first check landed; the
 * other had no frontend caller at all and was scoped to a week she has no
 * hours on. The machinery was never the problem.
 *
 * ⚠️ **AND THE WHOLE POINT IS THAT IT GOES THROUGH THE SCREEN.** Seeding the
 * roster row directly would prove the pane renders and would prove nothing
 * about whether anybody can reach it — which is exactly how this shipped.
 */
test("6 · somebody in the register with no roster row is added from the list",
     async ({ page }) => {
  // ⚠️ **THE PRECONDITION IS MEASURED.** If a roster row already exists the
  // control will not offer them, and the test would pass having asserted
  // nothing — the same shape as a green check over an absent subject.
  const before = sql(py(
    "n = db.execute(text(\"SELECT count(*) FROM payroll_report_employees \"\n"
    + "    \"WHERE tenant_id=:c AND payentry_file_number='WALK-REG'\"),\n"
    + "    {'c': C}).scalar()\n"
    + "k = db.execute(text(\"SELECT count(*) FROM payroll_checks \"\n"
    + "    \"WHERE tenant_id=:c AND emp_id='WALK-REG'\"), {'c': C}).scalar()\n"
    + "print(f'{n} roster, {k} checks')"))
  console.log(`[walk] before: ${before}`)
  expect(before, "the walk's register person must exist with NO roster row")
    .toMatch(/^0 roster, [1-9]\d* checks$/)

  await signIn(page)
  await page.goto("/payroll/people")
  await expect(page.getByTestId("people-list")).toBeVisible({ timeout: 30_000 })

  const box = page.getByTestId("missing-from-register")
  await expect(box).toBeVisible({ timeout: 20_000 })
  // Named, never by id alone — the rule this branch adopted.
  await expect(box).toContainText(/Walkregister/i)
  await page.screenshot({ path: `${SHOTS}/pp05-missing-from-register.png`, fullPage: true })

  await page.getByTestId("add-from-register-WALK-REG").click()

  // ⚠️ The roster row is the assertion, not the button's own state. A control
  // that reported success and wrote nothing is the failure being guarded.
  await expect(page.getByTestId("person-WALK-REG")).toBeVisible({ timeout: 20_000 })
  const after = sql(py(
    "r = db.execute(text(\"SELECT display_name, is_union_member FROM \"\n"
    + "    \"payroll_report_employees WHERE tenant_id=:c AND \"\n"
    + "    \"payentry_file_number='WALK-REG'\"), {'c': C}).fetchone()\n"
    + "print(f'{r[0]}|{r[1]}' if r else 'NO ROW')"))
  console.log(`[walk] after: ${after}`)
  expect(after).not.toBe("NO ROW")

  // And they are now reachable the way everybody else is.
  await page.getByTestId("person-WALK-REG").click()
  await expect(page.getByTestId("person-pane")).toBeVisible({ timeout: 20_000 })

  // The offer is gone, because they are no longer missing.
  await expect(page.getByTestId("missing-from-register")).toHaveCount(0)
  await page.screenshot({ path: `${SHOTS}/pp06-added-from-register.png`, fullPage: true })
})
