/**
 * The payroll roster: everyone, and one person at a time.
 *
 * ⚠️ **A PAGE RATHER THAN A PANE, BECAUSE A PANE CANNOT BE LINKED.** James,
 * 2026-12-19: reachable "from Opas by name or number". Opas navigates, so the
 * target has to be a URL that survives a reload — the same reasoning that put
 * the week in its own query string.
 *
 * ⚠️ **AND BECAUSE THE PEOPLE WHO NEED IT ARE NOT ON A WEEK.** The roster
 * controls lived inside a pane reachable only from the week table, which
 * lists people with hours that week. Mclaurin, Johnson, Pille, Reeves, Baran,
 * Klock, Staring and Leopardi — the eight whose records need changing — are
 * none of them on a week, by definition.
 */
import { useNavigate, useParams } from "react-router-dom"

import { PeopleList } from "@/components/payroll/PeopleList"
import { PersonPane } from "@/components/payroll/PersonPane"
import { useAuth } from "@/contexts/auth-context"

export default function PayrollPeople() {
  const { employeeId } = useParams()
  const navigate = useNavigate()
  const { hasPermission } = useAuth()
  /** ⚠️ The same key the server gates these writes on. Printing is reading;
   *  recording that somebody left is not. */
  const readOnly = !hasPermission?.("payroll.approve")

  return (
    /* ⚠️ **BOUNDED, BECAUSE THE SCREENSHOT SHOWED WHY.** Full-bleed, a
       label-left/value-right row runs the whole 1440px and the eye loses the
       line between the two; and the right-hand controls land UNDER the Opas
       sphere, which is fixed to the bottom-right — the union control was
       half-behind it. `max-w-wide` is the dashboard-ish token, wide enough
       for the roster's five columns. */
    <div className="mx-auto max-w-wide space-y-6 p-6">
      <header>
        <h1 className="text-h1 text-content-strong">People</h1>
        <p className="mt-1 text-body-sm text-content-muted">
          Everyone on the payroll roster, whether or not they worked this week.
        </p>
      </header>

      {employeeId ? (
        <div className="space-y-4">
          <button
            type="button"
            data-testid="back-to-people"
            className="text-body-sm text-content-muted underline decoration-border-base underline-offset-2 hover:text-content-strong"
            onClick={() => navigate("/payroll/people")}
          >
            ← everyone
          </button>
          <PersonPane employeeId={employeeId} readOnly={readOnly} />
        </div>
      ) : (
        <PeopleList
          onOpen={(id) => navigate(`/payroll/people/${encodeURIComponent(id)}`)}
        />
      )}
    </div>
  )
}
