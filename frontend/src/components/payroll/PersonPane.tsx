/**
 * One person, reachable without a week.
 *
 * ⚠️ **THE SURFACE THE ROSTER CONTROLS NEVER HAD.** Measured on production
 * 2026-12-19: `EmployeeStatusRow` and `UnionMembershipRow` are both built and
 * tested, and both live inside a pane that opens off the week table — which
 * renders only when the week is calculated and lists only people with hours
 * THAT week. So the six people whose status needed recording, none paid for
 * months, could be reached by no route at all. A control for "this person has
 * left" that requires them to be on this week's payroll cannot be used for
 * its own purpose.
 *
 * ⚠️ **IT NAMES THE PERSON AND SHOWS WHAT A DECISION NEEDS.** James,
 * 2026-12-19: never just an id; last four weeks' hours, last paid, status,
 * union, department, rate. The same assembler serves the week's questions, so
 * a question and the pane it opens cannot disagree about the same person.
 */
import { useCallback, useEffect, useState } from "react"

import { getPerson, type Person } from "@/lib/payroll/focus-api"

import { hours, money, readableDate } from "@/lib/payroll/figures"

import { EmployeeStatusRow } from "./panes/EmployeeStatusRow"
import { UnionMembershipRow } from "./panes/UnionMembershipRow"

/** A fact and its value. `null` renders as "not recorded", never as a guess. */
function Fact({ label, value, note }: {
  label: string
  value: string | null | undefined
  note?: string
}) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-border-subtle py-1.5">
      <span className="text-caption text-content-muted">{label}</span>
      <span className="text-right text-body-sm text-content-strong">
        {value == null || value === "" ? (
          /* ⚠️ **SAID, NOT BLANK.** An empty cell reads as zero or as
             "nothing to say"; this is neither — it is a fact nobody has
             recorded, which is the state all 30 roster rows are in. */
          <span className="text-content-muted">not recorded</span>
        ) : value}
        {note ? (
          <span className="block text-caption text-content-muted">{note}</span>
        ) : null}
      </span>
    </div>
  )
}

export function PersonPane({
  employeeId,
  readOnly,
}: {
  employeeId: string
  readOnly: boolean
}) {
  const [person, setPerson] = useState<Person | null | false>(null)

  const load = useCallback(async () => {
    try {
      setPerson(await getPerson(employeeId))
    } catch {
      setPerson(false)
    }
  }, [employeeId])

  useEffect(() => { void load() }, [load])

  if (person === null) {
    return <p className="py-3 text-body-sm text-content-muted"
              data-testid="person-loading">Loading…</p>
  }
  if (person === false) {
    return (
      <p className="py-3 text-body-sm text-content-muted" data-testid="person-unread">
        This person could not be read just now.
      </p>
    )
  }

  const paid = person.recent_weeks
  return (
    <div data-testid="person-pane" className="space-y-4">
      <header>
        {/* ⚠️ **THE NAME, THEN THE NUMBER.** James: every question names the
            person, never just an id. The number is how payroll files them and
            is kept — but it follows the name rather than standing in for it. */}
        <h3 className="text-h4 text-content-strong" data-testid="person-name">
          {person.display_name} · #{person.file_number}
        </h3>
        {/* ⚠️ **THE RATE IS NOT REPEATED HERE.** It shipped on this line AND
            in the Facts row below, rendered two different ways — `$22.5000 an
            hour` up here, `22.5000` down there. One fact, two renderings, on
            one pane. The Facts section owns it. */}
        <p className="mt-1 text-caption text-content-muted">
          {person.dept ? `Department ${person.dept}` : "No department recorded"}
        </p>
      </header>

      <section aria-label="What the roster holds">
        <Fact label="Last paid" value={readableDate(person.last_paid)}
              note={person.last_paid ? undefined
                : "no check on any register"} />
        <Fact label="Union member"
              value={person.is_union_member ? "Yes" : "No"} />
        <Fact label="Department" value={person.dept}
              note={person.dept_source ? `from the ${person.dept_source}` : undefined} />
        {/* ⚠️ `money`, not the raw column. `Numeric(10,4)` rendered straight
            through reads `22.5000`, which is a database talking. */}
        <Fact label="Hourly rate"
              value={person.reg_rate ? money(person.reg_rate) : null} />
      </section>

      {/* ⚠️ **THE EVIDENCE, NOT JUST THE FIELDS.** "Has this person left?" is
          not answerable from a status column that nobody has filled in. It is
          answerable from the pattern of what they were paid. */}
      <section aria-label="Recent weeks" data-testid="person-recent">
        <h4 className="text-body-sm font-medium text-content-strong">
          Last {paid.length === 1 ? "week paid" : `${paid.length} weeks paid`}
        </h4>
        {paid.length === 0 ? (
          <p className="mt-1 text-caption text-content-muted">
            No checks on any register loaded here.
          </p>
        ) : (
          <table className="mt-1 w-full text-body-sm">
            <tbody>
              {paid.map((w) => (
                <tr key={w.check_date} className="border-b border-border-subtle">
                  <td className="py-1 text-content-base">
                    {readableDate(w.check_date)}
                  </td>
                  <td className="py-1 text-right tabular-nums">
                    {hours(w.hours)} h
                  </td>
                  <td className="py-1 text-right tabular-nums text-content-muted">
                    {money(w.gross)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {/* The two controls, in the one place that does not require the person
          to be on this week's payroll. */}
      <section aria-label="Record" className="space-y-1 pt-1">
        <EmployeeStatusRow employeeId={employeeId} readOnly={readOnly} />
        <UnionMembershipRow employeeId={employeeId} readOnly={readOnly} />
      </section>
    </div>
  )
}
