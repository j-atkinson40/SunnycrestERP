/**
 * ⚠️ **THE DATE CASE IS THE ONE WORTH THE FILE.** The money and hours cases
 * are arithmetic; `readableDate` is a timezone trap that renders a date one
 * day early for every user west of Greenwich and is invisible to anyone east
 * of it. `TZ` is pinned in the test rather than inherited from the machine.
 */
import { describe, expect, it } from "vitest"

import { hours, money, readableDate } from "./figures"

describe("money", () => {
  it("gives two decimals and a sign", () => {
    expect(money("22.5000")).toBe("$22.50")
    expect(money("900.0000")).toBe("$900.00")
    expect(money(0)).toBe("$0.00")
  })
  it("⚠️ says nothing rather than $0.00 when there is no figure", () => {
    // A rate nobody has recorded and a rate of zero are different facts.
    expect(money(null)).toBe("—")
    expect(money(undefined)).toBe("—")
    expect(money("")).toBe("—")
  })
  it("passes through anything it cannot read, rather than NaN", () => {
    expect(money("n/a")).toBe("n/a")
  })
})

describe("hours", () => {
  it("⚠️ trims Numeric(10,4) to what a person reads", () => {
    // This is the exact string the person pane was rendering.
    expect(hours("40.0000")).toBe("40.00")
    expect(hours("37.5000")).toBe("37.50")
  })
  it("keeps two decimals so a column lines up", () => {
    // String(40) would be "40" and would not align under "37.50".
    expect(hours(40)).toBe("40.00")
  })
  it("says nothing rather than 0.00 when there is no figure", () => {
    expect(hours(null)).toBe("—")
  })
})

describe("readableDate", () => {
  it("⚠️ does NOT shift the day west of Greenwich", () => {
    // `new Date("2026-01-29")` is UTC midnight; rendered in New York that is
    // Jan 28. A leaving date one day early is a disagreement with a payslip.
    //
    // ⚠️ **THE ZONE IS PINNED IN `vite.config.ts`, NOT HERE — AND THE FIRST
    // VERSION OF THIS TEST GOT THAT WRONG.** It set `process.env.TZ` around
    // the assertions, which does nothing: the worker's zone is fixed before
    // it starts. The break test still went red, because this machine happens
    // to BE in New York — so the test was reading the laptop and would have
    // passed under the bug on a UTC runner. Caught by asking why the break
    // fired identically with and without the TZ line.
    expect(process.env.TZ, "vite.config.ts must pin the zone").toBe(
      "America/New_York")
    expect(readableDate("2026-01-29")).toBe("Jan 29, 2026")
    expect(readableDate("2026-01-01")).toBe("Jan 1, 2026")
    expect(readableDate("2026-12-31")).toBe("Dec 31, 2026")
  })
  it("reads a full timestamp as its date", () => {
    expect(readableDate("2026-10-31T13:13:30Z")).toBe("Oct 31, 2026")
  })
  it("returns null for no date, so a caller can omit the line", () => {
    expect(readableDate(null)).toBeNull()
    expect(readableDate("")).toBeNull()
  })
  it("passes through a string it cannot read", () => {
    expect(readableDate("sometime")).toBe("sometime")
  })
})
