import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import {
  api,
  consumeSSE,
  draftKey,
  errorText,
  readEvents,
  reportDraftKey,
} from '../../lib/api'
import type { Case, Message, Trip, User } from '../../lib/types'
const types = [
  'headphones',
  'phone',
  'bag',
  'wallet',
  'keys',
  'clothing',
  'other',
]
const labels: Record<string, string> = {
  headphones: 'هدفون',
  phone: 'موبایل',
  bag: 'کیف',
  wallet: 'کیف پول',
  keys: 'کلید',
  clothing: 'لباس',
  other: 'سایر',
}
type Props = {
  user: User
  /** The case in the URL, and the trip to preselect for a new report. */
  caseId: number | null
  initialTripId: number | null
  onOpenCase: (caseId: number) => void
}
/** Use the server's messages, but keep a reply still streaming here: the server
 * leaves unfinished replies out. */
function mergeMessages(old: Message[], fresh: Message[]): Message[] {
  const unfinished = old.filter(
    (m) =>
      (m.id < 0 || m.status === 'streaming') &&
      !fresh.some((f) => f.id === m.id || f.reply_to_id === m.reply_to_id),
  )
  return [...fresh, ...unfinished]
}
export default function Passenger({
  user,
  caseId,
  initialTripId,
  onOpenCase,
}: Props) {
  const [trips, setTrips] = useState<Trip[]>([]),
    [cases, setCases] = useState<Case[]>([]),
    [tripId, setTripId] = useState(initialTripId ? String(initialTripId) : ''),
    [itemType, setItemType] = useState('other'),
    [description, setDescription] = useState(
      () => localStorage.getItem(reportDraftKey(user.id)) ?? '',
    )
  const [active, setActive] = useState<Case | null>(null),
    [messages, setMessages] = useState<Message[]>([]),
    [draft, setDraft] = useState(''),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [streaming, setStreaming] = useState(false)
  const abortRef = useRef<AbortController | null>(null)
  const pendingRef = useRef<{ text: string; id: string } | null>(null)
  const caseRequestRef = useRef<{
    tripId: string
    itemType: string
    description: string
    requestId: string
    messageId: string
  } | null>(null)
  async function refresh() {
    const [t, c] = await Promise.all([
      api<Trip[]>('/trips'),
      api<Case[]>('/cases/mine'),
    ])
    setTrips(t)
    setCases(c)
  }
  useEffect(() => {
    void refresh().catch((e) => setError(String(e)))
  }, [])
  async function openCase(c: Case) {
    setActive(c)
    setError('')
    try {
      setMessages(await api<Message[]>(`/cases/${c.id}/messages`))
      setDraft(localStorage.getItem(draftKey(user.id, c.id, 'reply')) ?? '')
    } catch (e) {
      setError(String(e))
    }
  }
  // Open the case in the URL, unless it was just opened here.
  useEffect(() => {
    if (caseId === null || caseId === active?.id) return
    let stale = false
    api<Case>(`/cases/${caseId}`)
      .then((c) => {
        if (!stale) void openCase(c)
      })
      .catch((e) => {
        if (!stale) setError(errorText(e))
      })
    return () => {
      stale = true
    }
  }, [caseId])
  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    const sourceToken = localStorage.getItem('telltale.token')
    let stopped = false
    const sync = async () => {
      const detail = await api<Case>(`/cases/${active.id}`)
      const fresh = await api<Message[]>(`/cases/${active.id}/messages`)
      if (stopped) return
      setActive((old) => (old && detail.version >= old.version ? detail : old))
      setMessages((old) => mergeMessages(old, fresh))
      await refresh()
    }
    const connect = async () => {
      try {
        const base = import.meta.env.VITE_API_BASE_URL ?? ''
        const r = await fetch(`${base}/api/events`, {
          headers: { Authorization: `Bearer ${sourceToken ?? ''}` },
          signal: controller.signal,
        })
        if (!r.body) return
        await readEvents(r.body, (event, data) => {
          const { case_id } = data as { case_id?: number }
          // A failed refresh must not end the live connection.
          if (event === 'case_update' && case_id === active.id)
            void sync().catch(() => {})
        })
      } catch {
        /* reconnect on next render */
      }
    }
    void connect()
    return () => {
      stopped = true
      // Browsers allow about six connections per server, so free this one.
      controller.abort()
    }
  }, [active?.id])
  async function create(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const pending =
        caseRequestRef.current?.tripId === tripId &&
        caseRequestRef.current.itemType === itemType &&
        caseRequestRef.current.description === description
          ? caseRequestRef.current
          : {
              tripId,
              itemType,
              description,
              requestId: crypto.randomUUID(),
              messageId: crypto.randomUUID(),
            }
      caseRequestRef.current = pending
      const c = await api<Case>('/cases', {
        method: 'POST',
        body: JSON.stringify({
          trip_id: Number(tripId),
          item_type: itemType,
          description,
          client_request_id: pending.requestId,
          client_message_id: pending.messageId,
        }),
      })
      caseRequestRef.current = null
      setDescription('')
      localStorage.removeItem(reportDraftKey(user.id))
      await refresh()
      await openCase(c)
      onOpenCase(c.id)
      const first = c.messages?.[0]
      if (first) void runAssistant(c.id, first.id)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'خطا')
    } finally {
      setBusy(false)
    }
  }
  async function runAssistant(
    caseId: number,
    messageId: number,
    retry = false,
  ) {
    setStreaming(true)
    let partial = ''
    const controller = new AbortController()
    abortRef.current = controller
    const showReply = (status: Message['status']) =>
      setMessages((old) => {
        const found = old.find((m) => m.reply_to_id === messageId)
        if (found)
          return old.map((m) =>
            m.id === found.id ? { ...m, body: partial, status } : m,
          )
        return [
          ...old,
          {
            id: -messageId,
            sender_type: 'assistant',
            client_message_id: null,
            reply_to_id: messageId,
            body: partial,
            status,
            created_at: new Date().toISOString(),
          },
        ]
      })
    try {
      await consumeSSE(
        `/cases/${caseId}/assistant/${retry ? 'retry' : 'stream'}`,
        { reply_to_id: messageId },
        (text) => {
          partial += text
          showReply('streaming')
        },
        () => {},
        controller.signal,
      )
      setMessages(await api<Message[]>(`/cases/${caseId}/messages`))
    } catch (e) {
      // Mark the reply incomplete, which also offers a retry.
      showReply('interrupted')
      if (!controller.signal.aborted)
        setError(e instanceof Error ? e.message : 'پاسخ دریافت نشد')
    } finally {
      abortRef.current = null
      setStreaming(false)
    }
  }
  async function send(event?: FormEvent) {
    event?.preventDefault()
    if (!active || !draft.trim() || busy || streaming) return
    const text = draft
    const pending =
      pendingRef.current?.text === text
        ? pendingRef.current
        : { text, id: crypto.randomUUID() }
    pendingRef.current = pending
    setBusy(true)
    setError('')
    try {
      const m = await api<Message>(`/cases/${active.id}/messages`, {
        method: 'POST',
        body: JSON.stringify({
          body: pending.text,
          client_message_id: pending.id,
        }),
      })
      pendingRef.current = null
      setMessages((old) => [...old.filter((x) => x.id !== m.id), m])
      setDraft('')
      localStorage.removeItem(draftKey(user.id, active.id, 'reply'))
      await runAssistant(active.id, m.id)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'پیام ارسال نشد')
    } finally {
      setBusy(false)
    }
  }
  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void send()
    }
  }
  async function requestAgent() {
    if (!active) return
    try {
      const updated = await api<Case>(`/cases/${active.id}/request-agent`, {
        method: 'POST',
      })
      setActive(updated)
      await refresh()
    } catch (e) {
      setError(String(e))
    }
  }
  return (
    <main className='content'>
      <section className='page-heading'>
        <div>
          <h1>گزارش اشیای گمشده</h1>
          <p>گزارش خود را ثبت کنید یا گفت‌وگوی قبلی را ادامه دهید.</p>
        </div>
      </section>
      <div className='passenger-grid'>
        <aside className='card'>
          <h2>گزارش جدید</h2>
          <form onSubmit={create} className='stack'>
            <label>
              سفر
              <select
                value={tripId}
                onChange={(e) => setTripId(e.target.value)}
                required
              >
                <option value=''>انتخاب سفر</option>
                {trips.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.origin} ← {t.destination} ·{' '}
                    {new Date(t.started_at).toLocaleDateString('fa-IR')}
                  </option>
                ))}
              </select>
            </label>
            <label>
              نوع وسیله
              <select
                value={itemType}
                onChange={(e) => setItemType(e.target.value)}
              >
                {types.map((t) => (
                  <option key={t} value={t}>
                    {labels[t]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              توضیحات کوتاه
              <textarea
                value={description}
                onChange={(e) => {
                  setDescription(e.target.value)
                  localStorage.setItem(reportDraftKey(user.id), e.target.value)
                }}
                required
                rows={3}
                placeholder='مثلاً یک کیف مشکی روی صندلی عقب…'
              />
            </label>
            <button disabled={busy || !tripId || !description.trim()}>
              ثبت گزارش
            </button>
          </form>
          <hr />
          <h2>گزارش‌های من</h2>
          {cases.length === 0 ? (
            <p className='muted'>هنوز گزارشی ثبت نکرده‌اید.</p>
          ) : (
            cases.map((c) => (
              <button
                key={c.id}
                className={`case-link ${active?.id === c.id ? 'selected' : ''}`}
                onClick={() => {
                  if (c.id === caseId) void openCase(c)
                  else onOpenCase(c.id)
                }}
              >
                <strong>{c.tracking_code}</strong>
                <span>
                  {labels[c.item_type] ?? c.item_type} ·{' '}
                  {c.status === 'assistant'
                    ? 'دستیار'
                    : c.status === 'waiting_agent'
                      ? 'در انتظار کارشناس'
                      : c.status === 'in_progress'
                        ? 'در حال پیگیری'
                        : 'بسته‌شده'}
                </span>
              </button>
            ))
          )}
        </aside>
        <section className='card chat-card'>
          <div className='chat-head'>
            <div>
              <h2>{active ? `گفت‌وگوی ${active.tracking_code}` : 'گفت‌وگو'}</h2>
              <p>
                {active
                  ? `وضعیت: ${active.status === 'assistant' ? 'دستیار پاسخ می‌دهد' : active.status === 'waiting_agent' ? 'در انتظار کارشناس' : active.status === 'in_progress' ? 'کارشناس در حال پیگیری' : 'بسته‌شده'}`
                  : 'برای شروع، یک گزارش ثبت کنید یا گزارشی را انتخاب کنید.'}
              </p>
            </div>
            {active && active.status !== 'closed' && (
              <div className='inline'>
                {streaming && (
                  <button
                    className='secondary'
                    onClick={() => abortRef.current?.abort()}
                  >
                    توقف پاسخ
                  </button>
                )}
                <button
                  className='secondary'
                  onClick={() => void requestAgent()}
                >
                  درخواست کارشناس
                </button>
              </div>
            )}
          </div>
          {active ? (
            <>
              <div className='messages'>
                {messages.map((m) => (
                  <article key={m.id} className={`bubble ${m.sender_type}`}>
                    <small>
                      {m.sender_type === 'passenger'
                        ? 'شما'
                        : m.sender_type === 'assistant'
                          ? 'دستیار هوشمند'
                          : 'کارشناس'}
                      {m.status === 'interrupted' ? ' · پاسخ ناقص' : ''}
                    </small>
                    <ReactMarkdown>{m.body}</ReactMarkdown>
                    {m.status === 'interrupted' &&
                      m.sender_type === 'assistant' && (
                        <button
                          className='text-button'
                          onClick={() =>
                            void runAssistant(
                              active.id,
                              m.reply_to_id ?? 0,
                              true,
                            )
                          }
                        >
                          تلاش دوباره
                        </button>
                      )}
                  </article>
                ))}
              </div>
              <form className='composer' onSubmit={send}>
                <textarea
                  value={draft}
                  onChange={(e) => {
                    setDraft(e.target.value)
                    localStorage.setItem(
                      draftKey(user.id, active.id, 'reply'),
                      e.target.value,
                    )
                  }}
                  onKeyDown={onKey}
                  placeholder='پیام خود را بنویسید…'
                  rows={2}
                />
                <button
                  disabled={
                    busy ||
                    streaming ||
                    !draft.trim() ||
                    active.status === 'closed'
                  }
                >
                  {busy ? 'در حال ارسال…' : 'ارسال'}
                </button>
              </form>
            </>
          ) : (
            <div className='empty'>
              گفت‌وگوی شما پس از ثبت گزارش اینجا نمایش داده می‌شود.
            </div>
          )}
        </section>
      </div>
      {error && <p className='error toast'>{error}</p>}
    </main>
  )
}
