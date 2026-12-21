/**
 * The roster list and the person pane — what a person READS there.
 *
 * ⚠️ **THESE EXIST BECAUSE THE WALK CANNOT SEE WORDING.** `person-walkthrough`
 * proves the surface is reachable and that a write lands. It cannot prove that
 * a row with no recorded status says "Not recorded" rather than "Working",
 * because the walk's fixture has no statuses either way and both would render
 * a row.
 *
 * And that distinction is the whole reason this surface was built: on
 * production all 30 roster rows carry `payroll_status = NULL` with
 * `active = true`, and six of those people had left. A list that read `active`
 * would have said thirty people were at work.
 */
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

/** ⚠️ **DECLARED INSIDE THE FACTORY, NOT ABOVE IT.** `vi.mock` is hoisted to
 *  the top of the file, so a factory closing over a `const` declared above it
 *  throws "Cannot access 'api' before initialization" — and the whole file
 *  reports as "no tests" rather than as a failure. `vi.hoisted` is the one
 *  way to share the handles. */
const api = vi.hoisted(() => ({
  listPeople: vi.fn(),
  listMissingFromRoster: vi.fn(),
  addPersonFromRegister: vi.fn(),
  getPerson: vi.fn(),
  getEmployeeStatus: vi.fn(),
  setEmployeeStatus: vi.fn(),
  getUnionMembership: vi.fn(),
  setUnionMembership: vi.fn(),
}))
vi.mock("@/lib/payroll/focus-api", () => api)

import { PeopleList, statusLabel, weeksSincePaid } from "./PeopleList"
import { PersonPane } from "./PersonPane"

function row(over: Record<string, unknown> = {}) {
  return {
    employee_id: "emp-10", file_number: "10", display_name: "Mclaurin, A",
    dept: "PRECAST", active: true, payroll_status: null,
    payroll_status_since: null, is_union_member: false, last_paid: "2026-10-02",
    ...over,
  }
}

const TODAY = new Date("2026-12-19T00:00:00")

beforeEach(() => {
  vi.clearAllMocks()
  // ⚠️ Default to nobody missing, so the EXISTING tests describe the ordinary
  // roster rather than silently acquiring a new section.
  api.listMissingFromRoster.mockResolvedValue([])
  api.getEmployeeStatus.mockResolvedValue(
    { status: null, since: null, history: [] })
  api.getUnionMembership.mockResolvedValue(
    { is_union_member: false, union_join_date: null, probation_end_date: null,
      dues_card_signed_date: null, initiation_fee_due: false })
})

