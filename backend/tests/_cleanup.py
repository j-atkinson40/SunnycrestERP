"""Shared test teardown — FK-safe purge of test-created companies.

⚠️ A SERVICE THAT COMMITS INTERNALLY MAKES THE CALLER'S ROLLBACK A LIE.
Read this before deciding a `finally: s.rollback()` fixture is teardown. Three
services found doing it, in one week, each caught the same way:

    generate_insight        — writes behavioral_insights and commits
    run_health_check        — writes audit_health_checks and commits
    initialize_checklist    — writes the checklist, items and scenarios, commits

A test that calls one of these passes, rolls back, and leaves rows. Nothing in
the test can see that: the assertions are about return values, and the session
that would have shown the residue is closed. **Only a row COUNT across the
session sees it** — which is what `conftest.py`'s COMPANY LITTER tripwire does,
and it is why that tripwire is not redundant with per-file cleanup. It caught
all three.

So: when a test exercises a service rather than a query, assume it may commit
until you have looked. Either sweep the tables it writes (see
`tests/_tenant.py`'s `child_tables`) or track the ids you create and delete them
in a module-scoped teardown. The rollback still earns its place for everything
that did NOT reach a committing service — it is insufficient, not useless.


ONE place for the company FK-cascade order so per-file teardown fixtures
don't each re-derive the graph and drift (S-5 CI-clean). The
accounting/workflow suites create companies plus a web of children —
agent_jobs (with non-cascading referrers agent_activity_log /
agent_schedules / period_locks), reconciliation runs/transactions,
payments, vendor bills, workflows/runs. Deleting the company alone
FK-fails; this deletes children first, in order. Extra DELETEs over empty
sets are harmless no-ops, so a single ordered list covers the union of
tables the suites touch.

Usage in a module-scoped teardown fixture:

    from tests._cleanup import purge_companies_by_slug

    @pytest.fixture(scope="module", autouse=True)
    def _cleanup():
        yield
        s = SessionLocal()
        try:
            purge_companies_by_slug(s, "myprefix-%")
        finally:
            s.close()
"""
from __future__ import annotations

import pytest
from sqlalchemy import text

