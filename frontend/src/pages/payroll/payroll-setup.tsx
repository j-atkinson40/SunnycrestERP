/**
 * Payroll setup — the three turn-on controls, in the browser.
 *
 * ⚠️ **THIS PAGE REPLACES A TERMINAL SNIPPET, AND THAT IS ITS WHOLE REASON.**
 * The switch, the register upload and the roster reconcile have been reachable
 * only by `curl` carrying an admin bearer token, which means the turn-on
 * procedure asked a person to put a credential into a shell and read a token
 * out of a response. CLAUDE.md §7's standing rule is that a procedure
 * requiring a credential to transit something gets RESTRUCTURED rather than
 * performed carefully — and the browser session already holds an admin
 * credential, legitimately, for exactly this.
 *
 * Nothing here is a new capability. All three endpoints shipped with Payroll 3
 * and 4; this is an entrance.
 *
 * ⚠️ **ADMIN ONLY, AND THE SERVER SAYS SO TOO.** `adminOnly` on the route is
 * the UI half. The switch (GET and PUT) and the reconcile are
 * `require_admin` on the server; the whole router is tagged `area:payroll`, so
 * a user limited to another area is refused before any permission is
 * consulted. A UI-only restriction is not a restriction.
 *
 * ⚠️ **THE UPLOAD IS `payroll.upload`, NOT ADMIN — DELIBERATELY ASYMMETRIC.**
 * Susan pulls the Check Register from Payentry today and importing it here is
 * the same act, so she can also do it from inside the weekly Focus. It sits on
 * this page because the FIRST register load is part of turning payroll on, and
 * because the step after it — the reconcile — is admin-only and needs it done.
 *
 * ⚠️ **EVERY ACTION CONFIRMS FIRST AND THEN REPORTS WHAT CHANGED.** Not a
 * courtesy. Turning the switch on is the moment a tenant accepts that pay
 * rates and hours may be stored, and the reconcile writes to the roster; a
 * control whose effect is only knowable afterwards is the wrong shape for
 * either. The reconcile's confirmation step IS its dry run, so the preview a
 * person approves is the server's own account of what it would write.
 */

import { useEffect, useRef, useState } from "react"

import { uploadRegister } from "@/lib/payroll/focus-api"
import type { RegisterImportResult } from "@/lib/payroll/focus-api"
import type { UnionFormSettings } from "@/lib/payroll/setup-api"
import {
  CHECKING_SUFFIX,
  didWriteLand,
  failureText,
  gotNoReply,
} from "@/lib/payroll/failure"
import {
  getDataEnabled,
  getRosterStatus,
  listRegisterImports,
  reconcileRegisterPeople,
  setDataEnabled,
  type DataSwitchState,
  type ReconcileResult,
  type RegisterImportRow,
  type RosterStatus,
  getUnionFormSettings,
  setUnionFormSettings,
  getInboundSettings,
  issueInboundAddress,
  setInboundAllowedSenders,
  type InboundSettings,
  getHoursQuestions,
  setHoursQuestionsTo,
  type HoursQuestionsSettings,
} from "@/lib/payroll/setup-api"

/** `null` = loading, `false` = could not load. Three states, never two — a
 *  failure rendered as "nothing here" would read as "the switch is off", which
 *  is the one answer this page must never guess. */
type Loaded<T> = T | null | false

const CARD =
  "max-w-content rounded-base border border-border-subtle bg-surface-elevated p-6 shadow-level-1"
const BUTTON =
  "rounded-lg border border-border-subtle bg-surface-raised px-3 py-1.5 text-body-sm text-content-strong hover:border-border-strong disabled:opacity-50"
const QUIET =
  "rounded-lg px-3 py-1.5 text-body-sm text-content-muted hover:text-content-strong"


/**
 * Confirm-before-commit. Renders the trigger until it is pressed, then the
 * consequence in words with Confirm and Cancel beside it.
 *
 * ⚠️ The consequence is passed in as prose rather than derived from the label.
 * "Are you sure?" is not a confirmation — it asks a person to re-read the
 * button they just pressed.
 */
function Confirm({
  testId,
  trigger,
  consequence,
  confirmLabel,
  busy,
  disabled,
  onConfirm,
}: {
  testId: string
  trigger: string
  consequence: React.ReactNode
  confirmLabel: string
  busy?: boolean
  disabled?: boolean
  onConfirm: () => void
}) {
  const [asking, setAsking] = useState(false)

  if (!asking) {
    return (
      <button
        type="button"
        data-testid={testId}
        className={BUTTON}
        disabled={disabled || busy}
        onClick={() => setAsking(true)}
      >
        {busy ? "Working…" : trigger}
      </button>
    )
  }

  return (
    <div
      data-testid={`${testId}-confirm`}
      className="rounded-lg border border-border-strong bg-surface-raised p-4"
    >
      <p className="text-body-sm text-content-base">{consequence}</p>
      <div className="mt-3 flex gap-2">
        <button
          type="button"
          data-testid={`${testId}-yes`}
          className={BUTTON}
          disabled={busy}
          onClick={() => {
            setAsking(false)
            onConfirm()
          }}
        >
          {confirmLabel}
        </button>
        <button
          type="button"
          data-testid={`${testId}-no`}
          className={QUIET}
          onClick={() => setAsking(false)}
        >
          Cancel
        </button>
      </div>
    </div>
  )
}

/** A reported outcome. `ok: false` is a refusal or a failure; both say what
 *  did NOT happen rather than going quiet. */
function Outcome({
  testId,
  ok,
  children,
}: {
  testId: string
  ok: boolean
  children: React.ReactNode
}) {
  return (
    <p
      data-testid={testId}
      className={`mt-3 text-body-sm ${
        ok ? "text-content-base" : "text-status-error"
      }`}
    >
      {children}
    </p>
  )
}

// ─── (1) the data switch ─────────────────────────────────────────────────────

