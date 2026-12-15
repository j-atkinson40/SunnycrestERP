/**
 * Print the WALKS.md fingerprint block for the current tree.
 *
 * ⚠️ **RUN THIS ONLY AFTER THE WALKS HAVE ACTUALLY RUN GREEN.** It reads bytes
 * off disk and does not know whether anybody ran anything — so stamping is the
 * one step in this loop that a person has to mean. A stamp taken from a tree
 * nobody walked is a green check over an unverified surface, which is the
 * condition `walk-freshness.test.ts` exists to detect.
 *
 *   node scripts/stamp-walks.mjs                       # print the block
 *   node scripts/stamp-walks.mjs --write               # rewrite WALKS.md
 *   node scripts/stamp-walks.mjs --write union-form …  # ONLY those walks
 *   node scripts/stamp-walks.mjs --write --add-dep=<path> union-form …
 *                                                      # DECLARE a dependency
 *   node scripts/stamp-walks.mjs --write --redeclare=<path> vacation-pay …
 *                                                      # CORRECT a recorded hash
 *
 * The commit is read from `git rev-parse HEAD`, never typed.
 *
 * ⚠️ **NAME THE WALKS YOU RAN. STAMPING EVERYTHING CLAIMS EVERYTHING.** With no
 * names this rewrites `verified_on` and `verified_at_commit` for EVERY entry —
 * including walks nobody ran this session, whose fingerprints still matched and
 * which therefore needed no stamp at all. Those entries come back saying they
 * were verified today, which is a false claim made by a tool rather than by a
 * person, and it is invisible afterwards: a stamp taken from a tree nobody
 * walked looks exactly like one taken from a tree somebody did.
 *
 * Added 2026-12-14, after running seven of thirteen walks green and finding
 * that the only way to stamp those seven was to assert the other six.
 *
 * ⚠️ **`--add-dep` DECLARES A DEPENDENCY WITHOUT CLAIMING A RUN.** Adding a path
 * to a walk's fingerprint set is not evidence that the walk passed again, so
 * this mode computes the new path's hash, KEEPS every existing hash, and leaves
 * `verified_on` and `verified_at_commit` exactly as they were. Without it the
 * only way to declare a dependency was a full stamp, which re-dates the entry —
 * a false claim about when somebody last watched the walk pass.
 *
 * ⚠️ **ONE THING THE SCRIPT CANNOT CHECK, AND THE CALLER MUST:** that the
 * declared path's CURRENT content is what the walk ran green against. If it has
 * moved since, run the walk before declaring it, or the stamp records a hash
 * nobody has walked.
 *
 * ⚠️ **`--redeclare` CORRECTS A RECORDED HASH FOR A PATH ALREADY DECLARED**, and
 * exists for one narrow case: the HASHING changed, not the file. Added
 * 2026-12-14 when `filesUnder` began skipping `__pycache__` — every directory
 * declaration's recorded hash was then wrong by the bytecode it used to
 * include, and the alternative was a full stamp, which re-dates an entry nobody
 * re-walked.
 *
 * ⚠️ **IT IS THE SHARPEST TOOL HERE.** `--add-dep` can only ADD; this one
 * OVERWRITES, so it can absorb a real change to a file nobody re-walked. Use it
 * only when you can say which part of the hashing moved and why the source did
 * not. If the file moved, run the walk.
 */
import { createHash } from "node:crypto"
import { execFileSync } from "node:child_process"
import { readFileSync, readdirSync, statSync, writeFileSync } from "node:fs"
import { dirname, join, relative } from "node:path"
import { fileURLToPath } from "node:url"

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), "..")
const WALKS_MD = join(FRONTEND, "tests", "local", "WALKS.md")

/** Names that are build artefacts rather than source, and are skipped.
 *
 * ⚠️ **A DIRECTORY FINGERPRINT MUST NOT DEPEND ON THE ENVIRONMENT, AND
 * `__pycache__` MADE IT.** Declaring `backend/app/services/payroll/vacation`
 * hashed that package's `__pycache__` on a developer machine and not in CI's
 * clean checkout, so the stamp was green locally and RED in CI — measured
 * 2026-12-14 on #84: stamped `d16fe437…`, CI computed `2542b1ba…`, and the
 * whole difference was compiled bytecode.
 *
 * ⚠️ **A FINGERPRINT THAT CANNOT BE GREEN IN BOTH PLACES IS WORSE THAN NONE**:
 * it either blocks every merge or teaches people to re-stamp until CI agrees,
 * which is re-stamping without a run. Skipping artefacts is what makes a
 * directory declaration mean "this package's source".
 */
const ARTEFACT_NAMES = new Set(["__pycache__", ".pytest_cache", ".DS_Store"])

function filesUnder(abs) {
  if (!statSync(abs).isDirectory()) return [abs]
  return readdirSync(abs)
    .sort()
    .filter((n) => !ARTEFACT_NAMES.has(n) && !n.endsWith(".pyc"))
    .flatMap((n) => filesUnder(join(abs, n)))
}

