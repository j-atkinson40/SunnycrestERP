/**
 * The weekly payroll Focus — the behaviours worth a test.
 *
 * ⚠️ Each of these fails if the thing it names is removed. The read-only test
 * in particular: a core that rendered its buttons regardless would look
 * identical to one whose user happens to hold `payroll.approve`, which is the
 * shape of green that is not evidence.
 */

import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"

/** ⚠️ **WHERE THE COMPONENT TRIED TO GO.** `MemoryRouter` swallows a
 *  `navigate` to a route it does not hold, so without this a test asserting
 *  navigation would pass whatever the component did. Recorded per test. */
const navigated: string[] = []
vi.mock("react-router-dom", async () => {
  const real = await vi.importActual<typeof import("react-router-dom")>(
    "react-router-dom")
  return { ...real, useNavigate: () => (to: string) => { navigated.push(to) } }
})
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { WeeklyPayrollCore } from "./WeeklyPayrollCore"

const WEEK_ID = "week-44-id"

const FOCUS = {
  week_id: WEEK_ID,
  week_number: 44,
  week_end_date: "2026-10-31",
  check_date: "2026-11-05",
  status: "calculated",
  approved_at: null,
  dues: {
    total: "193.93",
    members_paying: 11,
    members_total: 13,
    // ⚠️ Two people on the week owe no dues. The denominator, since
    // 2026-12-15: a total whose population is invisible is how six
    // non-members stayed inside week 44's figure.
    on_the_week: 15,
    no_dues: [
      {
        emp_id: "9100",
        employee_id: "emp-9100",
        person: "Nobody, Office",
        reason: "not_a_union_member",
        why: "not on the roster as a union member",
      },
      {
        emp_id: "9101",
        employee_id: "emp-9101",
        person: "New, Hire",
        reason: "still_on_probation",
        why: "still on probation this week — dues start the week after it ends",
      },
    ],
  },
  decisions: [],
  corrections: [],
  findings: [
    {
      // ⚠️ A REAL FLAG CODE, read from app/services/payroll/validation.py.
      // This fixture used to say `no_hours`, which does not exist — so the
      // test was green against a fiction while the live screen would have
      // shown the generic answers.
      key: "configured_member_missing_from_export:12008:",
      code: "configured_member_missing_from_export",
      severity: "warning",
      message: "Stevenson has no hours this week.",
      file_number: "12008",
      employee_id: "emp-12008",
      detail: {},
      // ⚠️ The server attaches this to every finding that names somebody.
      // Without it the card falls back to "This person", which is correct
      // and is NOT the path that matters — the whole change is that the
      // question says who it is about.
      person: {
        employee_id: "emp-12008",
        file_number: "12008",
        display_name: "Stevenson, Harlan",
        label: "Stevenson, Harlan · #12008",
        dept: "106",
        payroll_status: null,
        active: true,
        is_union_member: true,
        reg_rate: "30.00",
        ot_rate: "45.00",
        last_paid: "2026-10-29",
        last_paid_phrase: "2026-10-29",
        recent_weeks: [
          { check_date: "2026-10-29", hours: "40.00", gross: "1200.00" },
        ],
      },
    },
  ],
  decision_outcomes: {
    settled: "Looked at and correct as it stands.",
    corrected: "Hours were corrected; see the correction.",
    asked: "Asked someone and waiting on an answer.",
    not_an_issue: "Looked at and not a problem.",
  },
}

const DUES = {
  week_number: 44,
  week_end_date: "2026-10-31",
  check_date: "2026-11-05",
  status: "calculated",
  members: [
    {
      employee_id: "emp-1",
      file_number: "9001",
      display_name: "Member 9001",
      dept: "PRECAST",
      dues_wage: "900.00",
      dues_hours: "40.0000",
      component_a: "13.05",
      component_b: "20.00",
      component_c: "0.80",
      binds: "a",
      initiation_fee: "0.00",
      dues: "13.85",
      ot_rate_used: "33.750",
      ot_rate_derived: true,
    },
  ],
  members_total: 1,
  members_paying: 1,
  total_dues: "13.85",
  total_dues_hours: "40.0000",
  basis: {
    percent: "0.0145",
    cap_multiplier: "0.6461",
    per_hour: "0.02",
    rule_set_effective: "2026-01-01",
    sentence: "Each member's dues: the lower of the percentage and the cap.",
  },
}

const PENDING_WEEK = {
  week_number: 46,
  week_start_date: "2026-11-08",
  week_end_date: "2026-11-14",
  check_date: "2026-11-19",
  cutoff_at: "2026-11-18T17:00:00",
  exists: false,
  week_id: null,
  status: "no_hours_yet",
  cutoff_provenance: { status: "assumed", source: "James, 2026-11-17" },
}

/**
 * The register match, as the endpoint serves it.
 *
 * ⚠️ **TWO DIFFERENCES, ONE WITH A CAUSE AND ONE WITHOUT**, because the
 * without-a-cause row is the one the screen must not embellish. And a `matched`
 * count with no array behind it, which is the serving shape: matching members
 * are counted, not listed.
 */
const MATCH = {
  week_number: 44,
  week_end_date: "2026-10-31",
  check_date: "2026-11-05",
  imported: true,
  // ⚠️ Unanswered, which READS as the workbook. The pair is the point: a
  // screen that saw only "workbook" could not tell an answer from a default.
  dues_source: "workbook" as const,
  dues_source_answered: false,
  mode: "information" as const,
  matched: 11,
  compared: 13,
  differing: [
    {
      emp_id: "E02",
      person: "Member E02",
      finding_key: "dues_difference:E02:",
      ours: "18.84",
      payentry: "18.68",
      difference: "0.16",
      cause: "Payentry deducted the figures typed from the workbook",
    },
    {
      emp_id: "E07",
      person: "Member E07",
      finding_key: "dues_difference:E07:",
      ours: "14.38",
      payentry: "14.29",
      difference: "0.09",
      cause: "Payentry deducted the figures typed from the workbook",
    },
  ],
  incomparable: [
    {
      emp_id: "E30",
      person: "Member E30",
      ours: "12.40",
      payentry: null,
      reason: "not_a_union_member" as const,
      why: "not on the roster as a union member, so Payentry correctly deducted nothing — but Bridgeable calculated dues anyway",
    },
    {
      emp_id: "E99",
      person: "E99",
      ours: null,
      payentry: "12.34",
      reason: "deducted_without_a_week_line" as const,
      why: "charged union dues by the register, with no dues figure of ours this week",
    },
  ],
  findings: [],
  sentence:
    "Payentry deducted the workbook's figures. 2 members differ by 9–16¢ ($0.25 total). 2 cannot be compared: 1 is not a union member, 1 paid dues and is not in the hours file.",
  group: null,
  answers: [],
}

/** The same week, answered the other way: every difference is real, and the
 *  week gets ONE decision with a per-member override. */
const MATCH_BRIDGEABLE = {
  ...MATCH,
  dues_source: "bridgeable_list" as const,
  dues_source_answered: true,
  mode: "decisions" as const,
  differing: MATCH.differing.map((d) => ({ ...d, cause: null })),
  sentence:
    "2 deductions don't match what you approved. 11 of 13 do. 2 cannot be compared: 1 is not a union member, 1 paid dues and is not in the hours file.",
  group: {
    finding_key: "dues_differences::",
    label: "2 deductions don't match what you approved",
  },
  answers: [
    { id: "catch_up", label: "Catch up next week", effect: "The difference is added to next week's deduction." },
    { id: "payentry_is_right", label: "Payentry is right", effect: "Our figure is wrong; leave the deduction as it stands." },
    { id: "ask_hr_one", label: "Ask HR One", effect: "Neither figure is trusted yet; ask before the month is filed." },
  ],
}

const api = vi.hoisted(() => ({
  getWeekFocus: vi.fn(),
  getUnionDuesPane: vi.fn(),
  getMemberPane: vi.fn(),
  getTimecardPane: vi.fn(),
  postWeekDecision: vi.fn(),
  postHourCorrection: vi.fn(),
  approveWeek: vi.fn(),
  uploadWeekHours: vi.fn(),
  uploadRegister: vi.fn(),
  listWeeks: vi.fn(),
  getCurrentWeek: vi.fn(),
  // ⚠️ THE STATUS ROW'S TWO CALLS. Omitting them did not make the row inert —
  // vitest threw "No getEmployeeStatus export is defined on the mock" as an
  // UNHANDLED error, which failed the pane test with "unable to find
  // payroll-pane-member-emp-1" and said nothing about the real cause. The
  // mock is a hand-kept list of exports, so every new export lands here.
  getEmployeeStatus: vi.fn(),
  setEmployeeStatus: vi.fn(),
  // ⚠️ **ADDED 2026-12-09, AND THEIR ABSENCE WAS NOT LOUD.** PR B's `AskRow`
  // calls `getWeekQuestions` on mount and PR C's accept button calls
  // `postWeekDecision`; neither export was on this mock and all 106 tests
  // still passed — the comment above predicts a loud unhandled error, and
  // these produced a REJECTED PROMISE INSIDE A `.catch(() => …)` instead,
  // which swallows it. So the Ask path rendered its "could not load" branch in
  // every test and nothing said so.
  //
  // The hand-kept list is still right; what is wrong is assuming the loudness
  // is uniform. An export reached inside a try/catch fails silently.
  getWeekQuestions: vi.fn(),
  askWeekQuestion: vi.fn(),
  getMyHoursQuestions: vi.fn(),
  answerHoursQuestion: vi.fn(),
  passHoursQuestion: vi.fn(),
  getPassTargets: vi.fn(),
  getAnswererTimecard: vi.fn(),
  postPayentryTick: vi.fn(),
  postPunchChanges: vi.fn(),
  // ⚠️ **ADDED 2026-12-15 WITH THE REGISTER MATCH, AND IT IS A SILENT ONE.**
  // `RegisterMatchBody` calls it inside a try/catch, so an absent export
  // renders the "could not be read" branch in every test rather than throwing
  // — the same swallowed shape as the question exports above.
  getRegisterMatch: vi.fn(),
  // ⚠️ The union row's own calls. Silent if absent — reached inside a
  // try/catch, so the row renders "could not be read" and says nothing.
  getUnionMembership: vi.fn(),
  setUnionMembership: vi.fn(),
  // ⚠️ **ADDED 2026-12-18 WITH THE WEEK SWITCHER, AND IT WAS THE LOUD KIND.**
  // `WeekSwitcher` calls it in an effect, outside any try, so its absence did
  // not render a degraded branch — it threw and took 65 of 80 tests down at
  // once. That is the better failure of the two this file records, and it is
  // luck rather than design which one a new export gets.
  listWeekIndex: vi.fn(),
}))

const setupApi = vi.hoisted(() => ({
  listRegisterImports: vi.fn(),
  // ⚠️ **THE LOUD ONE, AND THE CONTRAST IS THE POINT.** `AskRow`'s "Ask
  // someone else" picker calls this. Omitting it did NOT fail a test — all 40
  // passed — it raised an UNHANDLED ERROR, and vitest exits 1 on one of those
  // however many tests passed. That is the CI-dark shape CLAUDE.md records.
  //
  // The focus-api exports added above were the opposite: reached inside a
  // `.catch(() => …)`, so their absence was silent. Same kind of omission,
  // two completely different failure modes — which is why the fix is to list
  // every export rather than to rely on noticing.
  getHoursQuestions: vi.fn(),
}))
vi.mock("@/lib/payroll/setup-api", () => setupApi)

vi.mock("@/lib/payroll/focus-api", () => ({
  ...api,
  findingKey: (k: string, e?: string, d?: string) =>
    [k, e ?? "", d ?? ""].join(":"),
}))

/**
 * ⚠️ **RENDERED INSIDE A ROUTER, BECAUSE THE APP ALWAYS IS.** Added
 * 2026-11-23 when the core gained `useNavigate` — the vacation pane opens the
 * vacation pay Focus by URL, since a Focus needs its own entrances and its own
 * read-only answer and would get neither nested in a pane.
 *
 * All 30 tests here failed at once on the missing context. That is the harness
 * having rendered the component in a world that does not exist rather than a
 * defect in the change: nothing mounts this outside a router.
 */
