/**
 * Contrast on every Focus mode — the measurement, before any fix.
 *
 * ⚠️ **IT MEASURES WHAT IS ON THE GLASS, NOT WHAT THE TOKENS SAY.** The
 * question is what reaches the reader's eye through a dimmed, blurred
 * backdrop, and a token's nominal value cannot answer that. Each Focus is
 * opened for real and photographed; `focus-contrast.mjs` reads the pixels.
 *
 * ⚠️ **EVERY REGISTERED FOCUS, NOT THE FIVE I REMEMBERED.** The registry
 * holds TWELVE; five is the number of MODES. Two carry a bespoke core
 * (`weekly-payroll`, `union-form`) and the rest fall through to the
 * mode-generic renderer, so the modes are covered by whichever Focus
 * exercises them.
 */
import { expect, test } from "@playwright/test"

// ⚠️ `walk-week44` — this probe signs in as the walkthrough user, which
// `seed_week44_walkthrough` moved to its own tenant on 2026-12-10.
// ⚠️ NOT a `*-walkthrough.spec.ts`, so WALKS.md never covered it and the
// freshness guard still does not: probes are outside the manifest by
// name. Fixed here because it was broken by the same move; the gap in
// what the manifest watches is recorded in STATE.
const SLUG = process.env.PW_SLUG ?? "walk-week44"
// ⚠️ `funeral-scheduling` is an FH-vertical Focus and `walk-week44` is a
// MANUFACTURING tenant, so that case had no vertical to open against. Ruled
// 2026-12-09 (James): "focus-contrast's funeral-scheduling case signs into
// the hopkins-fh demo tenant (synthetic)." Hopkins is the canonical synthetic
// funeral-home dev tenant (CLAUDE.md §7); nothing here touches real data.
const FH_SLUG = process.env.PW_FH_SLUG ?? "hopkins-fh"
const SHOTS = "tests/local/shots/contrast"

/** Every registered Focus id, with the credentials that can open it.
 *  ⚠️ Read off `focus-registry.ts`, not recalled. */
const ONLY = process.env.PW_FOCUS_ONLY?.split(",")
const ALL: {
  id: string
  mode: string
  as: "admin" | "payroll" | "fh_admin"
  scope?: string
  /** Defaults to SLUG. Only set where the Focus needs a different vertical. */
  slug?: string
}[] = [
  { id: "weekly-payroll", mode: "singleRecord", as: "payroll", scope: "week_end" },
  { id: "union-form", mode: "singleRecord", as: "payroll", scope: "period" },
  { id: "funeral-scheduling", mode: "kanban", as: "fh_admin", slug: FH_SLUG },
  { id: "decision-triage", mode: "triageQueue", as: "admin" },
  { id: "books-review", mode: "triageQueue", as: "admin" },
  { id: "month-end-close", mode: "triageQueue", as: "admin" },
  { id: "expense-categorization", mode: "triageQueue", as: "admin" },
  { id: "cash-receipts", mode: "triageQueue", as: "admin" },
  { id: "test-kanban", mode: "kanban", as: "admin" },
  { id: "test-single-record", mode: "singleRecord", as: "admin" },
  { id: "test-edit-canvas", mode: "editCanvas", as: "admin" },
  { id: "test-triage-queue", mode: "triageQueue", as: "admin" },
  { id: "test-matrix", mode: "matrix", as: "admin" },
]
const FOCUSES = ONLY ? ALL.filter((f) => ONLY.includes(f.id)) : ALL

/** WCAG 2.1 AA, which is the floor DESIGN_LANGUAGE commits to.
 *  Large text is >=24px, or >=18.66px at weight >=700. */
const AA_BODY = 4.5
const AA_LARGE = 3.0

