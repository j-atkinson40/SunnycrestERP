/**
 * The three admin-only payroll setup endpoints, typed.
 *
 * ⚠️ **ALL THREE ALREADY EXISTED.** Nothing here is a new capability — the
 * switch, the register upload and the roster reconcile shipped with Payroll 3
 * and 4 and have been reachable only by a Terminal snippet carrying an admin
 * bearer token. This module and its page replace that snippet, which is the
 * whole of the change: a credential that has to be pasted into a shell is a
 * credential that transits something, and the browser session already holds
 * one legitimately.
 *
 * ⚠️ **TWO OF THE THREE ARE `require_admin`; THE UPLOAD IS NOT.** The switch
 * (GET + PUT) and the reconcile are admin-only on the server. The register
 * upload is `payroll.upload`, because Susan pulls the Check Register from
 * Payentry today and importing it is the same act. The PAGE is admin-only
 * regardless, so the upload card is reachable here by an admin and also
 * reachable by Susan inside the weekly Focus — that is deliberate, not a gap.
 *
 * ⚠️ **FORM-ENCODED, EXPLICITLY.** Both writes declare `Form(...)` on the
 * server. `api-client.ts` sets a JSON `Content-Type` default that beats axios's
 * own URLSearchParams inference, so a request that plainly contains the fields
 * arrives with every one of them reported missing. Found once by the same
 * request succeeding under curl and failing from the page.
 */

import apiClient from "@/lib/api-client"
import type { RegisterImportResult } from "@/lib/payroll/focus-api"

const BASE = "/payroll-reports"

const FORM_HEADERS = {
  "Content-Type": "application/x-www-form-urlencoded",
} as const

// ── (1) the data switch ──────────────────────────────────────────────────────

export interface DataSwitchState {
  setting: string
  enabled: boolean
}

export interface DataSwitchWriteResult extends DataSwitchState {
  /** False on a no-op write. The server records no audit row for one, and the
   *  page says "it was already on" rather than claiming a change. */
  changed: boolean
}

export async function getDataEnabled() {
  const r = await apiClient.get<DataSwitchState>(`${BASE}/settings/data-enabled`)
  return r.data
}

export async function setDataEnabled(enabled: boolean) {
  const body = new URLSearchParams()
  body.append("enabled", String(enabled))
  const r = await apiClient.put<DataSwitchWriteResult>(
    `${BASE}/settings/data-enabled`,
    body,
    { headers: FORM_HEADERS },
  )
  return r.data
}

// ── (3) the roster reconcile ─────────────────────────────────────────────────

/** The R-115's four tenant settings. `null` means NOT SET, never a default.
 *
 *  ⚠️ A defaulted local number would print one licensee's union on another
 *  licensee's filed form, and a defaulted deadline is a date nobody agreed
 *  to. The screens say "Not set" and that is what gets somebody to set it. */
export interface UnionFormSettings {
  payroll_union_form_due_day: number | null
  payroll_union_local: string | null
  payroll_union_plant: string | null
  payroll_form_completed_by: string | null
}

export async function getUnionFormSettings() {
  const r = await apiClient.get<UnionFormSettings>(`${BASE}/settings/union-form`)
  return r.data
}

/** ⚠️ **OMITTED MEANS UNCHANGED; EMPTY MEANS CLEAR.** A PUT that treated
 *  every absent field as a clear would wipe the union local the moment
 *  somebody saved only the due date. Only the keys present in `changes` are
 *  sent, and an empty string among them clears that one. */
export async function setUnionFormSettings(
  changes: Partial<Record<keyof UnionFormSettings, string>>,
) {
  const body = new FormData()
  const FIELD: Record<keyof UnionFormSettings, string> = {
    payroll_union_form_due_day: "due_day",
    payroll_union_local: "local",
    payroll_union_plant: "plant",
    payroll_form_completed_by: "completed_by",
  }
  for (const [key, value] of Object.entries(changes)) {
    if (value === undefined) continue
    body.append(FIELD[key as keyof UnionFormSettings], value)
  }
  const r = await apiClient.put<UnionFormSettings & { changed: boolean }>(
    `${BASE}/settings/union-form`,
    body,
  )
  return r.data
}

export interface ReconcileProposal {
  emp_id: string
  field: string
  register_says: string
  roster_says: string | null
  /** `fill` (roster had nothing), `agree` (already says this), or `conflict`
   *  (they disagree — returned and never written). */
  verdict: string
  why: string
}

export interface ReconcileResult {
  employees_seen: number
  union_members_proved: number
  applied: ReconcileProposal[]
  proposals: ReconcileProposal[]
  conflicts: ReconcileProposal[]
  ambiguous_names: Record<string, string[]>
  dry_run: boolean
}

/**
 * Dry run unless `apply` is true, and even then the server writes only `fill`
 * proposals — never a value that would overwrite a curated fact.
 *
 * ⚠️ The page ALWAYS runs the dry run first and shows it. "Create employee
 * list from register" with no preview would be a button whose effect is only
 * knowable afterwards.
 */
export async function reconcileRegisterPeople(apply: boolean) {
  const body = new URLSearchParams()
  body.append("apply", String(apply))
  const r = await apiClient.post<ReconcileResult>(
    `${BASE}/register/people/reconcile`,
    body,
    { headers: FORM_HEADERS },
  )
  return r.data
}

// ── the import log — so a page can CHECK rather than guess ───────────────────

export interface RegisterImportRow {
  import_id: string
  filename: string | null
  pages: number | null
  checks_parsed: number | null
  checks_inserted: number | null
  checks_duplicate: number | null
  checks_failed: number | null
  created_at: string | null
  report: RegisterImportResult["report"]
}

