/**
 * §2 of the week Focus — the week's own Payentry files.
 *
 * ⚠️ **THIS EXISTS BECAUSE AN IMPORTED WEEK HAD NOWHERE TO PUT A FILE.**
 * Measured 2026-12-21: week 44 needed its hours re-read. The week's screen
 * offers an upload card only while the week is EMPTY, so the right file had no
 * door — and the setup page's register card had a wide one. A 262-page year
 * register went in there, reported success, and touched week 44 not at all
 * (`payroll_register_imported`, `checks_inserted=0`, `checks_duplicate=1275`).
 *
 * James: *"Never send someone to the setup page for a week's files."*
 */
import { type ArrivedFile, type WeekFocus } from "@/lib/payroll/focus-api"
import { readableDate } from "@/lib/payroll/figures"

/** The file's own arrival, in a sentence rather than a row of fields. */
function arrival(f: ArrivedFile): string {
  const when = readableDate(f.arrived_at) ?? f.arrived_at
  // ⚠️ **"ARRIVED", NOT "UPLOADED", WHEN WE CANNOT TELL.** `how` is null when
  // the uploader is unresolvable — which means EITHER nobody uploaded it OR
  // their account was deleted. Saying "uploaded by" with no name reads as a
  // gap in the screen; saying "arrived" is simply what is known.
  if (f.how === "upload" && f.uploaded_by) {
    return `uploaded by ${f.uploaded_by} on ${when}`
  }
  return `arrived ${when}`
}

/**
 * What a file covers, in the terms the person reading it checks against.
 *
 * ⚠️ **"170 ROWS" MEANT NOTHING TO HER.** James, 2026-12-22, having opened
 * the card in production: *"'170 rows' means nothing to Susan. '25 people ·
 * 708.61 hours' is what she'd check against Payentry."* Rows are pay LINES —
 * one person over seven days is a dozen of them, so the number says more
 * about Payentry's layout than about the week.
 *
 * ⚠️ **AND IT FALLS BACK TO ROWS RATHER THAN SAYING NOTHING.** An older
 * server sends no `people`/`hours`. Showing the row count then is worse copy
 * and true; showing "null people" is neither.
 */
function covers(f: ArrivedFile): string {
  const bits: string[] = []
  if (f.people !== null && f.people !== undefined) {
    bits.push(`${f.people} ${f.people === 1 ? "person" : "people"}`)
  }
  if (f.hours !== null && f.hours !== undefined) bits.push(`${f.hours} hours`)
  if (bits.length) return bits.join(" · ")
  return `${f.rows_parsed} ${f.rows_parsed === 1 ? "row" : "rows"}`
}

export function WeekFilesStep({
  focus,
  readOnly,
  onReplace,
}: {
  focus: WeekFocus
  readOnly: boolean
  /** Opens the upload control. Absent while the week may not be replaced. */
  onReplace?: () => void
}) {
  const wf = focus.week_files
  // ⚠️ An older server, or a payload cached mid-deploy, sends no `week_files`
  // at all. Render nothing rather than an empty step claiming no files.
  if (!wf) return null

  const hours = wf.files.employee_hours
  const punch = wf.files.punch_location

  return (
    <section aria-label="The week's files" data-testid="week-files"
             className="rounded-base border border-border-subtle
                        bg-surface-elevated p-4">
      <h3 className="text-body-sm font-medium text-content-strong">
        Payentry files for this week
      </h3>

      <dl className="mt-2 space-y-2">
        <div data-testid="week-file-employee_hours">
          <dt className="text-caption text-content-muted">Employee Hours</dt>
          <dd className="text-body-sm text-content-base">
            {hours ? (
              <>
                {hours.filename}
                <span className="block text-caption text-content-muted">
                  {arrival(hours)} · {covers(hours)}
                  {/* ⚠️ Said out loud. A replaced file is KEPT — its lines are
                      the only record of what Payentry printed first — so a
                      week that has been re-read should say so. */}
                  {hours.replaced > 0
                    ? ` · replaced ${hours.replaced} earlier ${
                        hours.replaced === 1 ? "file" : "files"}`
                    : ""}
                </span>
              </>
            ) : (
              <span data-testid="week-file-hours-missing"
                    className="text-content-muted">
                Not loaded yet. The week cannot be worked out without it.
              </span>
            )}
          </dd>
        </div>

        <div data-testid="week-file-punch_location">
          <dt className="text-caption text-content-muted">
            Punch Location <span className="text-content-subtle">(optional)</span>
          </dt>
          <dd className="text-body-sm text-content-base">
            {punch ? (
              <>
                {punch.filename}
                <span className="block text-caption text-content-muted">
                  {arrival(punch)} · {covers(punch)}
                </span>
              </>
            ) : (
              /* ⚠️ **NOT A GAP.** A week with no punch workbook is complete,
                 and the clock-time questions simply do not arise. Saying so
                 stops the absence reading as something unfinished. */
              <span className="text-content-muted">
                None sent. The clock-time questions need one; everything else
                works without it.
              </span>
            )}
          </dd>
        </div>
      </dl>

      {wf.can_replace && !readOnly && onReplace ? (
        <button
          type="button"
          data-testid="replace-hours"
          onClick={onReplace}
          className="mt-3 rounded-base border border-border-base px-2 py-1
                     text-caption text-content-strong hover:border-border-strong"
        >
          {hours ? "Replace this week's hours" : "Upload this week's hours"}
        </button>
      ) : null}

      {!wf.can_replace ? (
        /* ⚠️ **SAID, NOT JUST ENFORCED.** A control that quietly stops being
           there reads as a broken page. The server refuses the same thing at
           `hours_import._write_week`, and for the same reason. */
        <p className="mt-3 text-caption text-content-muted"
           data-testid="replace-hours-locked">
          This week is approved, so its hours cannot be replaced — the figures
          have been signed off.
        </p>
      ) : null}
    </section>
  )
}
