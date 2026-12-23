/**
 * Typed access to the Payroll 5a Focus endpoints (backend PR #27).
 *
 * ⚠️ ONE MODULE, SO THE SHAPES ARE DECLARED ONCE. Four reads on
 * `payroll.view`, two writes on `payroll.approve`, all six behind the tenant
 * payroll data switch. A component that built its own URL would be a second
 * place for a route to be renamed.
 *
 * ⚠️ MONEY AND HOURS ARE STRINGS, END TO END. The server sends decimals as
 * strings deliberately — `Number("193.93")` is fine to display and lethal to
 * add up, and the one number Susan reads off this screen is a total. Nothing
 * here converts them; the server's own totals are rendered as given.
 */

import apiClient from "@/lib/api-client"

const BASE = "/payroll-reports"

/** A decimal the server formatted. Kept as a string on purpose — see above. */
export type Money = string
export type Hours = string

export interface DuesBasis {
  percent: string
  cap_multiplier: string
  per_hour: string
  rule_set_effective: string
  sentence: string
}

export interface DuesMemberRow {
  employee_id: string
  file_number: string | null
  display_name: string | null
  dept: string | null
  dues_wage: Money | null
  dues_hours: Hours | null
  component_a: Money | null
  component_b: Money | null
  component_c: Money | null
  binds: string | null
  initiation_fee: Money | null
  dues: Money | null
  ot_rate_used: string | null
  ot_rate_derived: boolean | null
}

export interface UnionDuesPane {
  week_number: number
  week_end_date: string
  check_date: string
  status: string
  members: DuesMemberRow[]
  members_total: number
  members_paying: number
  total_dues: Money | null
  total_dues_hours: Hours | null
  basis: DuesBasis
}

export interface MemberPane {
  employee_id: string
  display_name: string | null
  file_number: string | null
  dept: string | null
  week_number: number
  hours: {
    reg: Hours | null
    ot: Hours | null
    personal: Hours | null
    sick: Hours | null
    vacation: Hours | null
    dues_hours: Hours | null
  }
  dues_wage: Money | null
  ot_rate_used: string | null
  ot_rate_derived: boolean | null
  working: {
    component_a: Money | null
    component_b: Money | null
    component_c: Money | null
    binds: string | null
    initiation_fee: Money | null
  }
  dues: Money | null
  union_member: boolean | null
}

export interface TimecardDay {
  work_date: string
  pay_type: string
  parsed_hours: Hours
  corrected_hours: Hours
  total_hours: Hours
  punch_count: number
  any_punch_has_location: boolean
}

export interface TimecardPane {
  employee_id: string
  week_number: number
  week_end_date: string
  days: TimecardDay[]
  total_parsed: Hours
  total_corrected: Hours
  punch_data_present: boolean
  source: string
}

export interface WeekFocus {
  /**
   * When the week's figures were last worked out, or null if never.
   *
   * ⚠️ **THE FACT, NOT A CONSEQUENCE OF IT.** The header chip used to infer
   * "calculated" from the presence of dues ROWS, so a calculated week where
   * nobody owed anything read "not calculated". A week with no union members
   * on it is a real week.
   */
  calculated_at?: string | null
  /** Every question about this week, in any state. ⚠️ Carried ALONGSIDE
   *  `findings`, not merged into them: findings recompute on every open and a
   *  question outlives them, so a question keyed into the live list would
   *  vanish the moment its finding stopped firing — taking the answer with it. */
  questions: HoursQuestion[]
  findings: WeekFinding[]
  /** The week's own Payentry files — §2 of the Focus. */
  week_files?: {
    files: {
      employee_hours: ArrivedFile | null
      punch_location: ArrivedFile | null
    }
    /** False once approved. The server refuses a replacement at the same point. */
    can_replace: boolean
    /** Kinds the week needs and does not have. Only the hours file is required. */
    missing: string[]
  }
  /**
   * Missing-member questions held back because the person has not been paid
   * for `weeks` as of the WEEK'S END. `null` when nobody was held back, so
   * the screen renders no line rather than "0 people not asked about".
   */
  long_unpaid?: {
    held_back: number
    weeks: number
    cutoff: string
    newest_last_paid: string
    file_numbers: string[]
  } | null
  week_id: string
  week_number: number
  week_end_date: string
  check_date: string
  status: string
  approved_at: string | null
  dues: {
    total: Money | null
    members_paying: number
    /** Rows that EXIST — people the week calculated dues for. */
    members_total: number
    /** ⚠️ **THE DENOMINATOR, AND ITS ABSENCE IS WHAT LET THE OVERCHARGE
     *  LIVE.** `members_total` counts rows; this counts everybody the week
     *  has. A dues total that silently covered six non-members and one that
     *  silently covers six fewer are the same failure — a population nobody
     *  can see. Week 44, measured: 17 rows, $264.13, of which $85.70 was six
     *  people who owe nothing. */
    on_the_week: number
    /** People on the week who owe no dues, with the reason for each. NOT
     *  findings: being outside the union is normal, and asking about it every
     *  week would be noise. */
    no_dues: {
      emp_id: string
      /** ⚠️ The UUID, because the name is an ENTRANCE. These people have no
       *  dues row, so they are absent from the week table — this is the only
       *  place their union member pane can be opened from. */
      employee_id: string
      person: string
      reason: string
      why: string
    }[]
  }
  decisions: {
    finding_key: string
    outcome: string
    note: string
    decided_at: string | null
  }[]
  corrections: {
    emp_id: string
    work_date: string
    pay_type: string
    hours: Hours
    reason: string
    entered_at: string | null
  }[]
  /** Susan's Payentry list: the clock-outs she changes by hand, and how each
   *  came out once Payentry printed the week again. ⚠️ Served OUTSIDE the
   *  findings recompute — these are stored instructions and must still render
   *  on a week whose findings could not be re-run, which is exactly the week
   *  somebody needs to know what they were told to do. */
  payentry_checklist: PayentryChecklistItem[]
  /** The declared outcome set, served so the client renders the same words the
   *  server validates against rather than a list of its own that drifts. */
  decision_outcomes: Record<string, string>
}

/** One person's change behind a line on the Payentry list.
 *
 * ⚠️ `state` is the server's, not re-derived here. `outstanding` means no
 * Employee Hours import has arrived since the change was listed; `cannot_tell`
 * means the import it was derived from has gone, so there is no baseline —
 * which is a different fact from "still waiting" and reads differently. */
export interface PayentryChangePerson {
  id: string
  emp_id: string
  person: string
  work_date: string
  from_punch_at: string
  to_punch_at: string
  /** ⚠️ EXPECTED, never entered — what the department's rule says Payentry
   *  should print once the clock-out is changed. */
  expected_reg: string
  expected_ot: string
  /** What Payentry actually printed, once an import newer than the one this
   *  was derived from has arrived. Null while `outstanding`. */
  actual_reg: string | null
  actual_ot: string | null
  state: "outstanding" | "matches" | "differs" | "cannot_tell"
  sentence: string
  shift_status: string
  ot_rule_status: string
  finding_key: string
}

