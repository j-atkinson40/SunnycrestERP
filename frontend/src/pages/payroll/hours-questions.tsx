/**
 * What Susan is waiting on you for. Built for a phone, because Tom is in the yard.
 *
 * James, 2026-12-08: *"Designed phone-first (Tom is in the yard)."*
 *
 * ⚠️ **THIS IS NOT THE PLATFORM TRIAGE WORKSPACE, AND THE REASON IS NOT
 * TASTE.** The triage router carries no `area:` tag, so the area guard refuses
 * it outright to an area-limited user — which contradicts ruling 3, where a
 * future yard lead limited to `production` must be able to answer. The triage
 * surface is also a desktop three-pane decision workspace gated on
 * `get_current_user` alone, so it would put Tom in front of every other queue
 * in the tenant. This page is five exact routes wide and shows him one thing.
 *
 * ⚠️ **ONE COLUMN AT EVERY WIDTH, AND NO HOVER-ONLY AFFORDANCE.** A phone has
 * no hover and a glove has no precision. Every control is a full-width tap
 * target; nothing is revealed by pointing at it.
 */
import { useCallback, useEffect, useState } from "react"

import {
  answerHoursQuestion,
  getAnswererTimecard,
  getMyHoursQuestions,
  getPassTargets,
  passHoursQuestion,
  type AnswererQuestions,
  type HoursQuestion,
  type TimecardPane,
} from "@/lib/payroll/focus-api"
import { failureText } from "@/lib/payroll/failure"

/** `payroll_hours_lines.hours` is NUMERIC(…,4) and the pane serves
 *  `str(Decimal)`, so the server sends "8.0000". Four places is the column's
 *  scale, not a figure anybody needs; on a phone it reads as noise.
 *
 *  ⚠️ Formatted for DISPLAY only and never for comparison — the string the
 *  server sent stays the truth, and nothing here rounds a value that is then
 *  used for anything. */
function hours(raw: string): string {
  const n = Number(raw)
  return Number.isFinite(n) ? n.toFixed(2) : raw
}

/** `null` = loading, `false` = could not load. Three states, never two — the
 *  same rule the setup page states: a failure rendered as "nothing here" reads
 *  as "nothing is waiting on you", which is the one answer this page must not
 *  guess. */
type Loaded<T> = T | null | false

const CARD =
  "rounded-xl border border-border-subtle bg-surface-elevated px-4 py-4"
// ⚠️ `min-h-12` on every tap target — WCAG 2.2 Target Size, and the reason a
// glove works. Full width because a phone has no room for a row of buttons.
const TAP =
  "flex min-h-12 w-full items-center gap-3 rounded-lg border border-border-base " +
  "bg-surface-raised px-3 py-2 text-left text-body text-content-strong " +
  "active:bg-surface-sunken disabled:opacity-50"

