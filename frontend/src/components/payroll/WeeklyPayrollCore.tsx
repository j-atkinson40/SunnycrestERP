/**
 * The weekly payroll Focus — Payroll 5a.
 *
 * One week, in THREE STEPS, in the order Susan works it:
 *
 *   Files              → the week's Payentry files, and replacing them
 *   Questions          → one at a time, "Question 2 of 4", keys 1/2/3,
 *                        Back, Leave for now, Ask <the answerer>
 *   Checks and approve → the week table, approval, the Payentry checklist,
 *                        and the register after Thursday
 *
 * ⚠️ **IT WAS ONE LONG SCROLL UNTIL 2026-12-23.** James, reading week 44 in
 * production: the files card was right, the quiet line was live, and *"the
 * rest of the screen is the old page."* Everything a week needs was stacked
 * in one column, so the question that mattered sat between a table and a form
 * with no more weight than either.
 *
 * ⚠️ **THE STEPS DO NOT GATE EACH OTHER.** Checks opens with questions
 * outstanding, because the answer to a question is often in the week table. A
 * step that refused to open until the previous one was finished would make
 * Questions a door rather than a place, and she would start avoiding it.
 *
 * ⚠️ **THE REPORTS CAROUSEL ARRIVES IN E** and takes the printing out of
 * Checks. Until then Checks carries it — stated so the step reads as having a
 * planned shape rather than being where the leftovers went.
 *
 * ⚠️ **READ-ONLY IS THE LAYER'S ANSWER, NOT THIS COMPONENT'S.** `readOnly`
 * arrives from the dispatcher via `useFocusReadOnly(config)`, keyed on
 * `editPermission: "payroll.approve"`. A core that re-derived it would look
 * identical to one whose user happens to hold the permission.
 *
 * ⚠️ Every stage has a written empty state. Never a blank table: "nothing to
 * do" and "this did not load" are different facts.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { useLocation, useNavigate } from "react-router-dom"

import {
  didWriteLand,
  failureText,
  gotNoReply,
} from "@/lib/payroll/failure"
import { readableDate } from "@/lib/payroll/figures"

import { QuestionPerson, withName } from "./QuestionPerson"
import { WeekSteps, openingStep, type StepId } from "./WeekSteps"
import { WeekFilesStep } from "./WeekFilesStep"
import { listRegisterImports } from "@/lib/payroll/setup-api"
import {
  getHoursQuestions as getHoursQuestionsSettings,
  type AnswerableUser,
} from "@/lib/payroll/setup-api"
import {
  approveWeek,
  getCurrentWeek,
  listWeekIndex,
  listWeeks,
  getUnionDuesPane,
  postHourCorrection,
  postWeekDecision,
  uploadRegister,
  uploadWeekHours,
  type UnionDuesPane,
  type CurrentWeek,
  type WeekFinding,
  type WeekFocus,
  type Recalculated,
  type WeekIndexRow,
  getWeekFocus,
  getRegisterMatch,
  type DuesSource,
  type RegisterMatch,
  type RegisterMatchAnswer,
  type RegisterMatchDifference,
  type RegisterMatchGroup,
  askWeekQuestion,
  getWeekQuestions,
  type PayentryChecklistItem,
  postPayentryTick,
  postPunchChanges,
  type WeekQuestions,
} from "@/lib/payroll/focus-api"
import {
  TimecardPaneBody,
  UnionDuesPaneBody,
  UnionMemberPaneBody,
} from "./panes/panes"
import { VacationPaneBody } from "./panes/VacationPaneBody"
import { WeekSwitcher } from "./WeekSwitcher"
import {
  PayrollPaneStack,
  type PayrollPaneSpec,
} from "./panes/PayrollPaneStack"


/** The answers offered per finding code, in the order they are numbered.
 *
 * ⚠️ `outcome` values come from the server's declared set (served as
 * `decision_outcomes`); `correct` opens the by-day form instead of posting an
 * outcome directly. A code with no entry here falls back to the generic three,
 * so a new backend flag is answerable on the day it appears rather than
 * rendering as an unanswerable sentence.
 */
interface Answer {
  label: string
  outcome?: string
  opensCorrection?: boolean
}

const ANSWERS: Record<string, Answer[]> = {
  // ⚠️ **KEYED ON THE SERVER'S REAL FLAG CODES.** A first draft used
  // `no_hours`, `missing_lunch` and `probation` — the words from the brief —
  // and NONE of them exists. Every real finding would have fallen through to
  // the generic three, and "Enter hours" would never have appeared. The
  // component test did not catch it because it fed a fabricated code, so the
  // test was green against a fiction. The codes below are read from
  // `app/services/payroll/validation.py`.
  //
  // A union member who is configured and active but absent from the hours
  // export: Stevenson's case, and the one that must not wait.
  configured_member_missing_from_export: [
    { label: "Enter hours", opensCorrection: true },
    // ⚠️ `{name}` is substituted with the SURNAME at render — see
    // `withName`. It read "He didn't work": the roster holds no gender, so
    // that sentence is wrong about somebody eventually, in writing, on a pay
    // record. James, 2026-12-22: *"Use the name, never 'he'."*
    { label: "{name} didn't work", outcome: "not_an_issue" },
    { label: "Leave for now", outcome: "asked" },
  ],
  // Paid something with no hours behind it.
  zero_hours_with_pay: [
    { label: "Enter the hours", opensCorrection: true },
    { label: "The pay is right as it stands", outcome: "settled" },
    { label: "Ask HR One", outcome: "asked" },
  ],
  // In the export but not on the roster — nobody can be paid dues until
  // somebody says who this is.
  in_export_not_configured: [
    { label: "Ask HR One who this is", outcome: "asked" },
    { label: "Not a union job", outcome: "not_an_issue" },
  ],
  missing_rate: [
    { label: "Ask HR One for the rate", outcome: "asked" },
    { label: "Not a union job", outcome: "not_an_issue" },
  ],
  ot_rate_not_one_and_a_half: [
    { label: "The rate on file is right", outcome: "settled" },
    { label: "Ask HR One", outcome: "asked" },
  ],
}

/** Exported for the test that checks every key is a code the server sends. */
export const __ANSWER_CODES__ = Object.keys(ANSWERS)

const GENERIC: Answer[] = [
  { label: "Looked at, correct as it stands", outcome: "settled" },
  { label: "Not a problem", outcome: "not_an_issue" },
  { label: "Asked someone", outcome: "asked" },
]

/** Why the finding is being asked, in one short line. Keyed on code so the
 *  wording is not buried in the server's message. */
const WHY: Record<string, string> = {
  configured_member_missing_from_export:
    "A union member with no hours is usually a missed punch, not a week off — and an unpaid week is the one mistake that cannot wait.",
  zero_hours_with_pay:
    "Pay with no hours behind it means the hours did not land, so the dues calculated from them are wrong too.",
  in_export_not_configured:
    "Somebody is on the hours file who is not on the roster, so nothing can be worked out for them until you say who they are.",
  missing_rate:
    "Without a rate there is no dues wage, so this person's dues cannot be calculated at all.",
  ot_rate_not_one_and_a_half:
    "The overtime rate on file is not 1.5x the regular one. That is allowed, but it changes the dues wage, so it is worth a look.",
  findings_unavailable:
    "The stored dues below are unaffected — only the re-run failed.",
}

/** `40.0000` -> `40`, `7.5000` -> `7.5`. Display only; the stored value and
 *  everything posted back keep every decimal the column carries. */
function trimHours(v: string): string {
  if (!/^-?\d+(\.\d+)?$/.test(v)) return v
  return String(Number(v))
}

const PAY_TYPES = ["REG", "OT1", "PTO", "Sick"] as const


