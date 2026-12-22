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

/** ⚠️ A capture smaller than this, or flatter than FLAT_EPSILON, is REFUSED
 *  rather than scored — see `contrastFromPng`. The element filter already
 *  requires 8x8 CSS px, so a clip below 3px means the coordinates were wrong,
 *  not that the text is tiny. FLAT_EPSILON is well under the luminance gap of
 *  any real glyph against any real surface: the lowest ratio this spec has ever
 *  measured on a genuine element is 1.13:1, which is a gap of ~0.007. */
const MIN_PROBE_PX = 3
const FLAT_EPSILON = 1e-4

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
  return page.evaluate(async (args: {
    b64: string
    MIN_PROBE_PX: number
    FLAT_EPSILON: number
  }) => {
    const { b64, MIN_PROBE_PX, FLAT_EPSILON } = args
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

    // ⚠️ A DEGENERATE CAPTURE IS REFUSED, NOT SCORED. Ruled by James,
    // 2026-12-11, after the near-miss this spec nearly reported as a finding:
    // a flat image has darkest == lightest, which arithmetically yields
    // exactly 1.00:1 — indistinguishable from catastrophically bad contrast and
    // in fact a BLANK PHOTOGRAPH. Eighteen of twenty-eight elements on
    // `weekly-payroll` were reported below the floor at precisely 1.00 by a
    // capture bug, contradicting a premise James had stated. Returning a number
    // for an image that cannot carry one is the whole defect, so the reader
    // now throws and the walk goes red on the INSTRUMENT rather than on the
    // Focus. A blank capture can neither pass nor fail anything.
    if (bmp.width < MIN_PROBE_PX || bmp.height < MIN_PROBE_PX) {
      throw new Error(
        `DEGENERATE CAPTURE: ${bmp.width}x${bmp.height}px is below the ` +
          `${MIN_PROBE_PX}px floor — too little image to read a contrast ` +
          "ratio from. This is a capture fault, not a contrast result.",
      )
    }

    let lo = 1
    let hi = 0
    let opaque = 0
    for (let i = 0; i < data.length; i += 4) {
      if (data[i + 3] < 255) continue // ignore transparent edges
      opaque += 1
      const l = lum(data[i], data[i + 1], data[i + 2])
      if (l < lo) lo = l
      if (l > hi) hi = l
    }
    if (opaque === 0) {
      throw new Error(
        "DEGENERATE CAPTURE: every pixel is transparent — nothing was " +
          "photographed. This is a capture fault, not a contrast result.",
      )
    }
    if (hi - lo < FLAT_EPSILON) {
      throw new Error(
        `DEGENERATE CAPTURE: the image is FLAT (darkest and lightest ` +
          `luminance differ by ${(hi - lo).toFixed(5)}, under ` +
          `${FLAT_EPSILON}). A flat image scores exactly 1.00:1, which looks ` +
          "like the worst possible contrast and is actually a blank " +
          "photograph. This is a capture fault, not a contrast result.",
      )
    }
    return (hi + 0.05) / (lo + 0.05)
  }, { b64: png.toString("base64"), MIN_PROBE_PX, FLAT_EPSILON })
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