function renderCore(over: { readOnly?: boolean; scope?: Record<string, unknown> } = {}) {
  return render(
    <MemoryRouter>
      <WeeklyPayrollCore
        focusId="weekly-payroll"
        config={{}}
        readOnly={over.readOnly ?? false}
        scope={over.scope ?? { week_id: WEEK_ID }}
      />
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  navigated.length = 0
  api.getWeekFocus.mockResolvedValue(FOCUS)
  api.getUnionDuesPane.mockResolvedValue(DUES)
  api.postWeekDecision.mockResolvedValue({})
  api.listWeeks.mockResolvedValue({ weeks: [] })
  // Two weeks, so Previous and Next have somewhere to go and the picker has
  // something to list. Newest first, as the server returns them.
  api.listWeekIndex.mockResolvedValue([
    {
      week_id: "week-45-id", week_number: 45,
      week_start_date: "2026-11-01", week_end_date: "2026-11-07",
      check_date: "2026-11-12", status: "imported",
      open_questions: 0, is_current: true,
    },
    {
      week_id: WEEK_ID, week_number: 44,
      week_start_date: "2026-10-25", week_end_date: "2026-10-31",
      check_date: "2026-11-05", status: "approved",
      open_questions: 2, is_current: false,
    },
  ])
  api.getCurrentWeek.mockResolvedValue(PENDING_WEEK)
  setupApi.listRegisterImports.mockResolvedValue({ imports: [], count: 0 })
  setupApi.getHoursQuestions.mockResolvedValue({
    default_user_id: "u-tom",
    default_user_name: "Tom Dalton",
    default_user_active: true,
    default_user_can_answer: true,
    users: [
      { user_id: "u-tom", name: "Tom Dalton", email: "t@x", can_answer: true },
      { user_id: "u-pat", name: "Pat Reilly", email: "p@x", can_answer: false },
    ],
    permission_key: "payroll.hours_answer",
  })
  api.postHourCorrection.mockResolvedValue({})
  api.getRegisterMatch.mockResolvedValue(MATCH)
  api.getUnionMembership.mockResolvedValue({
    employee_id: "emp-9101", file_number: "9101", display_name: "New, Hire",
    is_union_member: false, union_join_date: null, probation_end_date: null,
    dues_card_signed_date: null, initiation_fee_due: false,
    initiation_fee_paid_date: null,
  })
  // No status recorded — which is what every employee on production carries,
  // so it is the right default for a pane test rather than the convenient one.
  api.getEmployeeStatus.mockResolvedValue({
    employee_id: "emp-1",
    display_name: "Nobody, Test",
    status: null,
    since: null,
    history: [],
  })
  // ⚠️ The honest default: nothing has been asked, and a default person is
  // set. A tenant with nobody set is its own test below.
  api.getWeekQuestions.mockResolvedValue({
    week_id: WEEK_ID,
    questions: [],
    default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
  })
  api.askWeekQuestion.mockResolvedValue({})
})


/**
 * Open a step the way Susan does — by clicking it.
 *
 * ⚠️ **THROUGH THE CONTROL, NEVER BY SETTING STATE.** A test that reached
 * into the component to choose a step would keep passing if the step buttons
 * stopped working, which is the one thing about a stepped Focus that has to
 * keep working. James's walk rule, applied to the component tests: *"a walk
 * reaches every state only through controls a person has."*
 */
async function goTo(step: "files" | "questions" | "checks") {
  const tab = await screen.findByTestId(`step-${step}`)
  await userEvent.click(tab)
  await waitFor(() =>
    expect(tab).toHaveAttribute("data-active", "yes"))
}

describe("scope", () => {
  it("says so when no week was passed, rather than rendering an empty week", async () => {
    renderCore({ scope: {} })
    expect(await screen.findByText(/No week chosen/i)).toBeInTheDocument()
    expect(api.getWeekFocus).not.toHaveBeenCalled()
  })
})


describe("findings, one at a time", () => {
  it("shows the open finding with a why line and numbered answers", async () => {
    renderCore()
    expect(await screen.findByTestId("finding-configured_member_missing_from_export")).toBeInTheDocument()
    expect(screen.getByText(/Stevenson has no hours/)).toBeInTheDocument()
    // The "why", keyed on the code rather than buried in the server message.
    expect(screen.getByText(/unpaid week is the one mistake/i)).toBeInTheDocument()
    expect(screen.getByTestId("answer-1")).toHaveTextContent("Enter hours")
    // ⚠️ **THE NAME, NEVER "HE".** James, 2026-12-22: the roster holds no
    // gender, so that sentence is wrong about somebody eventually, in
    // writing, on a pay record. Asserting the absence too, because the
    // replaced wording is the point of the change.
    expect(screen.getByTestId("answer-2")).toHaveTextContent("Stevenson didn't work")
    expect(screen.getByTestId("answer-2")).not.toHaveTextContent("He didn't")
    expect(screen.getByTestId("answer-3")).toHaveTextContent("Leave for now")
  })

  it("answers on the number keys, not only on click", async () => {
    const user = userEvent.setup()
    renderCore()
    await screen.findByTestId("finding-configured_member_missing_from_export")
    await user.keyboard("2")
    await waitFor(() =>
      expect(api.postWeekDecision).toHaveBeenCalledWith(
        WEEK_ID,
        "configured_member_missing_from_export:12008:",
        "not_an_issue",
        // ⚠️ The label RECORDED is the one she read, not the template.
        "Stevenson didn't work",
      ),
    )
  })

  it("answer 1 opens the by-day form instead of posting an outcome", async () => {
    const user = userEvent.setup()
    renderCore()
    await screen.findByTestId("finding-configured_member_missing_from_export")
    await user.click(screen.getByTestId("answer-1"))
    expect(await screen.findByTestId("correction-form")).toBeInTheDocument()
    expect(api.postWeekDecision).not.toHaveBeenCalled()
  })

  it("⚠️ the number keys stop answering while the correction form is open", async () => {
    const user = userEvent.setup()
    renderCore()
    await screen.findByTestId("finding-configured_member_missing_from_export")
    await user.click(screen.getByTestId("answer-1"))
    await screen.findByTestId("correction-form")

    // Typing "2" into the hours field must enter a 2, not answer the finding
    // with option 2. The handler is unbound while `correcting` — proved by a
    // break test: removing that early return reddens this.
    await user.type(screen.getByTestId("correction-hours"), "2")
    expect(screen.getByTestId("correction-hours")).toHaveValue("2")
    expect(api.postWeekDecision).not.toHaveBeenCalled()
  })

  it("a correction posts the hours AND records the answer", async () => {
    const user = userEvent.setup()
    renderCore()
    await screen.findByTestId("finding-configured_member_missing_from_export")
    await user.click(screen.getByTestId("answer-1"))
    await screen.findByTestId("correction-form")
    await user.type(screen.getByTestId("correction-date"), "2026-10-28")
    await user.type(screen.getByTestId("correction-hours"), "8")
    await user.type(screen.getByTestId("correction-reason"), "clocked in, never out")
    await user.click(screen.getByTestId("correction-save"))
    await waitFor(() =>
      expect(api.postHourCorrection).toHaveBeenCalledWith(WEEK_ID, {
        empId: "12008",
        workDate: "2026-10-28",
        payType: "REG",
        hours: "8",
        reason: "clocked in, never out",
      }),
    )
    // ⚠️ Two writes. The ANSWER is what takes the finding off the list, and it
    // records `corrected` rather than `settled` so the week reads back as
    // "hours were corrected".
    await waitFor(() =>
      expect(api.postWeekDecision).toHaveBeenCalledWith(
        WEEK_ID,
        "configured_member_missing_from_export:12008:",
        "corrected",
        "hours entered by hand",
      ),
    )
  })

  it("will not save a correction without a reason", async () => {
    const user = userEvent.setup()
    renderCore()
    await screen.findByTestId("finding-configured_member_missing_from_export")
    await user.click(screen.getByTestId("answer-1"))
    await screen.findByTestId("correction-form")
    await user.type(screen.getByTestId("correction-date"), "2026-10-28")
    await user.type(screen.getByTestId("correction-hours"), "8")
    expect(screen.getByTestId("correction-save")).toBeDisabled()
  })

  it("says nothing was flagged rather than showing a blank section", async () => {
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, findings: [] })
    renderCore()
    await goTo("questions")
    expect(await screen.findByText(/Nothing flagged on week 44/i)).toBeInTheDocument()
  })
})


describe("read-only", () => {
  it("⚠️ offers no answer, no approve and no upload, and names the permission", async () => {
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, status: "calculated" })
    renderCore({ readOnly: true })
    await screen.findByTestId("finding-configured_member_missing_from_export")
    expect(screen.queryByTestId("answer-1")).not.toBeInTheDocument()
    expect(screen.queryByTestId("approve-week")).not.toBeInTheDocument()
    expect(screen.getAllByText(/payroll\.approve/).length).toBeGreaterThan(0)
  })

  it("⚠️ an APPROVED week is locked even for somebody who may approve", async () => {
    /* The Focus layer's `readOnly` is about PERMISSION — whether this reader
       holds `payroll.approve`. It says nothing about the WEEK. Before the
       picker existed that gap was unreachable, because the only week you
       could open was the one being processed and it is never approved. Now
       Susan can step back to week 44 from the picker, and without this she
       could answer a finding on pay that went out a month ago. */
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS, status: "approved", approved_at: "2026-11-06T14:02:00",
    })
    renderCore({ readOnly: false })
    await screen.findByTestId("finding-configured_member_missing_from_export")

    expect(screen.queryByTestId("answer-1")).not.toBeInTheDocument()
    expect(screen.queryByTestId("approve-week")).not.toBeInTheDocument()
  })

  it("⚠️ and it SAYS it is locked, with the date", async () => {
    /* Controls that quietly stop being there read as a broken page — and this
       is the one state somebody arrives in by stepping backward rather than
       by asking for it. */
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS, status: "approved", approved_at: "2026-11-06T14:02:00",
    })
    renderCore({ readOnly: false })
    const note = await screen.findByTestId("week-approved-lock")
    expect(note).toHaveTextContent("2026-11-06")
    expect(note).toHaveTextContent(/can still be printed/)
  })

  it("⚠️ a tenant that has NEVER uploaded hours is told that, not told about one week", async () => {
    /* ⚠️ **PRODUCTION, 2026-12-18.** A tenant with a year of register history
       — 1,415 checks — opened week 44 and read "No hours for week 44 yet."
       True, and it read as loss: the first reading was that an uploaded week
       had gone missing, the second that the data had been deleted. It had
       never been uploaded. The register and the Employee Hours export are
       different files, and the screen was not saying which one it wanted. */
    api.getWeekFocus.mockRejectedValue(new Error("no row"))
    api.listWeekIndex.mockResolvedValue([
      { week_id: null, week_number: 50, week_start_date: "2026-12-06",
        week_end_date: "2026-12-12", check_date: "2026-12-17",
        status: "awaiting_hours", open_questions: 0, is_current: true },
    ])
    renderCore({ scope: { week_end: "2026-12-12" } })
    expect(await screen.findByTestId("no-hours-sentence")).toHaveTextContent(
      "No weekly hours have been uploaded yet")
  })

  it("⚠️ a tenant that HAS uploaded before keeps the per-week sentence", async () => {
    /* The control. Without it the test above would pass against a page that
       said "never uploaded" on every empty week, which is the opposite
       defect and reads identically from inside that assertion. */
    api.getWeekFocus.mockRejectedValue(new Error("no row"))
    api.listWeekIndex.mockResolvedValue([
      { week_id: null, week_number: 50, week_start_date: "2026-12-06",
        week_end_date: "2026-12-12", check_date: "2026-12-17",
        status: "awaiting_hours", open_questions: 0, is_current: true },
      { week_id: WEEK_ID, week_number: 44, week_start_date: "2026-10-25",
        week_end_date: "2026-10-31", check_date: "2026-11-05",
        status: "approved", open_questions: 0, is_current: false },
    ])
    renderCore({ scope: { week_end: "2026-12-12" } })
    const said = await screen.findByTestId("no-hours-sentence")
    expect(said).toHaveTextContent("No hours for week")
    expect(said).not.toHaveTextContent("never")
  })

  it("⚠️ an UNREAD list does not claim a history nobody looked at", async () => {
    /* `false` is "could not be read". Claiming "nothing has ever been
       uploaded" from a failed read would be the strongest possible sentence
       built on the least possible evidence. */
    api.getWeekFocus.mockRejectedValue(new Error("no row"))
    api.listWeekIndex.mockRejectedValue(new Error("network"))
    renderCore({ scope: { week_end: "2026-12-12" } })
    expect(await screen.findByTestId("no-hours-sentence")).toHaveTextContent(
      "No hours for week")
  })

  it("⚠️ a week that is NOT approved is unaffected", async () => {
    /* The control for the two above: without it they would pass against a
       page that locked every week, which is the opposite defect and looks
       identical from inside either test. */
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, status: "calculated" })
    renderCore({ readOnly: false })
    expect(await screen.findByTestId("answer-1")).toBeInTheDocument()
    expect(screen.queryByTestId("week-approved-lock")).toBeNull()
  })
})


