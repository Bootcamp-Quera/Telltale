import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'

import { api } from '../../lib/api'
import type {
  Case,
  DriverReport,
  FoundItem,
  ItemMatch,
  ItemStatus,
  ItemType,
  Reservation,
  User,
  Vehicle,
} from '../../lib/types'
import ItemHistory from './ItemHistory'
import MergeBox from './MergeBox'
import ReportDetails, { displayDate } from './ReportDetails'

const itemLabels: Record<ItemType, string> = {
  headphones: 'هدفون',
  phone: 'موبایل',
  bag: 'کیف',
  wallet: 'کیف پول',
  keys: 'کلید',
  clothing: 'لباس',
  other: 'سایر',
}

const statusLabels: Record<ItemStatus, string> = {
  available: 'در دسترس',
  reserved: 'رزرو شده',
  delivered: 'تحویل شده',
}

const reasonLabels = {
  same_vehicle: 'خودروی یکسان',
  close_in_time: 'زمان نزدیک به سفر',
  same_item_type: 'نوع وسیله یکسان',
  similar_description: 'توضیحات مشابه',
} as const

type ReportDraft = {
  vehicle_id: string
  item_type: ItemType
  description: string
  found_location: string
  found_at: string
  private_mark: string
}

type Filters = {
  tracking_code: string
  vehicle_id: string
  item_type: string
  status: string
}

const emptyDraft: ReportDraft = {
  vehicle_id: '',
  item_type: 'other',
  description: '',
  found_location: '',
  found_at: '',
  private_mark: '',
}

const emptyFilters: Filters = {
  tracking_code: '',
  vehicle_id: '',
  item_type: '',
  status: '',
}

function dateForInput(value: string) {
  const date = new Date(value)
  const localDate = new Date(date.getTime() - date.getTimezoneOffset() * 60_000)
  return localDate.toISOString().slice(0, 16)
}

function errorText(error: unknown) {
  if (error instanceof TypeError) {
    return 'پاسخی دریافت نشد؛ وضعیت درخواست نامشخص است. دوباره تلاش کنید.'
  }
  return error instanceof Error ? error.message : 'درخواست انجام نشد.'
}