export function WeeklyPayrollCore({
  readOnly,
  scope,
}: {
  focusId: string
  config: unknown
  readOnly: boolean
  scope: Record<string, unknown>
}) {
  // ⚠️ **SCOPE FIRST, THEN THE URL, AND THE FALLBACK IS LOAD-BEARING.**
  //
  // A Focus normally carries its scope in a focus SESSION. A payroll-limited
  // user cannot create one: `/focus` is an unbuilt composed surface, so the
  // area guard refuses `openFocusSession` with a 403 and the context falls
  // back to the registry default — which has no params. The console says
  // "continuing with registry default" and the Focus opens scoped to nothing.
  //
  // So the week is read from the URL when the session could not supply it.
  // Without this the one user the Focus exists for always sees "No week
  // chosen". Found by walking the page as her.
  /**
   * ⚠️ **A WEEK DESCRIPTOR, NOT ONLY AN ID.** The Focus used to open on a
   * `week_id` alone — and that row is created BY the upload whose card lives
   * in this Focus. So a tenant with nothing uploaded could not reach the one
   * screen that would let them upload.
   *
   * `week_end` is the alternative key: a date the calendar can produce before
   * any row exists. When it is supplied and no row is found, the Focus opens
   * on the DESCRIPTOR with the upload card as step 1, and the upload creates
   * the row.
   */
  /** The descriptor for a week with no row yet. `false` = could not be read. */
  const [pending, setPending] = useState<CurrentWeek | null | false>(null)
  /** Set once the upload creates the row, so the Focus switches to the real
   *  week without a reload. */
  const [resolvedId, setResolvedId] = useState<string | null>(null)
  /** ⚠️ **A URL, NOT A SECOND PANE.** The vacation pay Focus is a Focus — it
   *  has its own two entrances (this one and the note line) and its own
   *  read-only answer from the dispatcher. Rendering it inside a pane would
   *  give it neither. */
  const navigate = useNavigate()
  /** ⚠️ **WHETHER THE LAST MESSAGE IS GOOD NEWS, CARRIED WITH IT.** The upload
   *  reports through the same slot as every failure, and that slot is styled
   *  `text-status-error` — so the first successful Employee Hours upload
   *  rendered "Week 44 loaded: 25 people, 708.61 hours." IN RED. A success in
   *  error colour is a sentence that contradicts itself, and the reader
   *  believes the colour.
   *
   *  Defaults to false, so every existing `setError` path keeps reporting as
   *  a failure; only a caller that KNOWS it succeeded says so. */
  const [noticeOk, setNoticeOk] = useState(false)
  /**
   * ⚠️ **THE WEEK CALCULATES ITSELF NOW, SO THE SCREEN HAS TO SAY SO.**
   * James, 2026-12-19: *"While it runs the Focus says so; if it fails it says
   * what failed."* Before this there was no calculate step on any screen at
   * all — week 44 sat `imported` on production with dues of $0.00 and nothing
   * anywhere explaining that a step was missing, because the step had no
   * entrance.
   *
   * `null` = nothing has recalculated in this session, which is the normal
   * state on open and says nothing.
   */
  const [recalc, setRecalc] = useState<Recalculated | null>(null)
  const [recalculating, setRecalculating] = useState(false)
  /** §2: somebody asked to replace this week's hours. */
  const [replacing, setReplacing] = useState(false)

  /**
   * ⚠️ **THE QUERY STRING IS A DEPENDENCY, AND LEAVING IT OUT MADE THE WEEK
   * SWITCHER DO NOTHING.** These read `window.location.search`, which React
   * cannot see change. Keyed only on `scope`, they returned the FIRST week
   * for the life of the mount — so pressing Previous rewrote the URL and the
   * Focus went on rendering the week it opened with. Caught by the walk on
   * 2026-12-18: ten presses, and the header read week 50 every time.
   *
   * ⚠️ The URL assertion did not catch it either, because Opas opens this
   * Focus WITH a `week_end` already — so "wait for a URL containing
   * `week_end=`" was satisfied before the first click. Only reading the week
   * number back off the header showed it.
   */
  const { search } = useLocation()

  const weekEnd = useMemo(() => {
    if (typeof scope.week_end === "string" && scope.week_end) return scope.week_end
    return new URLSearchParams(search || window.location.search).get("week_end")
  }, [scope.week_end, search])

  const weekId = useMemo(() => {
    if (resolvedId) return resolvedId
    if (typeof scope.week_id === "string" && scope.week_id) return scope.week_id
    if (typeof window === "undefined") return null
    return new URLSearchParams(search || window.location.search).get("week_id")
  }, [scope.week_id, resolvedId, search])

  /**
   * ⚠️ **CLEARED WHEN THE URL MOVES TO ANOTHER WEEK, AND THIS IS A MECHANISM
   * RATHER THAN A COMMENT.** `resolvedId` is set by an upload so the Focus
   * can switch to the row it just created without a reload. Left standing
   * across a week change it would pin the Focus to the old week's id while
   * `weekEnd` said otherwise — the switcher would move the URL and the page
   * would not follow, which is the defect the walk had just found in its
   * other half. A first draft of this said so in a comment above the memo and
   * implemented nothing; CLAUDE.md §11 is explicit that a stated reason gets
   * checked LESS than an unstated one.
   */
  useEffect(() => {
    setResolvedId(null)
  }, [search])

  /**
   * Every week this tenant can open. Fetched HERE rather than in the picker
   * because two surfaces need it to answer two different questions: the
   * picker needs the list, and the sentence below needs to know whether a
   * week of hours has EVER been uploaded. Two fetches would be two answers
   * that can disagree.
   *
   * ⚠️ `null` = not read yet, `false` = could not be read. The sentence
   * must not claim "nothing has ever been uploaded" from a failed read.
   */
  const [weeks, setWeeks] = useState<WeekIndexRow[] | null | false>(null)

  useEffect(() => {
    let alive = true
    listWeekIndex()
      .then((w) => { if (alive) setWeeks(w) })
      .catch(() => { if (alive) setWeeks(false) })
    return () => { alive = false }
  }, [])

  /**
   * ⚠️ **"NO HOURS FOR THIS WEEK" AND "NO HOURS, EVER" READ THE SAME AND ARE
   * NOT.** Production, 2026-12-18: a tenant with a year of register history —
   * 1,415 checks — opened week 44 and read "No hours for week 44 yet". Which
   * was true, and which read as loss: James's first reading was that a week
   * he had uploaded was missing, and his second that the data had been
   * deleted. It had never been uploaded. The register and the Employee Hours
   * export are different files doing different things, and the screen was
   * not saying which one it wanted.
   *
   * A week row is created BY the hours upload, so "no rows at all" is exactly
   * "no week has ever been uploaded".
   *
   * ⚠️ Undefined while the list is unread, so the sentence falls back to the
   * per-week wording rather than asserting a history nobody has looked at.
   */
  const neverUploaded =
    weeks === null || weeks === false
      ? undefined
      : weeks.every((w) => w.week_id === null)

  const [focus, setFocus] = useState<WeekFocus | null | false>(null)
  const [dues, setDues] = useState<UnionDuesPane | null | false>(null)
  const [panes, setPanes] = useState<PayrollPaneSpec[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  /**
   * Run a write that recalculates, and report what the recompute did.
   *
   * ⚠️ **ONE WRAPPER, BECAUSE FIVE CALL SITES WOULD BE FIVE CHANCES TO
   * FORGET.** Every write that can change the figures now returns a
   * `recalculated` block; a site that dropped it would leave the screen
   * silently one answer behind, which is the exact state this whole change
   * exists to end.
   */
  const withRecalc = useCallback(
    async <T,>(run: () => Promise<T>): Promise<T> => {
      setRecalculating(true)
      setRecalc(null)
      try {
        const out = await run()
        const said = (out as { recalculated?: Recalculated } | null)?.recalculated
        // ⚠️ Absent means the endpoint does not recalculate — say nothing
        // rather than claim it did.
        setRecalc(said ?? null)
        return out
      } finally {
        setRecalculating(false)
      }
    },
    [],
  )

  const reload = useCallback(async () => {
    // ⚠️ NO ID BUT A WEEK END: ask the server which week that is and whether
    // it has a row yet. `exists === false` is the pre-upload state and is not
    // an error — it is the state the upload card exists for.
    if (!weekId) {
      if (!weekEnd) return
      try {
        // ⚠️ THE WEEK THE CALLER ASKED FOR, not the week it is today.
                const cur = await getCurrentWeek(weekEnd)
        setPending(cur)
        if (cur.week_id) setResolvedId(cur.week_id)
      } catch {
        setPending(false)
      }
      return
    }
    try {
      const [f, d] = await Promise.all([
        getWeekFocus(weekId),
        getUnionDuesPane(weekId).catch(() => null),
      ])
      setFocus(f)
      setDues(d ?? false)
    } catch {
      setFocus(false)
    }
  }, [weekId, weekEnd])

  useEffect(() => {
    void reload()
  }, [reload])

  const closePane = useCallback((key: string) => {
    setPanes((p) => p.filter((q) => q.key !== key))
  }, [])

  const openPane = useCallback((spec: PayrollPaneSpec) => {
    setPanes((p) => (p.some((q) => q.key === spec.key) ? p : [...p, spec]))
  }, [])

  // ⚠️ **THESE THREE LIVE ABOVE THE EARLY RETURNS, AND THAT IS NOT
  // STYLE.** The component returns early for four states — no week id,
  // no week chosen, still loading, failed to load — so a hook declared
  // below them runs on some renders and not others. React counts hooks
  // by position: *"Rendered more hooks than during the previous render"*,
  // which is how this was found, and the Focus rendered NOTHING.
  /**
   * Which open question is on screen.
   *
   * ⚠️ **AN INDEX, NOT "THE FIRST UNANSWERED ONE".** The screen used to show
   * `open[0]`, which cannot go BACK: answering question 2 made question 3 the
   * first open one and there was no way to return to 2 and change the answer.
   * James asked for Back, and Back needs somewhere to go back to.
   *
   * ⚠️ **AND "LEAVE FOR NOW" IS NOT AN ANSWER.** Moving past a question
   * records nothing. Recording `asked` to get to the next one would put a
   * decision in the week's history that nobody made — and `asked` means
   * somebody was asked, which would then be false in writing.
   */
  const [qAt, setQAt] = useState(0)
  /**
   * Which step is on screen.
   *
   * ⚠️ **`null` UNTIL THE WEEK HAS LOADED, so the opening step is chosen from
   * real figures rather than from an empty Focus.** Defaulting to "files"
   * and correcting later made the Focus flash Files and jump, which reads as
   * a bug even when it lands in the right place.
   */
  const [step, setStep] = useState<StepId | null>(null)
  /**
   * The step this week OPENED on, decided once.
   *
   * ⚠️ **FOUND BY THE WALK, NOT BY A TEST.** Deriving the landing step on
   * every render means it changes when the week changes underneath it:
   * answering the LAST question emptied the open list, `openingStep` then
   * said "checks", and the Focus jumped out of Questions on its own — taking
   * the answered-findings list she had just written off the screen.
   * `payroll-week44-walkthrough` failed on exactly that, 2026-12-23.
   *
   * So the opening step is a decision made once per week, and after that the
   * only thing that moves her is her own click.
   */
  const landedRef = useRef<StepId | null>(null)
  // ⚠️ Reset when the WEEK changes, not when its contents do. Answering a
  // question must not move her; opening week 45 should.
  useEffect(() => {
    setStep(null); setQAt(0); landedRef.current = null
  }, [weekId])


  // ⚠️ **A WEEK WITH NO ROW YET — STEP 1 IS THE UPLOAD, AND IT CREATES THE
  // ROW.** This branch is the path that did not exist on 2026-11-17: with the
  // switch on, a register loaded and a roster reconciled, Susan still could
  // not upload hours, because the card was inside a Focus that needed the row
  // the upload makes.
  if (!weekId && weekEnd) {
    if (pending === null) {
      return <Shell><p className="text-body-sm text-content-muted">Working out which week this is…</p></Shell>
    }
    if (pending === false) {
      return (
        <Shell>
          <p className="text-body-sm text-status-error" data-testid="week-unresolved">
            This week could not be read from the server, so nothing is shown
            rather than a week that might be the wrong one. Nothing has been
            changed by opening this.
          </p>
        </Shell>
      )
    }
    return (
      <Shell>
        <div data-testid="pending-week" className="space-y-4">
          <div>
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="text-h4 text-content-strong">
                Week {pending.week_number}
              </h2>
              {/* ⚠️ **HERE TOO, AND THIS IS THE CASE THAT STRANDED PEOPLE.**
                  A week with no hours is exactly where somebody lands on a
                  Monday, and without this they could step nowhere from it. */}
              <div className="relative">
                <WeekSwitcher
                  weekEndDate={pending.week_end_date}
                  weekNumber={pending.week_number}
                  weeks={weeks}
                  onGo={(href) => navigate(href)}
                />
              </div>
            </div>
            <p className="mt-1 text-caption text-content-muted">
              {pending.week_start_date} to {pending.week_end_date} · checks
              dated {pending.check_date} · Payentry needs it by{" "}
              {new Date(pending.cutoff_at).toLocaleString(undefined, {
                weekday: "long", hour: "numeric", minute: "2-digit",
              })}
            </p>
            {/* The deadline is an ASSUMED rule. A screen that states one
                should be able to say who said so. */}
            <p className="mt-1 text-caption text-content-subtle">
              Cutoff is {pending.cutoff_provenance.status}, not confirmed.
            </p>
          </div>
          <p className="text-body text-content-base" data-testid="no-hours-sentence">
            {neverUploaded
              ? "No weekly hours have been uploaded yet. Upload this week's "
                + "Employee Hours from Payentry to start."
              : `No hours for week ${pending.week_number} yet. Upload the `
                + "Employee Hours export and the week is created from it."}
          </p>
          <UploadCard
            onRecalculated={setRecalc}
            weekNumber={pending.week_number}
            weekEndDate={pending.week_end_date}
            readOnly={readOnly}
            busy={busy}
            setBusy={setBusy}
            onDone={async (msg, ok) => {
              setError(msg)
              setNoticeOk(Boolean(ok))
              // The upload created the row; pick it up without a reload.
              try {
                // ⚠️ THE WEEK THE CALLER ASKED FOR, not the week it is today.
                const cur = await getCurrentWeek(weekEnd)
                if (cur.week_id) setResolvedId(cur.week_id)
                else setPending(cur)
              } catch {
                /* the message above already says what happened */
              }
            }}
          />
          {/* ⚠️ The upload's own words render HERE too. `setError` is read at
              the bottom of the main branch, which this state never reaches —
              so without this the upload would report into a message nobody
              could see, including a refusal. */}
          {error ? (
            <p
              data-testid="focus-error"
              data-ok={noticeOk ? "yes" : "no"}
              className={`text-body-sm ${noticeOk ? "text-content-base" : "text-status-error"}`}
            >
              {error}
            </p>
          ) : null}
        </div>
      </Shell>
    )
  }

  if (!weekId) {
    return (
      <Shell>
        <p className="text-body-sm text-content-muted">
          No week chosen. Open this from the week&rsquo;s line on your home
          note, which carries the week with it.
        </p>
      </Shell>
    )
  }
  if (focus === null) {
    return (
      <Shell>
        <p className="text-body-sm text-content-muted">Loading the week…</p>
      </Shell>
    )
  }
  if (focus === false) {
    return (
      <Shell>
        <p className="text-body-sm text-status-error">
          This week could not be loaded. Nothing has been changed. If payroll
          data is switched off for this company, that is what this looks like.
        </p>
      </Shell>
    )
  }

  // ⚠️ **TWO DIFFERENT FACTS, AND THEY WERE ONE VARIABLE CALLED `hasHours`.**
  // Found in the week-44 dress rehearsal: the Focus header read "Week 44 ·
  // imported" with 708.61 hours loaded, and directly beneath it the card said
  // **"No hours for week 44 yet."** It was testing whether DUES had been
  // calculated — and nobody had a pay rate, so there were no dues rows and the
  // screen asserted something false about the hours.
  //
  // The week's STATUS is what knows whether hours arrived; `imported` and
  // everything after it mean they did.
  const hoursLoaded = focus.status !== "awaiting_hours"
  const hasDues = dues !== false && dues !== null && dues.members.length > 0
  const hasHours = hoursLoaded || hasDues

  /**
   * What the header chip says, in the week's own terms.
   *
   * ⚠️ **"$0.00" AND "NOT CALCULATED" ARE DIFFERENT FACTS**, and the chip
   * used to tell them apart by whether there were dues ROWS — so a calculated
   * week where nobody happened to owe anything read "not calculated".
   * `calculated_at` is the fact; dues rows are a consequence of it.
   *
   * ⚠️ **AND "CALCULATING" IS A REAL STATE WITH A REAL CAUSE.** James,
   * 2026-12-22: *"The header chip reflects the real state (not calculated /
   * calculating / dues $X)."* It is true while a write that recalculates is
   * in flight — answering a question, correcting hours — which is exactly
   * when somebody is watching the figure to see whether it moved.
   */
  const duesChip = recalculating
    ? "calculating…"
    : hasDues && focus.dues.total
      ? `$${focus.dues.total}`
      // ⚠️ Read from the week, not from the absence of rows.
      : focus.calculated_at
        ? "$0.00"
        : hoursLoaded
          ? "not calculated"
          : ""
  /**
   * ⚠️ **AN APPROVED WEEK IS LOCKED EVEN FOR SOMEBODY WHO MAY APPROVE.**
   * `readOnly` is the Focus layer's answer and is about PERMISSION — whether
   * this reader holds `payroll.approve`. It says nothing about the week, so
   * Susan, who holds it, could open an approved week from the picker and
   * answer a finding on pay that went out a month ago.
   *
   * ⚠️ **PRINTING IS NOT A WRITE AND STAYS.** James, 2026-12-18: "an approved
   * past week opens read-only but can still print its reports. Susan needs to
   * reprint old weeks when the union asks." The print buttons live inside the
   * sheets and are not gated on this; what `locked` removes is answering,
   * uploading, correcting and marking sent.
   *
   * ⚠️ The server is not relying on this. `import_week` and `calculate_week`
   * already refuse an approved week in terms — this stops the page OFFERING
   * what the server would refuse, which is a different job.
   */
  const locked = readOnly || focus.status === "approved"
  const decided = new Set(focus.decisions.map((d) => d.finding_key))
  const open = focus.findings.filter((f) => !decided.has(f.key))

  // ⚠️ Clamped rather than reset. Answering the last question shortens the
  // list under the cursor; snapping to 0 would throw her back to the start of
  // a list she has just worked through.
  const at = open.length === 0 ? 0 : Math.min(qAt, open.length - 1)
  const current = open[at] ?? null

  // ⚠️ Decided on the first render that has real figures, then frozen.
  if (landedRef.current === null) {
    landedRef.current = openingStep({ hasHours, openQuestions: open.length })
  }
  const landed = step ?? landedRef.current

  return (
    <Shell>
      <div className="relative flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto pr-1">
        <header className="flex flex-wrap items-baseline justify-between gap-3">
          <div>
            <p className="text-micro uppercase tracking-wider text-content-muted">
              Weekly payroll
            </p>
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="text-h2 text-content-strong">
                Week {focus.week_number}
              </h2>
              {/* ⚠️ **THE SECOND ENTRANCE THIS FOCUS DID NOT HAVE.** Until
                  2026-12-18 the only way in was whichever week it happened to
                  be today, so every past week was unreachable the moment it
                  stopped being current. */}
              <div className="relative">
                <WeekSwitcher
                  weekEndDate={focus.week_end_date}
                  weekNumber={focus.week_number}
                  weeks={weeks}
                  onGo={(href) => navigate(href)}
                />
              </div>
            </div>
            <p className="text-caption text-content-muted">
              week ending {focus.week_end_date} · checks dated{" "}
              {focus.check_date} · {focus.status}
            </p>
            {/* ⚠️ **SAID, NOT JUST ENFORCED.** Controls that quietly stop
                being there read as a broken page. This is the one state a
                reader arrives in by stepping BACKWARD through the picker, so
                it has to explain itself without being asked. */}
            {/* ⚠️ **PLAIN WORDS, AND THREE DIFFERENT ONES.** Running, done,
                and failed are three states and a single spinner says only the
                first. A failure names what failed; the write that prompted it
                has already happened and is not undone. */}
            {recalculating ? (
              <p className="mt-1 text-caption text-content-muted"
                 data-testid="week-recalculating">
                Working out the week&rsquo;s figures…
              </p>
            ) : recalc?.failed_because ? (
              <p className="mt-1 text-caption text-status-error"
                 data-testid="week-recalc-failed">
                What you entered was saved, but the week&rsquo;s figures could
                not be worked out: {recalc.failed_because}
              </p>
            ) : recalc?.skipped_because ? (
              <p className="mt-1 text-caption text-content-muted"
                 data-testid="week-recalc-skipped">
                Figures unchanged — {recalc.skipped_because}.
              </p>
            ) : recalc?.ran ? (
              <p className="mt-1 text-caption text-content-muted"
                 data-testid="week-recalc-done">
                Figures worked out for {recalc.members}{" "}
                {recalc.members === 1 ? "person" : "people"}.
              </p>
            ) : null}
            {focus.status === "approved" && !readOnly ? (
              <p className="mt-1 text-caption text-content-muted"
                 data-testid="week-approved-lock">
                Approved{focus.approved_at
                  ? ` on ${focus.approved_at.slice(0, 10)}`
                  : ""} — open for reading. The reports can still be printed.
              </p>
            ) : null}
          </div>
          <button
            type="button"
            data-testid="open-dues-pane"
            className="rounded-lg border border-border-subtle bg-surface-elevated px-3 py-1.5 text-body-sm text-content-strong hover:border-border-strong"
            onClick={() =>
              openPane({
                key: "union-dues",
                // ⚠️ **THE PANE HOLDS TWO SHEETS, SO ITS TITLE NAMES
                // NEITHER.** It used to read "Week 44 dues · 12 of 12 paying
                // · 7 of 19 owe none", and the input sheet — which is not a
                // dues report — sat underneath it with that as the only
                // heading above it. Each sheet now carries its own; the
                // population moves to the dues sheet, whose fact it is.
                title: `Week ${focus.week_number} payroll`,
                subtitle: "dues and the input sheet, for paper",
                body: (
                  <UnionDuesPaneBody
                    weekId={weekId}
                    canMarkSent={!locked}
                    // ⚠️ Both numbers. "11 of 12 paying" says nothing about
                    // the seven people on the week who owe none — and a dues
                    // figure whose population is invisible is exactly how six
                    // non-members stayed in it.
                    population={
                      focus.dues.no_dues.length > 0
                        ? `${focus.dues.no_dues.length} of ${focus.dues.on_the_week} owe none`
                        : undefined
                    }
                  />
                ),
              })
            }
          >
            {/* ⚠️ "$0.00" AND "NOT CALCULATED" ARE DIFFERENT FACTS. The
                rehearsal showed "Union dues · $0.00" on a week with 708.61
                hours where nobody had a pay rate — which reads as "they owe
                nothing" and meant "this could not be worked out". */}
            <span data-testid="dues-chip">
              Union dues{duesChip ? ` · ${duesChip}` : ""}
            </span>
          </button>
        </header>

        {error ? (
          <p
            data-testid="focus-error"
            data-ok={noticeOk ? "yes" : "no"}
            className={`text-body-sm ${noticeOk ? "text-content-base" : "text-status-error"}`}
          >
            {error}
          </p>
        ) : null}

        {/* ⚠️ **THREE STEPS, NOT ONE SCROLL.** James, 2026-12-22, reading
            week 44 in production: the files card was right and *"the rest of
            the screen is the old page."* The question that mattered sat
            between a table and a form with no more weight than either. */}
        <WeekSteps
          active={landed}
          onPick={setStep}
          steps={[
            {
              id: "files",
              label: "Files",
              note: focus.week_files?.missing?.length ? "hours not loaded" : undefined,
              wants: Boolean(focus.week_files?.missing?.length),
            },
            {
              id: "questions",
              label: "Questions",
              // ⚠️ The count IS the signal — a noun phrase, not a badge.
              note:
                open.length > 0
                  ? `${open.length} to answer`
                  : focus.findings.length > 0
                    ? "all answered"
                    : "none",
              wants: open.length > 0,
            },
            { id: "checks", label: "Checks and approve" },
          ]}
        >
        {landed === "files" ? (
          <>
            {/* ── 1. the week's own files ──────────────────────────────────── */}
            {/* ⚠️ **§2 OF THE FOCUS: THE WEEK'S FILES LIVE IN THE WEEK.** Before
                this, the upload card appeared ONLY while the week was empty — so
                an imported week that needed its hours re-read had no door, and
                the setup page (which takes the year REGISTER) had a wide one. On
                2026-12-21 a 262-page register went in there, reported success,
                and changed nothing about week 44. */}
            <WeekFilesStep
              focus={focus}
              readOnly={locked}
              onReplace={() => setReplacing(true)}
            />

            {/* ⚠️ The card is shown when there are no hours yet, OR when somebody
                asked to replace them. `replacing` is reset by `reload()` below,
                so a completed upload closes it rather than leaving it open over
                the result it just produced. */}
            {!hasHours || replacing ? (
              <UploadCard
                onRecalculated={setRecalc}
                weekNumber={focus.week_number}
                weekEndDate={focus.week_end_date}
                readOnly={locked}
                busy={busy}
                onDone={async (msg, ok) => {
                  setError(msg)
                  setNoticeOk(Boolean(ok))
                  // ⚠️ Closed on SUCCESS only. A refused upload must leave the
                  // card open over its own error, or the message lands on a
                  // screen with nothing to act on.
                  if (ok) setReplacing(false)
                  await reload()
                }}
                setBusy={setBusy}
              />
            ) : null}

          </>
        ) : null}

        {landed === "questions" ? (
          <>
            {/* ── 2. what Opas flagged, one at a time ─────────────────────── */}
            <section aria-label="What Opas flagged" data-testid="findings">
              {/* ⚠️ **ONE LINE INSTEAD OF SIX QUESTIONS NOBODY CAN ANSWER.** The
                  rule behind the missing-member finding is `is_union_member AND
                  active`, and every production roster row has `payroll_status =
                  NULL` — so six people not paid since spring each produced a
                  question about why an active member was missing from a week they
                  had no business being in. A list somebody learns to skip is how
                  Stevenson went unpaid.

                  ⚠️ Said, never silently dropped: the count and the date are both
                  here, so what is NOT being asked is on the screen. */}
              {focus.long_unpaid ? (
                <p className="mb-2 text-caption text-content-muted"
                   data-testid="long-unpaid-note">
                  {focus.long_unpaid.held_back}{" "}
                  {focus.long_unpaid.held_back === 1 ? "person" : "people"} on the
                  roster {focus.long_unpaid.held_back === 1 ? "has" : "have"} not
                  been paid since{" "}
                  {readableDate(focus.long_unpaid.newest_last_paid)} — not asked
                  about.
                </p>
              ) : null}
              <SectionHead
                title="What Opas flagged"
                right={
                  /* ⚠️ **"QUESTION 2 OF 4", NOT "4 TO ANSWER".** James,
                     2026-12-22, asked for "1 of 4" on the questions step. The
                     count alone says how much is left; the position says
                     where she IS, which is what makes Back mean something
                     and what tells her the list is finite. */
                  open.length > 0
                    ? `Question ${at + 1} of ${open.length}`
                    : focus.findings.length > 0
                      ? "all answered"
                      : undefined
                }
              />
              {current ? (
                <>
                <FindingCard
                  finding={current}
                  outcomes={focus.decision_outcomes}
                  readOnly={locked}
                  weekId={weekId}
                  onAnswered={reload}
                  onError={setError}
                  withRecalc={withRecalc}
                  openTimecard={(empId) =>
                    openPane({
                      key: `timecard-${empId}`,
                      title: `Timecard · ${empId}`,
                      subtitle: `week ${focus.week_number}`,
                      body: (
                        <TimecardPaneBody
                          weekId={weekId}
                          empId={empId}
                          corrections={focus.corrections.filter(
                            (c) => c.emp_id === empId,
                          )}
                        />
                      ),
                    })
                  }
                />
                {/* ⚠️ **NEITHER OF THESE RECORDS ANYTHING.** "Leave for now"
                    moves past a question without answering it; writing
                    `asked` to get to the next one would put a decision in the
                    week's history that nobody made, and `asked` means
                    somebody WAS asked — false, in writing, on a pay week. */}
                <div className="mt-2 flex items-center gap-2"
                     data-testid="question-nav">
                  <button
                    type="button"
                    data-testid="question-back"
                    disabled={at === 0}
                    onClick={() => setQAt((i) => Math.max(0, i - 1))}
                    className="rounded-base border border-border-subtle px-2.5
                               py-1 text-body-sm text-content-base
                               disabled:cursor-not-allowed
                               disabled:text-content-subtle
                               hover:bg-surface-raised"
                  >
                    Back
                  </button>
                  <button
                    type="button"
                    data-testid="question-leave"
                    disabled={at >= open.length - 1}
                    onClick={() =>
                      setQAt((i) => Math.min(open.length - 1, i + 1))}
                    className="rounded-base border border-border-subtle px-2.5
                               py-1 text-body-sm text-content-base
                               disabled:cursor-not-allowed
                               disabled:text-content-subtle
                               hover:bg-surface-raised"
                  >
                    Leave for now
                  </button>
                </div>
                </>
              ) : focus.findings.length === 0 ? (
                <Empty>
                  Nothing flagged on week {focus.week_number}. Opas checked the
                  hours against the register and the roster and found nothing to
                  ask about.
                </Empty>
              ) : (
                <Empty>
                  Every finding has an answer. They stay listed below so the week
                  can be read back later.
                </Empty>
              )}
              {focus.decisions.length > 0 ? (
                <ul className="mt-3 space-y-1" data-testid="answered-findings">
                  {focus.decisions.map((d) => (
                    <li
                      key={d.finding_key}
                      className="flex items-baseline justify-between gap-3 text-caption text-content-muted"
                    >
                      <span className="truncate">{d.finding_key}</span>
                      <span className="text-content-strong">
                        {focus.decision_outcomes[d.outcome] ?? d.outcome}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : null}
            </section>

          </>
        ) : null}

        {landed === "checks" ? (
          <>
            {/* ── 3. the week ─────────────────────────────────────────────── */}
            <section aria-label="The week" data-testid="the-week">
              <SectionHead title="The week" right={focus.status} />
              {dues === false || dues === null ? (
                <Empty>
                  The week&rsquo;s figures are not available yet. They appear once
                  the hours have been loaded and the week calculated.
                </Empty>
              ) : dues.members.length === 0 ? (
                /* ⚠️ **"UPLOAD THE FILE ABOVE" UNDER A FILE THAT IS CLEARLY
                   THERE.** James, 2026-12-22, reading week 44 in production. The
                   sentence was written for an empty week and never asked whether
                   the week had a file; week 44 has 170 pay lines and was being
                   told to go and get some. What "no dues rows" actually means
                   with hours present is that nobody on the week owes any — which
                   is a fact about the union, not about the upload. */
                hasHours ? (
                  <Empty>
                    Nobody on week {focus.week_number} owes dues. The people on
                    the week are in Checks.
                  </Empty>
                ) : (
                  <Empty>
                    No people on week {focus.week_number} yet. Load the Employee
                    Hours file to start the week.
                  </Empty>
                )
              ) : (
                <WeekTable
                  dues={dues}
                  onOpenMember={(empId, name) =>
                    openPane({
                      key: `member-${empId}`,
                      title: name ?? empId,
                      subtitle: `week ${focus.week_number} · union member`,
                      body: (
                        <UnionMemberPaneBody
                          weekId={weekId}
                          employeeId={empId}
                          onOpenVacation={() =>
                            openPane({
                              key: `vacation-${empId}`,
                              title: `Vacation · ${name ?? empId}`,
                              subtitle: "allowance, picks and pay",
                              body: (
                                <VacationPaneBody
                                  employeeId={empId}
                                  readOnly={locked}
                                  onOpenPay={(vid) =>
                                    navigate(
                                      `/home?focus=vacation-pay&vacation_id=${vid}`,
                                    )
                                  }
                                />
                              ),
                            })
                          }
                          onOpenTimecard={() =>
                            openPane({
                              key: `timecard-${empId}`,
                              title: `Timecard · ${name ?? empId}`,
                              subtitle: `week ${focus.week_number}`,
                              body: (
                                <TimecardPaneBody
                                  weekId={weekId}
                                  empId={empId}
                                  corrections={focus.corrections.filter(
                                    (c) => c.emp_id === empId,
                                  )}
                                />
                              ),
                            })
                          }
                        />
                      ),
                    })
                  }
                />
              )}
            </section>

            {/* ── 4. approve, then what to enter in Payentry ──────────────── */}
            <ApproveSection
              focus={focus}
              dues={dues === false ? null : dues}
              readOnly={locked}
              openFindings={open.length}
              busy={busy}
              setBusy={setBusy}
              onError={setError}
              onApproved={reload}
              navigate={navigate}
            />

            {/* ── 5. what to change in Payentry, by hand ─────────────────── */}
            <PayentryChecklist
              weekId={weekId}
              items={focus.payentry_checklist ?? []}
              readOnly={locked}
              onError={setError}
              onApplied={reload}
            />

            {/* ── 6. after Thursday ──────────────────────────────────────── */}
            <RegisterSection weekId={weekId} readOnly={locked} busy={busy}
                             setBusy={setBusy} onError={setError} />

          </>
        ) : null}
        </WeekSteps>

      </div>

      {/* ⚠️ OUTSIDE THE SCROLLING COLUMN. Inside it, a pane was positioned
          against the scroller and scrolled away with the content — opened from
          a name near the bottom of the week table it was already half off the
          top. The Focus frame does not scroll, so the panes stay where they
          were put. */}
      <PayrollPaneStack panes={panes} onClose={closePane} />
    </Shell>
  )
}


/** The core's own surface.
 *
 * ⚠️ **IT PAINTS ONE, AND THAT IS THE 4.4.2 RULE RATHER THAN A DEPARTURE
 * FROM IT.** The Focus shell is transparent on purpose — "a Focus is a mode,
 * not a modal" — and the same ruling says *each child element provides its
 * own visual weight*. This core never did: it rendered bare text onto
 * `Dialog.Backdrop`'s dimming layer.
 *
 * Measured from a real screenshot, 2026-11-21, before this surface existed:
 *
 *     1.94   "Cutoff is assumed, not confirmed."
 *     3.20   "No hours for week 47 yet. Upload the Employee Hours export…"
 *     3.55   "Week 47"
 *
 * against AA's 4.5:1. The three elements that passed in the same shot —
 * 5.18, 18.05, 19.18 — are all INSIDE `UploadCard`, which paints
 * `bg-surface-elevated`. The card was carrying the rule and the page around
 * it was not, which is as clean a demonstration of the cause as the data
 * offers.
 *
 * ⚠️ **THIS ALONE DOES NOT REACH AA.** "Cutoff is assumed, not confirmed."
 * uses `--content-subtle`, which renders 2.94:1 on the lightest surface the
 * platform has — it improves from 1.94 to 2.94 here and still fails. That
 * token is a separate, approved change to DESIGN_LANGUAGE; the two together
 * are what clear the floor. See DECISIONS 2026-11-21.
 */
function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div
      data-slot="weekly-payroll-core"
      className="relative flex h-full flex-col rounded-xl bg-surface-base px-6 py-5 text-content-base [font-variant-numeric:tabular-nums]"
    >
      {children}
    </div>
  )
}

function SectionHead({ title, right }: { title: string; right?: string }) {
  return (
    <div className="mb-2 flex items-baseline justify-between gap-3 border-b border-border-subtle pb-1">
      <h3 className="text-body font-medium text-content-strong">{title}</h3>
      {right ? (
        <span className="text-micro uppercase tracking-wider text-content-muted">
          {right}
        </span>
      ) : null}
    </div>
  )
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="py-3 text-body-sm text-content-muted">{children}</p>
}


// ── 1. the upload card ──────────────────────────────────────────────────────

function UploadCard({
  weekNumber,
  weekEndDate,
  readOnly,
  busy,
  setBusy,
  onDone,
  onRecalculated,
}: {
  weekNumber: number
  weekEndDate: string
  readOnly: boolean
  busy: boolean
  setBusy: (b: boolean) => void
  onDone: (message: string | null, ok?: boolean) => void
  /** ⚠️ **THE UPLOAD IS WHAT CREATES AND CALCULATES THE WEEK**, so it is the
   *  one write whose recompute the header most needs to report — and the
   *  first version of this change wired every OTHER write and missed this
   *  one. The walk caught it: after a real upload, `week-recalc-done` never
   *  appeared. Nothing in vitest could have, because no unit test uploads. */
  onRecalculated: (r: Recalculated | null) => void
}) {
  const hours = useRef<HTMLInputElement>(null)
  const punch = useRef<HTMLInputElement>(null)

  return (
    <section
      aria-label="Upload hours"
      data-testid="upload-card"
      className="rounded-xl border border-border-subtle bg-surface-elevated px-4 py-4"
    >
      <h3 className="text-body font-medium text-content-strong">
        No hours for week {weekNumber} yet. Upload Employee Hours
      </h3>
      <p className="mt-1 text-caption text-content-muted">
        Punch Location is optional — the week can be worked without it, and the
        timecards will say so instead of looking empty.
      </p>
      {readOnly ? (
        <p className="mt-3 text-body-sm text-content-muted">
          You can see this week but not load it. Loading hours needs{" "}
          <span className="font-mono text-caption">payroll.upload</span>.
        </p>
      ) : (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <label className="text-body-sm text-content-muted">
            Employee Hours
            <input
              ref={hours}
              type="file"
              accept="application/pdf"
              data-testid="hours-file"
              className="ml-2 text-body-sm"
            />
          </label>
          <label className="text-body-sm text-content-muted">
            Punch Location
            <input
              ref={punch}
              type="file"
              data-testid="punch-file"
              className="ml-2 text-body-sm"
            />
          </label>
          <button
            type="button"
            disabled={busy}
            data-testid="upload-hours"
            className="rounded-lg border border-border-subtle bg-surface-raised px-3 py-1.5 text-body-sm text-content-strong hover:border-border-strong disabled:opacity-50"
            onClick={async () => {
              const f = hours.current?.files?.[0]
              if (!f) {
                onDone("Choose the Employee Hours file first.")
                return
              }
              setBusy(true)
              try {
                const r = await uploadWeekHours({
                  weekNumber,
                  weekEndDate,
                  hoursFile: f,
                  punchFile: punch.current?.files?.[0] ?? null,
                })
                // ⚠️ ONE PLAIN SENTENCE, and the BLOCKING flag wins over the
                // counts. "347 rows loaded" beside an error is a success
                // message covering a failure.
                const blocking = (r.flags ?? []).find(
                  (x) => x.severity === "error",
                )
                // ⚠️ **AND IT SAYS WHAT HAPPENED TO THE PUNCH FILE.** She can
                // attach one; nothing stores it yet. A success sentence that
                // does not mention a file she attached is how somebody comes
                // to believe punches were loaded.
                // ⚠️ **THE PUNCH FILE NOW REPORTS WHAT IT DID**, and names
                // anybody it could not attach. An unresolved name is a
                // finding, not a silence: the punches are stored with nobody
                // attached and stay that way until a person confirms who they
                // are.
                const pf = r.punch_file
                const punchNote = !pf
                  ? ""
                  : pf.unattached > 0
                    ? ` ${pf.punches_stored} punches loaded; ${pf.unattached} `
                      + `could not be matched to anybody — `
                      + `${pf.findings.map((f) => f.raw_name).join(", ")}.`
                    : ` ${pf.punches_stored} punches loaded for `
                      + `${pf.people_matched} people.`
                // ⚠️ Reported before the sentence, so the header says what
                // the figures did regardless of how the upload is worded.
                onRecalculated(r.recalculated ?? null)
                onDone(
                  blocking
                    ? blocking.message
                    : `Week ${weekNumber} loaded: ${
                        r.summary?.people ?? r.summary?.rows_stored ?? "—"
                      } people, ${r.summary?.hours ?? "—"} hours.${punchNote}`,
                  // ⚠️ A BLOCKING FLAG IS STILL BAD NEWS even though the
                  // request succeeded — the severity follows the OUTCOME, not
                  // the status code.
                  !blocking,
                )
              } catch (err) {
                // ⚠️ **A FOURTH INSTANCE OF THE SAME DEFECT, FOUND BY ASKING
                // THE FILE RATHER THAN THE BUG REPORT.** The ruling named
                // three writes; "The week is unchanged" is the same unknowable
                // claim, on the upload Susan runs every Monday.
                if (!gotNoReply(err)) {
                  onDone(failureText(err))
                } else {
                  const verdict = await didWriteLand(
                    () => listWeeks(),
                    (w) => w.weeks.some((x) => x.week_number === weekNumber),
                  )
                  if (verdict === "landed") {
                    onDone(`No reply reached this page, but week ${weekNumber} IS on the server. Reload to see it; do not upload again.`)
                  } else if (verdict === "did-not-land") {
                    onDone(`No reply reached this page, and week ${weekNumber} is not on the server — it is safe to upload again.`)
                  } else {
                    onDone("No reply from the server, and the follow-up check could not reach it either. Whether the week loaded is unknown; do not upload again until it responds.")
                  }
                }
              } finally {
                setBusy(false)
              }
            }}
          >
            Upload
          </button>
        </div>
      )}
    </section>
  )
}


// ── 2. one finding at a time ────────────────────────────────────────────────

function FindingCard({
  finding,
  outcomes,
  readOnly,
  weekId,
  onAnswered,
  onError,
  openTimecard,
  withRecalc,
}: {
  finding: WeekFinding
  outcomes: Record<string, string>
  readOnly: boolean
  weekId: string
  onAnswered: () => Promise<void> | void
  onError: (m: string | null) => void
  openTimecard: (empId: string) => void
  /** ⚠️ **THREADED, NOT RE-IMPLEMENTED.** The recompute's outcome belongs on
   *  the week's header, which this card does not own. Giving the card its own
   *  copy of that state would put the sentence in two places and let them
   *  disagree about whether the figures are current. */
  withRecalc: <T,>(run: () => Promise<T>) => Promise<T>
}) {
  const answers = ANSWERS[finding.code] ?? GENERIC
  const [correcting, setCorrecting] = useState(false)

  const answer = useCallback(
    async (a: Answer) => {
      if (readOnly) return
      if (a.opensCorrection) {
        setCorrecting(true)
        return
      }
      if (!a.outcome) return
      try {
        const outcome = a.outcome
        await withRecalc(() =>
          // ⚠️ The label RECORDED is the one she read. Posting the raw
          // "{name} didn't work" would put a template in the week's history.
          postWeekDecision(weekId, finding.key, outcome,
                           withName(a.label, finding.person)))
        onError(null)
        await onAnswered()
      } catch (err) {
        if (!gotNoReply(err)) {
          // The server answered. Its words beat any sentence written here.
          onError(failureText(err))
          return
        }
        // ⚠️ NO REPLY, SO WHETHER THE ANSWER WAS RECORDED IS UNKNOWN AND WE
        // ASK THE SERVER. This used to say "Nothing has been changed", which
        // it could not know — and a re-answer on a false "nothing happened"
        // supersedes a decision that was already stored.
        const verdict = await didWriteLand(
          () => getWeekFocus(weekId),
          (f) => f.decisions.some((d) => d.finding_key === finding.key),
        )
        if (verdict === "landed") {
          onError("No reply reached this page, but the answer WAS recorded. Nothing to redo.")
          await onAnswered()
        } else if (verdict === "did-not-land") {
          onError("No reply reached this page, and the answer is not on the server — answer it again.")
        } else {
          onError("No reply from the server, and the follow-up check could not reach it either. Whether the answer was recorded is unknown; do not answer again until it responds.")
        }
      }
    },
    [readOnly, weekId, finding.key, onAnswered, onError],
  )

  // ⚠️ KEYS 1/2/3, bound while this finding is the open one. Scoped to the
  // card rather than the window so the digits stay typable in the correction
  // form below — a global handler would answer the finding while somebody was
  // entering hours into it.
  useEffect(() => {
    if (readOnly || correcting) return
    function onKey(e: KeyboardEvent) {
      const i = Number(e.key) - 1
      if (!Number.isInteger(i) || i < 0 || i >= answers.length) return
      // ⚠️ TWO GUARDS PROTECT THIS, AND NEITHER IS REDUNDANT THE WAY IT
      // FIRST LOOKS. The effect is unbound while `correcting`, and this skips
      // form fields. Break-tested both ways: removing EITHER one alone reddens
      // nothing, because the other still catches it; removing BOTH reddens
      // `the number keys stop answering while the correction form is open`.
      //
      // Kept as a pair deliberately. `correcting` covers the form; this covers
      // any other field that lands on this screen later — stage 5's match
      // notes will — and a digit answering a finding while someone types is
      // the kind of thing nobody reports, they just stop trusting the keys.
      const t = e.target as HTMLElement | null
      if (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)) return
      e.preventDefault()
      void answer(answers[i])
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [answers, answer, readOnly, correcting])

  const empId = finding.file_number ?? finding.employee_id ?? null

  return (
    <div
      data-testid={`finding-${finding.code}`}
      className="rounded-xl border border-border-subtle bg-surface-elevated px-4 py-3"
    >
      {/* ⚠️ **THE PERSON FIRST, THEN THE QUESTION.** The subject of the
          sentence was a file number; now the card opens with who it is about
          and the facts the decision needs. */}
      <QuestionPerson person={finding.person} />
      <p className="text-body text-content-strong">{finding.message}</p>
      {WHY[finding.code] ? (
        <p className="mt-1 text-caption text-content-muted">
          {WHY[finding.code]}
        </p>
      ) : null}
      {empId ? (
        <button
          type="button"
          data-testid="finding-open-timecard"
          className="mt-2 text-caption text-steel underline-offset-2 hover:underline"
          onClick={() => openTimecard(empId)}
        >
          {/* ⚠️ Was "Open 25's timecard". A file number is not a person. */}
          Open {withName("{name}", finding.person)}&rsquo;s timecard
        </button>
      ) : null}

      {/* ⚠️ **ASK IS ON EVERY FINDING, INCLUDING THE ONES WITH NO NUMBERED
          ANSWERS FOR THE ANSWERER.** James: "every finding gets an 'Ask'
          answer". What varies is what the answerer is OFFERED — a payroll
          arithmetic question reaches them as free text only, because a yard
          foreman cannot speak to an OT rate and his answer would carry his
          authority. The server decides that; this button does not. */}
      {!readOnly && (
        <AskRow
          weekId={weekId}
          finding={finding}
          why={WHY[finding.code] ?? null}
          onAsked={onAnswered}
          onError={onError}
        />
      )}

      {readOnly ? (
        <p className="mt-3 text-body-sm text-content-muted">
          Answering a finding needs{" "}
          <span className="font-mono text-caption">payroll.approve</span>.
        </p>
      ) : correcting && empId ? (
        <CorrectionForm
          weekId={weekId}
          empId={empId}
          onCancel={() => setCorrecting(false)}
          onDone={async (ok, failure) => {
            setCorrecting(false)
            if (!ok) {
              // ⚠️ The form now says WHICH of the three happened. The fallback
              // is only reached if a future caller forgets to pass one, and it
              // still does not claim nothing changed.
              onError(failure ?? "The correction did not complete. Check the week before entering it again.")
              return
            }
            // ⚠️ The correction and the ANSWER are two writes, and the answer
            // is what takes the finding off the list. Recorded as `corrected`
            // so the week reads back as "hours were corrected", not "settled".
            try {
              await withRecalc(() => postWeekDecision(
                weekId,
                finding.key,
                outcomes.corrected ? "corrected" : "settled",
                "hours entered by hand",
              ))
            } catch {
              onError(
                "The hours were saved but the finding was not marked answered.",
              )
            }
            onError(null)
            await onAnswered()
          }}
        />
      ) : (
        <ol className="mt-3 space-y-1">
          {answers.map((a, i) => (
            <li key={a.label}>
              <button
                type="button"
                data-testid={`answer-${i + 1}`}
                className="flex w-full items-center gap-2 rounded-lg border border-transparent px-2 py-1 text-left text-body-sm text-content-strong hover:border-border-subtle hover:bg-surface-raised"
                onClick={() => void answer(a)}
              >
                <kbd className="rounded border border-border-subtle bg-surface-raised px-1.5 font-mono text-micro">
                  {i + 1}
                </kbd>
                {withName(a.label, finding.person)}
              </button>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}


function CorrectionForm({
  weekId,
  empId,
  onCancel,
  onDone,
}: {
  weekId: string
  empId: string
  onCancel: () => void
  /**
   * `ok` is "the correction is ON THE SERVER", not "the request returned".
   *
   * ⚠️ **`failure` EXISTS BECAUSE A BOOLEAN CANNOT CARRY THE DIFFERENCE THAT
   * MATTERS.** This form used to catch its own error and report `false`, so a
   * server refusal and a lost reply arrived at the parent identically — and the
   * parent then said "Nothing has been changed", which is true of the first and
   * unknowable for the second. The form keeps the check because the form is
   * where the correction's identity (day, pay type) lives.
   */
  onDone: (ok: boolean, failure?: string) => void
}) {
  const [day, setDay] = useState("")
  const [payType, setPayType] = useState<string>("REG")
  const [hours, setHours] = useState("")
  const [reason, setReason] = useState("")
  const [saving, setSaving] = useState(false)

  const ready = day !== "" && hours !== "" && reason.trim() !== ""

  return (
    <div data-testid="correction-form" className="mt-3 space-y-2">
      <p className="text-caption text-content-muted">
        Hours for {empId}. This is added to what Payentry printed, so the
        arithmetic stays visible — and a reason is required because nobody can
        review an unexplained correction six weeks later.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <input
          type="date"
          aria-label="Day"
          data-testid="correction-date"
          value={day}
          onChange={(e) => setDay(e.target.value)}
          className="rounded-lg border border-border-subtle bg-surface-raised px-2 py-1 text-body-sm"
        />
        <select
          aria-label="Pay type"
          data-testid="correction-paytype"
          value={payType}
          onChange={(e) => setPayType(e.target.value)}
          className="rounded-lg border border-border-subtle bg-surface-raised px-2 py-1 text-body-sm"
        >
          {PAY_TYPES.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>
        <input
          type="text"
          inputMode="decimal"
          aria-label="Hours"
          placeholder="hours"
          data-testid="correction-hours"
          value={hours}
          onChange={(e) => setHours(e.target.value)}
          className="w-24 rounded-lg border border-border-subtle bg-surface-raised px-2 py-1 text-body-sm"
        />
      </div>
      <input
        type="text"
        aria-label="Reason"
        placeholder="why — e.g. clocked in, never out"
        data-testid="correction-reason"
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        className="w-full rounded-lg border border-border-subtle bg-surface-raised px-2 py-1 text-body-sm"
      />
      <div className="flex gap-2">
        <button
          type="button"
          disabled={!ready || saving}
          data-testid="correction-save"
          className="rounded-lg border border-border-subtle bg-surface-raised px-3 py-1.5 text-body-sm text-content-strong hover:border-border-strong disabled:opacity-50"
          onClick={async () => {
            setSaving(true)
            try {
              await postHourCorrection(weekId, {
                empId,
                workDate: day,
                payType,
                hours,
                reason,
              })
              onDone(true)
            } catch (err) {
              if (!gotNoReply(err)) {
                // The server answered. Pass its words up verbatim.
                onDone(false, failureText(err))
              } else {
                // ⚠️ No reply: ask the server whether this correction is there.
                // Matched on (employee, date, pay type) — the natural key of
                // what was just sent.
                const verdict = await didWriteLand(
                  () => getWeekFocus(weekId),
                  (f) =>
                    f.corrections.some(
                      (c) =>
                        c.emp_id === empId &&
                        c.work_date === day &&
                        c.pay_type === payType,
                    ),
                )
                if (verdict === "landed") {
                  // It IS saved, so the week may proceed to the answer.
                  onDone(true)
                } else if (verdict === "did-not-land") {
                  onDone(
                    false,
                    "No reply reached this page, and the correction is not on the server — enter it again.",
                  )
                } else {
                  onDone(
                    false,
                    "No reply from the server, and the follow-up check could not reach it either. Whether the correction saved is unknown; do not enter it again until it responds.",
                  )
                }
              }
            } finally {
              setSaving(false)
            }
          }}
        >
          Save hours
        </button>
        <button
          type="button"
          data-testid="correction-cancel"
          className="rounded-lg px-3 py-1.5 text-body-sm text-content-muted hover:text-content-strong"
          onClick={onCancel}
        >
          Cancel
        </button>
      </div>
    </div>
  )
}


// ── 3. the week ─────────────────────────────────────────────────────────────

function WeekTable({
  dues,
  onOpenMember,
}: {
  dues: UnionDuesPane
  onOpenMember: (empId: string, name: string | null) => void
}) {
  return (
    <div>
      <table className="w-full text-body-sm" data-testid="week-table">
        <thead>
          <tr className="text-micro uppercase tracking-wider text-content-muted">
            <th className="py-1 text-left font-normal">Person</th>
            <th className="py-1 text-right font-normal">Dues hours</th>
            <th className="py-1 text-right font-normal">Dues wage</th>
            <th className="py-1 text-right font-normal">Dues</th>
          </tr>
        </thead>
        <tbody>
          {dues.members.map((m) => (
            <tr key={m.employee_id} className="border-t border-border-subtle">
              <td className="py-1">
                <button
                  type="button"
                  data-testid={`week-row-${m.file_number ?? m.employee_id}`}
                  className="text-steel underline-offset-2 hover:underline"
                  onClick={() => onOpenMember(m.employee_id, m.display_name)}
                >
                  {m.display_name ?? m.file_number ?? m.employee_id}
                </button>
              </td>
              <td className="py-1 text-right">{m.dues_hours ?? "—"}</td>
              <td className="py-1 text-right">
                {m.dues_wage ? `$${m.dues_wage}` : "—"}
              </td>
              {/* The working is on hover rather than in a column: it is four
                  more numbers per row, and it is read when a figure is being
                  questioned, not while scanning the week. */}
              <td
                className="py-1 text-right"
                title={
                  m.component_a
                    ? `a ${m.component_a} (pct) · b ${m.component_b} (cap) · c ${m.component_c} (per hr)${m.binds ? ` · ${m.binds} binds` : ""}`
                    : undefined
                }
              >
                {m.dues ? `$${m.dues}` : "—"}
              </td>
            </tr>
          ))}
          <tr className="border-t border-border-subtle font-medium">
            <td className="py-1.5 text-content-strong">
              Total · {dues.members_paying} of {dues.members_total} paying
            </td>
            <td className="py-1.5 text-right">{dues.total_dues_hours ?? "—"}</td>
            <td />
            <td className="py-1.5 text-right">
              {dues.total_dues ? `$${dues.total_dues}` : "—"}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  )
}


// ── 4. approve, and what to enter in Payentry ───────────────────────────────

function ApproveSection({
  focus,
  dues,
  readOnly,
  openFindings,
  busy,
  setBusy,
  onError,
  onApproved,
  navigate,
}: {
  focus: WeekFocus
  dues: UnionDuesPane | null
  readOnly: boolean
  openFindings: number
  busy: boolean
  setBusy: (b: boolean) => void
  onError: (m: string | null) => void
  onApproved: () => Promise<void> | void
  /** ⚠️ Passed in rather than taken from the hook here: the Focus owns
   *  navigation, and a section that routed on its own would be a second
   *  place deciding where a person opens. */
  navigate: (to: string) => void
}) {
  const approved = focus.status === "approved"
  // ⚠️ **"THE WORKBOOK" IS PRE-SELECTED, AND THAT IS NOT THE SAME AS STORED.**
  // The server leaves the column NULL when nobody was asked; this is the
  // screen's default answer, sent only when Susan presses Approve. Defaulting
  // in the database instead would have written "Susan said the workbook" onto
  // every week that predates the question.
  const [duesSource, setDuesSource] = useState<DuesSource>("workbook")
  const paidWithNoHours = useMemo(
    () =>
      (dues?.members ?? []).filter(
        (m) => (m.dues_hours == null || Number(m.dues_hours) === 0) && m.dues
          && Number(m.dues) > 0,
      ),
    [dues],
  )

  const deductionList = useMemo(
    () =>
      (dues?.members ?? [])
        .filter((m) => m.dues && Number(m.dues) > 0)
        .map((m) => `${m.display_name ?? m.file_number}\t${m.dues}`),
    [dues],
  )

  return (
    <section aria-label="Approve" data-testid="approve-section">
      <SectionHead
        title={approved ? "Enter in Payentry" : "Checks before approving"}
        right={approved ? "approved" : undefined}
      />
      {!approved ? (
        <>
          <ul className="space-y-1 text-body-sm">
            <li className="flex items-baseline justify-between gap-3">
              <span className="text-content-muted">Findings still open</span>
              <span className="text-content-strong">{openFindings}</span>
            </li>
            <li className="flex items-baseline justify-between gap-3">
              <span className="text-content-muted">
                Anyone paid with no hours
              </span>
              <span
                className={
                  paidWithNoHours.length
                    ? "text-status-warning"
                    : "text-content-strong"
                }
              >
                {paidWithNoHours.length === 0
                  ? "none"
                  : paidWithNoHours
                      .map((m) => m.display_name ?? m.file_number)
                      .join(", ")}
              </span>
            </li>
            <li className="flex items-baseline justify-between gap-3">
              <span className="text-content-muted">Dues this week</span>
              <span className="text-content-strong">
                {focus.dues.total ? `$${focus.dues.total}` : "—"}
              </span>
            </li>
            {/* ⚠️ **THE POPULATION THE TOTAL IS OVER, SAID BEFORE SHE
                APPROVES.** Until 2026-12-15 the figure above covered everybody
                with hours and a rate, union or not — on week 44's real data
                that was 17 people and $264.13, of which $85.70 belonged to six
                who owe nothing. Nothing on any screen said what the total
                covered, which is why it took a register to find it. This is
                not a finding and needs no answer; it is the denominator. */}
            <li
              className="flex items-baseline justify-between gap-3"
              data-testid="owes-no-dues"
            >
              <span className="text-content-muted">
                On the week, owing no dues
              </span>
              <span className="text-content-strong">
                {focus.dues.no_dues.length === 0
                  ? "none"
                  : `${focus.dues.no_dues.length} of ${focus.dues.on_the_week} — ` +
                    [
                      ...new Map(
                        focus.dues.no_dues.map((n) => [n.reason, n.why]),
                      ).values(),
                    ].join("; ")}
              </span>
            </li>
            {/* ⚠️ **EACH NAME IS AN ENTRANCE, AND IT IS THE ONLY ONE THEY
                HAVE.** These people have no dues row, so they are absent from
                the week table — which is where every other route to a member
                pane starts. Recording a union hire as a member and setting
                his probation end is exactly what somebody needs to do to one
                of them, and until this line he could not be reached at all.
                Found by walking it: the walk clicked `week-row-14` and timed
                out, because 14 is a non-member. */}
            {focus.dues.no_dues.length > 0 ? (
              <li className="text-caption" data-testid="no-dues-names">
                {focus.dues.no_dues.map((n, i) => (
                  <span key={n.employee_id}>
                    {i > 0 ? ", " : null}
                    <button
                      type="button"
                      data-testid={`no-dues-${n.emp_id}`}
                      className="text-content-base underline decoration-border-base underline-offset-2 hover:text-content-strong"
                      /* ⚠️ **LINKS TO THE PERSON, DOES NOT OWN THE CONTROL.**
                         James, 2026-12-19. This used to open a pane carrying
                         the union control, which made the week's dues list one
                         of two places that set membership — and the only one
                         that worked, since the other needed the person to have
                         hours. One surface owns a person now; the week points
                         at it. */
                      onClick={() =>
                        navigate(`/payroll/people/${encodeURIComponent(n.employee_id)}`)
                      }
                    >
                      {n.person}
                    </button>
                  </span>
                ))}
              </li>
            ) : null}
          </ul>
          {/* ⚠️ Totals against last week are NOT shown. The Focus is scoped to
              one week and no endpoint serves the previous one's total, so the
              comparison would have to be invented here. Stated rather than
              rendered as a blank. */}
          <p className="mt-2 text-caption text-content-muted">
            The comparison against last week is not shown yet — it needs the
            previous week&rsquo;s total, which this screen is not given.
          </p>
          {/* ⚠️ **ASKED ONCE, AT THE MOMENT IT IS ANSWERABLE.** Susan knows
              what she typed into Payentry when she approves, and nowhere
              else. The answer decides whether Thursday's register comparison
              is information or a set of decisions, and the first week she
              picks Bridgeable's list a register that matches to the cent is
              the proof that Bridgeable is right. */}
          <div className="mt-3" data-testid="dues-source">
            <p className="text-body-sm text-content-base">
              Dues entered from:
            </p>
            <div className="mt-1 flex flex-wrap gap-2">
              {(
                [
                  ["workbook", "The workbook"],
                  ["bridgeable_list", "Bridgeable\u2019s list"],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  disabled={readOnly || busy}
                  aria-pressed={duesSource === id}
                  data-testid={`dues-source-${id}`}
                  className={
                    "rounded-lg border px-2.5 py-1 text-caption disabled:opacity-50 " +
                    (duesSource === id
                      ? "border-accent bg-accent-subtle text-content-strong"
                      : "border-border-subtle bg-surface-base text-content-muted hover:border-border-strong")
                  }
                  onClick={() => setDuesSource(id)}
                >
                  {label}
                </button>
              ))}
            </div>
            <p className="mt-1 text-caption text-content-muted">
              {duesSource === "workbook"
                ? "Payentry deducted the figures typed from the workbook, so Thursday\u2019s differences are expected."
                : "Payentry deducted the list you approved here, so Thursday\u2019s register should match to the cent."}
            </p>
          </div>
          {readOnly ? (
            <p className="mt-3 text-body-sm text-content-muted">
              Approving needs{" "}
              <span className="font-mono text-caption">payroll.approve</span>.
            </p>
          ) : (
            <button
              type="button"
              disabled={busy}
              data-testid="approve-week"
              className="mt-3 rounded-lg border border-border-subtle bg-surface-raised px-3 py-1.5 text-body-sm text-content-strong hover:border-border-strong disabled:opacity-50"
              onClick={async () => {
                setBusy(true)
                try {
                  await approveWeek(focus.week_id, duesSource)
                  onError(null)
                  await onApproved()
                } catch {
                  onError(
                    "The week was not approved. If it is not calculated yet, that is why.",
                  )
                } finally {
                  setBusy(false)
                }
              }}
            >
              Approve week {focus.week_number}
            </button>
          )}
        </>
      ) : (
        <>
          {deductionList.length === 0 ? (
            <Empty>
              Nobody has dues on this week, so there is nothing to enter in
              Payentry.
            </Empty>
          ) : (
            <>
              <ul
                data-testid="deduction-list"
                className="space-y-1 text-body-sm"
              >
                {deductionList.map((row) => {
                  const [name, amount] = row.split("\t")
                  return (
                    <li
                      key={row}
                      className="flex items-baseline justify-between gap-3"
                    >
                      <span className="text-content-strong">{name}</span>
                      <span>${amount}</span>
                    </li>
                  )
                })}
              </ul>
              <button
                type="button"
                data-testid="copy-deductions"
                className="mt-2 rounded-lg border border-border-subtle bg-surface-elevated px-3 py-1.5 text-body-sm text-content-strong hover:border-border-strong"
                onClick={() => {
                  void navigator.clipboard?.writeText(deductionList.join("\n"))
                }}
              >
                Copy all {deductionList.length}
              </button>
            </>
          )}
          {focus.corrections.length > 0 ? (
            <div className="mt-4">
              <SectionHead title="Hour corrections to enter" />
              <ul className="space-y-1 text-body-sm" data-testid="corrections-to-enter">
                {focus.corrections.map((c, i) => (
                  <li
                    key={i}
                    className="flex items-baseline justify-between gap-3"
                  >
                    <span className="text-content-strong">
                      {c.emp_id} · {c.work_date} · {c.pay_type}
                    </span>
                    <span className="text-right">
                      {/* ⚠️ Trimmed. The server sends HOURS at 4 decimals
                          because the column is Numeric(10,4); rendering it raw
                          put "40.0000" on the one list Susan retypes into
                          Payentry. */}
                      {trimHours(c.hours)}{" "}
                      <span className="text-content-muted">({c.reason})</span>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </>
      )}
    </section>
  )
}


// ── 5. after Thursday ───────────────────────────────────────────────────────

/**
 * "Enter in Payentry" — the clock-outs Susan changes by hand.
 *
 * James, 2026-12-14: *"Susan's Payentry list was always meant to say 'change
 * these clock-outs', because that's what she does by hand today."* The
 * structure and wording are the prototype's `payentryList` card: a header
 * counting done-of-total, a tickable line per change naming where in Payentry
 * it is made, and a closing line promising the check rather than showing
 * figures.
 *
 * ⚠️ **ONE LINE PER CHANGE, NOT PER PERSON.** The prototype's own line reads
 * "Six clock-outs Tue Oct 27 → 3:30 (Ames, Price, Ruiz, Webb, Grant, Hale)" —
 * one tick for one visit to one timecard screen, because that is one piece of
 * work. The grouping is the server's; `people` carries the per-person detail.
 *
 * ⚠️ **THE EXPECTATION IS NOT ON THIS CARD, AND THAT IS THE PROTOTYPE'S
 * CHOICE.** An outstanding or matching line carries no figures; the closing
 * line promises Susan will only hear about it if something does not match. A
 * `differs` line says what happened, because that is the one to look at. The
 * per-person expectation is on the finding card, where she reads it before she
 * presses.
 *
 * ⚠️ **THE TICK IS NOT THE CHECK.** Ticking records that she entered it;
 * whether Payentry printed what the rule expected is a separate fact from the
 * next Employee Hours file. A ticked line can still differ.
 */
function PayentryChecklist({
  weekId,
  items,
  readOnly,
  onError,
  onApplied,
}: {
  weekId: string
  items: PayentryChecklistItem[]
  readOnly: boolean
  onError: (m: string | null) => void
  /** Reloads the Focus after a proposal is recorded, so the finding and the
   *  line both reflect the correction rather than only the line. */
  onApplied: () => Promise<void> | void
}) {
  const [list, setList] = useState<PayentryChecklistItem[]>(items)
  const [busyTick, setBusyTick] = useState<string | null>(null)

  // ⚠️ The server's list wins whenever the Focus reloads. Local state exists
  // only so a tick lands without a full reload; it is never the source.
  useEffect(() => setList(items), [items])

  const [busyApply, setBusyApply] = useState<string | null>(null)

  const done = list.filter((i) => i.ticked).length
  const differs = list.filter((i) => i.state === "differs")

  /** ⚠️ A proposed REG→OT move has NO change ids — it is not a punch change —
   *  so `ids.join(",")` is `""` for every one of them and two would collide. */
  function itemKey(i: PayentryChecklistItem): string {
    return i.ids.length ? i.ids.join(",") : `${i.kind}:${(i.people as string[])[0]}`
  }

  /** Apply a proposed weekly-overtime move: two corrections, REG down and OT
   *  up, each carrying the rule's own reason.
   *
   * ⚠️ **TWO POSTS, NOT ONE.** `payroll_hour_corrections` is per pay type and
   *  a move is a pair of deltas. Posting only the OT would add hours to the
   *  week rather than moving them. */
  async function applyMove(item: PayentryChecklistItem) {
    const p = item.proposal
    if (!p || !p.on_date) return
    const empId = (item.people as string[])[0]
    setBusyApply(itemKey(item))
    try {
      await postHourCorrection(weekId, {
        empId, workDate: p.on_date, payType: p.from_pay_type,
        hours: `-${p.move_hours}`, reason: p.reason,
      })
      await postHourCorrection(weekId, {
        empId, workDate: p.on_date, payType: p.to_pay_type,
        hours: p.move_hours, reason: p.reason,
      })
      onError(null)
      await onApplied()
    } catch (e) {
      onError(failureText(e))
    } finally {
      setBusyApply(null)
    }
  }

  async function toggle(item: PayentryChecklistItem) {
    setBusyTick(item.ids.join(","))
    try {
      const r = await postPayentryTick(weekId, item.ids, !item.ticked)
      setList(r.payentry_checklist)
      onError(null)
    } catch (e) {
      onError(failureText(e))
    } finally {
      setBusyTick(null)
    }
  }

  return (
    <section data-testid="payentry-checklist">
      <SectionHead
        title="Enter in Payentry"
        right={list.length === 0 ? undefined : `${done} of ${list.length}`}
      />
      {list.length === 0 ? (
        /* ⚠️ Said, not blank. "Nothing to change" and "the list failed to
           load" render the same otherwise — and the failure case arrives as a
           `cannot_tell` row rather than as an empty list for the same reason. */
        <Empty>
          Nothing to change by hand. An answer that means &ldquo;pay to the end
          of the shift&rdquo; puts the clock-out here.
        </Empty>
      ) : (
        <>
          <p
            className="text-body font-medium text-content-strong"
            data-testid="payentry-checklist-headline"
          >
            {done === list.length
              ? "Everything is entered"
              : "Make these changes in Payentry"}
          </p>
          {/* The prototype's own sentence, kept verbatim: it says why the list
              exists at all, which is that nothing here can write to Payentry. */}
          <p className="mt-1 text-body-sm text-content-muted">
            Opas can&rsquo;t write to Payentry yet, so you enter these before
            payroll goes in Wednesday. Tick each one as you go.
          </p>
          <ul className="mt-3">
            {list.map((item) => (
              <li
                key={itemKey(item)}
                className="flex items-start gap-3 border-t border-border-subtle py-2 first:border-t-0"
                data-testid="payentry-checklist-item"
                data-state={item.state}
                data-ticked={item.ticked ? "yes" : "no"}
              >
                <input
                  type="checkbox"
                  className="mt-1 h-4 w-4 accent-[color:var(--status-success)] disabled:opacity-50"
                  checked={item.ticked}
                  disabled={
                    readOnly || busyTick === itemKey(item) ||
                    item.state === "proposed"
                  }
                  aria-label={item.title}
                  data-testid="payentry-checklist-tick"
                  onChange={() => void toggle(item)}
                />
                <span className="text-body-sm text-content-strong">
                  {item.title}
                  <small className="block font-mono text-micro text-content-muted">
                    {item.where}
                  </small>
                  {/* Only where something has to be looked at. */}
                  {item.sentence ? (
                    <small
                      className="mt-1 block text-caption text-status-warning"
                      data-testid="payentry-checklist-sentence"
                    >
                      {item.sentence}
                    </small>
                  ) : null}
                  {/* ⚠️ **A PROPOSAL IS NOT A CHANGE UNTIL SOMEBODY PRESSES
                      IT.** `overtime_rules` opens by ruling that Bridgeable
                      does not recalculate overtime — Payentry's split is what
                      people were paid. This offers the move with its
                      arithmetic; the hours shift only on the press, and the
                      tick is disabled until then because there is nothing yet
                      to have entered. */}
                  {item.state === "proposed" && item.proposal ? (
                    <span className="mt-2 block">
                      <small className="block text-caption text-content-muted">
                        After: {item.proposal.after.reg_hrs} REG +{" "}
                        {item.proposal.after.ot_hrs} OT
                      </small>
                      {readOnly ? (
                        <small className="mt-1 block text-caption text-content-muted">
                          Recording it needs{" "}
                          <span className="font-mono">payroll.approve</span>.
                        </small>
                      ) : (
                        <button
                          type="button"
                          disabled={busyApply !== null}
                          data-testid={`payentry-apply-${(item.people as string[])[0]}`}
                          className="mt-1 rounded-lg border border-border-subtle bg-surface-elevated px-2.5 py-1 text-caption text-content-strong hover:border-border-strong disabled:opacity-50"
                          onClick={() => void applyMove(item)}
                        >
                          Record the move
                        </button>
                      )}
                    </span>
                  ) : null}
                </span>
              </li>
            ))}
          </ul>
          {/* ⚠️ **THE PROTOTYPE'S CLOSING LINE, NARROWED TO WHAT IS TRUE.** It
              promises Opas "pulls the payroll register and checks every line,
              pay and deductions, against what you approved". The register
              comparison lives in `week_findings.py` and is served by no
              endpoint — `FindingCard` says so in terms — so claiming it here
              would be a promise this screen cannot keep. What it CAN promise is
              the Employee Hours check, which is built: see
              `computed_correction.split_findings`. */}
          <p
            className="mt-3 text-caption text-content-muted"
            data-testid="payentry-checklist-promise"
          >
            <b className="font-medium text-content-base">Opas:</b> when the next
            Employee Hours file arrives I check each of these against what the
            department&rsquo;s overtime rule expected. You&rsquo;ll only hear
            about it if something doesn&rsquo;t match.
            {differs.length > 0
              ? ` ${differs.length} ${differs.length === 1 ? "does" : "do"} not match.`
              : ""}
          </p>
        </>
      )}
    </section>
  )
}

function RegisterSection({
  weekId,
  readOnly,
  busy,
  setBusy,
  onError,
}: {
  weekId: string
  readOnly: boolean
  busy: boolean
  setBusy: (b: boolean) => void
  onError: (m: string | null) => void
}) {
  const file = useRef<HTMLInputElement>(null)
  // Bumped when a register lands, so the comparison below re-reads rather than
  // showing the pre-upload answer under a "register loaded" message.
  const [matchKey, setMatchKey] = useState(0)
  return (
    <section aria-label="The register" data-testid="register-section">
      <SectionHead title="After the checks are dated" />
      <p className="text-body-sm text-content-muted">
        Load the payroll register and Opas compares every line with what you
        approved.
      </p>
      {readOnly ? (
        <p className="mt-2 text-body-sm text-content-muted">
          Loading the register needs{" "}
          <span className="font-mono text-caption">payroll.upload</span>.
        </p>
      ) : (
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <input
            ref={file}
            type="file"
            data-testid="register-file"
            className="text-body-sm"
          />
          <button
            type="button"
            disabled={busy}
            data-testid="upload-register"
            className="rounded-lg border border-border-subtle bg-surface-elevated px-3 py-1.5 text-body-sm text-content-strong hover:border-border-strong disabled:opacity-50"
            onClick={async () => {
              const f = file.current?.files?.[0]
              if (!f) {
                onError("Choose the register file first.")
                return
              }
              setBusy(true)
              try {
                await uploadRegister(f)
                setMatchKey((k) => k + 1)
                onError("Register loaded. Opas is comparing it line by line.")
              } catch (err) {
                if (!gotNoReply(err)) {
                  onError(failureText(err))
                } else {
                  // ⚠️ Same reasoning as the answer above, and here a blind
                  // retry is only harmless because the import is idempotent on
                  // (check number, check date, employee id).
                  const verdict = await didWriteLand(
                    () => listRegisterImports(3),
                    (log) => log.imports.some((i) => i.filename === f.name),
                  )
                  if (verdict === "landed") {
                    setMatchKey((k) => k + 1)
                    onError("No reply reached this page, but the server DID load the register. Nothing to re-upload.")
                  } else if (verdict === "did-not-land") {
                    onError("No reply reached this page, and the register is not in the server's import log — it is safe to try again.")
                  } else {
                    onError("No reply from the server, and the follow-up check could not reach it either. Whether the register loaded is unknown; do not re-upload until it responds.")
                  }
                }
              } finally {
                setBusy(false)
              }
            }}
          >
            Upload register
          </button>
        </div>
      )}
      <RegisterMatchBody
        weekId={weekId}
        readOnly={readOnly}
        reloadKey={matchKey}
        onError={onError}
      />
    </section>
  )
}

/** Group in first-seen order of the key. Ordinary, and declared here rather
 *  than reached for from a library the rest of this file does not use. */
function groupBy<T>(items: T[], key: (t: T) => string): [string, T[]][] {
  const out = new Map<string, T[]>()
  for (const item of items) {
    const k = key(item)
    const bucket = out.get(k)
    if (bucket) bucket.push(item)
    else out.set(k, [item])
  }
  return [...out.entries()]
}

/**
 * Our approved dues against the Union deduction on the register.
 *
 * ⚠️ **THIS IS THE CALLER `explain_dues_difference` DID NOT HAVE.** Until
 * 2026-12-15 the comparison was complete, tested, and reachable only from
 * `test_payroll_hours_followup.py`, and this section said so in a note where
 * the figures should have been. The note is gone because the endpoint exists;
 * if the fetch fails, THAT is said, and never as an empty list.
 *
 * ⚠️ **MATCHING MEMBERS ARE COUNTED, NOT LISTED.** The server serves no array
 * of them. Eleven agreeing rows above two disagreeing ones buries the two.
 *
 * ⚠️ **"Doesn't match" IS THE WHOLE SENTENCE WHEN THERE IS NO CAUSE.** A
 * difference the recompute could not reproduce exactly gets no reason — a
 * guessed one would send Susan to change a rate that was not the problem.
 */
function RegisterMatchBody({
  weekId,
  readOnly,
  reloadKey,
  onError,
}: {
  weekId: string
  readOnly: boolean
  reloadKey: number
  onError: (m: string | null) => void
}) {
  const [match, setMatch] = useState<RegisterMatch | null | false>(null)
  const [busy, setBusy] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      setMatch(await getRegisterMatch(weekId))
    } catch {
      // ⚠️ `false` is "could not be read", which is NOT "nothing differs".
      setMatch(false)
    }
  }, [weekId])

  useEffect(() => {
    void load()
  }, [load, reloadKey])

  /** Record one answer against one finding key — the week's, or a member's.
   *
   * ⚠️ **THE KEY IS ALWAYS THE SERVED ONE.** The group's and a member's are
   * different kinds on purpose, so recording one never supersedes the other;
   * a key this page assembled could collide with either. */
  const answer = useCallback(
    async (findingKey: string, label: string, a: RegisterMatchAnswer) => {
      if (readOnly) return
      setBusy(`${findingKey}:${a.id}`)
      try {
        await postWeekDecision(weekId, findingKey, a.id, label)
        onError(null)
        await load()
      } catch (err) {
        if (!gotNoReply(err)) {
          onError(failureText(err))
        } else {
          // Same reasoning as FindingCard: no reply is not "nothing happened".
          const verdict = await didWriteLand(
            () => getWeekFocus(weekId),
            (f) => f.decisions.some((x) => x.finding_key === findingKey),
          )
          if (verdict === "landed") {
            onError("No reply reached this page, but the answer WAS recorded. Nothing to redo.")
            await load()
          } else if (verdict === "did-not-land") {
            onError("No reply reached this page, and the answer is not on the server — answer it again.")
          } else {
            onError("No reply from the server, and the follow-up check could not reach it either. Whether the answer was recorded is unknown; do not answer again until it responds.")
          }
        }
      } finally {
        setBusy(null)
      }
    },
    [readOnly, weekId, load, onError],
  )

  const answerGroup = useCallback(
    (g: RegisterMatchGroup, a: RegisterMatchAnswer) =>
      answer(g.finding_key, a.label, a),
    [answer],
  )
  const answerOne = useCallback(
    (d: RegisterMatchDifference, a: RegisterMatchAnswer) =>
      answer(d.finding_key, `${a.label} (${d.person})`, a),
    [answer],
  )

  if (match === null) {
    return (
      <p className="mt-2 text-caption text-content-muted" data-testid="register-match-loading">
        Reading the register comparison&hellip;
      </p>
    )
  }

  if (match === false) {
    return (
      <p className="mt-2 text-caption text-content-muted" data-testid="register-match-unread">
        The comparison could not be read just now. That is not the same as
        &ldquo;everything matched&rdquo; &mdash; nothing here has been checked.
      </p>
    )
  }

  const decisions = match.mode === "decisions"

  return (
    <div className="mt-3" data-testid="register-match">
      <p
        className="text-body-sm text-content-base"
        data-testid="register-match-sentence"
      >
        <b className="font-medium text-content-strong">Opas:</b> {match.sentence}
      </p>

      {/* ⚠️ **THE DECISION IS THE WEEK'S, NOT EACH MEMBER'S.** James: eight
          decisions a week about pennies is the wrong shape. On a Bridgeable
          week the answers sit here once, above the list; each row keeps its
          own override underneath for the case where one member differs for a
          reason the others do not. */}
      {decisions && match.group ? (
        <div
          className="mt-3 rounded-lg border border-border-base bg-surface-raised p-3"
          data-testid="register-match-group"
        >
          <p className="text-body-sm font-medium text-content-strong">
            {match.group.label}
          </p>
          {readOnly ? (
            <p className="mt-1 text-caption text-content-muted">
              Answering needs{" "}
              <span className="font-mono">payroll.approve</span>.
            </p>
          ) : (
            <div className="mt-2 flex flex-wrap gap-2">
              {match.answers.map((a, i) => (
                <button
                  key={a.id}
                  type="button"
                  title={a.effect}
                  disabled={busy !== null}
                  data-testid={`register-group-answer-${a.id}`}
                  className="rounded-lg border border-border-subtle bg-surface-base px-2.5 py-1 text-caption text-content-strong hover:border-border-strong disabled:opacity-50"
                  onClick={() => void answerGroup(match.group!, a)}
                >
                  <span className="font-mono text-content-muted">{i + 1}</span>{" "}
                  {a.label}
                </button>
              ))}
            </div>
          )}
        </div>
      ) : null}

      {match.differing.length > 0 ? (
        <ul className="mt-3 space-y-3" data-testid="register-match-differences">
          {match.differing.map((d) => (
            <li
              key={d.emp_id}
              data-testid={`register-difference-${d.emp_id}`}
              className="rounded-lg border border-border-subtle bg-surface-elevated p-3"
            >
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-body-sm font-medium text-content-strong">
                  {d.person}{" "}
                  <span className="font-mono text-caption text-content-muted">
                    {d.emp_id}
                  </span>
                </span>
                <span className="font-mono text-caption text-content-base">
                  ours ${d.ours} &middot; Payentry ${d.payentry} &middot; off
                  by{" "}
                  <b className="font-medium text-content-strong">
                    ${d.difference}
                  </b>
                </span>
              </div>
              {/* ⚠️ On a workbook week the cause is DECLARED — the week says
                  Payentry deducted the workbook's figures — so it is stated
                  flatly. On a Bridgeable week there is none, and the line says
                  what that means rather than naming a rate nothing
                  implicated. */}
              <p className="mt-1 text-caption text-content-muted">
                {d.cause
                  ? `${d.cause}.`
                  : "Payentry deducted what you approved, so this is a real difference."}
              </p>
              {decisions && !readOnly ? (
                <div className="mt-2 flex flex-wrap gap-2">
                  <span className="self-center text-caption text-content-muted">
                    just this one:
                  </span>
                  {match.answers.map((a) => (
                    <button
                      key={a.id}
                      type="button"
                      title={a.effect}
                      disabled={busy !== null}
                      data-testid={`register-answer-${d.emp_id}-${a.id}`}
                      className="rounded-lg border border-border-subtle bg-surface-base px-2 py-0.5 text-caption text-content-muted hover:border-border-strong hover:text-content-strong disabled:opacity-50"
                      onClick={() => void answerOne(d, a)}
                    >
                      {a.label}
                    </button>
                  ))}
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {/* ⚠️ **GROUPED BY REASON, AND READING THE WALK IS WHY.** Seven gaps
          rendered as seven sentences, six of them the SAME sentence — a
          paragraph a reader scans for the one word that differs, which is the
          name. The reason is said once and the people are listed under it. */}
      {match.incomparable.length > 0 ? (
        <ul className="mt-3 space-y-2" data-testid="register-match-gaps">
          {groupBy(match.incomparable, (g) => g.reason).map(([reason, people]) => (
            <li
              key={reason}
              className="text-caption text-content-muted"
              data-testid={`register-gap-reason-${reason}`}
            >
              {people.map((g, i) => (
                <span key={g.emp_id}>
                  {i > 0 ? ", " : null}
                  <span
                    className="text-content-base"
                    data-testid={`register-gap-${g.emp_id}`}
                  >
                    {g.person}
                  </span>
                </span>
              ))}
              {" \u2014 "}
              {people[0].why}.
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}

/**
 * "Ask" on a finding — to the default person, or somebody chosen once.
 *
 * ⚠️ **THE QUESTION CARRIES OPAS'S SENTENCE AND ITS REASONS, COPIED.** Findings
 * are recomputed on every Focus open (`week_focus.week_focus` runs
 * `calculate_week(persist=False)`), so a question that merely pointed at a
 * finding key would re-render tomorrow's wording over yesterday's question —
 * and a correction entered in between changes what the finding says. The
 * answerer answered the sentence they were shown.
 */
function AskRow({
  weekId,
  finding,
  why,
  onAsked,
  onError,
}: {
  weekId: string
  finding: WeekFinding
  why: string | null
  onAsked: () => Promise<void> | void
  onError: (m: string | null) => void
}) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [state, setState] = useState<WeekQuestions | null>(null)
  const [people, setPeople] = useState<AnswerableUser[] | null>(null)
  const [busyDecide, setBusyDecide] = useState(false)
  const [busyEnter, setBusyEnter] = useState(false)

  const empId = finding.file_number ?? finding.employee_id ?? null

  const load = useCallback(async () => {
    try {
      setState(await getWeekQuestions(weekId))
    } catch {
      setState(null)
    }
  }, [weekId])

  useEffect(() => {
    void load()
  }, [load])

  const existing = state?.questions.find(
    (q) => q.finding_key === finding.key && q.status === "open",
  )
  const answered = state?.questions.find(
    (q) => q.finding_key === finding.key && q.status === "answered",
  )

  async function ask(toUserId: string | null) {
    setBusy(true)
    try {
      await askWeekQuestion(weekId, {
        finding_key: finding.key,
        finding_code: finding.code,
        question_text: finding.message,
        why: why ? [why] : [],
        emp_id: empId,
        asked_of_user_id: toUserId,
      })
      onError(null)
      setOpen(false)
      await load()
      await onAsked()
    } catch (e) {
      onError(failureText(e))
    } finally {
      setBusy(false)
    }
  }

  const acceptAnswer = useCallback(async (label: string) => {
    setBusyDecide(true)
    try {
      // ⚠️ HIS WORDS BECOME THE NOTE ON THE DECISION, so the week reads back
      // as "settled because Tom said they left on their own" rather than as an
      // unexplained `settled`.
      await postWeekDecision(weekId, finding.key, "settled", label)
      onError(null)
      await load()
      await onAsked()
    } catch (e) {
      onError(failureText(e))
    } finally {
      setBusyDecide(false)
    }
  }, [weekId, finding.key, load, onAsked, onError])

  // ⚠️ **`A` IS BOUND, BECAUSE THE BUTTON SHOWS THE HINT.** A key cap that
  // does nothing, sitting beside working 1/2/3 answers, is a small lie that
  // costs more than the affordance is worth. Same two guards as the digits:
  // skipped while focus is in a field, and only while an acceptable answer is
  // on screen.
  const acceptable = answered?.answer_settles ? answered.decision_label : null
  useEffect(() => {
    // ⚠️ No `readOnly` check here, and that is not an omission: `AskRow` is
    // mounted behind `{!readOnly && …}`, so a read-only Susan never renders
    // this at all. A second copy of that condition inside would be a guard
    // whose protection is supplied by a layer above it — the shape §11 names.
    if (!acceptable) return
    function onKey(e: KeyboardEvent) {
      if (e.key.toLowerCase() !== "a") return
      const t = e.target as HTMLElement | null
      if (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)) return
      e.preventDefault()
      void acceptAnswer(acceptable as string)
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [acceptable, acceptAnswer])

  // ⚠️ **THE PRESS SENDS A QUESTION ID AND NOTHING ELSE.** The times on screen
  // came from the server and the server re-derives them before writing; posting
  // the rendered ones back would make this component the authority on what a
  // man is owed, and an instruction's one requirement is that it be
  // re-derivable from the punches that produced it.
  const enterHours = useCallback(async () => {
    setBusyEnter(true)
    try {
      await postPunchChanges(weekId, answered?.id ?? "")
      onError(null)
      await load()
      await onAsked()
    } catch (e) {
      onError(failureText(e))
    } finally {
      setBusyEnter(false)
    }
  }, [weekId, answered?.id, load, onAsked, onError])

  // ⚠️ **`E` IS BOUND FOR THE SAME REASON `A` IS** — the button shows the hint,
  // and a key cap that does nothing beside working ones is a small lie. The two
  // are mutually exclusive on screen: `acceptable` comes from `answer_settles`,
  // which is false for every answer that implies arithmetic, so a finding never
  // offers Accept and Enter-these-hours at once.
  const proposal = answered?.computed_correction ?? null
  useEffect(() => {
    if (!proposal) return
    function onKey(e: KeyboardEvent) {
      if (e.key.toLowerCase() !== "e") return
      const t = e.target as HTMLElement | null
      if (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)) return
      e.preventDefault()
      void enterHours()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [proposal, enterHours])

  // ⚠️ **PR C: THE ANSWER IS NOW A DECISION SHE CAN TAKE IN ONE PRESS — BUT
  // ONLY WHEN IT PLAINLY MEANS "NOTHING TO CHANGE".** `answer_settles` comes
  // from the server, which owns which options settle; re-deriving it here from
  // the option id would be a second copy of that judgement.
  //
  // An answer that implies arithmetic ("pay to the end of the shift") is SHOWN
  // and gets no button: somebody has to enter the hours, and a decision
  // recorded without that correction would say the week was dealt with when it
  // was not. Same for free text — his words, and she picks.
  if (answered) {
    return (
      <div className="mt-3 space-y-2" data-testid="finding-answered">
        <p className="text-body-sm text-content-base" data-testid="finding-answered-by">
          {answered.answered_by}: {answered.answer_label ?? answered.answer_text}
          {answered.answer_effect ? ` — ${answered.answer_effect}` : ""}
        </p>
        {acceptable ? (
          <button
            type="button"
            data-testid="finding-accept-answer"
            disabled={busyDecide}
            className="flex w-full items-center gap-2 rounded-lg border border-border-subtle px-3 py-2 text-left text-body-sm text-content-strong hover:bg-surface-raised disabled:opacity-50"
            onClick={() => void acceptAnswer(acceptable)}
          >
            <kbd className="rounded border border-border-subtle bg-surface-raised px-1.5 font-mono text-micro">
              A
            </kbd>
            <span>Accept — {acceptable}</span>
          </button>
        ) : proposal ? (
          /* ⚠️ **THE ARITHMETIC IS SHOWN ABOVE THE BUTTON, NOT BEHIND IT.**
             James asked for "a one-press 'Enter these hours' with the
             arithmetic shown" — the working is what makes one press
             defensible, so it is on screen before the press rather than in a
             tooltip or a confirmation step after it. */
          <div className="space-y-2" data-testid="finding-computed-correction">
            {proposal.changes.map((c) => (
              <div
                key={`${c.emp_id}-${c.work_date}`}
                className="rounded-lg border border-border-subtle bg-surface-sunken px-3 py-2"
                data-testid="computed-correction-person"
              >
                {/* ⚠️ **THE INSTRUCTION IS THE HEADLINE, NOT AN HOURS FIGURE.**
                    What Susan does is change a clock-out in Payentry; an hours
                    total at the top would read as something to enter. */}
                <p
                  className="text-body-sm text-content-strong"
                  data-testid="computed-correction-instruction"
                >
                  {c.instruction}
                </p>
                <ul className="mt-1 space-y-0.5">
                  {c.arithmetic.map((line, i) => (
                    <li
                      key={i}
                      className="text-caption text-content-muted"
                      data-testid="computed-correction-arithmetic"
                    >
                      {line}
                    </li>
                  ))}
                </ul>
                {/* ⚠️ **LABELLED EXPECTED, IN THE WORDS AND NOT ONLY THE
                    FIELD NAME.** Payentry works the split out; this is what to
                    check it against once it has. */}
                <p
                  className="mt-1 text-caption text-content-base"
                  data-testid="computed-correction-expected"
                >
                  Expect {c.expected_reg} REG + {c.expected_ot} OT that day
                </p>
              </div>
            ))}
            {/* ⚠️ A cluster of four where one person could not be computed
                must not render as a cluster of three. */}
            {proposal.skipped.length > 0 ? (
              <ul className="space-y-0.5" data-testid="computed-correction-skipped">
                {proposal.skipped.map((sk) => (
                  <li key={sk.person} className="text-caption text-content-muted">
                    {sk.person}: no hours entered — {sk.why}
                  </li>
                ))}
              </ul>
            ) : null}
            <button
              type="button"
              data-testid="finding-enter-hours"
              disabled={busyEnter}
              className="flex w-full items-center gap-2 rounded-lg border border-border-subtle px-3 py-2 text-left text-body-sm text-content-strong hover:bg-surface-raised disabled:opacity-50"
              onClick={() => void enterHours()}
            >
              <kbd className="rounded border border-border-subtle bg-surface-raised px-1.5 font-mono text-micro">
                E
              </kbd>
              <span>
                Add to the Payentry list — {proposal.changes.length}{" "}
                {proposal.changes.length === 1 ? "clock-out" : "clock-outs"} to
                change
              </span>
            </button>
          </div>
        ) : (
          /* ⚠️ Said, not left blank. "He answered and there is no button" and
             "the button failed to render" look identical otherwise. And the
             SERVER'S sentence is preferred over this component's guess: it
             knows whether the arithmetic was declined because the answer
             implied none, or because the punches no longer support it. */
          <p className="text-caption text-content-muted" data-testid="finding-answer-needs-you">
            {answered.computed_correction_absent ??
              (answered.answer_text
                ? "His own words — decide below."
                : "That needs hours entering, so decide it below.")}
          </p>
        )}
      </div>
    )
  }

  if (existing) {
    return (
      <p className="mt-3 text-body-sm text-content-muted" data-testid="finding-asked">
        Waiting on {existing.asked_of}.
      </p>
    )
  }

  const fallbackName = state?.default_answerer.name
  const canUseDefault = Boolean(state?.default_answerer.user_id)

  return (
    <div className="mt-3" data-testid="finding-ask">
      {!open ? (
        <button
          type="button"
          data-testid="finding-ask-button"
          disabled={busy}
          className="text-body-sm text-steel underline-offset-2 hover:underline disabled:opacity-50"
          onClick={() => {
            setOpen(true)
            if (people === null) {
              void getHoursQuestionsSettings()
                .then((s) => setPeople(s.users))
                .catch(() => setPeople([]))
            }
          }}
        >
          Ask someone
        </button>
      ) : (
        <div className="space-y-1">
          {canUseDefault ? (
            <button
              type="button"
              data-testid="finding-ask-default"
              disabled={busy}
              className="block w-full rounded-lg border border-border-subtle px-3 py-2 text-left text-body-sm text-content-strong hover:bg-surface-raised disabled:opacity-50"
              onClick={() => void ask(null)}
            >
              Ask {fallbackName}
            </button>
          ) : (
            // ⚠️ Not a silent fallback. A tenant with nobody set must be told
            // where to set one, not left wondering why the obvious button is
            // missing.
            <p className="text-caption text-content-muted" data-testid="finding-ask-nobody">
              Nobody is set to receive hours questions. Payroll setup, card 6.
            </p>
          )}

          <details data-testid="finding-ask-someone-else">
            <summary className="cursor-pointer text-caption text-content-muted">
              Ask someone else
            </summary>
            <ul className="mt-1 space-y-1">
              {(people ?? []).map((u) => (
                <li key={u.user_id}>
                  <button
                    type="button"
                    disabled={busy}
                    className="block w-full rounded-lg px-3 py-1.5 text-left text-body-sm text-content-strong hover:bg-surface-raised disabled:opacity-50"
                    onClick={() => void ask(u.user_id)}
                  >
                    {u.name}
                    {/* ⚠️ Named, not hidden. Susan may ask anybody and grant
                        the permission afterwards — the two live on different
                        screens, and filtering the list would hide the person
                        she wants without saying why. */}
                    {u.can_answer ? "" : " — cannot answer yet"}
                  </button>
                </li>
              ))}
            </ul>
          </details>

          <button
            type="button"
            className="text-caption text-content-muted underline-offset-2 hover:underline"
            onClick={() => setOpen(false)}
          >
            Cancel
          </button>
        </div>
      )}
    </div>
  )
}