describe("the week and the panes", () => {
  it("opens the member pane from a name and the dues pane from the total", async () => {
    const user = userEvent.setup()
    api.getMemberPane.mockResolvedValue({
      employee_id: "emp-1",
      display_name: "Member 9001",
      file_number: "9001",
      dept: "PRECAST",
      week_number: 44,
      hours: { reg: "40", ot: "0", personal: "0", sick: "0", vacation: "0", dues_hours: "40" },
      dues_wage: "900.00",
      ot_rate_used: "33.750",
      ot_rate_derived: true,
      working: { component_a: "13.05", component_b: "20.00", component_c: "0.80", binds: "a", initiation_fee: "0.00" },
      dues: "13.85",
      union_member: true,
    })
    renderCore()
    await goTo("checks")
    await screen.findByTestId("week-table")
    await user.click(screen.getByTestId("week-row-9001"))
    expect(await screen.findByTestId("payroll-pane-member-emp-1")).toBeInTheDocument()

    await user.click(screen.getByTestId("open-dues-pane"))
    expect(await screen.findByTestId("payroll-pane-union-dues")).toBeInTheDocument()

    // Closable, and closing one leaves the other.
    await user.click(screen.getByTestId("payroll-pane-close-union-dues"))
    await waitFor(() =>
      expect(screen.queryByTestId("payroll-pane-union-dues")).not.toBeInTheDocument(),
    )
    expect(screen.getByTestId("payroll-pane-member-emp-1")).toBeInTheDocument()
  })

  it("opening the same pane twice does not stack a duplicate", async () => {
    const user = userEvent.setup()
    renderCore()
    await goTo("checks")
    await screen.findByTestId("week-table")
    await user.click(screen.getByTestId("open-dues-pane"))
    await screen.findByTestId("payroll-pane-union-dues")
    await user.click(screen.getByTestId("open-dues-pane"))
    expect(screen.getAllByTestId("payroll-pane-union-dues")).toHaveLength(1)
  })
})


describe("the upload card", () => {
  it("appears when the HOURS have not arrived — not when the dues are empty", async () => {
    // ⚠️ **THIS TEST PINNED THE DEFECT, AND ITS OLD NAME SAID SO: "appears
    // only when the week has no PEOPLE on it".** People come from calculated
    // dues; hours come from the import. The week-44 dress rehearsal showed
    // the Focus header reading "Week 44 · imported" with 708.61 hours loaded
    // and, directly beneath it, "No hours for week 44 yet" — because nobody
    // had a pay rate, so there were no dues rows.
    api.getUnionDuesPane.mockResolvedValue({ ...DUES, members: [], members_total: 0 })
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, status: "awaiting_hours" })
    renderCore()
    await goTo("files")
    expect(await screen.findByTestId("upload-card")).toBeInTheDocument()
    expect(screen.getByText(/No hours for week 44 yet/i)).toBeInTheDocument()
  })

  it("⚠️ does NOT claim 'no hours' on an imported week with no dues", async () => {
    // The regression the rehearsal found, stated as its own case.
    api.getUnionDuesPane.mockResolvedValue({ ...DUES, members: [], members_total: 0 })
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, status: "imported" })
    renderCore()
    // ⚠️ The Focus is steps now, and this claim is about the FILES step —
    // waiting on "findings" would wait on a step that is no longer rendered
    // beside it.
    await goTo("files")
    expect(screen.queryByText(/No hours for week 44 yet/i)).not.toBeInTheDocument()
    // ⚠️ AND THE DUES CHIP SAYS SO RATHER THAN "$0.00", which reads as "they
    // owe nothing" and means "this could not be worked out".
    expect(screen.getByText(/not calculated/i)).toBeInTheDocument()
  })

  it("is absent once there are people", async () => {
    renderCore()
    // ⚠️ **THE CARD'S ABSENCE IS A FACT ABOUT THE FILES STEP**, so it is
    // checked there. This used to wait on `week-table` as a readiness signal
    // and then assert about a card on a different part of the page; with
    // steps those are two places and the table is not one of them.
    await goTo("files")
    expect(screen.queryByTestId("upload-card")).not.toBeInTheDocument()
  })

  it("⚠️ reports a blocking flag instead of the row counts", async () => {
    // ⚠️ The upload card now renders on the HOURS state, not on an
    // empty dues list — see the rehearsal note above. The week has to
    // be awaiting hours for the card to be there to drive.
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, status: "awaiting_hours" })
    const user = userEvent.setup()
    api.getUnionDuesPane.mockResolvedValue({ ...DUES, members: [], members_total: 0 })
    api.uploadWeekHours.mockResolvedValue({
      week: { id: WEEK_ID, week_number: 44, status: "imported" },
      import: {},
      summary: { people: 24, hours: 980 },
      flags: [{ code: "unknown_emp_id", severity: "error", message: "12008 is not on the roster." }],
    })
    renderCore()
    await goTo("files")
    await screen.findByTestId("upload-card")
    const file = new File(["%PDF-1.4"], "hours.pdf", { type: "application/pdf" })
    await user.upload(screen.getByTestId("hours-file"), file)
    await user.click(screen.getByTestId("upload-hours"))
    // "24 people loaded" beside an error is a success message covering a failure.
    expect(await screen.findByTestId("focus-error")).toHaveTextContent(
      /not on the roster/i,
    )
  })
})


describe("approve, then Payentry", () => {
  it("shows the checks before approving, and approves", async () => {
    const user = userEvent.setup()
    renderCore()
    await goTo("checks")
    await screen.findByTestId("approve-section")
    expect(screen.getByText(/Findings still open/i)).toBeInTheDocument()
    await user.click(screen.getByTestId("approve-week"))
    // ⚠️ The dues source rides along since 2026-12-15 — "the workbook" is the
    // screen's pre-selected answer. `describe("where this week's deductions
    // came from")` below owns that behaviour; this test owns the approval.
    await waitFor(() =>
      expect(api.approveWeek).toHaveBeenCalledWith(WEEK_ID, "workbook"),
    )
  })

  it("shows the deduction list only once the week is approved", async () => {
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      status: "approved",
      approved_at: "2026-11-04T17:00:00Z",
      corrections: [
        { emp_id: "12008", work_date: "2026-10-28", pay_type: "REG",
          hours: "8.0000", reason: "clocked in, never out", entered_at: "2026-11-03T10:00:00Z" },
      ],
    })
    renderCore()
    await goTo("checks")
    expect(await screen.findByTestId("deduction-list")).toBeInTheDocument()
    expect(screen.getByTestId("copy-deductions")).toHaveTextContent("Copy all 1")
    // The corrections are listed as things to enter in Payentry too — a
    // corrected hour that nobody enters is a correction that did not happen.
    expect(screen.getByTestId("corrections-to-enter")).toHaveTextContent("12008")
  })
})


describe("the answer map is keyed on codes the server actually sends", () => {
  it("⚠️ every ANSWERS key is a flag code that exists in validation.py", async () => {
    // Read from the backend source rather than restated here, so the day a
    // code is renamed this fails instead of the screen quietly falling back to
    // the generic three. That fallback is exactly what hid the first version's
    // invented codes (`no_hours`, `missing_lunch`, `probation`).
    const fs = await import("node:fs")
    const path = await import("node:path")
    const src = fs.readFileSync(
      path.resolve(
        process.cwd(),
        "../backend/app/services/payroll/validation.py",
      ),
      "utf8",
    )
    const mod = await import("./WeeklyPayrollCore")
    const keys = (mod as unknown as { __ANSWER_CODES__: string[] })
      .__ANSWER_CODES__
    expect(keys.length).toBeGreaterThan(0)
    for (const k of keys) {
      expect(src, `${k} is not a flag code in validation.py`).toContain(`"${k}"`)
    }
  })
})


describe("the fragment's target_key names a Focus this app registers", () => {
  it("⚠️ weekly_dues opens a Focus that exists", async () => {
    // ⚠️ CROSS-BOUNDARY, READ FROM THE BACKEND SOURCE. The server declares a
    // `target_key`; the client decides openability by looking it up in its own
    // registry and renders NOTHING when the lookup misses. That is correct
    // fail-closed behaviour and it is silent — the link simply does not
    // appear, with no error on either side.
    //
    // This shipped once: the fragment said `weekly_payroll`, the registry said
    // `weekly-payroll`, every test passed, and the note's only way into the
    // Focus was absent. Found by walking the page.
    const fs = await import("node:fs")
    const path = await import("node:path")
    const src = fs.readFileSync(
      path.resolve(
        process.cwd(),
        "../backend/app/services/fragments/platform_defaults.py",
      ),
      "utf8",
    )
    const m = src.match(/fragment_id=WEEKLY_DUES[\s\S]*?target_key="([^"]+)"/)
    expect(m, "could not find weekly_dues' target_key in the backend").toBeTruthy()
    const targetKey = m![1]

    const { getFocusConfig } = await import("@/contexts/focus-registry")
    await import("@/contexts/focus-registry")
    expect(
      getFocusConfig(targetKey),
      `the note declares target_key "${targetKey}" and no Focus is registered under it — the "Open" link will not render`,
    ).toBeTruthy()
  })
})

// ── no reply means UNKNOWN, never "nothing changed" (2026-11-17) ────────────
//
// ⚠️ All four writes in this Focus used to assert an outcome they could not
// know. Three were named in the ruling; the hours upload was a FOURTH, found
// by asking the file rather than the bug report. Each now splits on whether a
// reply arrived, and on a no-reply asks the SERVER what it holds.

const NO_REPLY = new Error("Network Error")
const REFUSED = {
  response: { status: 409, data: { detail: "the week is already approved" } },
}

