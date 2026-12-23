/**
 * Moving between the week Focus's steps, in a walk.
 *
 * ⚠️ **THE FOCUS BECAME THREE STEPS ON 2026-12-23** — Files, Questions,
 * Checks and approve — so content that used to be on one scroll is now a
 * press away. Every walk that reaches for the week table, the approve
 * section, the Payentry checklist or the register has to press Checks first,
 * and that press is part of what the walk is proving.
 *
 * ⚠️ **THROUGH THE CONTROL, NEVER THROUGH A URL OR STATE.** James's rule:
 * *"a walk reaches every state only through controls a person has."* A step
 * reached any other way proves the content renders and proves nothing about
 * whether she can get to it.
 */
import { expect, type Page } from "@playwright/test"

export type WeekStep = "files" | "questions" | "checks"

export async function step(page: Page, which: WeekStep): Promise<void> {
  // ⚠️ **A WEEK WITH NO ROW YET HAS NO STEPS, AND THAT IS CORRECT.** Opening
  // the Focus on a week END rather than an id reaches the branch that exists
  // to CREATE the row — it is the upload and nothing else, because there is
  // no week to have steps about. Waiting for a step bar there would be
  // waiting for something the screen is right not to have.
  // ⚠️ **WAIT FOR THE FOCUS TO HAVE A SHAPE BEFORE DECIDING IT HAS NO
  // STEPS.** The first version asked `count() === 0` and returned — which is
  // satisfied by "there are no steps here" AND by "the Focus has not rendered
  // yet", and those are opposite facts. It silently skipped the press on a
  // slow load, the walk then waited 30s for content on another step, and the
  // failure read as the week table being broken. CLAUDE.md §11: a control
  // that cannot distinguish itself from a failure is not a control.
  await expect(
    page.getByTestId("week-steps").or(page.getByTestId("upload-card")),
  ).toBeVisible({ timeout: 20_000 })
  if ((await page.getByTestId("week-steps").count()) === 0) return
  const tab = page.getByTestId(`step-${which}`)
  await expect(tab).toBeVisible({ timeout: 20_000 })
  await tab.click()
  await expect(tab).toHaveAttribute("data-active", "yes")
}