describe("the roster list", () => {
  it("⚠️ says 'Not recorded', never 'Working', when nobody has recorded one",
     async () => {
    api.listPeople.mockResolvedValue([row()])
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    const list = await screen.findByTestId("people-list")
    expect(list).toHaveTextContent("Not recorded")
    // `active` is a different column with a different meaning and it is true.
    // A screen that read it would say the opposite of the truth here.
    expect(list).not.toHaveTextContent("Working")
  })

  it("maps each recorded status to plain words", () => {
    expect(statusLabel(row({ payroll_status: "left" }))).toBe("Left")
    expect(statusLabel(row({ payroll_status: "workers_comp" })))
      .toBe("On workers' comp")
    expect(statusLabel(row({ payroll_status: "leave" }))).toBe("On leave")
    expect(statusLabel(row({ payroll_status: "active" }))).toBe("Working")
    expect(statusLabel(row({ payroll_status: null }))).toBe("Not recorded")
  })

  it("⚠️ flags somebody not paid for weeks with no status recorded", async () => {
    // 2026-10-02 to 2026-12-19 is 11 weeks. This is the signal that would have
    // surfaced the six leavers: a date beside an empty status.
    api.listPeople.mockResolvedValue([row()])
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    expect(await screen.findByTestId("stale-10"))
      .toHaveTextContent("11 weeks ago, no status recorded")
  })

  it("⚠️ shows WHEN a status was recorded, not only what it is", async () => {
    // Six leavers with six different dates. A column reading "Left" six times
    // confirms none of them, and the date is already in the row.
    api.listPeople.mockResolvedValue(
      [row({ payroll_status: "left", payroll_status_since: "2026-10-09" })])
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    expect(await screen.findByTestId("since-10"))
      .toHaveTextContent("since Oct 9, 2026")
  })

  it("shows no date line when no status has been recorded", async () => {
    // ⚠️ The positive control. A "since" that renders unconditionally would
    // read "since" with nothing after it on all 30 production rows.
    api.listPeople.mockResolvedValue([row()])
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    await screen.findByTestId("people-list")
    expect(screen.queryByTestId("since-10")).toBeNull()
  })

  it("does NOT flag somebody whose status has been recorded", async () => {
    // ⚠️ The positive control on the flag. Once James records "left" the row
    // is answered, and a warning that stays is a warning people stop reading.
    api.listPeople.mockResolvedValue(
      [row({ payroll_status: "left", payroll_status_since: "2026-10-09" })])
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    await screen.findByTestId("people-list")
    expect(screen.queryByTestId("stale-10")).toBeNull()
  })

  it("does not flag somebody paid last week", async () => {
    api.listPeople.mockResolvedValue([row({ last_paid: "2026-12-11" })])
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    await screen.findByTestId("people-list")
    expect(screen.queryByTestId("stale-10")).toBeNull()
  })

  it("counts weeks from the given day, never from the clock", () => {
    expect(weeksSincePaid("2026-12-12", TODAY)).toBe(1)
    expect(weeksSincePaid("2026-10-02", TODAY)).toBe(11)
    expect(weeksSincePaid(null, TODAY)).toBeNull()
  })

  it("names the roster's size and says it is everyone", async () => {
    api.listPeople.mockResolvedValue([row(), row({ employee_id: "e2", file_number: "11" })])
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    expect(await screen.findByTestId("people-list"))
      .toHaveTextContent("2 on the roster · everyone, not only this week")
  })

  it("says the roster could not be read rather than showing an empty one",
     async () => {
    // ⚠️ An empty table and a failed read look identical, and the first is a
    // claim ("nobody is on the roster") the screen is not entitled to make.
    api.listPeople.mockRejectedValue(new Error("nope"))
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    expect(await screen.findByTestId("people-unread"))
      .toHaveTextContent("could not be read")
    expect(screen.queryByTestId("people-list")).toBeNull()
  })
})

