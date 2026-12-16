/**
 * One person's union membership, probation and dues card — the entrance
 * `r249` shipped without.
 *
 * ⚠️ **THE COLUMNS EXISTED FOR ONE HOUR WITH NO WAY TO SET THEM, AND THE
 * PRECEDENT IS DIRECTLY ABOVE THIS FILE.** `EmployeeStatusRow` says the same
 * thing about `r234`: columns added, two readers depending on them, 0 of 30
 * employees carrying a value. `r249` added `probation_end_date` and
 * `dues_card_signed_date` for a rule that charges dues, and the only roster
 * writes were `new-people` (which needs held hours in a specific week), the
 * status route, and card 3's fill-from-register. CLAUDE.md §11: complete
 * machinery behind an unprovisioned entrance — caught this time by James
 * describing an action, not by a defect surfacing weeks later.
 *
 * ⚠️ **AND CARD 3 COULD NOT HAVE DONE IT, FOR A CIRCULAR REASON.**
 * `register_people` fills `is_union_member` upward only, from the register's
 * own `Union` deductions. It marks a member who has paid dues and can never
 * mark one who has not. A union hire on probation has not, so the fact that
 * would start his dues was the one fact nothing could record.
 *
 * ⚠️ **WHAT IT IS FOR, IN ONE CASE.** Patrick Davis is a union hire still on
 * probation. Recording the probation end date here means dues and the $10
 * initiation start on their own the week after it ends — "instead of someone
 * having to remember", which is the whole reason the date is a date and not a
 * reminder.
 *
 * ⚠️ **NULL IS SHOWN AS "not recorded", NEVER AS A BLANK OR A GUESS.** None of
 * the three dates has ever been recorded for anybody, and a NULL does not
 * block dues — so the row says which fields are actually being tested rather
 * than letting a tidy-looking form imply four checks where there is one.
 *
 * ⚠️ **`readOnly` ARRIVES AS A PROP AND IS NEVER RE-DERIVED HERE**, for the
 * reason `EmployeeStatusRow` gives: a pane that called `usePermission` itself
 * would look identical and could disagree with the surface around it.
 */

import { useCallback, useEffect, useState } from "react"

import { failureText } from "@/lib/payroll/failure"
import {
  getUnionMembership,
  setUnionMembership,
  type UnionMembership,
} from "@/lib/payroll/focus-api"

/** `null` = the server has none; `""` in a field = the user is clearing it. */
type Draft = {
  union_join_date: string
  probation_end_date: string
  dues_card_signed_date: string
}

function toDraft(m: UnionMembership): Draft {
  return {
    union_join_date: m.union_join_date ?? "",
    probation_end_date: m.probation_end_date ?? "",
    dues_card_signed_date: m.dues_card_signed_date ?? "",
  }
}

const LABELS: Record<keyof Draft, string> = {
  union_join_date: "Joined the union",
  probation_end_date: "Probation ends",
  dues_card_signed_date: "Dues card signed",
}