/** ⚠️ CORES KNOWN TO FAIL THE FLOOR — AN EXPECTED-FAIL LIST THAT MAY ONLY
 *  SHRINK.
 *
 *  Ruled by James, 2026-12-11: *"focus-contrast asserts contrast per measured
 *  element (4.5:1 body, 3:1 large). Cores known to fail (the 11 open in STATE,
 *  funeral scheduling among them) are an expected-fail list that may only
 *  shrink; every other core, both payroll cores included, must pass or the walk
 *  goes red."*
 *
 *  This is the 13 registered Focuses minus the two payroll cores. The open
 *  contrast item (DECISIONS 2026-11-21, "A Focus may float, but its text must
 *  be readable") measured all 13 between 1.13 and 3.55; the payroll cores have
 *  since been fixed and are the two this list deliberately does NOT cover, so
 *  they cannot quietly regress.
 *
 *  ⚠️ THE RATCHET HAS TEETH IN BOTH DIRECTIONS. A core listed here that starts
 *  PASSING fails this spec, with a message telling you to delete its line —
 *  otherwise a fixed Focus would sit on the list forever and the list would
 *  stop meaning anything (CLAUDE.md §11: a ceiling with slack has stopped
 *  ratcheting and rejects nothing). Removing a line is the only way to satisfy
 *  it; adding one is not available here, it needs a ruling.
 */
const EXPECTED_FAIL = new Set([
  "funeral-scheduling",
  "decision-triage",
  "books-review",
  "month-end-close",
  "expense-categorization",
  "cash-receipts",
  "test-kanban",
  "test-single-record",
  "test-edit-canvas",
  "test-triage-queue",
  "test-matrix",
])
const EXPECTED_FAIL_CEILING = 11

/** Where each (mode, core) run records how many elements missed the floor.
 *
 *  ⚠️ THE RATCHET NEEDS DATA FROM MORE THAN ONE TEST, BECAUSE FAILURE IS
 *  PER-MODE AND THE LIST IS PER-CORE. Measured 2026-12-11: every one of the
 *  eleven excused cores misses the floor in LIGHT mode, and
 *  `funeral-scheduling` MEETS it in DARK — so "this core still fails" is a
 *  claim about the pair of runs, not about either one. Asserting it inside a
 *  single mode's test would turn the walk red for a Focus that had got BETTER
 *  in one scheme, which is the opposite of what the ratchet is for.
 *
 *  So each run appends its count here and a final test reads them all. */
const RESULTS = "tests/local/output/contrast-results.json"

/** ⚠️ MEASURED FROM THE PIXELS, IN THE BROWSER, WITH NO NEW DEPENDENCY.
 *
 *  The spec's whole premise is that a token's nominal value cannot answer what
 *  reaches the reader's eye through a dimmed, blurred backdrop — so the
 *  measurement has to come from the rendered image, not from
 *  `getComputedStyle`. There is no PNG decoder in this project's
 *  node_modules, and `focus-contrast.mjs`, which this file's docstring used to
 *  name as the reader, has never existed. So the PNG goes back into the page
 *  and `createImageBitmap` + `OffscreenCanvas` decode it there.
 *
 *  Within one text element's box the darkest pixel is its glyphs and the
 *  lightest is the surface directly behind them, which is the comparison AA is
 *  defined over. (Antialiasing only ever moves the darkest pixel toward the
 *  surface, so this reads contrast as EQUAL OR BETTER than it is — it cannot
 *  manufacture a failure.)
 */
async function contrastFromPng(
  page: import("@playwright/test").Page,
  png: Buffer,
): Promise<number> {
  return page.evaluate(async (b64: string) => {
    const bin = atob(b64)
    const bytes = new Uint8Array(bin.length)
    for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i)
    const bmp = await createImageBitmap(
      new Blob([bytes], { type: "image/png" }),
    )
    const canvas = new OffscreenCanvas(bmp.width, bmp.height)
    const ctx = canvas.getContext("2d")
    if (!ctx) throw new Error("no 2d context to measure contrast in")
    ctx.drawImage(bmp, 0, 0)
    const { data } = ctx.getImageData(0, 0, bmp.width, bmp.height)

    const lum = (r: number, g: number, b: number) => {
      const ch = (v: number) => {
        const c = v / 255
        return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4)
      }
      return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)
    }

    let lo = 1
    let hi = 0
    for (let i = 0; i < data.length; i += 4) {
      if (data[i + 3] < 255) continue // ignore transparent edges
      const l = lum(data[i], data[i + 1], data[i + 2])
      if (l < lo) lo = l
      if (l > hi) hi = l
    }
    if (hi < lo) return 0
    return (hi + 0.05) / (lo + 0.05)
  }, png.toString("base64"))
}

