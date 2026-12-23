/**
 * ⚠️ James, 2026-12-22, on the live screen: *"'Open 25's timecard' / 'He
 * didn't work' shows an id and assumes a 'he'. #25 is Stevenson, the one
 * person whose question really matters here."*
 */
import "@testing-library/jest-dom/vitest"
import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import { QuestionPerson, surnameOf, withName } from "./QuestionPerson"

const STEVENSON = {
  employee_id: "e-25",
  file_number: "25",
  display_name: "Stevenson, Harlan",
  label: "Stevenson, Harlan · #25",
  dept: "106",
  payroll_status: null,
  active: true,
  is_union_member: true,
  reg_rate: "30.00",
  ot_rate: "45.00",
  last_paid: "2026-10-29",
  last_paid_phrase: "2026-10-29",
  recent_weeks: [
    { check_date: "2026-10-29", hours: "40.00", gross: "1200.00" },
    { check_date: "2026-10-22", hours: "42.00", gross: "1260.00" },
  ],
}

describe("the surname", () => {
  it("reads 'Surname, Given'", () => {
    expect(surnameOf("Stevenson, Harlan")).toBe("Stevenson")
  })

  it("⚠️ keeps a multi-word surname whole rather than splitting on a space", () => {
    // "Sanchez Jr" and "Baran-Corgnell" are one surname each — both are real
    // names on this roster. Splitting on a space addresses a person by half
    // their name.
    expect(surnameOf("Sanchez Jr, Roberto")).toBe("Sanchez Jr")
    expect(surnameOf("Baran-Corgnell, Susan")).toBe("Baran-Corgnell")
  })

  it("returns a name with no comma whole", () => {
    expect(surnameOf("Cher")).toBe("Cher")
  })

  it("is null for nothing", () => {
    expect(surnameOf("")).toBeNull()
    expect(surnameOf(null)).toBeNull()
  })
})

describe("naming the answer", () => {
  it("puts the surname into the label", () => {
    expect(withName("{name} didn't work", STEVENSON as never))
      .toBe("Stevenson didn't work")
  })

  it("⚠️ falls back to something GENDER-FREE when nobody is resolved", () => {
    // The finding still has to be answerable. "He" is a guess the roster
    // cannot support; "This person" is true of everybody.
    expect(withName("{name} didn't work", null)).toBe("This person didn't work")
    expect(withName("{name} didn't work", null)).not.toMatch(/\bhe\b/i)
  })

  it("leaves a label with no placeholder alone", () => {
    expect(withName("Leave for now", STEVENSON as never)).toBe("Leave for now")
  })
})

describe("the person on the question", () => {
  it("leads with the name and the number, in that order", () => {
    render(<QuestionPerson person={STEVENSON as never} />)
    expect(screen.getByTestId("question-person-label"))
      .toHaveTextContent("Stevenson, Harlan · #25")
  })

  it("carries what the decision needs without a navigation", () => {
    render(<QuestionPerson person={STEVENSON as never} />)
    const box = screen.getByTestId("question-person")
    expect(box).toHaveTextContent("Oct 29, 2026")     // last paid
    expect(box).toHaveTextContent("40.00 · 42.00")    // last weeks' hours
    expect(box).toHaveTextContent("member")           // union
    expect(box).toHaveTextContent("106")              // dept
    expect(box).toHaveTextContent("$30.00")           // rate
  })

  it("⚠️ says 'no status recorded' rather than implying active", () => {
    // Every production roster row carries payroll_status = NULL. Reading that
    // as "active" is what produced six questions nobody could answer and let
    // Stevenson's go unnoticed.
    render(<QuestionPerson person={STEVENSON as never} />)
    expect(screen.getByTestId("question-person"))
      .toHaveTextContent("no status recorded")
  })

  it("⚠️ says 'never paid on the register' rather than leaving a gap", () => {
    render(<QuestionPerson person={{
      ...STEVENSON, last_paid: null,
      last_paid_phrase: "never paid on the register",
    } as never} />)
    expect(screen.getByTestId("question-person"))
      .toHaveTextContent("never paid on the register")
  })

  it("⚠️ renders NOTHING for a finding that names nobody", () => {
    // A clock-time finding is about a DAY and lists several people. A card
    // about nobody is worse than no card.
    const { container } = render(<QuestionPerson person={null} />)
    expect(container).toBeEmptyDOMElement()
  })

  it("⚠️ shows no money — this is an hours question", () => {
    render(<QuestionPerson person={STEVENSON as never} />)
    expect(screen.getByTestId("question-person")).not.toHaveTextContent("1200")
  })
})
