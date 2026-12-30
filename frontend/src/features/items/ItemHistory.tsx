import { useEffect, useState } from 'react'

import { api, errorText } from '../../lib/api'
import type { ItemEvent, ItemEventType } from '../../lib/types'
import { displayDate } from './ReportDetails'

const eventLabels: Record<ItemEventType, string> = {
  item_reserved: 'رزرو شد',
  reservation_cancelled: 'رزرو لغو شد',
  item_delivered: 'تحویل شد',
  report_updated: 'گزارش اصلاح شد',
  reports_merged: 'گزارش به این وسیله اضافه شد',
}

type Props = {
  itemId: number
  /** Changes when the item may have a new event. */
  refresh: number
}

/** Everything that happened to the item, including under its other codes. */
export default function ItemHistory({ itemId, refresh }: Props) {
  // null until the first answer arrives.
  const [events, setEvents] = useState<ItemEvent[] | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let stale = false
    api<ItemEvent[]>(`/items/${itemId}/history`)
      .then((rows) => {
        if (stale) return
        setEvents(rows)
        setError('')
      })
      .catch((loadError: unknown) => {
        if (!stale) setError(errorText(loadError))
      })
    return () => {
      stale = true
    }
  }, [itemId, refresh, attempt])

  return (
    <section aria-labelledby='item-history-title'>
      <h3 id='item-history-title'>تاریخچهٔ وسیله</h3>
      {error ? (
        <div role='alert'>
          <p className='error'>{error}</p>
          <button
            className='secondary'
            onClick={() => setAttempt((value) => value + 1)}
          >
            تلاش دوباره
          </button>
        </div>
      ) : events === null ? (
        <p className='muted'>در حال بارگذاری…</p>
      ) : events.length === 0 ? (
        <p className='empty small'>هنوز تغییری برای این وسیله ثبت نشده است.</p>
      ) : (
        events.map((event) => (
          <article className='note' key={event.id}>
            <strong>
              {eventLabels[event.event_type]}
              {event.report_tracking_code && ` · ${event.report_tracking_code}`}
              {event.case_tracking_code &&
                ` · پروندهٔ ${event.case_tracking_code}`}
            </strong>
            <small>
              {event.actor.display_name} · {displayDate(event.created_at)}
            </small>
            {event.reason && <p>دلیل: {event.reason}</p>}
          </article>
        ))
      )}
    </section>
  )
}
