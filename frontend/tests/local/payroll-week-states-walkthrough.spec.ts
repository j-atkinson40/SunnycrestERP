/**
 * The note across a payroll week's four states.
 *
 * sign in → read the note → the line says what is true of the week TODAY.
 *
 *     no hours yet   before Monday 09:00 — the week is simply open
 *     overdue        after it — Payentry's email is LATE, which is a
 *                    different thing to do about it
 *     arrived        the hours are in, and the line names HOW they got here
 *     register       after Thursday's cheques — do the deductions match
 *
 * ⚠️ **THE STATE IS SET BY THE DATABASE, NOT BY WAITING FOR A TUESDAY.** Each
 * state is driven by `backend/scripts/walk_payroll_week_states.py --state X`,
 * which arranges the data and prints the line the note will carry. A walk
 * that could only show one state would show whichever the day supplied —
 * which is the calendar defect of 2026-12-07 in a new place.
 *
 * ⚠️ **THE TWO DEADLINES ARE TWO RULES.** `hours_expected_by` (Monday 09:00)
 * is when Payentry's email should have arrived; `payentry_cutoff`
 * (Wednesday 17:00) is when payroll must be entered. Both `assumed`. The
 * overdue line carries both, because the cutoff still applies.
 *
 * Run it with both servers up:
 *
 *   python scripts/walk_payroll_week_states.py --state overdue --slug backfillco
 *   PW_BASE_URL=http://localhost:5199 PW_WEEK_STATE=overdue \
 *     npx playwright test -c playwright.local.config.ts payroll-week-states
 */
import { expect, test, type Page } from "@playwright/test"

const SLUG = process.env.PW_SLUG ?? "backfillco"
const EMAIL = process.env.PW_WALK_EMAIL ?? "admin@backfillco.example.com"
const PASSWORD = process.env.PW_WALK_PASSWORD ?? "BackfillAdmin123!"
const STATE = process.env.PW_WEEK_STATE ?? "open"
const SHOTS = "tests/local/shots"

test.describe.configure({ mode: "serial" })

async function signIn(page: Page) {
  await page.goto(`/?slug=${SLUG}`)
  await page.getByLabel(/email/i).fill(EMAIL)
  await page.getByLabel(/password/i).fill(PASSWORD)
  await page.getByRole("button", { name: /sign in/i }).click()
  await page.waitForURL(/\/(home|note)/, { timeout: 30_000 })
}

/** Every rendered string in the note. ⚠️ Reads what the SURFACE shows, not a
 *  synthesized field the surface does not display. */
async function noteText(page: Page): Promise<string> {
  await page.goto("/note")
  // ⚠️ **NOT `networkidle`.** The app holds an SSE connection open, so the
  // network is never idle and that wait times out after 30s having told you
  // nothing. Wait for the thing being asserted instead: either a payroll week
  // line, or the note's honest empty state.
  await page
    .getByText(/Week \d+|Nothing needs saying/)
    .first()
    .waitFor({ timeout: 30_000 })
  return (await page.locator("body").innerText()).replace(/\s+/g, " ")
}

test("the note's payroll line matches the week's state", async ({ page }) => {
  await signIn(page)
  const text = await noteText(page)

  if (STATE === "open") {
    // Before Monday 09:00 the week is simply open.
    expect(text).toContain("has no hours yet")
    expect(text).not.toContain("haven't arrived from Payentry")
    expect(text).toMatch(/Payentry needs it by|cutoff has passed/)
  } else if (STATE === "overdue") {
    // ⚠️ After it, the email is LATE — and the cutoff still applies, so the
    // line carries both.
    expect(text).toContain("haven't arrived from Payentry yet")
    expect(text).not.toContain("has no hours yet")
    expect(text).toMatch(/Payentry needs it by|cutoff has passed/)
  } else if (STATE === "arrived") {
    // The hours are in, and the line names HOW.
    expect(text).toMatch(/hours arrived (by email|uploaded)/)
    expect(text).not.toContain("haven't arrived from Payentry")
  } else if (STATE === "register") {
    expect(text).toMatch(/register arrived/)
    expect(text).toMatch(/every deduction matches|deductions disagree/)
  } else {
    throw new Error(`unknown PW_WEEK_STATE ${STATE}`)
  }

  await page.screenshot({ path: `${SHOTS}/week-state-${STATE}.png`,
                          fullPage: true })
})
