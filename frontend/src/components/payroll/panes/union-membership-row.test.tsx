/**
 * The union membership row — the entrance `r249` shipped without.
 *
 * ⚠️ **MOCKED AT `apiClient`, NOT AT `focus-api`**, for the reason the status
 * row's tests give: the write goes out form-encoded on a PUT, and a
 * `URLSearchParams` body under `apiClient`'s default JSON content type makes
 * FastAPI report every field missing while the bytes plainly contain them.
 * Mocking the typed wrapper would test the component against my own account of
 * the request. These assert the method, the URL and the encoded body.
 */
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("@/lib/api-client", () => ({
  default: { get: vi.fn(), put: vi.fn(), post: vi.fn() },
}))

import apiClient from "@/lib/api-client"

import { UnionMembershipRow } from "./UnionMembershipRow"

const get = apiClient.get as unknown as ReturnType<typeof vi.fn>
const put = apiClient.put as unknown as ReturnType<typeof vi.fn>

/** Davis's shape: a union hire whose dues have not started, so the register
 *  has never marked him a member and nothing is recorded. */
const DAVIS = {
  employee_id: "emp-37",
  file_number: "37",
  display_name: "Hire, New",
  is_union_member: false,
  union_join_date: null,
  probation_end_date: null,
  dues_card_signed_date: null,
  initiation_fee_due: false,
  initiation_fee_paid_date: null,
}

function body(call: unknown[]): URLSearchParams {
  return call[1] as URLSearchParams
}

beforeEach(() => {
  vi.clearAllMocks()
  get.mockResolvedValue({ data: DAVIS })
  put.mockResolvedValue({ data: { ...DAVIS, changed: [] } })
})

describe("the union membership row", () => {
  it("shows an unrecorded date as 'not recorded', never as a blank", async () => {
    render(<UnionMembershipRow employeeId="emp-37" readOnly />)
    await screen.findByTestId("union-row")
    // ⚠️ **ASSERTED ON THE FIELD, NOT ON THE ROW, AND A BREAK TEST SAID WHY.**
    // Rendering a null as `""` left this green: the row also contains the
    // note "A blank date is not recorded", so a whole-row `toContain` matched
    // the explanation of the fact rather than the fact. CLAUDE.md §11, a
    // check passing for a reason unrelated to what it claims.
    expect(
      screen.getByTestId("union-probation_end_date-value").textContent,
    ).toBe("not recorded")
  })

  it("says a blank does not block dues", async () => {
    // ⚠️ Three empty date fields look like three unmet conditions. None of
    // them blocks dues, and saying so is what stops somebody filling them in
    // to "unblock" a person who was never blocked.
    render(<UnionMembershipRow employeeId="emp-37" readOnly={false} />)
    const note = await screen.findByTestId("union-row-note")
    expect(note.textContent).toContain("does not stop dues")
    expect(note.textContent).toContain("Union membership is what decides them")
  })

  it("records a probation end date, and sends only that field", async () => {
    // ⚠️ **THE CASE THIS ROW WAS BUILT FOR.** Sending all three dates would
    // turn the two untouched empty fields into clears, which the server
    // honours because clearing is a real request.
    const user = userEvent.setup()
    put.mockResolvedValue({
      data: { ...DAVIS, probation_end_date: "2026-12-18",
              changed: ["probation_end_date"] },
    })
    render(<UnionMembershipRow employeeId="emp-37" readOnly={false} />)
    await screen.findByTestId("union-row")

    await user.type(screen.getByTestId("union-probation_end_date"), "2026-12-18")
    await user.click(await screen.findByTestId("union-save"))

    await waitFor(() => expect(put).toHaveBeenCalled())
    const sent = body(put.mock.calls[0])
    expect(put.mock.calls[0][0]).toBe(
      "/payroll-reports/employees/emp-37/union")
    expect(sent.get("probation_end_date")).toBe("2026-12-18")
    expect(sent.has("union_join_date")).toBe(false)
    expect(sent.has("dues_card_signed_date")).toBe(false)
  })

  it("clears a date with an empty value, which is a different request", async () => {
    const user = userEvent.setup()
    get.mockResolvedValue({
      data: { ...DAVIS, dues_card_signed_date: "2026-12-01" },
    })
    put.mockResolvedValue({
      data: { ...DAVIS, changed: ["dues_card_signed_date"] },
    })
    render(<UnionMembershipRow employeeId="emp-37" readOnly={false} />)
    await screen.findByTestId("union-row")

    await user.clear(screen.getByTestId("union-dues_card_signed_date"))
    await user.click(await screen.findByTestId("union-save"))

    await waitFor(() => expect(put).toHaveBeenCalled())
    // ⚠️ `""` on the wire is the clear. Omitting it would mean "leave alone",
    // and the two must stay distinguishable.
    expect(body(put.mock.calls[0]).get("dues_card_signed_date")).toBe("")
  })

  it("turns membership on without touching the dates", async () => {
    const user = userEvent.setup()
    render(<UnionMembershipRow employeeId="emp-37" readOnly={false} />)
    await screen.findByTestId("union-row")
    await user.click(screen.getByTestId("union-toggle"))
    await waitFor(() => expect(put).toHaveBeenCalled())
    const sent = body(put.mock.calls[0])
    expect(sent.get("is_union_member")).toBe("true")
    expect(sent.has("probation_end_date")).toBe(false)
  })

  it("says when nothing was different rather than implying a save", async () => {
    const user = userEvent.setup()
    put.mockResolvedValue({ data: { ...DAVIS, changed: [] } })
    render(<UnionMembershipRow employeeId="emp-37" readOnly={false} />)
    await screen.findByTestId("union-row")
    await user.click(screen.getByTestId("union-fee-toggle"))
    const said = await screen.findByTestId("union-row-said")
    expect(said.textContent).toContain("Nothing was different")
  })

  it("offers no control at all to a reader who cannot approve", async () => {
    render(<UnionMembershipRow employeeId="emp-37" readOnly />)
    await screen.findByTestId("union-row")
    expect(screen.queryByTestId("union-toggle")).toBeNull()
    expect(screen.queryByTestId("union-probation_end_date")).toBeNull()
    expect(screen.queryByTestId("union-save")).toBeNull()
  })

  it("says it could not be read rather than showing nothing recorded", async () => {
    // ⚠️ A failed read and an empty record render identically unless one of
    // them says so, and only one of them means "go and look".
    get.mockRejectedValue(new Error("down"))
    render(<UnionMembershipRow employeeId="emp-37" readOnly={false} />)
    const said = await screen.findByTestId("union-row-unread")
    expect(said.textContent).toContain("not the same as")
    expect(screen.queryByTestId("union-row")).toBeNull()
  })
})