/** One TICKABLE LINE on the Payentry list.
 *
 * ⚠️ **ONE LINE PER CHANGE, NOT PER PERSON.** A clustered early departure is
 * one visit to one timecard screen — the prototype's own line reads "Six
 * clock-outs Tue Oct 27 → 3:30 (Ames, Price, Ruiz, Webb, Grant, Hale)" — so
 * the rows behind it are grouped and ticked together. `people` carries the
 * per-person detail, because a disagreement is about one man's day. */
export interface PayentryChecklistItem {
  /** Every change id behind this line. Ticked together. */
  ids: string[]
  /** "Six clock-outs Tue Oct 27 → 3:30 (Ames, Price, Ruiz)" */
  title: string
  /** Where in Payentry it is made — "Time Management → Timecard". */
  where: string
  /** True only when EVERY change behind the line is ticked. */
  ticked: boolean
  ticked_at: string | null
  work_date: string | null
  /** Worst of the people behind the line: a difference is the only state
   *  anybody has to act on today. */
  state: "outstanding" | "matches" | "differs" | "cannot_tell" | "proposed"
  /** Said only where something has to be looked at. Empty while outstanding or
   *  matching — the card's closing line promises the check instead. */
  sentence: string
  /** ⚠️ Punch-change lines carry PEOPLE; a weekly-overtime line carries file
   *  numbers, because the move is not a punch and has nobody's clock-out
   *  behind it. The two are told apart by `kind`, never by guessing from the
   *  shape of this array. */
  people: PayentryChangePerson[] | string[]
  /** Absent on a punch-change line. `weekly_overtime_short` is a REG→OT move
   *  the weekly-40 rule implies and Payentry's export does not carry. */
  kind?: string
  /** Present only on a proposed line: the arithmetic, and what to post. */
  proposal?: {
    move_hours: string
    from_pay_type: string
    to_pay_type: string
    working: string
    after: { reg_hrs: string; ot_hrs: string }
    on_date: string | null
    reason: string
  }
}

export interface WeekRow {
  id: string
  week_number: number
  week_end_date: string
  check_date: string
  status: string
}

/** Every payroll week this tenant has. Typed here because the Focus needs it
 *  to answer "did my hours upload land?" when no reply came back. */
/**
 * The week being worked today, whether or not it has a row yet.
 *
 * ⚠️ **THE ONLY PAYROLL READ THAT DOES NOT NEED A `week_id`**, which is the
 * whole reason it exists: every other one does, and that row is created BY the
 * upload. Before this, a tenant with nothing uploaded had no way to reach the
 * upload card, because the card lives inside the Focus and the Focus opens on
 * an id that does not exist yet.
 */
export interface CurrentWeek {
  week_number: number
  week_start_date: string
  week_end_date: string
  check_date: string
  /** Wednesday 17:00 before the checks. An `assumed` rule — see provenance. */
  cutoff_at: string
  exists: boolean
  week_id: string | null
  status: string
  cutoff_provenance: { status: string; source: string }
}

/**
 * The week being worked, or — given `weekEnd` — the descriptor for that week.
 *
 * ⚠️ **THE ARGUMENT EXISTS BECAUSE `week_end` WAS HONOURED AS A FLAG AND
 * IGNORED AS A VALUE.** The Focus reads `?week_end=` to decide it is on a week
 * with no row, then called this with no argument and uploaded against whatever
 * today's week was. `week_end=2026-10-31` rendered "Week 47" and posted week
 * 47; the importer refused, correctly, about a week nobody asked for — and a
 * late week could not be uploaded at all.
 */
export async function getCurrentWeek(weekEnd?: string | null) {
  const r = await apiClient.get<CurrentWeek>(`${BASE}/weeks/current`, {
    params: weekEnd ? { week_end: weekEnd } : undefined,
  })
  return r.data
}

/** One row of the week picker. ⚠️ `week_id` is null for a week with no row
 *  yet — the Focus opens that on `week_end_date`, which is the key the
 *  calendar can produce before any upload exists. */
export interface WeekIndexRow {
  week_id: string | null
  week_number: number
  week_start_date: string
  week_end_date: string
  check_date: string
  status: string
  /** ⚠️ Stored hours questions still open — NOT the Focus's "N to answer",
   *  which is recomputed findings minus decisions. Named for what it counts.
   *  See `services/payroll/week_index.py`. */
  open_questions: number
  is_current: boolean
}

/** Every week this user can open, newest first.
 *
 * ⚠️ **SEPARATE FROM `listWeeks`, WHICH IS A DIFFERENT QUESTION.** That one
 * serves the did-the-write-land check after an upload and returns rows only.
 * This one includes the week being WORKED even when it has no row, because a
 * picker that omitted it would strand anybody who stepped back into the past.
 */
export async function listWeekIndex() {
  const r = await apiClient.get<{ weeks: WeekIndexRow[] }>(`${BASE}/weeks/index`)
  return r.data.weeks
}

export async function listWeeks() {
  const r = await apiClient.get<{ weeks: WeekRow[] }>(`${BASE}/weeks`)
  return r.data
}

export async function getWeekFocus(weekId: string) {
  const r = await apiClient.get<WeekFocus>(`${BASE}/weeks/${weekId}/focus`)
  return r.data
}

export async function getUnionDuesPane(weekId: string) {
  const r = await apiClient.get<UnionDuesPane>(
    `${BASE}/weeks/${weekId}/panes/union-dues`,
  )
  return r.data
}

export async function getMemberPane(weekId: string, employeeId: string) {
  const r = await apiClient.get<MemberPane>(
    `${BASE}/weeks/${weekId}/panes/member/${encodeURIComponent(employeeId)}`,
  )
  return r.data
}

export async function getTimecardPane(weekId: string, employeeId: string) {
  const r = await apiClient.get<TimecardPane>(
    `${BASE}/weeks/${weekId}/panes/timecard/${encodeURIComponent(employeeId)}`,
  )
  return r.data
}

/**
 * ⚠️ **FORM-ENCODED, AND THE HEADER MUST BE SET EXPLICITLY.**
 *
 * The backend declares these with `Form(...)`. `apiClient` sets a default
 * `Content-Type: application/json`, which WINS over the one axios would infer
 * from a `URLSearchParams` body — so the bytes go out correctly form-encoded
 * under a JSON content type and FastAPI reports EVERY FIELD MISSING while the
 * request body plainly contains them.
 *
 * That 422 reads as a client bug and is an encoding mismatch. It shipped once:
 * the same request succeeded under curl and failed from the page, which is the
 * only reason it was found.
 */
/**
 * ⚠️ **EVERY FORM-ENCODED WRITE MUST PASS THIS, AND SIX OF THEM DID NOT.**
 * `apiClient` sets a JSON content type on the instance, so axios does NOT
 * auto-detect a `URLSearchParams` body. Without this header the route's
 * `Form(...)` parameters all arrive empty — and what happens next depends on
 * the route, which is why the failures looked unrelated:
 *
 *   required fields  → 422, and the screen shows it (`postWeekMisc`)
 *   optional fields  → **silently ignored** (`approveWeek`: every week
 *                      approved through the UI recorded `dues_source = NULL`,
 *                      losing the "entered from the workbook" answer with no
 *                      error anywhere)
 *
 * Found 2026-12-19 when the first walk drove `setUnionMembership` through the
 * UI; an audit of every writer then found five more. Pinned by
 * `form-encoded-writes.test.ts`, which ENUMERATES these functions rather than
 * naming them, so a new one cannot be added without the header.
 */
