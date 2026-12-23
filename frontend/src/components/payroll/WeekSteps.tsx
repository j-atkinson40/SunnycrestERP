/**
 * The week Focus as STEPS, not one long page.
 *
 * ⚠️ **THIS EXISTS BECAUSE THE SCREEN WAS A SCROLL.** James, 2026-12-22,
 * reading week 44 in production: the files card was right, the quiet line was
 * live, and *"the rest of the screen is the old page."* Everything a week
 * needs — files, questions, the people on it, approval, the Payentry
 * checklist, the register — was stacked in one column, so the question that
 * mattered sat between a table and a form and had no more weight than either.
 *
 * ⚠️ **THREE STEPS, AND THE THIRD IS NOT "EVERYTHING ELSE".** Files →
 * Questions → Checks and approve. The carousel arrives in E and takes the
 * reports out of Checks; until then Checks carries them, which is stated here
 * so that the step is understood as having a planned shape rather than being
 * the bucket the leftovers went into.
 *
 * ⚠️ **THE STEPS ARE NOT A WIZARD AND DO NOT GATE EACH OTHER.** Susan can
 * open Checks with questions outstanding — she often must, because the answer
 * to a question is in the week table. A step that refused to open until the
 * previous one was finished would make the questions step a door rather than
 * a place, and she would start avoiding it.
 */
import { type ReactNode } from "react"

export type StepId = "files" | "questions" | "checks"

export interface StepSpec {
  id: StepId
  label: string
  /** Shown beside the label — "4 to answer", "all answered". */
  note?: string
  /** ⚠️ Draws the eye without a colour or a badge: see DESIGN_LANGUAGE. */
  wants?: boolean
}

/**
 * Where to start when the Focus opens.
 *
 * ⚠️ **THE FIRST STEP THAT WANTS SOMETHING, NOT ALWAYS THE FIRST STEP.**
 * Landing on Files every time would put a settled card in front of somebody
 * whose week has four questions waiting — one click of friction, every open,
 * forever. A week with no hours genuinely does start at Files.
 */
export function openingStep(
  { hasHours, openQuestions }: { hasHours: boolean; openQuestions: number },
): StepId {
  if (!hasHours) return "files"
  if (openQuestions > 0) return "questions"
  return "checks"
}

export function WeekSteps({
  steps,
  active,
  onPick,
  children,
}: {
  steps: StepSpec[]
  active: StepId
  onPick: (id: StepId) => void
  children: ReactNode
}) {
  return (
    <>
      <nav aria-label="The week, in steps" data-testid="week-steps"
           className="flex flex-wrap items-center gap-1 border-b
                      border-border-subtle pb-2">
        {steps.map((s, i) => {
          const on = s.id === active
          return (
            <button
              key={s.id}
              type="button"
              data-testid={`step-${s.id}`}
              data-active={on ? "yes" : "no"}
              aria-current={on ? "step" : undefined}
              onClick={() => onPick(s.id)}
              className={`flex items-baseline gap-1.5 rounded-base px-2.5 py-1
                          text-body-sm transition-colors ${
                            on
                              ? "bg-surface-raised text-content-strong"
                              : "text-content-muted hover:bg-surface-raised/60"
                          }`}
            >
              <span className="font-mono text-micro text-content-subtle">
                {i + 1}
              </span>
              <span className={on ? "font-medium" : undefined}>{s.label}</span>
              {/* ⚠️ The count is the signal. A dot or a colour would be a
                  badge doing an imperative's work — see §1a: every label is a
                  noun, and "4 to answer" is a noun phrase that happens to be
                  urgent. */}
              {s.note ? (
                <span className={`text-caption ${
                  s.wants ? "text-content-base" : "text-content-subtle"}`}>
                  {s.note}
                </span>
              ) : null}
            </button>
          )
        })}
      </nav>
      {children}
    </>
  )
}
