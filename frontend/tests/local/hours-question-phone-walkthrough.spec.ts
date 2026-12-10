/**
 * Tom answers a question on his phone, in the yard.
 *
 * James, 2026-12-08: *"Designed phone-first (Tom is in the yard): screenshots
 * at phone width."*
 *
 * ⚠️ **THE VIEWPORT IS THE POINT, NOT DECORATION.** Every test here runs at
 * 390×844 — an iPhone 14 — and the screenshots are taken at that width so
 * somebody can look at what he actually gets. A walk at desktop width would
 * pass against a layout that is unusable on the thing he is holding.
 *
 * Run it with both servers up, after both seeds:
 *
 *   python scripts/seed_week44_walkthrough.py
 *   python scripts/seed_hours_question_walkthrough.py
 *   PW_BASE_URL=http://localhost:5199 \
 *     npx playwright test -c playwright.local.config.ts hours-question-phone
 */
import { expect, test, type Page } from "@playwright/test"

// ⚠️ `walk-week44` — follows the week-44 seed onto its own tenant.
const SLUG = process.env.PW_SLUG ?? "walk-week44"
const EMAIL = process.env.PW_ANSWERER_EMAIL ?? "tom.walkthrough@week44.example.com"
const PASSWORD = process.env.PW_ANSWERER_PASSWORD ?? "WalkThrough123!"
const SHOTS = "tests/local/shots"
/** ⚠️ **ABSOLUTE, AND POINTED AT THE BACKEND.** A relative `/api/v1/…` in
 *  `page.request` resolves against `PW_BASE_URL` — the VITE dev server — which
 *  answers every unknown path with the SPA's index.html and a 200. The first
 *  version of the two assertions below did that and read the 200 as "the
 *  endpoint allowed it", which is the opposite of what happened: the request
 *  never reached the API at all. */
const API = process.env.PW_API_URL ?? "http://localhost:8000"

/** The bearer the app stored at sign-in. `page.request` does not carry it:
 *  the token lives in localStorage, not in a cookie. */
async function authHeader(page: Page): Promise<Record<string, string>> {
  const token = await page.evaluate(() =>
    window.localStorage.getItem("access_token"),
  )
  expect(token, "no access token in localStorage after signing in").toBeTruthy()
  return { Authorization: `Bearer ${token}`, "X-Company-Slug": SLUG }
}

//: An iPhone 14. ⚠️ Declared once and applied to every test in the file, so a
//: test added later cannot quietly run at desktop width.
const PHONE = { width: 390, height: 844 }

/** Printed by `seed_hours_question_walkthrough.py`. ⚠️ No fallback: a default
 *  would put a finding code back in this file, which is the thing that broke. */
const FINDING_CODE = process.env.PW_FINDING_CODE ?? ""

test.use({ viewport: PHONE })

async function signIn(page: Page) {
  await page.goto(`/?slug=${SLUG}`)
  await page.getByLabel(/email|username/i).fill(EMAIL)
  await page.getByLabel(/password/i).fill(PASSWORD)
  await page.getByRole("button", { name: /sign in/i }).click()
  await page.waitForURL(/\/(home|note)/, { timeout: 30_000 })
}

async function openQuestions(page: Page) {
  await signIn(page)
  await page.goto("/payroll/questions")
  await expect(page.getByTestId("hours-questions")).toBeVisible({ timeout: 20_000 })
}

test("1 · the question, its reasons, and the numbered answers — at phone width", async ({
  page,
}) => {
  await openQuestions(page)

  // ⚠️ **THE CARD IS FOUND BY WHAT THE SEED SAID IT BUILT, NOT BY A CODE
  // WRITTEN IN HERE.** This read `hq-card-clustered_early_departure` and
  // asserted "Were they let go early?" — text from a question the seed
  // INVENTED. When the seed was corrected to ask about the finding the week
  // actually produces, this walk broke on wording rather than on behaviour.
  // Same shape as the union-form walk's hard-coded 13950.00.
  expect(FINDING_CODE, "PW_FINDING_CODE comes from the seed").toBeTruthy()
  const card = page.getByTestId(`hq-card-${FINDING_CODE}`)
  await expect(card).toBeVisible()

  // ⚠️ Opas's reasons are SHOWN, not summarised. Tom is being asked to
  // contradict a machine; he needs to see what it is going on.
  await expect(page.getByTestId("hq-why")).toContainText("Opas flagged this")

  // At least two numbered answers, whatever the finding turns out to be.
  await expect(page.getByTestId("hq-option-1")).toBeVisible()
  await expect(page.getByTestId("hq-option-2")).toBeVisible()

  // ⚠️ **NOTHING SPILLS SIDEWAYS.** A phone cannot scroll horizontally without
  // the layout being wrong, and a walk that only checked the text would pass
  // against a card the user has to drag to read.
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  expect(overflow, "the page scrolls sideways at 390px").toBeLessThanOrEqual(1)

  await page.screenshot({ path: `${SHOTS}/hq-phone-01-question.png`, fullPage: true })
})

