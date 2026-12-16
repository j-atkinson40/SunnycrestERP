/** Printing one payroll sheet when several are mounted.
 *
 * See `styles/weekly-dues-print.css` for the rule this pairs with.
 */

/** ⚠️ **MARK, PRINT, UNMARK.** The print stylesheet shows `.dues-sheet.printing`
 *  and nothing else, because three sheets can be mounted at once — the dues
 *  sheet and the input sheet share a pane. Without the marker, one button
 *  printed both and the other printed a blank page, and neither shows up on
 *  screen or in a walk: jsdom has no print dialog and Playwright renders none. */
export function printOnly(el: HTMLElement | null): void {
  if (!el) {
    window.print()
    return
  }
  el.classList.add("printing")
  try {
    window.print()
  } finally {
    el.classList.remove("printing")
  }
}