describe("a write whose reply never arrived", () => {
  async function openAnswers(user: ReturnType<typeof userEvent.setup>) {
    renderCore()
    await screen.findByTestId("finding-configured_member_missing_from_export")
    return user
  }

  it("⚠️ the week answer: no reply + it DID land is reported as landed", async () => {
    // Telling Susan "that answer was not recorded" here makes her answer again,
    // superseding a decision the server already holds.
    const user = userEvent.setup()
    api.postWeekDecision.mockRejectedValue(NO_REPLY)
    // ⚠️ ORDER MATTERS: the FIRST load is the page opening and must show the
    // finding unanswered, or it never renders and there is nothing to click.
    // Only the follow-up check sees the decision on the server.
    api.getWeekFocus.mockResolvedValueOnce(FOCUS).mockResolvedValue({
      ...FOCUS,
      decisions: [{
        finding_key: "configured_member_missing_from_export:12008:",
        outcome: "not_an_issue", note: "", decided_at: "2026-11-17T15:00:00Z",
      }],
    })
    await openAnswers(user)
    await user.click(screen.getByTestId("answer-2"))
    expect(await screen.findByTestId("focus-error")).toHaveTextContent(
      /the answer WAS recorded/i,
    )
  })

  it("the week answer: no reply + it did NOT land says answer again", async () => {
    const user = userEvent.setup()
    api.postWeekDecision.mockRejectedValue(NO_REPLY)
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, decisions: [] })
    await openAnswers(user)
    await user.click(screen.getByTestId("answer-2"))
    expect(await screen.findByTestId("focus-error")).toHaveTextContent(
      /not on the server — answer it again/i,
    )
  })

  it("⚠️ the week answer: the CHECK failing says unknown, not 'nothing changed'", async () => {
    const user = userEvent.setup()
    api.postWeekDecision.mockRejectedValue(NO_REPLY)
    // First load succeeds (the page must render); the follow-up check fails.
    api.getWeekFocus.mockResolvedValueOnce(FOCUS).mockRejectedValue(NO_REPLY)
    renderCore()
    await screen.findByTestId("finding-configured_member_missing_from_export")
    await user.click(screen.getByTestId("answer-2"))
    const err = await screen.findByTestId("focus-error")
    expect(err).toHaveTextContent(/unknown/i)
    expect(err.textContent?.toLowerCase()).not.toContain("nothing has been changed")
  })

  it("a REFUSED answer shows the server's own words", async () => {
    const user = userEvent.setup()
    api.postWeekDecision.mockRejectedValue(REFUSED)
    await openAnswers(user)
    await user.click(screen.getByTestId("answer-2"))
    expect(await screen.findByTestId("focus-error")).toHaveTextContent(
      "the week is already approved",
    )
    // The server answered, so there is nothing to go and check.
    expect(api.listWeeks).not.toHaveBeenCalled()
  })

  it("⚠️ the HOURS upload: the fourth site, not named in the ruling", async () => {
    // ⚠️ The upload card now renders on the HOURS state, not on an
    // empty dues list — see the rehearsal note above. The week has to
    // be awaiting hours for the card to be there to drive.
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, status: "awaiting_hours" })
    const user = userEvent.setup()
    // The upload card appears when the week has NO people on it — the same
    // setup the working upload tests above use.
    api.getUnionDuesPane.mockResolvedValue({ ...DUES, members: [], members_total: 0 })
    api.uploadWeekHours.mockRejectedValue(NO_REPLY)
    api.listWeeks.mockResolvedValue({
      weeks: [{ id: "w44", week_number: 44, week_end_date: "2026-10-31",
                check_date: "2026-11-05", status: "calculated" }],
    })
    renderCore()
    const card = await screen.findByTestId("upload-card")
    await user.upload(
      card.querySelector('[data-testid="hours-file"]') as HTMLInputElement,
      new File(["%PDF"], "hours.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("upload-hours"))
    expect(await screen.findByText(/IS on the server/i)).toBeInTheDocument()
  })

  it("the REGISTER upload: no reply + it did not land says retry is safe", async () => {
    const user = userEvent.setup()
    api.uploadRegister.mockRejectedValue(NO_REPLY)
    setupApi.listRegisterImports.mockResolvedValue({ imports: [], count: 0 })
    renderCore()
    await goTo("checks")
    const sec = await screen.findByTestId("register-section")
    await user.upload(
      sec.querySelector('[data-testid="register-file"]') as HTMLInputElement,
      new File(["%PDF"], "register.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("upload-register"))
    expect(await screen.findByText(/safe to try again/i)).toBeInTheDocument()
  })

  it("⚠️ the REGISTER upload: no reply + it DID land says do not re-upload", async () => {
    const user = userEvent.setup()
    api.uploadRegister.mockRejectedValue(NO_REPLY)
    setupApi.listRegisterImports.mockResolvedValue({
      count: 1,
      imports: [{ import_id: "i1", filename: "register.pdf", pages: 262,
                  checks_parsed: 1275, checks_inserted: 1275, checks_duplicate: 0,
                  checks_failed: 0, created_at: null, report: {} }],
    })
    renderCore()
    await goTo("checks")
    const sec = await screen.findByTestId("register-section")
    await user.upload(
      sec.querySelector('[data-testid="register-file"]') as HTMLInputElement,
      new File(["%PDF"], "register.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("upload-register"))
    expect(await screen.findByText(/DID load the register/i)).toBeInTheDocument()
  })
})


// ── a week with no row yet: the path that did not exist ────────────────────

describe("opening the Focus on a week END rather than an id", () => {
  function renderPending(over: Record<string, unknown> = {}) {
    // ⚠️ A SECOND RENDER HELPER IN THE SAME FILE, and it needed the router
    // too. I fixed the first and re-ran: 30 failures became 7, all of them
    // here. CLAUDE.md §11 — "ask where else this pattern appears OF THE FILE
    // before closing" — and the siblings are 460 lines apart.
    return render(
      <MemoryRouter>
        <WeeklyPayrollCore
          focusId="weekly-payroll"
          config={{}}
          readOnly={false}
          scope={{ week_end: "2026-11-14", ...over }}
        />
      </MemoryRouter>,
    )
  }

  it("⚠️ shows the upload card as step 1 — the blocker this closes", async () => {
    // Measured on production 2026-11-17: switch on, register loaded, roster
    // reconciled, and STILL no way to upload hours, because the card lives in
    // a Focus that opened only on the row the upload creates.
    renderPending()
    const card = await screen.findByTestId("pending-week")
    expect(card).toHaveTextContent("Week 46")
    expect(card).toHaveTextContent("2026-11-08")
    expect(card).toHaveTextContent("2026-11-14")
    expect(screen.getByTestId("upload-card")).toBeInTheDocument()
    expect(screen.getByTestId("hours-file")).toBeInTheDocument()
  })

  it("states the check date and the Payentry deadline", async () => {
    renderPending()
    const card = await screen.findByTestId("pending-week")
    expect(card).toHaveTextContent("2026-11-19")
    expect(card).toHaveTextContent(/Wednesday/i)
  })

  it("⚠️ says the cutoff is ASSUMED — a stated deadline names its provenance", async () => {
    renderPending()
    expect(await screen.findByTestId("pending-week")).toHaveTextContent(
      /assumed, not confirmed/i,
    )
  })

  it("⚠️ an unreadable week shows nothing rather than a guessed one", async () => {
    api.getCurrentWeek.mockRejectedValue(new Error("boom"))
    renderPending()
    expect(await screen.findByTestId("week-unresolved")).toHaveTextContent(
      /could not be read/i,
    )
    expect(screen.queryByTestId("upload-card")).not.toBeInTheDocument()
  })

  it("⚠️ the upload's own words are visible in THIS branch", async () => {
    // `setError` is read at the bottom of the main branch, which this state
    // never reaches — so without its own render the upload would report into
    // a message nobody could see, a refusal included.
    const user = userEvent.setup()
    api.uploadWeekHours.mockResolvedValue({
      week: { id: "w46", week_number: 46, status: "imported" },
      import: {}, summary: { people: 24, hours: 980 }, flags: [],
    })
    renderPending()
    await screen.findByTestId("upload-card")
    await user.upload(
      screen.getByTestId("hours-file"),
      new File(["%PDF"], "hours.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("upload-hours"))
    expect(await screen.findByTestId("focus-error")).toHaveTextContent(/24 people/)
  })

  it("⚠️ after the upload it switches to the REAL week without a reload", async () => {
    const user = userEvent.setup()
    api.uploadWeekHours.mockResolvedValue({
      week: { id: "w46", week_number: 46, status: "imported" },
      import: {}, summary: { people: 24, hours: 980 }, flags: [],
    })
    // The row now exists, so the next read returns its id.
    api.getCurrentWeek
      .mockResolvedValueOnce(PENDING_WEEK)
      .mockResolvedValue({ ...PENDING_WEEK, exists: true, week_id: WEEK_ID })
    renderPending()
    await screen.findByTestId("upload-card")
    await user.upload(
      screen.getByTestId("hours-file"),
      new File(["%PDF"], "hours.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("upload-hours"))
    // The real Focus, read by id.
    await goTo("checks")
    expect(await screen.findByTestId("the-week")).toBeInTheDocument()
    expect(api.getWeekFocus).toHaveBeenCalledWith(WEEK_ID)
  })

  it("an id still wins over a week end, so existing links are unchanged", async () => {
    renderPending({ week_id: WEEK_ID })
    await goTo("checks")
    expect(await screen.findByTestId("the-week")).toBeInTheDocument()
    expect(screen.queryByTestId("pending-week")).not.toBeInTheDocument()
    expect(api.getCurrentWeek).not.toHaveBeenCalled()
  })
})


// ── PR C: the answer comes back ─────────────────────────────────────────────

/** An answered question about the finding the fixture's Focus carries. */
function answeredQuestion(over: Record<string, unknown> = {}) {
  const f = FOCUS.findings[0]
  return {
    id: "q-1",
    week_id: WEEK_ID,
    week_end_date: FOCUS.week_end_date,
    emp_id: "12008",
    person: "Staring",
    finding_key: f.key,
    finding_code: f.code,
    question: "Were they let go early?",
    why: [],
    options: [],
    options_absent_by_design: false,
    asked_by: "Susan",
    asked_at: "2026-12-07T09:00:00",
    asked_of: "Tom Dalton",
    asked_of_user_id: "u-tom",
    passed_from: null,
    status: "answered",
    answer_option_id: "left_on_their_own",
    answer_label: "They left on their own",
    answer_effect: "Pay as punched.",
    answer_text: null,
    answer_settles: true,
    decision_label: "Tom Dalton: they left on their own",
    answered_by: "Tom Dalton",
    answered_at: "2026-12-08T07:40:00",
    // ⚠️ Both present and null by default, because the SERVER always sends
    // both. A fixture missing a field the payload always carries is the shape
    // CLAUDE.md names — a double modelled on the caller rather than on the
    // contract, which then certifies whatever the caller assumed.
    computed_correction: null,
    computed_correction_absent: null,
    ...over,
  }
}

/** A proposal as the server computes it — Staring's Tuesday, hand-proven in
 *  `test_payroll_computed_correction.py`: 7.20 worked + 1.80 to the 15:30
 *  shift end = 9.00, so expect 8.00 REG + 1.00 OT.
 *
 *  ⚠️ **NO PAY TYPE AND NO HOURS DELTA.** James, 2026-12-14: Susan changes the
 *  clock-out and Payentry works the split out. The expectation is a check on
 *  what it then prints, never an instruction to it. */
function proposal(over: Record<string, unknown> = {}) {
  return {
    changes: [
      {
        emp_id: "12008",
        person: "Staring",
        work_date: "2026-12-01",
        from_punch_at: "2026-12-01T13:42:00",
        to_punch_at: "2026-12-01T15:30:00",
        is_new_punch: false,
        instruction: "Staring: change Tue 01 Dec clock-out 13:42 → 15:30",
        expected_reg: "8.00",
        expected_ot: "1.00",
        expected_total: "9.00",
        ot_rule: "daily_over_8",
        ot_rule_status: "from_registers",
        dept_code: "103",
        arithmetic: [
          "Staring clocked out at 13:42 on Tue 01 Dec.",
          "The 15:30 shift end is 1.80 h (108 min) later. That shift time is default unconfirmed.",
          "7.20 h in completed pairs + 1.80 h to the shift end = 9.00 h for the day.",
          "Expect 8.00 REG + 1.00 OT that day — department 103 goes to overtime after 8 hours in a day. Payentry works the split out; this is what to check it against.",
        ],
        shift_status: "default_unconfirmed",
      },
    ],
    skipped: [],
    ...over,
  }
}

/** The answer that implies the arithmetic. `answer_settles` is false for every
 *  one of these, which is why Accept and Enter-these-hours never collide. */
function impliesArithmetic(over: Record<string, unknown> = {}) {
  return answeredQuestion({
    answer_option_id: "let_go_early",
    answer_label: "They were let go early",
    answer_effect: "Pay to the end of the shift.",
    answer_settles: false,
    decision_label: null,
    ...over,
  })
}

describe("Tom's answer in Susan's Focus", () => {
  it("an answer that needs nothing doing is one press, labelled with his words", async () => {
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [answeredQuestion()],
      default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
    })
    renderCore()
    await goTo("questions")

    const accept = await screen.findByTestId("finding-accept-answer")
    expect(accept).toHaveTextContent("Tom Dalton: they left on their own")
    fireEvent.click(accept)

    await waitFor(() =>
      // ⚠️ HIS WORDS BECOME THE NOTE, so the week reads back as "settled
      // because Tom said so" rather than as an unexplained `settled`.
      expect(api.postWeekDecision).toHaveBeenCalledWith(
        WEEK_ID,
        FOCUS.findings[0].key,
        "settled",
        "Tom Dalton: they left on their own",
      ),
    )
  })

  it("⚠️ arithmetic the server could not compute is SHOWN with its reason", async () => {
    /* "Pay to the end of the shift" means somebody has to enter hours. A
       one-press `settled` there would record the week as dealt with while the
       correction had not been made, and nothing downstream would contradict
       it. When the server CAN compute the hours it offers them (see "the
       computed correction" below); when it cannot, it says which refusal it
       was — and that sentence is preferred over this component's guess,
       because only the server knows whether the punches still support the
       arithmetic. */
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [impliesArithmetic({
        computed_correction: null,
        computed_correction_absent:
          "that day already has OT1 and REG hours, and which of them these " +
          "belong to is the overtime split — enter it by hand",
      })],
      default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
    })
    renderCore()
    await goTo("questions")

    expect(await screen.findByTestId("finding-answered-by")).toHaveTextContent(
      "Tom Dalton: They were let go early — Pay to the end of the shift.",
    )
    expect(screen.queryByTestId("finding-accept-answer")).toBeNull()
    expect(screen.queryByTestId("finding-enter-hours")).toBeNull()
    // ⚠️ Said, not left blank: "no button because it needs hours" and "the
    // button failed to render" look identical otherwise.
    expect(screen.getByTestId("finding-answer-needs-you")).toHaveTextContent(
      /overtime split/i,
    )
  })

  it("⚠️ with no reason from the server it still says something", async () => {
    /* The fallback matters: a payload from a server that has not been
       redeployed carries neither key, and a blank line there is the exact
       "button failed to render" ambiguity the reason exists to remove. */
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [impliesArithmetic()],
      default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
    })
    renderCore()
    await goTo("questions")

    expect(
      await screen.findByTestId("finding-answer-needs-you"),
    ).toHaveTextContent(/needs hours entering/i)
  })

  it("a free-text answer comes back in his words for her to decide", async () => {
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [answeredQuestion({
        answer_option_id: null,
        answer_label: null,
        answer_effect: null,
        answer_text: "Compressor went, I sent them home.",
        answer_settles: false,
        decision_label: null,
      })],
      default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
    })
    renderCore()
    await goTo("questions")

    expect(await screen.findByTestId("finding-answered-by")).toHaveTextContent(
      "Compressor went, I sent them home.",
    )
    expect(screen.queryByTestId("finding-accept-answer")).toBeNull()
    expect(screen.getByTestId("finding-answer-needs-you")).toHaveTextContent(
      /his own words/i,
    )
  })

  // ── the computed correction ──────────────────────────────────────────────

  it("⚠️ the INSTRUCTION is the headline and the arithmetic is on screen", async () => {
    /* James asked for a one-press action "with the arithmetic shown", and on
       2026-12-14 ruled that the action is the punch change rather than an
       hours figure. So the headline is what Susan does in Payentry, the
       working is above the press rather than in a confirmation after it, and
       nothing on screen names a pay type to enter against. */
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [impliesArithmetic({ computed_correction: proposal() })],
      default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
    })
    renderCore()
    await goTo("questions")

    const button = await screen.findByTestId("finding-enter-hours")
    expect(button).toHaveTextContent(
      "Add to the Payentry list — 1 clock-out to change",
    )
    expect(screen.getByTestId("computed-correction-instruction"))
      .toHaveTextContent("Staring: change Tue 01 Dec clock-out 13:42 → 15:30")
    // ⚠️ Labelled expected in the WORDS, not only the field name.
    expect(screen.getByTestId("computed-correction-expected"))
      .toHaveTextContent("Expect 8.00 REG + 1.00 OT that day")

    const lines = screen.getAllByTestId("computed-correction-arithmetic")
    expect(lines).toHaveLength(4)
    expect(lines[1]).toHaveTextContent("The 15:30 shift end is 1.80 h (108 min) later")
    // ⚠️ The provenance reaches the SCREEN, not just the payload. An
    // instruction derived from a shift end nobody has agreed must not read
    // like one derived from an agreed one.
    expect(lines[1]).toHaveTextContent("default unconfirmed")
    expect(lines[3]).toHaveTextContent("Payentry works the split out")

    // The settling path and this one are mutually exclusive on screen.
    expect(screen.queryByTestId("finding-accept-answer")).toBeNull()
    expect(screen.queryByTestId("finding-answer-needs-you")).toBeNull()
  })

  it("⚠️ the press sends the question id and NO figures", async () => {
    /* Posting the rendered hours back would make this component the authority
       on what a man is owed. The server re-derives them from the punches. */
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [impliesArithmetic({ computed_correction: proposal() })],
      default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
    })
    api.postPunchChanges.mockResolvedValue({
      week_id: WEEK_ID, question_id: "q-1",
      decision: {
        id: "d-1", outcome: "corrected",
        note: "Tom Dalton: they were let go early — on the Payentry list: " +
          "Staring: change Tue 01 Dec clock-out 13:42 → 15:30.",
      },
      punch_changes: [],
    })
    renderCore()
    await goTo("questions")

    fireEvent.click(await screen.findByTestId("finding-enter-hours"))
    await waitFor(() =>
      expect(api.postPunchChanges).toHaveBeenCalledWith(WEEK_ID, "q-1"),
    )
    // Exactly two arguments — a third would be figures travelling from here.
    expect(api.postPunchChanges.mock.calls[0]).toHaveLength(2)
    // ⚠️ And the decision is NOT posted separately: the one press writes the
    // corrections and the decision in one server-side transaction, so a second
    // call from here would be a second decision on the same finding.
    expect(api.postWeekDecision).not.toHaveBeenCalled()
  })

  it("⚠️ a person the server could not compute is NAMED, with the reason", async () => {
    /* A cluster of two where one is skipped must not render as a cluster of
       one. "Twin" has punches under two employee numbers, and attributing a
       man's hours to one of them is the silent fuzzy match the punch ruling
       forbids — so it is refused out loud, on screen, beside the one that
       worked. */
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [impliesArithmetic({
        computed_correction: proposal({
          skipped: [{
            person: "Twin",
            why: "that punch-file name carries 2 employee numbers (7005, 7006)",
          }],
        }),
      })],
      default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
    })
    renderCore()
    await goTo("questions")

    expect(await screen.findByTestId("computed-correction-skipped"))
      .toHaveTextContent(
        "Twin: no hours entered — that punch-file name carries 2 employee numbers",
      )
    // The one that computed is still offered.
    expect(screen.getByTestId("finding-enter-hours")).toBeInTheDocument()
    expect(screen.getAllByTestId("computed-correction-person")).toHaveLength(1)
  })

  it("⚠️ a missed punch says ADD a clock-out, not change one", async () => {
    /* There is no clock-out to move, so the instruction is different work in
       Payentry. A list that said "change 11:30 to 15:30" would send Susan
       looking for a punch that is not there. */
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [impliesArithmetic({
        answer_option_id: "worked_full_shift",
        answer_label: "They worked the full shift",
        computed_correction: proposal({
          changes: [{
            ...proposal().changes[0],
            is_new_punch: true,
            from_punch_at: "2026-12-02T11:30:00",
            to_punch_at: "2026-12-02T15:30:00",
            instruction:
              "Hunt: add a 15:30 clock-out on Wed 02 Dec (the 11:30 punch " +
              "was never closed)",
            expected_reg: "8.00",
            expected_ot: "0.50",
          }],
        }),
      })],
      default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
    })
    renderCore()
    await goTo("questions")

    expect(await screen.findByTestId("computed-correction-instruction"))
      .toHaveTextContent("add a 15:30 clock-out on Wed 02 Dec")
    expect(screen.getByTestId("computed-correction-expected"))
      .toHaveTextContent("Expect 8.00 REG + 0.50 OT that day")
  })

  it("E enters the hours, and does nothing while focus is in a field", async () => {
    /* ⚠️ The key cap is rendered on the button, so the binding has to exist —
       a cap that does nothing beside working ones is a small lie. Both guards
       are the same two `A` carries. */
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [impliesArithmetic({ computed_correction: proposal() })],
      default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
    })
    api.postPunchChanges.mockResolvedValue({
      week_id: WEEK_ID, question_id: "q-1",
      decision: { id: "d-1", outcome: "corrected", note: "" },
      punch_changes: [],
    })
    renderCore()
    await goTo("questions")
    await screen.findByTestId("finding-enter-hours")

    const field = document.createElement("textarea")
    document.body.appendChild(field)
    fireEvent.keyDown(field, { key: "e" })
    expect(api.postPunchChanges).not.toHaveBeenCalled()
    field.remove()

    fireEvent.keyDown(window, { key: "e" })
    await waitFor(() =>
      expect(api.postPunchChanges).toHaveBeenCalledWith(WEEK_ID, "q-1"),
    )
  })

  it("⚠️ E is not bound when there is nothing to enter", async () => {
    /* The binding is gated on the proposal, not on the finding being answered
       — otherwise a stray keystroke would post to a question the server has
       already said it can compute nothing for. */
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [impliesArithmetic({
        computed_correction: null,
        computed_correction_absent: "that day already totals 9.00 h",
      })],
      default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
    })
    renderCore()
    await goTo("questions")
    await screen.findByTestId("finding-answer-needs-you")

    fireEvent.keyDown(window, { key: "e" })
    expect(api.postPunchChanges).not.toHaveBeenCalled()
  })

  // ── "Enter in Payentry" ──────────────────────────────────────────────────

  /** One tickable line, as the server groups it. Hand-proven in
   *  `test_payroll_computed_correction.py`. */
  function line(over: Record<string, unknown> = {}) {
    return {
      ids: ["pc-1", "pc-2"],
      title: "Two clock-outs Tue Dec 1 → 3:30 (Leopardi, Staring)",
      where: "Time Management → Timecard",
      ticked: false,
      ticked_at: null,
      work_date: "2026-12-01",
      state: "outstanding",
      sentence: "",
      people: [],
      ...over,
    }
  }

  it("⚠️ the card is the prototype's: count, headline, ticks, and the promise", async () => {
    /* James, 2026-12-14: the checklist design is the prototype's
       `payentryList` card. Title "Enter in Payentry", a done-of-total count, a
       tickable line per change naming where in Payentry it is made, and a
       closing line that promises the check rather than showing figures. */
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      payentry_checklist: [
        line(),
        line({
          ids: ["pc-3"],
          title: "Hunt · Wed Dec 2 clock-out 3:30 (none recorded)",
          where: "Time Management → Timecard",
          ticked: true,
          work_date: "2026-12-02",
          state: "matches",
        }),
      ],
    })
    renderCore()
    await goTo("checks")

    const list = await screen.findByTestId("payentry-checklist")
    expect(list).toHaveTextContent("Enter in Payentry")
    expect(list).toHaveTextContent("1 of 2")
    expect(screen.getByTestId("payentry-checklist-headline"))
      .toHaveTextContent("Make these changes in Payentry")
    expect(list).toHaveTextContent(
      /Opas can.t write to Payentry yet, so you enter these before payroll goes in Wednesday\. Tick each one as you go\./,
    )

    const items = screen.getAllByTestId("payentry-checklist-item")
    expect(items).toHaveLength(2)
    expect(items[0]).toHaveTextContent(
      "Two clock-outs Tue Dec 1 → 3:30 (Leopardi, Staring)",
    )
    // ⚠️ Where in Payentry it is made — the half nobody would re-derive.
    expect(items[0]).toHaveTextContent("Time Management → Timecard")
    expect(items[1]).toHaveAttribute("data-ticked", "yes")
    expect(items[0]).toHaveAttribute("data-ticked", "no")

    // ⚠️ An outstanding or matching line carries NO figures — the promise
    // below is what covers them.
    expect(screen.queryByTestId("payentry-checklist-sentence")).toBeNull()
    expect(screen.getByTestId("payentry-checklist-promise"))
      .toHaveTextContent(/only hear about it if something doesn.t match/i)
  })

  it("⚠️ everything ticked changes the headline", async () => {
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      payentry_checklist: [line({ ticked: true, state: "matches" })],
    })
    renderCore()
    await goTo("checks")

    expect(await screen.findByTestId("payentry-checklist-headline"))
      .toHaveTextContent("Everything is entered")
    expect(screen.getByTestId("payentry-checklist")).toHaveTextContent("1 of 1")
  })

  it("⚠️ ticking a line sends EVERY change behind it, in one call", async () => {
    /* A clustered change is one visit to one timecard screen. Ticking the rows
       one at a time would let a line end up half ticked, which renders as
       done. */
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      payentry_checklist: [line()],
    })
    api.postPayentryTick.mockResolvedValue({
      week_id: WEEK_ID,
      ticked: true,
      moved: 2,
      payentry_checklist: [line({ ticked: true })],
    })
    renderCore()
    await goTo("checks")

    fireEvent.click(await screen.findByTestId("payentry-checklist-tick"))
    await waitFor(() =>
      expect(api.postPayentryTick).toHaveBeenCalledWith(
        WEEK_ID,
        ["pc-1", "pc-2"],
        true,
      ),
    )
    // The server's list replaces the local one — it is never the source.
    await waitFor(() =>
      expect(screen.getByTestId("payentry-checklist-item"))
        .toHaveAttribute("data-ticked", "yes"),
    )
  })

  it("⚠️ a read-only Susan sees the list and cannot tick it", async () => {
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      payentry_checklist: [line()],
    })
    renderCore({ readOnly: true })
    await goTo("checks")

    expect(await screen.findByTestId("payentry-checklist-tick")).toBeDisabled()
  })

  it("⚠️ a line that differs says so, and the promise counts them", async () => {
    /* The one state worth acting on today. Everything else is covered by the
       closing line rather than shown per row. */
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      payentry_checklist: [
        line({
          state: "differs",
          sentence:
            "Staring: Payentry printed 9.00 REG + 0.00 OT; the rule expected " +
            "8.00 REG + 1.00 OT.",
        }),
      ],
    })
    renderCore()
    await goTo("checks")

    expect(await screen.findByTestId("payentry-checklist-sentence"))
      .toHaveTextContent("the rule expected 8.00 REG + 1.00 OT")
    expect(screen.getByTestId("payentry-checklist-promise"))
      .toHaveTextContent("1 does not match.")
  })

  it("⚠️ an empty Payentry list says so rather than rendering nothing", async () => {
    /* "Nothing to change" and "the list failed to load" are the same screen
       otherwise — and the failure case arrives as a `cannot_tell` row for the
       same reason, never as an empty list. */
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, payentry_checklist: [] })
    renderCore()
    await goTo("checks")

    const list = await screen.findByTestId("payentry-checklist")
    expect(list).toHaveTextContent(/Nothing to change by hand/i)
    expect(screen.queryByTestId("payentry-checklist-item")).toBeNull()
    expect(screen.queryByTestId("payentry-checklist-headline")).toBeNull()
  })

  it("⚠️ a list that could not be read renders as a row, not as empty", async () => {
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      payentry_checklist: [line({
        ids: [], title: "The Payentry list could not be read", where: "",
        work_date: null, state: "cannot_tell",
        sentence: "Any clock-out changes already recorded are still stored; this is a read failure, not an empty list.",
      })],
    })
    renderCore()
    await goTo("checks")

    const item = await screen.findByTestId("payentry-checklist-item")
    expect(item).toHaveAttribute("data-state", "cannot_tell")
    expect(item).toHaveTextContent(/not an empty list/i)
  })

  it("an OPEN question says who it is with, and offers no Ask", async () => {
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [answeredQuestion({
        status: "open", answer_option_id: null, answer_label: null,
        answer_effect: null, answer_settles: false, decision_label: null,
        answered_by: null, answered_at: null,
      })],
      default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
    })
    renderCore()
    await goTo("questions")

    expect(await screen.findByTestId("finding-asked")).toHaveTextContent(
      "Waiting on Tom Dalton",
    )
    expect(screen.queryByTestId("finding-ask-button")).toBeNull()
  })

  it("⚠️ a tenant with nobody set is told where to set one", async () => {
    /* Not a silent fallback. A missing default must not just hide the obvious
       button and leave Susan wondering. */
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [],
      default_answerer: { user_id: null, name: null, can_answer: false },
    })
    renderCore()
    await goTo("questions")

    fireEvent.click(await screen.findByTestId("finding-ask-button"))
    expect(await screen.findByTestId("finding-ask-nobody")).toHaveTextContent(
      /Payroll setup, card 6/i,
    )
    expect(screen.queryByTestId("finding-ask-default")).toBeNull()
  })

  it("⚠️ the A key cap is bound, because showing it promises it works", async () => {
    /* A key hint that does nothing, sitting beside working 1/2/3 answers, is a
       small lie that costs more than the affordance is worth. */
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [answeredQuestion()],
      default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
    })
    renderCore()
    await goTo("questions")
    await screen.findByTestId("finding-accept-answer")

    fireEvent.keyDown(window, { key: "a" })
    await waitFor(() =>
      expect(api.postWeekDecision).toHaveBeenCalledWith(
        WEEK_ID,
        FOCUS.findings[0].key,
        "settled",
        "Tom Dalton: they left on their own",
      ),
    )
  })

  it("⚠️ and it does NOT fire while somebody is typing", async () => {
    /* The same guard the digit answers carry: a letter that settles a finding
       while a reason is being typed into a field is the kind of thing nobody
       reports — they just stop trusting the keys. */
    api.getWeekQuestions.mockResolvedValue({
      week_id: WEEK_ID,
      questions: [answeredQuestion()],
      default_answerer: { user_id: "u-tom", name: "Tom Dalton", can_answer: true },
    })
    renderCore()
    await goTo("questions")
    await screen.findByTestId("finding-accept-answer")

    const field = document.createElement("textarea")
    document.body.appendChild(field)
    try {
      fireEvent.keyDown(field, { key: "a" })
      await new Promise((r) => setTimeout(r, 50))
      expect(api.postWeekDecision).not.toHaveBeenCalled()
    } finally {
      field.remove()
    }
  })
})

