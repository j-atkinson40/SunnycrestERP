/**
 * Getting back to a past payroll week, as the payroll-only user.
 *
 * ⚠️ **THE GAP THIS WALKS, MEASURED IN PRODUCTION 2026-12-18.** James, signed
 * in as the payroll user: typing `payroll` opened the week being processed
 * and nothing else. `week 44` + Enter did nothing at all. Week 44 had
 * imported hours and open questions and was reachable by no control, no
 * phrase and no URL she had been given. The Focus had exactly one entrance
 * and that entrance moved every Saturday.
 *
 * ⚠️ **RUNS AS THE AREA-LIMITED USER, WHICH IS THE WHOLE POINT.** Susan's
 * role is `limited_to_areas=["payroll"]`. An admin would prove nothing here:
 * the resolver borrows the capability gate, so the interesting question is
 * whether somebody who may see ONLY payroll can reach a past payroll week —
 * and whether that is all she can reach.
 *
 * ⚠️ **NOTHING IS MOCKED AND NOTHING IS ASSUMED ABOUT TODAY.** The walk reads
 * the week number off the header and steps back until it reaches 44, rather
 * than hard-coding which week is current — that changes every Saturday, and a
 * walk that knew it would be wrong six days out of seven.
 *
 * Run it with both servers up, after the seed:
 *
 *   SECRET_KEY=… DATABASE_URL=…note5a_clean python scripts/seed_week44_walkthrough.py
 *   uvicorn app.main:app --port 8000 --reload
 *   npx vite --port 5199
 *   PW_BASE_URL=http://localhost:5199 \
 *     npx playwright test -c playwright.local.config.ts past-week-walkthrough
 */
import { expect, test, type Page } from "@playwright/test"

const SLUG = process.env.PW_SLUG ?? "walk-week44"
const SUSAN = process.env.PW_WALK_EMAIL ?? "susan.walkthrough@week44.example.com"
const PASSWORD = process.env.PW_WALK_PASSWORD ?? "WalkThrough123!"
const SHOTS = "tests/local/shots"

/** The week the seed builds. Its dates are real and are stated once here. */
const WEEK_44_END = "2026-10-31"
/** ⚠️ A date genuinely INSIDE week 44, which runs Oct 25–31. */
const INSIDE_WEEK_44 = "oct 28"
/** ⚠️ **AND ONE THAT IS NOT, DELIBERATELY.** The brief asked for "Nov 3" to
 *  land on week 44. It does not and must not: Nov 3 is the Tuesday of week 45.
 *  Walked anyway, because the rule the same brief states — "any date inside
 *  the week" — is what ships, and a surprise is better found here. */
const OUTSIDE_WEEK_44 = "nov 3"

test.describe.configure({ mode: "serial" })

async function signIn(page: Page) {
  await page.goto(`/?slug=${SLUG}`)
  await page.getByLabel(/email/i).fill(SUSAN)
  await page.getByLabel(/password/i).fill(PASSWORD)
  await page.getByRole("button", { name: /sign in/i }).click()
  await page.waitForURL(/\/(home|note)/, { timeout: 30_000 })
}

/** The week number the Focus header is showing, read off the page. */
async function shownWeek(page: Page): Promise<number> {
  const header = page.locator("h2, h3").filter({ hasText: /^Week \d+$/ }).first()
  await expect(header).toBeVisible({ timeout: 20_000 })
  const text = (await header.textContent()) ?? ""
  const n = Number(text.replace(/\D+/g, ""))
  expect(Number.isFinite(n) && n > 0).toBe(true)
  return n
}

/** Type a phrase into Opas and press Enter.
 *
 * ⚠️ **TYPED WITH REAL KEYSTROKES, NOT `fill()`.** The first version filled
 * the input and pressed Enter, and nothing happened at all: the screenshot
 * showed "payroll" sitting in the box with no reply and no navigation.
 * `fill()` sets the value and dispatches one `input` event; Opas's bar reacts
 * to typing. A walk exists to do what the user does.
 */
async function askOpas(page: Page, phrase: string) {
  /* ⚠️ **⌘K TOGGLES, SO OPENING IS CONDITIONAL.** Pressing it blind worked
     the first time and CLOSED the bar the second — the walk then timed out
     waiting for a command line it had just dismissed. And after a `goto` the
     keyboard needs somewhere to go, so the page is clicked first. */
  const line = page.getByTestId("opas-command-line")
  await page.locator("body").click({ position: { x: 5, y: 5 } })
  if (await line.count() === 0) {
    await page.keyboard.press("Meta+k")
  }
  await expect(line).toBeVisible({ timeout: 10_000 })
  const input = page.getByTestId("opas-input")
  await input.click()
  await input.press("ControlOrMeta+a")
  await page.keyboard.type(phrase, { delay: 15 })
  await page.keyboard.press("Enter")
}

