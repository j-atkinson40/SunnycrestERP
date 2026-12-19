/**
 * Everyone on the payroll roster — including the people no week reaches.
 *
 * ⚠️ **WHY A LIST AT ALL.** Until 2026-12-19 the only way to a person was the
 * week table, which lists people with hours that week. Six people whose
 * status needed recording had not been paid for months, so nothing could open
 * them. The list is the entrance that does not depend on the week.
 *
 * ⚠️ **IT SHOWS WHAT MAKES SOMEBODY WORTH LOOKING AT**, which is the last
 * paid date beside a status nobody has recorded. On production all 30 rows
 * carry `payroll_status = NULL` and `active = true`, so a column headed
 * "active" would have read as thirty people at work — six of whom left.
 */
import { useEffect, useMemo, useState } from "react"

import { readableDate } from "@/lib/payroll/figures"
import { listPeople, type PersonRow } from "@/lib/payroll/focus-api"

/** Plain words for a stored status. ⚠️ `null` is not "active". */
export function statusLabel(p: PersonRow): string {
  if (p.payroll_status === "left") return "Left"
  if (p.payroll_status === "workers_comp") return "On workers' comp"
  if (p.payroll_status === "leave") return "On leave"
  if (p.payroll_status === "active") return "Working"
  return "Not recorded"
}

/** How long ago they were last paid, in weeks, or null if never. */
export function weeksSincePaid(lastPaid: string | null,
                               today: Date): number | null {
  if (!lastPaid) return null
  const then = new Date(`${lastPaid}T00:00:00`)
  if (Number.isNaN(then.getTime())) return null
  return Math.floor((today.getTime() - then.getTime()) / (7 * 86_400_000))
}

export function PeopleList({
  onOpen,
  /** ⚠️ Injected so a test states the day rather than reading the clock —
   *  "not paid for 11 weeks" is a claim about a date, and a test that took
   *  today from the machine would assert against itself. */
  today = new Date(),
}: {
  onOpen: (employeeId: string, displayName: string) => void
  today?: Date
}) {
  const [people, setPeople] = useState<PersonRow[] | null | false>(null)

  useEffect(() => {
    let alive = true
    listPeople()
      .then((p) => { if (alive) setPeople(p) })
      .catch(() => { if (alive) setPeople(false) })
    return () => { alive = false }
  }, [])

  const rows = useMemo(() => people || [], [people])

  if (people === null) {
    return <p className="py-3 text-body-sm text-content-muted"
              data-testid="people-loading">Loading the roster…</p>
  }
  if (people === false) {
    return (
      <p className="py-3 text-body-sm text-content-muted" data-testid="people-unread">
        The roster could not be read just now.
      </p>
    )
  }

  return (
    <div data-testid="people-list">
      <p className="pb-2 text-caption text-content-muted">
        {rows.length} on the roster · everyone, not only this week
      </p>
      <table className="w-full text-body-sm">
        <thead>
          <tr className="text-micro uppercase tracking-wider text-content-muted">
            <th className="py-1 text-left font-normal">Name</th>
            <th className="py-1 text-left font-normal">Dept</th>
            <th className="py-1 text-left font-normal">Union</th>
            <th className="py-1 text-left font-normal">Status</th>
            <th className="py-1 text-right font-normal">Last paid</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => {
            const weeks = weeksSincePaid(p.last_paid, today)
            // ⚠️ Four weeks is the same threshold the "missing member"
            // question uses, so the list and the question agree about who
            // looks absent.
            const stale = weeks !== null && weeks >= 4
              && p.payroll_status === null
            return (
              <tr key={p.employee_id} className="border-t border-border-subtle">
                <td className="py-1">
                  <button
                    type="button"
                    data-testid={`person-${p.file_number}`}
                    className="text-left text-content-strong underline decoration-border-base underline-offset-2 hover:text-content-strong"
                    onClick={() => onOpen(p.employee_id, p.display_name)}
                  >
                    {p.display_name} · #{p.file_number}
                  </button>
                </td>
                <td className="py-1 text-content-muted">{p.dept ?? "—"}</td>
                <td className="py-1 text-content-muted">
                  {p.is_union_member ? "Yes" : "No"}
                </td>
                {/* ⚠️ **THE DATE BELONGS BESIDE THE STATUS, NOT ONLY IN THE
                    PANE.** James is about to record six leavers with six
                    different dates; a column reading "Left" six times cannot
                    confirm any of them, and the date is already in the row. */}
                <td className="py-1 text-content-muted">
                  {statusLabel(p)}
                  {p.payroll_status_since ? (
                    <span className="block text-caption text-content-subtle"
                          data-testid={`since-${p.file_number}`}>
                      since {readableDate(p.payroll_status_since)}
                    </span>
                  ) : null}
                </td>
                <td className="py-1 text-right tabular-nums text-content-muted">
                  {p.last_paid ?? "never"}
                  {stale ? (
                    <span className="block text-caption text-status-warning"
                          data-testid={`stale-${p.file_number}`}>
                      {weeks} weeks ago, no status recorded
                    </span>
                  ) : null}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
