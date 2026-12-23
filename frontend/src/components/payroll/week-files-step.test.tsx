/**
 * §2 — what a person reads about the week's own files.
 *
 * ⚠️ **THE GAP IS MEASURED.** 2026-12-21: week 44 needed its hours re-read,
 * its screen offered no upload control once imported, and the setup page's
 * register card took a 262-page year register instead — success message, zero
 * effect on the week.
 */
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it, vi } from "vitest"

import { WeekFilesStep } from "./WeekFilesStep"

const HOURS = {
  kind: "employee_hours",
  filename: "Payentry_Employee_Hours_2026-10-25_to_10-31.pdf",
  arrived_at: "2026-12-19T13:13:30Z",
  rows_parsed: 170,
  // ⚠️ The real week-44 export, measured with the app's own parser on
  // 2026-12-23: 170 pay lines, 25 people PRINTED (18 with hours), net 708.61.
  people: 25,
  hours: "708.61",
  uploaded_by: "Susan Walkthrough",
  how: "upload",
  replaced: 0,
}

function focus(over: Record<string, unknown> = {}) {
  return {
    week_files: {
      files: { employee_hours: HOURS, punch_location: null },
      can_replace: true,
      missing: [],
      ...over,
    },
  } as never
}

describe("the week's files", () => {
  it("names the file, who sent it and when", () => {
    render(<WeekFilesStep focus={focus()} readOnly={false} />)
    const row = screen.getByTestId("week-file-employee_hours")
    expect(row).toHaveTextContent("Payentry_Employee_Hours_2026-10-25_to_10-31.pdf")
    expect(row).toHaveTextContent("uploaded by Susan Walkthrough on Dec 19, 2026")
    expect(row).toHaveTextContent("25 people · 708.61 hours")
    // ⚠️ James, 2026-12-22: *"'170 rows' means nothing to Susan."* Rows are
    // pay LINES — Payentry's layout, not the week. Asserting its ABSENCE,
    // because the figure being replaced is the whole point of the change.
    expect(row).not.toHaveTextContent("170 rows")
  })

  it("⚠️ says 'arrived' rather than 'uploaded by' when it cannot tell", () => {
    // `how` is null when the uploader is unresolvable — nobody uploaded it,
    // OR their account was deleted. "uploaded by" with no name reads as a gap
    // in the screen; "arrived" is simply what is known.
    render(<WeekFilesStep readOnly={false} focus={focus({
      files: { employee_hours: { ...HOURS, uploaded_by: null, how: null },
               punch_location: null },
    })} />)
    const row = screen.getByTestId("week-file-employee_hours")
    expect(row).toHaveTextContent("arrived Dec 19, 2026")
    expect(row).not.toHaveTextContent(/uploaded by/i)
    expect(row).not.toHaveTextContent(/email/i)
  })

  it("says when a file replaced earlier ones", () => {
    render(<WeekFilesStep readOnly={false} focus={focus({
      files: { employee_hours: { ...HOURS, replaced: 1 }, punch_location: null },
    })} />)
    expect(screen.getByTestId("week-file-employee_hours"))
      .toHaveTextContent("replaced 1 earlier file")
  })

  it("says the hours file is missing, and what that costs", () => {
    render(<WeekFilesStep readOnly={false} focus={focus({
      files: { employee_hours: null, punch_location: null },
      missing: ["employee_hours"],
    })} />)
    expect(screen.getByTestId("week-file-hours-missing"))
      .toHaveTextContent("cannot be worked out without it")
  })

  it("⚠️ a missing punch workbook is NOT reported as a gap", () => {
    // A week with no workbook is complete; the clock-time questions simply do
    // not arise. An absence that reads as unfinished is a question somebody
    // has to dismiss every week.
    render(<WeekFilesStep focus={focus()} readOnly={false} />)
    const row = screen.getByTestId("week-file-punch_location")
    expect(row).toHaveTextContent("everything else works without it")
    expect(row).not.toHaveTextContent(/cannot be worked out/i)
  })

  it("offers Replace while the week is unapproved", async () => {
    const user = userEvent.setup()
    const onReplace = vi.fn()
    render(<WeekFilesStep focus={focus()} readOnly={false} onReplace={onReplace} />)
    await user.click(screen.getByTestId("replace-hours"))
    expect(onReplace).toHaveBeenCalledOnce()
  })

  it("reads Upload, not Replace, when there is nothing there yet", () => {
    render(<WeekFilesStep readOnly={false} onReplace={() => {}} focus={focus({
      files: { employee_hours: null, punch_location: null },
    })} />)
    expect(screen.getByTestId("replace-hours"))
      .toHaveTextContent("Upload this week's hours")
  })

  it("⚠️ an approved week offers no Replace, and SAYS why", async () => {
    // A control that quietly stops being there reads as a broken page. The
    // server refuses the same thing at `hours_import._write_week`.
    render(<WeekFilesStep readOnly={false} onReplace={() => {}}
                          focus={focus({ can_replace: false })} />)
    expect(screen.queryByTestId("replace-hours")).toBeNull()
    expect(screen.getByTestId("replace-hours-locked"))
      .toHaveTextContent("approved, so its hours cannot be replaced")
  })

  it("a read-only reviewer sees the files and no Replace", () => {
    render(<WeekFilesStep focus={focus()} readOnly onReplace={() => {}} />)
    expect(screen.getByTestId("week-file-employee_hours")).toBeInTheDocument()
    expect(screen.queryByTestId("replace-hours")).toBeNull()
  })

  it("⚠️ renders nothing when the server sends no week_files at all", () => {
    // An older server, or a payload cached mid-deploy. An empty step claiming
    // no files would be worse than no step.
    render(<WeekFilesStep focus={{} as never} readOnly={false} />)
    expect(screen.queryByTestId("week-files")).toBeNull()
  })
})

describe("what the file covers", () => {
  it("⚠️ falls back to rows when an older server sends no people or hours", () => {
    // Worse copy and true beats "null people". A payload cached mid-deploy,
    // or a server one release behind, carries neither field.
    const old = { ...HOURS, people: undefined, hours: undefined } as never
    render(<WeekFilesStep readOnly={false} focus={focus({
      files: { employee_hours: old, punch_location: null },
    })} />)
    expect(screen.getByTestId("week-file-employee_hours"))
      .toHaveTextContent("170 rows")
  })

  it("⚠️ the punch workbook shows people and NO hours", () => {
    // It holds clock events. "0.00 hours" on a file full of punches would be
    // a figure nobody can act on, and would read as a broken week.
    render(<WeekFilesStep readOnly={false} focus={focus({
      files: {
        employee_hours: HOURS,
        punch_location: { ...HOURS, kind: "punch_location",
                          filename: "punches.xlsx", people: 23, hours: null },
      },
    })} />)
    const row = screen.getByTestId("week-file-punch_location")
    expect(row).toHaveTextContent("23 people")
    expect(row).not.toHaveTextContent("hours")
  })

  it("says 'person' for one, not '1 people'", () => {
    render(<WeekFilesStep readOnly={false} focus={focus({
      files: { employee_hours: { ...HOURS, people: 1, hours: "8.00" },
               punch_location: null },
    })} />)
    expect(screen.getByTestId("week-file-employee_hours"))
      .toHaveTextContent("1 person · 8.00 hours")
  })
})
