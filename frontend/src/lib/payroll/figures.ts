/**
 * Figures as a person reads them, not as the column stores them.
 *
 * ⚠️ **WRITTEN AFTER READING THE PERSON PANE'S OWN SCREENSHOT.** It shipped
 * reading `$22.5000 an hour`, `Hourly rate 22.5000` and `40.0000 h` — the raw
 * scale of `Numeric(10,4)`, rendered straight through. Every test passed,
 * because a test asserts the value and nobody had looked at the picture.
 *
 * ⚠️ **AND THE SAME LESSON WAS ALREADY WRITTEN DOWN, EIGHT FEET AWAY.**
 * `InputSheet.tsx` carries a local `hrs()` whose comment reads: *"The column
 * is Numeric(10,4) and '40.0000' on the one sheet somebody retypes is four
 * characters of noise per cell."* That is this defect, diagnosed, fixed, and
 * commented — on a different surface, by a function nothing else could reach.
 * A fix that lives in one component is a fix the next component re-discovers.
 *
 * `InputSheet`'s pair and `panes.tsx`'s `$${v}` are the same two functions and
 * consolidate here in PR 2 — they are load-bearing for the printed sheets,
 * which have their own goldens and their own walk.
 */

/** A money figure at two decimals, with the sign a person expects. */
export function money(v: string | number | null | undefined): string {
  if (v == null || v === "") return "—"
  const n = Number(v)
  if (!Number.isFinite(n)) return String(v)
  return `$${n.toFixed(2)}`
}

/**
 * Hours, trimmed.
 *
 * ⚠️ **TWO DECIMALS, NOT `String(n)`.** The input sheet's `hrs()` drops the
 * trailing zeros entirely — right for a column somebody retypes, wrong for a
 * column being read down, where `40` over `37.5` over `40` does not line up.
 * These are tabular-nums figures in a right-aligned column.
 */
export function hours(v: string | number | null | undefined): string {
  if (v == null || v === "") return "—"
  const n = Number(v)
  if (!Number.isFinite(n)) return String(v)
  return n.toFixed(2)
}

/**
 * A stored `YYYY-MM-DD` as a date a person reads, with NO timezone shift.
 *
 * ⚠️ **PARSED BY HAND RATHER THAN BY `new Date(s)`.** `new Date("2026-01-29")`
 * is parsed as UTC midnight and rendered in local time, which west of
 * Greenwich is the 28th. A leaving date that reads one day early on a payroll
 * screen is the kind of wrong that gets argued about rather than noticed.
 */
export function readableDate(v: string | null | undefined): string | null {
  if (!v) return null
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(v)
  if (!m) return v
  const [, y, mo, d] = m
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
  const month = MONTHS[Number(mo) - 1]
  if (!month) return v
  return `${month} ${Number(d)}, ${y}`
}
