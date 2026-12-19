/**
 * A way from a week pane to the person it is about.
 *
 * ⚠️ **ONE SURFACE OWNS A PERSON.** Status and union membership used to be set
 * from inside a week pane, which made the week one of two places that could
 * change a roster record — and the only one that worked, since the other
 * needed the person to have hours. Two writers of one fact is two answers that
 * can disagree.
 */
import { Link } from "react-router-dom"

export function PersonLink({ employeeId }: { employeeId: string }) {
  return (
    <p className="pt-2 text-caption">
      <Link
        to={`/payroll/people/${encodeURIComponent(employeeId)}`}
        data-testid="open-person"
        className="text-content-base underline decoration-border-base underline-offset-2 hover:text-content-strong"
      >
        Status, union membership and recent weeks →
      </Link>
    </p>
  )
}