const FORM_HEADERS = {
  "Content-Type": "application/x-www-form-urlencoded",
} as const

function form(fields: Record<string, string>) {
  const body = new URLSearchParams()
  for (const [k, v] of Object.entries(fields)) body.append(k, v)
  return body
}

export interface HourCorrectionInput {
  empId: string
  workDate: string
  payType: string
  /** Signed, and a DELTA against what Payentry printed — never a replacement. */
  hours: string
  reason: string
}

export async function postHourCorrection(
  weekId: string,
  input: HourCorrectionInput,
) {
  const r = await apiClient.post(
    `${BASE}/weeks/${weekId}/corrections`,
    form({
      emp_id: input.empId,
      work_date: input.workDate,
      pay_type: input.payType,
      hours: input.hours,
      reason: input.reason,
    }),
    { headers: FORM_HEADERS },
  )
  return r.data
}

export async function postWeekDecision(
  weekId: string,
  findingKey: string,
  outcome: string,
  note = "",
) {
  const r = await apiClient.post(
    `${BASE}/weeks/${weekId}/decisions`,
    form({ finding_key: findingKey, outcome, note }),
    { headers: FORM_HEADERS },
  )
  return r.data
}

/** Mirrors `week_focus.finding_key` on the server: `kind:emp_id:date`, with
 *  the separators kept even when a part is absent, so a kind with no date
 *  cannot collide with a different kind that has one. */
export function findingKey(
  kind: string,
  empId?: string | null,
  onDate?: string | null,
) {
  return [kind, empId ?? "", onDate ?? ""].join(":")
}


export interface WeekFinding {
  key: string
  code: string
  severity: string
  message: string
  file_number: string | null
  employee_id: string | null
  detail: Record<string, unknown>
  /**
   * Who the question is about, with what deciding it needs.
   *
   * ⚠️ **`null` MEANS THE FINDING NAMES NOBODY, and that is a real case.** A
   * clock-time finding is about a DAY and lists several people in `detail`;
   * forcing one subject on it would pick one of them arbitrarily. `undefined`
   * means an older server that does not send this block at all.
   *
   * ⚠️ A file number that matches nobody on the roster is also `null` — that
   * is the unknown-employee finding, and inventing a stub person would hide
   * the very thing being asked about.
   */
  person?: FindingPerson | null
}

/** @see WeekFinding.person */
export interface FindingPerson {
  employee_id: string
  file_number: string
  display_name: string
  /** `"Stevenson, Harlan · #25"` — the name leads, the number follows. */
  label: string
  dept: string | null
  /** ⚠️ `null` is "nobody recorded one", NOT "active". All 30 production
   *  roster rows carry null, and conflating the two is what let six
   *  unanswerable questions crowd out the one that mattered. */
  payroll_status: string | null
  active: boolean
  is_union_member: boolean
  reg_rate: string | null
  ot_rate: string | null
  last_paid: string | null
  /** The date, or "never paid on the register" — never an empty string. */
  last_paid_phrase: string
  recent_weeks: { check_date: string; hours: string; gross: string }[]
}

/**
 * ⚠️ **TWO SHAPES BEHIND ONE BUTTON, AND THIS TYPE DESCRIBED ONLY THE DEAD
 * ONE.** `POST /weeks/upload` has a legacy delimited-text branch (`week`,
 * `import`) and the Employee Hours PDF branch (`import_id`, `week_id`,
 * `report`). The PDF branch is the one Susan's upload takes, and it returned
 * neither `summary` nor `flags` — so the card's sentence rendered "Week 44
 * loaded: — people, — hours." on a week that had just loaded correctly.
 *
 * The server now returns `summary` and `flags` from BOTH branches, so the
 * screen does not have to know which parser ran. The branch-specific fields
 * stay optional and are not read by the card.
 */
export interface WeekUploadResult {
  /** Legacy delimited-text branch only. */
  week?: { id: string; week_number: number; status: string }
  import?: Record<string, unknown>
  /** ⚠️ **WHAT THE WEEK'S FIGURES DID, AND THE UPLOAD IS WHERE IT MATTERS
   *  MOST.** The upload is what CREATES the week; before 2026-12-19 it left
   *  it `imported` with no results, because nothing calculated it and no
   *  control on any screen could. */
  recalculated?: Recalculated
  /** Employee Hours PDF branch only. */
  import_id?: string
  week_id?: string
  report?: Record<string, unknown>
  /** ⚠️ `people` is everyone the export LISTS; `with_hours` is how many of
   *  them have hours. Week 44 is 25 and 18 — different populations, both
   *  returned, so neither can drift into standing for the other. */
  summary: {
    people?: number
    with_hours?: number
    listed_without_hours?: number
    hours?: string
    rows_stored?: number
  } & Record<string, unknown>
  flags: { code: string; severity: string; message: string }[]
  /** ⚠️ Present only when a Punch Location file was attached. `stored` is
   *  FALSE — ingestion is unbuilt — and the reason says so, because a success
   *  that does not mention the file is how somebody comes to believe it
   *  loaded. */
  /** ⚠️ `stored` IS A BOOLEAN AND `punches_stored` IS A COUNT. They were one
   *  field called `stored` and the server's dict spread silently replaced the
   *  boolean with the count — one name for two meanings, decided by which
   *  spread won. */
  punch_file?: {
    filename: string | null
    stored: boolean
    punches_stored: number
    /** ⚠️ Punches whose name nobody has confirmed. They ARE stored, with no
     *  employee attached — dropping them would delete the evidence along with
     *  the finding. */
    unattached: number
    people_matched: number
    findings: {
      kind: string
      raw_name: string
      candidates: string[]
      detail: string
    }[]
  } | null
}

/** Multipart, because it carries the Employee Hours PDF. Punch Location is
 *  optional — the week can be worked without it, and the timecard pane says so
 *  rather than looking empty. */
export async function uploadWeekHours(args: {
  weekNumber: number
  weekEndDate: string
  hoursFile: File
  punchFile?: File | null
}) {
  const fd = new FormData()
  fd.append("week_number", String(args.weekNumber))
  fd.append("week_end_date", args.weekEndDate)
  fd.append("file", args.hoursFile)
  if (args.punchFile) fd.append("punch_file", args.punchFile)
  // ⚠️ `multipart/form-data` IS PASSED DELIBERATELY AND IS NEVER SENT.
  // Its only job is to stop `apiClient`'s instance-level JSON content-type
  // from reaching axios's `transformRequest`, which JSON-stringifies a
  // FormData body when the content type says JSON — a `File` becomes `{}`.
  // Axios then clears this header so the browser supplies the real one with
  // its boundary. 21 of the 22 FormData callers in this app pass it; these two
  // payroll uploads did not, and could never upload anything.
  //
  // `api-client.ts` now strips the JSON type for any FormData body, which is
  // the load-bearing fix. This stays for consistency with the other 21 callers
  // and so a revert there cannot silently re-break payroll.
  const r = await apiClient.post<WeekUploadResult>(`${BASE}/weeks/upload`, fd, {
    headers: { "Content-Type": "multipart/form-data" },
  })
  return r.data
}