/**
 * The register match — the section that used to say it had no endpoint.
 *
 * ⚠️ Each of these goes red if the thing it names is removed. The
 * fetch-failed test in particular: a section that rendered nothing on a failed
 * read would look identical to one reporting that everything matched, which is
 * exactly the claim the old note existed to avoid making.
 */
describe("the register match", () => {
  it("shows the comparison and drops the old no-endpoint note", async () => {
    renderCore()
    await goTo("checks")
    await screen.findByTestId("register-match")
    expect(screen.getByTestId("register-match-sentence").textContent).toContain(
      "Payentry deducted the workbook's figures",
    )
    // ⚠️ The note the endpoint replaced. Pinned by its words so a
    // reintroduction is caught rather than merely noticed.
    expect(
      screen.queryByText(/not shown on this screen yet/i),
    ).not.toBeInTheDocument()
  })

  it("counts matching members and lists none of them", async () => {
    renderCore()
    await goTo("checks")
    await screen.findByTestId("register-match")
    expect(screen.getAllByTestId(/^register-difference-/)).toHaveLength(2)
    expect(screen.queryByTestId("register-difference-E04")).toBeNull()
  })

  // ── a workbook week ────────────────────────────────────────────────────────

  it("offers no answers at all on a workbook week", async () => {
    renderCore()
    await goTo("checks")
    await screen.findByTestId("register-match")
    // ⚠️ **THE RULING.** Payentry deducted figures typed from the workbook, so
    // the differences are expected. Three buttons per member would be asking
    // Susan to rule on arithmetic nobody disputes.
    expect(screen.queryByTestId("register-match-group")).toBeNull()
    expect(screen.queryAllByTestId(/^register-group-answer-/)).toHaveLength(0)
    expect(screen.queryAllByTestId(/^register-answer-/)).toHaveLength(0)
  })

  it("renders no answers on a workbook week even if the server sends some", async () => {
    // ⚠️ **FOUND BY BREAK TEST, 2026-12-15.** Forcing the page's `decisions`
    // flag to true changed nothing, because the fixture's `answers` is `[]`
    // and `group` is null — the SERVER was carrying the whole protection and
    // the client flag was decoration. That is CLAUDE.md §11's "guard whose
    // protection is supplied by a layer beneath it", and the fix is to make
    // the client's refusal real rather than to delete the flag: a payload
    // like this one is exactly what a future server change could produce.
    api.getRegisterMatch.mockResolvedValue({
      ...MATCH,                       // mode: "information"
      group: MATCH_BRIDGEABLE.group,
      answers: MATCH_BRIDGEABLE.answers,
    })
    renderCore()
    await goTo("checks")
    await screen.findByTestId("register-match")
    expect(screen.queryByTestId("register-match-group")).toBeNull()
    expect(screen.queryAllByTestId(/^register-group-answer-/)).toHaveLength(0)
    expect(screen.queryAllByTestId(/^register-answer-/)).toHaveLength(0)
  })

  it("states the declared cause flatly on a workbook week", async () => {
    renderCore()
    await goTo("checks")
    const row = await screen.findByTestId("register-difference-E02")
    expect(row.textContent).toContain("18.84")
    expect(row.textContent).toContain("18.68")
    expect(row.textContent).toContain(
      "Payentry deducted the figures typed from the workbook",
    )
    // ⚠️ Not hedged. The cause comes from the week's own answer, not a guess.
    expect(row.textContent).not.toContain("Most likely")
  })

  // ── a Bridgeable week ──────────────────────────────────────────────────────

  it("makes the week one decision once Bridgeable's list is the source", async () => {
    api.getRegisterMatch.mockResolvedValue(MATCH_BRIDGEABLE)
    renderCore()
    await goTo("checks")
    const group = await screen.findByTestId("register-match-group")
    expect(group.textContent).toContain(
      "2 deductions don't match what you approved",
    )
    expect(screen.getByTestId("register-group-answer-catch_up")).toBeTruthy()
    expect(screen.getByTestId("register-group-answer-payentry_is_right")).toBeTruthy()
    expect(screen.getByTestId("register-group-answer-ask_hr_one")).toBeTruthy()
  })

  it("records the group answer against the week's own key", async () => {
    const user = userEvent.setup()
    api.getRegisterMatch.mockResolvedValue(MATCH_BRIDGEABLE)
    renderCore()
    await goTo("checks")
    await screen.findByTestId("register-match-group")
    await user.click(screen.getByTestId("register-group-answer-catch_up"))
    await waitFor(() =>
      // ⚠️ The SERVED key, and the group's kind — not a member's. Keying them
      // alike would let one answer silently supersede the other.
      expect(api.postWeekDecision).toHaveBeenCalledWith(
        WEEK_ID,
        "dues_differences::",
        "catch_up",
        "Catch up next week",
      ),
    )
  })

  it("still offers a per-member override", async () => {
    const user = userEvent.setup()
    api.getRegisterMatch.mockResolvedValue(MATCH_BRIDGEABLE)
    renderCore()
    await goTo("checks")
    await screen.findByTestId("register-difference-E02")
    await user.click(screen.getByTestId("register-answer-E02-payentry_is_right"))
    await waitFor(() =>
      expect(api.postWeekDecision).toHaveBeenCalledWith(
        WEEK_ID,
        "dues_difference:E02:",
        "payentry_is_right",
        "Payentry is right (Member E02)",
      ),
    )
  })

  it("says a difference is real when there is no cause", async () => {
    api.getRegisterMatch.mockResolvedValue(MATCH_BRIDGEABLE)
    renderCore()
    await goTo("checks")
    const row = await screen.findByTestId("register-difference-E02")
    expect(row.textContent).toContain(
      "Payentry deducted what you approved, so this is a real difference",
    )
  })

  it("offers no answers to a reader who cannot approve", async () => {
    api.getRegisterMatch.mockResolvedValue(MATCH_BRIDGEABLE)
    renderCore({ readOnly: true })
    await goTo("checks")
    await screen.findByTestId("register-difference-E02")
    expect(screen.queryByTestId("register-group-answer-catch_up")).toBeNull()
    expect(screen.queryByTestId("register-answer-E02-catch_up")).toBeNull()
  })

  // ── the gaps ───────────────────────────────────────────────────────────────

  it("groups the members it cannot compare by reason, said once each", async () => {
    renderCore()
    await goTo("checks")
    // ⚠️ Six identical sentences was the shape the walk's screenshot showed.
    // Grouping on the REASON CODE rather than the text is what lets the
    // server word it once.
    const gap = await screen.findByTestId("register-gap-E30")
    expect(gap.textContent).toBe("Member E30")
    expect(
      screen.getByTestId("register-gap-reason-not_a_union_member").textContent,
    ).toContain("Bridgeable calculated dues anyway")
    expect(
      screen.getByTestId("register-gap-reason-deducted_without_a_week_line"),
    ).toBeTruthy()
  })

  // ── the honest failure states ──────────────────────────────────────────────

  it("says the comparison could not be read rather than showing nothing", async () => {
    api.getRegisterMatch.mockRejectedValue(new Error("down"))
    renderCore()
    await goTo("checks")
    const said = await screen.findByTestId("register-match-unread")
    expect(said.textContent).toMatch(/not the same as/i)
    expect(screen.queryByTestId("register-match")).toBeNull()
  })

  it("reports an un-imported week as itself, not as agreement", async () => {
    api.getRegisterMatch.mockResolvedValue({
      ...MATCH,
      imported: false,
      matched: 0,
      compared: 0,
      differing: [],
      incomparable: [],
      sentence:
        "No register check dated 2026-11-05 has been imported, so there is nothing to check our figures against yet.",
    })
    renderCore()
    await goTo("checks")
    const sentence = await screen.findByTestId("register-match-sentence")
    expect(sentence.textContent).toContain("has been imported")
    expect(screen.queryByTestId("register-match-differences")).toBeNull()
  })
})

