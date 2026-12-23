/**
 * Who a question is about, on the question itself.
 *
 * ⚠️ **THIS EXISTS BECAUSE A QUESTION SAID "OPEN 25'S TIMECARD".** James,
 * 2026-12-22, reading the live screen as the payroll user: *"'Open 25's
 * timecard' / 'He didn't work' shows an id and assumes a 'he'. #25 is
 * Stevenson, the one person whose question really matters here."*
 *
 * Two faults in six words. **An id is not a person** — nobody carries thirty
 * Payentry file numbers in their head, and the question that mattered most on
 * week 44 was wearing the least identity. **"He" is a guess** — the roster
 * holds no gender and never will, so that sentence is wrong about somebody
 * eventually, in writing, on a pay record.
 *
 * ⚠️ **THE FACTS SIT IN THE QUESTION, NOT BEHIND A CLICK.** "Did Stevenson
 * work this week?" is answerable from *last paid, last four weeks, status,
 * union, department, rate* — and is not answerable from a file number. A
 * decision that needs a navigation to make is a decision that gets postponed.
 */
import { type FindingPerson } from "@/lib/payroll/focus-api"
import { readableDate } from "@/lib/payroll/figures"

/**
 * The surname, for sentences that read better with one word.
 *
 * ⚠️ **"SURNAME, GIVEN" IS THE STORED SHAPE** — the register prints it that
 * way and `r252` repaired the doubled comma it used to carry. A name with no
 * comma is returned whole rather than split on a space, because "Sanchez Jr"
 * and "Baran-Corgnell" are one surname each and guessing at spaces breaks
 * both.
 */
export function surnameOf(displayName: string | null | undefined): string | null {
  const name = (displayName ?? "").trim()
  if (!name) return null
  const comma = name.indexOf(",")
  return (comma > 0 ? name.slice(0, comma) : name).trim() || null
}

/**
 * Put the person's name into an answer label.
 *
 * ⚠️ **THE FALLBACK IS GENDER-FREE, NOT "HE".** A finding whose person could
 * not be resolved still has to offer the answer, and "This person didn't
 * work" is true of everybody.
 */
export function withName(label: string, person?: FindingPerson | null): string {
  return label.replace("{name}", surnameOf(person?.display_name) ?? "This person")
}

/** One fact, or nothing. ⚠️ Absent facts are omitted, never rendered blank. */
function Fact({ label, value }: { label: string; value: string | null }) {
  if (!value) return null
  return (
    <span className="text-caption text-content-muted">
      <span className="text-content-subtle">{label} </span>
      <span className="text-content-base">{value}</span>
    </span>
  )
}

export function QuestionPerson({ person }: { person?: FindingPerson | null }) {
  // ⚠️ An older server sends no block, and a finding about a DAY has no
  // person. Render nothing rather than a card about nobody.
  if (!person) return null

  const weeks = person.recent_weeks ?? []
  // ⚠️ **THE HOURS, NOT THE GROSS.** "Did they work?" is an hours question;
  // showing money here invites the wrong comparison and puts somebody's pay
  // on screen for a question that does not need it.
  const recent = weeks.length
    ? weeks.map((w) => `${w.hours}`).join(" · ")
    : null

  return (
    <div data-testid="question-person" className="mb-2">
      <p className="text-body font-medium text-content-strong"
         data-testid="question-person-label">
        {person.label}
      </p>
      <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5">
        {/* ⚠️ The phrase, not the raw date — somebody with no check on the
            register reads "never paid on the register", which is the shape of
            a person who should not be producing this question at all. */}
        <Fact
          label="Last paid"
          value={
            person.last_paid
              ? readableDate(person.last_paid) ?? person.last_paid
              : person.last_paid_phrase
          }
        />
        <Fact label={`Last ${weeks.length} weeks`} value={recent} />
        {/* ⚠️ NULL status is SAID. "No status recorded" and "active" are
            different facts; every production roster row carries null, and
            treating that as "active" is what produced six questions nobody
            could answer. */}
        <Fact
          label="Status"
          value={person.payroll_status ?? "no status recorded"}
        />
        <Fact label="Union" value={person.is_union_member ? "member" : "not a member"} />
        <Fact label="Dept" value={person.dept} />
        <Fact label="Rate" value={person.reg_rate ? `$${person.reg_rate}` : null} />
      </div>
    </div>
  )
}
