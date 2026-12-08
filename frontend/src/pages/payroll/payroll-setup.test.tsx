/**
 * Payroll setup — the three turn-on controls.
 *
 * ⚠️ **WHAT THESE TESTS ARE ACTUALLY FOR.** The three endpoints behind this
 * page already have backend coverage of who may call them
 * (`test_payroll_upload_permission.py` asserts the payroll role gets 403 on
 * the switch and the reconcile, and that nothing uploads while the switch is
 * off). None of that is re-asserted here, because a vitest mock cannot
 * enforce a permission and a test that appeared to would be worse than its
 * absence.
 *
 * What is NEW and only testable here is the page's *honesty* about state:
 * that it never claims the switch is off when it could not read it, that it
 * confirms before every write, that it reports what changed rather than going
 * quiet, and that nothing is blank.
 */

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

import {
  CHECKING_SUFFIX,
  failureText,
  gotNoReply,
} from "@/lib/payroll/failure"

import PayrollSetup from "./payroll-setup"

const setupApi = vi.hoisted(() => ({
  getDataEnabled: vi.fn(),
  setDataEnabled: vi.fn(),
  reconcileRegisterPeople: vi.fn(),
  listRegisterImports: vi.fn(),
  getRosterStatus: vi.fn(),
  // ⚠️ Added with the union-form card (5b). A mock that lists exports
  // explicitly fails LOUDLY when the page grows a new call — 30 tests went
  // red at once — which is the behaviour worth having: a mock returning
  // undefined for an unknown export would have let the card silently render
  // nothing in every one of them.
  getUnionFormSettings: vi.fn(),
  setUnionFormSettings: vi.fn(),
  // ⚠️ Added with card 5 (Payroll 6), and adding them is what the comment
  // above predicted: 42 of this file's 48 tests went red at once when the
  // page grew these calls and the mock did not have them. That is the mock
  // working — an auto-mock returning undefined would have let card 5 render
  // nothing in every test here and said so in none of them.
  getInboundSettings: vi.fn(),
  issueInboundAddress: vi.fn(),
  setInboundAllowedSenders: vi.fn(),
  // ⚠️ Added with card 6 (Tom's hours questions, PR A), and the comment two
  // blocks up predicted this one too: 59 of this file's 65 tests went red at
  // once when the page grew these calls and the mock did not have them. Third
  // time the explicit mock has caught a new page call rather than rendering
  // nothing in silence, which is why the list stays explicit.
  getHoursQuestions: vi.fn(),
  setHoursQuestionsTo: vi.fn(),
}))
vi.mock("@/lib/payroll/setup-api", () => setupApi)

const focusApi = vi.hoisted(() => ({ uploadRegister: vi.fn() }))
vi.mock("@/lib/payroll/focus-api", () => focusApi)

const IMPORT_CLEAN = {
  import_id: "imp-1",
  pages: 7,
  checks_parsed: 11,
  checks_inserted: 11,
  checks_duplicate: 0,
  checks_failed: 0,
  summary_blocks_skipped: 2,
  rates_written: 11,
  report: {
    employees: 11,
    inserted: 11,
    rates: { written: 11, corrected: 0, unchanged: 0, no_roster_row: [] },
  },
}

const RECONCILE_DRY = {
  employees_seen: 11,
  union_members_proved: 9,
  applied: [],
  proposals: [
    { emp_id: "12001", field: "display_name", register_says: "A Smith",
      roster_says: null, verdict: "fill", why: "roster blank" },
    { emp_id: "12002", field: "is_union_member", register_says: "True",
      roster_says: null, verdict: "fill", why: "dues deducted" },
    { emp_id: "12003", field: "display_name", register_says: "B Jones",
      roster_says: "Robert Jones", verdict: "conflict", why: "disagree" },
  ],
  conflicts: [
    { emp_id: "12003", field: "display_name", register_says: "B Jones",
      roster_says: "Robert Jones", verdict: "conflict", why: "disagree" },
  ],
  ambiguous_names: {},
  dry_run: true,
}

function refused(code: string, message: string) {
  return { response: { data: { detail: { code, message } } } }
}

const INBOUND_EMPTY = {
  domain: "in.getbridgeable.com",
  address: null,
  address_created_at: null,
  allowed_senders: [],
  max_attachment_bytes: 26214400,
  max_attachment_bytes_provenance: {
    status: "assumed",
    note: "a declared setting until measured on the real account",
  },
  accepted_extensions: [".csv", ".pdf", ".xls", ".xlsx"],
  messages: [],
}

const INBOUND_ADDRESS = "payroll-mbnooq6bikic33yk35htwobnsnrpirdj@in.getbridgeable.com"

const INBOUND_WITH_ADDRESS = {
  ...INBOUND_EMPTY,
  address: INBOUND_ADDRESS,
  address_created_at: "2026-12-07T11:00:00+00:00",
  allowed_senders: ["reports@payentry.com"],
}

const HOURS_QUESTIONS_USERS = [
  { user_id: "u-tom", name: "Tom Dalton", email: "tom@sunnycrest.example.com",
    can_answer: true },
  { user_id: "u-pat", name: "Pat Reilly", email: "pat@sunnycrest.example.com",
    can_answer: false },
]

const HOURS_QUESTIONS_NOBODY = {
  default_user_id: null,
  default_user_name: null,
  default_user_active: false,
  default_user_can_answer: false,
  users: HOURS_QUESTIONS_USERS,
  permission_key: "payroll.hours_answer",
}

const HOURS_QUESTIONS_TOM = {
  ...HOURS_QUESTIONS_NOBODY,
  default_user_id: "u-tom",
  default_user_name: "Tom Dalton",
  default_user_active: true,
  default_user_can_answer: true,
}

beforeEach(() => {
  // The union-form card reads its settings on mount in every test that
  // renders the page; unresolved, it would warn about an un-awaited promise
  // in all of them. All four unset is the real default state.
  setupApi.getUnionFormSettings.mockResolvedValue({
    payroll_union_form_due_day: null,
    payroll_union_local: null,
    payroll_union_plant: null,
    payroll_form_completed_by: null,
  })
  vi.clearAllMocks()
  setupApi.getDataEnabled.mockResolvedValue({
    setting: "payroll_data_enabled",
    enabled: false,
  })
  setupApi.setDataEnabled.mockResolvedValue({
    setting: "payroll_data_enabled",
    enabled: true,
    changed: true,
  })
  // ⚠️ Card 5's default is the HONEST empty state: no address issued and an
  // empty allow-list, which is what a tenant that has never set this up holds.
  // ⚠️ Card 6's default is the honest empty state too: NOBODY is set, which is
  // what every tenant holds until an admin picks somebody. `users` carries two
  // people so the picker has something to show and so "cannot answer yet" has
  // a case — a one-entry list could not tell the two apart.
  setupApi.getHoursQuestions.mockResolvedValue(HOURS_QUESTIONS_NOBODY)
  setupApi.setHoursQuestionsTo.mockResolvedValue(HOURS_QUESTIONS_TOM)
  setupApi.getInboundSettings.mockResolvedValue(INBOUND_EMPTY)
  setupApi.issueInboundAddress.mockResolvedValue(INBOUND_WITH_ADDRESS)
  setupApi.setInboundAllowedSenders.mockResolvedValue(INBOUND_WITH_ADDRESS)
  setupApi.reconcileRegisterPeople.mockResolvedValue(RECONCILE_DRY)
  focusApi.uploadRegister.mockResolvedValue(IMPORT_CLEAN)
  setupApi.listRegisterImports.mockResolvedValue({ imports: [], count: 0 })
  setupApi.getRosterStatus.mockResolvedValue({
    employees: 0, with_display_name: 0, union_members: 0,
    last_reconciled_at: null,
  })
})

