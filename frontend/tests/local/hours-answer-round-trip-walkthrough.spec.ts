/**
 * Two users, one question: Susan asks, Tom answers, Susan accepts.
 * Then the same question left unanswered, on a frozen clock.
 *
 * James, 2026-12-09: *"the two-user walk-through with the unanswered path on a
 * frozen clock."*
 *
 * ⚠️ **TWO BROWSER CONTEXTS, NOT ONE SESSION SWITCHED TWICE.** Susan and Tom
 * hold different permissions and different tokens; signing one out to sign the
 * other in would test a sequence of two single-user sessions and could not
 * catch the thing that matters — that what Tom does appears on Susan's screen
 * while she is still sitting there.
 *
 * ⚠️ **THE UNANSWERED PATH NEVER WAITS FOR WEDNESDAY.** It calls the sweep with
 * an injected `now_local` taken from what the SEED printed, so the walk is the
 * same on any day of any month. The union-form walk fixed in PR B is what a
 * calendar-dependent walk costs.
 *
 * Run it with both servers up, after both seeds:
 *
 *   python scripts/seed_week44_walkthrough.py
 *   python scripts/seed_hours_question_walkthrough.py
 *   PW_BASE_URL=http://localhost:5199 npx playwright test \
 *     -c playwright.local.config.ts hours-answer-round-trip
 */
import { expect, test, type Browser, type Page } from "@playwright/test"

// ⚠️ **`walk-week44`, NOT `testco` — THIS WALK CONSUMES
// `seed_week44_walkthrough`'S OUTPUT AND THAT SEED MOVED TENANTS.**
// It signs in as the user that seed creates, so when the seed moved
// (2026-12-10) this walk had to move with it or it would sign into a
// tenant holding none of its data.
//
// ⚠️ The freshness guard could NOT have caught this: it fingerprints
// this spec and the `src/` files it touches, and a seed script is
// among neither. A walk can be byte-identical, stamped green, and
// pointed at a tenant that no longer holds its fixture.
const SLUG = process.env.PW_SLUG ?? "walk-week44"
const SUSAN = process.env.PW_WALK_EMAIL ?? "susan.walkthrough@week44.example.com"
const SUSAN_PW = process.env.PW_WALK_PASSWORD ?? "WalkThrough123!"
const TOM = process.env.PW_ANSWERER_EMAIL ?? "tom.walkthrough@week44.example.com"
const TOM_PW = process.env.PW_ANSWERER_PASSWORD ?? "WalkThrough123!"
const WEEK_ID = process.env.PW_WEEK_ID ?? ""
const RETURN_AT = process.env.PW_RETURN_AT ?? ""
const PY = process.env.PW_PY ?? ""
const BACKEND =
  process.env.PW_BACKEND_DIR ??
  "/Users/Jimmy1/Projects/SunnycrestERP-inbound/backend"
/** Which numbered answer settles, 1-based, printed by the seed. No fallback:
 *  a default would put an index back in this file. */
const SETTLING_OPTION = process.env.PW_SETTLING_OPTION ?? ""
const SHOTS = "tests/local/shots"

async function signIn(page: Page, email: string, password: string) {
  await page.goto(`/?slug=${SLUG}`)
  await page.getByLabel(/email|username/i).fill(email)
  await page.getByLabel(/password/i).fill(password)
  await page.getByRole("button", { name: /sign in/i }).click()
  await page.waitForURL(/\/(home|note)/, { timeout: 30_000 })
}

/** Tom, on a phone, in his own context. */
async function tomsPhone(browser: Browser) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } })
  const page = await ctx.newPage()
  await signIn(page, TOM, TOM_PW)
  return { ctx, page }
}

