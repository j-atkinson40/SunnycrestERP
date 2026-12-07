/**
 * Payentry's reports arrive by email and become a week — the whole door.
 *
 * sign in → card 5 shows the message accepted and what it imported → the week
 * is there → the files are gone and their fingerprints remain.
 *
 * ⚠️ **DRIVEN BY WEEK 44'S REAL EXPORTS, WHICH ARE NOT IN THIS REPOSITORY.**
 * `backend/scripts/walk_payroll_inbound.py` reads them from the same env vars
 * `test_payroll_real_files_local.py` uses, serves their bytes from a local
 * stub, and posts a Svix-signed webhook to the running backend. Nothing is
 * written into the tree. Measured on 2026-12-07: 170 lines, 25 people listed,
 * 708.61 hours — the same figure the upload path's golden test asserts, which
 * is the point. One code path.
 *
 * ⚠️ **AND IT NEEDS EMPLOYEE 38 ON THE ROSTER FIRST, WHICH IS NOT A TEST
 * ARTEFACT.** She is listed in the real hours file with no hours and appears
 * nowhere in a year of registers, so the identity check refuses the file
 * until a person adds her. The walk reproduces that refusal before it
 * reproduces the success; see the run notes in WALKS.md.
 *
 * Run it with both servers up, after the injection:
 *
 *   PAYROLL_INBOUND_STORAGE=filesystem ENVIRONMENT=dev \
 *   RESEND_API_BASE=http://127.0.0.1:8777 CREDENTIAL_ENCRYPTION_KEY=... \
 *   PAYROLL_INBOUND_WEBHOOK_SECRET=whsec_... uvicorn app.main:app --port 8000
 *   npx vite --port 5199
 *   PAYROLL_EMPLOYEE_HOURS_PDF=... PAYROLL_PUNCH_LOCATION=... \
 *     python scripts/walk_payroll_inbound.py --slug backfillco
 *   PW_BASE_URL=http://localhost:5199 \
 *     npx playwright test -c playwright.local.config.ts payroll-inbound
 */
import { expect, test, type Page } from "@playwright/test"

const SLUG = process.env.PW_SLUG ?? "backfillco"
const EMAIL = process.env.PW_WALK_EMAIL ?? "admin@backfillco.example.com"
const PASSWORD = process.env.PW_WALK_PASSWORD ?? "BackfillAdmin123!"
const SHOTS = "tests/local/shots"

test.describe.configure({ mode: "serial" })

async function signIn(page: Page) {
  await page.goto(`/?slug=${SLUG}`)
  await page.getByLabel(/email/i).fill(EMAIL)
  await page.getByLabel(/password/i).fill(PASSWORD)
  await page.getByRole("button", { name: /sign in/i }).click()
  await page.waitForURL(/\/(home|note)/, { timeout: 30_000 })
}

test.describe("Payentry's email becomes a week", () => {
  test("card 5 shows the message accepted, imported, and its files released",
    async ({ page }) => {
      await signIn(page)
      await page.goto("/payroll/setup")

      const card = page.getByTestId("setup-inbound")
      await card.scrollIntoViewIfNeeded()
      await expect(card.getByTestId("inbound-address")).toContainText(
        "@in.getbridgeable.com")

      const log = page.getByTestId("inbound-log")
      await expect(log).toBeVisible()

      // ⚠️ NOT "a message is listed" — what it SAYS. A log that rendered a row
      // for every arrival and no outcome would satisfy a visibility check and
      // tell Susan nothing.
      await expect(log).toContainText("Accepted")
      await expect(log).toContainText("Employee_Hours.pdf")
      await expect(log).toContainText("Punch_Location.xls")
      await expect(log).toContainText(/\d+ lines for \d+ people/)
      await expect(log).toContainText(/\d+ clock events/)

      // The retention rule, visible: the files are gone and said to be gone.
      await expect(log).toContainText("file deleted after reading")
      await expect(log).toContainText("fingerprint is kept")

      // ⚠️ And NOTHING is at the top demanding attention — an accepted,
      // imported message must not raise the refusals banner.
      await expect(page.getByTestId("inbound-attention")).toHaveCount(0)

      await card.screenshot({ path: `${SHOTS}/inbound-01-card5.png` })
    })

  test("the week the email carried is on the payroll page", async ({ page }) => {
    await signIn(page)
    await page.goto("/payroll")
    // Week 44 ended 2026-10-31 — the week the real export covers.
    await expect(page.getByText(/Week 44/).first()).toBeVisible({
      timeout: 15_000,
    })
    await page.screenshot({ path: `${SHOTS}/inbound-02-week.png`,
                            fullPage: true })
  })
})
