import { useEffect, useState } from 'react'
import { api, errorText } from '../../lib/api'
import { caseStatusLabels, itemTypeLabels } from '../../lib/labels'
import type { Case, Trip } from '../../lib/types'

const dayFormat = new Intl.DateTimeFormat('fa-IR', {
  timeZone: 'Asia/Tehran',
  weekday: 'long',
  day: 'numeric',
  month: 'long',
})
const timeFormat = new Intl.DateTimeFormat('fa-IR', {
  timeZone: 'Asia/Tehran',
  hour: '2-digit',
  minute: '2-digit',
})

type Props = {
  casePath: (caseId: number) => string
  newReportPath: (tripId: number) => string
}

export default function TripsPage({ casePath, newReportPath }: Props) {
  const [data, setData] = useState<{ trips: Trip[]; cases: Case[] } | null>(
    null,
  )
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setError('')
    Promise.all([
      api<Trip[]>('/trips', { signal }),
      api<Case[]>('/cases/mine', { signal }),
    ])
      .then(([trips, cases]) => setData({ trips, cases }))
      .catch((e: unknown) => {
        if (!signal.aborted) setError(errorText(e))
      })
    return () => controller.abort()
  }, [attempt])

  return (
    <main className='content'>
      <section className='page-heading'>
        <div>
          <h1>سفرهای من</h1>
          <p>
            سفری را که وسیله‌تان در آن جا مانده پیدا کنید، یا گفت‌وگوی قبلی را
            ادامه دهید.
          </p>
        </div>
      </section>
      {error ? (
        <div className='card stack items-start' role='alert'>
          <p className='error'>{error}</p>
          <button onClick={() => setAttempt((n) => n + 1)}>تلاش دوباره</button>
        </div>
      ) : data === null ? (
        <p className='empty' role='status'>
          در حال بارگذاری سفرها…
        </p>
      ) : data.trips.length === 0 ? (
        <p className='card empty'>هنوز سفری ندارید.</p>
      ) : (
        <ul className='grid gap-4 md:grid-cols-2'>
          {data.trips.map((trip) => (
            <TripCard
              key={trip.id}
              trip={trip}
              cases={data.cases.filter((c) => c.trip.id === trip.id)}
              casePath={casePath}
              newReportPath={newReportPath}
            />
          ))}
        </ul>
      )}
    </main>
  )
}

function TripCard({
  trip,
  cases,
  casePath,
  newReportPath,
}: Props & { trip: Trip; cases: Case[] }) {
  const start = new Date(trip.started_at)
  const end = new Date(trip.ended_at)
  return (
    <li className='card flex flex-col'>
      <h2>
        {trip.origin} به {trip.destination}
      </h2>
      <dl className='grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm'>
        <dt className='text-[#7e879b]'>زمان</dt>
        <dd>
          {dayFormat.format(start)}، {timeFormat.format(start)} تا{' '}
          {timeFormat.format(end)}
        </dd>
        <dt className='text-[#7e879b]'>خودرو</dt>
        <dd>
          {trip.vehicle.model} {trip.vehicle.color}
        </dd>
        <dt className='text-[#7e879b]'>پلاک</dt>
        <dd>{trip.vehicle.plate}</dd>
      </dl>
      {cases.length > 0 && (
        <>
          <h3>گزارش‌های این سفر</h3>
          <ul className='mb-4 flex flex-col gap-2'>
            {cases.map((c) => (
              <li key={c.id}>
                <a
                  href={casePath(c.id)}
                  className='flex flex-wrap items-center justify-between gap-2 rounded-[10px] border border-[#dfe3ed] px-4 py-3 text-sm hover:border-[#7890ee]'
                >
                  <span>
                    <strong>{c.tracking_code}</strong> ·{' '}
                    {itemTypeLabels[c.item_type] ?? c.item_type}
                  </span>
                  <span className='text-[#59647b]'>
                    {caseStatusLabels[c.status]}
                  </span>
                </a>
              </li>
            ))}
          </ul>
        </>
      )}
      <a
        href={newReportPath(trip.id)}
        className='mt-auto self-start pt-3 text-sm font-bold text-[#3158d8] hover:underline'
      >
        ثبت گزارش برای این سفر
      </a>
    </li>
  )
}