/**
 * Recent register imports, newest first.
 *
 * ⚠️ **FOR THE CASE WHERE THE CLIENT'S OWN ACCOUNT IS WORTH LEAST.** A CORS
 * rejection, a timeout or a reset on the RETURN leg gives the browser an error
 * for work the server may already have committed. The server's record is the
 * only trustworthy account of whether a request arrived, so when no response
 * comes back the page asks this instead of asserting that nothing changed.
 */
export async function listRegisterImports(limit = 5) {
  const r = await apiClient.get<{ imports: RegisterImportRow[]; count: number }>(
    `${BASE}/register/imports`,
    { params: { limit } },
  )
  return r.data
}

// ── the roster, cheaply ──────────────────────────────────────────────────────

export interface RosterStatus {
  employees: number
  with_display_name: number
  union_members: number
  /** From the AUDIT LOG, because the audit row is written only on apply. */
  last_reconciled_at: string | null
}

/**
 * Four counts and a timestamp.
 *
 * ⚠️ **THIS IS NOT A DRY RUN, AND THE DIFFERENCE IS THE WHOLE POINT.** The
 * obvious follow-up check after a lost reply was "re-run the reconcile with
 * `apply=false` and see whether any `fill` proposals remain" — which is the
 * same call that timed out: a dry run measured **153 s** against production.
 * A check that costs what the thing it checks cost is not a check.
 */
export async function getRosterStatus() {
  const r = await apiClient.get<RosterStatus>(`${BASE}/register/people/status`)
  return r.data
}

export type { RegisterImportResult }

// ── (5) the inbound email address — Payroll 6 ────────────────────────────────
//
// ⚠️ **ALL THREE ARE `require_admin`, MATCHING THE SWITCH RATHER THAN THE
// UPLOAD.** Deciding which addresses may send a tenant its payroll is the same
// act as turning the switch on, not a job held alongside reviewing a week.
//
// ⚠️ **AND THESE ARE JSON, NOT FORM-ENCODED.** The allow-list write takes a
// body with a list in it, which a form encoding cannot express without
// inventing a separator — so this one endpoint reads a JSON body and the
// `FORM_HEADERS` above must NOT be copied onto it.

export interface InboundMessageRow {
  id: string
  received_at: string | null
  source: "email" | "upload"
  from: string
  subject: string | null
  outcome: string
  reason: string
  verdicts: { spf: string | null; dkim: string | null; dmarc: string | null }
  attachments: {
    name: string
    content_type: string | null
    size: number | null
    sha256: string | null
    recognised_as: string | null
    /** ⚠️ `null` once the file has been read and its bytes released — which
     *  is the retention rule working, not a missing value. */
    storage_key: string | null
    /** Present once Phase 2 has tried to read the file. */
    import?: {
      imported: boolean
      duplicate: boolean
      detail: string
      import_id: string | null
      week_end_date: string | null
    }
  }[]
  findings: { kind: string; detail: string }[]
}

export interface InboundSettings {
  domain: string
  /** `null` until an admin asks for one. ⚠️ An address is created by a
   *  deliberate act — a tenant that never set this up must not acquire a live
   *  inbound door because somebody opened a settings page. */
  address: string | null
  address_created_at: string | null
  allowed_senders: string[]
  max_attachment_bytes: number
  max_attachment_bytes_provenance: { status: string; note: string }
  accepted_extensions: string[]
  messages: InboundMessageRow[]
}

export async function getInboundSettings() {
  const r = await apiClient.get<InboundSettings>(`${BASE}/settings/inbound`)
  return r.data
}

/**
 * Create the address, or replace it.
 *
 * ⚠️ `replace` DEFAULTS TO FALSE AND THE TRUE CASE IS DESTRUCTIVE: it breaks
 * the address Payentry is configured with. Creating is idempotent, which is
 * why both live on one endpoint behind a flag rather than one POST that always
 * rotated — a double-clicked button must not silently stop the Monday email.
 */
export async function issueInboundAddress(replace = false) {
  const r = await apiClient.post<InboundSettings>(
    `${BASE}/settings/inbound/address`,
    null,
    { params: { replace } },
  )
  return r.data
}

export async function setInboundAllowedSenders(senders: string[]) {
  const r = await apiClient.put<InboundSettings>(
    `${BASE}/settings/inbound/allowed-senders`,
    { allowed_senders: senders },
  )
  return r.data
}

// ── (6) where hours questions go ─────────────────────────────────────────────

export interface AnswerableUser {
  user_id: string
  name: string
  email: string
  /** Whether they hold `payroll.hours_answer`. ⚠️ ANY ACTIVE USER MAY BE
   *  PICKED — James, 2026-12-08 — so this is reported rather than used to
   *  filter the list. The card turns `false` into "they cannot answer yet". */
  can_answer: boolean
}

export interface HoursQuestionsSettings {
  /** `null` means nobody is set, which is a real configuration: Susan picks
   *  someone each time. */
  default_user_id: string | null
  default_user_name: string | null
  /** False when the stored id is no longer an active user. ⚠️ A SEPARATE FACT
   *  from `can_answer`: "they left" and "they lack the permission" have
   *  different remedies, and a blank name would be the only sign of either. */
  default_user_active: boolean
  default_user_can_answer: boolean
  users: AnswerableUser[]
  permission_key: string
}

export async function getHoursQuestions() {
  const r = await apiClient.get<HoursQuestionsSettings>(
    `${BASE}/settings/hours-questions`,
  )
  return r.data
}

/** Set the default person, or clear it by passing `null`. */
export async function setHoursQuestionsTo(userId: string | null) {
  const body = new URLSearchParams()
  body.append("user_id", userId ?? "")
  const r = await apiClient.put<HoursQuestionsSettings>(
    `${BASE}/settings/hours-questions`,
    body,
    { headers: FORM_HEADERS },
  )
  return r.data
}