# FK-safe order: children before parents. agent_run_steps + agent_anomalies
# cascade from agent_jobs; the non-cascading referrers are cleared first.
#: ⚠️ `platform_users` IS DELIBERATELY ABSENT, AND ITS ABSENCE IS NOT THE
#: OVERSIGHT IT LOOKS LIKE. Every statement below is company-scoped
#: (`WHERE … = ANY(:ids)`), and `platform_users` has neither a `company_id` nor a
#: `tenant_id` — it is the separate platform-realm identity store (Phase 8e.2).
#: The only company-scoped statement expressible over it is none at all; the only
#: unscoped one would delete the four real dev accounts along with the litter.
#:
#: Its teardown therefore lives in `conftest.py::_platform_user_run_teardown`,
#: keyed on `tests/_ids.RUN_ID`, which is run-scoped rather than company-scoped
#: and is the right shape for a table with no tenant column.
#:
#: This note exists because 7,786 rows accumulated here unreported — no teardown
#: reached the table and no tripwire counted it — and a reader checking "is
#: platform_users cleaned up?" against this list would have concluded it was
#: simply forgotten.
#:
#: ⚠️ THIS LIST IS ALSO INCOMPLETE FOR COMPANIES, measured 2026-09-23. It deletes
#: from 72 tables; **327** tables reference one of those without `ON DELETE
#: CASCADE`, of which **77 hold rows**. `purge_test_companies` raises partway —
#: `quotes.customer_id` blocks `DELETE FROM customers` — so a company purge
#: through this list currently cannot complete. Repairing it needs a topological
#: order built from `pg_constraint`, not another hand-added line. See
#: `docs/investigations/2026-09-23-litter-clean-applied.md`.
_PURGE_STATEMENTS = [
    # Weekly payroll dues reports (r220). Child-before-parent, and BEFORE the
    # users delete further down: `payroll_weeks.approved_by` → users.id carries
    # ON DELETE NO ACTION, which is the dominant convention for user references
    # here (195 of 284 such FKs) and is deliberate — an approval that silently
    # lost its approver is not an audit trail. The consequence is the other half
    # of that choice, stated per CLAUDE.md §5: deleting a user who approved a
    # payroll week RAISES until the week is gone, so these four lines must
    # precede the users delete rather than follow it.
    #
    # payroll_week_lines / payroll_week_results carry no tenant_id of their own
    # and are reached through payroll_weeks.
    # ⚠️ **TWO MORE PAYROLL TABLES WITH `ON DELETE NO ACTION` TO `users`, ADDED
    # 2026-12-10, AND THE ENUMERATION IS THE POINT.** Measured from
    # `pg_constraint`: of 26 `payroll_*` tables, 21 were absent from this list —
    # and all but these two were SAFE to omit, because their `tenant_id` FK
    # cascades from `companies`, so deleting the company removes them. Exactly
    # three payroll columns reference `users` with NO ACTION and therefore block
    # the users delete below: `payroll_weeks.approved_by` (already handled by
    # the four lines beneath), `payroll_hour_corrections.entered_by`, and
    # `payroll_week_decisions.decided_by`.
    #
    # ⚠️ **DEFENSIVE, NOT LOAD-BEARING — MEASURED, AND THE FIRST VERSION OF
    # THIS COMMENT CLAIMED OTHERWISE.** It said a money test whose tenant
    # recorded a correction "would fail to tear down" without these lines.
    # Break-tested 2026-12-10: removed both lines, created a tenant holding a
    # real `payroll_hour_corrections` row (control: count == 1, non-zero), and
    # the purge COMPLETED leaving zero rows. The cascade from `companies`
    # reaches them, so nothing today depends on these two statements.
    #
    # Kept anyway, and the reason is stated rather than implied: they make the
    # purge independent of an `ON DELETE` someone else chose. If either
    # `tenant_id` FK is ever narrowed to NO ACTION — which §5 records as the
    # thing a second FK silently does — these lines are what keeps the teardown
    # working. That is worth two statements; claiming they are protecting
    # something today is not.
    "DELETE FROM payroll_hour_corrections WHERE tenant_id = ANY(:ids)",
    "DELETE FROM payroll_week_decisions WHERE tenant_id = ANY(:ids)",
    "DELETE FROM payroll_week_results WHERE week_id IN (SELECT id FROM payroll_weeks WHERE tenant_id = ANY(:ids))",
    "DELETE FROM payroll_week_lines WHERE week_id IN (SELECT id FROM payroll_weeks WHERE tenant_id = ANY(:ids))",
    "DELETE FROM payroll_weeks WHERE tenant_id = ANY(:ids)",
    "DELETE FROM payroll_rates WHERE employee_id IN (SELECT id FROM payroll_report_employees WHERE tenant_id = ANY(:ids))",
    "DELETE FROM payroll_rule_sets WHERE tenant_id = ANY(:ids)",
    "DELETE FROM payroll_report_employees WHERE tenant_id = ANY(:ids)",
    # Email classification substrate. Classifications reference email_messages
    # AND workflow_runs/workflows (workflow_run_id / selected_workflow_id) — so
    # delete them before those. Then messages → threads → accounts (each
    # tenant-scoped, child-before-parent).
    "DELETE FROM workflow_email_classifications WHERE tenant_id = ANY(:ids)",
    # email_participants link via thread_id (NOT message) and also reference
    # company_entities / users / companies — delete before all of those.
    "DELETE FROM email_participants WHERE thread_id IN (SELECT id FROM email_threads WHERE tenant_id = ANY(:ids))",
    "DELETE FROM email_messages WHERE tenant_id = ANY(:ids)",
    "DELETE FROM email_threads WHERE tenant_id = ANY(:ids)",
    "DELETE FROM email_accounts WHERE tenant_id = ANY(:ids)",
    # behavioral_insights.tenant_id → companies, with no ON DELETE. It has
    # never appeared here because, until AR-1 C-2, NO insight had ever been
    # successfully created: two of the five `generate_insight` callers passed a
    # signature that does not exist and raised TypeError into a bare
    # `except Exception: pass`, and the other three had never had qualifying
    # data. Fixing the AR-drift caller made the first real rows appear and this
    # helper started failing on the companies delete — which is its own small
    # proof of how unexercised that layer was.
    "DELETE FROM behavioral_insights WHERE tenant_id = ANY(:ids)",
    # ⚠️ BOTH CLAUSES ARE NEEDED AND THE FIRST ONE ALONE WAS A SILENT GAP (2026-10-16).
    # `agent_service.log_activity(db, tenant_id, ...)` takes `job_id` as OPTIONAL and the
    # end-of-day batch calls it without one — so those rows carry `tenant_id` and a NULL
    # `job_id`, and a delete keyed on `job_id IN (...)` misses every one of them. The
    # company delete then fails on `agent_activity_log_tenant_id_fkey`, which is how this
    # was found: a new test whose subject writes an activity row with no job.
    #
    # Keyed on `tenant_id` is the complete predicate; the job_id clause is kept because
    # the column is nullable in the other direction too — a row could in principle carry
    # a job for a tenant whose own id was already cleared.
    "DELETE FROM agent_activity_log WHERE tenant_id = ANY(:ids)",
    "DELETE FROM agent_activity_log WHERE job_id IN (SELECT id FROM agent_jobs WHERE tenant_id = ANY(:ids))",
    "UPDATE agent_schedules SET last_job_id = NULL WHERE last_job_id IN (SELECT id FROM agent_jobs WHERE tenant_id = ANY(:ids))",
    "DELETE FROM period_locks WHERE tenant_id = ANY(:ids)",
    "DELETE FROM agent_jobs WHERE tenant_id = ANY(:ids)",
    "DELETE FROM agent_schedules WHERE tenant_id = ANY(:ids)",
    # company_modules.company_id → companies with NO ON DELETE, so a company
    # that ever had a module enabled cannot be deleted until this runs. Its
    # ABSENCE here is why `purge_companies_by_slug` began failing with
    # `company_modules_company_id_fkey`, and the failure is self-sustaining in
    # the way canon describes: each failed teardown leaks the company, and the
    # leaked rows make the next one fail. Local dev went 436 → 812 companies
    # before anyone looked. Found 2026-09-08 by phase 5c's gate, which is
    # unrelated to it — the errors reproduce with 5c downgraded.
    "DELETE FROM company_modules WHERE company_id = ANY(:ids)",
    # ⚠️ ADDED 2026-09-10, ENUMERATED RATHER THAN ONE AT A TIME.
    #
    # `purge_companies_by_slug` began failing on a `tax_periods` FK. Adding just
    # that table would have fixed the symptom and left the next one waiting, so
    # the FK surface was enumerated instead: of 387 tables that FK-reference
    # `companies`, this helper covered 58. These seven are the ones the `ts-%`
    # test tenants actually populate, found by counting rows rather than by
    # reading model files.
    #
    # ⚠️ THE OTHER 322 ARE STILL UNCOVERED. This helper is a hand-maintained
    # list over a 387-table surface, and it fails on whichever table a new test
    # first populates — silently, as a teardown error attributed to whoever ran
    # last. A dependency-ordered dynamic purge is the real fix and is not this
    # session's work; recorded so the next failure is recognised as this
    # pattern rather than re-diagnosed.
    "DELETE FROM tax_periods WHERE company_id = ANY(:ids)",
    "DELETE FROM briefings WHERE company_id = ANY(:ids)",
    "DELETE FROM delivery_settings WHERE company_id = ANY(:ids)",
    "DELETE FROM document_deliveries WHERE company_id = ANY(:ids)",
    "DELETE FROM focus_sessions WHERE company_id = ANY(:ids)",
    "DELETE FROM ai_settings WHERE tenant_id = ANY(:ids)",
    "DELETE FROM financial_health_scores WHERE tenant_id = ANY(:ids)",
    "DELETE FROM agent_alerts WHERE tenant_id = ANY(:ids)",
    "DELETE FROM tenant_alerts WHERE tenant_id = ANY(:ids)",
    # workflow_review_items reference workflow_runs (run_id CASCADE) — delete
    # before the runs.
    "DELETE FROM workflow_review_items WHERE company_id = ANY(:ids)",
    "DELETE FROM workflow_runs WHERE company_id = ANY(:ids)",
    "DELETE FROM workflow_steps WHERE workflow_id IN (SELECT id FROM workflows WHERE company_id = ANY(:ids))",
    "DELETE FROM workflows WHERE company_id = ANY(:ids)",
    # r148/r149 (Books Review Phase 2 A-1b/A-3): these cascade via
    # reconciliation_transactions' ondelete=CASCADE, but delete them explicitly
    # first so the helper stays honest if that cascade is ever removed
    # (children-first discipline).
    "DELETE FROM reconciliation_payment_claims WHERE tenant_id = ANY(:ids)",
    "DELETE FROM reconciliation_match_candidates WHERE tenant_id = ANY(:ids)",
    # r151 (B-4): flags first — the flag_id FK is ondelete SET NULL, so deleting
    # flags clears the exceptions' back-reference before the exceptions go.
    "DELETE FROM reconciliation_flags WHERE tenant_id = ANY(:ids)",
    "DELETE FROM reconciliation_exceptions WHERE tenant_id = ANY(:ids)",
    "DELETE FROM reconciliation_transactions WHERE tenant_id = ANY(:ids)",
    "DELETE FROM reconciliation_adjustments WHERE tenant_id = ANY(:ids)",
    "DELETE FROM reconciliation_runs WHERE tenant_id = ANY(:ids)",
    # r154 (Ledger Posting L-2): keyword rows now book a draft JE, so journal
    # entries are part of any tenant subtree that ran matching. MUST follow
    # reconciliation_transactions — its journal_entry_id FK has NO ON DELETE
    # clause (deliberately: a cleared row must not be silently unlinked from the
    # entry it booked), so the entries cannot go until the transactions have.
    # Lines first, then entries — children-first, same as the block above.
    # r155 (AR-2) adds a SECOND dependent on journal_entries:
    # customer_payments.journal_entry_id, also FK'd with no ON DELETE and for
    # the same reason — deleting an entry a recorded payment points at should be
    # refused, not silently unlink it. The payments themselves are deleted lower
    # down (their applications reference invoices, so the pair cannot move up),
    # so the LINK is cleared here instead. Nulling a column whose row is about
    # to be deleted anyway is safe and keeps this block's invariant: nothing
    # references a journal entry by the time entries go.
    "UPDATE customer_payments SET journal_entry_id = NULL "
    "WHERE company_id = ANY(:ids)",
    "DELETE FROM journal_entry_lines WHERE tenant_id = ANY(:ids)",
    "DELETE FROM journal_entries WHERE tenant_id = ANY(:ids)",
    # Plaid substrate (children-first). bank_accounts.financial_account_id references
    # financial_accounts, so these precede it; reconciliation_transactions.bank_transaction_id
    # is ondelete=SET NULL and already deleted above.
    "DELETE FROM bank_transactions WHERE tenant_id = ANY(:ids)",
    "DELETE FROM bank_accounts WHERE tenant_id = ANY(:ids)",
    "DELETE FROM plaid_category_mappings WHERE tenant_id = ANY(:ids)",
    "DELETE FROM plaid_items WHERE tenant_id = ANY(:ids)",
    "DELETE FROM financial_accounts WHERE tenant_id = ANY(:ids)",
    # Reporting + audit intelligence (RI-1). These carry a companies FK at the
    # DATABASE level that the models do not declare — `ReportCommentary.tenant_id`
    # is a plain String(36) in Python, but `report_commentary_tenant_id_fkey`
    # exists in Postgres, so a purge that skips them fails on the FK rather than
    # leaving litter. audit_preflight_results references audit_packages, so it
    # precedes it; audit_packages and report_runs precede companies.
    "DELETE FROM report_commentary WHERE tenant_id = ANY(:ids)",
    "DELETE FROM report_forecasts WHERE tenant_id = ANY(:ids)",
    "DELETE FROM report_snapshots WHERE tenant_id = ANY(:ids)",
    "DELETE FROM audit_preflight_results WHERE tenant_id = ANY(:ids)",
    "DELETE FROM audit_health_checks WHERE tenant_id = ANY(:ids)",
    "DELETE FROM audit_packages WHERE tenant_id = ANY(:ids)",
    "DELETE FROM report_runs WHERE tenant_id = ANY(:ids)",

    # tenant_gl_mappings: financial_accounts.gl_account_id FK's here (r153, Ledger
    # Posting arc), so it MUST follow financial_accounts and precede companies.
    "DELETE FROM tenant_gl_mappings WHERE tenant_id = ANY(:ids)",
    "DELETE FROM customer_payment_applications WHERE payment_id IN (SELECT id FROM customer_payments WHERE company_id = ANY(:ids))",
    "DELETE FROM customer_payments WHERE company_id = ANY(:ids)",
    "DELETE FROM vendor_payments WHERE company_id = ANY(:ids)",
    "DELETE FROM vendor_bill_lines WHERE bill_id IN (SELECT id FROM vendor_bills WHERE company_id = ANY(:ids))",
    "DELETE FROM vendor_bills WHERE company_id = ANY(:ids)",
    # Invoices: after customer_payment_applications (which references invoice_id,
    # deleted above) and before customers (which invoices reference).
    "DELETE FROM invoice_lines WHERE invoice_id IN (SELECT id FROM invoices WHERE company_id = ANY(:ids))",
    "DELETE FROM invoices WHERE company_id = ANY(:ids)",
    # Social-service certs reference sales_orders (order_id, unique NOT NULL);
    # sales_orders reference customers. Delete certs → order lines → orders
    # before customers below.
    "DELETE FROM social_service_certificates WHERE company_id = ANY(:ids)",
    # ⚠️ `deliveries` BLOCKS BOTH `sales_orders` AND `customers`, AND WAS MISSING
    # (2026-10-16). It carries non-cascading FKs on `order_id` AND `customer_id`, so a
    # purge raised `deliveries_customer_id_fkey` the first time a test let the
    # auto-create-delivery hook fire — which nothing had done before, because
    # `auto_create_delivery_from_order` is False on every tenant and the hook had never
    # created a row in a test. Same shape as the `agent_activity_log` gap fixed earlier
    # today: the helper covers the tables the existing suites happen to touch, and the
    # next test to exercise a new path finds the next hole.
    #
    # Delete its children first — stops reference the delivery, not the order.
    "DELETE FROM delivery_stops WHERE delivery_id IN (SELECT id FROM deliveries WHERE company_id = ANY(:ids))",
    "DELETE FROM deliveries WHERE company_id = ANY(:ids)",
    "DELETE FROM sales_order_lines WHERE sales_order_id IN (SELECT id FROM sales_orders WHERE company_id = ANY(:ids))",
    "DELETE FROM sales_orders WHERE company_id = ANY(:ids)",
    "DELETE FROM customers WHERE company_id = ANY(:ids)",
    # ⚠️ `cemeteries` WAS MISSING AND BLOCKS `companies`, found 2026-10-29 by the
    # first test in this suite to seed one. It must follow `sales_orders` above,
    # which carries `cemetery_id`. Added here rather than as a local delete list
    # in the test, per CLAUDE.md: "extend the helper rather than writing a local
    # delete list" — this file is where the FK order is meant to live.
    "DELETE FROM cemeteries WHERE company_id = ANY(:ids)",
    "DELETE FROM vendors WHERE company_id = ANY(:ids)",
    # activity_log.master_company_id → company_entities — delete before it.
    "DELETE FROM activity_log WHERE master_company_id IN (SELECT id FROM company_entities WHERE company_id = ANY(:ids))",
    # company_entities (CRM) is referenced by customers/vendors/contacts/invoices/
    # email_participants/activity_log (all deleted above) — delete after those,
    # before companies. One statement handles the parent_company_id self-ref.
    "DELETE FROM company_entities WHERE company_id = ANY(:ids)",
    # Task substrate + audit (B-4: the "Ask someone" flag creates a Task, which
    # fires the audit subscriber). audit_logs.user_id and vault_items.company_id
    # would otherwise block the users/companies deletes. task_details cascades
    # from vault_items; reconciliation_flags.task_id (→ vault_items) is deleted
    # in the reconciliation block above.
    "DELETE FROM audit_logs WHERE company_id = ANY(:ids)",
    "DELETE FROM notifications WHERE company_id = ANY(:ids)",
    "DELETE FROM triage_snoozes WHERE company_id = ANY(:ids)",
    # tasks.assignee_user_id / created_by_user_id → users; delete before users.
    "DELETE FROM tasks WHERE company_id = ANY(:ids)",
    # tenant-scoped triage-backed entities with no child rows in these tests.
    "DELETE FROM safety_program_generations WHERE tenant_id = ANY(:ids)",
    "DELETE FROM urn_catalog_sync_logs WHERE tenant_id = ANY(:ids)",
    "DELETE FROM task_details WHERE vault_item_id IN (SELECT id FROM vault_items WHERE company_id = ANY(:ids))",
    "DELETE FROM vault_items WHERE company_id = ANY(:ids)",
    "DELETE FROM vaults WHERE company_id = ANY(:ids)",
    # ⚠️ PRODUCTS, ADDED 2026-10-03, AND THIS IS A PARTIAL FIX THAT SAYS SO.
    # `products` was absent entirely, so ANY test creating a product row could not
    # purge its company at all — `DELETE FROM companies` raised on
    # products_company_id_fkey. Found by the first test to create one
    # (test_import_product_templates_r2b3).
    #
    # ⚠️ 21 TABLES REFERENCE `products`, ALL `NO ACTION`. Of those, only
    # `sales_order_lines` and `invoice_lines` are deleted above. The other 19 —
    # quote_lines, purchase_order_lines, inventory_items, inventory_transactions,
    # bill_of_materials, bom_lines, work_orders, work_order_products,
    # production_log_entries, ops_production_log_entries, production_mold_configs,
    # product_aliases, product_bundle_components, product_price_tiers,
    # product_substitution_rules (x2), stock_replenishment_rules,
    # historical_orders, historical_products — will still block this delete if a
    # test created one.
    #
    # Placed here rather than completed, because completing it is the larger job
    # CLAUDE.md §11 describes: 147 of the 327 non-cascading references belong at
    # the SCHEMA level as ON DELETE CASCADE, not in a hand-maintained list. This
    # makes the common case work and leaves the rest to fail LOUDLY rather than
    # pretending coverage.
    "DELETE FROM products WHERE company_id = ANY(:ids)",
    # --- the onboarding family, added 2026-10-05 ----------------------------
    # ⚠️ ALL TEN WERE ABSENT, so any test that initialized an onboarding
    # checklist could not purge its company. Surfaced by the product-import
    # route repair, whose completion test calls `initialize_checklist` and whose
    # teardown then failed on tenant_onboarding_checklists_tenant_id_fkey.
    #
    # Order is children-first and taken from pg_constraint, not from memory:
    #   onboarding_scenario_steps   -> onboarding_scenarios
    #   onboarding_checklist_items  -> tenant_onboarding_checklists, users
    #   onboarding_checklists       -> onboarding_templates, users
    # Every one is ON DELETE NO ACTION (confdeltype 'a'), which is why each
    # blocks the companies delete independently.
    #
    # ⚠️ The two that also reference `users` must precede the users delete
    # below — onboarding_checklist_items.completed_by and
    # onboarding_help_dismissals.employee_id. Placing this block after
    # `products` and before `users` satisfies both.
    "DELETE FROM onboarding_scenario_steps WHERE tenant_id = ANY(:ids)",
    "DELETE FROM onboarding_scenarios WHERE tenant_id = ANY(:ids)",
    "DELETE FROM onboarding_checklist_items WHERE tenant_id = ANY(:ids)",
    "DELETE FROM tenant_onboarding_checklists WHERE tenant_id = ANY(:ids)",
    "DELETE FROM onboarding_checklists WHERE company_id = ANY(:ids)",
    "DELETE FROM onboarding_templates WHERE company_id = ANY(:ids)",
    "DELETE FROM onboarding_data_imports WHERE tenant_id = ANY(:ids)",
    "DELETE FROM onboarding_integration_setups WHERE tenant_id = ANY(:ids)",
    "DELETE FROM onboarding_help_dismissals WHERE tenant_id = ANY(:ids)",
    "DELETE FROM extension_customer_onboarding WHERE tenant_id = ANY(:ids)",
    "DELETE FROM users WHERE company_id = ANY(:ids)",
    "DELETE FROM roles WHERE company_id = ANY(:ids)",
    "DELETE FROM companies WHERE id = ANY(:ids)",
]