const WHO = {
  payroll: {
    email: process.env.PW_WALK_EMAIL ?? "susan.walkthrough@week44.example.com",
    password: process.env.PW_WALK_PASSWORD ?? "WalkThrough123!",
  },
  admin: {
    // ⚠️ `admin@week44.example.com` — this probe signs in as TWO
    // identities, and only the payroll one moved when the seed got its
    // own tenant. The admin cases signed in nowhere and the kanban case
    // timed out waiting for a URL that never came. The seed creates this
    // admin now; see its ADMIN_EMAIL.
    email: process.env.PW_ADMIN_EMAIL ?? "admin@week44.example.com",
    // ⚠️ `WalkThrough123!`, NOT testco's `TestAdmin123!`. The seed creates
    // this admin with its own `WALKTHROUGH_PASSWORD`; this default was left
    // pointing at testco's published password when the admin was added on
    // 2026-12-10, so the nine `as: "admin"` cases signed in NOWHERE and
    // landed back on /login. STATE recorded that "two identities now work"
    // on the strength of the user existing — the spec was never stamped, so
    // nothing ran it to find out. Measured 2026-12-10 against
    // seed_week44_walkthrough.py's WALKTHROUGH_PASSWORD.
    password: process.env.PW_ADMIN_PASSWORD ?? "WalkThrough123!",
  },
  fh_admin: {
    // Hopkins FH demo admin, seeded by `seed_fh_demo.py` — synthetic, and on
    // the `.example.com` TLD the seeds use deliberately (CLAUDE.md §7).
    email: process.env.PW_FH_ADMIN_EMAIL ?? "admin@hopkinsfh.example.com",
    password: process.env.PW_FH_ADMIN_PASSWORD ?? "DemoAdmin123!",
  },
}

test.describe.configure({ mode: "serial" })

async function signIn(
  page: import("@playwright/test").Page,
  as: keyof typeof WHO,
  slug: string = SLUG,
) {
  await page.context().clearCookies()
  await page.goto(`/?slug=${slug}`)
  await page.evaluate(() => {
    localStorage.removeItem("access_token")
    localStorage.removeItem("refresh_token")
  })
  await page.goto(`/?slug=${slug}`)
  await page.getByLabel(/email/i).fill(WHO[as].email)
  await page.getByLabel(/password/i).fill(WHO[as].password)
  await page.getByRole("button", { name: /sign in/i }).click()
  await page.waitForURL(/\/(home|note|dashboard)/, { timeout: 30_000 })
}

// ⚠️ **BOTH MODES, BOOTED — NOT TOGGLED.** index.html's inline script sets
// `data-mode` from `prefers-color-scheme` before React hydrates, and the
// theme resolver then writes that mode's tokens inline. Flipping afterwards
// does nothing. Playwright defaults to light, which is why an earlier run of
// this spec only ever saw light and a sibling spec wrongly concluded dark
// mode was broken in the app.
async function recordResult(key: string, failures: number, measured: number) {
  const fs = await import("node:fs/promises")
  await fs.mkdir("tests/local/output", { recursive: true })
  let data: Record<string, { failures: number; measured: number }> = {}
  try {
    data = JSON.parse(await fs.readFile(RESULTS, "utf8"))
  } catch {
    data = {}
  }
  data[key] = { failures, measured }
  await fs.writeFile(RESULTS, JSON.stringify(data, null, 1))
}

// Start each run from an empty ledger, so a verdict is never built on counts
// left behind by a previous run against different code.
test.beforeAll(async () => {
  const fs = await import("node:fs/promises")
  await fs.rm(RESULTS, { force: true })
})

const MODES = ["light", "dark"] as const