describe("the person pane", () => {
  function person(over: Record<string, unknown> = {}) {
    return {
      employee_id: "emp-19", file_number: "19", display_name: "Klock, S",
      dept: null, dept_source: null, active: true, payroll_status: null,
      payroll_status_since: null, hire_date: null, is_union_member: false,
      union_join_date: null, probation_end_date: null,
      dues_card_signed_date: null, initiation_fee_due: false,
      last_paid: null, recent_weeks: [], reg_rate: null, ot_rate: null,
      ...over,
    }
  }

  it("⚠️ opens for somebody who has never been paid", async () => {
    // The whole point. #19 Klock had no hours on any open week, so no week
    // could reach her — and she is exactly who needed a status recorded.
    api.getPerson.mockResolvedValue(person())
    render(<PersonPane employeeId="emp-19" readOnly={false} />)
    expect(await screen.findByTestId("person-pane")).toBeInTheDocument()
    expect(screen.getByTestId("person-name")).toHaveTextContent("Klock, S · #19")
    expect(screen.getByTestId("person-recent"))
      .toHaveTextContent("No checks on any register loaded here")
  })

  it("names the person, never only the number", async () => {
    api.getPerson.mockResolvedValue(person({ display_name: "Leopardi, J", file_number: "38" }))
    render(<PersonPane employeeId="emp-38" readOnly={false} />)
    const name = await screen.findByTestId("person-name")
    // The number is kept — payroll files by it — but it follows the name.
    expect(name.textContent?.indexOf("Leopardi")).toBeLessThan(
      name.textContent!.indexOf("38"))
  })

  it("says a missing department is missing rather than leaving a gap",
     async () => {
    api.getPerson.mockResolvedValue(person())
    render(<PersonPane employeeId="emp-19" readOnly={false} />)
    await screen.findByTestId("person-pane")
    expect(screen.getByText("No department recorded")).toBeInTheDocument()
  })

  it("lists the recent weeks newest first, with hours and gross", async () => {
    api.getPerson.mockResolvedValue(person({
      last_paid: "2026-12-11",
      recent_weeks: [
        { check_date: "2026-12-11", hours: "32.00", gross: "960.00" },
        { check_date: "2026-12-04", hours: "40.00", gross: "1200.00" },
      ],
    }))
    render(<PersonPane employeeId="emp-19" readOnly={false} />)
    const recent = await screen.findByTestId("person-recent")
    expect(recent).toHaveTextContent("Last 2 weeks paid")
    expect(recent).toHaveTextContent("32.00 h")
    expect(recent).toHaveTextContent("$1200.00")
    // ⚠️ **DATES AS A PERSON READS THEM, AND THE RAW FORM MUST BE GONE.**
    // This test asserted `2026-12-11` until 2026-12-19 and was right to fail
    // when the rendering changed — but asserting only the new form would let
    // a half-applied change show both. The absence is the other half.
    expect(recent).toHaveTextContent("Dec 11, 2026")
    expect(recent).not.toHaveTextContent("2026-12-11")
    const text = recent.textContent ?? ""
    expect(text.indexOf("Dec 11, 2026")).toBeLessThan(text.indexOf("Dec 4, 2026"))
  })

  it("⚠️ renders no figure at the column's raw scale", async () => {
    // What shipped: `$22.5000 an hour`, `Hourly rate 22.5000`, `40.0000 h` —
    // `Numeric(10,4)` straight through. Every test was green, because a test
    // asserts the value and nobody had read the picture.
    api.getPerson.mockResolvedValue(person({
      reg_rate: "22.5000", last_paid: "2026-11-26",
      recent_weeks: [
        { check_date: "2026-11-26", hours: "40.0000", gross: "900.0000" },
      ],
    }))
    render(<PersonPane employeeId="emp-19" readOnly={false} />)
    const pane = await screen.findByTestId("person-pane")
    const text = pane.textContent ?? ""
    expect(text).toContain("$22.50")
    expect(text).toContain("40.00 h")
    expect(text).toContain("$900.00")
    expect(text, "a four-decimal figure reached the screen")
      .not.toMatch(/\d\.\d{4}\b/)
  })

  it("⚠️ states the rate ONCE, not twice at two precisions", async () => {
    api.getPerson.mockResolvedValue(person({ reg_rate: "22.5000" }))
    render(<PersonPane employeeId="emp-19" readOnly={false} />)
    const pane = await screen.findByTestId("person-pane")
    const hits = (pane.textContent ?? "").match(/22\.50/g) ?? []
    expect(hits, "the rate appears more than once on one pane")
      .toHaveLength(1)
  })

  it("says the person could not be read rather than rendering an empty one",
     async () => {
    api.getPerson.mockRejectedValue(new Error("nope"))
    render(<PersonPane employeeId="emp-19" readOnly={false} />)
    expect(await screen.findByTestId("person-unread"))
      .toHaveTextContent("could not be read")
  })

  it("⚠️ carries read-only through to both controls", async () => {
    // A pane that rendered its write controls regardless would look identical
    // to one whose user happens to hold the permission.
    api.getPerson.mockResolvedValue(person())
    render(<PersonPane employeeId="emp-19" readOnly />)
    await screen.findByTestId("person-pane")
    await waitFor(() =>
      expect(screen.queryByTestId("employee-status-change")).toBeNull())
    expect(screen.queryByTestId("union-membership-change")).toBeNull()
  })
})


/**
 * ⚠️ **THE ENTRANCE, NOT THE MECHANISM.** `#38 Leopardi` had six checks and no
 * roster row on production for six days. Two things could have created her and
 * neither could be reached — one behind a 111-second full reconcile that had
 * last run four weeks before her first check, the other with no caller at all
 * and scoped to a week she has no hours on.
 */