test("2 · every control is a real tap target", async ({ page }) => {
  await openQuestions(page)

  // ⚠️ WCAG 2.2 Target Size is 24px; 44 is Apple's and is what a glove needs.
  // Asserted on the RENDERED box rather than on the class, because a class
  // that was overridden somewhere up the tree looks identical in the source.
  for (const id of ["hq-option-1", "hq-option-2", "hq-something-else", "hq-pass"]) {
    const box = await page.getByTestId(id).boundingBox()
    expect(box, `${id} has no box`).not.toBeNull()
    expect(box!.height, `${id} is ${box!.height}px tall`).toBeGreaterThanOrEqual(44)
    // Full width: a phone has no room for a row of buttons side by side.
    expect(box!.width).toBeGreaterThan(PHONE.width * 0.7)
  }
})

test("3 · his timecard opens, with hours and no pay", async ({ page }) => {
  await openQuestions(page)

  await page.getByTestId("hq-see-timecard").click()
  const card = page.getByTestId("hq-timecard")
  await expect(card).toBeVisible({ timeout: 20_000 })

  // ⚠️ **THE WHOLE PERMISSION, CHECKED ON THE RENDERED TEXT.** Not "the API
  // did not send pay" — what is on his screen. A currency symbol or a rate
  // word here is the failure this arc exists to prevent.
  const text = (await card.innerText()).toLowerCase()
  for (const banned of ["$", "rate", "wage", "dues", "gross", "deduction"]) {
    expect(text, `"${banned}" is on the answerer's screen`).not.toContain(banned)
  }
  // ⚠️ **THE ELEMENT, SCROLLED TO — NOT `fullPage` FROM THE TOP.** The first
  // version shot the full page and produced a file identical to shot 1,
  // because the timecard is below the fold on a 390x844 screen. A screenshot
  // whose purpose is "somebody looks at what Tom gets" has to contain the
  // thing being looked at; the assertions above passed either way, which is
  // exactly why the picture needed checking separately.
  await card.scrollIntoViewIfNeeded()
  await card.screenshot({ path: `${SHOTS}/hq-phone-02-timecard.png` })
})

test("4 · answering it clears the list and shuts the door", async ({ page }) => {
  await openQuestions(page)

  await page.getByTestId("hq-option-1").click()
  await expect(page.getByTestId("hq-outcome")).toContainText("Susan has your answer")

  // ⚠️ The list empties AND SAYS SO. "Nothing waiting" and "the page failed"
  // render identically if the sentence is left out.
  await expect(page.getByTestId("hq-empty")).toContainText("Nothing is waiting on you")
  await page.screenshot({ path: `${SHOTS}/hq-phone-03-answered.png`, fullPage: true })

  // ⚠️ And the week is shut behind him — asserted by NAVIGATING, not by
  // trusting the list. The grant was revoked when he answered.
  const weekId = process.env.PW_WEEK_ID ?? ""
  const empId = process.env.PW_EMP_ID ?? ""
  expect(weekId && empId, "PW_WEEK_ID and PW_EMP_ID come from the seed").toBeTruthy()
  const headers = await authHeader(page)
  // ⚠️ A POSITIVE CONTROL FIRST. A 403 from an unreachable backend and a 403
  // from a revoked grant look identical, so prove the call lands and the token
  // works before reading the refusal as meaning anything.
  const alive = await page.request.get(
    `${API}/api/v1/payroll-reports/hours-answer/questions`, { headers })
  expect(alive.status(), "the control call did not reach the API").toBe(200)

  const res = await page.request.get(
    `${API}/api/v1/payroll-reports/hours-answer/weeks/${weekId}/timecard/${empId}`,
    { headers })
  expect(res.status(), "the week is still open after answering").toBe(403)
})

test("5 · he reaches nothing else of payroll", async ({ page }) => {
  await signIn(page)
  const headers = await authHeader(page)

  // Control: his own route answers, so a 403 below is the gate and not a
  // misaddressed request.
  const mine = await page.request.get(
    `${API}/api/v1/payroll-reports/hours-answer/questions`, { headers })
  expect(mine.status(), "the control call did not reach the API").toBe(200)

  // The Focus and the week list are Susan's. He holds one permission and it is
  // not `payroll.view`.
  for (const path of [
    "/api/v1/payroll-reports/weeks",
    "/api/v1/payroll-reports/rules",
    "/api/v1/payroll-reports/register/imports",
  ]) {
    const res = await page.request.get(`${API}${path}`, { headers })
    expect(res.status(), `${path} was not refused`).toBe(403)
  }
})
