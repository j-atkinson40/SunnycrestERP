/**
 * The weekly dues sheet Susan prints and sends — the workbook's Dues tab.
 *
 * James, 2026-12-14: *"Her workbook's weekly dues detail goes to Tom and her.
 * Today Bridgeable shows it on screen only, so this needs a print view."*
 *
 * ⚠️ **THE COLUMNS COME FROM THE SERVER.** `weekly_dues_detail` declares them,
 * and that declaration IS the workbook's Dues tab. A column list written here
 * would drift from the screen the first time either changed, and the two would
 * disagree about what the workbook says.
 *
 * ⚠️ **RECORD THE COPY, THEN PRINT.** If the record fails the print does not
 * happen — a sheet that left with no copy of it is the gap the copy exists to
 * close, and printing first would make that the common case whenever the
 * request failed. Lifted from `UnionFormCore.printForm`, deliberately: two
 * printable documents should not acquire two orderings.
 */
import { useCallback, useEffect, useRef, useState } from "react"

import {
  getWeeklyDuesSheet,
  postWeeklyDuesCopy,
  type WeeklyDuesSheet as Sheet,
} from "@/lib/payroll/focus-api"
import { failureText } from "@/lib/payroll/failure"
import { printOnly } from "@/lib/payroll/print"

export function WeeklyDuesSheet({
  weekId,
  canMarkSent,
  population,
}: {
  weekId: string
  /** ⚠️ From the server's permission answer, not re-derived here. Printing is
   *  reading; saying the sheet went to Tom is an assertion about the outside
   *  world and needs `payroll.approve`. */
  canMarkSent: boolean
  /** How many on the week owe nothing — the other half of the denominator.
   *  ⚠️ **IT USED TO LIVE ON THE PANE'S SUBTITLE**, where it sat above the
   *  input sheet as well and read as a fact about both. It belongs to this
   *  sheet: *"a dues figure whose population is invisible is exactly how six
   *  non-members stayed in it."* */
  population?: string
}) {
  const [sheet, setSheet] = useState<Sheet | null | false>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const [how, setHow] = useState("")
  const sheetRef = useRef<HTMLDivElement>(null)

  const load = useCallback(async () => {
    try {
      setSheet(await getWeeklyDuesSheet(weekId))
    } catch {
      setSheet(false)
    }
  }, [weekId])

  useEffect(() => {
    void load()
  }, [load])

  async function act(run: () => Promise<void>) {
    setBusy(true)
    setFailed(null)
    try {
      await run()
    } catch (e) {
      setFailed(failureText(e))
    } finally {
      setBusy(false)
    }
  }

  if (sheet === null) {
    return <p className="py-3 text-body-sm text-content-muted">Loading the dues sheet…</p>
  }
  if (sheet === false) {
    return (
      <p className="py-3 text-body-sm text-status-error" data-testid="weekly-dues-failed">
        The dues sheet could not be read.
      </p>
    )
  }
  if (sheet.members.length === 0) {
    /* ⚠️ Said, not blank. "No members yet" and "the sheet failed to render"
       are the same screen otherwise. */
    return (
      <p className="py-3 text-body-sm text-content-muted" data-testid="weekly-dues-empty">
        No members on week {sheet.week_number} yet. The sheet fills in once the
        week has been calculated from its hours.
      </p>
    )
  }

  return (
    <div ref={sheetRef} data-testid="weekly-dues-sheet" className="dues-sheet">
      {/* ⚠️ Its own heading, because the pane holds two sheets and its title
          can only name one of them. */}
      <h3 className="text-h4 text-content-strong" data-testid="weekly-dues-heading">
        Week {sheet.week_number} dues
      </h3>
      <p className="mt-1 text-body-sm text-content-muted">
        Week ending {sheet.week_end_date} · checks dated {sheet.check_date} ·{" "}
        {sheet.members_paying} of {sheet.members_total} paying
        {population ? ` · ${population}` : ""}
      </p>

      <table className="mt-3 w-full text-body-sm" data-testid="weekly-dues-table">
        <thead>
          <tr className="text-micro uppercase tracking-wider text-content-muted">
            {sheet.columns.map((c) => (
              <th
                key={c.key}
                data-col={c.key}
                className={
                  c.key === "display_name" || c.key === "file_number" || c.key === "dept"
                    ? "px-2 py-1 text-left font-normal first:pl-0 last:pr-0"
                    : "px-2 py-1 text-right font-normal tabular-nums first:pl-0 last:pr-0"
                }
              >
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sheet.members.map((m, i) => (
            <tr
              key={String(m.employee_id ?? m.file_number ?? i)}
              className="border-t border-border-subtle"
              data-testid="weekly-dues-row"
            >
              {sheet.columns.map((c) => (
                <td
                  key={c.key}
                  data-col={c.key}
                  className={
                    c.key === "display_name" || c.key === "file_number" || c.key === "dept"
                      ? "px-2 py-1 text-content-strong first:pl-0 last:pr-0"
                      : "px-2 py-1 text-right tabular-nums first:pl-0 last:pr-0"
                  }
                >
                  {m[c.key] ?? "—"}
                </td>
              ))}
            </tr>
          ))}
          <tr
            className="border-t border-border-subtle font-medium"
            data-testid="weekly-dues-totals"
          >
            {sheet.columns.map((c, i) => (
              <td
                key={c.key}
                data-col={c.key}
                className={
                  i === 0
                    ? "px-2 py-1.5 text-content-strong first:pl-0"
                    : "px-2 py-1.5 text-right tabular-nums last:pr-0"
                }
              >
                {i === 0
                  ? "Total"
                  : c.key === "dues"
                    ? sheet.total_dues
                    : c.key === "dues_hours"
                      ? sheet.total_dues_hours
                      : c.key === "dues_wage"
                        ? sheet.total_dues_wage
                        : ""}
              </td>
            ))}
          </tr>
        </tbody>
      </table>

      {/* ⚠️ The formula in words, served with the numbers. The rule set is
          effective-dated, so a sheet that hard-coded "1.45%" would keep saying
          it after the rate changed. */}
      <p className="mt-3 text-caption text-content-muted" data-testid="weekly-dues-basis">
        {sheet.basis.sentence} Today: the lower of {sheet.basis.percent} of dues
        wage and {sheet.basis.cap_multiplier} × the cap hours, plus $
        {sheet.basis.per_hour} an hour. Rules in force from{" "}
        {sheet.basis.rule_set_effective}.
      </p>

      <div className="mt-5" data-testid="weekly-dues-deductions">
        <h4 className="text-body font-medium text-content-strong">
          Deductions to enter in Payentry
        </h4>
        <table className="mt-2 w-full text-body-sm">
          <tbody>
            {sheet.deductions.map((d) => (
              <tr
                key={String(d.file_number)}
                className="border-t border-border-subtle"
                data-testid="weekly-dues-deduction"
              >
                <td className="py-1 text-content-strong">{d.name}</td>
                <td className="py-1 text-right tabular-nums">{d.dues}</td>
              </tr>
            ))}
            <tr className="border-t border-border-subtle font-medium">
              <td className="py-1.5 text-content-strong">Total</td>
              <td className="py-1.5 text-right tabular-nums">{sheet.total_dues}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2" data-testid="weekly-dues-actions">
        <button
          type="button"
          data-testid="weekly-dues-print"
          disabled={busy}
          className="rounded-lg border border-border-subtle px-3 py-1.5 text-body-sm text-content-strong hover:bg-surface-raised disabled:opacity-50"
          onClick={() =>
            void act(async () => {
              await postWeeklyDuesCopy(weekId, "printed")
              printOnly(sheetRef.current)
            })
          }
        >
          Print
        </button>
        {canMarkSent ? (
          <>
            <input
              value={how}
              onChange={(e) => setHow(e.target.value)}
              placeholder="How it was sent"
              aria-label="How it was sent"
              data-testid="weekly-dues-how"
              className="rounded-lg border border-border-base bg-surface-raised px-2 py-1 text-body-sm"
            />
            <button
              type="button"
              data-testid="weekly-dues-mark-sent"
              /* ⚠️ Disabled without a method, because `record_copy` refuses
                 "sent" with no method — "a claim nobody can follow up". The
                 server check is the real one; this stops the pointless round
                 trip. */
              disabled={busy || !how.trim()}
              className="rounded-lg border border-border-subtle px-3 py-1.5 text-body-sm text-content-strong hover:bg-surface-raised disabled:opacity-50"
              onClick={() =>
                void act(async () => {
                  await postWeeklyDuesCopy(weekId, "marked_sent", { sentHow: how })
                  setHow("")
                })
              }
            >
              Mark as sent
            </button>
          </>
        ) : null}
      </div>
      {failed ? (
        <p className="mt-2 text-caption text-status-error" data-testid="weekly-dues-action-failed">
          {failed}
        </p>
      ) : null}
    </div>
  )
}
