/**
 * The week's input sheet — the workbook's `Input` tab, for paper.
 *
 * ⚠️ **THE SHEET SUSAN WORKS FROM.** James, 2026-12-16: *"it's the one she'll
 * miss most."* Measured against the real workbook rather than described:
 * departments 101, 201, 103, 106, 107, 108, 111 in that order, `s` where a
 * salaried person's REG hours would be, and a totals row.
 *
 * ⚠️ **EVERY FIGURE COMES FROM THE SERVER, INCLUDING THE TOTALS.** A page that
 * summed its own rows would be a second producer of the number Susan types
 * into Payentry, and the frozen copy records the server's — so the two could
 * differ with nothing saying which was printed.
 *
 * ⚠️ **COLUMNS THAT ARE EMPTY ALL WEEK ARE STILL SHOWN**, as the workbook does
 * (James). A column that vanished when it happened to be zero would make
 * Susan check whether she had missed something.
 */

import { useCallback, useEffect, useRef, useState } from "react"

import { failureText } from "@/lib/payroll/failure"
import { printOnly } from "@/lib/payroll/print"
import {
  getInputSheet,
  postInputSheetCopy,
  postWeekMisc,
  type InputSheet as Sheet,
  type InputSheetRow,
} from "@/lib/payroll/focus-api"

import "@/styles/weekly-dues-print.css"

/** Hours trimmed for paper. The column is Numeric(10,4) and "40.0000" on the
 *  one sheet somebody retypes is four characters of noise per cell. */
function hrs(v: string | null | undefined): string {
  if (v == null) return ""
  const n = Number(v)
  if (!Number.isFinite(n)) return String(v)
  return n === 0 ? "" : String(n)
}

function money(v: string | null | undefined): string {
  if (v == null) return ""
  const n = Number(v)
  if (!Number.isFinite(n)) return String(v)
  return n === 0 ? "" : n.toFixed(2)
}

/** ⚠️ `s` where the REG hours would be, which is what the workbook prints. */
function reg(row: InputSheetRow): string {
  return row.salaried ? "s" : hrs(row.reg_hrs)
}

const CELL: Record<string, (r: InputSheetRow) => string> = {
  dept: (r) => r.dept,
  file_number: (r) => r.file_number,
  display_name: (r) => r.display_name,
  reg_hrs: reg,
  ot_hrs: (r) => hrs(r.ot_hrs),
  personal_hrs: (r) => hrs(r.personal_hrs),
  sick_hrs: (r) => hrs(r.sick_hrs),
  bereavement_hrs: (r) => hrs(r.bereavement_hrs),
  winter_hrs: (r) => hrs(r.winter_hrs),
  misc_amt: (r) => money(r.misc_amt),
  vac_amt: (r) => money(r.vac_amt),
  vac_hrs: (r) => hrs(r.vac_hrs),
  union_dues: (r) => money(r.union_dues),
}