#: ⚠️ WHY EVERY STATEMENT BELOW RUNS IN A SAVEPOINT (ruling 2026-11-04).
#:
#: This used to be a bare loop over `_PURGE_STATEMENTS` followed by one
#: `session.commit()`. One FK violation anywhere in the 93 statements aborted the
#: WHOLE transaction, so:
#:
#:   * every delete that had already succeeded was rolled back — the purge
#:     removed NOTHING, not "most of it";
#:   * the session was left `idle in transaction (aborted)`, where every
#:     subsequent statement fails with "current transaction is aborted". Four of
#:     those were observed simultaneously on the dev database;
#:   * the teardown's caller usually swallowed the error, so a test suite
#:     reported green while leaving its whole company tree behind. That is how
#:     4,549 companies accumulated.
#:
#: A savepoint per statement makes a blocker local: the one delete rolls back,
#: the other 92 stand, and the transaction stays usable. Blocked statements are
#: then RETRIED to a fixed point, because the usual reason one blocks is that a
#: later statement clears its blocker — order alone cannot fix that, and this
#: list's order is hand-maintained.
_MAX_PASSES = 12


def _fk_target(session, constraint: str):
    """(child_table, child_col, parent_table, parent_col) for a constraint name."""
    return session.execute(
        text(
            """
            SELECT c.conrelid::regclass::text, ca.attname,
                   c.confrelid::regclass::text, pa.attname
            FROM pg_constraint c
            JOIN pg_attribute ca ON ca.attrelid = c.conrelid  AND ca.attnum = c.conkey[1]
            JOIN pg_attribute pa ON pa.attrelid = c.confrelid AND pa.attnum = c.confkey[1]
            WHERE c.contype = 'f' AND c.conname = :n
            """
        ),
        {"n": constraint},
    ).first()