export default function HoursQuestionsPage() {
  const [data, setData] = useState<Loaded<AnswererQuestions>>(null)
  const [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null)

  const load = useCallback(async () => {
    try {
      setData(await getMyHoursQuestions())
    } catch {
      setData(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  return (
    <div className="mx-auto max-w-reading space-y-4 p-4" data-testid="hours-questions">
      <header className="space-y-1">
        <h1 className="text-h2 text-content-strong">Hours questions</h1>
        <p className="text-body-sm text-content-muted">
          Susan is asking about somebody&rsquo;s hours. You see their hours and
          punches for that week, and nothing else.
        </p>
      </header>

      {data === null ? (
        <p className="text-body text-content-muted">Loading…</p>
      ) : data === false ? (
        <p className="text-body text-status-error" data-testid="hq-unreadable">
          This could not be loaded, so whether anything is waiting on you is
          unknown. It is not shown as empty, because empty is a real answer here
          and this is not it.
        </p>
      ) : data.questions.length === 0 ? (
        <p className="text-body text-content-muted" data-testid="hq-empty">
          {data.sentence}
        </p>
      ) : (
        <ul className="space-y-4" data-testid="hq-list">
          {data.questions.map((q) => (
            <li key={q.id}>
              <QuestionCard
                question={q}
                onDone={async (msg, ok) => {
                  setSaid({ ok, text: msg })
                  await load()
                }}
              />
            </li>
          ))}
        </ul>
      )}

      {said && (
        <p
          data-testid="hq-outcome"
          className={`text-body-sm ${said.ok ? "text-content-base" : "text-status-error"}`}
        >
          {said.text}
        </p>
      )}
    </div>
  )
}

function QuestionCard({
  question: q,
  onDone,
}: {
  question: HoursQuestion
  onDone: (msg: string, ok: boolean) => Promise<void> | void
}) {
  const [busy, setBusy] = useState(false)
  const [free, setFree] = useState("")
  const [showFree, setShowFree] = useState(false)
  const [showPass, setShowPass] = useState(false)
  const [targets, setTargets] = useState<{ user_id: string; name: string }[]>([])
  const [card, setCard] = useState<Loaded<TimecardPane>>(null)
  const [showCard, setShowCard] = useState(false)

  async function send(optionId: string | null, text: string | null) {
    setBusy(true)
    try {
      await answerHoursQuestion(q.id, { option_id: optionId, text })
      await onDone("Thanks — Susan has your answer.", true)
    } catch (e) {
      await onDone(failureText(e), false)
    } finally {
      setBusy(false)
    }
  }

  async function openPass() {
    setShowPass(true)
    try {
      setTargets((await getPassTargets()).people)
    } catch {
      setTargets([])
    }
  }

  async function openCard() {
    setShowCard(true)
    if (card !== null || !q.emp_id || !q.week_id) return
    try {
      setCard(await getAnswererTimecard(q.week_id, q.emp_id))
    } catch {
      setCard(false)
    }
  }

  return (
    <div className={CARD} data-testid={`hq-card-${q.finding_code}`}>
      {q.person && (
        <p className="text-caption uppercase tracking-wide text-content-subtle">
          {q.person} · week ending {q.week_end_date}
        </p>
      )}
      <p className="mt-1 text-body text-content-strong">{q.question}</p>

      {/* ⚠️ Opas's reasons, shown and not summarised. Tom is being asked to
          contradict a machine; he needs to see what it is going on. */}
      {q.why.length > 0 && (
        <ul className="mt-2 space-y-0.5" data-testid="hq-why">
          {q.why.map((line) => (
            <li key={line} className="text-caption text-content-muted">
              {line}
            </li>
          ))}
        </ul>
      )}
      {q.asked_by && (
        <p className="mt-2 text-caption text-content-subtle">
          Asked by {q.asked_by}
          {q.passed_from ? ` · passed on by ${q.passed_from}` : ""}
        </p>
      )}

      <ol className="mt-3 space-y-2">
        {q.options.map((o, i) => (
          <li key={o.option_id}>
            <button
              type="button"
              disabled={busy}
              data-testid={`hq-option-${i + 1}`}
              className={TAP}
              onClick={() => void send(o.option_id, null)}
            >
              <span className="shrink-0 rounded border border-border-subtle bg-surface-sunken px-2 py-0.5 font-mono text-micro">
                {i + 1}
              </span>
              <span className="min-w-0">
                <span className="block">{o.label}</span>
                <span className="block text-caption text-content-muted">
                  {o.effect}
                </span>
              </span>
            </button>
          </li>
        ))}
      </ol>

      {/* ⚠️ Said out loud. An empty option list because this kind of finding
          has no yard answer, and one because somebody forgot to add them,
          render identically otherwise. */}
      {q.options.length === 0 && q.options_absent_by_design && (
        <p className="mt-3 text-caption text-content-muted" data-testid="hq-no-options">
          There are no set answers for this one — it is a payroll question
          rather than a yard one. Say what you know and Susan takes it from
          there.
        </p>
      )}

      <div className="mt-3 space-y-2">
        {!showFree ? (
          <button
            type="button"
            className={TAP}
            data-testid="hq-something-else"
            disabled={busy}
            onClick={() => setShowFree(true)}
          >
            Something else…
          </button>
        ) : (
          <div className="space-y-2">
            <textarea
              value={free}
              onChange={(e) => setFree(e.target.value)}
              rows={3}
              aria-label="What happened"
              data-testid="hq-free-text"
              placeholder="What happened?"
              className="block w-full rounded-lg border border-border-base bg-surface-raised px-3 py-2 text-body text-content-strong"
            />
            <button
              type="button"
              className={TAP}
              data-testid="hq-send-free"
              disabled={busy || free.trim().length === 0}
              onClick={() => void send(null, free)}
            >
              Send this to Susan
            </button>
          </div>
        )}

        {q.emp_id && q.week_id && (
          <button
            type="button"
            className={TAP}
            data-testid="hq-see-timecard"
            onClick={() => void openCard()}
          >
            See their timecard
            <span className="ml-auto text-caption text-content-muted">
              hours only
            </span>
          </button>
        )}

        {!showPass ? (
          <button
            type="button"
            className={TAP}
            data-testid="hq-pass"
            disabled={busy}
            onClick={() => void openPass()}
          >
            Pass to…
          </button>
        ) : (
          <div className="space-y-2" data-testid="hq-pass-list">
            {targets.length === 0 ? (
              <p className="text-caption text-content-muted">
                Nobody else can answer hours questions yet.
              </p>
            ) : (
              targets.map((t) => (
                <button
                  key={t.user_id}
                  type="button"
                  className={TAP}
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true)
                    try {
                      const r = await passHoursQuestion(q.id, t.user_id)
                      await onDone(`Passed to ${r.to}.`, true)
                    } catch (e) {
                      await onDone(failureText(e), false)
                    } finally {
                      setBusy(false)
                    }
                  }}
                >
                  {t.name}
                </button>
              ))
            )}
          </div>
        )}
      </div>

      {showCard && (
        <div className="mt-3 rounded-lg border border-border-subtle bg-surface-raised p-3" data-testid="hq-timecard">
          {card === null ? (
            <p className="text-caption text-content-muted">Loading the week…</p>
          ) : card === false ? (
            <p className="text-caption text-status-error">
              That week could not be loaded.
            </p>
          ) : (
            <>
              <table className="w-full text-caption">
                <thead>
                  <tr className="text-left text-content-subtle">
                    <th className="font-normal">Day</th>
                    <th className="font-normal">Type</th>
                    <th className="font-normal text-right">Hours</th>
                    <th className="font-normal text-right">Punches</th>
                  </tr>
                </thead>
                <tbody>
                  {card.days.map((d) => (
                    <tr key={`${d.work_date}-${d.pay_type}`} className="text-content-strong">
                      <td>{d.work_date}</td>
                      <td>{d.pay_type}</td>
                      <td className="text-right">{hours(d.total_hours)}</td>
                      <td className="text-right">{d.punch_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {/* ⚠️ Said plainly: no punch file and a man who never punched
                  look identical otherwise, and only one is worth asking about. */}
              {!card.punch_data_present && (
                <p className="mt-2 text-caption text-content-muted">
                  No punch file was loaded for this week, so the punch counts
                  are all zero rather than meaning nobody clocked.
                </p>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}