describe("people the register has paid who are on no roster", () => {
  const LEO = {
    emp_id: "38", display_name: "Leopardi,, Mariesa E", checks: 6,
    first_paid: "2026-11-12", last_paid: "2026-12-10",
    register_shows_union_dues: true,
  }

  it("names them, with what the register knows", async () => {
    api.listPeople.mockResolvedValue([row()])
    api.listMissingFromRoster.mockResolvedValue([LEO])
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    const box = await screen.findByTestId("missing-from-register")
    expect(box).toHaveTextContent("Leopardi,, Mariesa E · #38")
    expect(box).toHaveTextContent("6 checks")
    expect(box).toHaveTextContent("last paid Dec 10, 2026")
    // ⚠️ The wording is load-bearing: a dues line proves membership, its
    // absence proves nothing, so this must not read "is a union member".
    expect(box).toHaveTextContent("the register shows union dues")
    expect(box).not.toHaveTextContent(/is a union member/i)
  })

  it("says why it matters, in the words a person needs", async () => {
    api.listPeople.mockResolvedValue([row()])
    api.listMissingFromRoster.mockResolvedValue([LEO])
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    expect(await screen.findByTestId("missing-from-register"))
      .toHaveTextContent("they cannot be opened, and nothing can be recorded")
  })

  it("⚠️ renders NOTHING when there is nobody to add", async () => {
    // A heading reading "0 people" is a question somebody has to answer
    // before ignoring it, every time they open the roster.
    api.listPeople.mockResolvedValue([row()])
    api.listMissingFromRoster.mockResolvedValue([])
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    await screen.findByTestId("people-list")
    expect(screen.queryByTestId("missing-from-register")).toBeNull()
  })

  it("renders nothing rather than an error when the check itself fails", async () => {
    api.listPeople.mockResolvedValue([row()])
    api.listMissingFromRoster.mockRejectedValue(new Error("nope"))
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    await screen.findByTestId("people-list")
    expect(screen.queryByTestId("missing-from-register")).toBeNull()
  })

  it("adds one, and re-reads BOTH lists", async () => {
    const user = userEvent.setup()
    api.listPeople.mockResolvedValue([row()])
    api.listMissingFromRoster.mockResolvedValue([LEO])
    api.addPersonFromRegister.mockResolvedValue({
      employee_id: "emp-38", emp_id: "38",
      display_name: "Leopardi,, Mariesa E", is_union_member: true,
    })
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    await screen.findByTestId("missing-from-register")
    await user.click(screen.getByTestId("add-from-register-38"))
    await waitFor(() =>
      expect(api.addPersonFromRegister).toHaveBeenCalledWith("38"))
    // ⚠️ BOTH, and the roster one is the point: adding somebody who is not on
    // the list is only finished when they are ON the list.
    await waitFor(() =>
      expect(api.listMissingFromRoster).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(api.listPeople).toHaveBeenCalledTimes(2))
  })

  it("⚠️ shows the SERVER's words when the add is refused", async () => {
    const user = userEvent.setup()
    api.listPeople.mockResolvedValue([row()])
    api.listMissingFromRoster.mockResolvedValue([LEO])
    api.addPersonFromRegister.mockRejectedValue({
      response: { data: { detail: "#38 is already on the roster." } },
    })
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    await screen.findByTestId("missing-from-register")
    await user.click(screen.getByTestId("add-from-register-38"))
    expect(await screen.findByTestId("add-from-register-failed"))
      .toHaveTextContent("#38 is already on the roster.")
  })

  it("falls back to its own sentence when the server said nothing", async () => {
    const user = userEvent.setup()
    api.listPeople.mockResolvedValue([row()])
    api.listMissingFromRoster.mockResolvedValue([LEO])
    api.addPersonFromRegister.mockRejectedValue(new Error("network"))
    render(<PeopleList onOpen={() => {}} today={TODAY} />)
    await screen.findByTestId("missing-from-register")
    await user.click(screen.getByTestId("add-from-register-38"))
    expect(await screen.findByTestId("add-from-register-failed"))
      .toHaveTextContent("could not be added just now")
  })
})