/** Where a week's Payentry deductions came from.
 *
 * ⚠️ The server stores NULL when nobody was asked, which READS as `workbook`
 * but is not the same fact — `RegisterMatch.dues_source_answered` is which. */
export type DuesSource = "workbook" | "bridgeable_list"

export async function approveWeek(weekId: string, duesSource?: DuesSource) {
  // ⚠️ **SENT ONLY WHEN THERE IS AN ANSWER.** Omitting the field leaves the
  // column NULL, which means nobody was asked. A client that always sent
  // "workbook" would write "Susan said the workbook" onto every week,
  // including ones where the question was never on screen.
  const body = new URLSearchParams()
  if (duesSource) body.set("dues_source", duesSource)
  const r = await apiClient.post(`${BASE}/weeks/${weekId}/approve`, body, { headers: FORM_HEADERS })
  return r.data
}

/**
 * What an import reports back. Typed here, next to the call, because the
 * payroll setup page renders these figures rather than discarding them.
 *
 * `report` is also STORED on the import row — a finding that lived only in a
 * response body would be a finding nobody could audit later — so the shape is
 * the server's, not this page's.
 */
export interface RegisterImportResult {
  import_id: string
  pages: number
  checks_parsed: number
  checks_inserted: number
  checks_duplicate: number
  checks_failed: number
  summary_blocks_skipped: number
  /**
   * New effective-dated rate rows this import wrote.
   *
   * ⚠️ **THE SERVER HAS RETURNED THIS SINCE #53 AND NO SURFACE READ IT.** The
   * route's own comment says it is reported "because a backfill upload inserts
   * ZERO checks" — and the saying-out-loud stopped at the API boundary, so the
   * one upload this number exists for still read as "0 inserted, nothing
   * happened". Card 2 renders it unconditionally; see `register-rates`.
   */
  rates_written: number
  report: {
    /** Distinct people the file accounts for, inserted and duplicate together. */
    employees?: number
    inserted?: number
    unknown_codes?: Record<string, number>
    ambiguous_names?: Record<string, string[]>
    union_salary_anomalies?: {
      emp_id: string
      check_number: string | null
      check_date: string | null
    }[]
    failed_checks?: {
      emp_id: string | null
      check_number: string | null
      page: number | null
      why: string
    }[]
    duplicate_checks?: {
      check_number: string | null
      check_date: string | null
      emp_id: string | null
    }[]
    /**
     * What the rate writer did, beyond the headline `rates_written`.
     *
     * `corrected` is a rate CHANGED on an effective date already recorded —
     * a repair of stored data rather than a new row, and the one outcome here
     * that nobody asked for. It is surfaced because a silent repair of a pay
     * rate is worse than an extra line. `no_roster_row` carries employee
     * numbers whose rate could not be stored at all.
     */
    rates?: {
      written: number
      corrected: number
      unchanged: number
      no_roster_row: string[]
    }
  }
}

export async function uploadRegister(file: File) {
  const fd = new FormData()
  fd.append("file", file)
  // See the note on `uploadWeekHours` — same reason, same header, and this is
  // the call that answered 422 in 41 ms on production having delivered 1,156
  // bytes of a 1,708,810-byte register.
  const r = await apiClient.post<RegisterImportResult>(
    `${BASE}/register/upload`,
    fd,
    { headers: { "Content-Type": "multipart/form-data" } },
  )
  return r.data
}


/* ── an employee's payroll status ────────────────────────────────────────
 *
 * ⚠️ **THE FIRST WRITER THESE COLUMNS HAVE EVER HAD.** `payroll_status` and
 * `payroll_status_since` shipped with r234; measured on production
 * 2026-11-21, 0 of 30 employees carried a value, because nothing could set
 * one. The R-115's line 1 falls back to counting checks and says so, and
 * `roster_coverage`'s excused branch had never once been taken.
 */

/** ⚠️ `null` IS NOT `"active"`. `null` means nobody has said; `active` means
 *  somebody looked and said they are working. The R-115's line-1 fallback
 *  turns on exactly that difference, so the client never collapses it. */
export type PayrollEmployeeStatus = "active" | "left" | "workers_comp" | "leave"

export interface StatusChange {
  id: string
  status: PayrollEmployeeStatus
  /** The day the status BEGAN — not the day it was recorded. */
  since: string
  previous_status: PayrollEmployeeStatus | null
  previous_since: string | null
  reason: string
  /** The day somebody typed it in. Routinely months after `since`. */
  changed_at: string | null
  changed_by_user_id: string | null
  changed_by_name: string | null
}

export interface EmployeeStatus {
  employee_id: string
  display_name: string | null
  status: PayrollEmployeeStatus | null
  since: string | null
  history: StatusChange[]
}

export async function getEmployeeStatus(employeeId: string) {
  const r = await apiClient.get<EmployeeStatus>(
    `${BASE}/employees/${encodeURIComponent(employeeId)}/status`,
  )
  return r.data
}

export async function setEmployeeStatus(
  employeeId: string,
  input: { status: PayrollEmployeeStatus; since: string; reason: string },
) {
  const r = await apiClient.put<StatusChange>(
    `${BASE}/employees/${encodeURIComponent(employeeId)}/status`,
    form(input),
    { headers: FORM_HEADERS },
  )
  return r.data
}


/* ── vacation (Payroll 5c) ───────────────────────────────────────────────
 *
 * ⚠️ **BEFORE 5c, VACATION PAY WAS COMPUTED NOWHERE.** The rulebook keys, the
 * engine and the goldens existed; no table, no writer, no surface and no
 * caller. Fourth unprovisioned entrance of the arc.
 */

export interface VacationEntitlement {
  /** ⚠️ `null` IS NOT ZERO. Nobody has a hire date yet, so for most people
   *  this is "not established" and the pane must not render it as "0 left". */
  hours: string | null
  basis: "override" | "service_tiers" | "unavailable"
  source: string | null
  years_of_service: number | null
  why_not: string | null
}

export interface PriorYearBasis {
  year: number
  basis: "registers" | "entered" | "unavailable"
  gross: string | null
  hours: string | null
  source: string | null
  usable: boolean
  /** ⚠️ ALWAYS PRESENT. "Registers cover 2025-11-13 – 2025-12-31 only" is what
   *  turns a refusal into something a person can act on. */
  coverage: string
  covers_year: boolean
  register_gross: string | null
  register_hours: string | null
}

export interface VacationRow {
  id: string
  start_date: string
  end_date: string
  hours: string
  status: "scheduled" | "paid" | "cancelled"
  source: string
}

