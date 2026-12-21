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
import { useCallback, useEffect, useMemo, useState } from "react"

import { readableDate } from "@/lib/payroll/figures"
import {
  addPersonFromRegister,
  listMissingFromRoster,
  listPeople,
  type PersonRow,
  type RegisterCandidate,
} from "@/lib/payroll/focus-api"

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

/**
 * Somebody the register has paid who is on no roster row, and the one control
 * that fixes it.
 *
 * ⚠️ **THE MECHANISM EXISTED TWICE AND HAD NO ENTRANCE.** `#38 Leopardi` had
 * six checks and no roster row on production for six days — in no people
 * list, resolving to nothing in Opas, no pane to open. `apply_fills` would
 * have created her, behind a full reconcile that costs 111 seconds and had
 * last run four weeks before her first check; `new_person.admit` would have
 * too, with no caller anywhere and scoped to a week she has no hours on.
 *
 * So this is an entrance, not a mechanism — the same shape as the calculate
 * button nobody could press.
 */
function MissingFromRegister({ onAdded }: { onAdded: () => void }) {
  const [rows, setRows] = useState<RegisterCandidate[] | null | false>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [failed, setFailed] = useState<string | null>(null)

  const load = useCallback(() => {
    listMissingFromRoster()
      .then(setRows)
      .catch(() => setRows(false))
  }, [])
  useEffect(() => { load() }, [load])

  // ⚠️ Nothing is rendered when there is nobody to add. A heading reading
  // "0 people" is a question a person has to answer before ignoring it.
  if (rows === null || rows === false || rows.length === 0) return null

  async function add(c: RegisterCandidate) {
    setBusy(c.emp_id)
    setFailed(null)
    try {
      await addPersonFromRegister(c.emp_id)
      load()
      onAdded()
    } catch (err) {
      const said = (err as { response?: { data?: { detail?: string } } })
        ?.response?.data?.detail
      // The server's words beat any sentence written here.
      setFailed(said ?? "They could not be added just now.")
    } finally {
      setBusy(null)
    }
  }

  return (
    <section className="mb-6 rounded-base border border-border-subtle
                        bg-surface-elevated p-4"
             data-testid="missing-from-register">
      <h2 className="text-body-sm font-medium text-content-strong">
        In the register, not on this list
      </h2>
      <p className="mt-1 text-caption text-content-muted">
        {rows.length === 1
          ? "One person has been paid and has no record here."
          : `${rows.length} people have been paid and have no record here.`}{" "}
        Until they do, they cannot be opened, and nothing can be recorded
        against them.
      </p>
      <ul className="mt-3 space-y-2">
        {rows.map((c) => (
          <li key={c.emp_id}
              className="flex flex-wrap items-baseline justify-between gap-2">
            <span className="text-body-sm text-content-base">
              {c.display_name} · #{c.emp_id}
              <span className="ml-2 text-caption text-content-muted">
                {c.checks} {c.checks === 1 ? "check" : "checks"} ·
                {" "}last paid {readableDate(c.last_paid)}
                {/* ⚠️ "shows dues", not "is a member". A dues line PROVES
                    membership; its absence disproves nothing. */}
                {c.register_shows_union_dues
                  ? " · the register shows union dues"
                  : ""}
              </span>
            </span>
            <button
              type="button"
              data-testid={`add-from-register-${c.emp_id}`}
              disabled={busy !== null}
              className="rounded-base border border-border-base px-2 py-1
                         text-caption text-content-strong
                         hover:border-border-strong disabled:opacity-50"
              onClick={() => void add(c)}
            >
              {busy === c.emp_id ? "Adding…" : "Add from the register"}
            </button>
          </li>
        ))}
      </ul>
      {failed ? (
        <p className="mt-2 text-caption text-status-error"
           data-testid="add-from-register-failed">{failed}</p>
      ) : null}
    </section>
  )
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
      {/* ⚠️ ABOVE the roster, because it is the reason the roster is wrong. */}
      <MissingFromRegister onAdded={() => {
        listPeople().then(setPeople).catch(() => {})
      }} />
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
