/**
 * The note surface — session 1 shell.
 *
 * ⚠️ THIS IS NOT /home. Pulse still serves /home until session 5 retires it.
 * The note lives at its own route so the two coexist without either pretending
 * to be the other, and so the supersession markers on CLAUDE.md §1a and
 * PLATFORM_ARCHITECTURE §3 stay honest: they say Pulse is what ships, and it is.
 *
 * What this renders: the standing set, and an empty prose region.
 *
 * What it deliberately does NOT do:
 *  • Standing lines do not open yet. The ruling is that a standing line opens
 *    its Focus on click, read-only without edit permission; the flag flips when
 *    the Focus targets exist (see backend/app/api/routes/note.py).
 *
 *    ⚠️ This read "Opening is peek behaviour and peek is session 3" until
 *    2026-09-22. The conclusion was right and the reason was the superseded
 *    rule — reversed 2026-09-09 in 4cbfbd00 — sitting in the first thing a
 *    developer reads before touching this file.
 *  • No badges. Counts render as plain text — no colour escalation, no growth
 *    to catch the eye, no red. Per DECISIONS 2026-09-04: a count is a fact the
 *    user reads; a badge is a demand.
 *  • No reordering, ever. Entries render in declared order. Positional
 *    stability is the register's entire value — a user who has stopped reading
 *    the labels and hits the third line is relying on it.
 */

import { useEffect, useState } from "react";

import apiClient from "@/lib/api-client";
import { getFocusConfig } from "@/contexts/focus-registry";

interface StandingEntry {
  entry_id: string;
  label: string;
  target_surface: string;
  target_key: string;
  /** null means NO count — never rendered as zero, because zero is a claim. */
  count: number | null;
  /** "absent" = no count declared · "ok" = resolved · "unavailable" = it broke.
   *  Both non-ok states render without a number; they are distinguished so a
   *  reviewer can tell a deliberate blank from a silent failure. */
  count_state: "absent" | "ok" | "unavailable";
  tier: string;
  openable: boolean;
}

interface TodayNote {
  note_id: string;
  note_date: string;
  subject_id: string;
  settled_at: string | null;
  standing_set: StandingEntry[];
  prose: ProseFragment[];
  /** Past-tense records of what actually happened. Frozen at settling. */
  settled?: {
    fragment_id: string;
    instance_key: string;
    outcome_key: string;
    count: number;
    text: string;
    spans: ProseSpan[];
    occurred_through: string;
  }[];
  withheld?: {
    fragment_id: string;
    instance_key: string;
    gate: string;
    /** The deferred fragment's own sentence — the record carries its subject. */
    title: string;
    text: string;
    spans: ProseSpan[];
    deferred_until: string | null;
    /** How a person says that date TODAY ("tomorrow", "in 4 days", ISO). */
    deferred_until_label: string | null;
    deferred_count: number;
  }[];
}

/**
 * One run of prose in exactly one of the three text states.
 *
 * ⚠️ THE SERVER SENDS SPANS, NOT A STRING PLUS SUBSTRINGS TO MARK. Marking by
 * substring puts the mark in the wrong place whenever a label occurs twice, and
 * the output looks correct. Nothing here searches for anything.
 */
interface ProseSpan {
  text: string;
  state: "measured" | "inferred" | "plain";
  href: string | null;
  entity_id: string | null;
}

interface ProseFragment {
  fragment_id: string;
  instance_key: string;
  kind: "prompt" | "non_prompt";
  title: string;
  text: string;
  spans: ProseSpan[];
  target_surface: string;
  target_key: string;
  /** ⚠️ WHAT THE LINE IS ABOUT, so the target opens SCOPED. Payroll 5a:
   *  "week 44 dues come to $193.93" must open week 44's Focus, not the Focus
   *  in general. Read from these fields rather than parsed out of
   *  `instance_key`, whose format is the server's business. */
  subject_kind: string;
  subject_id: string;
  /** ⚠️ The SERVER never says a target can be opened — it cannot see the
   *  frontend's Focus registry. Openability is decided below by looking
   *  `target_key` up in that registry, which is the only place that knows
   *  which Focus ids exist. */
  openable: boolean;
  gate: string;
  /** Prompts defer; non-prompts dismiss. Sent explicitly rather than inferred
   *  from `kind`, so a third kind does not silently get the wrong affordance. */
  deferrable: boolean;
  /** Every deferral of this prompt by this reader, ever — including ones that
   *  lapsed or were woken. Stated plainly, never escalated. */
  deferred_count: number;
  /** ⚠️ WHAT THE LINK SHOULD SAY, when "Open <Focus name>" names the surface
   *  instead of the request. `null` keeps that fallback. */
  action_label: string | null;
  /** ⚠️ THE LAST DAY A DEFERRAL IS HONEST, ISO, or `null` for no deadline.
   *  Used only to cap the date picker — which PRESETS are still honest is
   *  `defer_presets`, resolved by the server so the month arithmetic has one
   *  implementation. */
  defer_not_after: string | null;
  /** ⚠️ THE AFFORDANCES STILL HONEST FOR THIS PROMPT, server-resolved against
   *  `defer_not_after`. `date` present means the picker is offered. EMPTY means
   *  no deferral is honest — past a deadline — and no "See again" row is
   *  drawn. */
  defer_presets: string[];
}