describe("the weekly-overtime move on the Payentry list", () => {
  const PROPOSED = {
    ids: [],
    kind: "weekly_overtime_short",
    title: "Move 2 hours from REG to OT for 14",
    where: "Payentry · hours",
    ticked: false,
    ticked_at: null,
    work_date: "2026-10-30",
    state: "proposed" as const,
    sentence:
      "34 worked + 8 sick = 42; 42 − 40 = 2 overtime, less the 0 Payentry already gave = 2 to move",
    people: ["14"],
    proposal: {
      move_hours: "2.00",
      from_pay_type: "REG",
      to_pay_type: "OT1",
      working: "34 worked + 8 sick = 42",
      after: { reg_hrs: "32", ot_hrs: "2" },
      on_date: "2026-10-30",
      reason: "Weekly 40 with paid time counting toward it",
    },
  }

  beforeEach(() => {
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      payentry_checklist: [PROPOSED],
    })
  })

  it("shows the arithmetic and what the hours become", async () => {
    renderCore()
    await goTo("checks")
    const item = await screen.findByTestId("payentry-checklist-item")
    expect(item.textContent).toContain("Move 2 hours from REG to OT")
    expect(item.textContent).toContain("42 − 40 = 2 overtime")
    expect(item.textContent).toContain("After: 32 REG + 2 OT")
  })

  it("will not let it be ticked before it is recorded", async () => {
    // ⚠️ A tick means "I entered this in Payentry". Nothing has been proposed
    // INTO Payentry until somebody presses it, so there is nothing to have
    // entered.
    renderCore()
    await goTo("checks")
    await screen.findByTestId("payentry-checklist-item")
    expect(
      screen.getByTestId("payentry-checklist-tick").hasAttribute("disabled"),
    ).toBe(true)
  })

  it("records the move as TWO corrections, REG down and OT up", async () => {
    // ⚠️ **TWO POSTS, NOT ONE.** `payroll_hour_corrections` is per pay type
    // and a move is a pair of deltas; posting only the OT would ADD hours to
    // the week rather than move them.
    const user = userEvent.setup()
    renderCore()
    await goTo("checks")
    await screen.findByTestId("payentry-checklist-item")
    await user.click(screen.getByTestId("payentry-apply-14"))
    await waitFor(() =>
      expect(api.postHourCorrection).toHaveBeenCalledTimes(2),
    )
    const [first, second] = api.postHourCorrection.mock.calls
    expect(first[1]).toMatchObject({
      empId: "14", workDate: "2026-10-30", payType: "REG", hours: "-2.00",
    })
    expect(second[1]).toMatchObject({
      empId: "14", workDate: "2026-10-30", payType: "OT1", hours: "2.00",
    })
    // Both carry the rule's own reason — a correction without one is
    // unreviewable six weeks later.
    expect(first[1].reason).toContain("Weekly 40")
  })

  it("offers no button to a reader who cannot approve", async () => {
    renderCore({ readOnly: true })
    await goTo("checks")
    const item = await screen.findByTestId("payentry-checklist-item")
    expect(screen.queryByTestId("payentry-apply-14")).toBeNull()
    expect(item.textContent).toContain("payroll.approve")
  })
})