export default function Items({ user }: { user: User }) {
  const [items, setItems] = useState<FoundItem[]>([])
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [cases, setCases] = useState<Case[]>([])
  const [selectedItemId, setSelectedItemId] = useState<number | null>(null)
  const [selectedCaseId, setSelectedCaseId] = useState('')
  const [matches, setMatches] = useState<ItemMatch[]>([])
  const [filters, setFilters] = useState<Filters>(emptyFilters)
  const [draft, setDraft] = useState<ReportDraft>(emptyDraft)
  const [editingReportId, setEditingReportId] = useState<number | null>(null)
  const [showReportForm, setShowReportForm] = useState(false)
  const [reserveReason, setReserveReason] = useState('')
  const [cancelReason, setCancelReason] = useState('')
  const [closeReason, setCloseReason] = useState('')
  const [loadingItems, setLoadingItems] = useState(true)
  const [loadingOptions, setLoadingOptions] = useState(true)
  const [loadingMatches, setLoadingMatches] = useState(false)
  const [savingReport, setSavingReport] = useState(false)
  const [busyAction, setBusyAction] = useState('')
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [matchesRefresh, setMatchesRefresh] = useState(0)
  const [reportFormScrollVersion, setReportFormScrollVersion] = useState(0)
  const reportRequestId = useRef<string | null>(null)
  const reserveRequestId = useRef<string | null>(null)
  const reportFormRef = useRef<HTMLElement | null>(null)
  const scrollToReportForm = useRef(false)

  const selectedItem = items.find((item) => item.id === selectedItemId) ?? null
  const assignedCases = cases.filter(
    (itemCase) =>
      itemCase.status === 'in_progress' && itemCase.assignee?.id === user.id,
  )
  const selectedCase =
    assignedCases.find((itemCase) => String(itemCase.id) === selectedCaseId) ?? null
  const currentReservation = selectedItem?.reservation ?? null
  const reservationCase = currentReservation
    ? assignedCases.find((itemCase) => itemCase.id === currentReservation.case_id)
    : undefined

  async function loadItems() {
    setLoadingItems(true)
    setError('')
    try {
      const params = new URLSearchParams()
      if (filters.tracking_code.trim()) {
        params.set('tracking_code', filters.tracking_code.trim())
      }
      if (filters.vehicle_id) params.set('vehicle_id', filters.vehicle_id)
      if (filters.item_type) params.set('item_type', filters.item_type)
      if (filters.status) params.set('status', filters.status)
      const query = params.toString()
      const suffix = query ? `?${query}` : ''
      const rows = await api<FoundItem[]>(`/items${suffix}`)
      setItems(rows)
      setSelectedItemId((current) => {
        if (rows.some((item) => item.id === current)) return current
        // After a merge, stay on the same report. It belongs to another item now.
        const reportIds = items
          .find((item) => item.id === current)
          ?.reports.map((report) => report.id)
        const moved = rows.find((item) =>
          item.reports.some((report) => reportIds?.includes(report.id)),
        )
        return moved?.id ?? rows[0]?.id ?? null
      })
      return rows
    } catch (loadError) {
      setError(errorText(loadError))
      return []
    } finally {
      setLoadingItems(false)
    }
  }

  async function loadOptions() {
    setLoadingOptions(true)
    setError('')
    try {
      const [vehicleRows, caseRows] = await Promise.all([
        api<Vehicle[]>('/vehicles'),
        api<Case[]>('/cases/queues/mine'),
      ])
      setVehicles(vehicleRows)
      setCases(caseRows)
      setSelectedCaseId((current) => {
        if (caseRows.some((itemCase) => String(itemCase.id) === current)) return current
        return caseRows[0] ? String(caseRows[0].id) : ''
      })
    } catch (loadError) {
      setError(errorText(loadError))
    } finally {
      setLoadingOptions(false)
    }
  }

  useEffect(() => {
    void loadItems()
    void loadOptions()
  }, [])

  useEffect(() => {
    if (selectedItem?.reservation) {
      const reservationCaseId = String(selectedItem.reservation.case_id)
      if (assignedCases.some((itemCase) => String(itemCase.id) === reservationCaseId)) {
        setSelectedCaseId(reservationCaseId)
        return
      }
    }
    setSelectedCaseId((current) =>
      assignedCases.some((itemCase) => String(itemCase.id) === current)
        ? current
        : (assignedCases[0] ? String(assignedCases[0].id) : ''),
    )
  }, [selectedItemId, selectedItem?.reservation?.case_id, cases])

  useEffect(() => {
    if (selectedItemId === null) {
      setMatches([])
      setLoadingMatches(false)
      return
    }
    let active = true
    setLoadingMatches(true)
    void api<ItemMatch[]>(`/items/${selectedItemId}/matches`)
      .then((rows) => {
        if (active) setMatches(rows)
      })
      .catch((matchError: unknown) => {
        if (active) setError(errorText(matchError))
      })
      .finally(() => {
        if (active) setLoadingMatches(false)
      })
    return () => {
      active = false
    }
  }, [selectedItemId, matchesRefresh])

  useEffect(() => {
    if (showReportForm && scrollToReportForm.current) {
      scrollToReportForm.current = false
      reportFormRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }, [showReportForm, editingReportId, reportFormScrollVersion])

  function updateFilter<Key extends keyof Filters>(key: Key, value: Filters[Key]) {
    setFilters((current) => ({ ...current, [key]: value }))
  }

  function updateDraft<Key extends keyof ReportDraft>(
    key: Key,
    value: ReportDraft[Key],
  ) {
    reportRequestId.current = null
    setDraft((current) => ({ ...current, [key]: value }))
  }

  function startNewReport() {
    reportRequestId.current = null
    setEditingReportId(null)
    setDraft({ ...emptyDraft, vehicle_id: vehicles[0] ? String(vehicles[0].id) : '' })
    setShowReportForm(true)
    setError('')
    setSuccess('')
  }

  function startCorrection(report: DriverReport) {
    reportRequestId.current = null
    setEditingReportId(report.id)
    setDraft({
      vehicle_id: String(report.vehicle.id),
      item_type: report.item_type,
      description: report.description,
      found_location: report.found_location,
      found_at: dateForInput(report.found_at),
      private_mark: report.private_mark,
    })
    scrollToReportForm.current = true
    setReportFormScrollVersion((version) => version + 1)
    setShowReportForm(true)
    setError('')
    setSuccess('')
  }

  async function submitReport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!draft.vehicle_id || !draft.found_at) return
    setSavingReport(true)
    setError('')
    setSuccess('')
    const reportBody = {
      vehicle_id: Number(draft.vehicle_id),
      item_type: draft.item_type,
      description: draft.description.trim(),
      found_location: draft.found_location.trim(),
      found_at: new Date(draft.found_at).toISOString(),
      private_mark: draft.private_mark.trim(),
    }
    try {
      if (editingReportId !== null) {
        await api<DriverReport>(`/items/reports/${editingReportId}`, {
          method: 'PUT',
          body: JSON.stringify(reportBody),
        })
        setSuccess('گزارش وسیله به‌روزرسانی شد.')
      } else {
        const clientRequestId = reportRequestId.current ?? crypto.randomUUID()
        reportRequestId.current = clientRequestId
        const created = await api<DriverReport>('/items/reports', {
          method: 'POST',
          body: JSON.stringify({ ...reportBody, client_request_id: clientRequestId }),
        })
        setSelectedItemId(created.item_id)
        setSuccess(`گزارش ثبت شد؛ کد پیگیری ${created.tracking_code} است.`)
      }
      reportRequestId.current = null
      setEditingReportId(null)
      setDraft(emptyDraft)
      setShowReportForm(false)
      await loadItems()
      setMatchesRefresh((value) => value + 1)
    } catch (reportError) {
      setError(errorText(reportError))
    } finally {
      setSavingReport(false)
    }
  }

  function changeCase(value: string) {
    reserveRequestId.current = null
    setSelectedCaseId(value)
  }

  function changeReserveReason(value: string) {
    reserveRequestId.current = null
    setReserveReason(value)
  }

  function changeItem(itemId: number) {
    reserveRequestId.current = null
    setSelectedItemId(itemId)
  }

  async function refreshReservationData() {
    await Promise.all([loadItems(), loadOptions()])
    setMatchesRefresh((value) => value + 1)
  }

  async function showMergedItem(merged: FoundItem) {
    reserveRequestId.current = null
    setSelectedItemId(merged.id)
    await refreshReservationData()
    const codes = merged.reports.map((report) => report.tracking_code).join(' و ')
    setSuccess(`${codes} حالا یک وسیله‌اند.`)
  }

  async function recoverActionError(actionError: unknown) {
    const message = errorText(actionError)
    await refreshReservationData()
    setError(message)
  }

  async function reserveSelectedItem() {
    if (!selectedItem || !selectedCase || !reserveReason.trim()) return
    setBusyAction('reserve')
    setError('')
    setSuccess('')
    const clientRequestId = reserveRequestId.current ?? crypto.randomUUID()
    reserveRequestId.current = clientRequestId
    try {
      await api<Reservation>('/reservations', {
        method: 'POST',
        body: JSON.stringify({
          item_id: selectedItem.id,
          case_id: selectedCase.id,
          reason: reserveReason.trim(),
          client_request_id: clientRequestId,
        }),
      })
      reserveRequestId.current = null
      setReserveReason('')
      setSuccess('وسیله برای این پرونده رزرو شد.')
      await refreshReservationData()
    } catch (reserveError) {
      await recoverActionError(reserveError)
    } finally {
      setBusyAction('')
    }
  }

  async function cancelReservation(reservation: Reservation) {
    if (!cancelReason.trim()) return
    setBusyAction('cancel')
    setError('')
    setSuccess('')
    try {
      await api<Reservation>(`/reservations/${reservation.id}/cancel`, {
        method: 'POST',
        body: JSON.stringify({ reason: cancelReason.trim() }),
      })
      setCancelReason('')
      setSuccess('رزرو لغو شد و وسیله دوباره در دسترس است.')
      await refreshReservationData()
    } catch (cancelError) {
      await recoverActionError(cancelError)
    } finally {
      setBusyAction('')
    }
  }

  async function deliverReservation(reservation: Reservation) {
    setBusyAction('deliver')
    setError('')
    setSuccess('')
    try {
      await api<Reservation>(`/reservations/${reservation.id}/deliver`, {
        method: 'POST',
      })
      setSuccess('تحویل ثبت شد و پرونده بسته شد.')
      await refreshReservationData()
    } catch (deliverError) {
      await recoverActionError(deliverError)
    } finally {
      setBusyAction('')
    }
  }

  async function closeSelectedCase() {
    if (!selectedCase || !closeReason.trim()) return
    setBusyAction('close')
    setError('')
    setSuccess('')
    try {
      await api<void>(`/cases/${selectedCase.id}/close`, {
        method: 'POST',
        body: JSON.stringify({ reason: closeReason.trim() }),
      })
      setCloseReason('')
      setSuccess('پرونده بدون تحویل وسیله بسته شد.')
      await refreshReservationData()
    } catch (closeError) {
      await recoverActionError(closeError)
    } finally {
      setBusyAction('')
    }
  }

  return (
    <main className='content'>
      <section className='page-heading'>
        <div>
          <h1>وسایل پیدا شده</h1>
          <p>گزارش راننده‌ها را ثبت کنید و آن‌ها را با پرونده‌های مسافران بسنجید.</p>
        </div>
        <button onClick={startNewReport}>ثبت گزارش جدید</button>
      </section>

      {showReportForm && (
        <section
          className='card'
          aria-labelledby='report-form-title'
          ref={reportFormRef}
          style={{ scrollMarginTop: 84 }}
        >
          <div className='detail-head'>
            <h2 id='report-form-title'>
              {editingReportId === null ? 'گزارش وسیلهٔ پیدا شده' : 'اصلاح گزارش راننده'}
            </h2>
            <button
              className='ghost'
              type='button'
              onClick={() => {
                setShowReportForm(false)
                setEditingReportId(null)
                setDraft(emptyDraft)
              }}
            >
              بستن
            </button>
          </div>
          <form className='stack' onSubmit={(event) => void submitReport(event)}>
            <label>
              خودرو
              <select
                required
                value={draft.vehicle_id}
                onChange={(event) => updateDraft('vehicle_id', event.target.value)}
              >
                <option value=''>انتخاب خودرو</option>
                {vehicles.map((vehicle) => (
                  <option key={vehicle.id} value={vehicle.id}>
                    {vehicle.model} · {vehicle.plate} · {vehicle.color}
                  </option>
                ))}
              </select>
            </label>
            <label>
              نوع وسیله
              <select
                value={draft.item_type}
                onChange={(event) => updateDraft('item_type', event.target.value as ItemType)}
              >
                {Object.entries(itemLabels).map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </label>
            <label>
              توضیحات وسیله
              <textarea
                required
                rows={2}
                value={draft.description}
                onChange={(event) => updateDraft('description', event.target.value)}
              />
            </label>
            <label>
              محل پیدا شدن
              <input
                required
                value={draft.found_location}
                onChange={(event) => updateDraft('found_location', event.target.value)}
              />
            </label>
            <label>
              زمان پیدا شدن
              <input
                required
                type='datetime-local'
                value={draft.found_at}
                onChange={(event) => updateDraft('found_at', event.target.value)}
              />
            </label>
            <label>
              نشانهٔ خصوصی (فقط برای کارشناسان)
              <input
                required
                value={draft.private_mark}
                onChange={(event) => updateDraft('private_mark', event.target.value)}
              />
            </label>
            <div className='inline'>
              <button disabled={savingReport || loadingOptions}>
                {savingReport ? 'در حال ذخیره…' : 'ذخیره گزارش'}
              </button>
              {editingReportId !== null && (
                <button
                  className='secondary'
                  type='button'
                  onClick={startNewReport}
                >
                  گزارش تازه
                </button>
              )}
            </div>
          </form>
        </section>
      )}

      <div className='panel-layout'>
        <aside className='card queue-card'>
          <h2>جست‌وجوی وسیله‌ها</h2>
          <div className='stack'>
            <label>
              کد پیگیری
              <input
                value={filters.tracking_code}
                onChange={(event) => updateFilter('tracking_code', event.target.value)}
              />
            </label>
            <label>
              خودرو
              <select
                value={filters.vehicle_id}
                onChange={(event) => updateFilter('vehicle_id', event.target.value)}
              >
                <option value=''>همه خودروها</option>
                {vehicles.map((vehicle) => (
                  <option key={vehicle.id} value={vehicle.id}>
                    {vehicle.model} · {vehicle.plate}
                  </option>
                ))}
              </select>
            </label>
            <label>
              نوع وسیله
              <select
                value={filters.item_type}
                onChange={(event) => updateFilter('item_type', event.target.value)}
              >
                <option value=''>همه انواع</option>
                {Object.entries(itemLabels).map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </label>
            <label>
              وضعیت
              <select
                value={filters.status}
                onChange={(event) => updateFilter('status', event.target.value)}
              >
                <option value=''>همه وضعیت‌ها</option>
                {Object.entries(statusLabels).map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </label>
            <button onClick={() => void loadItems()}>جست‌وجو</button>
          </div>
          {loadingItems ? (
            <p className='muted'>در حال بارگذاری…</p>
          ) : items.length === 0 ? (
            <p className='empty small'>وسیله‌ای با این مشخصات پیدا نشد.</p>
          ) : (
            items.map((item) => {
              const firstReport = item.reports[0]
              return (
                <button
                  key={item.id}
                  className={`case-link ${selectedItemId === item.id ? 'selected' : ''}`}
                  onClick={() => changeItem(item.id)}
                >
                  <strong>{firstReport?.tracking_code ?? `#${item.id}`}</strong>
                  <span>
                    {firstReport ? itemLabels[firstReport.item_type] : 'وسیله'} · {statusLabels[item.status]}
                  </span>
                  <small>{firstReport?.description ?? 'بدون گزارش'}</small>
                </button>
              )
            })
          )}
        </aside>

        <section className='card detail-card'>
          {!selectedItem ? (
            <div className='empty'>
              {loadingItems ? 'در حال بارگذاری…' : 'برای دیدن گزارش‌ها و موارد مشابه، یک وسیله انتخاب کنید.'}
            </div>
          ) : (
            <>
              <div className='detail-head'>
                <div>
                  <h2>جزئیات وسیله</h2>
                  <p>وضعیت: {statusLabels[selectedItem.status]}</p>
                  {currentReservation && (
                    <small>
                      پروندهٔ مرتبط: {currentReservation.case_tracking_code}
                    </small>
                  )}
                </div>
              </div>

              <h3>گزارش‌های راننده</h3>
              {selectedItem.reports.map((report) => (
                <article className='note' key={report.id}>
                  <div className='detail-head'>
                    <strong>{report.tracking_code} · {itemLabels[report.item_type]}</strong>
                    <button
                      className='text-button'
                      onClick={() => startCorrection(report)}
                    >
                      اصلاح گزارش
                    </button>
                  </div>
                  <ReportDetails report={report} />
                </article>
              ))}

              <MergeBox
                key={`merge-${selectedItem.id}`}
                item={selectedItem}
                onMerged={(merged) => void showMergedItem(merged)}
                onRefused={() => void refreshReservationData()}
              />

              <h3>پرونده‌های مشابه</h3>
              {loadingMatches ? (
                <p className='muted'>در حال بررسی پرونده‌ها…</p>
              ) : matches.length === 0 ? (
                <p className='empty small'>پروندهٔ مشابهی پیدا نشد. گزارش وسیله نگه داشته می‌شود.</p>
              ) : (
                matches.map((match) => (
                  <article className='note' key={match.case.id}>
                    <strong>{match.case.tracking_code} · {itemLabels[match.case.item_type]}</strong>
                    <p>{match.description}</p>
                    <small>
                      سفر: {displayDate(match.case.trip.started_at)} تا {displayDate(match.case.trip.ended_at)}
                    </small>
                    <small>
                      خودرو: {match.case.trip.vehicle.model} · {match.case.trip.vehicle.plate}
                    </small>
                    <div className='inline'>
                      {match.reasons.map((reason) => (
                        <span className='tab' key={reason}>{reasonLabels[reason]}</span>
                      ))}
                    </div>
                  </article>
                ))
              )}

              <ItemHistory
                key={`history-${selectedItem.id}`}
                itemId={selectedItem.id}
                refresh={matchesRefresh}
              />

              <section className='notes-area'>
                <h3>رزرو و تحویل</h3>
                {currentReservation && (
                  <p>
                    {currentReservation.case_tracking_code} · وضعیت رزرو: {currentReservation.status}
                  </p>
                )}
                {currentReservation?.status === 'active' ? (
                  reservationCase ? (
                    <div className='stack'>
                      <label>
                        دلیل لغو رزرو
                        <textarea
                          rows={2}
                          value={cancelReason}
                          onChange={(event) => setCancelReason(event.target.value)}
                        />
                      </label>
                      <div className='inline'>
                        <button
                          className='secondary'
                          disabled={!cancelReason.trim() || Boolean(busyAction)}
                          onClick={() => void cancelReservation(currentReservation)}
                        >
                          {busyAction === 'cancel' ? 'در حال لغو…' : 'لغو رزرو'}
                        </button>
                        <button
                          disabled={Boolean(busyAction)}
                          onClick={() => void deliverReservation(currentReservation)}
                        >
                          {busyAction === 'deliver' ? 'در حال ثبت تحویل…' : 'ثبت تحویل'}
                        </button>
                      </div>
                    </div>
                  ) : (
                    <p className='muted'>این رزرو به پرونده‌ای تخصیص یافته که در صف پرونده‌های شما نیست.</p>
                  )
                ) : selectedItem.status === 'available' ? (
                  <div className='stack'>
                    <label>
                      پروندهٔ تخصیص‌یافته
                      <select
                        value={selectedCaseId}
                        onChange={(event) => changeCase(event.target.value)}
                        disabled={loadingOptions || assignedCases.length === 0}
                      >
                        <option value=''>انتخاب پرونده</option>
                        {assignedCases.map((itemCase) => (
                          <option key={itemCase.id} value={itemCase.id}>
                            {itemCase.tracking_code} · {itemLabels[itemCase.item_type] ?? itemCase.item_type}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      دلیل رزرو
                      <textarea
                        rows={2}
                        value={reserveReason}
                        onChange={(event) => changeReserveReason(event.target.value)}
                      />
                    </label>
                    <button
                      disabled={!selectedCase || !reserveReason.trim() || Boolean(busyAction)}
                      onClick={() => void reserveSelectedItem()}
                    >
                      {busyAction === 'reserve' ? 'در حال رزرو…' : 'رزرو برای پرونده'}
                    </button>
                    {assignedCases.length === 0 && (
                      <p className='muted'>برای رزرو، ابتدا یک پروندهٔ در حال پیگیری را قبول کنید.</p>
                    )}
                  </div>
                ) : (
                  <p className='muted'>این وسیله تحویل شده و دیگر قابل رزرو نیست.</p>
                )}

                <h3>بستن پرونده بدون تحویل</h3>
                <div className='stack'>
                  <label>
                    پروندهٔ تخصیص‌یافته
                    <select
                      value={selectedCaseId}
                      onChange={(event) => changeCase(event.target.value)}
                      disabled={loadingOptions || assignedCases.length === 0}
                    >
                      <option value=''>انتخاب پرونده</option>
                      {assignedCases.map((itemCase) => (
                        <option key={itemCase.id} value={itemCase.id}>
                          {itemCase.tracking_code} · {itemLabels[itemCase.item_type] ?? itemCase.item_type}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    دلیل بستن پرونده
                    <textarea
                      rows={2}
                      value={closeReason}
                      onChange={(event) => setCloseReason(event.target.value)}
                    />
                  </label>
                  <button
                    className='secondary'
                    disabled={!selectedCase || !closeReason.trim() || Boolean(busyAction)}
                    onClick={() => void closeSelectedCase()}
                  >
                    {busyAction === 'close' ? 'در حال بستن…' : 'بستن بدون تحویل'}
                  </button>
                </div>
              </section>
            </>
          )}
        </section>
      </div>
      {error && <p className='error toast'>{error}</p>}
      {success && <p className='toast'>{success}</p>}
    </main>
  )
}