/** The affordances the server accepts. `date` opens the picker. */
const DEFER_PRESETS: { preset: string; label: string }[] = [
  { preset: "tomorrow", label: "Tomorrow" },
  { preset: "next_week", label: "Next week" },
  { preset: "next_month", label: "Next month" },
];

/**
 * ⚠️ ONE SPAN RENDERER, USED BY PROSE AND BY THE DEFERRAL RECORD.
 *
 * The record of a deferral carries the SAME sentence the prompt carried, in the
 * same three text states. A second copy of this would drift, and the drift
 * would show up as a deferred record whose measured spans stopped being links —
 * provenance quietly lost on exactly the copy someone reads a week later.
 */
/** The URL that opens this line's target Focus, scoped to its subject — or
 *  `null` when the frontend has no Focus registered under `target_key`.
 *
 *  ⚠️ The subject is passed as the SCOPE PARAMETER the payroll Focus reads
 *  (`week_id`). Keyed on `subject_kind` so a fragment about something else
 *  cannot silently arrive as a week id. */
/** Exported for test. A pure function, and the thing that decides whether a
 *  note line opens the right surface with the right scope — which is worth
 *  asserting on behaviour rather than on the shape of this file's text. */
export function focusTarget(f: ProseFragment): string | null {
  if (!getFocusConfig(f.target_key)) return null;
  if (!f.subject_id) return null;
  // ⚠️ **`payroll_week_end` CARRIES A DATE, NOT A ROW ID.** Added 2026-11-17
  // with the note's open-week prompt: that week has no row — the row is
  // created by the upload the line is asking for — so its subject id is the
  // week end date. Sending it as `week_id` would open the Focus on a week
  // that cannot be fetched, which is "could not be loaded" from the one line
  // whose job is to offer the upload.
  // ⚠️ **`payroll_form_period` CARRIES A MONTH.** Added 2026-11-20 with the
  // union form. Same shape as `payroll_week_end` and the same reason: the
  // form's row may not exist — it is created when somebody starts the month —
  // and a correction supersedes the row while the month's obligation is
  // unchanged. `${subject_kind}_id` would send `payroll_form_period_id`,
  // which no Focus reads.
  // ⚠️ **`payroll_vacation` CARRIES A ROW ID AND STILL NEEDS A MAPPING.**
  // Added 2026-11-23 with vacation pay. Unlike the two above, this subject IS
  // a row — but the fallback builds `${subject_kind}_id`, which would send
  // `payroll_vacation_id` where the Focus reads `vacation_id`, and
  // `focusTarget` fails CLOSED: the link silently would not render. That is
  // the exact failure the `weekly_payroll`/`weekly-payroll` hyphen bug
  // produced, found by walking the page rather than by any test.
  const param =
    f.subject_kind === "payroll_week"
      ? "week_id"
      : f.subject_kind === "payroll_week_end"
        ? "week_end"
        : f.subject_kind === "payroll_form_period"
          ? "period"
          : f.subject_kind === "payroll_vacation"
            ? "vacation_id"
            : `${f.subject_kind}_id`;
  // ⚠️ `/home`, NOT `/`. The root route is a role-based redirect, and
  // redirecting DROPS THE QUERY STRING — the Focus opened with no scope and
  // showed "No week chosen". Linking straight at the landing route keeps the
  // params, which is what carries the week.
  return `/home?focus=${encodeURIComponent(f.target_key)}&${param}=${encodeURIComponent(
    f.subject_id,
  )}`;
}