test("1 · the week Focus offers a way out of the week it opened on", async ({
  page,
}) => {
  await signIn(page)

  // ⚠️ **OPENED THE WAY SHE OPENS IT** — by asking Opas, not by a URL this
  // walk constructed. The URL is what she did not have.
  await askOpas(page, "payroll")
  await expect(page).toHaveURL(/focus=weekly-payroll/, { timeout: 20_000 })

  const started = await shownWeek(page)
  console.log(`[walk] Opas "payroll" opened week ${started}`)

  // The control that did not exist.
  await expect(page.getByTestId("week-switcher")).toBeVisible({ timeout: 20_000 })
  await page.screenshot({ path: `${SHOTS}/pw01-week-switcher.png`, fullPage: true })
})

test("2 · Previous steps back, one real week at a time, until week 44", async ({
  page,
}) => {
  await signIn(page)
  await askOpas(page, "payroll")
  await expect(page).toHaveURL(/focus=weekly-payroll/, { timeout: 20_000 })

  const seen: number[] = [await shownWeek(page)]
  // ⚠️ Bounded. An unbounded "until" on a control that might not advance is a
  // walk that hangs rather than fails, and a hang says nothing.
  for (let i = 0; i < 10 && seen[seen.length - 1] !== 44; i++) {
    const previous = page.getByTestId("week-previous")
    await expect(previous).toBeEnabled({ timeout: 20_000 })
    const before = seen[seen.length - 1]
    await previous.click()
    /* ⚠️ **WAITS FOR THE WEEK TO CHANGE, NOT FOR A URL TO CONTAIN
       `week_end=`.** The first version waited for the latter and was
       satisfied before the first click, because Opas opens this Focus WITH a
       week_end already. Ten presses "passed" that wait while the header read
       week 50 every time — the Focus read the query string in a `useMemo`
       keyed only on its scope, so navigation rewrote the URL and the page
       never followed. A wait that is already true is not a wait. */
    await expect
      .poll(async () => shownWeek(page), { timeout: 20_000 })
      .not.toBe(before)
    seen.push(await shownWeek(page))
  }
  console.log(`[walk] stepped back through weeks: ${seen.join(" → ")}`)

  expect(seen[seen.length - 1]).toBe(44)
  // ⚠️ **STRICTLY DECREASING.** "Previous" on a newest-first list means moving
  // DOWN it, and getting that backwards would be invisible on a tenant with
  // two weeks — which is exactly what this tenant has.
  for (let i = 1; i < seen.length; i++) {
    expect(seen[i]).toBeLessThan(seen[i - 1])
  }
  await expect(page).toHaveURL(new RegExp(`week_end=${WEEK_44_END}`))

  // ⚠️ **WEEK 44'S QUESTIONS ARE ON THE SCREEN.** Arriving at the week is
  // half of it; the reason to arrive is the work waiting there.
  const findings = page.getByTestId("findings")
  await expect(findings).toBeVisible({ timeout: 20_000 })
  const flagged = await findings.textContent()
  console.log(`[walk] week 44 shows: ${(flagged ?? "").slice(0, 80).trim()}`)
  await page.screenshot({ path: `${SHOTS}/pw02-week-44-reached.png`, fullPage: true })
})

test("3 · the URL alone reopens the week, so it can be linked", async ({ page }) => {
  // ⚠️ James, 2026-12-18: "so a week can be linked and reloaded." Local state
  // would make the back button lie and a pasted link open the wrong week.
  await signIn(page)
  await page.goto(`/home?focus=weekly-payroll&week_end=${WEEK_44_END}`)
  expect(await shownWeek(page)).toBe(44)
  console.log(`[walk] the bare URL reopened week 44`)
})

test("4 · Opas reaches week 44 by number, and by a date inside it", async ({
  page,
}) => {
  await signIn(page)

  await askOpas(page, "week 44")
  await page.waitForURL(new RegExp(`week_end=${WEEK_44_END}`), { timeout: 20_000 })
  expect(await shownWeek(page)).toBe(44)
  console.log(`[walk] Opas "week 44" → week ${await shownWeek(page)}`)
  await page.screenshot({ path: `${SHOTS}/pw03-opas-week-44.png`, fullPage: true })

  // Somewhere else first, so the next hop has to actually move.
  await page.goto("/home")
  await askOpas(page, INSIDE_WEEK_44)
  await page.waitForURL(new RegExp(`week_end=${WEEK_44_END}`), { timeout: 20_000 })
  expect(await shownWeek(page)).toBe(44)
  console.log(`[walk] Opas "${INSIDE_WEEK_44}" → week 44, the week containing it`)
})

