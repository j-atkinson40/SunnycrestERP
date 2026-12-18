/**
 * Moving between payroll weeks.
 *
 * ⚠️ **THE GAP THIS CLOSES, STATED SO THE TESTS CAN BE READ AGAINST IT.**
 * Measured in production 2026-12-18 as the payroll-only user: the week Focus
 * opened on the week being processed and offered no way to any other. Week 44
 * had imported hours and open questions and was unreachable.
 *
 * ⚠️ **`onGo` IS ASSERTED, NOT THE URL BAR.** The component takes navigation
 * as a prop so the Focus owns it; a test that drove a router would be testing
 * react-router. What matters here is WHICH week each control reaches.
 */
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { WeekSwitcher, hrefForWeek, weekStateLabel } from "./WeekSwitcher"

const api = vi.hoisted(() => ({ listWeekIndex: vi.fn() }))
vi.mock("@/lib/payroll/focus-api", () => api)

/** Newest first, as the server returns them. Week 44 ends 2026-10-31. */
const WEEKS = [
  {
    week_id: null, week_number: 46,
    week_start_date: "2026-11-08", week_end_date: "2026-11-14",
    check_date: "2026-11-19", status: "awaiting_hours",
    open_questions: 0, is_current: true,
  },
  {
    week_id: "w45", week_number: 45,
    week_start_date: "2026-11-01", week_end_date: "2026-11-07",
    check_date: "2026-11-12", status: "calculated",
    open_questions: 3, is_current: false,
  },
  {
    week_id: "w44", week_number: 44,
    week_start_date: "2026-10-25", week_end_date: "2026-10-31",
    check_date: "2026-11-05", status: "approved",
    open_questions: 0, is_current: false,
  },
]

beforeEach(() => {
  vi.clearAllMocks()
  api.listWeekIndex.mockResolvedValue(WEEKS)
})

describe("stepping between weeks", () => {
  it("⚠️ Previous goes to an EARLIER week, not an earlier list position", async () => {
    // The list is newest-first, so "previous week" moves DOWN it. Getting
    // this backwards would be invisible on a tenant with two weeks.
    const onGo = vi.fn()
    const user = userEvent.setup()
    render(<WeekSwitcher weekEndDate="2026-11-07" weekNumber={45} onGo={onGo} />)

    await user.click(await screen.findByTestId("week-previous"))
    expect(onGo).toHaveBeenCalledWith(
      "/home?focus=weekly-payroll&week_end=2026-10-31")
  })

  it("Next goes to a later week", async () => {
    const onGo = vi.fn()
    const user = userEvent.setup()
    render(<WeekSwitcher weekEndDate="2026-11-07" weekNumber={45} onGo={onGo} />)

    await user.click(await screen.findByTestId("week-next"))
    expect(onGo).toHaveBeenCalledWith(
      "/home?focus=weekly-payroll&week_end=2026-11-14")
  })

  it("⚠️ the ends are DISABLED rather than missing, and say why", async () => {
    // A control that vanishes at the edge moves the other one under the
    // cursor. Disabled keeps the layout still and the label explains it.
    const onGo = vi.fn()
    render(<WeekSwitcher weekEndDate="2026-11-14" weekNumber={46} onGo={onGo} />)
    const next = await screen.findByTestId("week-next")
    expect(next).toBeDisabled()
    expect(next).toHaveAttribute("aria-label", "No later week")

    const prev = screen.getByTestId("week-previous")
    expect(prev).not.toBeDisabled()
    expect(prev).toHaveAttribute("aria-label", "Previous week: week 45")
  })

  it("steps from a week that has no row of its own", async () => {
    // ⚠️ The current week has `week_id: null` until the hours are uploaded,
    // and that is exactly where somebody lands on a Monday.
    const onGo = vi.fn()
    const user = userEvent.setup()
    render(<WeekSwitcher weekEndDate="2026-11-14" weekNumber={46} onGo={onGo} />)
    await user.click(await screen.findByTestId("week-previous"))
    expect(onGo).toHaveBeenCalledWith(
      "/home?focus=weekly-payroll&week_end=2026-11-07")
  })
})