function Spans({ spans }: { spans: ProseSpan[] }) {
  return (
    <>
      {spans.map((sp, i) => {
            
              /*
               * ⚠️ THREE STATES, DISTINGUISHED WITHOUT COLOUR. Functional colour
               * is reserved for meaning per DESIGN_LANGUAGE, so a reader who
               * cannot separate red from green must still tell a measurement
               * from an inference.
               *
               * MEASURED — a link. THE LINK IS THE PROVENANCE MARK; there is no
               * separate badge saying "this is real".
               */
              if (sp.state === "measured") {
                /*
                 * ⚠️ MEASURED-AND-UNLINKED IS A REAL STATE, not a missing href.
                 * A measured span always carries its provenance in the payload;
                 * whether that provenance is REACHABLE is a separate fact. The
                 * collections amount is measured and deliberately unlinked
                 * (operator review, 2026-09-09) because linked it pulled the eye
                 * harder than the customer name -- the badge question arriving
                 * in prose. Rendering an <a> with no href would keep the link
                 * styling and defeat the experiment.
                 */
                if (!sp.href) {
                  return (
                    <span key={i} data-state="measured" data-linked="false">
                      {sp.text}
                    </span>
                  );
                }
                return (
                  <a
                    key={i}
                    href={sp.href}
                    data-state="measured"
                    data-linked="true"
                    className="underline underline-offset-2 decoration-border-strong hover:decoration-content-base"
                  >
                    {sp.text}
                  </a>
                );
              }
              /*
               * INFERRED — unlinked, marked. Dotted underline is the DOCUMENTED
               * PLACEHOLDER: the exact treatment belongs to the aesthetics arc
               * and must survive the chrome/steel language. It is recorded as a
               * placeholder so it gets revisited rather than inherited.
               */
              if (sp.state === "inferred") {
                return (
                  <span
                    key={i}
                    data-state="inferred"
                    className="underline decoration-dotted underline-offset-2 decoration-content-subtle"
                  >
                    {sp.text}
                  </span>
                );
              }
              /* CONNECTIVE TISSUE — plain. The words making the other two a sentence. */
              return (
                <span key={i} data-state="plain">
                  {sp.text}
                </span>
              );
                  })}
    </>
  );
}


