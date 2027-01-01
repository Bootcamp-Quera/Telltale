import { useEffect, useMemo, useRef, useState } from 'react'
import { api, draftKey, errorText } from '../../lib/api'
import { useLiveUpdates } from '../../lib/liveUpdates'
import type { Agent, Case, Message, Note, User } from '../../lib/types'
import SummaryBox from './SummaryBox'
const itemLabels: Record<string, string> = {
  headphones: 'هدفون',
  phone: 'موبایل',
  bag: 'کیف',
  wallet: 'کیف پول',
  keys: 'کلید',
  clothing: 'لباس',
  other: 'سایر',
}
const eventLabels: Record<string, string> = {
  case_created: 'پرونده ثبت شد',
  agent_requested: 'کارشناس درخواست شد',
  case_accepted: 'پرونده قبول شد',
  case_transferred: 'پرونده منتقل شد',
  item_reserved: 'وسیله رزرو شد',
  reservation_cancelled: 'رزرو لغو شد',
  item_delivered: 'وسیله تحویل شد',
  case_closed: 'پرونده بسته شد',
}
type Queue = 'waiting' | 'mine' | 'closed'
type HistoryEntry = {
  id: number
  event_type: string
  actor_id: number
  actor: { id: number; display_name: string }
  target_user_id: number | null
  target_user: { id: number; display_name: string } | null
  reason: string | null
  created_at: string
}
/** Why this agent can't reply now, or null if they can. The backend checks it again. */
function replyBlocked(c: Case, user: User): string | null {
  if (c.status === 'closed') return 'این پرونده بسته شده است.'
  if (c.status === 'assistant')
    return 'دستیار در حال پاسخ دادن است. مسافر هنوز کارشناس نخواسته است.'
  if (!c.assignee) return 'برای ارسال پاسخ، اول پرونده را قبول کنید.'
  if (c.assignee.id !== user.id)
    return `مسئول این پرونده ${c.assignee.display_name} است و فقط او می‌تواند پاسخ بدهد.`
  return null
}
export default function Panel({ user }: { user: User }) {
  const activeRef = useRef<Case | null>(null)
  const selectedCaseIdRef = useRef<number | null>(null)
  const loadCount = useRef(0)
  const openCount = useRef(0)
  // The newest answer seen for each case. Answers can arrive in the wrong order.
  const newestCases = useRef(new Map<number, Case>())
  // The unsent reply and note, so a retry reuses the same ID.
  const pendingRef = useRef<
    Partial<
      Record<'reply' | 'note', { caseId: number; text: string; id: string }>
    >
  >({})
  const [queue, setQueue] = useState<Queue>('waiting'),
    [cases, setCases] = useState<Case[]>([]),
    [active, setActive] = useState<Case | null>(null),
    [messages, setMessages] = useState<Message[]>([]),
    [notes, setNotes] = useState<Note[]>([]),
    [agents, setAgents] = useState<Agent[]>([]),
    [history, setHistory] = useState<HistoryEntry[]>([]),
    [reply, setReply] = useState(''),
    [note, setNote] = useState(''),
    [search, setSearch] = useState(''),
    [filter, setFilter] = useState(''),
    [loading, setLoading] = useState(false),
    [error, setError] = useState(''),
    [transfer, setTransfer] = useState(''),
    [summaryRefreshTick, setSummaryRefreshTick] = useState(0)
  const queues = [
    { id: 'waiting' as const, label: 'در انتظار کارشناس' },
    { id: 'mine' as const, label: 'پرونده‌های من' },
    { id: 'closed' as const, label: 'بسته‌شده‌ها' },
  ]
  useEffect(() => {
    activeRef.current = active
  }, [active])
  /** Every case from the server goes through here, so an old answer changes nothing. */
  function newest(c: Case): Case {
    const known = newestCases.current.get(c.id)
    if (known && known.version > c.version) return known
    newestCases.current.set(c.id, c)
    return c
  }
  /** Show the answer to an action in both places at once. */
  function showCase(answer: Case) {
    const c = newest(answer)
    setActive((old) => (old?.id === c.id ? c : old))
    setCases((old) => old.map((row) => (row.id === c.id ? c : row)))
  }
  /** Quiet: keep the list and any error on screen, because the agent didn't ask for this. */
  async function load({ quiet = false } = {}) {
    const current = ++loadCount.current
    if (!quiet) {
      setLoading(true)
      setError('')
    }
    try {
      const params = new URLSearchParams()
      if (search) params.set('tracking_code', search)
      if (filter) params.set('item_type', filter)
      const [rows, ag] = await Promise.all([
        api<Case[]>(`/cases/queues/${queue}?${params}`),
        api<Agent[]>('/auth/agents'),
      ])
      // A newer load has started, maybe for another queue.
      if (current !== loadCount.current) return
      setCases(rows.map(newest))
      setAgents(ag)
      const currentCase = activeRef.current
      if (currentCase && selectedCaseIdRef.current === currentCase.id) {
        const fresh = await api<Case>(`/cases/${currentCase.id}/agent`)
        if (selectedCaseIdRef.current !== currentCase.id) return
        showCase(fresh)
      }
    } catch (e) {
      // A quiet load may have replaced one the agent is waiting for.
      if ((!quiet || loading) && current === loadCount.current)
        setError(e instanceof Error ? e.message : 'خطا در دریافت پرونده‌ها')
    } finally {
      if (current === loadCount.current) setLoading(false)
    }
  }
  useEffect(() => {
    void load()
  }, [queue, search, filter])
  useLiveUpdates(async (change) => {
    // Items have their own page.
    if (!change.connected && change.caseIds.size === 0) return
    const current = activeRef.current
    await Promise.all([load({ quiet: true }), current && open(current)])
  })
  async function open(c: Case) {
    const isSwitchingCase = selectedCaseIdRef.current !== c.id
    const current = ++openCount.current
    selectedCaseIdRef.current = c.id
    setActive(newest(c))
    if (isSwitchingCase) {
      setError('')
      setMessages([])
      setNotes([])
      setHistory([])
      setTransfer('')
      setReply(localStorage.getItem(draftKey(user.id, c.id, 'reply')) ?? '')
      setNote(localStorage.getItem(draftKey(user.id, c.id, 'note')) ?? '')
    } else {
      setSummaryRefreshTick((tick) => tick + 1)
    }
    try {
      const [detail, msg, n, h] = await Promise.all([
        api<Case>(`/cases/${c.id}/agent`),
        api<Message[]>(`/cases/${c.id}/messages`),
        api<Note[]>(`/cases/${c.id}/notes`),
        api<
          Array<{
            id: number
            event_type: string
            actor_id: number
            actor: { id: number; display_name: string }
            target_user_id: number | null
            target_user: { id: number; display_name: string } | null
            reason: string | null
            created_at: string
          }>
        >(`/cases/${c.id}/history`),
      ])
      if (selectedCaseIdRef.current !== c.id) return
      showCase(detail)
      // Messages have no version, so only the latest request may replace them.
      if (current !== openCount.current) return
      setMessages(msg)
      setNotes(n)
      setHistory(h)
    } catch (e) {
      if (selectedCaseIdRef.current !== c.id) return
      setError(errorText(e))
    }
  }
  async function claim() {
    if (!active) return
    try {
      const result = await api<Case>(`/cases/${active.id}/claim`, {
        method: 'POST',
      })
      showCase(result)
      await load()
    } catch (e) {
      setError(errorText(e))
    }
  }
  async function send(kind: 'reply' | 'note') {
    if (!active) return
    const value = kind === 'reply' ? reply : note
    if (!value.trim()) return
    const last = pendingRef.current[kind]
    const pending =
      last?.caseId === active.id && last.text === value
        ? last
        : { caseId: active.id, text: value, id: crypto.randomUUID() }
    pendingRef.current[kind] = pending
    try {
      if (kind === 'reply') {
        const m = await api<Message>(`/cases/${active.id}/agent-replies`, {
          method: 'POST',
          body: JSON.stringify({
            body: value,
            client_message_id: pending.id,
          }),
        })
        if (selectedCaseIdRef.current === active.id) {
          setMessages((old) => [...old.filter((x) => x.id !== m.id), m])
          setReply((current) => (current === value ? '' : current))
        }
      } else {
        const n = await api<Note>(`/cases/${active.id}/notes`, {
          method: 'POST',
          body: JSON.stringify({
            body: value,
            client_note_id: pending.id,
          }),
        })
        if (selectedCaseIdRef.current === active.id) {
          setNotes((old) => [...old.filter((x) => x.id !== n.id), n])
          setNote((current) => (current === value ? '' : current))
        }
      }
      delete pendingRef.current[kind]
      const key = draftKey(user.id, active.id, kind)
      if (localStorage.getItem(key) === value) localStorage.removeItem(key)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'ارسال انجام نشد')
    }
  }
  async function doTransfer() {
    if (!active || !transfer) return
    try {
      const fresh = await api<Case>(`/cases/${active.id}/transfer`, {
        method: 'POST',
        body: JSON.stringify({ to_agent_id: Number(transfer) }),
      })
      showCase(fresh)
      setTransfer('')
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'انتقال انجام نشد')
    }
  }
  const blocked = active && replyBlocked(active, user)
  const statusLabel = useMemo(
    () => ({
      assistant: 'دستیار',
      waiting_agent: 'در انتظار',
      in_progress: 'در حال پیگیری',
      closed: 'بسته‌شده',
    }),
    [],
  )
  return (
    <main className='content'>
      <section className='page-heading'>
        <div>
          <h1>پنل پشتیبانی</h1>
          <p>پرونده‌ها را بررسی کنید و پیگیری هر مورد را ادامه دهید.</p>
        </div>
      </section>
      <div className='panel-layout'>
        <aside className='card queue-card'>
          <div className='tabs'>
            {queues.map((q) => (
              <button
                key={q.id}
                className={queue === q.id ? 'tab active' : 'tab'}
                onClick={() => {
                  selectedCaseIdRef.current = null
                  setQueue(q.id)
                  setActive(null)
                  setMessages([])
                  setNotes([])
                  setHistory([])
                }}
              >
                {q.label}
              </button>
            ))}
          </div>
          <input
            placeholder='جست‌وجو با کد رهگیری'
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value=''>همه انواع وسیله</option>
            {Object.entries(itemLabels).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
          {loading ? (
            <p className='muted'>در حال بارگذاری…</p>
          ) : cases.length === 0 ? (
            <p className='empty small'>پرونده‌ای در این صف نیست.</p>
          ) : (
            cases.map((c) => (
              <button
                key={c.id}
                className={`case-link ${active?.id === c.id ? 'selected' : ''}`}
                onClick={() => void open(c)}
              >
                <strong>{c.tracking_code}</strong>
                <span>
                  {itemLabels[c.item_type] ?? c.item_type} ·{' '}
                  {statusLabel[c.status]}
                  {c.assignee && ` · مسئول: ${c.assignee.display_name}`}
                </span>
                <small>
                  {c.messages?.at(-1)?.body ?? 'هنوز پیامی ثبت نشده'}
                </small>
                <small>{new Date(c.updated_at).toLocaleString('fa-IR')}</small>
              </button>
            ))
          )}
        </aside>
        <section className='card detail-card'>
          {!active ? (
            <div className='empty'>
              برای مشاهده جزئیات، یک پرونده را انتخاب کنید.
            </div>
          ) : (
            <>
              <div className='detail-head'>
                <div>
                  <h2>{active.tracking_code}</h2>
                  <p>
                    {itemLabels[active.item_type] ?? active.item_type} ·{' '}
                    {statusLabel[active.status]}
                  </p>
                  <small>
                    مسافر: {active.passenger?.display_name ?? '—'} · سفر{' '}
                    {active.trip.origin} به {active.trip.destination}
                  </small>
                </div>
                {active.status === 'waiting_agent' && (
                  <button onClick={() => void claim()}>قبول پرونده</button>
                )}
              </div>
              <div className='assignment'>
                <span>
                  مسئول فعلی:{' '}
                  <b>{active.assignee?.display_name ?? 'تخصیص نیافته'}</b>
                </span>
                {active.assignee?.id === user.id && (
                  <div className='inline'>
                    <select
                      value={transfer}
                      onChange={(e) => setTransfer(e.target.value)}
                    >
                      <option value=''>انتقال به کارشناس…</option>
                      {agents
                        .filter((a) => a.id !== user.id)
                        .map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.display_name}
                          </option>
                        ))}
                    </select>
                    <button
                      className='secondary'
                      disabled={!transfer}
                      onClick={() => void doTransfer()}
                    >
                      انتقال
                    </button>
                  </div>
                )}
              </div>
              <SummaryBox
                key={active.id}
                caseId={active.id}
                messages={messages}
                refreshTick={summaryRefreshTick}
              />
              <h3>گفت‌وگو با مسافر</h3>
              <div className='messages agent-messages'>
                {messages.map((m) => (
                  <article key={m.id} className={`bubble ${m.sender_type}`}>
                    <small>
                      {m.sender_type === 'passenger'
                        ? 'مسافر'
                        : m.sender_type === 'assistant'
                          ? 'دستیار'
                          : m.sender_type === 'system'
                            ? 'سیستم'
                            : 'کارشناس'}
                      {m.status === 'interrupted' ? ' · پاسخ ناقص' : ''}
                    </small>
                    <p>{m.body}</p>
                  </article>
                ))}
              </div>
              {/* The box stays when the case moves to someone else, because it holds a draft. */}
              {(active.status !== 'closed' || reply) && (
                <>
                  <label>
                    پاسخ قابل مشاهده برای مسافر
                    <textarea
                      rows={2}
                      value={reply}
                      onChange={(e) => {
                        setReply(e.target.value)
                        localStorage.setItem(
                          draftKey(user.id, active.id, 'reply'),
                          e.target.value,
                        )
                      }}
                      placeholder='پاسخ خود را بنویسید…'
                    />
                  </label>
                  {blocked && (
                    <p className='note' role='status' id='reply-blocked'>
                      {blocked}
                      {reply && ' پیش‌نویس شما نگه داشته شده است.'}
                    </p>
                  )}
                  <button
                    disabled={!reply.trim() || blocked !== null}
                    aria-describedby={blocked ? 'reply-blocked' : undefined}
                    onClick={() => void send('reply')}
                  >
                    ارسال پاسخ
                  </button>
                </>
              )}
              <div className='notes-area'>
                <h3>تاریخچه تخصیص و تغییرات</h3>
                {history.map((h) => (
                  <div className='note' key={h.id}>
                    <small>
                      {eventLabels[h.event_type] ?? h.event_type} ·{' '}
                      {new Date(h.created_at).toLocaleString('fa-IR')}
                    </small>
                    <p>
                      توسط: {h.actor.display_name}
                      {h.target_user &&
                        ` · کارشناس مقصد: ${h.target_user.display_name}`}
                    </p>
                    {h.reason && <p>دلیل: {h.reason}</p>}
                  </div>
                ))}
                <h3>یادداشت داخلی (فقط کارشناسان)</h3>
                {notes.map((n) => (
                  <div className='note' key={n.id}>
                    <small>
                      {n.author.display_name} ·{' '}
                      {new Date(n.created_at).toLocaleString('fa-IR')}
                    </small>
                    <p>{n.body}</p>
                  </div>
                ))}
                <textarea
                  rows={2}
                  value={note}
                  onChange={(e) => {
                    setNote(e.target.value)
                    localStorage.setItem(
                      draftKey(user.id, active.id, 'note'),
                      e.target.value,
                    )
                  }}
                  placeholder='یادداشت داخلی…'
                />
                <button
                  className='secondary'
                  disabled={!note.trim()}
                  onClick={() => void send('note')}
                >
                  ثبت یادداشت داخلی
                </button>
              </div>
            </>
          )}
        </section>
      </div>
      {error && <p className='error toast'>{error}</p>}
    </main>
  )
}