test("1 · Susan asks, Tom answers on his phone, Susan accepts it", async ({
  browser,
  page,
}) => {
  expect(WEEK_ID, "PW_WEEK_ID comes from the seed").toBeTruthy()

  // ── Susan opens the week and asks.
  await signIn(page, SUSAN, SUSAN_PW)
  // ⚠️ `/home?focus=…`, not `/focus/…`. The Focus opens as an overlay on the
  // note, which is how every other payroll walk reaches it; my first version
  // invented a route and timed out on a page that does not exist.
  await page.goto(`/home?focus=weekly-payroll&week_id=${WEEK_ID}`)
  await expect(page.getByTestId("findings")).toBeVisible({ timeout: 20_000 })

  // ⚠️ The seed already asked one question, so the card says who it is with
  // rather than offering Ask. That IS the state after asking, and asserting it
  // is asserting the thing the walk is about.
  await expect(page.getByTestId("finding-asked")).toContainText("Waiting on Tom")
  await page.screenshot({ path: `${SHOTS}/rt-01-susan-waiting.png`, fullPage: true })

  // ── Tom, on his phone, in his own session.
  const { ctx, page: phone } = await tomsPhone(browser)
  try {
    await phone.goto("/payroll/questions")
    await expect(phone.getByTestId("hours-questions")).toBeVisible({ timeout: 20_000 })
    // ⚠️ **THE SEED SAYS WHICH ANSWER SETTLES; THIS CLICKS THAT ONE.** My
    // first version clicked option 1 and justified it with "the first option
    // is always the settling one" — false: `clustered_early_departure`'s is
    // the second, and two of the five codes have none. The walk now asks the
    // fixture instead of asserting a property I had not checked.
    expect(SETTLING_OPTION, "PW_SETTLING_OPTION comes from the seed").toBeTruthy()
    await phone.getByTestId(`hq-option-${SETTLING_OPTION}`).click()
    await expect(phone.getByTestId("hq-outcome")).toContainText("Susan has your answer")
    await phone.screenshot({ path: `${SHOTS}/rt-02-tom-answered.png`, fullPage: true })
  } finally {
    await ctx.close()
  }

  // ── Susan's screen, reloaded: his answer is a decision she can take.
  await page.goto(`/home?focus=weekly-payroll&week_id=${WEEK_ID}`)
  const accept = page.getByTestId("finding-accept-answer")
  await expect(accept).toBeVisible({ timeout: 20_000 })
  // ⚠️ Not anchored with `^`: the button leads with its `A` key cap, so the
  // rendered text is "AAccept — …". Anchoring there tested my own markup
  // rather than the sentence.
  await expect(accept).toContainText(/Accept — .+: .+/)
  await page.screenshot({ path: `${SHOTS}/rt-03-susan-accepts.png`, fullPage: true })

  await accept.click()

  // ⚠️ **ASSERTED ON THE RECORD, NOT ON THE BUTTON DISAPPEARING.** A card that
  // vanished because the page errored looks the same as one that vanished
  // because the decision landed.
  await expect(page.getByTestId("answered-findings")).toBeVisible({ timeout: 20_000 })
  await page.screenshot({ path: `${SHOTS}/rt-04-decided.png`, fullPage: true })
})

test("2 · unanswered: Wednesday 09:00 takes it back, on a frozen clock", async ({
  browser,
  page,
}) => {
  expect(PY && RETURN_AT, "PW_PY and PW_RETURN_AT come from the seed").toBeTruthy()

  // Re-seed so there is an OPEN question again — test 1 answered the last one.
  const { execFileSync } = await import("node:child_process")
  execFileSync(PY, ["scripts/seed_hours_question_walkthrough.py"], { cwd: BACKEND })

  const { ctx, page: phone } = await tomsPhone(browser)
  try {
    await phone.goto("/payroll/questions")
    // Control: it really is waiting on him BEFORE the clock moves. Without
    // this, a sweep that returned everything always would look identical.
    await expect(phone.getByTestId("hq-list")).toBeVisible({ timeout: 20_000 })

    // ── The clock, injected rather than waited for.
    const out = execFileSync(
      PY,
      [
        "-c",
        [
          "import sys; sys.path.insert(0, '.')",
          "from datetime import datetime",
          "from app.database import SessionLocal",
          "from app.services.payroll import hours_questions as q",
          "from sqlalchemy import text",
          "db = SessionLocal()",
          // ⚠️ **DERIVED FROM `SLUG`, NOT TYPED.** It read
          // `tenant_id='staging-test-001'` until 2026-12-10 — a constructed
          // identifier inside the instrument, which on the week-44 walk meant
          // writing to one company while the browser was signed into another.
          // Latent here while this walk still seeds testco; derived so it
          // cannot come back.
          `C = db.execute(text("SELECT id FROM companies WHERE slug=:s"), {"s": ${JSON.stringify(SLUG)}}).scalar()`,
          `assert C, "no company with slug ${SLUG}"`,
          `rows = q.return_unanswered(db, tenant_id=C, now_local=datetime.fromisoformat('${RETURN_AT}'))`,
          "db.commit()",
          "print('returned=%d' % len(rows))",
        ].join("\n"),
      ],
      { cwd: BACKEND, encoding: "utf8" },
    )
    // ⚠️ A NON-ZERO COUNT, read before anything below is believed. "returned=0"
    // and a sweep that never ran produce the same empty list afterwards.
    expect(out, `the sweep returned nothing: ${out}`).toContain("returned=1")

    await phone.reload()
    await expect(phone.getByTestId("hq-empty")).toContainText("Nothing is waiting on you")
    await phone.screenshot({ path: `${SHOTS}/rt-05-tom-taken-back.png`, fullPage: true })
  } finally {
    await ctx.close()
  }

  // ── And Susan is told to decide it herself.
  await signIn(page, SUSAN, SUSAN_PW)
  await expect(page.getByTestId("prose-payroll_question_returned")).toContainText(
    /hasn't answered/i,
    { timeout: 20_000 },
  )
  await page.screenshot({ path: `${SHOTS}/rt-06-susan-decides.png`, fullPage: true })
})