for (const scheme of MODES) {
 test.describe(`${scheme} mode`, () => {
  test.use({ colorScheme: scheme })
  for (const f of FOCUSES) {
  test(`contrast · ${f.id} (${f.mode}) · ${scheme}`, async ({ page }) => {
    await signIn(page, f.as, f.slug ?? SLUG)

    const scope =
      f.scope === "week_end"
        ? "&week_end=2026-10-31"
        : f.scope === "period"
          ? "&period=2026-10"
          : ""
    await page.goto(`/home?focus=${f.id}${scope}`)

    // ⚠️ WAIT FOR THE DIALOG, NOT A TIMEOUT. A screenshot taken mid-open
    // photographs the backdrop and measures the backdrop — which is the
    // failure PR C made three times.
    const core = page.locator("[data-slot='focus-core']")
    await expect(core).toBeVisible({ timeout: 20_000 })
    // Let the open animation settle so the shot is of the resting state.
    await page.waitForTimeout(600)
    // ⚠️ AND LET THE DATA LAND. A kanban that is still fetching re-renders
    // under the measurement, which moved the boxes out from under the clips.
    await page.waitForLoadState("networkidle").catch(() => {})
    await page.waitForTimeout(400)

    // ⚠️ **TEXT ELEMENTS, ONE BY ONE — NOT ROWS, NOT THE WHOLE BOX.**
    //
    // Two earlier versions of this measurement were wrong, in the same way
    // and for the same reason: the instrument answered a nearby question.
    //   * The full viewport included the dimmed note BEHIND the Focus, whose
    //     text is supposed to be unreadable — reporting the backdrop working
    //     as designed as a defect, and putting a Focus I had measured at
    //     14.49:1 below AA.
    //   * Clipping to the core's box then scanned ROWS, taking each row's
    //     darkest pixel — which at the card's rounded corners is the
    //     backdrop outside it. Every row came back at 4.53, the card edge,
    //     not the text.
    //
    // So each text element is photographed on its own. Within one element's
    // box the darkest pixel is its glyphs and the lightest is the surface
    // directly behind them, which is the comparison AA is defined over.
    const box = await core.boundingBox()
    if (!box) throw new Error(`${f.id}: the focus core has no box to measure`)

    // ⚠️ THE BOX IS CAPTURED HERE AND SCREENSHOTTED BY COORDINATE, NOT
    // RE-RESOLVED BY SELECTOR.
    //
    // The earlier version tagged each element with `data-contrast-probe` and
    // then took one `locator(sel).screenshot()` per probe. Against a real
    // funeral-home kanban that fails: the board re-renders between the tagging
    // pass and the sixth screenshot, the tagged node is replaced, and the
    // locator never resolves — `locator.screenshot: Timeout 15000ms exceeded`
    // waiting for `[data-contrast-probe="6"]`. That is a harness failure that
    // looks exactly like a measurement, and it is the reason this case could
    // not be stamped even once it had a tenant to open against.
    //
    // Clipping by coordinate removes the re-resolution entirely: there is no
    // selector to go stale. The output files are unchanged.
    const texts = await core.evaluate((root) => {
      const out: {
        text: string
        box: { x: number; y: number; width: number; height: number }
        fontSize: number
        fontWeight: number
      }[] = []
      let n = 0
      for (const el of Array.from(root.querySelectorAll<HTMLElement>("*"))) {
        // Leaf elements only: a parent's box contains its children's
        // surfaces and would mix two comparisons into one.
        if (el.children.length > 0) continue
        const t = (el.textContent ?? "").trim()
        if (t.length < 3) continue
        const r = el.getBoundingClientRect()
        if (r.width < 8 || r.height < 8) continue
        const cs = getComputedStyle(el)
        if (cs.visibility === "hidden" || cs.opacity === "0") continue
        // ⚠️ INSIDE THE VIEWPORT ONLY, and this is a REAL CONSTRAINT of
        // clipping rather than a preference. `locator.screenshot()` used to
        // scroll each element into view first; a coordinate clip cannot, and
        // a box below the fold makes Playwright refuse with "Clipped area is
        // either empty or outside the resulting image" — which is how the
        // weekly-payroll case failed once the clip landed.
        //
        // It also happens to be the right population: the question this spec
        // asks is what reaches the reader's eye, and an element scrolled out
        // of sight reaches nobody's. Anything partially cut off is skipped
        // too, because half a box mixes the surface outside it into the
        // comparison.
        if (
          r.top < 0 ||
          r.left < 0 ||
          r.bottom > window.innerHeight ||
          r.right > window.innerWidth
        ) {
          continue
        }
        el.setAttribute("data-contrast-probe", String(n))
        out.push({
          text: t.slice(0, 40),
          box: { x: r.x, y: r.y, width: r.width, height: r.height },
          fontSize: parseFloat(cs.fontSize) || 16,
          fontWeight: parseInt(cs.fontWeight, 10) || 400,
        })
        n += 1
        if (n >= 40) break
      }
      return out
    })

    const fs = await import("node:fs/promises")
    await fs.mkdir(`${SHOTS}/${scheme}/${f.id}`, { recursive: true })
    const failures: string[] = []
    let unmeasurable = 0
    for (const [i, probe] of texts.entries()) {
      // ⚠️ SCROLL IT INTO VIEW AND RE-READ ITS BOX, IMMEDIATELY BEFORE THE
      // CLIP. Both halves are load-bearing and the first version had neither.
      //
      // `getBoundingClientRect` is VIEWPORT-relative and `page.screenshot`
      // clips against the current viewport, so a box read once up-front goes
      // stale the moment anything scrolls — and `locator.screenshot()`, which
      // this replaced, had been silently scrolling each element into view.
      // Measured: every probe past the ninth came back a FLAT image, and a
      // flat image reads as exactly 1.00:1. Eighteen of twenty-eight elements
      // on `weekly-payroll` were reported below the floor at precisely 1.00,
      // which is not a contrast failure but a blank photograph — the
      // suspiciously-clean result CLAUDE.md §11 says to re-derive rather than
      // report. ⚠️ The same blankness was visible in PR #76 as 130-byte PNGs
      // where the old shots were 1–7KB, and I noted the size change without
      // asking why.
      const live = await page.evaluate((idx: number) => {
        const el = document.querySelector(`[data-contrast-probe="${idx}"]`)
        if (!el) return null
        el.scrollIntoView({ block: "center", inline: "nearest" })
        const r = el.getBoundingClientRect()
        if (
          r.width < 8 ||
          r.height < 8 ||
          r.top < 0 ||
          r.left < 0 ||
          r.bottom > window.innerHeight ||
          r.right > window.innerWidth
        ) {
          return null
        }
        return { x: r.x, y: r.y, width: r.width, height: r.height }
      }, i)
      if (!live) {
        // The element was replaced by a re-render, or will not fit the
        // viewport even centred. Counted, never silently skipped.
        unmeasurable += 1
        continue
      }
      const png = await page.screenshot({
        path: `${SHOTS}/${scheme}/${f.id}/${String(i).padStart(2, "0")}.png`,
        clip: live,
      })
      const isLarge =
        probe.fontSize >= 24 ||
        (probe.fontSize >= 18.66 && probe.fontWeight >= 700)
      const floor = isLarge ? AA_LARGE : AA_BODY
      const ratio = await contrastFromPng(page, png)
      if (ratio < floor) {
        failures.push(
          `${String(i).padStart(2, "0")} ${ratio.toFixed(2)}:1 < ` +
            `${floor}:1 (${probe.fontSize}px/${probe.fontWeight}) ` +
            `"${probe.text}"`,
        )
      }
    }
    await fs.writeFile(
      `${SHOTS}/${scheme}/${f.id}/labels.json`,
      JSON.stringify(texts.map((t) => t.text), null, 1),
    )
    await page.screenshot({
      path: `${SHOTS}/${f.id}.png`,
      clip: { x: box.x, y: box.y, width: box.width, height: box.height },
    })
    // eslint-disable-next-line no-console
    const measured = texts.length - unmeasurable
    // eslint-disable-next-line no-console
    console.log(
      `PROBES ${scheme} ${f.id} tagged=${texts.length} measured=${measured} ` +
        `unmeasurable=${unmeasurable} failures=${failures.length}`,
    )

    // NON-ZERO DENOMINATOR: a core that produced no measurable text has not
    // been measured, and reporting it as passing would be the vacuous green
    // this spec exists to stop.
    // NON-ZERO DENOMINATOR, AND IT IS THE *MEASURED* COUNT, NOT THE TAGGED
    // ONE. A core where everything was unmeasurable has not been measured, and
    // reporting it as passing would be the vacuous green this spec exists to
    // stop — a gate reports its denominator (CLAUDE.md §11).
    expect(
      measured,
      `${f.id} (${scheme}) measured ${measured} of ${texts.length} tagged ` +
        "text elements. Nothing was measured, so nothing can be concluded — " +
        "the Focus did not render, or every box failed to resolve.",
    ).toBeGreaterThan(0)

    await recordResult(`${scheme}:${f.id}`, failures.length, measured)

    if (EXPECTED_FAIL.has(f.id)) {
      // Excused for now. Whether it is STILL failing is checked across both
      // modes by the final test, not here — see RESULTS.
      return
    }

    // Not excused: every measured element meets its floor, in THIS mode. Both
    // payroll cores are deliberately outside EXPECTED_FAIL so a regression in
    // them turns the walk red rather than being absorbed by a list.
    expect(
      failures,
      `${f.id} (${scheme}) has text below the WCAG AA floor:\n  ` +
        failures.join("\n  "),
    ).toEqual([])
  })
  }
 })
}