export default function NotePage() {
  const [note, setNote] = useState<TodayNote | null>(null);
  const [failed, setFailed] = useState(false);
  /** instance_key of the prompt currently being deferred, so its controls
   *  disable rather than accepting a second click into an in-flight request. */
  const [deferring, setDeferring] = useState<string | null>(null);
  /** instance_key whose date picker is open, so the row shows three presets and
   *  one labelled control rather than four things that look alike. */
  const [picking, setPicking] = useState<string | null>(null);

  /**
   * ⚠️ REFETCH RATHER THAN PATCH LOCAL STATE. Deferring changes what the GATE
   * says, and the gate is the server's. Removing the fragment client-side would
   * be the client deciding what the note contains — and would be WRONG the
   * moment a deferral wakes on divergence instead of suppressing.
   */
  async function onDefer(
    f: ProseFragment,
    preset: string,
    deferredUntil?: string,
  ) {
    setDeferring(f.instance_key);
    try {
      await apiClient.post("/note/defer", {
        fragment_id: f.fragment_id,
        instance_key: f.instance_key,
        preset,
        deferred_until: deferredUntil ?? null,
      });
      const r = await apiClient.get<TodayNote>("/note/today");
      setNote(r.data);
    } catch {
      // Unknown is not empty, here too: a failed deferral leaves the prompt
      // exactly where it was rather than hiding it optimistically.
      setFailed(true);
    } finally {
      setDeferring(null);
      setPicking(null);
    }
  }

  useEffect(() => {
    let alive = true;
    apiClient
      .get<TodayNote>("/note/today")
      .then((r) => {
        if (alive) setNote(r.data);
      })
      .catch(() => {
        // Unknown is not empty. An error must not render as a quiet day.
        if (alive) setFailed(true);
      });
    return () => {
      alive = false;
    };
  }, []);

  if (failed) {
    return (
      <div className="p-6">
        <p className="text-status-error">
          The note could not be loaded. This is an error, not an empty day.
        </p>
      </div>
    );
  }

  if (!note) {
    return <div className="p-6 text-content-muted">Loading…</div>;
  }

  return (
    <div className="mx-auto max-w-reading space-y-8 p-6">
      <header className="space-y-1">
        <h1 className="text-h2 text-content-strong">Today</h1>
        <p className="text-body-sm text-content-muted">{note.note_date}</p>
      </header>

      {/* The standing set — configured, never composed. */}
      <section aria-label="Standing set" className="space-y-1">
        {note.standing_set.map((e) => (
          <div
            key={e.entry_id}
            data-testid={`standing-${e.entry_id}`}
            data-tier={e.tier}
            className="flex items-baseline justify-between border-b border-border-subtle py-2"
          >
            <span className="text-body text-content-base">{e.label}</span>
            {/* Plain text. No badge, no colour, no shape. `data-count-state`
                carries the distinction to the DOM so a reviewer (and a test)
                can tell "no count" from "count broke" without either becoming
                a number. Never renders zero on failure — zero is a claim. */}
            <span
              data-testid={`count-${e.entry_id}`}
              data-count-state={e.count_state}
              className="text-body-sm tabular-nums text-content-muted"
            >
              {e.count_state === "ok" ? e.count : ""}
            </span>
          </div>
        ))}
      </section>

      {/* ⚠️ THE SETTLED REGION. What the day turned out to be.

          Rendered ABOVE the live prose when present, because on a settled note
          the past tense is the subject and anything still live is the
          remainder. Muted: this is a record, not a prompt.

          The spans are rendered exactly as stored — the same serialiser, but
          the values were frozen at settling. A settled sentence whose links
          re-resolved would show today's data under yesterday's words. */}
      {(note.settled ?? []).length > 0 && (
        <section
          aria-label="Settled"
          data-testid="settled-region"
          className="space-y-1 border-b border-border-subtle pb-4"
        >
          {(note.settled ?? []).map((r) => (
            <p
              key={`${r.instance_key}:${r.outcome_key}`}
              data-testid={`settled-${r.fragment_id}-${r.outcome_key}`}
              data-outcome={r.outcome_key}
              className="text-body text-content-base"
            >
              <Spans spans={r.spans} />
            </p>
          ))}
        </section>
      )}

      {/* Prose region — session 2. Empty is a real state, not a gap. */}
      <section aria-label="Prose" data-testid="prose-region" className="space-y-4">
        {note.prose.length === 0 && (
          <p className="text-body text-content-muted">
            Nothing needs saying today.
          </p>
        )}

        {note.prose.map((f) => (
          <div key={f.instance_key} className="space-y-1">
          <p
            data-testid={`prose-${f.fragment_id}`}
            data-kind={f.kind}
            className="text-body text-content-base"
          >
            <Spans spans={f.spans} />
          </p>

          {/* ⚠️ PAYROLL 5a — THE LINE OPENS ITS TARGET, SCOPED, AND NO
              DECISION IS OFFERED HERE. The note says what changed; deciding
              anything about the week happens in the Focus, where the working
              is visible. A decision on the note would be a judgement made
              without the figures behind it.

              Openability is decided HERE, not by the server: `openable` is
              always false from the API because that process cannot see this
              registry. A line whose `target_key` names no registered Focus
              renders as prose with no link, rather than as a link that does
              nothing. */}
          {f.target_surface === "focus" && focusTarget(f) ? (
            <a
              data-testid={`prose-open-${f.fragment_id}`}
              href={focusTarget(f) as string}
              className="text-caption text-steel underline-offset-2 hover:underline"
            >
              {/* ⚠️ THE FRAGMENT NAMES THE ACT; THE REGISTRY NAMES THE
                  SURFACE. "Open Weekly payroll" told the reader where the
                  link goes, which they could already see from the sentence —
                  "Upload hours" tells them what it is for. The old wording
                  stays as the fallback for every fragment that has not said,
                  so this is additive rather than a reshape. */}
              {f.action_label ??
                `Open ${getFocusConfig(f.target_key)?.displayName ?? "the Focus"}`}
            </a>
          ) : f.target_surface === "window" && f.target_key.startsWith("/") ? (
            /* ⚠️ **A `window` TARGET WHOSE KEY IS A PATH, ADDED 2026-12-09 FOR
                THE ANSWERER'S REMINDER.** Strictly additive: no fragment used
                `window` before this one, so nothing that renders today
                changes. The two `peek` fragments stay linkless, which is the
                established behaviour for a target this surface cannot open.

                The guard is `startsWith("/")`, not a registry lookup, because
                a window target IS a path — there is no second table to
                disagree with. A key that is not a path renders as prose with
                no link, the same way an unregistered Focus key does, rather
                than as a link that goes nowhere. */
            <a
              data-testid={`prose-open-${f.fragment_id}`}
              href={f.target_key}
              className="text-caption text-steel underline-offset-2 hover:underline"
            >
              {f.action_label ?? "Open it"}
            </a>
          ) : null}

          {/* ⚠️ PROMPTS DEFER. NON-PROMPTS DISMISS, and that path is not here.
              A prompt has no "make this go away" — it leaves by its end
              transition occurring or by the reader naming a date. */}
          {/* ⚠️ AND A DEADLINE CLOSES THE ROW. `defer_presets` is the server's
              answer to which affordances still land on or before this prompt's
              deadline; empty means none do, and the row is not drawn at all.
              A row of three buttons that push the reader past a cutoff implies
              the choice is free, and the one past the cutoff implies there is
              still a choice. */}
          {f.deferrable && f.defer_presets.length > 0 && (
            <div
              data-testid={`defer-${f.fragment_id}`}
              className="flex flex-wrap items-baseline gap-2 text-body-sm text-content-muted"
            >
              <span>See again</span>
              {DEFER_PRESETS.filter((p) =>
                f.defer_presets.includes(p.preset),
              ).map((p) => (
                <button
                  key={p.preset}
                  type="button"
                  disabled={deferring === f.instance_key}
                  data-testid={`defer-${f.fragment_id}-${p.preset}`}
                  onClick={() => onDefer(f, p.preset)}
                  className="underline underline-offset-2 decoration-border-strong hover:decoration-content-base disabled:opacity-50"
                >
                  {p.label}
                </button>
              ))}
              {/* ⚠️ THE PICKER HAS TO ANNOUNCE ITSELF.
                  Operator review, 2026-09-09: a bare <input type="date"> renders
                  as today's date and read as a FOURTH PRESET — the only control
                  on the surface whose function was not apparent from its
                  appearance. It is revealed by a labelled control instead, so
                  the row is three presets and one obvious "or pick a date". */}
              {!f.defer_presets.includes("date") ? null : picking ===
                f.instance_key ? (
                <input
                  type="date"
                  autoFocus
                  aria-label="Defer to a specific date"
                  data-testid={`defer-${f.fragment_id}-date`}
                  disabled={deferring === f.instance_key}
                  /* ⚠️ THE DEADLINE CAPS THE PICKER. Suppressing the presets
                     that overshoot and leaving the picker free would move the
                     same dishonest choice one control to the right. */
                  max={f.defer_not_after ?? undefined}
                  onBlur={() => setPicking(null)}
                  onChange={(e) =>
                    e.target.value && onDefer(f, "date", e.target.value)
                  }
                  className="bg-transparent text-body-sm text-content-muted underline underline-offset-2 decoration-border-strong disabled:opacity-50"
                />
              ) : (
                <button
                  type="button"
                  disabled={deferring === f.instance_key}
                  data-testid={`defer-${f.fragment_id}-pick`}
                  onClick={() => setPicking(f.instance_key)}
                  className="underline underline-offset-2 decoration-border-strong hover:decoration-content-base disabled:opacity-50"
                >
                  or pick a date…
                </button>
              )}

              {/* ⚠️ STATED, NEVER ESCALATED. No colour, no icon, no urgency.
                  Someone pushing the same thing repeatedly is usually blocked
                  on something else — that is worth seeing, and colouring it
                  would state a judgement the surface has not earned. */}
              {f.deferred_count > 0 && (
                <span data-testid={`defer-count-${f.fragment_id}`}>
                  · deferred {f.deferred_count}{" "}
                  {f.deferred_count === 1 ? "time" : "times"}
                </span>
              )}
            </div>
          )}
          </div>
        ))}

        {/* A deferred prompt says WHEN it comes back. Without this line,
            "withheld" and "gone" look identical to the reader who deferred it. */}
        {/* ⚠️ A DEFERRED PROMPT KEEPS ITS SENTENCE.
            Operator review, 2026-09-09: "Deferred until 2026-09-10" rendered
            alone, naming nothing. A record of an act with no object is
            unreadable the next day — and with fragments rendering as adjacent
            lines, a floating record reads as belonging to whichever prompt sits
            above it. The sentence stays; the record appends to it, so the
            deferral belongs to Lakeside rather than floating free.

            Muted, because this is a record of something set aside, not a
            prompt. The prompt is still WITHHELD — this is not a re-render. */}
        {(note.withheld ?? [])
          .filter((w) => w.gate === "withheld:deferred")
          .map((w) => (
            <div
              key={w.instance_key}
              data-testid={`deferred-${w.fragment_id}`}
              className="space-y-0.5 text-content-muted"
            >
              <p className="text-body">
                <Spans spans={w.spans} />
              </p>
              <p className="text-body-sm" data-testid={`deferred-record-${w.fragment_id}`}>
                Set aside until {w.deferred_until_label ?? w.deferred_until}
                {w.deferred_count > 1
                  ? ` · deferred ${w.deferred_count} times`
                  : ""}
              </p>
            </div>
          ))}
      </section>
    </div>
  );
}