export interface VacationPaymentRow {
  id: string
  vacation_id: string
  part_index: number
  part_count: number
  week_end_date: string
  vac_pay: string
  vac_bonus: string
  rate: string | null
  hours: string
}

export interface VacationYear {
  employee_id: string
  display_name: string | null
  union_member: boolean
  hire_date: string | null
  year: number
  entitlement: VacationEntitlement
  used_hours: string
  scheduled_hours: string
  /** `null` when the allowance is not known — never a bare number. */
  remaining_hours: string | null
  vacations: VacationRow[]
  payments: VacationPaymentRow[]
  prior_year: PriorYearBasis
}

export interface VacationPayPart {
  index: number
  count: number
  hours: string
  vac_pay: string
  vac_bonus: string
  total: string
}

export interface VacationWorking {
  union: boolean
  hours: string
  rate: string | null
  rate_truncate_dp: number | null
  prior_year_gross: string | null
  prior_year_hours: string | null
  entitlement_hours: string | null
  bonus_year_total: string | null
  vac_total: string
  bonus_total: string
  parts: VacationPayPart[]
}

export interface VacationPayView {
  vacation: VacationRow
  checks: number
  union: boolean | null
  working: VacationWorking | null
  /** ⚠️ A SENTENCE, not a bare null — it names what is missing and who can
   *  supply it. The Focus renders this instead of the working. */
  unavailable: string | null
  already_paid_parts: number
}

export async function getVacationYear(employeeId: string, year?: number) {
  const r = await apiClient.get<VacationYear>(
    `${BASE}/employees/${encodeURIComponent(employeeId)}/vacation`,
    { params: year ? { year } : undefined },
  )
  return r.data
}

export async function addVacation(
  employeeId: string,
  input: { startDate: string; endDate: string; hours: string; source: string },
) {
  const r = await apiClient.post<VacationRow>(
    `${BASE}/employees/${encodeURIComponent(employeeId)}/vacation`,
    form({
      start_date: input.startDate,
      end_date: input.endDate,
      hours: input.hours,
      source: input.source,
    }),
    { headers: FORM_HEADERS },
  )
  return r.data
}

export async function setPriorYear(
  employeeId: string,
  year: number,
  input: { gross: string; hours: string; source: string },
) {
  const r = await apiClient.put(
    `${BASE}/employees/${encodeURIComponent(employeeId)}/prior-year/${year}`,
    form(input),
    { headers: FORM_HEADERS },
  )
  return r.data
}

export async function setEntitlement(
  employeeId: string,
  year: number,
  input: { hours: string; source: string },
) {
  const r = await apiClient.put(
    `${BASE}/employees/${encodeURIComponent(employeeId)}/entitlement/${year}`,
    form(input),
    { headers: FORM_HEADERS },
  )
  return r.data
}

export async function getVacationPay(vacationId: string, checks: number) {
  const r = await apiClient.get<VacationPayView>(
    `${BASE}/vacations/${encodeURIComponent(vacationId)}/pay`,
    { params: { checks } },
  )
  return r.data
}

export async function approveVacationPay(
  vacationId: string,
  input: { checks: number; weekEndDate: string },
) {
  const r = await apiClient.post<{
    vacation: VacationRow
    payments: VacationPaymentRow[]
  }>(
    `${BASE}/vacations/${encodeURIComponent(vacationId)}/approve`,
    form({ checks: String(input.checks), week_end_date: input.weekEndDate }),
    { headers: FORM_HEADERS },
  )
  return r.data
}

// ── hours questions (PR B) ───────────────────────────────────────────────────

/** One numbered answer a question offers, with what it means for the week. */
export interface QuestionOption {
  option_id: string
  label: string
  /** True only where the answer plainly means "nothing to change". */
  settles: boolean
  /** The sentence Susan reads when the answer comes back. ⚠️ Not a code the
   *  system acts on — an answer is testimony, and the correction stays hers to
   *  enter through the path that audits it. */
  effect: string
}

export interface HoursQuestion {
  id: string
  /** ⚠️ `null` when the week row has gone. The timecard button is hidden on
   *  null rather than wired to an empty id — "there is no week" and "the id is
   *  blank" must not render the same. */
  week_id: string | null
  week_end_date: string
  emp_id: string | null
  person: string | null
  finding_key: string
  finding_code: string
  question: string
  why: string[]
  options: QuestionOption[]
  /** ⚠️ Decided by the SERVER from the option's `settles`, not re-derived
   *  here. Two copies of "which answers settle" would disagree. */
  answer_settles: boolean
  /** "Tom Payroll: they left on their own" — the one-press decision's label,
   *  or `null` when Susan must pick from the ordinary list herself. */
  decision_label: string | null
  /** ⚠️ `true` means this kind of finding deliberately has no numbered
   *  answers — payroll arithmetic a yard foreman cannot speak to. Distinct
   *  from an empty list nobody has filled in yet, which would render the same. */
  options_absent_by_design: boolean
  asked_by: string | null
  asked_at: string | null
  asked_of: string | null
  asked_of_user_id: string
  passed_from: string | null
  status: "open" | "answered" | "returned" | "withdrawn"
  answer_option_id: string | null
  answer_label: string | null
  answer_effect: string | null
  answer_text: string | null
  answered_by: string | null
  answered_at: string | null
  /** The hours the answer implied, computed from the punches and the shift
   *  rule, or `null` when there are none to offer. ⚠️ A LIST: a clustered
   *  early departure is one question about several people and one press
   *  enters a correction for each. */
  computed_correction: ComputedCorrection | null
  /** Why there is no proposal — said on EVERY row that has none, the
   *  ordinary ones included. "No button" and "the button failed to render"
   *  are the same screen otherwise. */
  computed_correction_absent: string | null
}

/** One person's clock-out change, and the split expected after it.
 *
 * ⚠️ **NO PAY TYPE AND NO HOURS FIGURE.** James, 2026-12-14: Susan changes the
 * clock-out in Payentry and Payentry works out regular and overtime itself. So
 * the output is the punch change; `expected_*` is a CHECK on what Payentry then
 * prints, never an instruction to it. */
export interface ComputedPunchChange {
  emp_id: string
  person: string
  work_date: string
  from_punch_at: string
  to_punch_at: string
  /** True when there is no clock-out to move and Susan adds one — a missed
   *  punch. "change 13:42 to 15:30" and "add a 15:30 clock-out" are different
   *  things to do, and a list that said the first would send her looking for a
   *  punch that is not there. */
  is_new_punch: boolean
  /** "Staring: change Tue 01 Dec clock-out 13:42 → 15:30" */
  instruction: string
  expected_reg: string
  expected_ot: string
  expected_total: string
  ot_rule: string
  /** `from_registers` — read off the registers, unlike the shift end. */
  ot_rule_status: string
  dept_code: string | null
  /** The working, one sentence per line, in the order a reader checks it. */
  arithmetic: string[]
  /** `default_unconfirmed` while nobody has agreed the shift times. ⚠️ Shown,
   *  not hidden: an instruction derived from a guessed shift end must not read
   *  like one derived from an agreed one. */
  shift_status: string
}