/**
 * ⚠️ THE EXPECTED-FAIL LIST MAY ONLY SHRINK, AND THIS IS WHAT ENFORCES IT.
 *
 * Ruled by James, 2026-12-11. A core excused from the floor that now meets it
 * in EVERY mode it was measured in has been fixed, and must come off the list —
 * otherwise the list grows stale and stops describing anything, which is the
 * ceiling-with-slack failure in CLAUDE.md §11: it would reject nothing while
 * looking like a constraint.
 *
 * ⚠️ It reads the ledger rather than re-measuring, so it only judges cores this
 * run actually opened. A `PW_FOCUS_ONLY` run says nothing about the cores it
 * skipped, and this test does not pretend otherwise.
 */
test("the expected-fail list may only shrink", async () => {
  const fs = await import("node:fs/promises")
  let data: Record<string, { failures: number; measured: number }> = {}
  try {
    data = JSON.parse(await fs.readFile(RESULTS, "utf8"))
  } catch {
    data = {}
  }

  // NON-ZERO: a ledger with nothing in it would satisfy every check below
  // vacuously, which is exactly the absent-signal shape this guards against.
  expect(
    Object.keys(data).length,
    "no contrast results were recorded, so this ratchet checked nothing",
  ).toBeGreaterThan(0)

  expect(
    EXPECTED_FAIL.size,
    "EXPECTED_FAIL_CEILING has slack, so it has stopped ratcheting",
  ).toBe(EXPECTED_FAIL_CEILING)

  const fixed: string[] = []
  for (const id of EXPECTED_FAIL) {
    const runs = Object.entries(data).filter(([k]) => k.endsWith(`:${id}`))
    if (runs.length === 0) continue // not opened in this run
    const stillFails = runs.some(([, v]) => v.failures > 0)
    if (!stillFails) fixed.push(`${id} (${runs.map(([k]) => k).join(", ")})`)
  }

  expect(
    fixed,
    "these cores are on EXPECTED_FAIL but now meet the floor in every mode " +
      `measured:\n  ${fixed.join("\n  ")}\n` +
      "Delete each from EXPECTED_FAIL and lower EXPECTED_FAIL_CEILING by the " +
      "same number, in the same commit. That is the only direction this list " +
      "moves.",
  ).toEqual([])
})