// ── the switch's state is the one fact this page exists to show ──────────────

describe("the data switch", () => {
  it("says OFF when it is off, and what that means", async () => {
    render(<PayrollSetup />)
    const state = await screen.findByTestId("switch-state")
    expect(state).toHaveTextContent("OFF")
    expect(state).toHaveTextContent(/no payroll export can be imported/i)
    expect(screen.getByTestId("switch-on")).toBeInTheDocument()
  })

  it("says ON when it is on, and offers the way back off", async () => {
    setupApi.getDataEnabled.mockResolvedValue({
      setting: "payroll_data_enabled",
      enabled: true,
    })
    render(<PayrollSetup />)
    const state = await screen.findByTestId("switch-state")
    expect(state).toHaveTextContent("ON")
    expect(screen.getByTestId("switch-off")).toBeInTheDocument()
    expect(screen.queryByTestId("switch-on")).not.toBeInTheDocument()
  })

  it("⚠️ an UNREADABLE switch is not reported as OFF, and offers no button", async () => {
    // The shape this guards: `enabled` defaulting to false on a failed read
    // would render a turn-on button next to the word OFF, which is a claim
    // about this company's settings that nothing measured.
    setupApi.getDataEnabled.mockRejectedValue(new Error("boom"))
    render(<PayrollSetup />)
    expect(await screen.findByTestId("switch-unreadable")).toBeInTheDocument()
    expect(screen.queryByTestId("switch-state")).not.toBeInTheDocument()
    expect(screen.queryByTestId("switch-on")).not.toBeInTheDocument()
    expect(screen.queryByTestId("switch-off")).not.toBeInTheDocument()
  })

  it("confirms before turning it on, and names what is being accepted", async () => {
    const user = userEvent.setup()
    render(<PayrollSetup />)
    await user.click(await screen.findByTestId("switch-on"))

    // Nothing has been written yet.
    expect(setupApi.setDataEnabled).not.toHaveBeenCalled()
    const panel = screen.getByTestId("switch-on-confirm")
    expect(panel).toHaveTextContent(/pay rates, hours, union dues/i)
    expect(panel).toHaveTextContent(/recorded against the change/i)

    await user.click(screen.getByTestId("switch-on-yes"))
    await waitFor(() => expect(setupApi.setDataEnabled).toHaveBeenCalledWith(true))
    expect(await screen.findByTestId("switch-said")).toHaveTextContent(/now ON/)
  })

  it("cancelling writes nothing", async () => {
    const user = userEvent.setup()
    render(<PayrollSetup />)
    await user.click(await screen.findByTestId("switch-on"))
    await user.click(screen.getByTestId("switch-on-no"))
    expect(setupApi.setDataEnabled).not.toHaveBeenCalled()
    expect(screen.queryByTestId("switch-said")).not.toBeInTheDocument()
    expect(screen.getByTestId("switch-on")).toBeInTheDocument()
  })

  it("a no-op write says so rather than claiming a change", async () => {
    const user = userEvent.setup()
    setupApi.setDataEnabled.mockResolvedValue({
      setting: "payroll_data_enabled",
      enabled: true,
      changed: false,
    })
    render(<PayrollSetup />)
    await user.click(await screen.findByTestId("switch-on"))
    await user.click(screen.getByTestId("switch-on-yes"))
    expect(await screen.findByTestId("switch-said")).toHaveTextContent(
      /No change — it was already on/i,
    )
  })

  it("a refused write is reported in the server's own words", async () => {
    const user = userEvent.setup()
    setupApi.setDataEnabled.mockRejectedValue(
      refused("forbidden", "Admin privileges required"),
    )
    render(<PayrollSetup />)
    await user.click(await screen.findByTestId("switch-on"))
    await user.click(screen.getByTestId("switch-on-yes"))
    expect(await screen.findByTestId("switch-said")).toHaveTextContent(
      "Admin privileges required",
    )
  })

  it("turning it OFF says plainly that nothing is deleted", async () => {
    const user = userEvent.setup()
    setupApi.getDataEnabled.mockResolvedValue({
      setting: "payroll_data_enabled",
      enabled: true,
    })
    render(<PayrollSetup />)
    await user.click(await screen.findByTestId("switch-off"))
    expect(screen.getByTestId("switch-off-confirm")).toHaveTextContent(
      /already loaded stay exactly as they are/i,
    )
  })
})

// ── the register upload ──────────────────────────────────────────────────────

