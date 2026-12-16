/**
 * The input sheet on paper — the workbook's `Input` tab.
 *
 * ⚠️ **MOCKED AT `apiClient`, NOT AT `focus-api`**, for the reason the status
 * row's tests give: the misc write goes out form-encoded on a POST, and a
 * `URLSearchParams` body under the default JSON content type makes FastAPI
 * report every field missing while the bytes plainly contain them. Mocking the
 * typed wrapper would test the component against my own account of the request.
 */
import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("@/lib/api-client", () => ({
  default: { get: vi.fn(), put: vi.fn(), post: vi.fn() },
}))

import apiClient from "@/lib/api-client"

import { InputSheet } from "./InputSheet"

const get = apiClient.get as unknown as ReturnType<typeof vi.fn>
const post = apiClient.post as unknown as ReturnType<typeof vi.fn>

const COLUMNS = [
  ["dept", "DEPT"], ["file_number", "FILE #"], ["display_name", "NAME"],
  ["reg_hrs", "REG HRS"], ["ot_hrs", "OT HRS"], ["personal_hrs", "PERS HRS"],
  ["sick_hrs", "SICK HRS"], ["bereavement_hrs", "BERV HRS"],
  ["winter_hrs", "Winter Hr."], ["misc_amt", "MISC$"], ["vac_amt", "VAC $"],
  ["vac_hrs", "VAC HRS"], ["union_dues", "UNION DUES $"],
].map(([key, label]) => ({ key, label }))

function row(over: Record<string, unknown>) {
  return {
    dept: "101", file_number: "1", display_name: "A", salaried: false,
    reg_hrs: "40", ot_hrs: "0", personal_hrs: "0", sick_hrs: "0",
    bereavement_hrs: "0", winter_hrs: "0", misc_amt: "0.00", misc_note: null,
    vac_amt: "0.00", vac_hrs: "0", union_dues: "0.00", ...over,
  }
}

const HOURLY = row({ file_number: "1", dept: "101", ot_hrs: "7.01" })
const SALARIED = row({ file_number: "4", dept: "111", salaried: true, reg_hrs: "36" })
const NO_DEPT = row({ file_number: "9", dept: "not recorded" })

const SHEET = {
  week_number: 44,
  week_end_date: "2026-10-31",
  check_date: "2026-11-05",
  status: "calculated",
  columns: COLUMNS,
  groups: [
    { dept: "101", rows: [HOURLY] },
    { dept: "111", rows: [SALARIED] },
    { dept: "not recorded", rows: [NO_DEPT] },
  ],
  rows: [HOURLY, SALARIED, NO_DEPT],
  row_count: 3,
  totals: {
    reg_hrs: "40", ot_hrs: "7.01", personal_hrs: "0", sick_hrs: "0",
    bereavement_hrs: "0", winter_hrs: "0", misc_amt: "0.00",
    vac_amt: "0.00", vac_hrs: "0", union_dues: "0.00",
  },
  without_department: 1,
  unbucketed_pay_types: [],
}

beforeEach(() => {
  vi.clearAllMocks()
  get.mockResolvedValue({ data: SHEET })
  post.mockResolvedValue({ data: { id: "m-1" } })
  // jsdom has no print dialog.
  Object.defineProperty(window, "print", { value: vi.fn(), writable: true })
})