test("5 · ⚠️ a date OUTSIDE week 44 opens week 45, and says it did", async ({
  page,
}) => {
  /* ⚠️ **THE BRIEF'S OWN EXAMPLE, AND IT LANDS ONE WEEK LATER.** The build
     prompt asked for Opas "Nov 3" to reach week 44. Week 44 runs Oct 25–31;
     Nov 3 is the Tuesday of week 45. The rule the brief states — "any date
     inside the week" — gives 45, and that is what ships.

     Walked rather than only unit-tested, because the thing that makes it
     safe is not the arithmetic, it is that Opas SAYS how she read it. A
     resolver that opened week 45 silently would be indistinguishable from one
     that opened the wrong week. */
  await signIn(page)
  await askOpas(page, OUTSIDE_WEEK_44)
  await page.waitForURL(/week_end=2026-11-07/, { timeout: 20_000 })

  const landed = await shownWeek(page)
  console.log(`[walk] Opas "${OUTSIDE_WEEK_44}" → week ${landed} (NOT 44)`)
  expect(landed).toBe(45)

  /* ⚠️ **AND THE DISCLOSURE IS THE HEADER, NOT THE REPLY — WHICH THIS WALK
     CORRECTED.** Opas does say "read as week 45…" in her reply line, and a
     first version of this step asserted that. It failed, and the screenshot
     showed why: she NAVIGATES, the bar goes with her, and by the time the
     week is on screen the sentence is gone. Asserting it here would have
     been asserting something the user never gets to read.

     What she does read is the page she lands on, which names the week AND
     its dates — "Week 45 · 2026-11-01 to 2026-11-07". That is a complete
     answer to "is this the week I meant?", and it is still there a minute
     later. The reply is kept because it is Opas's normal acknowledgement;
     it is not what makes this safe. */
  const header = page.getByTestId("pending-week")
  await expect(header).toContainText("2026-11-01")
  await expect(header).toContainText("2026-11-07")
  console.log(`[walk] the page she lands on states its own dates, `
    + `which is the disclosure: 2026-11-01 to 2026-11-07`)

  // ⚠️ And the week control names the week, rather than reading "Weeks" —
  // this week is in no index, being neither current nor a row.
  await expect(page.getByTestId("week-picker-open")).toHaveText(/Week 45/)
  await page.screenshot({ path: `${SHOTS}/pw04-opas-nov-3.png`, fullPage: true })
})

test("6 · an approved past week opens for reading and still prints", async ({
  page,
}) => {
  /* ⚠️ `readOnly` in the Focus layer is about PERMISSION, not about the week.
     Susan holds `payroll.approve`, so before this an approved week she
     stepped back to would have offered her the answer buttons on pay that
     went out a month ago. */
  await signIn(page)

  // Approve week 44 through the product's own route, then reopen it.
  const token = (await page.evaluate(() =>
    localStorage.getItem("access_token"))) ?? ""
  const weekId = await page.evaluate(async ([t, slug]) => {
    const r = await fetch("http://localhost:8000/api/v1/payroll-reports/weeks/index", {
      headers: { Authorization: `Bearer ${t}`, "X-Company-Slug": slug },
    })
    const body = await r.json()
    return body.weeks.find((w: { week_number: number }) => w.week_number === 44)?.week_id
  }, [token, SLUG] as [string, string])
  expect(weekId, "week 44 must be on the index the payroll user can read").toBeTruthy()

  const approved = await page.evaluate(async ([t, slug, id]) => {
    const r = await fetch(
      `http://localhost:8000/api/v1/payroll-reports/weeks/${id}/approve`,
      { method: "POST",
        headers: { Authorization: `Bearer ${t}`, "X-Company-Slug": slug,
                   "Content-Type": "application/json" },
        body: JSON.stringify({ dues_source: "workbook" }) })
    return r.status
  }, [token, SLUG, weekId] as [string, string, string])
  console.log(`[walk] approving week 44 returned ${approved}`)

  await page.goto(`/home?focus=weekly-payroll&week_end=${WEEK_44_END}`)
  expect(await shownWeek(page)).toBe(44)

  if (approved === 200 || approved === 201) {
    await expect(page.getByTestId("week-approved-lock")).toBeVisible({
      timeout: 20_000 })
    await expect(page.getByTestId("approve-week")).toHaveCount(0)
    console.log(`[walk] week 44 is approved and locked for reading`)

    // ⚠️ **AND IT STILL PRINTS**, which is the half that matters to Susan:
    // the union asks for old weeks.
    await page.getByTestId("open-dues-pane").click()
    await expect(page.getByTestId("weekly-dues-print")).toBeVisible({
      timeout: 20_000 })
    await expect(page.getByTestId("weekly-dues-mark-sent")).toHaveCount(0)
    console.log(`[walk] its reports can still be printed; "mark as sent" is gone`)
    await page.screenshot({ path: `${SHOTS}/pw05-approved-read-only.png`,
                            fullPage: true })
  } else {
    // ⚠️ Reported, never silently skipped. A walk that quietly proves nothing
    // is worse than one that says it could not.
    throw new Error(`could not approve week 44 (HTTP ${approved}); `
      + `this step proves nothing without it`)
  }
})