describe("the population the dues total is over", () => {
  it("says how many on the week owe no dues, and why, before she approves", async () => {
    renderCore()
    await goTo("checks")
    const row = await screen.findByTestId("owes-no-dues")
    // ⚠️ **THE DENOMINATOR.** Until 2026-12-15 the dues total covered
    // everybody with hours and a rate, union or not — six non-members and
    // $85.70 inside week 44's real figure — and no screen said what the total
    // covered. That silence is why a register was needed to find it.
    expect(row.textContent).toContain("2 of 15")
    expect(row.textContent).toContain("not on the roster as a union member")
    expect(row.textContent).toContain("still on probation")
  })

  it("says each reason once, however many people share it", async () => {
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      dues: {
        ...FOCUS.dues,
        on_the_week: 17,
        no_dues: [1, 2, 3, 4].map((i) => ({
          emp_id: `91${i}`,
          employee_id: `emp-91${i}`,
          person: `Nobody ${i}`,
          reason: "not_a_union_member",
          why: "not on the roster as a union member",
        })),
      },
    })
    renderCore()
    await goTo("checks")
    const row = await screen.findByTestId("owes-no-dues")
    expect(row.textContent).toContain("4 of 17")
    expect(
      row.textContent!.match(/not on the roster as a union member/g),
    ).toHaveLength(1)
  })

  it("opens the PERSON from a name, which is their only entrance", async () => {
    // ⚠️ **FOUND BY WALKING IT.** The walk clicked `week-row-14` to reach a
    // non-member's pane and timed out: a person who owes no dues has no dues
    // row, so they are absent from the week table — which is where every
    // other route to a member pane starts. Recording a union hire as a member
    // is exactly what somebody needs to do to one of them, and until this
    // line he could not be reached at all.
    //
    // ⚠️ **AND THE PANE THIS USED TO OPEN WAS ITSELF THE DEFECT.** It carried
    // its own copy of the union control, which made the week's dues list one
    // of two places that set membership — and the only one that worked, since
    // the other needed the person to have hours. Production, 2026-12-19: the
    // eight people whose records needed changing were on no week at all. The
    // name now opens the PERSON, which needs no week and owns the controls.
    const user = userEvent.setup()
    renderCore()
    await goTo("checks")
    await screen.findByTestId("owes-no-dues")
    await user.click(screen.getByTestId("no-dues-9101"))
    await waitFor(() =>
      expect(navigated).toContain("/payroll/people/emp-9101"))
  })

  it("says 'none' rather than going blank when everybody owes dues", async () => {
    // ⚠️ A blank line and "nobody was excluded" are different facts, and the
    // blank is the one that reads as "this was not checked".
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      dues: { ...FOCUS.dues, on_the_week: 13, no_dues: [] },
    })
    renderCore()
    await goTo("checks")
    const row = await screen.findByTestId("owes-no-dues")
    expect(row.textContent).toContain("none")
  })
})

describe("where this week's deductions came from", () => {
  it("asks on the approve step, with the workbook pre-selected", async () => {
    renderCore()
    await goTo("checks")
    await screen.findByTestId("dues-source")
    expect(
      screen.getByTestId("dues-source-workbook").getAttribute("aria-pressed"),
    ).toBe("true")
    expect(
      screen.getByTestId("dues-source-bridgeable_list").getAttribute("aria-pressed"),
    ).toBe("false")
  })

  it("says what each answer means for Thursday", async () => {
    const user = userEvent.setup()
    renderCore()
    await goTo("checks")
    const card = await screen.findByTestId("dues-source")
    expect(card.textContent).toContain("differences are expected")
    await user.click(screen.getByTestId("dues-source-bridgeable_list"))
    expect(card.textContent).toContain("should match to the cent")
  })

  it("sends the answer with the approval", async () => {
    const user = userEvent.setup()
    renderCore()
    await goTo("checks")
    await screen.findByTestId("dues-source")
    await user.click(screen.getByTestId("dues-source-bridgeable_list"))
    await user.click(screen.getByTestId("approve-week"))
    await waitFor(() =>
      expect(api.approveWeek).toHaveBeenCalledWith(WEEK_ID, "bridgeable_list"),
    )
  })

  it("sends the pre-selected answer when she does not change it", async () => {
    const user = userEvent.setup()
    renderCore()
    await goTo("checks")
    await screen.findByTestId("dues-source")
    await user.click(screen.getByTestId("approve-week"))
    await waitFor(() =>
      // ⚠️ The screen sends its default; the DATABASE does not have one. A
      // week approved through this page says "the workbook" because Susan saw
      // the question, and a week approved before it existed stays NULL.
      expect(api.approveWeek).toHaveBeenCalledWith(WEEK_ID, "workbook"),
    )
  })

  it("does not offer the question to a reader who cannot approve", async () => {
    renderCore({ readOnly: true })
    await goTo("checks")
    await screen.findByTestId("dues-source")
    expect(
      screen.getByTestId("dues-source-workbook").hasAttribute("disabled"),
    ).toBe(true)
  })
})

/**
 * ⚠️ **THE THREE STATES NO WALK REACHES.** The register-match walk sees
 * `week-recalc-done` after a real upload, which is the happy path and the
 * only one a walk can produce — a walk cannot make the recompute fail. So
 * `failed`, `skipped` and the running state were shipped with NO test at all,
 * and they are the ones that matter most: a person who entered hours and saw
 * nothing happen needs to be told the figures were not worked out, and told
 * why, in words that are not "500".
 *
 * Driven through `postWeekDecision` because every write that can change the
 * figures goes through the same `withRecalc` wrapper — so these assert the
 * wrapper's reporting, not one endpoint's.
 */
describe("what the Focus says while the figures are being worked out", () => {
  async function answerWith(reply: unknown) {
    const user = userEvent.setup()
    api.postWeekDecision.mockResolvedValue(reply)
    renderCore()
    await screen.findByTestId("finding-configured_member_missing_from_export")
    await user.keyboard("2")
    await waitFor(() => expect(api.postWeekDecision).toHaveBeenCalled())
  }

  it("says the figures were worked out, and for how many people", async () => {
    await answerWith({ recalculated: { ran: true, status: "calculated", members: 11 } })
    expect(await screen.findByTestId("week-recalc-done"))
      .toHaveTextContent("Figures worked out for 11 people")
  })

  it("says 'person' for one, because 1 people is how a screen loses trust", async () => {
    await answerWith({ recalculated: { ran: true, status: "calculated", members: 1 } })
    expect(await screen.findByTestId("week-recalc-done"))
      .toHaveTextContent("Figures worked out for 1 person")
  })

  it("⚠️ says the save survived when the recompute did NOT", async () => {
    await answerWith({
      recalculated: {
        ran: false, status: "imported",
        failed_because: "two people share file number 14",
      },
    })
    const failed = await screen.findByTestId("week-recalc-failed")
    // Both halves, and the first is the one that stops a person re-entering
    // everything: what they typed IS saved.
    expect(failed).toHaveTextContent(/What you entered was saved/i)
    expect(failed).toHaveTextContent("two people share file number 14")
    // Not dressed up as success.
    expect(screen.queryByTestId("week-recalc-done")).toBeNull()
  })

  it("says why nothing changed when the week is closed to recalculation", async () => {
    await answerWith({
      recalculated: {
        ran: false, status: "approved",
        skipped_because: "the week is approved",
      },
    })
    expect(await screen.findByTestId("week-recalc-skipped"))
      .toHaveTextContent("Figures unchanged — the week is approved.")
  })

  it("⚠️ claims nothing when the endpoint does not recalculate", async () => {
    // An endpoint with no `recalculated` block must leave the line ABSENT.
    // Defaulting to "worked out" here would be a screen that says the figures
    // are current whenever a write returns 200 — the precise failure this
    // whole change exists to end, wearing a reassuring sentence.
    await answerWith({})
    await waitFor(() =>
      expect(screen.queryByTestId("week-recalculating")).toBeNull())
    expect(screen.queryByTestId("week-recalc-done")).toBeNull()
    expect(screen.queryByTestId("week-recalc-failed")).toBeNull()
    expect(screen.queryByTestId("week-recalc-skipped")).toBeNull()
  })
})

/**
 * ⚠️ **THE LINE THAT REPLACES SIX QUESTIONS NOBODY CAN ANSWER.** Production,
 * 2026-12-21: Johnson, Mclaurin, Reeves, Pille and Baran are all
 * `is_union_member AND active` with `payroll_status = NULL` and no cheque
 * since spring. Each produced a question asking why an active member was
 * missing from a week they had no business being in. A list somebody learns
 * to skip is how Stevenson went unpaid.
 */
describe("what the Focus says about people it is NOT asking about", () => {
  it("says how many, and how long, in plain words", async () => {
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      long_unpaid: {
        held_back: 5, weeks: 8, cutoff: "2026-09-05",
        newest_last_paid: "2026-06-25",
        file_numbers: ["10", "33", "34", "5", "8"],
      },
    })
    renderCore()
    const note = await screen.findByTestId("long-unpaid-note")
    expect(note).toHaveTextContent(
      "5 people on the roster have not been paid since Jun 25, 2026 — not asked about.")
  })

  it("reads 'person' and 'has' for one", async () => {
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      long_unpaid: {
        held_back: 1, weeks: 8, cutoff: "2026-09-05",
        newest_last_paid: "2026-01-29", file_numbers: ["10"],
      },
    })
    renderCore()
    expect(await screen.findByTestId("long-unpaid-note")).toHaveTextContent(
      "1 person on the roster has not been paid since Jan 29, 2026 — not asked about.")
  })

  it("⚠️ renders NOTHING when nobody was held back", async () => {
    // "0 people not asked about" is a sentence somebody must read before
    // ignoring it, every week. Absence is the right rendering of absence.
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, long_unpaid: null })
    renderCore()
    await screen.findByTestId("findings")
    expect(screen.queryByTestId("long-unpaid-note")).toBeNull()
  })

  it("renders nothing when the server does not send the field at all", async () => {
    // ⚠️ An older server, or a cached payload mid-deploy. `undefined` must
    // read as "nobody", never as a crash on the findings section.
    api.getWeekFocus.mockResolvedValue(FOCUS)
    renderCore()
    await screen.findByTestId("findings")
    expect(screen.queryByTestId("long-unpaid-note")).toBeNull()
  })
})

