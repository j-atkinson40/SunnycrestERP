/**
 * The month's dues per member — the workbook's `Sheet1`, for paper.
 *
 * ⚠️ **DEDUCTED, NOT CALCULATED.** Every figure is what Payentry took, read
 * off the register's own `Union` lines. It is deliberately not our own dues:
 * the R-115 is filed against money that actually left, and the two diverge by
 * the pennies the register comparison reports every week.
 *
 * ⚠️ **THE TOTAL IS THE SERVER'S.** A page that summed its own rows would be a
 * second producer of the figure that must match the R-115's Total Remittance.
 */

import { useCallback, useEffect, useRef, useState } from "react"

import { failureText } from "@/lib/payroll/failure"
import { printOnly } from "@/lib/payroll/print"
import {
  getMonthlyDuesByMember,
  postMonthlyDuesCopy,
  type MonthlyDuesByMember,
} from "@/lib/payroll/focus-api"

import "@/styles/weekly-dues-print.css"

export function MonthlyDuesSheet({
  year,
  month,
}: {
  year: number
  month: number
}) {
  const [report, setReport] = useState<MonthlyDuesByMember | null | false>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const sheetRef = useRef<HTMLDivElement>(null)

  const load = useCallback(async () => {
    try {
      const got = await getMonthlyDuesByMember(year, month)
      // ⚠️ **A PAYLOAD WITHOUT `members` IS UNREADABLE, NOT A CRASH.** This
      // pane shares a surface with the R-115 form; `report.members.map` on an
      // absent array takes the whole Focus down, and a reader loses the form
      // as well as the list. Found by the union-form tests, whose `get` mock
      // answers every URL with the form's own payload.
      setReport(Array.isArray(got?.members) ? got : false)
    } catch {
      setReport(false)
    }
  }, [year, month])

  useEffect(() => {
    void load()
  }, [load])

  if (report === null) {
    return (
      <p className="py-3 text-body-sm text-content-muted" data-testid="monthly-dues-loading">
        Loading the month&rsquo;s dues&hellip;
      </p>
    )
  }
  if (report === false) {
    return (
      <p className="py-3 text-body-sm text-content-muted" data-testid="monthly-dues-unread">
        The month&rsquo;s dues could not be read just now. That is not the same
        as a month with none.
      </p>
    )
  }

  return (
    <div ref={sheetRef} data-testid="monthly-dues-sheet" className="dues-sheet">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-body font-medium text-content-strong">
          DATE: {report.month_name.toUpperCase()} {report.year}
        </h3>
        <span className="text-caption text-content-muted">
          {report.check_dates.length} check{" "}
          {report.check_dates.length === 1 ? "date" : "dates"} &middot;{" "}
          {report.first_check_date} to {report.last_check_date}
        </span>
      </header>

      {report.member_count === 0 ? (
        <p className="mt-3 text-body-sm text-content-muted" data-testid="monthly-dues-empty">
          No union dues were deducted on any check dated in{" "}
          {report.month_name} {report.year}. That is a real answer — the
          register for this month may not be loaded yet.
        </p>
      ) : (
        <table className="mt-3 w-full text-body-sm" data-testid="monthly-dues-table">
          <thead>
            <tr className="border-b border-border-base text-content-muted">
              <th className="py-1 text-left font-medium">NAME</th>
              <th className="py-1 text-right font-medium">DUES</th>
              <th className="py-1 text-right font-medium no-print">checks</th>
            </tr>
          </thead>
          <tbody>
            {report.members.map((m) => (
              <tr
                key={m.emp_id}
                className="border-b border-border-subtle"
                data-testid={`monthly-dues-${m.emp_id}`}
              >
                <td className="py-1 text-content-strong">{m.person}</td>
                <td className="py-1 text-right font-mono">{m.dues}</td>
                {/* ⚠️ Not on the paper. It is the first question a reader asks
                    of an odd figure — three checks in a four-check month is
                    somebody who missed one — and the workbook has no column
                    for it. */}
                <td className="py-1 text-right font-mono text-content-muted no-print">
                  {m.check_count}
                </td>
              </tr>
            ))}
            <tr className="font-medium" data-testid="monthly-dues-total">
              <td className="py-1 text-content-strong">TOTAL</td>
              <td className="py-1 text-right font-mono">{report.total_dues}</td>
              <td className="no-print" />
            </tr>
          </tbody>
        </table>
      )}

      <div className="mt-4 flex flex-wrap items-center gap-2 no-print">
        <button
          type="button"
          disabled={busy}
          data-testid="monthly-dues-print"
          className="rounded-lg border border-border-subtle bg-surface-elevated px-3 py-1.5 text-body-sm text-content-strong hover:border-border-strong disabled:opacity-50"
          onClick={async () => {
            setBusy(true)
            setFailed(null)
            try {
              await postMonthlyDuesCopy(year, month, "printed")
              printOnly(sheetRef.current)
            } catch (e) {
              setFailed(failureText(e))
            } finally {
              setBusy(false)
            }
          }}
        >
          Print
        </button>
        {failed ? (
          <span className="text-caption text-status-error" data-testid="monthly-dues-failed">
            {failed}
          </span>
        ) : null}
      </div>
    </div>
  )
}