#: PostgreSQL SQLSTATE for foreign_key_violation — the ONLY failure this module
#: is entitled to treat as "expected, retry later".
_FK_VIOLATION = "23503"


def _try(session, stmt: str, params: dict) -> str | None:
    """Run one statement in its OWN transaction. Returns None, or the blocker.

    ⚠️ ONE TRANSACTION PER STATEMENT, NOT ONE SAVEPOINT PER STATEMENT, AND THE
    DIFFERENCE IS LOCKS. The first version wrapped each delete in a SAVEPOINT
    inside one long transaction. That fixed the abort-cascade but kept every
    lock: `DELETE FROM companies` alone takes a FOR KEY SHARE lock on each of
    the 327 tables referencing it, locks are held until the TRANSACTION ends
    (releasing a savepoint does not release them), and the run died with
    `out of shared memory / max_locks_per_transaction` seventeen statements in.
    Committing each statement releases its locks immediately and allocates no
    subtransactions.

    A teardown does not need atomicity — it needs to make progress and to leave
    the session usable. Per-statement commits give both, and go further than the
    savepoint version did: a later failure cannot discard earlier progress,
    because earlier progress is already committed.

    ⚠️ CATCH BY SQLSTATE, NOT BY EXCEPTION CLASS. This caught `IntegrityError`
    only, which looked right and was not: the lock exhaustion above arrives as
    `OperationalError`, sailed past the handler, aborted the transaction, and
    made every later statement fail with "current transaction is aborted" —
    reproducing the exact bug this function exists to remove, by another route.
    Anything that is not an FK violation is re-raised with the statement
    attached, because swallowing the error class we did not anticipate is
    precisely how the silent version behaved.
    """
    from sqlalchemy.exc import DBAPIError

    try:
        session.execute(text(stmt), params)
        session.commit()
        return None
    except DBAPIError as exc:
        session.rollback()
        orig = getattr(exc, "orig", None)
        if getattr(orig, "pgcode", None) != _FK_VIOLATION:
            raise RuntimeError(
                f"purge_test_companies: {type(exc).__name__} "
                f"(pgcode {getattr(orig, 'pgcode', None)}) on: {stmt[:160]}"
            ) from exc
        diag = getattr(orig, "diag", None)
        return getattr(diag, "constraint_name", None) or "unknown"