/**
 * ⚠️ **§2 MOUNTED, NOT JUST BUILT.** A component that exists and nothing
 * renders is the defect this whole rebuild exists to end — the calculate
 * button, `admit_new_person`, `UnionMembershipPaneBody`. These assert the step
 * is reachable from the Focus a person actually opens.
 */
describe("the week's files, inside the week's Focus", () => {
  const FILES = {
    files: {
      employee_hours: {
        kind: "employee_hours", filename: "hours.pdf",
        arrived_at: "2026-12-19T13:13:30Z", rows_parsed: 170,
        uploaded_by: "Susan Walkthrough", how: "upload", replaced: 0,
      },
      punch_location: null,
    },
    can_replace: true,
    missing: [],
  }

  it("the step is rendered by the Focus", async () => {
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, week_files: FILES })
    renderCore()
    await goTo("files")
    expect(await screen.findByTestId("week-files")).toHaveTextContent("hours.pdf")
  })

  it("⚠️ an IMPORTED week with hours still offers a way to replace them", async () => {
    // The gap, exactly: before this the upload card appeared only while the
    // week was EMPTY, so a week that needed re-reading had no door at all and
    // the setup page's register card took the wrong file instead.
    const user = userEvent.setup()
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, week_files: FILES })
    renderCore()
    await goTo("files")
    await screen.findByTestId("week-files")
    // No upload card until asked for — the week has its hours.
    expect(screen.queryByTestId("upload-card")).toBeNull()
    await user.click(screen.getByTestId("replace-hours"))
    expect(await screen.findByTestId("upload-card")).toBeInTheDocument()
  })

  it("an approved week offers no replacement from inside the Focus", async () => {
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS, status: "approved",
      week_files: { ...FILES, can_replace: false },
    })
    renderCore()
    await goTo("files")
    await screen.findByTestId("week-files")
    expect(screen.queryByTestId("replace-hours")).toBeNull()
    expect(screen.getByTestId("replace-hours-locked")).toBeInTheDocument()
  })
})

describe("the question says who it is about", () => {
  it("⚠️ names the person instead of showing a file number", async () => {
    // James, 2026-12-22, on the live screen: *"'Open 25's timecard' / 'He
    // didn't work' shows an id and assumes a 'he'. #25 is Stevenson, the one
    // person whose question really matters here."*
    renderCore()
    await screen.findByTestId("finding-configured_member_missing_from_export")
    expect(screen.getByTestId("question-person-label"))
      .toHaveTextContent("Stevenson, Harlan · #12008")
  })

  it("⚠️ the timecard link names the person, not the number", async () => {
    renderCore()
    await screen.findByTestId("finding-configured_member_missing_from_export")
    const link = screen.getByTestId("finding-open-timecard")
    expect(link).toHaveTextContent("Open Stevenson’s timecard")
    expect(link).not.toHaveTextContent("Open 12008")
  })

  it("carries the facts the decision needs, without a navigation", async () => {
    renderCore()
    await screen.findByTestId("finding-configured_member_missing_from_export")
    const box = screen.getByTestId("question-person")
    expect(box).toHaveTextContent("Oct 29, 2026")
    expect(box).toHaveTextContent("40.00")
    expect(box).toHaveTextContent("no status recorded")
    expect(box).toHaveTextContent("member")
  })
})

describe("the header chip states the week's real state", () => {
  it("⚠️ a calculated week where nobody owes dues says $0.00, not 'not calculated'", async () => {
    // The chip used to infer "calculated" from the presence of dues ROWS, so
    // a week with no union members on it read as never calculated. A week
    // with no members is a real week.
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS, status: "calculated", calculated_at: "2026-12-23T10:00:00Z",
      dues: { ...FOCUS.dues, total: null },
    })
    api.getUnionDuesPane.mockResolvedValue({ ...DUES, members: [] })
    renderCore()
    const chip = await screen.findByTestId("dues-chip")
    expect(chip).toHaveTextContent("$0.00")
    expect(chip).not.toHaveTextContent("not calculated")
  })

  it("an imported week that has never been calculated says so", async () => {
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS, status: "imported", calculated_at: null,
      dues: { ...FOCUS.dues, total: null },
    })
    api.getUnionDuesPane.mockResolvedValue({ ...DUES, members: [] })
    renderCore()
    expect(await screen.findByTestId("dues-chip"))
      .toHaveTextContent("not calculated")
  })

  it("shows the figure when there is one", async () => {
    renderCore()
    expect(await screen.findByTestId("dues-chip")).toHaveTextContent("$")
  })
})

describe("the week with a file on it", () => {
  it("⚠️ never says 'Upload the file above' under a file that is there", async () => {
    // James, 2026-12-22, reading week 44 in production: the sentence was
    // written for an empty week and never asked whether the week had a file.
    // Week 44 has 170 pay lines and was being told to go and get some.
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, status: "calculated" })
    api.getUnionDuesPane.mockResolvedValue({ ...DUES, members: [] })
    renderCore()
    await goTo("checks")
    const week = await screen.findByTestId("the-week")
    expect(week).not.toHaveTextContent(/Upload the Employee\s+Hours file above/i)
    expect(week).toHaveTextContent(/owes dues/i)
  })

  it("still tells an empty week to load its hours", async () => {
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, status: "awaiting_hours" })
    api.getUnionDuesPane.mockResolvedValue({ ...DUES, members: [] })
    renderCore()
    await goTo("checks")
    expect(await screen.findByTestId("the-week"))
      .toHaveTextContent(/Load the Employee\s+Hours file/i)
  })
})

describe("the week in steps", () => {
  it("shows three steps, and only the open one's content", async () => {
    renderCore()
    await screen.findByTestId("week-steps")
    expect(screen.getByTestId("step-files")).toBeInTheDocument()
    expect(screen.getByTestId("step-questions")).toBeInTheDocument()
    expect(screen.getByTestId("step-checks")).toBeInTheDocument()
    // ⚠️ The point of steps. The fixture has an open question, so Questions
    // is where it lands — and the week table is NOT also on screen.
    expect(screen.getByTestId("findings")).toBeInTheDocument()
    expect(screen.queryByTestId("the-week")).not.toBeInTheDocument()
  })

  it("⚠️ opens on the first step that wants something, not always on Files", async () => {
    // Landing on Files every time puts a settled card in front of somebody
    // whose week has questions waiting — one click of friction, every open.
    renderCore()
    await waitFor(() =>
      expect(screen.getByTestId("step-questions"))
        .toHaveAttribute("data-active", "yes"))
  })

  it("a week with no hours opens on Files", async () => {
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, status: "awaiting_hours" })
    api.getUnionDuesPane.mockResolvedValue({ ...DUES, members: [] })
    renderCore()
    await waitFor(() =>
      expect(screen.getByTestId("step-files"))
        .toHaveAttribute("data-active", "yes"))
  })

  it("a week with nothing outstanding opens on Checks", async () => {
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, findings: [] })
    renderCore()
    await waitFor(() =>
      expect(screen.getByTestId("step-checks"))
        .toHaveAttribute("data-active", "yes"))
  })

  it("⚠️ does NOT gate: Checks opens with questions outstanding", async () => {
    // The answer to a question is often IN the week table. A step that
    // refused to open until the questions were done would make Questions a
    // door rather than a place, and she would start avoiding it.
    renderCore()
    await goTo("checks")
    expect(screen.getByTestId("the-week")).toBeInTheDocument()
  })

  it("the Questions step carries the count of what it is NOT asking", async () => {
    // The quiet line belongs at the top of Questions — it is the denominator
    // of the list she is working through.
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      long_unpaid: { held_back: 5, weeks: 8, cutoff: "2026-08-31",
                     newest_last_paid: "2026-05-15" },
    })
    renderCore()
    await goTo("questions")
    expect(screen.getByTestId("long-unpaid-note")).toBeInTheDocument()
  })
})

describe("one question at a time, with a way back", () => {
  const THREE = [
    FOCUS.findings[0],
    { ...FOCUS.findings[0], key: "k2", message: "Second question.",
      file_number: "2", person: null },
    { ...FOCUS.findings[0], key: "k3", message: "Third question.",
      file_number: "3", person: null },
  ]

  it("says where she is, not only how much is left", async () => {
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, findings: THREE })
    renderCore()
    await goTo("questions")
    expect(await screen.findByText("Question 1 of 3")).toBeInTheDocument()
  })

  it("⚠️ 'Leave for now' moves on and records NOTHING", async () => {
    // Writing `asked` to reach the next question would put a decision in the
    // week's history that nobody made — and `asked` means somebody WAS
    // asked, which would then be false in writing on a pay week.
    const user = userEvent.setup()
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, findings: THREE })
    renderCore()
    await goTo("questions")
    await user.click(await screen.findByTestId("question-leave"))
    expect(await screen.findByText("Question 2 of 3")).toBeInTheDocument()
    expect(api.postWeekDecision).not.toHaveBeenCalled()
  })

  it("⚠️ Back returns to a question already passed", async () => {
    // `open[0]` could not do this: answering question 2 made 3 the first
    // open one and there was no way to return to 2 and change the answer.
    const user = userEvent.setup()
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, findings: THREE })
    renderCore()
    await goTo("questions")
    await user.click(await screen.findByTestId("question-leave"))
    await screen.findByText("Question 2 of 3")
    await user.click(screen.getByTestId("question-back"))
    expect(await screen.findByText("Question 1 of 3")).toBeInTheDocument()
    expect(api.postWeekDecision).not.toHaveBeenCalled()
  })

  it("Back is unavailable on the first question", async () => {
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, findings: THREE })
    renderCore()
    await goTo("questions")
    expect(await screen.findByTestId("question-back")).toBeDisabled()
  })

  it("Leave for now is unavailable on the last one", async () => {
    const user = userEvent.setup()
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, findings: THREE })
    renderCore()
    await goTo("questions")
    await user.click(await screen.findByTestId("question-leave"))
    await user.click(screen.getByTestId("question-leave"))
    await screen.findByText("Question 3 of 3")
    expect(screen.getByTestId("question-leave")).toBeDisabled()
  })

  it("⚠️ the number keys still answer the question she is LOOKING at", async () => {
    // The keys used to answer `open[0]`. With a cursor they have to follow
    // it, or "2" answers a question that is not on screen.
    const user = userEvent.setup()
    api.getWeekFocus.mockResolvedValue({ ...FOCUS, findings: THREE })
    renderCore()
    await goTo("questions")
    await user.click(await screen.findByTestId("question-leave"))
    await screen.findByText("Question 2 of 3")
    await user.keyboard("2")
    await waitFor(() =>
      expect(api.postWeekDecision).toHaveBeenCalledWith(
        WEEK_ID, "k2", expect.anything(), expect.anything()))
  })
})

describe("the Focus does not move under her", () => {
  it("⚠️ answering the LAST question leaves her on Questions", async () => {
    // Found by payroll-week44-walkthrough on 2026-12-23, not by a test.
    // The landing step was derived on every render, so emptying the open
    // list made `openingStep` say "checks" and the Focus jumped out of
    // Questions on its own — taking the answered list she had just written
    // off the screen with it.
    const user = userEvent.setup()
    renderCore()
    // ⚠️ **NO `goTo` HERE, AND THAT IS THE WHOLE TEST.** Clicking the step
    // sets it explicitly, so `landed` reads the click and the derivation is
    // never consulted — the first version of this test did exactly that and
    // stayed green under the broken code. Caught by running the break, not
    // by reading it. The fixture LANDS on Questions; leave it there.
    await waitFor(() =>
      expect(screen.getByTestId("step-questions"))
        .toHaveAttribute("data-active", "yes"))
    await screen.findByTestId("finding-configured_member_missing_from_export")

    // Answer the only open question, and let the Focus reload.
    api.getWeekFocus.mockResolvedValue({
      ...FOCUS,
      decisions: [{ finding_key: FOCUS.findings[0].key, outcome: "not_an_issue",
                    note: null, decided_at: "2026-12-23T10:00:00Z" }],
    })
    await user.click(screen.getByTestId("answer-2"))

    await waitFor(() =>
      expect(screen.getByTestId("step-questions"))
        .toHaveAttribute("data-active", "yes"))
    expect(screen.getByTestId("answered-findings")).toBeInTheDocument()
  })
})