describe("the register upload", () => {
  async function switchedOn() {
    setupApi.getDataEnabled.mockResolvedValue({
      setting: "payroll_data_enabled",
      enabled: true,
    })
    render(<PayrollSetup />)
    await screen.findByTestId("switch-state")
  }

  it("while the switch is off, says so and offers no file picker", async () => {
    render(<PayrollSetup />)
    expect(await screen.findByTestId("register-blocked")).toHaveTextContent(
      /Turn it on in step 1 first/i,
    )
    expect(screen.queryByTestId("register-file")).not.toBeInTheDocument()
  })

  it("with no file chosen, says what to do next rather than nothing", async () => {
    await switchedOn()
    expect(screen.getByTestId("register-no-file")).toHaveTextContent(
      /Choose a register PDF/i,
    )
  })

  it("confirms, then reports checks, people and pages", async () => {
    const user = userEvent.setup()
    await switchedOn()
    const file = new File(["%PDF-1.4"], "register.pdf", {
      type: "application/pdf",
    })
    await user.upload(screen.getByTestId("register-file"), file)

    await user.click(screen.getByTestId("register-upload"))
    expect(focusApi.uploadRegister).not.toHaveBeenCalled()
    expect(screen.getByTestId("register-upload-confirm")).toHaveTextContent(
      "register.pdf",
    )

    await user.click(screen.getByTestId("register-upload-yes"))
    const result = await screen.findByTestId("register-result")
    expect(result).toHaveTextContent("11 checks")
    expect(result).toHaveTextContent("11 people")
    expect(result).toHaveTextContent("7 pages")
    expect(screen.getByTestId("register-clean")).toBeInTheDocument()
  })

  it("⚠️ failed checks are reported as NOT stored, never summarised away", async () => {
    // The shape this guards: an import that reports only its successes reads
    // as a clean load. 2 checks that did not add up are 2 people whose pay is
    // not in the system, and nothing else on this page would say so.
    const user = userEvent.setup()
    focusApi.uploadRegister.mockResolvedValue({
      ...IMPORT_CLEAN,
      checks_inserted: 9,
      checks_duplicate: 3,
      checks_failed: 2,
      report: {
        employees: 11,
        ambiguous_names: { "12004": ["R Jones", "Robert Jones"] },
        unknown_codes: { XTRA: 2 },
        union_salary_anomalies: [
          { emp_id: "12005", check_number: "9001", check_date: "2026-11-05" },
        ],
      },
    })
    await switchedOn()
    await user.upload(
      screen.getByTestId("register-file"),
      new File(["%PDF"], "r.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("register-upload"))
    await user.click(screen.getByTestId("register-upload-yes"))

    expect(await screen.findByTestId("register-failures")).toHaveTextContent(
      /2 checks did not add up and were NOT stored/,
    )
    expect(screen.getByTestId("register-duplicates")).toHaveTextContent(
      /3 already loaded and skipped/,
    )
    expect(screen.getByTestId("register-ambiguous")).toHaveTextContent("12004")
    expect(screen.getByTestId("register-unknown-codes")).toHaveTextContent("XTRA")
    expect(screen.getByTestId("register-anomalies")).toHaveTextContent(
      /salary and union dues/i,
    )
    // Not "nothing needs your attention" — five things do.
    expect(screen.queryByTestId("register-clean")).not.toBeInTheDocument()
  })

  // ── the rate count, which is the whole reason a re-upload is worth doing ──
  //
  // ⚠️ **#53 RETURNED `rates_written` AND NO SURFACE READ IT.** The route's own
  // comment explains that it is reported because a backfill upload inserts
  // zero checks — and then the number stopped at the API boundary, so the one
  // upload it exists for still read as "0 checks, nothing happened" on the
  // page. These tests are the surface the number was missing.

  it("⚠️ the BACKFILL upload — 0 inserted, every check duplicate, 46 rates written", async () => {
    // This is James's step: re-upload the register onto a tenant whose checks
    // are all already loaded, to write the rates that were never derived.
    // Every count on this page except the rate count is zero or a duplicate,
    // so the rate line is the ONLY thing distinguishing a successful backfill
    // from an upload that did nothing at all.
    const user = userEvent.setup()
    focusApi.uploadRegister.mockResolvedValue({
      ...IMPORT_CLEAN,
      checks_parsed: 1275,
      checks_inserted: 0,
      checks_duplicate: 1275,
      rates_written: 46,
      report: {
        employees: 30,
        rates: { written: 46, corrected: 0, unchanged: 0, no_roster_row: [] },
      },
    })
    await switchedOn()
    await user.upload(
      screen.getByTestId("register-file"),
      new File(["%PDF"], "r.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("register-upload"))
    await user.click(screen.getByTestId("register-upload-yes"))

    expect(await screen.findByTestId("register-rates")).toHaveTextContent(
      /46 rates written/,
    )
    // And the surrounding sentences that would otherwise read as a no-op.
    expect(screen.getByTestId("register-result")).toHaveTextContent("0 checks")
    expect(screen.getByTestId("register-duplicates")).toHaveTextContent(
      /1275 already loaded and skipped/,
    )
  })

  it("⚠️ the rate line is present at ZERO too, saying so rather than vanishing", async () => {
    // The second re-upload. A line rendered only when non-zero would be absent
    // here, and absence is indistinguishable from the pre-#53 page that could
    // not report rates at all. "No new rates" is the answer; silence is not.
    const user = userEvent.setup()
    focusApi.uploadRegister.mockResolvedValue({
      ...IMPORT_CLEAN,
      checks_inserted: 0,
      checks_duplicate: 1275,
      rates_written: 0,
      report: {
        employees: 30,
        rates: { written: 0, corrected: 0, unchanged: 46, no_roster_row: [] },
      },
    })
    await switchedOn()
    await user.upload(
      screen.getByTestId("register-file"),
      new File(["%PDF"], "r.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("register-upload"))
    await user.click(screen.getByTestId("register-upload-yes"))

    expect(await screen.findByTestId("register-rates")).toHaveTextContent(
      /No new rates/,
    )
  })

  it("⚠️ a CORRECTED rate is surfaced, and withdraws the all-clear", async () => {
    // A rate changed on an effective date already recorded is a repair of
    // stored payroll data. Nobody asked for it, so it is the one rate outcome
    // that must not pass silently — and "nothing needs your attention" is a
    // false sentence while one is outstanding.
    const user = userEvent.setup()
    focusApi.uploadRegister.mockResolvedValue({
      ...IMPORT_CLEAN,
      rates_written: 2,
      report: {
        employees: 30,
        rates: { written: 2, corrected: 3, unchanged: 41, no_roster_row: [] },
      },
    })
    await switchedOn()
    await user.upload(
      screen.getByTestId("register-file"),
      new File(["%PDF"], "r.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("register-upload"))
    await user.click(screen.getByTestId("register-upload-yes"))

    expect(
      await screen.findByTestId("register-rates-corrected"),
    ).toHaveTextContent(/3 stored rates disagreed with this register/)
    expect(screen.queryByTestId("register-clean")).not.toBeInTheDocument()
  })

  it("⚠️ an employee whose rate could NOT be stored is named, not dropped", async () => {
    // `payroll_rates` hangs off the employee, so a rate printed for somebody
    // with no roster row cannot be stored at all. That person's dues and gross
    // pay stay at zero, and this line is the only thing that says why.
    const user = userEvent.setup()
    focusApi.uploadRegister.mockResolvedValue({
      ...IMPORT_CLEAN,
      rates_written: 44,
      report: {
        employees: 30,
        rates: {
          written: 44,
          corrected: 0,
          unchanged: 0,
          no_roster_row: ["12077", "12081"],
        },
      },
    })
    await switchedOn()
    await user.upload(
      screen.getByTestId("register-file"),
      new File(["%PDF"], "r.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("register-upload"))
    await user.click(screen.getByTestId("register-upload-yes"))

    const line = await screen.findByTestId("register-rates-no-roster")
    expect(line).toHaveTextContent("12077")
    expect(line).toHaveTextContent("12081")
    expect(screen.queryByTestId("register-clean")).not.toBeInTheDocument()
  })

  it("⚠️ a reply with NO rate field says 'no new rates', never 'undefined'", async () => {
    // Found by break-testing the walk: deleting `rates_written` from the
    // route printed "undefined rates written" on the page. A server older
    // than #53 reaching a newer bundle produces exactly that reply.
    const user = userEvent.setup()
    const { rates_written: _dropped, ...noRateField } = IMPORT_CLEAN
    focusApi.uploadRegister.mockResolvedValue(noRateField)
    await switchedOn()
    await user.upload(
      screen.getByTestId("register-file"),
      new File(["%PDF"], "r.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("register-upload"))
    await user.click(screen.getByTestId("register-upload-yes"))

    const line = await screen.findByTestId("register-rates")
    expect(line).toHaveTextContent(/No new rates/)
    expect(line).not.toHaveTextContent(/undefined/)
  })

  it("⚠️ an import row stored BEFORE #53 claims no corrections, rather than zero", async () => {
    // `report.rates` is absent on every import that ran before the rate writer
    // existed. A missing block is not a measurement of zero — it is no record
    // either way — so the corrected and no-roster lines stay withdrawn.
    const user = userEvent.setup()
    focusApi.uploadRegister.mockResolvedValue({
      ...IMPORT_CLEAN,
      rates_written: 0,
      report: { employees: 11, inserted: 11 },
    })
    await switchedOn()
    await user.upload(
      screen.getByTestId("register-file"),
      new File(["%PDF"], "r.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("register-upload"))
    await user.click(screen.getByTestId("register-upload-yes"))

    await screen.findByTestId("register-rates")
    expect(
      screen.queryByTestId("register-rates-corrected"),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByTestId("register-rates-no-roster"),
    ).not.toBeInTheDocument()
  })

  it("a refusal from the switch is shown verbatim, not as a generic failure", async () => {
    const user = userEvent.setup()
    focusApi.uploadRegister.mockRejectedValue(
      refused(
        "payroll_data_disabled",
        "Payroll data loading is turned off for this company.",
      ),
    )
    await switchedOn()
    await user.upload(
      screen.getByTestId("register-file"),
      new File(["%PDF"], "r.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("register-upload"))
    await user.click(screen.getByTestId("register-upload-yes"))
    expect(await screen.findByTestId("register-said")).toHaveTextContent(
      /turned off for this company/i,
    )
  })
})

// ── the roster reconcile ─────────────────────────────────────────────────────

describe("creating the employee list", () => {
  async function switchedOn() {
    setupApi.getDataEnabled.mockResolvedValue({
      setting: "payroll_data_enabled",
      enabled: true,
    })
    render(<PayrollSetup />)
    await screen.findByTestId("switch-state")
  }

  it("while the switch is off, says so and offers no preview", async () => {
    render(<PayrollSetup />)
    expect(await screen.findByTestId("roster-blocked")).toBeInTheDocument()
    expect(screen.queryByTestId("roster-preview")).not.toBeInTheDocument()
  })

  it("before it is run, says nothing has been read yet", async () => {
    await switchedOn()
    expect(screen.getByTestId("roster-not-run")).toHaveTextContent(
      /Nothing has been read yet/i,
    )
  })

  it("⚠️ the preview is a DRY RUN — it writes nothing", async () => {
    const user = userEvent.setup()
    await switchedOn()
    await user.click(screen.getByTestId("roster-preview"))
    await waitFor(() =>
      expect(setupApi.reconcileRegisterPeople).toHaveBeenCalledWith(false),
    )
    expect(setupApi.reconcileRegisterPeople).toHaveBeenCalledTimes(1)
    expect(screen.queryByTestId("roster-applied")).not.toBeInTheDocument()
  })

  it("reports what it would create and what it inferred", async () => {
    const user = userEvent.setup()
    await switchedOn()
    await user.click(screen.getByTestId("roster-preview"))

    const preview = await screen.findByTestId("roster-preview-result")
    expect(preview).toHaveTextContent("11 people")
    // The inference, named as what proves it.
    expect(preview).toHaveTextContent(/9/)
    expect(preview).toHaveTextContent(/union dues deducted — which proves membership/i)
    expect(screen.getByTestId("roster-fills")).toHaveTextContent("2")
    expect(screen.getByTestId("roster-fills")).toHaveTextContent("display_name")
    expect(screen.getByTestId("roster-fills")).toHaveTextContent("is_union_member")
  })

  it("⚠️ conflicts are shown as NOT written, with both sides named", async () => {
    const user = userEvent.setup()
    await switchedOn()
    await user.click(screen.getByTestId("roster-preview"))
    const conflicts = await screen.findByTestId("roster-conflicts")
    expect(conflicts).toHaveTextContent(/not written/i)
    expect(conflicts).toHaveTextContent("12003")
    expect(conflicts).toHaveTextContent("B Jones")
    expect(conflicts).toHaveTextContent("Robert Jones")
  })

  it("confirms before applying, counting the fills and the conflicts left behind", async () => {
    const user = userEvent.setup()
    await switchedOn()
    await user.click(screen.getByTestId("roster-preview"))
    await user.click(await screen.findByTestId("roster-apply"))

    expect(setupApi.reconcileRegisterPeople).toHaveBeenCalledTimes(1)
    const panel = screen.getByTestId("roster-apply-confirm")
    expect(panel).toHaveTextContent(/writes the 2 blank fields/i)
    expect(panel).toHaveTextContent(/1 disagreement/)

    setupApi.reconcileRegisterPeople.mockResolvedValue({
      ...RECONCILE_DRY,
      applied: RECONCILE_DRY.proposals.filter((p) => p.verdict === "fill"),
      dry_run: false,
    })
    await user.click(screen.getByTestId("roster-apply-yes"))
    await waitFor(() =>
      expect(setupApi.reconcileRegisterPeople).toHaveBeenLastCalledWith(true),
    )
    const applied = await screen.findByTestId("roster-applied")
    expect(applied).toHaveTextContent("2 entries")
    expect(applied).toHaveTextContent(/1 disagreement/)
  })

  it("⚠️ 'nothing to create' distinguishes an empty register from a complete roster", async () => {
    // The shape this guards: one "No changes" line would read identically
    // whether the roster was already right or no register had been loaded —
    // and those need opposite actions.
    const user = userEvent.setup()
    setupApi.reconcileRegisterPeople.mockResolvedValue({
      ...RECONCILE_DRY,
      employees_seen: 0,
      union_members_proved: 0,
      proposals: [],
      conflicts: [],
    })
    await switchedOn()
    await user.click(screen.getByTestId("roster-preview"))
    expect(await screen.findByTestId("roster-nothing-to-fill")).toHaveTextContent(
      /Load a register in step 2 first/i,
    )

    setupApi.reconcileRegisterPeople.mockResolvedValue({
      ...RECONCILE_DRY,
      proposals: [],
      conflicts: [],
    })
    await user.click(screen.getByTestId("roster-preview"))
    await waitFor(() =>
      expect(screen.getByTestId("roster-nothing-to-fill")).toHaveTextContent(
        /roster already knows everything/i,
      ),
    )
    expect(screen.queryByTestId("roster-apply")).not.toBeInTheDocument()
  })

  it("a stated refusal (no rulebook) is shown rather than a generic failure", async () => {
    const user = userEvent.setup()
    setupApi.reconcileRegisterPeople.mockRejectedValue({
      response: { data: { detail: "no rule set effective on 2026-11-05" } },
    })
    await switchedOn()
    await user.click(screen.getByTestId("roster-preview"))
    expect(await screen.findByTestId("roster-said")).toHaveTextContent(
      /no rule set effective/i,
    )
  })
})


// ── the 2026-11-17 production failure, and the copy that lied about it ───────

describe("failureText — what the page is allowed to claim", () => {
  it("⚠️ never says 'nothing has been changed' — it cannot know that", () => {
    // THE DEFECT, exactly. On 2026-11-17 the register upload answered 422 in
    // 41 ms and the page printed "The request did not go through. Nothing has
    // been changed." The request went through, the server replied, and whether
    // anything changed is not in the error object.
    for (const err of [
      {},
      new Error("boom"),
      { response: { status: 500, data: {} } },
      { response: { status: 422, data: { detail: [{ loc: ["body", "file"], msg: "Field required" }] } } },
    ]) {
      expect(failureText(err).toLowerCase()).not.toContain("nothing has been changed")
    }
  })

  it("⚠️ surfaces FastAPI's 422 list, naming the field — the shape that was swallowed", () => {
    // `detail` is a LIST here. The old code read only a string or
    // `detail.message`, so this fell through to the generic sentence and the
    // server's own account of the refusal was discarded.
    const said = failureText({
      response: {
        status: 422,
        data: { detail: [{ loc: ["body", "file"], msg: "Field required", type: "missing" }] },
      },
    })
    expect(said).toContain("422")
    expect(said).toContain("file")
    expect(said).toContain("Field required")
  })

  it("renders a stated string refusal verbatim", () => {
    expect(
      failureText({ response: { status: 409, data: { detail: "no rule set effective on 2026-10-01" } } }),
    ).toBe("no rule set effective on 2026-10-01")
  })

  it("renders a structured refusal's message verbatim", () => {
    expect(
      failureText({
        response: {
          status: 403,
          data: { detail: { code: "payroll_data_disabled", message: "Payroll data loading is turned off." } },
        },
      }),
    ).toBe("Payroll data loading is turned off.")
  })

  it("⚠️ with NO response, says unknown and does NOT promise a check", () => {
    // THE 2026-11-17 ROSTER DEFECT, pinned. This sentence used to end
    // "…this page will check what was saved" — a promise made by a SHARED
    // helper and kept by only one of its callers. The roster card printed it
    // and then went silent.
    const said = failureText(new Error("Network Error"))
    expect(said).toContain("No reply from the server")
    expect(said).toContain("unknown")
    // The promise is no longer expressible from here.
    expect(said).not.toContain("will check")
    expect(said).not.toContain("may still be working")
    expect(gotNoReply(new Error("Network Error"))).toBe(true)
    expect(gotNoReply({ response: { status: 500, data: {} } })).toBe(false)
  })

  it("the promise is a SEPARATE suffix, appended only by a caller that checks", () => {
    expect(CHECKING_SUFFIX).toContain("Checking what was saved")
    // And it is not baked into the shared sentence.
    expect(failureText(new Error("x"))).not.toContain(CHECKING_SUFFIX.trim())
  })
})

describe("after a no-reply, the page CHECKS the server instead of guessing", () => {
  async function switchedOn() {
    setupApi.getDataEnabled.mockResolvedValue({
      setting: "payroll_data_enabled",
      enabled: true,
    })
    render(<PayrollSetup />)
    await screen.findByTestId("switch-state")
  }

  async function attempt(user: ReturnType<typeof userEvent.setup>) {
    await user.upload(
      screen.getByTestId("register-file"),
      new File(["%PDF"], "register.pdf", { type: "application/pdf" }),
    )
    await user.click(screen.getByTestId("register-upload"))
    await user.click(screen.getByTestId("register-upload-yes"))
  }

  it("⚠️ a no-reply whose work DID land is reported as landed, not as a failure", async () => {
    // CLAUDE.md §11: a client-side error can be evidence the server already
    // did the thing. Telling James "nothing has been changed" here would send
    // him to re-upload a register that is already in.
    const user = userEvent.setup()
    focusApi.uploadRegister.mockRejectedValue(new Error("Network Error"))
    setupApi.listRegisterImports.mockResolvedValue({
      count: 1,
      imports: [{
        import_id: "imp-9", filename: "register.pdf", pages: 262,
        checks_parsed: 1275, checks_inserted: 1275, checks_duplicate: 0,
        checks_failed: 0, created_at: "2026-11-17T15:14:25Z", report: {},
      }],
    })
    await switchedOn()
    await attempt(user)

    const said = await screen.findByTestId("register-said")
    expect(said).toHaveTextContent(/server DID save the import/i)
    expect(said).toHaveTextContent("1275")
    expect(said).toHaveTextContent(/Nothing needs re-uploading/i)
  })

  it("⚠️ a landed BACKFILL says the rate count, not just '0 checks'", async () => {
    // The same return-leg loss on the upload that matters most: 0 checks
    // saved, 46 rates written. Without the rate count this sentence reads
    // "the server DID save the import: 0 checks" — which describes a
    // successful backfill as having done nothing.
    const user = userEvent.setup()
    focusApi.uploadRegister.mockRejectedValue(new Error("Network Error"))
    setupApi.listRegisterImports.mockResolvedValue({
      count: 1,
      imports: [{
        import_id: "imp-10", filename: "register.pdf", pages: 262,
        checks_parsed: 1275, checks_inserted: 0, checks_duplicate: 1275,
        checks_failed: 0, created_at: "2026-11-23T15:14:25Z",
        report: {
          rates: { written: 46, corrected: 0, unchanged: 0, no_roster_row: [] },
        },
      }],
    })
    await switchedOn()
    await attempt(user)

    const said = await screen.findByTestId("register-said")
    expect(said).toHaveTextContent(/server DID save the import/i)
    expect(said).toHaveTextContent(/46 rates written/)
  })

  it("a no-reply whose work did NOT land says so, and that a retry is safe", async () => {
    const user = userEvent.setup()
    focusApi.uploadRegister.mockRejectedValue(new Error("Network Error"))
    setupApi.listRegisterImports.mockResolvedValue({ imports: [], count: 0 })
    await switchedOn()
    await attempt(user)

    const said = await screen.findByTestId("register-said")
    expect(said).toHaveTextContent(/is NOT there, so nothing was saved/i)
    expect(said).toHaveTextContent(/safe\s+to try again/i)
  })

  it("⚠️ when the CHECK ITSELF fails, it says the state is still unknown", async () => {
    // The honest third branch. Falling back to "nothing has been changed"
    // here would be the original defect returning by a side door.
    const user = userEvent.setup()
    focusApi.uploadRegister.mockRejectedValue(new Error("Network Error"))
    setupApi.listRegisterImports.mockRejectedValue(new Error("Network Error"))
    await switchedOn()
    await attempt(user)

    const said = await screen.findByTestId("register-said")
    expect(said).toHaveTextContent(/still unknown/i)
    expect(said).toHaveTextContent(/Do not re-upload/i)
    expect(said.textContent?.toLowerCase()).not.toContain("nothing has been changed")
  })

  it("a server REFUSAL is not followed by a check — the server already answered", async () => {
    const user = userEvent.setup()
    focusApi.uploadRegister.mockRejectedValue({
      response: { status: 422, data: { detail: [{ loc: ["body", "file"], msg: "Field required" }] } },
    })
    await switchedOn()
    await attempt(user)

    expect(await screen.findByTestId("register-said")).toHaveTextContent("Field required")
    expect(setupApi.listRegisterImports).not.toHaveBeenCalled()
  })
})


// ── card 3's lost reply — the 2026-11-17 production failure ─────────────────

describe("the roster apply, when no reply arrives", () => {
  const NO_REPLY = new Error("Network Error")

  async function previewThenApply(user: ReturnType<typeof userEvent.setup>) {
    setupApi.getDataEnabled.mockResolvedValue({
      setting: "payroll_data_enabled", enabled: true,
    })
    render(<PayrollSetup />)
    await screen.findByTestId("switch-state")
    await user.click(screen.getByTestId("roster-preview"))
    await user.click(await screen.findByTestId("roster-apply"))
    await user.click(screen.getByTestId("roster-apply-yes"))
  }

  it("⚠️ an apply that DID land is reported as landed, with the counts", async () => {
    // Production, 16:22:25Z: 499 after 125 s, and the server committed 19 s
    // later. The page said it would check and then showed nothing.
    const user = userEvent.setup()
    setupApi.getRosterStatus
      .mockResolvedValueOnce({ employees: 0, with_display_name: 0, union_members: 0, last_reconciled_at: null })
      .mockResolvedValue({ employees: 30, with_display_name: 30, union_members: 18, last_reconciled_at: "2026-11-17T16:24:49Z" })
    setupApi.reconcileRegisterPeople
      .mockResolvedValueOnce(RECONCILE_DRY)   // the preview
      .mockRejectedValue(NO_REPLY)            // the apply
    await previewThenApply(user)

    const said = await screen.findByTestId("roster-said")
    expect(said).toHaveTextContent(/server DID create the list/i)
    expect(said).toHaveTextContent("30")
    expect(said).toHaveTextContent("18")
    expect(said).toHaveTextContent(/Nothing to redo/i)
  })

  it("an apply that did NOT land says pressing again is safe", async () => {
    const user = userEvent.setup()
    setupApi.reconcileRegisterPeople
      .mockResolvedValueOnce(RECONCILE_DRY)
      .mockRejectedValue(NO_REPLY)
    // Timestamp unchanged and no new people: nothing committed.
    setupApi.getRosterStatus.mockResolvedValue({
      employees: 0, with_display_name: 0, union_members: 0, last_reconciled_at: null,
    })
    await previewThenApply(user)
    const said = await screen.findByTestId("roster-said")
    expect(said).toHaveTextContent(/no new reconcile/i)
    expect(said).toHaveTextContent(/safe to press it again/i)
    expect(said).toHaveTextContent(/only ever\s+fills blanks/i)
  })

  it("⚠️ the CHECK failing says unknown, and do not press again", async () => {
    const user = userEvent.setup()
    setupApi.reconcileRegisterPeople
      .mockResolvedValueOnce(RECONCILE_DRY)
      .mockRejectedValue(NO_REPLY)
    setupApi.getRosterStatus
      .mockResolvedValueOnce({ employees: 0, with_display_name: 0, union_members: 0, last_reconciled_at: null })
      .mockRejectedValue(NO_REPLY)
    await previewThenApply(user)
    const said = await screen.findByTestId("roster-said")
    expect(said).toHaveTextContent(/unknown/i)
    expect(said).toHaveTextContent(/Do not press it again/i)
  })

  it("⚠️ a failed PREVIEW does not claim to check — it writes nothing", async () => {
    // The unkept promise in the other direction: a dry run has no side effect,
    // so offering to go and look at what it saved would be theatre.
    const user = userEvent.setup()
    setupApi.getDataEnabled.mockResolvedValue({
      setting: "payroll_data_enabled", enabled: true,
    })
    setupApi.reconcileRegisterPeople.mockRejectedValue(NO_REPLY)
    render(<PayrollSetup />)
    await screen.findByTestId("switch-state")
    await user.click(screen.getByTestId("roster-preview"))
    const said = await screen.findByTestId("roster-said")
    expect(said).toHaveTextContent(/unknown/i)
    expect(said.textContent).not.toContain("Checking what was saved")
    expect(setupApi.getRosterStatus).not.toHaveBeenCalled()
  })

  it("a REFUSED apply shows the server's words and checks nothing", async () => {
    const user = userEvent.setup()
    setupApi.reconcileRegisterPeople
      .mockResolvedValueOnce(RECONCILE_DRY)
      .mockRejectedValue({ response: { status: 409, data: { detail: "no rule set effective on 2026-10-01" } } })
    await previewThenApply(user)
    expect(await screen.findByTestId("roster-said")).toHaveTextContent(
      "no rule set effective on 2026-10-01",
    )
  })
})

// ─── (4) the union form's header ─────────────────────────────────────────────

describe("the union form's own settings", () => {
  it("⚠️ shows NOT SET rather than inventing a local or a deadline", async () => {
    /* A defaulted union local would print one licensee's local on another
       licensee's filed form; a defaulted deadline is a date nobody agreed to.
       Blank is the honest state and is what gets somebody to set it. */
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: true })
    render(<PayrollSetup />)
    const card = await screen.findByTestId("setup-union-form")
    for (const label of ["Local", "Plant", "Completed by", "Due day"]) {
      const input = within(card).getByLabelText(label) as HTMLInputElement
      expect(input.value).toBe("")
      expect(input.placeholder).toBe("Not set")
    }
  })

  it("renders what is already set", async () => {
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: true })
    setupApi.getUnionFormSettings.mockResolvedValue({
      payroll_union_form_due_day: 15,
      payroll_union_local: "14532-17",
      payroll_union_plant: "58 Prospect St., Auburn, NY 13021",
      payroll_form_completed_by: "Susan",
    })
    render(<PayrollSetup />)
    const card = await screen.findByTestId("setup-union-form")
    expect((within(card).getByLabelText("Local") as HTMLInputElement).value)
      .toBe("14532-17")
    expect((within(card).getByLabelText("Due day") as HTMLInputElement).value)
      .toBe("15")
  })

  it("⚠️ sends ONLY the fields that were edited", async () => {
    /* The endpoint treats an omitted field as unchanged and an empty one as a
       clear, so saving the due date alone must not carry three empty strings
       with it — that would wipe the local. */
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: true })
    setupApi.getUnionFormSettings.mockResolvedValue({
      payroll_union_form_due_day: null,
      payroll_union_local: "14532-17",
      payroll_union_plant: null,
      payroll_form_completed_by: null,
    })
    setupApi.setUnionFormSettings.mockResolvedValue({
      payroll_union_form_due_day: 15,
      payroll_union_local: "14532-17",
      payroll_union_plant: null,
      payroll_form_completed_by: null,
      changed: true,
    })
    render(<PayrollSetup />)
    const card = await screen.findByTestId("setup-union-form")
    fireEvent.change(within(card).getByLabelText("Due day"), {
      target: { value: "15" },
    })
    fireEvent.click(within(card).getByTestId("union-form-save"))
    await waitFor(() => expect(setupApi.setUnionFormSettings).toHaveBeenCalled())
    expect(setupApi.setUnionFormSettings).toHaveBeenCalledWith({
      payroll_union_form_due_day: "15",
    })
  })

  it("will not save when nothing was edited", async () => {
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: true })
    render(<PayrollSetup />)
    const card = await screen.findByTestId("setup-union-form")
    expect(within(card).getByTestId("union-form-save")).toBeDisabled()
  })

  it("says there is no form to head while payroll data is off", async () => {
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: false })
    render(<PayrollSetup />)
    expect(await screen.findByTestId("union-form-blocked")).toBeTruthy()
  })

  it("does NOT claim payroll data is off when the switch could not be read", async () => {
    // ⚠️ **THIS WAS WRONG UNTIL 2026-12-07 AND NOTHING CAUGHT IT.** The card
    // used `!enabled`, and `enabled` is `null` both while loading and when
    // unreadable — so a failed switch read produced "Payroll data is off for
    // this company", a guess stated as a fact. The existing test above passes
    // `enabled: false` explicitly, so it never exercised the null case.
    setupApi.getDataEnabled.mockRejectedValue(new Error("nope"))
    render(<PayrollSetup />)
    await screen.findByTestId("setup-union-form")
    expect(screen.queryByTestId("union-form-blocked")).not.toBeInTheDocument()
  })
})

// ── card 5 · let Payentry email the reports (Payroll 6) ──────────────────────
//
// ⚠️ **WHAT IS ONLY TESTABLE HERE.** Who may call the three endpoints is
// asserted on the server (`test_payroll_inbound_setup_card.py` — a payroll
// user and an unauthenticated caller get 403 on all three). None of that is
// re-asserted here: a vitest mock cannot enforce a permission, and a test that
// appeared to would be worse than its absence.
//
// What this file can check is the card's HONESTY: that it never shows an
// address it was not given, that replacing one is confirmed first because it
// breaks the Payentry setting, that an empty allow-list says so rather than
// looking merely unconfigured, and that refusals are at the top in words.

describe("card 5 · inbound email", () => {
  it("shows no address until one is asked for", async () => {
    render(<PayrollSetup />)
    expect(await screen.findByTestId("inbound-no-address")).toBeInTheDocument()
    expect(screen.queryByTestId("inbound-address")).not.toBeInTheDocument()
  })

  it("creating the address shows it and does not replace anything", async () => {
    render(<PayrollSetup />)
    await userEvent.click(await screen.findByTestId("inbound-create"))

    expect(setupApi.issueInboundAddress).toHaveBeenCalledWith(false)
    expect(await screen.findByTestId("inbound-address")).toHaveTextContent(
      INBOUND_ADDRESS,
    )
    expect(screen.getByTestId("inbound-said")).toHaveTextContent(/Copy it into Payentry/)
  })

  it("replacing the address is confirmed first, and the warning says the old one stops working", async () => {
    setupApi.getInboundSettings.mockResolvedValue(INBOUND_WITH_ADDRESS)
    render(<PayrollSetup />)

    await userEvent.click(await screen.findByText("Make a new address"))
    // ⚠️ The consequence is named BEFORE the write. This is the one control on
    // the page that breaks a setting living in another system.
    expect(screen.getByText(/stops working the moment this is done/)).toBeInTheDocument()
    expect(setupApi.issueInboundAddress).not.toHaveBeenCalled()

    await userEvent.click(screen.getByText("Replace the address"))
    expect(setupApi.issueInboundAddress).toHaveBeenCalledWith(true)
  })

  it("an empty allow-list says nothing is accepted, not that it is merely unset", async () => {
    render(<PayrollSetup />)
    await screen.findByTestId("setup-inbound")
    expect(
      screen.getByText(/Empty, so nothing is accepted/),
    ).toBeInTheDocument()
  })

  it("a populated allow-list says only those senders are accepted", async () => {
    setupApi.getInboundSettings.mockResolvedValue(INBOUND_WITH_ADDRESS)
    render(<PayrollSetup />)
    await screen.findByTestId("inbound-address")
    expect(screen.getByText(/Only these senders are accepted/)).toBeInTheDocument()
    expect(screen.getByTestId("inbound-senders")).toHaveValue("reports@payentry.com")
  })

  it("saving the senders sends one trimmed entry per line", async () => {
    render(<PayrollSetup />)
    const box = await screen.findByTestId("inbound-senders")
    fireEvent.change(box, {
      target: { value: " reports@payentry.com \n\n @payentry.com \n" },
    })
    await userEvent.click(screen.getByTestId("inbound-save-senders"))
    expect(setupApi.setInboundAllowedSenders).toHaveBeenCalledWith([
      "reports@payentry.com",
      "@payentry.com",
    ])
  })

  it("says the size limit is declared rather than measured", async () => {
    render(<PayrollSetup />)
    const limits = await screen.findByTestId("inbound-limits")
    expect(limits).toHaveTextContent(/25 MB/)
    // ⚠️ The number and how much it is worth travel together — ruling 3.
    expect(limits).toHaveTextContent(/declared setting, not a measured one/)
  })

  it("an empty log says so rather than rendering nothing", async () => {
    render(<PayrollSetup />)
    expect(await screen.findByTestId("inbound-log-empty")).toHaveTextContent(
      /Nothing has arrived yet/,
    )
  })

  it("puts refusals at the top, in words, with the server's reason", async () => {
    setupApi.getInboundSettings.mockResolvedValue({
      ...INBOUND_WITH_ADDRESS,
      messages: [
        {
          id: "m1",
          received_at: "2026-12-07T11:02:00+00:00",
          source: "email",
          from: "someone@elsewhere.test",
          subject: "Hours",
          outcome: "refused_sender_not_allowed",
          reason: "someone@elsewhere.test is not an allowed sender for this company.",
          verdicts: { spf: "pass", dkim: "pass", dmarc: "pass" },
          attachments: [],
          findings: [],
        },
      ],
    })
    render(<PayrollSetup />)

    const attention = await screen.findByTestId("inbound-attention")
    expect(attention).toHaveTextContent("1 message did not get in.")
    expect(attention).toHaveTextContent("Sender not allowed")
    // ⚠️ The server's own sentence is shown, not a client-side paraphrase of
    // the code. The specifics live in `reason` and only the server has them.
    expect(attention).toHaveTextContent(/not an allowed sender/)
  })

  it("surfaces a link-not-file finding even when the message is listed", async () => {
    setupApi.getInboundSettings.mockResolvedValue({
      ...INBOUND_WITH_ADDRESS,
      messages: [
        {
          id: "m2",
          received_at: "2026-12-07T11:02:00+00:00",
          source: "email",
          from: "reports@payentry.com",
          subject: "Your report is available to download",
          outcome: "refused_no_attachment",
          reason: "The message carried no attachment.",
          verdicts: { spf: "pass", dkim: "pass", dmarc: "pass" },
          attachments: [],
          findings: [
            {
              kind: "link_not_file",
              detail: "Payentry sent a link, not a file. The link was recorded and not followed.",
            },
          ],
        },
      ],
    })
    render(<PayrollSetup />)
    const attention = await screen.findByTestId("inbound-attention")
    expect(attention).toHaveTextContent(/sent a link, not a file/)
    expect(attention).toHaveTextContent(/not followed/)
  })

  it("an accepted message raises no attention banner", async () => {
    setupApi.getInboundSettings.mockResolvedValue({
      ...INBOUND_WITH_ADDRESS,
      messages: [
        {
          id: "m3",
          received_at: "2026-12-07T11:02:00+00:00",
          source: "email",
          from: "reports@payentry.com",
          subject: "Employee Hours",
          outcome: "accepted",
          reason: "Accepted and stored: employee_hours_pdf.",
          verdicts: { spf: "pass", dkim: "pass", dmarc: "pass" },
          attachments: [
            {
              name: "hours.pdf",
              content_type: "application/pdf",
              size: 12345,
              sha256: "a".repeat(64),
              recognised_as: "employee_hours_pdf",
              storage_key: "payroll-inbound/t/m/x.pdf",
            },
          ],
          findings: [],
        },
      ],
    })
    render(<PayrollSetup />)
    await screen.findByTestId("inbound-log")
    // ⚠️ THE CONTROL. A banner that appeared for every message would satisfy
    // both refusal tests above and be wrong.
    expect(screen.queryByTestId("inbound-attention")).not.toBeInTheDocument()
    expect(screen.getByTestId("inbound-row-m3")).toHaveTextContent(
      /employee hours pdf/,
    )
  })

  it("says what the import did, and that the file was deleted after reading", async () => {
    // ⚠️ Phase 2. "Accepted" alone does not tell Susan whether Monday's email
    // became a week, and an empty storage field reads as "we lost it" unless
    // the card says the deletion was the rule working.
    setupApi.getInboundSettings.mockResolvedValue({
      ...INBOUND_WITH_ADDRESS,
      messages: [
        {
          id: "m5",
          received_at: "2026-12-07T11:02:00+00:00",
          source: "email",
          from: "reports@payentry.com",
          subject: "Employee Hours",
          outcome: "accepted",
          reason: "EmployeeHours.pdf: Week ending Oct 31: 168 lines for 25 people.",
          verdicts: { spf: "pass", dkim: "pass", dmarc: "pass" },
          attachments: [
            {
              name: "EmployeeHours.pdf",
              content_type: "application/pdf",
              size: 12345,
              sha256: "a".repeat(64),
              recognised_as: "employee_hours_pdf",
              storage_key: null,
              import: {
                imported: true,
                duplicate: false,
                detail: "Week ending Oct 31: 168 lines for 25 people.",
                import_id: "imp-1",
                week_end_date: "2026-10-31",
              },
            },
          ],
          findings: [],
        },
      ],
    })
    render(<PayrollSetup />)
    const row = await screen.findByTestId("inbound-row-m5")
    expect(row).toHaveTextContent(/168 lines for 25 people/)
    expect(row).toHaveTextContent(/file deleted after reading/)
    expect(row).toHaveTextContent(/fingerprint is kept/)
  })

  it("a file still waiting to be read does not claim to have been deleted", async () => {
    setupApi.getInboundSettings.mockResolvedValue({
      ...INBOUND_WITH_ADDRESS,
      messages: [
        {
          id: "m6",
          received_at: "2026-12-07T11:02:00+00:00",
          source: "email",
          from: "reports@payentry.com",
          subject: "Punch Location",
          outcome: "accepted",
          reason: "Punch.xls: held; the week's hours have not arrived yet.",
          verdicts: { spf: "pass", dkim: "pass", dmarc: "pass" },
          attachments: [
            {
              name: "Punch.xls",
              content_type: "application/vnd.ms-excel",
              size: 999,
              sha256: "b".repeat(64),
              recognised_as: "punch_location_workbook",
              storage_key: "payroll-inbound/t/m/x.xls",
              import: {
                imported: false,
                duplicate: false,
                detail: "held; the week's hours have not arrived yet.",
                import_id: null,
                week_end_date: null,
              },
            },
          ],
          findings: [],
        },
      ],
    })
    render(<PayrollSetup />)
    const row = await screen.findByTestId("inbound-row-m6")
    expect(row).toHaveTextContent(/hours have not arrived yet/)
    // ⚠️ THE CONTROL. A card that said "deleted" on every row would satisfy
    // the test above and be wrong here.
    expect(row).not.toHaveTextContent(/file deleted after reading/)
  })

  it("marks an upload refusal as an upload, not as email", async () => {
    setupApi.getInboundSettings.mockResolvedValue({
      ...INBOUND_WITH_ADDRESS,
      messages: [
        {
          id: "m4",
          received_at: "2026-12-07T11:02:00+00:00",
          source: "upload",
          from: "",
          subject: "mystery.pdf",
          outcome: "refused_upload",
          reason: "HTTP 422 — hours_file_not_recognised: mystery.pdf is not a file this can read.",
          verdicts: { spf: null, dkim: null, dmarc: null },
          attachments: [],
          findings: [],
        },
      ],
    })
    render(<PayrollSetup />)
    expect(await screen.findByTestId("inbound-row-m4")).toHaveTextContent(
      /an upload, not email/,
    )
  })

  it("says it could not read the settings rather than showing an empty card", async () => {
    // ⚠️ THREE STATES, NEVER TWO. A failure rendered as "no address" would
    // read as "this tenant has not set it up", which is the one thing this
    // card must not guess.
    setupApi.getInboundSettings.mockRejectedValue(new Error("boom"))
    render(<PayrollSetup />)
    expect(await screen.findByTestId("inbound-unreadable")).toHaveTextContent(
      /could not be read/,
    )
    expect(screen.queryByTestId("inbound-no-address")).not.toBeInTheDocument()
  })

  it("says the switch is off blocks it, without claiming so while unknown", async () => {
    setupApi.getDataEnabled.mockRejectedValue(new Error("nope"))
    render(<PayrollSetup />)
    await screen.findByTestId("setup-inbound")
    expect(screen.queryByTestId("inbound-blocked")).not.toBeInTheDocument()
  })
})

// ── (6) where hours questions go ─────────────────────────────────────────────

describe("where hours questions go", () => {
  it("⚠️ NOBODY set is shown as a real choice with its consequence", async () => {
    /* Empty is a configuration here, not a gap — James, 2026-12-08: "Empty
       means Susan has to pick each time." A placeholder like "Select…" would
       read as unfinished setup and invite somebody to pick arbitrarily. */
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: true })
    render(<PayrollSetup />)

    const nobody = await screen.findByTestId("hq-nobody")
    // ⚠️ The line must say empty is FINISHED, not merely restate the option
    // above it. "Susan picks each time" appears in the option already.
    expect(nobody).toHaveTextContent(/complete setting rather than a step left undone/i)
    const select = screen.getByTestId("hq-select") as HTMLSelectElement
    expect(select.value).toBe("")
    expect(screen.getByRole("option", { name: /Nobody — Susan picks each time/ }))
      .toBeInTheDocument()
  })

  it("lists every active person, and marks who cannot answer yet", async () => {
    /* ⚠️ The list is NOT filtered to permission-holders. Any active user may be
       asked one time, so filtering would hide the person Susan wants; the gap
       is labelled instead. */
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: true })
    render(<PayrollSetup />)
    await screen.findByTestId("hq-select")

    expect(screen.getByRole("option", { name: "Tom Dalton" })).toBeInTheDocument()
    expect(
      screen.getByRole("option", { name: /Pat Reilly — cannot answer yet/ }),
    ).toBeInTheDocument()
  })

  it("saves the person picked and says where questions now go", async () => {
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: true })
    render(<PayrollSetup />)
    const select = await screen.findByTestId("hq-select")

    fireEvent.change(select, { target: { value: "u-tom" } })
    fireEvent.click(screen.getByTestId("hq-save"))

    const said = await screen.findByTestId("hq-outcome")
    expect(said).toHaveTextContent("Hours questions go to Tom Dalton.")
    expect(setupApi.setHoursQuestionsTo).toHaveBeenCalledWith("u-tom")
  })

  it("⚠️ clearing sends null, and says Susan picks each time", async () => {
    /* The one write that must not be mistaken for "no change": clearing is a
       decision with a consequence, and `""` must reach the server as a clear
       rather than as an unset field. */
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: true })
    setupApi.getHoursQuestions.mockResolvedValue(HOURS_QUESTIONS_TOM)
    setupApi.setHoursQuestionsTo.mockResolvedValue(HOURS_QUESTIONS_NOBODY)
    render(<PayrollSetup />)
    const select = await screen.findByTestId("hq-select")
    expect((select as HTMLSelectElement).value).toBe("u-tom")

    fireEvent.change(select, { target: { value: "" } })
    fireEvent.click(screen.getByTestId("hq-save"))

    const said = await screen.findByTestId("hq-outcome")
    expect(said).toHaveTextContent("Nobody is set. Susan picks someone each time.")
    expect(setupApi.setHoursQuestionsTo).toHaveBeenCalledWith(null)
  })

  it("Save is inert until something is actually changed", async () => {
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: true })
    setupApi.getHoursQuestions.mockResolvedValue(HOURS_QUESTIONS_TOM)
    render(<PayrollSetup />)
    await screen.findByTestId("hq-select")
    expect(screen.getByTestId("hq-save")).toBeDisabled()
  })

  it("⚠️ a person who is SET but cannot answer is named, with the remedy", async () => {
    /* The state an admin lands in by doing this card before the roles screen.
       Silence here would route every question into a hole. */
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: true })
    setupApi.getHoursQuestions.mockResolvedValue({
      ...HOURS_QUESTIONS_TOM,
      default_user_can_answer: false,
    })
    render(<PayrollSetup />)

    const warn = await screen.findByTestId("hq-cannot-answer")
    expect(warn).toHaveTextContent("Tom Dalton cannot answer yet")
    expect(warn).toHaveTextContent("payroll.hours_answer")
    expect(warn).toHaveTextContent(/hours and punches only, never pay/i)
    expect(screen.queryByTestId("hq-gone")).toBeNull()
  })

  it("⚠️ a person who has LEFT is a different sentence from one who cannot answer", async () => {
    /* Two facts with two remedies: pick somebody else, versus grant the
       permission. One "something is wrong" line would leave the admin with no
       next step — and a blank name would be the only other sign of either.

       ⚠️ AND THEY ARE MUTUALLY EXCLUSIVE, which is what this pins. A departed
       person also has `can_answer: false`, so a card that rendered both would
       tell an admin to grant a permission to somebody who has left. My first
       version of this test asserted both lines were present and was wrong
       about the product rather than finding a bug in it. */
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: true })
    setupApi.getHoursQuestions.mockResolvedValue({
      ...HOURS_QUESTIONS_TOM,
      default_user_active: false,
      default_user_can_answer: false,
    })
    render(<PayrollSetup />)

    const gone = await screen.findByTestId("hq-gone")
    expect(gone).toHaveTextContent(/no longer an active user/i)
    expect(gone).toHaveTextContent(/Pick somebody else/i)
    expect(screen.queryByTestId("hq-cannot-answer")).toBeNull()
  })

  it("⚠️ an UNREADABLE setting is not rendered as empty", async () => {
    /* Empty is a real answer on this card, which is exactly why a failed read
       must not look like one. Same rule as the data switch above. */
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: true })
    setupApi.getHoursQuestions.mockRejectedValue(new Error("nope"))
    render(<PayrollSetup />)

    const bad = await screen.findByTestId("hq-unreadable")
    expect(bad).toHaveTextContent(/could not be read/i)
    expect(screen.queryByTestId("hq-select")).toBeNull()
    expect(screen.queryByTestId("hq-nobody")).toBeNull()
  })

  it("⚠️ the switch being OFF does not block this setting", async () => {
    /* Routing is independent of whether hours have been loaded. The card says
       there is nothing to ask about yet AND still lets the admin set it, so
       the two steps can be done in either order. */
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: false })
    render(<PayrollSetup />)

    const blocked = await screen.findByTestId("hq-blocked")
    expect(blocked).toHaveTextContent(/still safe to set/i)
    expect(screen.getByTestId("hq-select")).toBeEnabled()
  })

  it("a refused save is reported in the server's own words", async () => {
    setupApi.getDataEnabled.mockResolvedValue({ setting: "x", enabled: true })
    setupApi.setHoursQuestionsTo.mockRejectedValue({
      response: { status: 422, data: { detail: "That is not an active user of this company." } },
    })
    render(<PayrollSetup />)
    const select = await screen.findByTestId("hq-select")

    fireEvent.change(select, { target: { value: "u-tom" } })
    fireEvent.click(screen.getByTestId("hq-save"))

    const said = await screen.findByTestId("hq-outcome")
    expect(said).toHaveTextContent("That is not an active user of this company.")
  })
})