def purge_test_companies(session, company_ids) -> None:
    """Delete the given companies and everything that references them.

    Raises RuntimeError if the companies cannot be removed, naming what blocked
    it. ⚠️ It must RAISE rather than return quietly: the silent version is what
    let suites leave their trees behind while reporting green.
    """
    ids = list(company_ids)
    if not ids:
        return

    # Each statement commits on its own (see _try). A blocked statement is
    # retried on the next pass, because the usual reason one blocks is that a
    # LATER statement clears its blocker — order alone cannot fix that, and this
    # list's order is hand-maintained.
    pending = list(_PURGE_STATEMENTS)
    blocked: dict[str, str] = {}
    for _ in range(_MAX_PASSES):
        still, blocked = [], {}
        for stmt in pending:
            c = _try(session, stmt, {"ids": ids})
            if c is not None:
                still.append(stmt)
                blocked[stmt] = c
        if not still:
            pending = []
            break
        if len(still) == len(pending):
            pending = still
            break  # a full pass with no progress — the curated list is exhausted
        pending = still

    # ⚠️ THE CURATED LIST IS KNOWN INCOMPLETE — 72 tables listed, 327 referencing
    # without ON DELETE CASCADE. Rather than hand-add a 94th line per discovery,
    # ask the database what is actually blocking and clear exactly that. The FK
    # error names its constraint; pg_constraint turns that into a table and
    # column; the blocking rows are the ones reachable from the doomed parents.
    # This is error-driven, so it costs nothing when the curated list suffices.
    # ⚠️ THE TERMINATION GUARD COUNTS PROGRESS, NOT STATES VISITED.
    # The first version capped `len(seen)`. That never fired, because the loop
    # that actually occurs does not grow `seen`: delete a child, the child
    # delete SUCCEEDS, the parent still fails on the SAME constraint (the scoped
    # predicate did not reach the rows that block it — a multi-column FK, or a
    # second path to companies), the already-seen child is pushed, popped, and
    # the parent retried, forever. A set-size cap cannot see a cycle whose set
    # is constant. So count repeat attempts per (table, constraint) instead, and
    # fail with the chain when one stops making progress.
    attempts: dict[tuple[str, str], int] = {}
    stack: list[tuple[str, str]] = [("companies", "id = ANY(:ids)")]
    trace: list[str] = []
    steps = 0
    while stack:
        steps += 1
        if steps > 2000:
            raise RuntimeError(
                "purge_test_companies: FK discovery ran 2000 steps without "
                f"finishing. Trace: {trace[-12:]}"
            )
        table, where = stack[-1]
        c = _try(session, f'DELETE FROM "{table}" WHERE {where}', {"ids": ids})
        if c is None:
            stack.pop()
            continue
        key = (table, c)
        attempts[key] = attempts.get(key, 0) + 1
        if attempts[key] > 3:
            raise RuntimeError(
                f"purge_test_companies: DELETE FROM {table} is still blocked by "
                f"{c!r} after clearing it {attempts[key] - 1} times — the scoped "
                "delete is not reaching the rows that block it (multi-column FK, "
                f"or a second path to companies). Trace: {trace[-12:]}"
            )
        fk = _fk_target(session, c)
        if fk is None:
            raise RuntimeError(
                f"purge_test_companies: DELETE FROM {table} blocked by constraint "
                f"{c!r}, which is not a foreign key in pg_constraint. Trace: {trace[-12:]}"
            )
        child, child_col, parent, parent_col = fk
        if child == table:
            # ⚠️ A SELF-REFERENCE CANNOT BE ORDERED AWAY — `customers.
            # billing_group_customer_id -> customers.id` is one, so no
            # table-level topological sort exists here at all. Break the
            # reference instead of recursing, which would loop forever.
            if _try(session, f'UPDATE "{table}" SET "{child_col}" = NULL WHERE {where}',
                    {"ids": ids}) is not None:
                raise RuntimeError(
                    f"purge_test_companies: {table}.{child_col} is a self-reference that "
                    f"could not be nulled (constraint {c!r}). Trace: {trace[-12:]}"
                )
            trace.append(f"null {table}.{child_col}")
            continue
        scoped = f'"{child_col}" IN (SELECT "{parent_col}" FROM "{parent}" WHERE {where})'
        trace.append(f"{table} blocked by {child}.{child_col} ({c})")
        stack.append((child, scoped))

    left = session.execute(
        text("SELECT count(*) FROM companies WHERE id = ANY(:ids)"), {"ids": ids}
    ).scalar()
    if left:
        raise RuntimeError(
            f"purge_test_companies: {left} of {len(ids)} companies survived the purge. "
            f"Last blocked statements: {list(blocked.values())[:6]}"
        )