describe("the input sheet", () => {
  it("shows every column the workbook has, including the empty ones", async () => {
    render(<InputSheet weekId="w-1" canEnterMisc={false} />)
    const table = await screen.findByTestId("input-sheet-table")
    for (const c of COLUMNS) {
      expect(within(table).getByText(c.label)).toBeTruthy()
    }
  })

  it("prints 's' for a salaried person rather than their hours", async () => {
    // ⚠️ They have 36 REG hours in the import. The workbook's cell holds `s`,
    // which is why the REG total leaves them out — a cell with `s` in it
    // holds no number.
    render(<InputSheet weekId="w-1" canEnterMisc={false} />)
    const r = await screen.findByTestId("input-row-4")
    expect(within(r).getByText("s")).toBeTruthy()
    expect(within(r).queryByText("36")).toBeNull()
  })

  it("groups by department and names the group it could not place", async () => {
    render(<InputSheet weekId="w-1" canEnterMisc={false} />)
    await screen.findByTestId("input-sheet")
    expect(screen.getByTestId("input-dept-101").textContent).toBe("Dept 101")
    // ⚠️ "Department not recorded", not an empty heading: the reader has to
    // know these people were not placed rather than assume a blank group.
    expect(screen.getByTestId("input-dept-not recorded").textContent).toBe(
      "Department not recorded",
    )
    expect(screen.getByTestId("input-no-dept").textContent).toContain(
      "1 of 3 have no department recorded",
    )
  })

  it("no longer carries NY COVID or WKS PAY at all", async () => {
    // ⚠️ **REMOVED, NOT MARKED UNANSWERED.** They were served as open
    // questions and shown on the page; James ruled both out on 2026-12-16,
    // so there is no column, no note and no trace. A "not produced" line for
    // a column nobody wants is noise that reads as unfinished work.
    render(<InputSheet weekId="w-1" canEnterMisc={false} />)
    const sheet = await screen.findByTestId("input-sheet")
    expect(sheet.textContent).not.toContain("NY COVID")
    expect(sheet.textContent).not.toContain("WKS PAY")
    expect(screen.queryByTestId("input-open-questions")).toBeNull()
  })

  it("warns when the week has hours no column covers", async () => {
    // ⚠️ **THE GUARD ON A COLUMN THAT IS STRUCTURALLY ZERO.** Nothing maps a
    // bereavement pay type into a bucket, so the column would print 0 for
    // ever and read as a quiet week.
    get.mockResolvedValue({
      data: { ...SHEET, unbucketed_pay_types: ["Berv", "Winter"] },
    })
    render(<InputSheet weekId="w-1" canEnterMisc={false} />)
    const said = await screen.findByTestId("input-unbucketed")
    expect(said.textContent).toContain("Berv, Winter")
    expect(said.textContent).toContain("in none of these totals")
  })

  it("records a copy before opening the print dialog", async () => {
    // ⚠️ A copy taken after the dialog could be taken after an edit.
    const user = userEvent.setup()
    render(<InputSheet weekId="w-1" canEnterMisc={false} />)
    await screen.findByTestId("input-sheet")
    await user.click(screen.getByTestId("input-sheet-print"))
    await waitFor(() => expect(window.print).toHaveBeenCalled())
    expect(post.mock.calls[0][0]).toBe(
      "/payroll-reports/weeks/w-1/input-sheet/copies")
    expect((post.mock.calls[0][1] as URLSearchParams).get("left_as")).toBe("printed")
  })

  it("offers no misc entry to a reader who cannot approve", async () => {
    render(<InputSheet weekId="w-1" canEnterMisc={false} />)
    await screen.findByTestId("input-sheet")
    expect(screen.queryByTestId("input-misc-1")).toBeNull()
  })

  it("records a misc amount with its note", async () => {
    const user = userEvent.setup()
    render(<InputSheet weekId="w-1" canEnterMisc />)
    await screen.findByTestId("input-sheet")
    await user.click(screen.getByTestId("input-misc-1"))
    await user.type(screen.getByTestId("input-misc-amount"), "3500.00")
    await user.type(screen.getByTestId("input-misc-note"), "Commission")
    await user.click(screen.getByTestId("input-misc-save"))
    await waitFor(() => expect(post).toHaveBeenCalled())
    const body = post.mock.calls[0][1] as URLSearchParams
    expect(post.mock.calls[0][0]).toBe("/payroll-reports/weeks/w-1/misc")
    expect(body.get("emp_id")).toBe("1")
    expect(body.get("amount")).toBe("3500.00")
    expect(body.get("note")).toBe("Commission")
  })

  it("will not save a misc amount without a note", async () => {
    // ⚠️ The server refuses it too; this is the page not asking.
    const user = userEvent.setup()
    render(<InputSheet weekId="w-1" canEnterMisc />)
    await screen.findByTestId("input-sheet")
    await user.click(screen.getByTestId("input-misc-1"))
    await user.type(screen.getByTestId("input-misc-amount"), "3500.00")
    expect(
      screen.getByTestId("input-misc-save").hasAttribute("disabled"),
    ).toBe(true)
  })

  it("says it could not be read rather than showing an empty week", async () => {
    get.mockRejectedValue(new Error("down"))
    render(<InputSheet weekId="w-1" canEnterMisc={false} />)
    const said = await screen.findByTestId("input-sheet-unread")
    expect(said.textContent).toContain("not the same as an empty week")
    expect(screen.queryByTestId("input-sheet")).toBeNull()
  })
})

describe("printing one sheet when several are mounted", () => {
  it("marks itself for the dialog and unmarks afterwards", async () => {
    // ⚠️ **THE PRINT STYLESHEET SHOWS `.dues-sheet.printing` AND NOTHING
    // ELSE.** The dues sheet and the input sheet share a pane, so without the
    // marker one button printed both and the other printed a blank page —
    // and neither shows up on screen or in a walk, because jsdom has no print
    // dialog and Playwright renders none. This is the only place that can
    // catch it.
    const user = userEvent.setup()
    let classesDuringDialog = ""
    Object.defineProperty(window, "print", {
      value: () => {
        classesDuringDialog =
          document.querySelector('[data-testid="input-sheet"]')?.className ?? ""
      },
      writable: true,
    })
    render(<InputSheet weekId="w-1" canEnterMisc={false} />)
    await screen.findByTestId("input-sheet")
    await user.click(screen.getByTestId("input-sheet-print"))
    await waitFor(() => expect(classesDuringDialog).toContain("printing"))
    // And it is gone again, so the next print does not carry two sheets.
    expect(screen.getByTestId("input-sheet").className).not.toContain("printing")
  })
})