export function InputSheet({
  weekId,
  canEnterMisc,
}: {
  weekId: string
  /** ⚠️ From the Focus's own permission answer, not re-derived here — typing a
   *  commission onto the sheet is a write and needs `payroll.approve`. */
  canEnterMisc: boolean
}) {
  const [sheet, setSheet] = useState<Sheet | null | false>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const sheetRef = useRef<HTMLDivElement>(null)
  const [adding, setAdding] = useState<string | null>(null)
  const [amount, setAmount] = useState("")
  const [note, setNote] = useState("")

  const load = useCallback(async () => {
    try {
      setSheet(await getInputSheet(weekId))
    } catch {
      // ⚠️ `false` is "could not be read", not "an empty week".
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
    return (
      <p className="py-3 text-body-sm text-content-muted" data-testid="input-sheet-loading">
        Loading the input sheet&hellip;
      </p>
    )
  }
  if (sheet === false) {
    return (
      <p className="py-3 text-body-sm text-content-muted" data-testid="input-sheet-unread">
        The input sheet could not be read just now. That is not the same as an
        empty week.
      </p>
    )
  }

  return (
    <div ref={sheetRef} data-testid="input-sheet" className="dues-sheet">
      {/* ⚠️ **TWO TITLES, BECAUSE THE PAGE AND THE PANE ANSWER DIFFERENT
          QUESTIONS.** On paper the sheet stands alone on a desk beside the
          workbook, so it carries the workbook's own header line. On screen it
          sits under the dues sheet in one pane, and the pane's title used to
          be the only heading above it — "Week 44 dues · 12 of 12 paying",
          over a sheet that is not a dues report. */}
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h3
          className="text-body font-medium text-content-strong no-print"
          data-testid="input-sheet-heading"
        >
          Week {sheet.week_number} payroll input
        </h3>
        <h3
          className="hidden text-body font-medium text-content-strong print-only"
          data-testid="input-sheet-paper-heading"
        >
          SUNNYCREST INC. &middot; week {sheet.week_number}
        </h3>
        <span className="text-caption text-content-muted">
          week end {sheet.week_end_date} &middot; check date {sheet.check_date}
        </span>
      </header>

      <table className="mt-3 w-full text-caption" data-testid="input-sheet-table">
        <thead>
          <tr className="border-b border-border-base text-content-muted">
            {sheet.columns.map((c) => (
              <th
                key={c.key}
                data-col={c.key}
                className={
                  c.key === "display_name" || c.key === "dept"
                    ? "px-2 py-1 text-left font-medium first:pl-0 last:pr-0"
                    : "px-2 py-1 text-right font-medium tabular-nums first:pl-0 last:pr-0"
                }
              >
                {c.label}
              </th>
            ))}
            {canEnterMisc ? <th className="py-1 no-print" /> : null}
          </tr>
        </thead>
        <tbody>
          {sheet.groups.map((group) => (
            <>
              <tr key={`g-${group.dept}`} className="bg-surface-sunken">
                <td
                  colSpan={sheet.columns.length + (canEnterMisc ? 1 : 0)}
                  className="py-1 font-medium text-content-strong"
                  data-testid={`input-dept-${group.dept}`}
                >
                  {group.dept === "not recorded"
                    ? "Department not recorded"
                    : `Dept ${group.dept}`}
                </td>
              </tr>
              {group.rows.map((row) => (
                <tr
                  key={row.file_number}
                  className="border-b border-border-subtle"
                  data-testid={`input-row-${row.file_number}`}
                >
                  {sheet.columns.map((c) => (
                    <td
                      key={c.key}
                      data-col={c.key}
                      className={
                        c.key === "display_name" || c.key === "dept"
                          ? "px-2 py-1 text-left first:pl-0 last:pr-0"
                          : "px-2 py-1 text-right font-mono tabular-nums first:pl-0 last:pr-0"
                      }
                    >
                      {CELL[c.key]?.(row) ?? ""}
                      {c.key === "misc_amt" && row.misc_note ? (
                        <span className="ml-1 text-content-muted">
                          ({row.misc_note})
                        </span>
                      ) : null}
                    </td>
                  ))}
                  {canEnterMisc ? (
                    <td className="py-1 text-right no-print">
                      <button
                        type="button"
                        disabled={busy}
                        data-testid={`input-misc-${row.file_number}`}
                        className="rounded border border-border-subtle px-1.5 py-0.5 text-content-muted hover:text-content-strong disabled:opacity-50"
                        onClick={() => {
                          setAdding(row.file_number)
                          setAmount(
                            Number(row.misc_amt) ? row.misc_amt : "")
                          setNote(row.misc_note ?? "")
                        }}
                      >
                        misc $
                      </button>
                    </td>
                  ) : null}
                </tr>
              ))}
            </>
          ))}
          <tr className="font-medium" data-testid="input-sheet-totals">
            <td className="px-2 py-1 first:pl-0" />
            <td className="px-2 py-1" />
            <td className="px-2 py-1 text-left text-content-strong">TOTALS</td>
            {sheet.columns.slice(3).map((c) => (
              <td
                key={c.key}
                data-col={c.key}
                className="px-2 py-1 text-right font-mono tabular-nums last:pr-0"
              >
                {c.key.endsWith("_amt") || c.key === "union_dues"
                  ? money(sheet.totals[c.key])
                  : hrs(sheet.totals[c.key])}
              </td>
            ))}
            {canEnterMisc ? <td className="no-print" /> : null}
          </tr>
        </tbody>
      </table>

      {/* ⚠️ **WHAT THE SHEET COULD NOT ESTABLISH, ON THE SHEET.** A department
          it could not place and a pay type no column covers are both things a
          reader must know before trusting a zero. */}
      {/* ⚠️ **NAMED, AND THE REASON IS THE SERVER'S.** This paragraph used to
          end with a hardcoded sentence — *"The roster does not carry a
          department for anybody yet"* — which was true before r251 and false
          from the moment departments came off the register, printing under a
          sheet that showed seven of them. It now names the people and says
          what each is waiting for, and it disappears when there are none. */}
      {sheet.unplaced.length > 0 ? (
        <p className="mt-2 text-caption text-content-muted" data-testid="input-no-dept">
          {sheet.unplaced.length} of {sheet.row_count} could not be placed in a
          department, so they are grouped at the end:{" "}
          {sheet.unplaced
            .map((u) => `${u.display_name}: ${u.reason}`)
            .join("; ")}
          .
        </p>
      ) : null}
      {sheet.unbucketed_pay_types.length > 0 ? (
        <p className="mt-1 text-caption text-status-warning" data-testid="input-unbucketed">
          This week has hours in {sheet.unbucketed_pay_types.join(", ")}, which
          no column above covers. Those hours are in none of these totals.
        </p>
      ) : null}

      {adding ? (
        <div
          className="mt-3 rounded-lg border border-border-base bg-surface-raised p-3 no-print"
          data-testid="input-misc-form"
        >
          <p className="text-body-sm text-content-strong">
            Misc $ for {adding}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              placeholder="3500.00"
              data-testid="input-misc-amount"
              className="w-28 rounded-lg border border-border-subtle bg-surface-base px-2 py-1 text-caption"
            />
            <input
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="what it is"
              data-testid="input-misc-note"
              className="flex-1 rounded-lg border border-border-subtle bg-surface-base px-2 py-1 text-caption"
            />
            <button
              type="button"
              disabled={busy || !amount.trim() || !note.trim()}
              data-testid="input-misc-save"
              className="rounded-lg border border-border-subtle bg-surface-elevated px-2.5 py-1 text-caption text-content-strong disabled:opacity-50"
              onClick={() =>
                void act(async () => {
                  await postWeekMisc(weekId, adding, amount.trim(), note.trim())
                  setAdding(null)
                  setAmount("")
                  setNote("")
                  await load()
                })
              }
            >
              Record
            </button>
            <button
              type="button"
              className="text-caption text-content-muted"
              onClick={() => setAdding(null)}
            >
              Cancel
            </button>
          </div>
          {/* ⚠️ Said rather than enforced only by a disabled button: the server
              refuses a note-less amount, and a reader should know why. */}
          <p className="mt-1 text-caption text-content-muted">
            A note is required — &ldquo;$3,500&rdquo; with nothing beside it is
            unreadable six weeks later.
          </p>
        </div>
      ) : null}

      <div className="mt-4 flex flex-wrap items-center gap-2 no-print">
        <button
          type="button"
          disabled={busy}
          data-testid="input-sheet-print"
          className="rounded-lg border border-border-subtle bg-surface-elevated px-3 py-1.5 text-body-sm text-content-strong hover:border-border-strong disabled:opacity-50"
          onClick={() =>
            void act(async () => {
              // ⚠️ **RECORD THEN PRINT**, as the dues sheet does: a copy that
              // was taken after the dialog could be taken after an edit.
              await postInputSheetCopy(weekId, "printed")
              // ⚠️ Thirteen columns. Landscape is measured, not assumed:
              // see the walk, which asserts every column lands on the paper.
              printOnly(sheetRef.current, "landscape")
            })
          }
        >
          Print
        </button>
        {failed ? (
          <span className="text-caption text-status-error" data-testid="input-sheet-failed">
            {failed}
          </span>
        ) : null}
      </div>
    </div>
  )
}