def purge_companies_by_slug(session, slug_prefix: str) -> None:
    """Purge every company whose slug LIKE the given prefix (+ children)."""
    ids = [
        r[0]
        for r in session.execute(
            text("SELECT id FROM companies WHERE slug LIKE :p"),
            {"p": slug_prefix},
        ).all()
    ]
    purge_test_companies(session, ids)


# ── The mechanism, not the convention ───────────────────────────────────────


def _all_company_ids(session) -> set[str]:
    return {r[0] for r in session.execute(text("SELECT id FROM companies")).all()}


@pytest.fixture(autouse=True)
def purge_new_companies():
    """Autouse fixture: purge exactly the companies this module created.

    THE RATCHET WAS HELD BY CONVENTION AND SO IT WAS NOT HELD. CLAUDE.md says
    the company-litter count can only shrink, but nothing enforced it outside
    the files that opted in — and 16 of the MoC test files create `Company` rows
    while NONE called `purge_companies_by_slug`. Dev's 775 companies were the
    receipt (~20 leaked per full run). `test_responders`' litter guard is the
    DETECTOR, not the leaker: it passes in isolation and errors on a full run
    because it happens to run last and counts what everything before it left.

    ID-BASED, DELIBERATELY, RATHER THAN SLUG-BASED. `purge_companies_by_slug`
    needs a prefix, and the leaking files' prefixes are not all safe to purge on:
    `test_moc_ponder` uses `p-`, which as `p-%` would match any company slug
    beginning "p-", and `test_moc_task_offers_p3` builds its slug from a
    per-case name so the prefix is not knowable at import time. A wrong LIKE
    pattern in a teardown deletes data that was not the test's. Snapshotting ids
    before and purging the difference cannot over-reach: it removes exactly what
    appeared while the test ran, and nothing else.

    Import it into a test module to enable it — one line, and the fixture is
    autouse from there:

        from tests._cleanup import purge_new_companies  # noqa: F401

    Explicit per-module import rather than a blanket `conftest.py` autouse: the
    latter would silently change teardown for every backend test at once, and a
    teardown that deletes rows is not something to switch on globally in the same
    pass that fixes sixteen files.

    Function-scoped so a leak is attributed to the test that caused it rather
    than swept at module end.
    """
    from app.database import SessionLocal

    session = SessionLocal()
    try:
        before = _all_company_ids(session)
    finally:
        session.close()

    yield

    session = SessionLocal()
    try:
        purge_test_companies(session, _all_company_ids(session) - before)
    finally:
        session.close()
