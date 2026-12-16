/** Printing one payroll sheet when several are mounted.
 *
 * See `styles/weekly-dues-print.css` for the rules this pairs with.
 */

/** Which way up the paper goes. ⚠️ A plain stylesheet cannot vary `@page` per
 *  sheet — `@page` takes no class selector — so orientation is injected for
 *  the duration of the dialog and removed after. The stylesheet used to carry
 *  a COMMENT saying the input sheet "lands on paper sideways" and no rule that
 *  made it so; it printed portrait and lost six columns off the right edge. */
export type Orientation = "portrait" | "landscape"

const PAGE_STYLE_ID = "payroll-print-page"

/** Put on every ancestor of the sheet being printed, so the stylesheet can
 *  stop them constraining it. ⚠️ **MARKED IN JAVASCRIPT RATHER THAN SELECTED
 *  WITH `:has()`, AND DELIBERATELY.** `*:has(.dues-sheet.printing)` says the
 *  same thing in one line — and in a browser without `:has()` it matches
 *  nothing, silently, and the sheet goes back to being clipped to the width
 *  of its pane. That is the EXACT failure this whole change exists to fix: a
 *  rule that reads correctly and does not apply. Walking the parent chain
 *  cannot half-work, and jsdom can see it. */
export const ANCESTOR_CLASS = "printing-ancestor"

function markAncestors(el: HTMLElement): HTMLElement[] {
  const out: HTMLElement[] = []
  let node = el.parentElement
  while (node && node !== document.documentElement) {
    node.classList.add(ANCESTOR_CLASS)
    out.push(node)
    node = node.parentElement
  }
  return out
}

function withPageSize(orientation: Orientation, run: () => void): void {
  const el = document.createElement("style")
  el.id = PAGE_STYLE_ID
  // ⚠️ The margin is repeated, and it is REDUNDANT rather than load-bearing:
  // `@page` rules merge their declarations, so the stylesheet's `margin: 12mm`
  // survives a rule that sets only `size`. It is stated anyway so this rule is
  // readable on its own and cannot be changed by an edit elsewhere. An earlier
  // comment here claimed the two "cascade" in a way that made the repetition
  // necessary, which is not how `@page` behaves.
  el.textContent = `@media print { @page { size: ${orientation}; margin: 12mm; } }`
  document.head.appendChild(el)
  try {
    run()
  } finally {
    el.remove()
  }
}

/** ⚠️ **MARK, PRINT, UNMARK.** The print stylesheet shows `.dues-sheet.printing`
 *  and nothing else, because three sheets can be mounted at once — the dues
 *  sheet and the input sheet share a pane. Without the marker, one button
 *  printed both and the other printed a blank page, and neither shows up on
 *  screen or in a walk: jsdom has no print dialog and Playwright renders none. */
export function printOnly(
  el: HTMLElement | null,
  orientation: Orientation = "portrait",
): void {
  if (!el) {
    withPageSize(orientation, () => window.print())
    return
  }
  el.classList.add("printing")
  const marked = markAncestors(el)
  try {
    withPageSize(orientation, () => window.print())
  } finally {
    el.classList.remove("printing")
    marked.forEach((a) => a.classList.remove(ANCESTOR_CLASS))
  }
}
