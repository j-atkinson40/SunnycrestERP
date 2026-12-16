/**
 * The month's dues per member on paper — the workbook's `Sheet1`.
 *
 * ⚠️ Mocked at `apiClient` for the reason the other payroll print views give:
 * the copy write goes out form-encoded on a POST.
 */
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("@/lib/api-client", () => ({
  default: { get: vi.fn(), put: vi.fn(), post: vi.fn() },
}))

import apiClient from "@/lib/api-client"

import { MonthlyDuesSheet } from "./MonthlyDuesSheet"

const get = apiClient.get as unknown as ReturnType<typeof vi.fn>
const post = apiClient.post as unknown as ReturnType<typeof vi.fn>

/** September 2026, as the real register produces it — the figures the
 *  workbook's `Sheet1` carries, to the cent. */
const SEPTEMBER = {
  year: 2026,
  month: 9,
  month_name: "September",
  first_check_date: "2026-09-01",
  last_check_date: "2026-09-30",
  members: [
    { emp_id: "1", person: "Dec", dues: "78.29", check_count: 4 },
    { emp_id: "3", person: "Skutt", dues: "70.42", check_count: 4 },
    { emp_id: "25", person: "Stevenson", dues: "70.90", check_count: 3 },
  ],
  member_count: 3,
  total_dues: "219.61",
  check_dates: ["2026-09-03", "2026-09-10", "2026-09-17", "2026-09-24"],
}

beforeEach(() => {
  vi.clearAllMocks()
  get.mockResolvedValue({ data: SEPTEMBER })
  post.mockResolvedValue({ data: { id: "c-1" } })
  Object.defineProperty(window, "print", { value: vi.fn(), writable: true })
})

describe("the month's dues by member", () => {
  it("lists each member and the server's total", async () => {
    // ⚠️ The TOTAL IS THE SERVER'S. A page that summed its own rows would be
    // a second producer of the figure that must match the R-115's Total
    // Remittance.
    render(<MonthlyDuesSheet year={2026} month={9} />)
    await screen.findByTestId("monthly-dues-sheet")
    expect(screen.getByTestId("monthly-dues-1").textContent).toContain("78.29")
    expect(screen.getByTestId("monthly-dues-3").textContent).toContain("70.42")
    expect(screen.getByTestId("monthly-dues-total").textContent).toContain("219.61")
  })

  it("carries the check count, which the workbook has no column for", async () => {
    // ⚠️ Three checks in a four-check month is somebody who missed one —
    // a fact about the month rather than an error, and the first question a
    // reader asks of an odd figure. Off the paper, on the screen.
    render(<MonthlyDuesSheet year={2026} month={9} />)
    const row = await screen.findByTestId("monthly-dues-25")
    expect(row.textContent).toContain("3")
    expect(screen.getByTestId("monthly-dues-sheet").textContent).toContain(
      "4 check dates",
    )
  })

  it("says a month with nothing deducted is a real answer", async () => {
    get.mockResolvedValue({
      ...{ data: { ...SEPTEMBER, members: [], member_count: 0,
                   total_dues: "0.00", check_dates: [] } },
    })
    render(<MonthlyDuesSheet year={2026} month={1} />)
    const said = await screen.findByTestId("monthly-dues-empty")
    expect(said.textContent).toContain("That is a real answer")
    expect(said.textContent).toContain("may not be loaded yet")
  })

  it("records a copy before opening the print dialog", async () => {
    const user = userEvent.setup()
    render(<MonthlyDuesSheet year={2026} month={9} />)
    await screen.findByTestId("monthly-dues-sheet")
    await user.click(screen.getByTestId("monthly-dues-print"))
    await waitFor(() => expect(window.print).toHaveBeenCalled())
    expect(post.mock.calls[0][0]).toBe(
      "/payroll-reports/months/2026/9/dues-by-member/copies")
  })

  it("says it could not be read rather than showing a month with none", async () => {
    get.mockRejectedValue(new Error("down"))
    render(<MonthlyDuesSheet year={2026} month={9} />)
    const said = await screen.findByTestId("monthly-dues-unread")
    expect(said.textContent).toContain("not the same as a month with none")
  })
})