export interface ComputedCorrection {
  changes: ComputedPunchChange[]
  /** People the finding named that no change could be computed for, one reason
   *  each. ⚠️ Rendered: a cluster of four where one is skipped must not look
   *  like a cluster of three. */
  skipped: { person: string; why: string }[]
}

export interface ListedPunchChanges {
  week_id: string
  question_id: string
  decision: { id: string; outcome: string; note: string }
  punch_changes: {
    id: string
    emp_id: string
    work_date: string
    from_punch_at: string
    to_punch_at: string
    expected_reg: string
    expected_ot: string
  }[]
}

export interface WeekQuestions {
  week_id: string
  questions: HoursQuestion[]
  /** Where questions go when Susan does not pick. `user_id: null` means nobody
   *  is set and she must choose each time. */
  default_answerer: { user_id: string | null; name: string | null; can_answer: boolean }
}

export async function getWeekQuestions(weekId: string) {
  const r = await apiClient.get<WeekQuestions>(
    `${BASE}/weeks/${weekId}/questions`,
  )
  return r.data
}

/** Susan's one press: put the clock-out changes on her Payentry list.
 *
 * ⚠️ **SENDS NO FIGURES.** The times are re-derived server-side from the
 * punches and the shift rule. Posting the rendered ones would make the client
 * the authority on what a man is owed. */
/** Tick (or untick) one line on the Payentry list.
 *
 * ⚠️ Every change id behind the line goes together — a line that ended up half
 * ticked would render as done. */
export async function postPayentryTick(
  weekId: string,
  ids: string[],
  ticked: boolean,
) {
  const body = new URLSearchParams()
  body.set("ids", ids.join(","))
  body.set("ticked", String(ticked))
  const r = await apiClient.post<{
    week_id: string
    ticked: boolean
    moved: number
    payentry_checklist: PayentryChecklistItem[]
  }>(`${BASE}/weeks/${weekId}/payentry-list/tick`, body, { headers: FORM_HEADERS })
  return r.data
}

export async function postPunchChanges(weekId: string, questionId: string) {
  const r = await apiClient.post<ListedPunchChanges>(
    `${BASE}/weeks/${weekId}/questions/${questionId}/punch-change`,
  )
  return r.data
}

export async function askWeekQuestion(
  weekId: string,
  input: {
    finding_key: string
    finding_code: string
    question_text: string
    why: string[]
    emp_id: string | null
    asked_of_user_id: string | null
  },
) {
  const body = new URLSearchParams()
  body.append("finding_key", input.finding_key)
  body.append("finding_code", input.finding_code)
  body.append("question_text", input.question_text)
  // ⚠️ Newline-separated, matching the server's `Form(...)`. The reasons are
  // COPIED rather than re-derived, because findings recompute on every Focus
  // open and a correction entered in between changes what they say.
  body.append("why", input.why.join("\n"))
  body.append("emp_id", input.emp_id ?? "")
  body.append("asked_of_user_id", input.asked_of_user_id ?? "")
  const r = await apiClient.post<HoursQuestion>(
    `${BASE}/weeks/${weekId}/questions`,
    body,
    { headers: { "Content-Type": "application/x-www-form-urlencoded" } },
  )
  return r.data
}

// ── the answerer's side ─────────────────────────────────────────────────────

export interface AnswererQuestions {
  questions: HoursQuestion[]
  /** Said rather than implied by an empty list: "nothing waiting" and "the
   *  page failed to load" render identically otherwise. */
  sentence: string
}

export async function getMyHoursQuestions() {
  const r = await apiClient.get<AnswererQuestions>(
    `${BASE}/hours-answer/questions`,
  )
  return r.data
}

export async function answerHoursQuestion(
  questionId: string,
  input: { option_id: string | null; text: string | null },
) {
  const body = new URLSearchParams()
  body.append("option_id", input.option_id ?? "")
  body.append("text", input.text ?? "")
  const r = await apiClient.post<HoursQuestion>(
    `${BASE}/hours-answer/questions/${questionId}/answer`,
    body,
    { headers: { "Content-Type": "application/x-www-form-urlencoded" } },
  )
  return r.data
}

export async function passHoursQuestion(questionId: string, toUserId: string) {
  const body = new URLSearchParams()
  body.append("to_user_id", toUserId)
  const r = await apiClient.post<{ status: string; to: string }>(
    `${BASE}/hours-answer/questions/${questionId}/pass`,
    body,
    { headers: { "Content-Type": "application/x-www-form-urlencoded" } },
  )
  return r.data
}

export async function getPassTargets() {
  const r = await apiClient.get<{ people: { user_id: string; name: string }[] }>(
    `${BASE}/hours-answer/can-pass-to`,
  )
  return r.data
}

/** One person's week, for an answerer holding an open question about them.
 *  ⚠️ A DIFFERENT ENDPOINT from `getTimecardPane`, which needs `payroll.view`.
 *  Same pane, reached through the grant instead of through the whole area. */
export async function getAnswererTimecard(weekId: string, empId: string) {
  const r = await apiClient.get<TimecardPane>(
    `${BASE}/hours-answer/weeks/${weekId}/timecard/${empId}`,
  )
  return r.data
}

/** The printable weekly dues sheet — the workbook's Dues tab.
 *
 * ⚠️ `columns` is the REPORT'S own declaration, served with the rows rather
 * than listed in the page. A print view with its own column list would drift
 * from the screen the first time either changed. */
export interface WeeklyDuesSheet {
  week_number: number
  week_end_date: string
  check_date: string
  status: string
  columns: { key: string; label: string }[]
  members: Record<string, string | null>[]
  members_total: number
  members_paying: number
  total_dues: string | null
  total_dues_hours: string | null
  total_dues_wage: string | null
  /** Name and amount, members paying only — what Susan hands to Payentry. */
  deductions: { name: string | null; file_number: string | null; dues: string | null }[]
  basis: {
    sentence: string
    percent: string
    cap_multiplier: string
    per_hour: string
    rule_set_effective: string
  }
}

export async function getWeeklyDuesSheet(weekId: string) {
  const r = await apiClient.get<WeeklyDuesSheet>(
    `${BASE}/weeks/${weekId}/weekly-dues`,
  )
  return r.data
}

/** Freeze a copy of the sheet as it leaves.
 *
 * ⚠️ **SENDS NO FIGURES.** The server rebuilds them — a client posting its own
 * content could freeze anything, and a copy is evidence. Same position the
 * R-115 copy route takes. */
export async function postWeeklyDuesCopy(
  weekId: string,
  leftAs: "printed" | "downloaded" | "emailed" | "marked_sent",
  opts: { sentHow?: string; emailTo?: string } = {},
) {
  const body = new URLSearchParams()
  body.set("left_as", leftAs)
  if (opts.sentHow) body.set("sent_how", opts.sentHow)
  if (opts.emailTo) body.set("email_to", opts.emailTo)
  const r = await apiClient.post<{
    id: string
    left_as: string
    made_at: string | null
    renderer: string
    renderer_version: string
  }>(`${BASE}/weeks/${weekId}/weekly-dues/copies`, body, { headers: FORM_HEADERS })
  return r.data
}