// ⚠️ **THE BUDGET, RAISED BECAUSE 33s OF 60s IS NOT A MARGIN.** The
// suite-wide ceiling in `playwright.local.config.ts` is 60 s and is a ceiling
// on a HANG for every other walk — it should stay tight there. Each contrast
// case signs in, opens a Focus, waits for the network to settle and then
// measures EVERY text element one by one; measured 2026-12-21, the fourteen
// light cases ran 33.1–34.1 s apiece. `books-review (triageQueue) · dark`
// then took 1.3 m and was killed at 60 s — not a contrast violation, a
// stopwatch one. Raised per spec rather than globally, same as the register
// parse in `register-match-walkthrough`.
test.setTimeout(180_000)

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

    // ⚠️ THE EXCUSAL IS LIGHT-MODE ONLY. Ruled by James, 2026-12-11: "assert
    // every core in dark mode; the expected-fail list applies to light mode
    // only and may only shrink." Measured the same day: all thirteen cores
    // meet the floor in DARK and eleven miss it in LIGHT, so the open contrast
    // item is a light-mode problem and dark has nothing to excuse. Asserting
    // dark strictly means a dark-mode regression in ANY Focus turns the walk
    // red, not only in the payroll two.
    if (scheme === "light" && EXPECTED_FAIL.has(f.id)) {
      // ⚠️ THE RATCHET: an excused core that now meets the floor in light has
      // been fixed and must come OFF the list, or the list grows stale and
      // stops describing anything — the ceiling-with-slack failure in
      // CLAUDE.md §11, which rejects nothing while looking like a constraint.
      expect(
        failures.length,
        `${f.id} is on EXPECTED_FAIL but all ${measured} of its measured ` +
          "text elements now meet the floor in LIGHT mode. Delete it from " +
          "EXPECTED_FAIL and lower EXPECTED_FAIL_CEILING by one, in the same " +
          "commit — that is the only direction this list moves.",
      ).toBeGreaterThan(0)
      return
    }

    // Everything else — every core in dark, and the unexcused cores in light.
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
 * ⚠️ THE CONTROL FOR THE DEGENERATE-CAPTURE REFUSAL. Ruled by James,
 * 2026-12-11: the reader must error on a blank image "with a control proving a
 * blank capture errors".
 *
 * Without this the refusal is an untested branch, and an untested branch that
 * guards a measurement is the shape CLAUDE.md §11 calls documentation rather
 * than coverage. It is asserted in BOTH directions: a flat image must throw,
 * and a two-tone image of the same size must return a sane ratio — so the
 * check is proven to reject blankness specifically, rather than everything.
 *
 * The images are built in the page with OffscreenCanvas and encoded to real
 * PNG bytes, so they travel the same path a probe screenshot does.
 */
test("the contrast reader refuses a blank capture and reads a real one", async ({
  page,
}) => {
  await page.goto("about:blank")

  async function pngOf(kind: "flat" | "two-tone" | "tiny"): Promise<Buffer> {
    const b64 = await page.evaluate(async (k: string) => {
      const size = k === "tiny" ? 2 : 20
      const canvas = new OffscreenCanvas(size, size)
      const ctx = canvas.getContext("2d")
      if (!ctx) throw new Error("no 2d context")
      ctx.fillStyle = "#808080"
      ctx.fillRect(0, 0, size, size)
      if (k === "two-tone") {
        // Black on white: a ratio any real glyph would envy.
        ctx.fillStyle = "#ffffff"
        ctx.fillRect(0, 0, size, size)
        ctx.fillStyle = "#000000"
        ctx.fillRect(0, 0, size, Math.floor(size / 2))
      }
      const blob = await canvas.convertToBlob({ type: "image/png" })
      const buf = new Uint8Array(await blob.arrayBuffer())
      let out = ""
      for (const byte of buf) out += String.fromCharCode(byte)
      return btoa(out)
    }, kind)
    return Buffer.from(b64, "base64")
  }

  // A flat image is REFUSED, not scored 1.00:1.
  await expect(contrastFromPng(page, await pngOf("flat"))).rejects.toThrow(
    /DEGENERATE CAPTURE.*FLAT/s,
  )

  // Too small to read is refused on its own terms.
  await expect(contrastFromPng(page, await pngOf("tiny"))).rejects.toThrow(
    /DEGENERATE CAPTURE/,
  )

  // THE OTHER DIRECTION, so the refusal is not simply "reject everything":
  // black on white is 21:1, the WCAG maximum.
  const real = await contrastFromPng(page, await pngOf("two-tone"))
  expect(real).toBeGreaterThan(20)
  expect(real).toBeLessThanOrEqual(21.1)
})
