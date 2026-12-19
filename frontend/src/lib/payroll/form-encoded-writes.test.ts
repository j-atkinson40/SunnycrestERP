/**
 * Every write to a `Form(...)` route carries the form content type.
 *
 * ⚠️ **THIS EXISTS BECAUSE ONE OF THEM DID NOT, AND THE SCREEN SAID NOTHING
 * WAS WRONG.** `setUnionMembership` sent a `URLSearchParams` body with no
 * `Content-Type`, so FastAPI's `Form(...)` parameters all arrived as `None`,
 * the server found nothing to change, and the pane reported *"Nothing was
 * different, so nothing was recorded."* — which reads as a correct answer to
 * a no-op rather than as a failed write.
 *
 * ⚠️ **AND IT COULD NOT HAVE BEEN FOUND EARLIER.** The control was reachable
 * only from a pane that opens off the week table, which lists people with
 * hours that week — so nobody had ever pressed it. The defect surfaced on the
 * first walk that drove it through the UI, minutes after the control became
 * reachable. An unreachable control is an untested one.
 *
 * ⚠️ **ENUMERATED FROM THE SOURCE, NOT LISTED BY NAME — AND THAT MATTERS
 * BECAUSE THERE WERE SIX.** The first version of this file named two
 * functions. An audit of the module then found `approveWeek`,
 * `postPayentryTick`, `postWeeklyDuesCopy`, `postInputSheetCopy`,
 * `postWeekMisc` and `postMonthlyDuesCopy` all missing it, each broken in a
 * way that looked unrelated:
 *
 *   required fields  → 422, visible on screen      (`postWeekMisc`)
 *   optional fields  → SILENTLY IGNORED            (`approveWeek` recorded
 *                      `dues_source = NULL` on every week approved through
 *                      the UI, losing the "entered from the workbook" answer
 *                      with no error anywhere)
 *
 * So this test reads the module and checks every form-encoded writer, which
 * is the only version that catches the seventh.
 */
import { beforeEach, describe, expect, it, vi } from "vitest"

const put = vi.fn()
const post = vi.fn()
vi.mock("@/lib/api-client", () => ({
  default: {
    put: (...a: unknown[]) => { put(...a); return { data: { changed: [] } } },
    post: (...a: unknown[]) => { post(...a); return { data: {} } },
    get: () => ({ data: {} }),
  },
}))

const FORM = "application/x-www-form-urlencoded"

beforeEach(() => {
  put.mockClear()
  post.mockClear()
})

describe("every form-encoded writer, found by reading the module", () => {
  it("⚠️ none is missing the form content type", async () => {
    const src = await import("node:fs").then((fs) =>
      fs.readFileSync("src/lib/payroll/focus-api.ts", "utf8"))

    const starts = [...src.matchAll(/export async function (\w+)\(/g)]
      .map((m) => ({ at: m.index!, name: m[1] }))
    const missing: string[] = []
    let checked = 0
    for (let i = 0; i < starts.length; i++) {
      const body = src.slice(starts[i].at, starts[i + 1]?.at ?? src.length)
      if (!/apiClient\.(post|put)/.test(body)) continue
      if (!(body.includes("form(") || body.includes("URLSearchParams"))) continue
      checked++
      if (!(body.includes("FORM_HEADERS")
            || body.includes("x-www-form-urlencoded"))) {
        missing.push(starts[i].name)
      }
    }
    // ⚠️ **A POSITIVE CONTROL ON THE SCANNER.** "Nothing is missing" is also
    // what a scanner that matches nothing reports. There are form-encoded
    // writers in this module; if this count ever reaches zero the test has
    // stopped looking rather than started passing.
    expect(checked, "the scanner found no form-encoded writers at all")
      .toBeGreaterThan(10)
    expect(missing,
      "these send a form body with no form content type, so the route's "
      + "Form(...) fields arrive empty — a 422 if required, and SILENTLY "
      + "IGNORED if optional").toEqual([])
  })


  it("⚠️ setUnionMembership sends the form content type", async () => {
    const api = await import("./focus-api")
    await api.setUnionMembership("emp-1", { is_union_member: true })
    expect(put).toHaveBeenCalledTimes(1)
    const [, , config] = put.mock.calls[0] as [string, unknown, { headers?: Record<string, string> }]
    expect(config?.headers?.["Content-Type"],
      "without this the server parses no fields and the write is a silent no-op")
      .toBe(FORM)
  })

  it("setEmployeeStatus sends it too — the one that always did", async () => {
    const api = await import("./focus-api")
    await api.setEmployeeStatus("emp-1", {
      status: "left", since: "2026-01-29", reason: "last paid then",
    })
    const [, , config] = put.mock.calls[0] as [string, unknown, { headers?: Record<string, string> }]
    expect(config?.headers?.["Content-Type"]).toBe(FORM)
  })

  it("⚠️ the body is form-encoded, not JSON", async () => {
    // A JSON body with a form content type would be refused by the route and
    // is a different failure from the one above; both would look like "the
    // save did nothing" on screen.
    const api = await import("./focus-api")
    await api.setUnionMembership("emp-1", { is_union_member: false })
    const [, body] = put.mock.calls[0] as [string, URLSearchParams]
    expect(String(body)).toContain("is_union_member=false")
  })
})