/* ── the register match ─────────────────────────────────────────────────── */

/** One member whose dues and the register's Union deduction disagree.
 *
 * ⚠️ `cause` is NULL unless recomputing with the workbook's printed overtime
 * rate lands on Payentry's figure exactly. On null the screen says "doesn't
 * match" and offers no reason — a guessed cause would send Susan to update a
 * rate that was not the problem. */
export interface RegisterMatchDifference {
  emp_id: string
  person: string
  /** The per-member override key. Built server-side by `finding_key`. */
  finding_key: string
  ours: Money
  payentry: Money
  difference: Money
  /** Declared on a workbook week, null on a Bridgeable one. ⚠️ Never inferred:
   *  it comes from the week's own `dues_source`, which Susan answered. */
  cause: string | null
}

/** Why a member could not be compared. ⚠️ Three different facts — the screen
 *  groups on the code and the server words it once. */
export type RegisterMatchGapReason =
  | "not_a_union_member"
  | "member_without_deduction"
  | "deducted_without_a_week_line"

/** A member with a figure on only one side. Said, never dropped. */
export interface RegisterMatchGap {
  emp_id: string
  person: string
  ours: Money | null
  payentry: Money | null
  reason: RegisterMatchGapReason
  why: string
}

/** The week's differences taken together — the ONE decision on a Bridgeable
 *  week. Null on a workbook week, where there is nothing to decide. */
export interface RegisterMatchGroup {
  finding_key: string
  label: string
}

export interface RegisterMatchAnswer {
  id: string
  label: string
  effect: string
}

/** ⚠️ **MATCHING MEMBERS ARE COUNTED, NOT LISTED.** `matched` and `compared`
 * carry them; there is no array of them, by design — a list of eleven agreeing
 * rows above two disagreeing ones buries the two. */
export interface RegisterMatch {
  week_number: number
  week_end_date: string
  check_date: string
  /** ⚠️ `workbook` when the week says so AND when nobody was asked. */
  dues_source: DuesSource
  /** Which of those two it was. */
  dues_source_answered: boolean
  /** `information` on a workbook week, `decisions` on a Bridgeable one.
   *  Derived by the server so the screen does not branch on `dues_source`
   *  a second time and reach a different answer about an unanswered week. */
  mode: "information" | "decisions"
  /** False until a check dated `check_date` has been imported. An empty
   *  comparison would read as agreement, so the state is reported as itself. */
  imported: boolean
  matched: number
  compared: number
  explained: number
  differing: RegisterMatchDifference[]
  incomparable: RegisterMatchGap[]
  findings: {
    kind: string
    line: string
    emp_ids: string[]
    cause: string | null
    finding_key: string
  }[]
  sentence: string
  /** Empty on a workbook week: a difference there is expected, and three
   *  buttons would be asking Susan to rule on arithmetic nobody disputes. */
  answers: RegisterMatchAnswer[]
  group: RegisterMatchGroup | null
}

export async function getRegisterMatch(weekId: string) {
  const r = await apiClient.get<RegisterMatch>(
    `${BASE}/weeks/${weekId}/register-match`,
  )
  return r.data
}

/* ── union membership, probation and the dues card ──────────────────────── */

/** What the roster records about one person's union membership.
 *
 * ⚠️ **NULLS ARRIVE AS NULL.** A date that came back pre-worded ("not
 * recorded") could not be told from a recorded one, and the difference is
 * what decides whether somebody is charged dues. */
export interface UnionMembership {
  employee_id: string
  file_number: string
  display_name: string
  is_union_member: boolean
  union_join_date: string | null
  probation_end_date: string | null
  dues_card_signed_date: string | null
  initiation_fee_due: boolean
  initiation_fee_paid_date: string | null
}

export async function getUnionMembership(employeeId: string) {
  const r = await apiClient.get<UnionMembership>(
    `${BASE}/employees/${encodeURIComponent(employeeId)}/union`,
  )
  return r.data
}

/** Record membership, probation or the dues card.
 *
 * ⚠️ **AN OMITTED FIELD IS LEFT ALONE; `""` CLEARS A DATE.** "I did not touch
 * the dues card" and "there is no dues card" are different requests, and a
 * client that collapsed them would make one of them unsayable. */
export async function setUnionMembership(
  employeeId: string,
  fields: {
    is_union_member?: boolean
    union_join_date?: string | null
    probation_end_date?: string | null
    dues_card_signed_date?: string | null
    initiation_fee_due?: boolean
  },
) {
  const body = new URLSearchParams()
  for (const [k, v] of Object.entries(fields)) {
    if (v === undefined) continue
    body.set(k, v === null ? "" : String(v))
  }
  /* ⚠️ **`FORM_HEADERS`, AND WITHOUT IT THIS CONTROL NEVER WORKED.** The
     route reads `Form(...)` parameters; without the content type they all
     arrive as `None`, the server finds nothing to change, and the screen
     reports "Nothing was different, so nothing was recorded." — which looks
     like a correct answer to a no-op rather than a failed write.

     Found 2026-12-19 by the first walk that drove this control through the
     UI. It could not have been found earlier: the control was reachable only
     from a pane that opens off the week table, so nobody had ever pressed it.
     An unreachable control is an untested one, and this is what was waiting
     underneath. `setEmployeeStatus`, two hundred lines up, had it all along. */
  const r = await apiClient.put<UnionMembership & { changed: string[] }>(
    `${BASE}/employees/${encodeURIComponent(employeeId)}/union`,
    body,
    { headers: FORM_HEADERS },
  )
  return r.data
}

/* ── the input sheet (the workbook's "Input" tab) ───────────────────────── */

export interface InputSheetRow {
  dept: string
  file_number: string
  display_name: string
  /** ⚠️ Read off the employment fact, never off "has no REG hours" — three of
   *  week 44's rows have neither `s` nor hours. */
  salaried: boolean
  reg_hrs: Hours
  ot_hrs: Hours
  personal_hrs: Hours
  sick_hrs: Hours
  bereavement_hrs: Hours
  winter_hrs: Hours
  misc_amt: Money
  misc_note: string | null
  vac_amt: Money
  vac_hrs: Hours
  union_dues: Money
}

export interface InputSheet {
  week_number: number
  week_end_date: string
  check_date: string
  status: string
  columns: { key: string; label: string }[]
  groups: { dept: string; rows: InputSheetRow[] }[]
  rows: InputSheetRow[]
  row_count: number
  totals: Record<string, string>
  /** Who the sheet could not place, and what each is waiting for. ⚠️ A COUNT
   *  stood here, and the page paired it with a hardcoded reason that expired
   *  the day departments started coming off the register. Empty is the normal
   *  answer and renders nothing. */
  unplaced: { file_number: string; display_name: string; reason: string }[]
  /** Pay types the week carried that no column covers. A bereavement column
   *  printing 0 for ever would otherwise look like a quiet week. */
  unbucketed_pay_types: string[]
}