function DataSwitchCard({
  state,
  onChanged,
}: {
  state: Loaded<DataSwitchState>
  onChanged: (next: DataSwitchState) => void
}) {
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null)

  // Truthy already excludes `null` and `false`; a further `!== false` is
  // redundant and TypeScript says so (same note as payroll-home).
  const enabled = state ? state.enabled : null

  async function flip(to: boolean) {
    setBusy(true)
    setSaid(null)
    try {
      const r = await setDataEnabled(to)
      onChanged({ setting: r.setting, enabled: r.enabled })
      setSaid({
        ok: true,
        text: r.changed
          ? to
            ? "Payroll data loading is now ON for this company. The register upload below will work."
            : "Payroll data loading is now OFF. Existing rows are untouched; no new export can be imported."
          : `No change — it was already ${to ? "on" : "off"}. Nothing was recorded.`,
      })
    } catch (err) {
      setSaid({ ok: false, text: failureText(err) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="Payroll data switch" data-testid="setup-switch" className={CARD}>
      <h2 className="text-h4 text-content-strong">1 · Payroll data for this company</h2>

      {state === null ? (
        <p className="mt-2 text-body text-content-muted">Reading the switch…</p>
      ) : state === false ? (
        // ⚠️ NOT rendered as "off". The switch's state is the one fact this
        // page exists to show, and an unreadable switch is not a switch that
        // is off — offering a "turn on" button here would be guessing.
        <p className="mt-2 text-body text-status-error" data-testid="switch-unreadable">
          The switch could not be read, so this page cannot say whether payroll
          data loading is on. Nothing has been changed. Reload the page; if it
          keeps happening you are probably not signed in as an administrator of
          this company.
        </p>
      ) : (
        <>
          <p className="mt-2 text-body text-content-base" data-testid="switch-state">
            Currently{" "}
            <span className="text-content-strong">{enabled ? "ON" : "OFF"}</span>
            {enabled
              ? " — Payentry exports can be imported for this company."
              : " — no payroll export can be imported, by anyone, including an administrator."}
          </p>
          <p className="mt-1 text-caption text-content-muted">
            Off by default, per company, and audited when it changes. This is
            the deliberate “may Payentry data be loaded” decision, not a
            preference.
          </p>

          <div className="mt-4">
            {enabled ? (
              <Confirm
                testId="switch-off"
                trigger="Turn payroll data OFF"
                confirmLabel="Turn it off"
                busy={busy}
                consequence={
                  <>
                    Turning it off stops any further payroll export from being
                    imported for this company. <strong>Hours, checks and dues
                    already loaded stay exactly as they are</strong> — this does
                    not delete anything. Susan's screens keep showing the weeks
                    she already has.
                  </>
                }
                onConfirm={() => flip(false)}
              />
            ) : (
              <Confirm
                testId="switch-on"
                trigger="Turn payroll data ON"
                confirmLabel="Turn it on"
                busy={busy}
                consequence={
                  <>
                    This is the moment this company accepts that{" "}
                    <strong>pay rates, hours, union dues, child support and
                    garnishment amounts may be stored here</strong>. Your name
                    and the time are recorded against the change. It can be
                    turned off again, which stops further imports without
                    deleting what has already been loaded.
                  </>
                }
                onConfirm={() => flip(true)}
              />
            )}
          </div>
        </>
      )}

      {said ? (
        <Outcome testId="switch-said" ok={said.ok}>
          {said.text}
        </Outcome>
      ) : null}
    </section>
  )
}

// ─── (2) the register upload ─────────────────────────────────────────────────

function RegisterCard({ enabled }: { enabled: boolean | null }) {
  const fileRef = useRef<HTMLInputElement>(null)
  const [chosen, setChosen] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<RegisterImportResult | null>(null)
  const [failed, setFailed] = useState<string | null>(null)

  async function run() {
    if (!chosen) return
    setBusy(true)
    setFailed(null)
    setResult(null)
    try {
      setResult(await uploadRegister(chosen))
    } catch (err) {
      const said = failureText(err)
      if (!gotNoReply(err)) {
        // The server answered. Its words are the answer.
        setFailed(said)
        return
      }
      // ⚠️ **NO REPLY REACHED US, SO WHETHER ANYTHING WAS SAVED IS UNKNOWN AND
      // WE GO AND LOOK.** A CORS rejection, a timeout or a reset on the RETURN
      // leg all produce this, and in every one of them the server may have
      // finished the work. Asserting "nothing has been changed" here was the
      // original defect; a retry on a false "nothing happened" is a second
      // write (safe here only because the import is idempotent).
      setFailed(said + CHECKING_SUFFIX)
      let landed: RegisterImportRow | undefined
      const verdict = await didWriteLand(
        () => listRegisterImports(3),
        (log) => {
          landed = log.imports.find((i) => i.filename === chosen.name)
          return landed !== undefined
        },
      )
      if (verdict === "landed") {
        // ⚠️ The rate count belongs here for the same reason it belongs in the
        // result list: the backfill upload saves ZERO checks, so "0 checks"
        // alone describes a successful import as a no-op. The import row
        // carries the rate block, so this path can say it too.
        const landedRates = landed?.report?.rates?.written
        setFailed(
          `No reply reached this page, but the server DID save the import: ` +
            `${landed?.checks_inserted ?? 0} checks from ${landed?.filename}` +
            (typeof landedRates === "number"
              ? `, and ${landedRates} ${landedRates === 1 ? "rate" : "rates"} written`
              : "") +
            `. Nothing needs re-uploading.`,
        )
      } else if (verdict === "did-not-land") {
        setFailed(
          `No reply reached this page. Checked the server's import log and ` +
            `${chosen.name} is NOT there, so nothing was saved — it is safe ` +
            `to try again.`,
        )
      } else {
        // ⚠️ The check itself failed. "Still unknown" rather than falling back
        // to the sentence that started all this.
        setFailed(
          `${said} The follow-up check could not reach the server either, so ` +
            `what was saved is still unknown. Do not re-upload until it answers.`,
        )
      }
    } finally {
      setBusy(false)
    }
  }

  const report = result?.report ?? {}
  const people = report.employees
  const ambiguous = Object.keys(report.ambiguous_names ?? {})
  const unknownCodes = Object.keys(report.unknown_codes ?? {})
  const anomalies = report.union_salary_anomalies ?? []
  // ⚠️ `rates` may be absent on an import row stored before #53. A missing
  // block is NOT zero corrections — it is no record either way, so the
  // corrected and no-roster lines stay withdrawn rather than claiming "none".
  const rates = report.rates
  const noRosterRow = rates?.no_roster_row ?? []

  return (
    <section aria-label="Register upload" data-testid="setup-register" className={CARD}>
      <h2 className="text-h4 text-content-strong">2 · Load the payroll register</h2>
      <p className="mt-2 text-body text-content-muted">
        The Payroll Register PDF, downloaded from Payentry. It is read here and
        nothing is sent back — there is no Payentry login in this process.
        Re-uploading an overlapping range is safe: duplicates are counted and
        change nothing.
      </p>

      {enabled === false ? (
        // ⚠️ A WRITTEN EMPTY STATE THAT SAYS WHAT TO DO NEXT, rather than a
        // disabled button with no explanation. The refusal here is the switch
        // above, and saying so is the only useful thing this card can do.
        <p className="mt-3 text-body text-content-base" data-testid="register-blocked">
          Payroll data loading is off for this company, so an upload would be
          refused. Turn it on in step 1 first.
        </p>
      ) : (
        <div className="mt-4 space-y-3">
          <input
            ref={fileRef}
            type="file"
            accept="application/pdf,.pdf"
            data-testid="register-file"
            className="block text-body-sm text-content-base"
            onChange={(e) => {
              setChosen(e.target.files?.[0] ?? null)
              setResult(null)
              setFailed(null)
            }}
          />
          {chosen ? (
            <Confirm
              testId="register-upload"
              trigger={`Import ${chosen.name}`}
              confirmLabel="Import it"
              busy={busy}
              disabled={enabled === null}
              consequence={
                <>
                  This reads <strong>{chosen.name}</strong> and stores every
                  check it can account for — names, pay rates, deductions.
                  Checks already loaded are left alone. Anything that does not
                  add up is reported below rather than stored silently.
                </>
              }
              onConfirm={run}
            />
          ) : (
            <p className="text-body-sm text-content-muted" data-testid="register-no-file">
              Choose a register PDF to import. Nothing happens until you do.
            </p>
          )}
        </div>
      )}

      {failed ? (
        <Outcome testId="register-said" ok={false}>
          {failed}
        </Outcome>
      ) : null}

      {result ? (
        <div className="mt-4" data-testid="register-result">
          <p className="text-body text-content-base">
            Loaded{" "}
            <span className="text-content-strong">
              {result.checks_inserted} {result.checks_inserted === 1 ? "check" : "checks"}
            </span>
            {typeof people === "number" ? (
              <>
                {" "}
                for <span className="text-content-strong">{people}</span>{" "}
                {people === 1 ? "person" : "people"}
              </>
            ) : null}{" "}
            from {result.pages} {result.pages === 1 ? "page" : "pages"}.
          </p>
          <ul className="mt-2 space-y-1 text-body-sm text-content-muted">
            <li data-testid="register-duplicates">
              {result.checks_duplicate === 0
                ? "No duplicates — none of these checks had been loaded before."
                : `${result.checks_duplicate} already loaded and skipped. That is the re-upload guard working, not a fault.`}
            </li>
            <li
              data-testid="register-failures"
              className={result.checks_failed > 0 ? "text-status-error" : undefined}
            >
              {result.checks_failed === 0
                ? "Nothing failed — every check on the file added up."
                : `${result.checks_failed} ${
                    result.checks_failed === 1 ? "check" : "checks"
                  } did not add up and were NOT stored. They need looking at in Payentry.`}
            </li>
            {/* ⚠️ UNCONDITIONAL, and that is the whole point of the line. The
                upload this number exists for — James re-uploading the register
                onto a tenant with no rates — inserts ZERO checks, so every
                other line above reads as "nothing happened" while 46 rates
                land. A line that renders only when non-zero would be absent on
                the second re-upload, where "no new rates" is the answer the
                reader needs rather than silence. */}
            <li data-testid="register-rates">
              {/* ⚠️ `typeof`, not `=== 0`. Break-testing this walk by deleting
                  the field from the route printed "undefined rates written"
                  on the page — a server older than #53, or a reply that lost
                  the field, would say the same. A missing number is not zero,
                  but it is also not a sentence to show somebody, so it falls
                  back to the no-new-rates wording rather than to `undefined`. */}
              {typeof result.rates_written !== "number" ||
              result.rates_written === 0
                ? "No new rates — every rate this register prints was already recorded. Dues and gross pay keep the rates they had."
                : `${result.rates_written} ${
                    result.rates_written === 1 ? "rate" : "rates"
                  } written. A rate takes effect from the week its check pays for, so each one starts a new effective row rather than overwriting the old.`}
            </li>
            {rates && rates.corrected > 0 ? (
              <li data-testid="register-rates-corrected" className="text-status-warning">
                {rates.corrected} stored {rates.corrected === 1 ? "rate" : "rates"}{" "}
                disagreed with this register and {rates.corrected === 1 ? "was" : "were"}{" "}
                corrected on {rates.corrected === 1 ? "its" : "their"} existing effective
                date. Worth knowing why the earlier figure was wrong.
              </li>
            ) : null}
            {noRosterRow.length > 0 ? (
              <li data-testid="register-rates-no-roster">
                {noRosterRow.length} employee number
                {noRosterRow.length === 1 ? "" : "s"} printed a rate with no roster row,
                so no rate could be stored for {noRosterRow.length === 1 ? "it" : "them"}:{" "}
                {noRosterRow.join(", ")}. Reconcile the people list in step 3.
              </li>
            ) : null}
            {ambiguous.length > 0 ? (
              <li data-testid="register-ambiguous">
                {ambiguous.length} employee{ambiguous.length === 1 ? "" : "s"} printed
                under more than one name ({ambiguous.join(", ")}). Reported, never
                merged — only a person can tell a parse fault from a name change.
              </li>
            ) : null}
            {unknownCodes.length > 0 ? (
              <li data-testid="register-unknown-codes">
                {unknownCodes.length} pay or deduction code{unknownCodes.length === 1 ? "" : "s"}{" "}
                not in the rulebook: {unknownCodes.join(", ")}.
              </li>
            ) : null}
            {anomalies.length > 0 ? (
              <li data-testid="register-anomalies">
                {anomalies.length} check{anomalies.length === 1 ? "" : "s"} carrying both
                salary and union dues — a contradiction to resolve in Payentry.
              </li>
            ) : null}
          </ul>
          {/* ⚠️ THE RATE FINDINGS JOIN THIS PREDICATE, because "nothing needs
              your attention" is a FALSE SENTENCE while a stored rate was
              corrected or an employee's rate could not be stored at all. Both
              are things only a person can resolve, and this line is the one
              that tells the reader to stop reading. */}
          {result.checks_failed === 0 &&
          ambiguous.length === 0 &&
          unknownCodes.length === 0 &&
          anomalies.length === 0 &&
          (rates?.corrected ?? 0) === 0 &&
          noRosterRow.length === 0 ? (
            <p className="mt-2 text-body-sm text-content-muted" data-testid="register-clean">
              Nothing needs your attention on this import. Step 3 is next.
            </p>
          ) : null}
        </div>
      ) : null}
    </section>
  )
}

// ─── (3) the roster reconcile ────────────────────────────────────────────────

function peopleWord(n: number) {
  return n === 1 ? "person" : "people"
}

function RosterCard({ enabled }: { enabled: boolean | null }) {
  const [busy, setBusy] = useState(false)
  const [preview, setPreview] = useState<ReconcileResult | null>(null)
  const [applied, setApplied] = useState<ReconcileResult | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  /** The roster as it stood BEFORE apply was pressed, so a lost reply can be
   *  settled by comparison rather than by guessing. Captured when the preview
   *  runs, which is always before an apply. */
  const [before, setBefore] = useState<RosterStatus | null>(null)

  async function run(apply: boolean) {
    setBusy(true)
    setFailed(null)
    try {
      const r = await reconcileRegisterPeople(apply)
      if (apply) setApplied(r)
      else {
        setPreview(r)
        setApplied(null)
        // Cheap, and the only chance to read "before" while nothing is wrong.
        getRosterStatus()
          .then(setBefore)
          .catch(() => setBefore(null))
      }
    } catch (err) {
      const said = failureText(err)
      if (!gotNoReply(err) || !apply) {
        // A refusal shows the server's words. A failed PREVIEW writes nothing,
        // so there is nothing to go and check — saying otherwise would be the
        // unkept promise again, in the other direction.
        setFailed(said)
        return
      }
      // ⚠️ **AN APPLY WHOSE REPLY NEVER ARRIVED, WHICH IS WHAT HAPPENED ON
      // 2026-11-17: 499 after 125 s, and the server committed 19 s later.**
      // The page showed "this page will check what was saved" and then did
      // nothing, because this branch did not exist.
      setFailed(said + CHECKING_SUFFIX)
      let after: RosterStatus | undefined
      const verdict = await didWriteLand(
        () => getRosterStatus(),
        (now) => {
          after = now
          // The audit row is written only on apply, so a timestamp that moved
          // is proof this apply committed. Falling back to the row count
          // covers the case where no "before" was captured.
          if (before?.last_reconciled_at && now.last_reconciled_at) {
            return now.last_reconciled_at !== before.last_reconciled_at
          }
          if (now.last_reconciled_at) return true
          return before !== null && now.employees > before.employees
        },
      )
      if (verdict === "landed") {
        setFailed(
          `No reply reached this page, but the server DID create the list: ` +
            `${after?.employees ?? 0} people, ${after?.union_members ?? 0} union ` +
            `members. Nothing to redo.`,
        )
      } else if (verdict === "did-not-land") {
        setFailed(
          `No reply reached this page, and the roster shows no new reconcile — ` +
            `nothing was written, so it is safe to press it again. It only ever ` +
            `fills blanks.`,
        )
      } else {
        setFailed(
          `${said} The follow-up check could not reach the server either, so ` +
            `whether the list was created is unknown. Do not press it again ` +
            `until it responds.`,
        )
      }
    } finally {
      setBusy(false)
    }
  }

  const fills = preview ? preview.proposals.filter((p) => p.verdict === "fill") : []
  const fillFields = new Set(fills.map((p) => p.field))

  return (
    <section aria-label="Employee list" data-testid="setup-roster" className={CARD}>
      <h2 className="text-h4 text-content-strong">3 · Create the employee list from the register</h2>
      <p className="mt-2 text-body text-content-muted">
        Reads the people out of the loaded register and fills in what the
        payroll roster does not yet know. It never overwrites a fact somebody
        set by hand: where the roster already says something different, the
        disagreement is reported and left for you.
      </p>

      {enabled === false ? (
        <p className="mt-3 text-body text-content-base" data-testid="roster-blocked">
          Payroll data loading is off for this company, so there is nothing to
          read. Turn it on in step 1 and load a register in step 2 first.
        </p>
      ) : (
        <div className="mt-4 space-y-3">
          <button
            type="button"
            data-testid="roster-preview"
            className={BUTTON}
            disabled={busy || enabled === null}
            onClick={() => run(false)}
          >
            {busy && !preview ? "Reading the register…" : "See what it would create"}
          </button>
          {!preview && !failed ? (
            <p className="text-body-sm text-content-muted" data-testid="roster-not-run">
              Nothing has been read yet. This shows you the changes before any
              of them are written.
            </p>
          ) : null}
        </div>
      )}

      {failed ? (
        <Outcome testId="roster-said" ok={false}>
          {failed}
        </Outcome>
      ) : null}

      {preview && !applied ? (
        <div className="mt-4 space-y-2" data-testid="roster-preview-result">
          <p className="text-body text-content-base">
            The register accounts for{" "}
            <span className="text-content-strong">{preview.employees_seen}</span>{" "}
            {peopleWord(preview.employees_seen)}, and{" "}
            <span className="text-content-strong">{preview.union_members_proved}</span>{" "}
            of them had union dues deducted — which proves membership.
          </p>

          {fills.length === 0 ? (
            // ⚠️ Written, and it distinguishes the two reasons for nothing to
            // do. "No changes" with no explanation would read identically to a
            // reconcile that found no register at all.
            <p className="text-body-sm text-content-muted" data-testid="roster-nothing-to-fill">
              {preview.employees_seen === 0
                ? "No people found. Load a register in step 2 first — there is nothing to read from yet."
                : "The roster already knows everything this register could tell it. Nothing to create."}
            </p>
          ) : (
            <>
              <p className="text-body-sm text-content-base" data-testid="roster-fills">
                It would fill in <span className="text-content-strong">{fills.length}</span>{" "}
                blank {fills.length === 1 ? "field" : "fields"}
                {fillFields.size > 0 ? ` (${[...fillFields].sort().join(", ")})` : ""} for{" "}
                {new Set(fills.map((p) => p.emp_id)).size}{" "}
                {peopleWord(new Set(fills.map((p) => p.emp_id)).size)}.
              </p>
              <Confirm
                testId="roster-apply"
                trigger="Create the employee list"
                confirmLabel="Create it"
                busy={busy}
                consequence={
                  <>
                    This writes the <strong>{fills.length}</strong> blank{" "}
                    {fills.length === 1 ? "field" : "fields"} above onto the
                    payroll roster. Nothing that already has a value is touched,
                    and the {preview.conflicts.length} disagreement
                    {preview.conflicts.length === 1 ? "" : "s"} below{" "}
                    {preview.conflicts.length === 1 ? "is" : "are"} left for you
                    to settle.
                  </>
                }
                onConfirm={() => run(true)}
              />
            </>
          )}

          {preview.conflicts.length > 0 ? (
            <div className="mt-2" data-testid="roster-conflicts">
              <p className="text-body-sm text-status-error">
                {preview.conflicts.length} disagreement
                {preview.conflicts.length === 1 ? "" : "s"} — not written, for you to settle:
              </p>
              <ul className="mt-1 space-y-1 text-body-sm text-content-muted">
                {preview.conflicts.map((c) => (
                  <li key={`${c.emp_id}:${c.field}`}>
                    {c.emp_id} · {c.field}: register says “{c.register_says}”, the
                    roster says “{c.roster_says ?? "nothing"}”
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {Object.keys(preview.ambiguous_names).length > 0 ? (
            <p className="text-body-sm text-content-muted" data-testid="roster-ambiguous">
              {Object.keys(preview.ambiguous_names).length} employee
              {Object.keys(preview.ambiguous_names).length === 1 ? "" : "s"} printed
              under more than one name. Reported, never merged.
            </p>
          ) : null}
        </div>
      ) : null}

      {applied ? (
        <div className="mt-4" data-testid="roster-applied">
          <p className="text-body text-content-base">
            {applied.applied.length === 0 ? (
              "Nothing was written — there was nothing left to fill in."
            ) : (
              <>
                Created{" "}
                <span className="text-content-strong">{applied.applied.length}</span>{" "}
                {applied.applied.length === 1 ? "entry" : "entries"} on the payroll
                roster for{" "}
                {new Set(applied.applied.map((p) => p.emp_id)).size}{" "}
                {peopleWord(new Set(applied.applied.map((p) => p.emp_id)).size)}.
              </>
            )}
          </p>
          <p className="mt-1 text-body-sm text-content-muted">
            {applied.conflicts.length === 0
              ? "No disagreements were found, so nothing is waiting on you."
              : `${applied.conflicts.length} disagreement${
                  applied.conflicts.length === 1 ? "" : "s"
                } were left untouched and still need settling.`}
          </p>
        </div>
      ) : null}
    </section>
  )
}

// ─── the page ────────────────────────────────────────────────────────────────


// ─── (4) the union form's own settings ───────────────────────────────────────

/** The four facts the R-115's header and deadline come from.
 *
 * ⚠️ **ALL FOUR ARE BLANK BY DEFAULT AND STAY BLANK UNTIL SOMEBODY SETS
 * THEM.** A defaulted union local would print ONE licensee's local on ANOTHER
 * licensee's filed form; a defaulted deadline is a date nobody agreed to.
 * Both are the shape CLAUDE.md §5 names — a plausible value nobody measured,
 * which reads as data. "Not set" is the honest state and is also what gets
 * somebody to go and set it.
 *
 * ⚠️ **ONLY EDITED FIELDS ARE SENT.** The endpoint treats an omitted field as
 * unchanged and an empty one as a clear, so saving the due date alone must
 * not carry three empty strings along with it — that would wipe the local.
 */
/** Outcomes that mean the message got in. Everything else is a refusal and is
 *  surfaced at the TOP of the card rather than buried in the list — a refusal
 *  nobody reads is a refusal nobody acts on. */
const INBOUND_OK = new Set(["accepted", "duplicate"])

/** Plain words for each outcome. ⚠️ The server's `reason` carries the specifics
 *  and is always shown; this is only the short label beside it, so a code the
 *  client has never heard of degrades to the code itself rather than to
 *  "unknown error". */
const OUTCOME_WORDS: Record<string, string> = {
  accepted: "Accepted",
  duplicate: "Already had this file",
  refused_unknown_address: "Sent to an address we never issued",
  refused_address_retired: "Sent to the old address",
  refused_switch_off: "Payroll data is off",
  refused_no_allowed_senders: "No allowed senders set",
  refused_sender_not_allowed: "Sender not allowed",
  refused_authentication: "Failed the sender checks",
  refused_attachment_type: "Not a PDF, CSV or XLS",
  refused_attachment_too_large: "Too large",
  refused_unrecognised_attachment: "Not one of Payentry's reports",
  refused_no_attachment: "Nothing attached",
  refused_storage_unavailable: "We could not store the file",
  refused_upload: "An upload was refused",
}

function InboundEmailCard({ enabled }: { enabled: boolean | null }) {
  const [loaded, setLoaded] = useState<Loaded<InboundSettings>>(null)
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null)
  const [copied, setCopied] = useState(false)
  const [draft, setDraft] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    getInboundSettings()
      .then((v) => live && setLoaded(v))
      .catch(() => live && setLoaded(false))
    return () => {
      live = false
    }
  }, [])

  async function act(fn: () => Promise<InboundSettings>, ok: string) {
    setBusy(true)
    setSaid(null)
    try {
      setLoaded(await fn())
      setSaid({ ok: true, text: ok })
    } catch (err) {
      setSaid({ ok: false, text: failureText(err) })
    } finally {
      setBusy(false)
    }
  }

  async function copy() {
    if (!loaded || !loaded.address) return
    try {
      await navigator.clipboard.writeText(loaded.address)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      // ⚠️ SAID, NOT SWALLOWED. Clipboard access can be denied, and a Copy
      // button that silently does nothing leaves a person believing they hold
      // the address. The address is on screen and selectable either way.
      setSaid({
        ok: false,
        text: "The browser would not give us the clipboard. Select the address and copy it.",
      })
    }
  }

  const senders = draft === null ? (loaded ? loaded.allowed_senders.join("\n") : "") : draft
  const problems = loaded
    ? loaded.messages.filter((m) => !INBOUND_OK.has(m.outcome))
    : []
  const findings = loaded ? loaded.messages.flatMap((m) => m.findings) : []

  return (
    <section
      aria-label="Inbound payroll email"
      data-testid="setup-inbound"
      className={CARD}
    >
      <h2 className="text-h4 text-content-strong">
        5 · Let Payentry email the reports
      </h2>
      <p className="mt-2 text-body-sm text-content-muted">
        Payentry sends to this address and the week files itself. The upload
        cards stay available — email is another way a file arrives, not a
        replacement.
      </p>

      {/* ⚠️ `=== false`, NOT `!enabled`. `null` means loading OR unreadable,
          and `!null` is true — so the first version of this card announced
          "payroll data is off for this company" whenever the switch could not
          be read. That is the exact guess the `enabled` comment below the
          cards warns against, and a vitest case caught it. */}
      {enabled === false && (
        <p className="mt-3 text-body text-content-base" data-testid="inbound-blocked">
          Payroll data is off for this company, so nothing emailed here would be
          accepted. Turn it on above first.
        </p>
      )}

      {loaded === null && (
        <p className="mt-3 text-body text-content-muted">Reading the settings…</p>
      )}
      {loaded === false && (
        <p className="mt-3 text-body text-content-base" data-testid="inbound-unreadable">
          The inbound email settings could not be read. Nothing has been
          changed.
        </p>
      )}

      {loaded && (
        <div className="mt-4 space-y-5">
          {/* ── refusals and findings, at the top, in plain words ── */}
          {(problems.length > 0 || findings.length > 0) && (
            <div
              data-testid="inbound-attention"
              className="rounded-lg border border-border-strong bg-surface-sunken p-3"
            >
              <p className="text-body-sm text-content-strong">
                {problems.length > 0
                  ? `${problems.length} message${problems.length === 1 ? "" : "s"} did not get in.`
                  : "Something worth knowing about a message that did get in."}
              </p>
              <ul className="mt-2 space-y-1">
                {problems.slice(0, 5).map((m) => (
                  <li key={m.id} className="text-body-sm text-content-base">
                    {OUTCOME_WORDS[m.outcome] ?? m.outcome} — {m.reason}
                  </li>
                ))}
                {findings.slice(0, 5).map((f, i) => (
                  <li key={`f${i}`} className="text-body-sm text-content-base">
                    {f.detail}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* ── the address ── */}
          <div>
            <span className="text-body-sm text-content-base">
              The address to put in Payentry
            </span>
            {loaded.address ? (
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <code
                  data-testid="inbound-address"
                  className="select-all rounded-lg border border-border-subtle bg-surface-sunken px-2 py-1 text-body-sm text-content-strong"
                >
                  {loaded.address}
                </code>
                <button type="button" className={BUTTON} onClick={copy}>
                  {copied ? "Copied" : "Copy"}
                </button>
                <Confirm
                  testId="inbound-replace"
                  trigger="Make a new address"
                  confirmLabel="Replace the address"
                  consequence="The address above stops working the moment this is done. Anything Payentry sends to it afterwards will be refused and recorded as sent to the old address, and you will have to paste the new one into Payentry's scheduled reports."
                  busy={busy}
                  onConfirm={() =>
                    act(
                      () => issueInboundAddress(true),
                      "A new address was issued. Paste it into Payentry; the old one no longer works.",
                    )
                  }
                />
              </div>
            ) : (
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <p className="text-body text-content-base" data-testid="inbound-no-address">
                  No address yet.
                </p>
                <button
                  type="button"
                  className={BUTTON}
                  disabled={busy}
                  data-testid="inbound-create"
                  onClick={() =>
                    act(
                      () => issueInboundAddress(false),
                      "The address is ready. Copy it into Payentry's scheduled reports.",
                    )
                  }
                >
                  Create the address
                </button>
              </div>
            )}
          </div>

          {/* ── the allow-list ── */}
          <div>
            <label className="block">
              <span className="text-body-sm text-content-base">
                Allowed senders — one per line
              </span>
              <textarea
                value={senders}
                disabled={busy}
                rows={3}
                spellCheck={false}
                data-testid="inbound-senders"
                placeholder="reports@payentry.com"
                onChange={(e) => setDraft(e.target.value)}
                className="mt-1 w-full rounded-lg border border-border-subtle bg-surface-sunken px-2 py-1 font-mono text-body-sm text-content-strong"
              />
            </label>
            <p className="mt-1 text-body-sm text-content-muted">
              {loaded.allowed_senders.length === 0
                ? "Empty, so nothing is accepted. Add Payentry's sending address — a whole domain is written @payentry.com."
                : "Only these senders are accepted. A whole domain is written @payentry.com."}
            </p>
            {draft !== null && (
              <button
                type="button"
                className={`${BUTTON} mt-2`}
                disabled={busy}
                data-testid="inbound-save-senders"
                onClick={() =>
                  act(async () => {
                    const next = await setInboundAllowedSenders(
                      draft.split("\n").map((l) => l.trim()).filter(Boolean),
                    )
                    setDraft(null)
                    return next
                  }, "Saved.")
                }
              >
                Save the senders
              </button>
            )}
          </div>

          {/* ── what we take ── */}
          <p className="text-body-sm text-content-muted" data-testid="inbound-limits">
            PDF, CSV and XLS up to{" "}
            {Math.round(loaded.max_attachment_bytes / (1024 * 1024))} MB each.
            {loaded.max_attachment_bytes_provenance.status === "assumed" && (
              <>
                {" "}
                That limit is a declared setting, not a measured one — it has
                not been checked against Payentry's real files or the provider's
                own ceiling.
              </>
            )}
          </p>

          {/* ── the last 20 ── */}
          <div>
            <span className="text-body-sm text-content-base">
              The last {loaded.messages.length === 0 ? 20 : loaded.messages.length} messages
            </span>
            {loaded.messages.length === 0 ? (
              <p className="mt-1 text-body text-content-muted" data-testid="inbound-log-empty">
                Nothing has arrived yet. This fills in once Payentry sends to
                the address above.
              </p>
            ) : (
              <ul className="mt-2 space-y-2" data-testid="inbound-log">
                {loaded.messages.map((m) => (
                  <li
                    key={m.id}
                    className="rounded-lg border border-border-subtle p-2"
                    data-testid={`inbound-row-${m.id}`}
                  >
                    <p className="text-body-sm text-content-strong">
                      {OUTCOME_WORDS[m.outcome] ?? m.outcome}
                      {m.source === "upload" ? " · an upload, not email" : ""}
                    </p>
                    <p className="text-body-sm text-content-muted">
                      {m.received_at ? new Date(m.received_at).toLocaleString() : "—"}
                      {m.from ? ` · ${m.from}` : ""}
                      {m.subject ? ` · ${m.subject}` : ""}
                    </p>
                    {m.reason && (
                      <p className="mt-1 text-body-sm text-content-base">{m.reason}</p>
                    )}
                    {m.attachments.length > 0 && (
                      <ul className="mt-1 space-y-0.5">
                        {m.attachments.map((a, i) => (
                          <li key={i} className="text-body-sm text-content-muted">
                            {a.name}
                            {a.recognised_as
                              ? ` — ${a.recognised_as.replace(/_/g, " ")}`
                              : " — not recognised"}
                            {/* ⚠️ What the import DID, in the server's own
                                words. Card 5 is where somebody checks whether
                                Monday's email actually became a week. */}
                            {a.import?.detail && (
                              <>
                                {" · "}
                                <span className="text-content-base">
                                  {a.import.detail}
                                </span>
                              </>
                            )}
                            {/* ⚠️ Said explicitly, because an empty field
                                reads as "we lost it". The bytes going is the
                                retention rule working. */}
                            {a.import?.imported && a.storage_key === null && (
                              <span className="text-content-subtle">
                                {" · file deleted after reading; its fingerprint is kept"}
                              </span>
                            )}
                          </li>
                        ))}
                      </ul>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}

      {said && (
        <p
          className="mt-3 text-body-sm text-content-base"
          data-testid="inbound-said"
          role="status"
        >
          {said.text}
        </p>
      )}
    </section>
  )
}

function UnionFormCard({ enabled }: { enabled: boolean | null }) {
  const [loaded, setLoaded] = useState<UnionFormSettings | null>(null)
  const [draft, setDraft] = useState<Partial<Record<keyof UnionFormSettings, string>>>({})
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null)

  useEffect(() => {
    let alive = true
    getUnionFormSettings()
      .then((v) => alive && setLoaded(v))
      .catch(() => alive && setSaid({ ok: false, text: "The union form settings could not be read." }))
    return () => {
      alive = false
    }
  }, [])

  function value(key: keyof UnionFormSettings): string {
    if (key in draft) return draft[key] ?? ""
    const v = loaded?.[key]
    return v === null || v === undefined ? "" : String(v)
  }

  async function save() {
    if (Object.keys(draft).length === 0) return
    setBusy(true)
    setSaid(null)
    try {
      const next = await setUnionFormSettings(draft)
      setLoaded(next)
      setDraft({})
      setSaid({
        ok: true,
        text: next.changed
          ? "Saved. The union form's header reads from these."
          : "No change — nothing was recorded.",
      })
    } catch (err) {
      setSaid({ ok: false, text: failureText(err) })
    } finally {
      setBusy(false)
    }
  }

  const FIELDS: { key: keyof UnionFormSettings; label: string; hint: string }[] = [
    { key: "payroll_union_local", label: "Local", hint: "e.g. 14532-17" },
    { key: "payroll_union_plant", label: "Plant", hint: "the plant named on the form" },
    { key: "payroll_form_completed_by", label: "Completed by",
      hint: "who signs it, with a phone number and email" },
    { key: "payroll_union_form_due_day", label: "Due day",
      hint: "day of the month AFTER the period; leave blank until the union says" },
  ]

  return (
    <section aria-label="Union form settings" data-testid="setup-union-form" className={CARD}>
      <h2 className="text-h4 text-content-strong">4 · The union form&rsquo;s header</h2>
      <p className="mt-2 text-body-sm text-content-muted">
        The R-115 prints these. They are blank until set, and a blank prints as
        &ldquo;Not set&rdquo; rather than as another company&rsquo;s details.
      </p>

      {/* ⚠️ `=== false`, NOT `!enabled` — corrected 2026-12-07, found while
          card 5 made the identical mistake. `null` means loading OR
          unreadable and `!null` is true, so this announced "payroll data is
          off for this company" whenever the switch could not be read: a
          guess, stated as a fact, about the one thing the comment under these
          cards says must never be guessed. Cards 2 and 3 already used
          `=== false`; this card and card 5 were the two that did not. */}
      {enabled === false && (
        <p className="mt-3 text-body text-content-base" data-testid="union-form-blocked">
          Payroll data is off for this company, so there is no form to head.
          Turn it on above first.
        </p>
      )}

      {loaded === null ? (
        <p className="mt-3 text-body text-content-muted">Reading the settings…</p>
      ) : (
        <div className="mt-4 space-y-3">
          {FIELDS.map((f) => (
            <label key={f.key} className="block" data-testid={`union-field-${f.key}`}>
              <span className="text-body-sm text-content-base">{f.label}</span>
              <input
                value={value(f.key)}
                disabled={busy}
                placeholder="Not set"
                aria-label={f.label}
                onChange={(e) =>
                  setDraft((d) => ({ ...d, [f.key]: e.target.value }))
                }
                className="mt-1 block w-full border-b border-border-base bg-transparent
                           py-1 text-body text-content-strong"
              />
              <span className="text-caption text-content-subtle">{f.hint}</span>
            </label>
          ))}
          <button
            type="button"
            disabled={busy || Object.keys(draft).length === 0}
            data-testid="union-form-save"
            onClick={save}
            className="text-body-sm underline underline-offset-2 disabled:opacity-50"
          >
            Save
          </button>
        </div>
      )}

      {said && <Outcome ok={said.ok} testId="union-form-outcome">{said.text}</Outcome>}
    </section>
  )
}

// ─── (6) where hours questions go ────────────────────────────────────────────

/**
 * ⚠️ **THIS CARD ROUTES QUESTIONS; IT DOES NOT GRANT ANYTHING.** Being the
 * default person and being able to answer are two separate facts, kept
 * separate on purpose: the permission is granted on the roles screen, per user,
 * and this card only says where the questions go. So it must be able to say
 * "Tom is set, and Tom cannot answer yet" — which is exactly the state an admin
 * lands in if they do this step first.
 */
function HoursQuestionsCard({ enabled }: { enabled: boolean | null }) {
  const [loaded, setLoaded] = useState<Loaded<HoursQuestionsSettings>>(null)
  const [choice, setChoice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null)

  useEffect(() => {
    let alive = true
    getHoursQuestions()
      .then((v) => alive && setLoaded(v))
      .catch(() => alive && setLoaded(false))
    return () => {
      alive = false
    }
  }, [])

  const settings = loaded === null || loaded === false ? null : loaded
  // ⚠️ The select is UNCONTROLLED-until-touched: `choice === null` means the
  // admin has not picked anything this visit, so it shows what is stored. A
  // `useState(settings?.default_user_id)` initialiser would freeze at the
  // first render, when settings is still null, and show "Nobody" over a
  // tenant that has somebody set.
  const selected = choice ?? settings?.default_user_id ?? ""
  const dirty = settings !== null && selected !== (settings.default_user_id ?? "")

  async function save() {
    if (!dirty) return
    setBusy(true)
    setSaid(null)
    try {
      const next = await setHoursQuestionsTo(selected || null)
      setLoaded(next)
      setChoice(null)
      setSaid({
        ok: true,
        text: next.default_user_id
          ? `Hours questions go to ${next.default_user_name}.`
          : "Nobody is set. Susan picks someone each time.",
      })
    } catch (e) {
      setSaid({ ok: false, text: failureText(e) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <section
      aria-label="Hours questions recipient"
      data-testid="setup-hours-questions"
      className={CARD}
    >
      <h2 className="text-h4 text-content-strong">
        6 · Hours questions go to
      </h2>
      <p className="mt-2 text-body-sm text-content-muted">
        When Susan asks about someone&rsquo;s hours, the question lands in this
        person&rsquo;s triage. She can still ask somebody else one time.
      </p>

      {/* `=== false`, not `!enabled` — see card 4's note. */}
      {enabled === false && (
        <p className="mt-3 text-body text-content-base" data-testid="hq-blocked">
          Payroll data is off for this company, so there are no hours to ask
          about yet. Turn it on above first. This setting is still safe to set.
        </p>
      )}

      {loaded === null ? (
        <p className="mt-3 text-body text-content-muted">Reading the setting…</p>
      ) : loaded === false ? (
        <p className="mt-3 text-body text-status-error" data-testid="hq-unreadable">
          This setting could not be read, so what it holds is unknown. It is not
          shown as empty, because empty is a real answer here and this is not
          it.
        </p>
      ) : settings === null ? null : (
        <div className="mt-4 space-y-3">
          <label className="block">
            <span className="text-body-sm text-content-base">Default person</span>
            <select
              value={selected}
              disabled={busy}
              aria-label="Default person for hours questions"
              data-testid="hq-select"
              onChange={(e) => setChoice(e.target.value)}
              className="mt-1 block w-full border-b border-border-base bg-transparent
                         py-1 text-body text-content-strong"
            >
              {/* ⚠️ NOT A PLACEHOLDER — "Nobody" is a choice with a stated
                  consequence, and the one this tenant starts in. */}
              <option value="">Nobody — Susan picks each time</option>
              {settings.users.map((u) => (
                <option key={u.user_id} value={u.user_id}>
                  {u.name}
                  {u.can_answer ? "" : " — cannot answer yet"}
                </option>
              ))}
            </select>
            <span className="text-caption text-content-subtle">
              Any active person can be picked. Asking is what lets them see that
              one person&rsquo;s hours for that one week.
            </span>
          </label>

          {/* The three states the server reports separately, each with its own
              next step. ⚠️ A single "something is wrong" line here would leave
              the admin with nothing to do. */}
          {settings.default_user_id && !settings.default_user_active && (
            <p className="text-body-sm text-status-error" data-testid="hq-gone">
              The person set here is no longer an active user. Pick somebody
              else.
            </p>
          )}
          {settings.default_user_id &&
            settings.default_user_active &&
            !settings.default_user_can_answer && (
              <p
                className="text-body-sm text-status-error"
                data-testid="hq-cannot-answer"
              >
                {settings.default_user_name} cannot answer yet. Give them{" "}
                <span className="font-plex-mono">{settings.permission_key}</span>{" "}
                on the roles screen — hours and punches only, never pay.
              </p>
            )}
          {!settings.default_user_id && (
            <p className="text-body-sm text-content-muted" data-testid="hq-nobody">
              {/* ⚠️ This line must ADD something to the option above it, which
                  already says "Susan picks each time". Saying that twice reads
                  as unfinished setup; what it says instead is that empty is a
                  finished state, which is the thing an admin needs to know
                  before leaving this card alone. */}
              Nobody is set. Susan picks from this list each time she asks,
              which is a complete setting rather than a step left undone.
            </p>
          )}

          <button
            type="button"
            disabled={busy || !dirty}
            data-testid="hq-save"
            onClick={save}
            className="text-body-sm underline underline-offset-2 disabled:opacity-50"
          >
            Save
          </button>
        </div>
      )}

      {said && <Outcome ok={said.ok} testId="hq-outcome">{said.text}</Outcome>}
    </section>
  )
}

export default function PayrollSetup() {
  const [sw, setSw] = useState<Loaded<DataSwitchState>>(null)

  useEffect(() => {
    let live = true
    getDataEnabled()
      .then((s) => live && setSw(s))
      .catch(() => live && setSw(false))
    return () => {
      live = false
    }
  }, [])

  // ⚠️ `null` while loading AND when unreadable, and the two are NOT collapsed
  // to `false`. The cards below use it to decide whether to say "the switch is
  // off, turn it on first" — a claim that would be a guess in either state.
  const enabled = sw ? sw.enabled : null

  return (
    <div className="space-y-6 p-6" data-testid="payroll-setup">
      <header className="space-y-1">
        <h1 className="text-h1 text-content-strong">Payroll setup</h1>
        <p className="text-body text-content-muted">
          Four steps, in order, done once per company. After them Susan's
          payroll screens show real figures instead of “no hours yet”, the
          fifth card lets Payentry deliver the reports itself, and the sixth
          says who her hours questions go to.
        </p>
      </header>

      <DataSwitchCard state={sw} onChanged={setSw} />
      <RegisterCard enabled={enabled} />
      <RosterCard enabled={enabled} />
      <UnionFormCard enabled={enabled} />
      <InboundEmailCard enabled={enabled} />
      <HoursQuestionsCard enabled={enabled} />
    </div>
  )
}