export function UnionMembershipRow({
  employeeId,
  readOnly,
}: {
  employeeId: string
  readOnly: boolean
}) {
  const [state, setState] = useState<UnionMembership | null | false>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const got = await getUnionMembership(employeeId)
      setState(got)
      setDraft(toDraft(got))
    } catch {
      // ⚠️ `false` is "could not be read", which is NOT "nothing recorded".
      setState(false)
    }
  }, [employeeId])

  useEffect(() => {
    void load()
  }, [load])

  if (state === null) {
    return (
      <p className="mt-3 text-caption text-content-muted" data-testid="union-row-loading">
        Reading union membership&hellip;
      </p>
    )
  }
  if (state === false || draft === null) {
    return (
      <p className="mt-3 text-caption text-content-muted" data-testid="union-row-unread">
        Union membership could not be read just now. That is not the same as
        &ldquo;nothing recorded&rdquo;.
      </p>
    )
  }

  const dirty =
    JSON.stringify(draft) !== JSON.stringify(toDraft(state)) ||
    false

  const save = async (over: Partial<UnionMembership> = {}) => {
    setBusy(true)
    setSaid(null)
    try {
      const got = await setUnionMembership(employeeId, {
        ...over,
        // ⚠️ Only the dates that MOVED are sent. Sending all three every time
        // would turn an untouched empty field into a clear — which the server
        // would honour, because clearing is a real request.
        ...(Object.fromEntries(
          (Object.keys(draft) as (keyof Draft)[])
            .filter((k) => draft[k] !== (toDraft(state)[k] ?? ""))
            .map((k) => [k, draft[k] === "" ? null : draft[k]]),
        ) as Partial<Record<keyof Draft, string | null>>),
      })
      setState(got)
      setDraft(toDraft(got))
      setSaid(
        got.changed.length === 0
          ? "Nothing was different, so nothing was recorded."
          : `Recorded: ${got.changed.join(", ")}.`,
      )
    } catch (err) {
      setSaid(failureText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mt-3 border-t border-border-subtle pt-3" data-testid="union-row">
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-body-sm text-content-muted">Union member</span>
        {readOnly ? (
          <span className="text-body-sm text-content-strong">
            {state.is_union_member ? "Yes" : "No"}
          </span>
        ) : (
          <button
            type="button"
            disabled={busy}
            data-testid="union-toggle"
            aria-pressed={state.is_union_member}
            className="rounded-lg border border-border-subtle bg-surface-base px-2.5 py-1 text-caption text-content-strong hover:border-border-strong disabled:opacity-50"
            onClick={() => void save({ is_union_member: !state.is_union_member })}
          >
            {state.is_union_member ? "Yes — change to no" : "No — change to yes"}
          </button>
        )}
      </div>

      {(Object.keys(LABELS) as (keyof Draft)[]).map((field) => (
        <div
          key={field}
          className="mt-2 flex flex-wrap items-baseline justify-between gap-2"
        >
          <span className="text-caption text-content-muted">
            {LABELS[field]}
          </span>
          {readOnly ? (
            <span
              className="text-caption text-content-base"
              data-testid={`union-${field}-value`}
            >
              {state[field] ?? "not recorded"}
            </span>
          ) : (
            <input
              type="date"
              value={draft[field]}
              disabled={busy}
              data-testid={`union-${field}`}
              className="rounded-lg border border-border-subtle bg-surface-raised px-2 py-1 text-caption text-content-strong"
              onChange={(e) =>
                setDraft({ ...draft, [field]: e.target.value })
              }
            />
          )}
        </div>
      ))}

      <div className="mt-2 flex items-baseline justify-between gap-3">
        <span className="text-caption text-content-muted">
          $10 initiation owed
        </span>
        {readOnly ? (
          <span className="text-caption text-content-base">
            {state.initiation_fee_due ? "Yes" : "No"}
            {state.initiation_fee_paid_date
              ? ` · paid ${state.initiation_fee_paid_date}`
              : ""}
          </span>
        ) : (
          <button
            type="button"
            disabled={busy}
            data-testid="union-fee-toggle"
            aria-pressed={state.initiation_fee_due}
            className="rounded-lg border border-border-subtle bg-surface-base px-2.5 py-1 text-caption text-content-strong hover:border-border-strong disabled:opacity-50"
            onClick={() =>
              void save({ initiation_fee_due: !state.initiation_fee_due })
            }
          >
            {state.initiation_fee_due ? "Yes" : "No"}
          </button>
        )}
      </div>

      {!readOnly && dirty ? (
        <button
          type="button"
          disabled={busy}
          data-testid="union-save"
          className="mt-2 rounded-lg border border-border-subtle bg-surface-elevated px-3 py-1.5 text-body-sm text-content-strong hover:border-border-strong disabled:opacity-50"
          onClick={() => void save()}
        >
          Record the dates
        </button>
      ) : null}

      {/* ⚠️ **WHAT A BLANK MEANS, SAID RATHER THAN LEFT TO BE INFERRED.** A
          form with three empty date fields looks like three unmet conditions.
          None of them blocks dues, and saying so is what stops somebody
          filling them in to "unblock" a person who was never blocked. */}
      <p className="mt-2 text-caption text-content-muted" data-testid="union-row-note">
        A blank date is <b className="font-medium">not recorded</b>, and does
        not stop dues. Union membership is what decides them. A probation end
        date starts dues — and the $10 if it is owed — on their own, the week
        after it ends.
      </p>

      {said ? (
        <p className="mt-2 text-caption text-content-base" data-testid="union-row-said">
          {said}
        </p>
      ) : null}
    </div>
  )
}