describe("the picker", () => {
  it("lists every week with its dates and state, newest first", async () => {
    const user = userEvent.setup()
    render(<WeekSwitcher weekEndDate="2026-10-31" weekNumber={44} onGo={vi.fn()} />)
    await user.click(await screen.findByTestId("week-picker-open"))

    // ⚠️ **READ FROM THE TESTIDS IN DOM ORDER, NOT FROM `textContent`.** A
    // first attempt matched /Week (\d+)/ against each row's text and got
    // "452026" — the number and the date line concatenate with no separator
    // when the row carries no "· this week". The instrument was wrong, not
    // the order; a looser regex would have hidden that rather than fixed it.
    const options = [
      ...screen.getByTestId("week-picker").querySelectorAll("[data-testid^='week-option-']"),
    ].map((el) => el.getAttribute("data-testid"))
    expect(options).toEqual([
      "week-option-46", "week-option-45", "week-option-44",
    ])

    expect(screen.getByTestId("week-option-44")).toHaveTextContent("2026-10-25")
    expect(screen.getByTestId("week-option-44")).toHaveTextContent("2026-10-31")
  })

  it("marks the week being shown, so the list says where you are", async () => {
    const user = userEvent.setup()
    render(<WeekSwitcher weekEndDate="2026-10-31" weekNumber={44} onGo={vi.fn()} />)
    await user.click(await screen.findByTestId("week-picker-open"))
    expect(screen.getByTestId("week-option-44")).toHaveAttribute("aria-current", "true")
    expect(screen.getByTestId("week-option-45")).not.toHaveAttribute("aria-current")
  })

  it("goes to the week that was picked, and closes", async () => {
    const onGo = vi.fn()
    const user = userEvent.setup()
    render(<WeekSwitcher weekEndDate="2026-11-14" weekNumber={46} onGo={onGo} />)
    await user.click(await screen.findByTestId("week-picker-open"))
    await user.click(screen.getByTestId("week-option-44"))

    expect(onGo).toHaveBeenCalledWith(
      "/home?focus=weekly-payroll&week_end=2026-10-31")
    await waitFor(() =>
      expect(screen.queryByTestId("week-picker")).toBeNull())
  })
})

describe("what each week says about itself", () => {
  it("⚠️ open questions come FIRST, ahead of the status word", () => {
    // "Approved · 3 questions" would bury the only state that asks somebody
    // to do something behind a word that means finished.
    expect(weekStateLabel(WEEKS[1])).toBe("3 questions")
    expect(weekStateLabel({ ...WEEKS[1], open_questions: 1 })).toBe("1 question")
  })

  it("names the states James named", () => {
    expect(weekStateLabel(WEEKS[0])).toBe("no hours")
    expect(weekStateLabel(WEEKS[2])).toBe("approved")
    expect(weekStateLabel({ ...WEEKS[2], status: "imported", open_questions: 0 }))
      .toBe("hours in")
  })

  it("⚠️ shows an unfamiliar status rather than swallowing it", () => {
    // A status added server-side should LOOK new, not quietly read as one of
    // the four already handled.
    expect(weekStateLabel({ ...WEEKS[2], status: "reopened", open_questions: 0 }))
      .toBe("reopened")
  })
})

describe("when the list cannot be read", () => {
  it("⚠️ says so, and does not claim this is the only week", async () => {
    // `false` is "could not be read", not "no weeks". Collapsing them would
    // render a dead picker that silently asserts a one-week tenant.
    api.listWeekIndex.mockRejectedValue(new Error("network"))
    render(<WeekSwitcher weekEndDate="2026-10-31" weekNumber={44} onGo={vi.fn()} />)

    expect(await screen.findByTestId("week-switcher-unread")).toHaveTextContent(
      /could not be read/)
    expect(screen.queryByTestId("week-previous")).toBeNull()
  })
})

describe("the URL", () => {
  it("⚠️ carries the week, so it can be linked and reloaded", () => {
    // James, 2026-12-18. Local state would make the back button lie.
    expect(hrefForWeek(WEEKS[2]))
      .toBe("/home?focus=weekly-payroll&week_end=2026-10-31")
  })
})

describe("a week the index does not list", () => {
  it("⚠️ still names itself, instead of reading \"Weeks\"", async () => {
    /* ⚠️ **FOUND IN THE WALK, NOT IN A TEST.** The index lists weeks with
       rows plus the current one. A week reached by ASKING for it — "nov 3"
       opens week 45 — can be neither, and the button then labelled itself
       "Weeks": the one control naming the week named nothing, on exactly the
       screen reached by a phrase whose reading the user most needs to
       check. */
    render(<WeekSwitcher weekEndDate="2026-12-05" weekNumber={49} onGo={vi.fn()} />)
    expect(await screen.findByTestId("week-picker-open")).toHaveTextContent("Week 49")
  })

  it("⚠️ and its arrows are both dead, rather than jumping somewhere unrelated", async () => {
    /* It is not IN the list, so there is no neighbour to step to. Disabled is
       the honest answer; stepping to whatever happens to be adjacent in the
       index would move the user somewhere they did not ask for. */
    render(<WeekSwitcher weekEndDate="2026-12-05" weekNumber={49} onGo={vi.fn()} />)
    expect(await screen.findByTestId("week-previous")).toBeDisabled()
    expect(screen.getByTestId("week-next")).toBeDisabled()
  })
})