function fingerprintOf(relPath) {
  const h = createHash("sha256")
  for (const f of filesUnder(join(FRONTEND, relPath))) {
    h.update(relative(FRONTEND, f))
    h.update("\0")
    h.update(readFileSync(f))
    h.update("\0")
  }
  return h.digest("hex")
}

const head = execFileSync("git", ["rev-parse", "HEAD"], {
  cwd: FRONTEND,
  encoding: "utf8",
}).trim()
/** ⚠️ **THE DAY THE WALK RAN, NOT THE DAY HEAD LANDED.** This read
 *  `git log -1 --format=%cs`, which is the HEAD COMMIT'S date — so a walk run
 *  on the 15th against a commit from the 14th was stamped `verified_on:
 *  2026-12-14`. Measured and corrected 2026-12-15 while stamping the
 *  register-match walk; the field is named for when somebody watched it pass,
 *  and a field that reads as one thing and holds another is the dating defect
 *  CLAUDE.md names, committed by a tool rather than by a person.
 *
 *  `verified_at_commit` still carries the commit, so the pairing the old
 *  derivation was presumably reaching for is kept — it is just carried by the
 *  field that means it. */
const today = new Date().toISOString().slice(0, 10)

const text = readFileSync(WALKS_MD, "utf8")
const m = /<!-- walks:begin -->\s*```json\s*([\s\S]*?)```\s*<!-- walks:end -->/.exec(text)
if (!m) throw new Error("WALKS.md has no walks:begin/walks:end JSON block")
const entries = JSON.parse(m[1])

// Positional arguments name the walks that were actually run. A name matches
// by substring, so `union-form` selects `union-form-walkthrough.spec.ts` — the
// same spelling the Playwright invocation takes.
const only = process.argv.slice(2).filter((a) => !a.startsWith("--"))
const selected = entries.filter(
  (e) => only.length === 0 || only.some((n) => e.walk.includes(n)),
)
if (only.length > 0) {
  const matched = new Set(selected.map((e) => e.walk))
  // ⚠️ A name matching nothing is an ERROR, not a silent no-op. Stamping
  // "union-from" and getting a clean exit would report success over an entry
  // that was never touched.
  const missed = only.filter(
    (n) => ![...matched].some((w) => w.includes(n)),
  )
  if (missed.length) {
    throw new Error(`no walk matches: ${missed.join(", ")}`)
  }
  console.error(`stamping ${selected.length} of ${entries.length} walks: ` +
                `${[...matched].sort().join(", ")}`)
} else {
  console.error(
    `⚠️  stamping ALL ${entries.length} walks — this asserts every one of them ` +
    `ran green. Name the walks you ran to stamp only those.`)
}

// Paths to DECLARE as dependencies, without claiming a new run.
const addDeps = process.argv
  .filter((a) => a.startsWith("--add-dep="))
  .map((a) => a.slice("--add-dep=".length))
  .filter(Boolean)

// Paths whose RECORDED hash is to be corrected — see the note above.
const redeclare = process.argv
  .filter((a) => a.startsWith("--redeclare="))
  .map((a) => a.slice("--redeclare=".length))
  .filter(Boolean)

if ((addDeps.length || redeclare.length) && only.length === 0) {
  throw new Error(
    "--add-dep and --redeclare need the walks named. Applying either to every " +
      "walk is what `declared per walk` exists to prevent.",
  )
}

for (const e of selected) {
  // Keep the declared dependency set; recompute every hash, and always include
  // the walk's own file — an edited walk has not been re-run.
  const paths = Object.keys(e.fingerprints ?? {})
  const deps = paths.length ? paths : [`tests/local/${e.walk}`]
  if (!deps.includes(`tests/local/${e.walk}`)) deps.unshift(`tests/local/${e.walk}`)
  for (const d of addDeps) if (!deps.includes(d)) deps.push(d)

  // ⚠️ **ADD-ONLY MODE LEAVES THE DATE, THE COMMIT AND THE EXISTING HASHES
  // ALONE.** Declaring a dependency is not evidence the walk passed again, and
  // recomputing the hashes it already had would silently absorb a change to a
  // file nobody re-walked — which is the whole thing the guard detects.
  //
  // `--redeclare` is the one exception, and it is narrow: the path named there
  // has its hash recomputed, because the HASHING moved rather than the file.
  if (addDeps.length || redeclare.length) {
    const kept = e.fingerprints ?? {}
    e.fingerprints = Object.fromEntries(
      deps
        .sort()
        .map((p) => [p, redeclare.includes(p) ? fingerprintOf(p) : kept[p] ?? fingerprintOf(p)]),
    )
    continue
  }

  e.verified_at_commit = head
  e.verified_on = today
  e.fingerprints = Object.fromEntries(deps.sort().map((p) => [p, fingerprintOf(p)]))
}

const block = JSON.stringify(entries, null, 2)
if (process.argv.includes("--write")) {
  writeFileSync(
    WALKS_MD,
    text.replace(
      m[0],
      `<!-- walks:begin -->\n\`\`\`json\n${block}\n\`\`\`\n<!-- walks:end -->`,
    ),
  )
  console.error(`WALKS.md rewritten at ${head} (${today})`)
} else {
  console.log(block)
}
