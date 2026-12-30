import { useState } from 'react'
import type { FormEvent } from 'react'

import { api, ApiError, errorText } from '../../lib/api'
import type { FoundItem } from '../../lib/types'
import ReportDetails from './ReportDetails'

type Props = {
  item: FoundItem
  onMerged: (merged: FoundItem) => void
  /** The server knows something this page doesn't, so its data is old. */
  onRefused: () => void
}

/** Accept " f-۸۲ " as F-82. */
function normalizeCode(value: string) {
  return value
    .trim()
    .toUpperCase()
    .replace(/[۰-۹]/g, (digit) => String('۰۱۲۳۴۵۶۷۸۹'.indexOf(digit)))
}

async function findByCode(code: string): Promise<FoundItem | null> {
  const query = new URLSearchParams({ tracking_code: code })
  const rows = await api<FoundItem[]>(`/items?${query}`)
  return rows[0] ?? null
}

/** Join the item with a second one, after the agent compared both. */
export default function MergeBox({ item, onMerged, onRefused }: Props) {
  const [code, setCode] = useState('')
  const [other, setOther] = useState<FoundItem | null>(null)
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState<'search' | 'merge' | null>(null)
  const [error, setError] = useState('')

  function changeCode(value: string) {
    setCode(value)
    setOther(null)
    setConfirmed(false)
    setError('')
  }

  async function search(event: FormEvent) {
    event.preventDefault()
    const wanted = normalizeCode(code)
    if (!wanted || busy) return
    setBusy('search')
    setError('')
    setOther(null)
    setConfirmed(false)
    try {
      const found = await findByCode(wanted)
      if (!found) setError('وسیله‌ای با این کد پیدا نشد.')
      else if (found.id === item.id)
        setError('این کد همین حالا هم برای همین وسیله است.')
      else setOther(found)
    } catch (searchError) {
      setError(errorText(searchError))
    } finally {
      setBusy(null)
    }
  }

  async function merge() {
    if (!other || !confirmed || busy) return
    setBusy('merge')
    setError('')
    try {
      onMerged(
        await api<FoundItem>(`/items/${item.id}/merge`, {
          method: 'POST',
          body: JSON.stringify({ duplicate_item_id: other.id }),
        }),
      )
    } catch (mergeError) {
      setError(errorText(mergeError))
      if (mergeError instanceof ApiError && mergeError.status === 409) {
        // Show the reservations that caused the refusal, and ask for a new confirmation.
        setConfirmed(false)
        onRefused()
        const fresh = await findByCode(other.reports[0].tracking_code).catch(
          () => null,
        )
        if (fresh) setOther(fresh)
      }
    } finally {
      setBusy(null)
    }
  }

  return (
    <section aria-labelledby='merge-title'>
      <h3 id='merge-title'>یکی کردن با گزارش دیگر</h3>
      <form className='merge-search' onSubmit={(event) => void search(event)}>
        <label>
          کد گزارش دوم همین وسیله
          <input
            value={code}
            disabled={busy !== null}
            onChange={(event) => changeCode(event.target.value)}
          />
        </label>
        <button className='secondary' disabled={!code.trim() || busy !== null}>
          {busy === 'search' ? 'در حال جست‌وجو…' : 'پیدا کردن'}
        </button>
      </form>
      {other && (
        <>
          <div className='merge-compare'>
            <ItemSummary title='وسیلهٔ فعلی' item={item} />
            <ItemSummary title='وسیلهٔ دوم' item={other} />
          </div>
          <label className='merge-confirm'>
            <input
              type='checkbox'
              checked={confirmed}
              disabled={busy !== null}
              onChange={(event) => setConfirmed(event.target.checked)}
            />
            با راننده بررسی کردم: هر دو گزارش دربارهٔ یک وسیله‌اند. این کار
            برگشت‌پذیر نیست.
          </label>
          <button
            disabled={!confirmed || busy !== null}
            onClick={() => void merge()}
          >
            {busy === 'merge' ? 'در حال یکی کردن…' : 'یکی کردن گزارش‌ها'}
          </button>
        </>
      )}
      {error && (
        <p className='error' role='alert'>
          {error}
        </p>
      )}
    </section>
  )
}

function ItemSummary({ title, item }: { title: string; item: FoundItem }) {
  return (
    <div className='note'>
      <strong>{title}</strong>
      <small>
        {item.reservation
          ? `${item.status === 'delivered' ? 'تحویل شده' : 'رزرو شده'} برای پروندهٔ ${item.reservation.case_tracking_code}`
          : 'در دسترس'}
      </small>
      {item.reports.map((report) => (
        <div key={report.id}>
          <strong>{report.tracking_code}</strong>
          <ReportDetails report={report} />
        </div>
      ))}
    </div>
  )
}