export async function getInputSheet(weekId: string) {
  const r = await apiClient.get<InputSheet>(`${BASE}/weeks/${weekId}/input-sheet`)
  return r.data
}

export async function postInputSheetCopy(
  weekId: string,
  leftAs: "printed" | "downloaded" | "emailed" | "marked_sent",
  opts: { sentHow?: string; emailTo?: string } = {},
) {
  const body = new URLSearchParams()
  body.set("left_as", leftAs)
  if (opts.sentHow) body.set("sent_how", opts.sentHow)
  if (opts.emailTo) body.set("email_to", opts.emailTo)
  const r = await apiClient.post(`${BASE}/weeks/${weekId}/input-sheet/copies`, body, { headers: FORM_HEADERS })
  return r.data
}

/** Record a misc dollar amount for one person on one week.
 *
 * ⚠️ A NOTE IS REQUIRED, and the server refuses without one: "$3,500" with
 * nothing beside it is unreadable six weeks later. */
export async function postWeekMisc(
  weekId: string,
  empId: string,
  amount: string,
  note: string,
) {
  const body = new URLSearchParams()
  body.set("emp_id", empId)
  body.set("amount", amount)
  body.set("note", note)
  const r = await apiClient.post<{
    id: string
    emp_id: string
    amount: string
    note: string
  }>(`${BASE}/weeks/${weekId}/misc`, body, { headers: FORM_HEADERS })
  return r.data
}

/* ── the month's dues per member (the workbook's "Sheet1") ──────────────── */

export interface MonthlyDuesByMember {
  year: number
  month: number
  month_name: string
  first_check_date: string
  last_check_date: string
  members: {
    emp_id: string
    person: string
    dues: Money
    check_count: number
  }[]
  member_count: number
  total_dues: Money
  check_dates: string[]
}

export async function getMonthlyDuesByMember(year: number, month: number) {
  const r = await apiClient.get<MonthlyDuesByMember>(
    `${BASE}/months/${year}/${month}/dues-by-member`,
  )
  return r.data
}

export async function postMonthlyDuesCopy(
  year: number,
  month: number,
  leftAs: "printed" | "downloaded" | "emailed" | "marked_sent",
  opts: { sentHow?: string; emailTo?: string } = {},
) {
  const body = new URLSearchParams()
  body.set("left_as", leftAs)
  if (opts.sentHow) body.set("sent_how", opts.sentHow)
  if (opts.emailTo) body.set("email_to", opts.emailTo)
  const r = await apiClient.post(
    `${BASE}/months/${year}/${month}/dues-by-member/copies`, body,
    { headers: FORM_HEADERS })
  return r.data
}


// ── the roster, reachable without a week ────────────────────────────────────
//
// ⚠️ **THE ENTRANCE THE ROSTER CONTROLS NEVER HAD.** Status and union
// membership could only be set from a pane opening off the week table, which
// lists people with hours THIS week. The people whose status needs recording
// are exactly the ones with no hours — so Mclaurin, Johnson, Pille, Reeves,
// Baran, Klock, Staring and Leopardi were unreachable by any route.

/** What the automatic recompute did, in words a screen can show.
 *
 * ⚠️ **PRESENT ON EVERY WRITE THAT CAN CHANGE THE FIGURES.** Before
 * 2026-12-19 nothing recalculated and nothing said so: week 44 sat
 * `imported`, dues read $0.00, and the screen gave no clue that a step was
 * missing — because the step had no entrance at all.
 */
export interface Recalculated {
  ran: boolean
  status: string
  members: number
  /** Why it did not run — e.g. the week is approved. Not a failure. */
  skipped_because?: string
  /** What went wrong. ⚠️ The write itself still happened; see the service. */
  failed_because?: string
}

/** One row of the people list. */
export interface PersonRow {
  employee_id: string
  file_number: string
  display_name: string
  dept: string | null
  active: boolean
  /** ⚠️ `null` is "nobody has recorded one" — all 30 on production. NOT
   *  "active", which is a different claim and the one that hid six leavers. */
  payroll_status: string | null
  payroll_status_since: string | null
  is_union_member: boolean
  last_paid: string | null
}

/** One paid week, from the register — what was actually paid. */
export interface PaidWeek {
  check_date: string
  hours: string
  gross: string
}

/** Everything a decision about a person needs. */
export interface Person extends PersonRow {
  dept_source: string | null
  hire_date: string | null
  union_join_date: string | null
  probation_end_date: string | null
  dues_card_signed_date: string | null
  initiation_fee_due: boolean
  recent_weeks: PaidWeek[]
  reg_rate: string | null
  ot_rate: string | null
}

/** Somebody the register has paid who is on no roster row. */
export interface RegisterCandidate {
  emp_id: string
  display_name: string
  checks: number
  first_paid: string
  last_paid: string
  /** ⚠️ "the register shows dues", NOT "is a member". Absence proves nothing. */
  register_shows_union_dues: boolean
}

/** Who the register has paid that the people list has no row for. */
export async function listMissingFromRoster(): Promise<RegisterCandidate[]> {
  const r = await apiClient.get<{ people: RegisterCandidate[] }>(
    `${BASE}/people/missing-from-roster`)
  return r.data.people
}

/**
 * Create one roster row from the register.
 *
 * ⚠️ No body, so no form content type is needed — and that is stated rather
 * than left to be inferred, because six writers on this module shipped without
 * one and `form-encoded-writes.test.ts` exists to catch the seventh.
 */
export async function addPersonFromRegister(empId: string): Promise<{
  employee_id: string
  emp_id: string
  display_name: string
  is_union_member: boolean | null
  recalculated?: { weeks: number; recalculated: number; problems: string[] }
}> {
  const r = await apiClient.post(
    `${BASE}/people/from-register/${encodeURIComponent(empId)}`)
  return r.data
}

/** One Payentry file a week was built from. */
export interface ArrivedFile {
  kind: string
  filename: string
  arrived_at: string
  rows_parsed: number
  /**
   * People the file covers. ⚠️ On the Employee Hours report this is everyone
   * PRINTED, not everyone with hours — week 44 prints 25 and gives 18 of them
   * a line, and the other 7 are precisely the week's questions. On the punch
   * workbook it is distinct NAMES, because that file carries no employee
   * number. `null` when it cannot be established, which is not "0 people".
   */
  people: number | null
  /**
   * ⚠️ NET hours as a STRING, and only on the Employee Hours report. Null on
   * the punch workbook, which holds clock events. A string because a float
   * renders 708.6099999999999; the lunch deduction is summed in as printed.
   */
  hours: string | null
  /** Who sent it, when that is still answerable. */
  uploaded_by: string | null
  /** ⚠️ "upload", or null when it cannot be told — NEVER guessed as "email". */
  how: string | null
  /** How many earlier files for this week this one replaced. */
  replaced: number
}

export async function listPeople() {
  const r = await apiClient.get<{ people: PersonRow[] }>(`${BASE}/people`)
  return r.data.people
}

export async function getPerson(employeeId: string) {
  const r = await apiClient.get<Person>(
    `${BASE}/people/${encodeURIComponent(employeeId)}`)
  return r.data
}
