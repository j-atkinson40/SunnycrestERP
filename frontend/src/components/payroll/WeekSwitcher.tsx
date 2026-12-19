/**
 * Moving between payroll weeks, from inside the week.
 *
 * ⚠️ **THIS EXISTS BECAUSE THE FOCUS HAD ONE ENTRANCE AND IT MOVED EVERY
 * SATURDAY.** Measured in production 2026-12-18 as the payroll-only user:
 * typing `payroll` opened the week being processed and there was no control
 * to reach any other. Week 44 had imported hours and open questions and could
 * be reached only by a URL nobody had been given. CLAUDE.md §1a asks every
 * surface for its entrances; this one's had a shelf life of six days.
 *
 * ⚠️ **PREVIOUS AND NEXT WALK THE LIST, NOT THE CALENDAR.** Stepping by seven
 * days would march through weeks that have no data and no row, which is a
 * reasonable thing to arrive at by asking for it and a poor thing to be given
 * by pressing Previous four times. The list is the server's, so what the
 * arrows reach is exactly what the picker offers.
 *
 * ⚠️ **NAVIGATION IS A URL CHANGE, NOT LOCAL STATE.** The week has to survive
 * a reload and be linkable — James, 2026-12-18: "so a week can be linked and
 * reloaded." Setting state would make the back button lie.
 */
import { useMemo, useState } from "react"

import { type WeekIndexRow } from "@/lib/payroll/focus-api"

/** What the picker says about a week, in one short phrase.
 *
 * ⚠️ **THE QUESTION COUNT COMES FIRST WHEN THERE IS ONE**, because it is the
 * only state here that asks somebody to do something. "Approved · 2 questions"
 * would bury it behind a word that means finished.
 */
export function weekStateLabel(w: WeekIndexRow): string {
  if (w.open_questions > 0) {
    return `${w.open_questions} question${w.open_questions === 1 ? "" : "s"}`
  }
  if (w.status === "awaiting_hours") return "no hours"
  if (w.status === "approved") return "approved"
  if (w.status === "calculated") return "calculated"
  if (w.status === "imported") return "hours in"
  // ⚠️ An unknown status is SHOWN, not swallowed. A new one added server-side
  // should look unfamiliar rather than silently read as "imported".
  return w.status
}

export function hrefForWeek(w: WeekIndexRow): string {
  return `/home?focus=weekly-payroll&week_end=${encodeURIComponent(w.week_end_date)}`
}

export function WeekSwitcher({
  weekEndDate,
  weekNumber,
  weeks,
  onGo,
}: {
  /** The week being shown, as the server spells it. */
  weekEndDate: string
  /** ⚠️ **THE FOCUS'S OWN NUMBER, FOR A WEEK THAT IS NOT IN THE INDEX.** The
   *  index lists weeks with rows plus the current one; a week reached by
   *  asking for it — "nov 3" — may be neither. Found in the walk on
   *  2026-12-18: the button on week 45 read "Weeks", so the one control
   *  naming the week named nothing on exactly the screen reached by a phrase
   *  whose reading the user most needs to check. */
  weekNumber: number
  /** ⚠️ **THE LIST IS THE FOCUS'S, NOT THIS COMPONENT'S.** It used to be
   *  fetched here. The Focus needs the same list to answer a different
   *  question — has this tenant EVER had a week of hours — and two components
   *  fetching the same thing is two answers that can disagree. `null` is "not
   *  read yet", `false` is "could not be read"; collapsing those into an
   *  empty array would render a dead picker claiming a one-week tenant. */
  weeks: WeekIndexRow[] | null | false
  /** ⚠️ Injected so the Focus owns navigation and this stays renderable in a
   *  test without a router. The caller passes `navigate`. */
  onGo: (href: string) => void
}) {
  const [open, setOpen] = useState(false)

  const { here, newer, older } = useMemo(() => {
    if (!weeks || weeks.length === 0) {
      return { here: -1, newer: null, older: null }
    }
    // Newest first, so the NEWER week is the previous index.
    const i = weeks.findIndex((w) => w.week_end_date === weekEndDate)
    return {
      here: i,
      newer: i > 0 ? weeks[i - 1] : null,
      older: i >= 0 && i < weeks.length - 1 ? weeks[i + 1] : null,
    }
  }, [weeks, weekEndDate])

  if (weeks === false) {
    return (
      <p className="text-caption text-content-muted" data-testid="week-switcher-unread">
        The list of weeks could not be read, so there is no way to step to
        another one just now. This week is unaffected.
      </p>
    )
  }
  if (weeks === null) return null

  return (
    <div className="flex items-center gap-1" data-testid="week-switcher">
      {/* ⚠️ **OLDER IS "PREVIOUS".** In payroll a previous week is an earlier
          one; the list is newest-first, so Previous moves DOWN it. Getting
          this backwards would be invisible on a tenant with two weeks. */}
      <button
        type="button"
        data-testid="week-previous"
        disabled={!older}
        aria-label={older ? `Previous week: week ${older.week_number}` : "No earlier week"}
        className="rounded border border-border-subtle px-2 py-1 text-body-sm text-content-strong hover:border-border-strong disabled:opacity-40"
        onClick={() => older && onGo(hrefForWeek(older))}
      >
        ←
      </button>
      <button
        type="button"
        data-testid="week-picker-open"
        aria-expanded={open}
        className="rounded border border-border-subtle px-2 py-1 text-body-sm text-content-strong hover:border-border-strong"
        onClick={() => setOpen((v) => !v)}
      >
        Week {here >= 0 ? weeks[here].week_number : weekNumber} ▾
      </button>
      <button
        type="button"
        data-testid="week-next"
        disabled={!newer}
        aria-label={newer ? `Next week: week ${newer.week_number}` : "No later week"}
        className="rounded border border-border-subtle px-2 py-1 text-body-sm text-content-strong hover:border-border-strong disabled:opacity-40"
        onClick={() => newer && onGo(hrefForWeek(newer))}
      >
        →
      </button>

      {open ? (
        <ul
          data-testid="week-picker"
          className="absolute z-30 mt-2 max-h-80 w-80 overflow-y-auto rounded-lg border border-border-subtle bg-surface-raised shadow-level-2"
          style={{ top: "100%" }}
        >
          {weeks.map((w) => (
            <li key={w.week_end_date}>
              <button
                type="button"
                data-testid={`week-option-${w.week_number}`}
                aria-current={w.week_end_date === weekEndDate ? "true" : undefined}
                className={
                  "flex w-full items-baseline justify-between gap-3 px-3 py-2 text-left text-body-sm hover:bg-accent-subtle "
                  + (w.week_end_date === weekEndDate
                    ? "bg-accent-subtle text-content-strong"
                    : "text-content-base")
                }
                onClick={() => { setOpen(false); onGo(hrefForWeek(w)) }}
              >
                <span>
                  Week {w.week_number}
                  {w.is_current ? " · this week" : ""}
                  <span className="block text-caption text-content-muted">
                    {w.week_start_date} to {w.week_end_date}
                  </span>
                </span>
                <span className="shrink-0 text-caption text-content-muted">
                  {weekStateLabel(w)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}
