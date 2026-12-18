/**
 * The weekly dues sheet — the workbook's Dues tab on screen and on paper.
 *
 * James, 2026-12-14: *"Her workbook's weekly dues detail goes to Tom and her.
 * Today Bridgeable shows it on screen only, so this needs a print view."*
 *
 * ⚠️ **THE COLUMNS COME FROM THE SERVER AND THE TEST PROVES IT.** The sheet
 * renders whatever `columns` the report declares, in that order — so a column
 * added to `weekly_dues_detail` appears here without a frontend change, and a
 * column list written into the page would be a second source of truth about
 * what the workbook says.
 *
 * ⚠️ **RECORD THE COPY, THEN PRINT.** If the record fails the print must not
 * happen — a sheet that left with no copy of it is the gap the copy exists to
 * close. Asserted by failing the post and checking `window.print` was never
 * called.
 */
import { render, screen, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("@/lib/api-client", () => ({
  default: { get: vi.fn(), post: vi.fn() },
}))

import apiClient from "@/lib/api-client"

import { WeeklyDuesSheet } from "./WeeklyDuesSheet"

/** The columns `weekly_dues_detail` declares, in its order. */
const COLUMNS = [
  { key: "file_number", label: "File #" },
  { key: "display_name", label: "Name" },
  { key: "dept", label: "Dept" },
  { key: "dues_wage", label: "Dues wage" },
  { key: "dues_hours", label: "Dues hours" },
  { key: "component_a", label: "a (pct)" },
  { key: "component_b", label: "b (cap)" },
  { key: "component_c", label: "c (per hr)" },
  { key: "binds", label: "Binds" },
  { key: "initiation_fee", label: "Initiation" },
  { key: "dues", label: "Dues" },
]

/** Hand-proven in `test_weekly_dues_report.py` against spec §3. */
const SHEET = {
  week_number: 49,
  week_end_date: "2026-12-05",
  check_date: "2026-12-10",
  status: "imported",
  columns: COLUMNS,
  members: [
    {
      employee_id: "e-1", file_number: "9101", display_name: "Alder",
      dept: "PRECAST", dues_wage: "1200.00", dues_hours: "40",
      component_a: "17.40", component_b: "19.38", component_c: "0.80",
      binds: "a", initiation_fee: "0.00", dues: "18.20",
    },
    {
      employee_id: "e-2", file_number: "9102", display_name: "Birch",
      dept: "PRECAST", dues_wage: "600.00", dues_hours: "20",
      component_a: "8.70", component_b: "19.38", component_c: "0.40",
      binds: "a", initiation_fee: "0.00", dues: "9.10",
    },
  ],
  members_total: 2,
  members_paying: 2,
  total_dues: "27.30",
  total_dues_hours: "60",
  total_dues_wage: "1800",
  deductions: [
    { name: "Alder", file_number: "9101", dues: "18.20" },
    { name: "Birch", file_number: "9102", dues: "9.10" },
  ],
  basis: {
    sentence: "Dues are the lower of a percentage of the dues wage and a cap, plus a per-hour amount.",
    percent: "1.45%",
    cap_multiplier: "0.6461",
    per_hour: "0.02",
    rule_set_effective: "2026-11-09",
  },
}

const get = apiClient.get as unknown as ReturnType<typeof vi.fn>
const post = apiClient.post as unknown as ReturnType<typeof vi.fn>

beforeEach(() => {
  vi.clearAllMocks()
  get.mockResolvedValue({ data: SHEET })
  post.mockResolvedValue({ data: { id: "c-1", left_as: "printed", made_at: null, renderer: "weekly_dues_print", renderer_version: "1" } })
  vi.stubGlobal("print", vi.fn())
})

describe("the weekly dues sheet", () => {
  it("⚠️ renders the columns the SERVER declared, in its order", async () => {
    render(<WeeklyDuesSheet weekId="w-1" canMarkSent />)

    const sheet = await screen.findByTestId("weekly-dues-sheet")
    // ⚠️ Its own heading. The pane above it now holds two sheets and names
    // neither, so this is the only thing that says which sheet this is.
    expect(screen.getByTestId("weekly-dues-heading").textContent).toBe(
      "Week 49 dues",
    )
    expect(sheet).toHaveTextContent("2 of 2 paying")

    const headers = screen
      .getByTestId("weekly-dues-table")
      .querySelectorAll("thead th")
    expect([...headers].map((h) => h.textContent)).toEqual(
      COLUMNS.map((c) => c.label),
    )
    // The A/B/C working is on the sheet, which is what it is for.
    expect(sheet).toHaveTextContent("a (pct)")
    expect(sheet).toHaveTextContent("17.40")
    expect(sheet).toHaveTextContent("19.38")
    expect(sheet).toHaveTextContent("0.80")
  })

  it("⚠️ an added column appears with no frontend change", async () => {
    /* The point of serving the declaration: `weekly_dues_detail` gaining a
       column must not need this component edited, and a column list written
       here would be a second answer to what the workbook says. */
    get.mockResolvedValue({
      data: {
        ...SHEET,
        columns: [...COLUMNS, { key: "ot_rate_used", label: "OT rate" }],
        members: SHEET.members.map((m) => ({ ...m, ot_rate_used: "45.00" })),
      },
    })
    render(<WeeklyDuesSheet weekId="w-1" canMarkSent />)

    const headers = await screen.findByTestId("weekly-dues-table")
    expect(headers).toHaveTextContent("OT rate")
    expect(headers).toHaveTextContent("45.00")
  })

  it("⚠️ the deduction list is payers only, and totals the same money", async () => {
    get.mockResolvedValue({
      data: {
        ...SHEET,
        members_paying: 1,
        deductions: [{ name: "Alder", file_number: "9101", dues: "18.20" }],
      },
    })
    render(<WeeklyDuesSheet weekId="w-1" canMarkSent />)

    await screen.findByTestId("weekly-dues-sheet")
    // Both members stay on the SHEET; one is on the DEDUCTION LIST.
    expect(screen.getAllByTestId("weekly-dues-row")).toHaveLength(2)
    expect(screen.getAllByTestId("weekly-dues-deduction")).toHaveLength(1)
    expect(screen.getByTestId("weekly-dues-deductions")).toHaveTextContent(
      "Alder",
    )
  })

  it("⚠️ the formula travels with the figures, from the rule set", async () => {
    /* A page that hard-coded "1.45%" would keep saying it after the rate
       changed — the rule set is effective-dated. */
    render(<WeeklyDuesSheet weekId="w-1" canMarkSent />)
    const basis = await screen.findByTestId("weekly-dues-basis")
    expect(basis).toHaveTextContent("1.45%")
    expect(basis).toHaveTextContent("0.6461")
    expect(basis).toHaveTextContent("Rules in force from 2026-11-09")
  })

  it("records the copy BEFORE printing", async () => {
    render(<WeeklyDuesSheet weekId="w-1" canMarkSent />)
    ;(await screen.findByTestId("weekly-dues-print")).click()

    await waitFor(() => expect(post).toHaveBeenCalled())
    const [url, body] = post.mock.calls[0]
    expect(url).toContain("/weeks/w-1/weekly-dues/copies")
    expect(String(body)).toContain("left_as=printed")
    // ⚠️ No figures in the body — the server rebuilds them.
    expect(String(body)).not.toContain("27.30")
    await waitFor(() => expect(window.print).toHaveBeenCalled())
  })

  it("⚠️ a failed copy means NO print", async () => {
    /* The ordering is the whole point. Printing first would make "it left with
       no copy" the common case whenever the request failed. */
    post.mockRejectedValue(new Error("nope"))
    render(<WeeklyDuesSheet weekId="w-1" canMarkSent />)
    ;(await screen.findByTestId("weekly-dues-print")).click()

    await screen.findByTestId("weekly-dues-action-failed")
    expect(window.print).not.toHaveBeenCalled()
  })

  it("⚠️ marking sent is hidden without approve, and needs a method", async () => {
    const { unmount } = render(
      <WeeklyDuesSheet weekId="w-1" canMarkSent={false} />,
    )
    await screen.findByTestId("weekly-dues-sheet")
    // Printing is reading; it stays.
    expect(screen.getByTestId("weekly-dues-print")).toBeInTheDocument()
    expect(screen.queryByTestId("weekly-dues-mark-sent")).toBeNull()
    unmount()

    render(<WeeklyDuesSheet weekId="w-1" canMarkSent />)
    const mark = await screen.findByTestId("weekly-dues-mark-sent")
    // ⚠️ `record_copy` refuses "sent" with no method; this stops the pointless
    // round trip rather than replacing the server's check.
    expect(mark).toBeDisabled()
  })

  it("⚠️ a week with no members says so rather than rendering an empty sheet", async () => {
    get.mockResolvedValue({ data: { ...SHEET, members: [], deductions: [] } })
    render(<WeeklyDuesSheet weekId="w-1" canMarkSent />)

    expect(await screen.findByTestId("weekly-dues-empty")).toHaveTextContent(
      /No members on week 49 yet/i,
    )
    expect(screen.queryByTestId("weekly-dues-sheet")).toBeNull()
  })

  it("⚠️ a sheet that could not be read says so, not nothing", async () => {
    get.mockRejectedValue(new Error("down"))
    render(<WeeklyDuesSheet weekId="w-1" canMarkSent />)

    expect(await screen.findByTestId("weekly-dues-failed")).toHaveTextContent(
      /could not be read/i,
    )
  })
})

describe("an approved week", () => {
  it("⚠️ can still be PRINTED when marking sent is gone", async () => {
    /* James, 2026-12-18: "an approved past week opens read-only but can still
       print its reports. Susan needs to reprint old weeks when the union
       asks." The week Focus passes `canMarkSent={!locked}`, so an approved
       week arrives here with it false — and printing must survive that,
       because printing is reading.

       ⚠️ Asserted TOGETHER rather than in two tests: "Print is present" alone
       would pass on a sheet where nothing was gated at all, which is the
       opposite defect and indistinguishable from inside that assertion. */
    render(<WeeklyDuesSheet weekId="w-1" canMarkSent={false} />)
    await screen.findByTestId("weekly-dues-sheet")

    expect(screen.getByTestId("weekly-dues-print")).toBeInTheDocument()
    expect(screen.queryByTestId("weekly-dues-mark-sent")).toBeNull()
  })
})
