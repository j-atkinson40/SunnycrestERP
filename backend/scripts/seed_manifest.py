"""The seed tier MANIFEST (perf pass, 2026-07) — declared per seed, with a
one-line justification. Never inferred.

TIERS:
  all         (the default — seeds not listed here run everywhere)
  local-only  runs ONLY on a developer machine. Skipped whenever
              RAILWAY_GIT_COMMIT_SHA is set (any Railway deploy — staging
              AND production). The marker matters: staging deliberately
              runs with ENVIRONMENT=dev, so the ENVIRONMENT variable
              cannot distinguish staging from a laptop — the Railway
              commit marker can (it's also what /api/health reports).
  manual      never run by the canonical runner — ops tools that happen
              to match the seed_*.py naming convention.

The canonical runner (run_canonical_seeds.sh) asks this module once per
boot (`python -m scripts.seed_manifest --skips`) and logs each skip WITH
its declared reason — a skipped seed is visible in every boot log, never
silently absent.
"""
from __future__ import annotations

import os
import sys

# name -> (tier, one-line justification)
TIERS: dict[str, tuple[str, str]] = {
    # ── the five demo seeds that had no production guard (2026-10-24) ──────────
    #
    # ⚠️ THESE RAN ON EVERY PRODUCTION DEPLOY AND NOTHING STOPPED THEM. Measured
    # 2026-10-23 while classifying the boot seeds: `seed_jcf_demo` carries an
    # ENVIRONMENT refusal and these five do not, so the canonical runner started a
    # Python process for each of them on production, 55 seeds deep, to write demo
    # data.
    #
    # ⚠️ AND THE HAZARD IS NOT HYPOTHETICAL, THOUGH IT HAS NOT FIRED. `seed_quotes`
    # and `seed_saved_orders` share a `pick_tenant` that prefers `testco` and
    # otherwise takes THE FIRST ACTIVE COMPANY WITH THE SALES MODULE, under a comment
    # reading "When Sunnycrest onboards, relocate deliberately" — a deferred decision
    # never made, and Sunnycrest is live. On production that fallback resolves to
    # `sunnycrest` (created 2026-03-27). It has not fired only because `testco`
    # exists on production and the preferred branch wins: measured, all 8 quotes and
    # 2 saved orders are in `testco` and none in `sunnycrest`. Deleting `testco`
    # would redirect demo quotes into the real company's books on the next deploy.
    #
    # ⚠️ `manual` RATHER THAN A GUARD INSIDE EACH SCRIPT, for the reason the entry
    # below gives for the demo catalogue: a tier is read ONCE per boot and logged with
    # its reason, where five separate ENVIRONMENT checks are five chances to write one
    # that fails open — which `railway-prep.sh` records having already happened once
    # (`!= "production"` inferred "dev" from a MISSING variable and created
    # `hopkins-fh` on production 73 seconds after that guard was committed).
    "seed_quotes": (
        "manual",
        "4 sample quotes for the Quoting Hub demo. No ENVIRONMENT guard, and its "
        "`pick_tenant` falls back to the first active company with the sales module — "
        "`sunnycrest` on production. Invoked by seed_dev.sh for local dev and CI.",
    ),
    "seed_saved_orders": (
        "manual",
        "2 sample saved orders for the Compose-templates demo. Same unguarded "
        "`pick_tenant` fallback as seed_quotes. Local dev and CI only.",
    ),
    # ⚠️ TARGETS ONE NAMED TENANT, SO IT IS NOT PART OF BUILDING A DATABASE.
    # `seed_payroll_week44` seeds the anonymized week-44 dues fixture into
    # `sunnycrest` specifically, and exits 1 when that tenant is absent — which
    # is correct for an ops tool and wrong for the canonical runner, because CI
    # builds a database with no `sunnycrest` in it.
    #
    # Measured: it broke Backend CI at the "Seed the canonical set" step on
    # a845d2d1 — `[seed_payroll_week44] no tenant with slug 'sunnycrest'` ->
    # rc=1 -> `[seed-dev] FAILED: 1 seed(s) failed`. The step fails before the
    # test gate runs, so one undeclared seed took the whole job down.
    #
    # Declared `manual` rather than softened to exit 0, because the tier is read
    # ONCE per boot and LOGGED WITH THIS REASON, where an in-script "skip if the
    # tenant is missing" is a guard that would also hide a real misuse — someone
    # running it against the wrong database would get silence instead of a
    # refusal.
    "seed_payroll_week44": (
        "manual",
        "Week-44 union dues fixture for the `sunnycrest` tenant only "
        "(anonymized E01-E13). Ensure-only and preserve-aware; refuses on "
        "ENVIRONMENT=production. Exits 1 when the tenant is absent, so it must "
        "not run in the canonical sequence, which builds databases that have no "
        "sunnycrest. Run it by hand per tenant: "
        "`python -m scripts.seed_payroll_week44 --tenant-slug sunnycrest`.",
    ),
    "seed_nl_demo_data": (
        "manual",
        "Phase 4 NL-overlay demo companies and cases, written against `testco` by "
        "default. Nothing for production to do with them.",
    ),
    "seed_demo_artifact_focuses": (
        "manual",
        "MoC option-3 demo artifacts — two focus configs. Demo content by its own "
        "docstring; platform-scope rows, so no tenant fallback, but still not "
        "production's.",
    ),
    "seed_demo_artifact_workflows": (
        "manual",
        "MoC option-3 demo artifact — the Invoice & Statement Run workflow. Same "
        "reasoning as seed_demo_artifact_focuses.",
    ),

    "seed_sunnycrest_demo_catalog": (
        "manual",
        "gives the canonical dev/CI sunnycrest the demo catalogue four tests are "
        "written against. local-only because `run_canonical_seeds.sh` runs on every "
        "production deploy and production's sunnycrest holds the REAL company's real "
        "catalogue — writing demo products there would be a production write nobody "
        "asked for. Backend CI was red from 2026-10-16 to 2026-10-21 for want of this "
        "data; see the seed's own docstring for the reproduction. ⚠️ `manual` RATHER "
        "THAN `local-only` BECAUSE THE RUNNER'S ORDER CANNOT BE RELIED ON: `find | "
        "sort -z` collates ignoring punctuation, so seed_sunnycrest_demo_catalog "
        "sorted BEFORE seed_sunnycrest and found no tenant to attach to — measured, "
        "the seed logged 'nothing to do' and CI stayed red. It is invoked explicitly "
        "at the END of scripts/seed_dev.sh, which local dev and CI both run and no "
        "deploy ever calls.",
    ),

    "seed_full_year_e2e": (
        "local-only",
        "a full 2025 calendar of accounting E2E fixtures (cleanup + rebuild "
        "every run) — dev-scale test data with no staging job",
    ),
    "seed_agent_test": (
        "local-only",
        "a month-end-close agent-test fixture (4 customers with known "
        "anomaly triggers, clean+rebuild every run) — its cleanup FK-fails "
        "on staging where seed_dispatch_demo's deliveries reference its "
        "customers; dev-scale test data with no staging job (the first "
        "staging [seed-timing] profile caught it)",
    ),
    "seed_intelligence_dev_executions": (
        "local-only",
        "synthetic intelligence traffic that samples dev-only entities "
        "(ringcentral_call_log rows exist locally, not on staging — the "
        "FK flip-flop's root)",
    ),
    "seed_staging_api": (
        "manual",
        "an HTTP client aimed at the staging API — boot prep runs BEFORE "
        "the server answers (the order/timing flip-flop's root: it only "
        "passed when the previous container still served); an ops tool, "
        "not a boot seed",
    ),
    "seed_accounting_demo": (
        "manual",
        "an --tenant-slug-REQUIRED ops tool, not a boot seed. Its argparse "
        "marks the slug `required=True`, so the runner's bare invocation "
        "exits rc=2 on EVERY canonical run — including every staging deploy, "
        "where it has been a standing WARN in the boot log. Same shape as "
        "seed_reconciliation_test below: giving it a default tenant would seed "
        "demo accounting data into that tenant on every deploy, which is the "
        "harm that entry exists to prevent. Run it explicitly with a slug.",
    ),
    # ⚠️ ADDED 2026-11-10, AND IT WOULD HAVE TAKEN BACKEND CI DOWN. The
    # canonical runner DISCOVERS every `seed_*.py` and invokes it with no
    # arguments, so a script whose argparse marks anything `required=True`
    # exits rc=2 — not 0 and not the declared-skip 3 — and `seed_dev.sh` fails
    # the step before the test gate runs. That is exactly how this payroll arc
    # already turned Backend CI red once, with
    # `seed_payroll_rule_set_2026_11_09` returning 1 on a fresh database.
    #
    # ⚠️ Declared `manual` rather than softened with an in-script "no slug, so
    # skip", for the reason the `seed_payroll_week44` entry above gives: the
    # tier is read ONCE per boot and LOGGED WITH THIS REASON, whereas a silent
    # in-script skip would also hide a real misuse — someone running this
    # against the wrong database would get silence instead of a refusal.
    "seed_payroll_base_rule_set": (
        "manual",
        "Creates a tenant's FIRST payroll rule set — the accountant's workbook "
        "values, every key `assumed`. An --tenant-slug-REQUIRED ops tool with "
        "no default, so the runner's bare invocation exits rc=2. Turning "
        "payroll on is a per-tenant decision and a default would give three "
        "other tenants a rulebook nobody asked for. It also refuses a tenant "
        "that already has one, because a tuned rate is the accountant's "
        "decision. Run it explicitly: `python -m "
        "scripts.seed_payroll_base_rule_set --tenant-slug sunnycrest "
        "--commit`. See docs/runbooks/payroll-production-turn-on.md.",
    ),
    # ⚠️ **CAUGHT BY CI, AND A LOCAL DATABASE COULD NOT HAVE SEEN IT.** This
    # seed was written without a manifest entry, so it took the `all` default
    # and the canonical runner executed it — creating a SECOND tenant with
    # `payroll_data_enabled` on. `test_the_switch_is_per_company` asserts
    # exactly one tenant has it and went red: *"1 other tenant(s) have payroll
    # data enabled"*. The guard is right, and nothing on a laptop runs the
    # canonical seeds before the suite.
    #
    # ⚠️ AND THE DEFAULT IS THE DANGEROUS DIRECTION. An unlisted seed runs
    # EVERYWHERE. The script's own `_refuse_production` covers production and
    # covers NOTHING ELSE: staging deliberately boots with ENVIRONMENT=dev —
    # the reason the `local-only` tier keys off the Railway commit marker
    # instead — so the refusal is silent exactly where this ran. CI proved it
    # by running the thing.
    #
    # `manual` rather than a second in-script guard, for the reason the
    # entries above give: the tier is read once per boot and LOGGED WITH THIS
    # REASON, where an in-script skip is silent and would also hide a real
    # misuse.
    # ⚠️ **DECLARED `manual` BECAUSE IT HAS A PREREQUISITE AND THE RUNNER IS
    # ALPHABETICAL.** It needs a payroll week, which `seed_week44_walkthrough`
    # creates — and "h" sorts before "w", so the canonical runner reached this
    # first, got "no payroll week", and the whole boot failed on it. Measured
    # on CI run 48324277062: 52 attempted, 50 succeeded, **1 failed**, and the
    # failure was this.
    #
    # ⚠️ `manual` RATHER THAN SOFTENING THE SCRIPT TO EXIT 0 WHEN THERE IS NO
    # WEEK. An in-script skip is silent and would hide a real misuse — somebody
    # running this by hand against a tenant with no week would get nothing and
    # no reason. The tier is read once per boot and LOGGED WITH THIS REASON.
    "seed_hours_question_walkthrough": (
        "manual",
        "Puts one open hours question between a walkthrough asker and a "
        "walkthrough answerer, for `hours-question-phone-walkthrough.spec.ts` "
        "to answer at 390x844. Depends on `seed_week44_walkthrough` having "
        "created the week, the finding and the asking user, so it cannot run "
        "in an alphabetical sweep. Run it second, by hand, beside two local "
        "servers: `python scripts/seed_week44_walkthrough.py && python "
        "scripts/seed_hours_question_walkthrough.py`. See "
        "frontend/tests/local/WALKS.md.",
    ),
    "seed_week44_walkthrough": (
        "manual",
        "Stages week 44 for `payroll-week44-walkthrough.spec.ts` and for "
        "`seed_hours_question_walkthrough`, which depends on it. ⚠️ **MANUAL "
        "BECAUSE IT NOW CREATES A COMPANY**, exactly as "
        "`seed_register_backfill_walkthrough` does and for the same reason: "
        "`run_canonical_seeds.sh` runs on every deploy, and a walk fixture has "
        "no business creating a tenant on a shared environment. It refuses "
        "ENVIRONMENT=production, so the harm was bounded to staging — bounded "
        "is not the same as none. ⚠️ Until 2026-12-10 it wrote into `testco` "
        "and was therefore safe to sweep; that is precisely what made it "
        "unsafe in the other direction, wiping testco's payroll rows and "
        "committing a register whose one-cent disagreement broke three money "
        "tests. Run it by hand beside two local servers: `python "
        "scripts/seed_week44_walkthrough.py`. See frontend/tests/local/WALKS.md.",
    ),
    "seed_register_backfill_walkthrough": (
        "manual",
        "Stages the register BACKFILL that `register-backfill-walkthrough."
        "spec.ts` reads: its own tenant, an admin, five synthetic checks "
        "already stored and their rates deleted, so the walk's upload inserts "
        "nothing and writes three rates. A walk fixture run by hand beside "
        "two local servers — it creates a company and enables payroll data, "
        "so no boot should run it on any environment. Run it explicitly: `SECRET_KEY=… "
        "DATABASE_URL=…note5a_clean python "
        "scripts/seed_register_backfill_walkthrough.py`. See "
        "frontend/tests/local/WALKS.md.",
    ),
    "seed_reconciliation_test": (
        "manual",
        "W-2 reconciliation matcher test substrate — an on-demand ops tool, "
        "NOT a boot seed. Bare invocation defaults to --tenant-slug sunnycrest "
        "and cleanup+re-seeds (would reset the Books Review Phase 2 queue on "
        "every deploy, and it carries no ENVIRONMENT=production guard). Run "
        "explicitly with a tenant when you want it.",
    ),
    # ── The --apply-gated set: the runner passes no flags, so these have
    # only ever DRY-RUN at boot — a scan that seeds nothing and burns
    # minutes. Each is an explicitly-invoked ops moment, not a boot seed.
    "seed_pending_attention_backfill": (
        "manual",
        "a one-time (c)-arc backfill, --apply-gated — the runner's bare "
        "invocation dry-run-scans EVERY awaiting-attention substrate and "
        "seeds nothing (the sweep's single largest time sink)",
    ),
    "seed_task_substrate_backfill": (
        "manual",
        "a one-time task-substrate backfill, --apply-gated — bare "
        "invocation is a no-op scan",
    ),
    "seed_email_demo": (
        "manual",
        "--apply-gated email demo fixture — bare invocation seeds nothing",
    ),
    "seed_email_inbox_demo": (
        "manual",
        "--apply-gated email demo fixture — bare invocation seeds nothing",
    ),
    "seed_email_labels_demo": (
        "manual",
        "--apply-gated email demo fixture — bare invocation seeds nothing",
    ),
    "seed_email_quote_approval_demo": (
        "manual",
        "--apply-gated email demo fixture — bare invocation seeds nothing "
        "AND exit-4s on its seed_email_demo prereq (the second warn-tally "
        "entry, dead by declaration)",
    ),
}

_VALID_TIERS = {"all", "local-only", "manual"}


def is_deployed() -> bool:
    """A Railway deploy (staging or production) vs a developer machine."""
    return bool(os.environ.get("RAILWAY_GIT_COMMIT_SHA"))


def skips() -> list[tuple[str, str, str]]:
    """The (name, tier, why) list the runner must skip in THIS environment."""
    out = []
    deployed = is_deployed()
    for name, (tier, why) in sorted(TIERS.items()):
        assert tier in _VALID_TIERS, f"{name}: unknown tier {tier!r}"
        if tier == "manual" or (tier == "local-only" and deployed):
            out.append((name, tier, why))
    return out


if __name__ == "__main__":
    if "--skips" in sys.argv:
        for name, tier, why in skips():
            print(f"{name}\t{tier}\t{why}")
    else:
        for name, (tier, why) in sorted(TIERS.items()):
            print(f"{name}\t{tier}\t{why}")
