import { useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api'
import type {
  Message,
  Summary,
  SummaryApprovePayload,
} from '../../lib/types'
import {
  canApproveSummary,
  canRejectSummary,
  emptySummaryDraft,
  hasValidSummaryDraft,
  isSummaryOutdated,
  resolveGeneratedSummary,
  resolveSummaryRefresh,
  summaryStatusLabel,
  summaryToDraft,
  type SummaryViewState,
} from './summaryLogic'

type SummaryBoxProps = {
  caseId: number
  messages: Message[]
  refreshTick: number
}

export default function SummaryBox({
  caseId,
  messages,
  refreshTick,
}: SummaryBoxProps) {
  const [view, setView] = useState<SummaryViewState>({
    summary: null,
    draft: emptySummaryDraft(),
    dirty: false,
  })
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [generating, setGenerating] = useState(false)
  const [generateError, setGenerateError] = useState('')
  const [submitting, setSubmitting] = useState<'approve' | 'reject' | null>(null)
  const [actionError, setActionError] = useState('')

  const activeCaseIdRef = useRef(caseId)
  const lastLoadedCaseIdRef = useRef<number | null>(null)
  const mountedRef = useRef(true)
  const viewRef = useRef(view)
  const generatingRef = useRef(false)
  const editedDuringGenerationRef = useRef(false)
  const fetchSeqRef = useRef(0)
  const mutationSeqRef = useRef(0)

  viewRef.current = view

  useEffect(() => {
    mountedRef.current = true
    activeCaseIdRef.current = caseId
    return () => {
      mountedRef.current = false
    }
  }, [caseId])

  async function fetchSummary(targetCaseId: number, initial: boolean) {
    const fetchSeq = ++fetchSeqRef.current
    const mutationSeqAtStart = mutationSeqRef.current
    if (initial) {
      setLoading(true)
      setLoadError('')
    }
    try {
      const fetched = await api<Summary | null>(
        `/cases/${targetCaseId}/summary`,
      )
      if (
        !mountedRef.current ||
        activeCaseIdRef.current !== targetCaseId ||
        fetchSeqRef.current !== fetchSeq
      ) {
        return
      }
      if (
        generatingRef.current ||
        mutationSeqRef.current !== mutationSeqAtStart
      ) {
        return
      }
      setLoadError('')
      setView((prev) => resolveSummaryRefresh(prev, fetched))
    } catch (e) {
      if (
        !mountedRef.current ||
        activeCaseIdRef.current !== targetCaseId ||
        fetchSeqRef.current !== fetchSeq
      ) {
        return
      }
      if (!viewRef.current.summary) {
        setLoadError(
          e instanceof Error ? e.message : 'دریافت خلاصه انجام نشد.',
        )
      }
    } finally {
      if (
        mountedRef.current &&
        activeCaseIdRef.current === targetCaseId &&
        fetchSeqRef.current === fetchSeq
      ) {
        setLoading(false)
      }
    }
  }

  useEffect(() => {
    const isNewCase = lastLoadedCaseIdRef.current !== caseId
    lastLoadedCaseIdRef.current = caseId
    activeCaseIdRef.current = caseId
    if (isNewCase) {
      const freshView: SummaryViewState = {
        summary: null,
        draft: emptySummaryDraft(),
        dirty: false,
      }
      viewRef.current = freshView
      setView(freshView)
      setLoadError('')
      setGenerating(false)
      generatingRef.current = false
      editedDuringGenerationRef.current = false
      setGenerateError('')
      setSubmitting(null)
      setActionError('')
    }
    void fetchSummary(caseId, isNewCase || viewRef.current.summary === null)
  }, [caseId, refreshTick])

  async function handleGenerate() {
    if (generatingRef.current || submitting !== null) return
    const targetCaseId = caseId
    const myMutationSeq = ++mutationSeqRef.current
    generatingRef.current = true
    editedDuringGenerationRef.current = false
    setGenerating(true)
    setGenerateError('')
    setActionError('')
    setLoadError('')
    try {
      const created = await api<Summary>(`/cases/${targetCaseId}/summaries`, {
        method: 'POST',
      })
      if (!mountedRef.current || activeCaseIdRef.current !== targetCaseId) {
        return
      }
      if (mutationSeqRef.current !== myMutationSeq) {
        return
      }
      const next = resolveGeneratedSummary(
        viewRef.current,
        created,
        editedDuringGenerationRef.current,
      )
      setView(next)
    } catch (e) {
      if (!mountedRef.current || activeCaseIdRef.current !== targetCaseId) {
        return
      }
      setGenerateError(
        e instanceof Error ? e.message : 'خلاصه‌سازی با خطا مواجه شد.',
      )
    } finally {
      if (mountedRef.current && activeCaseIdRef.current === targetCaseId) {
        generatingRef.current = false
        setGenerating(false)
      }
    }
  }

  async function handleApprove() {
    const current = viewRef.current.summary
    if (
      !current ||
      submitting !== null ||
      generatingRef.current ||
      !canApproveSummary(current, messages, view.draft, view.dirty)
    ) {
      return
    }
    const targetCaseId = caseId
    const myMutationSeq = ++mutationSeqRef.current
    const payload: SummaryApprovePayload = {
      item_details: view.draft.item_details.trim(),
      unclear_points: view.draft.unclear_points.trim(),
      suggested_question: view.draft.suggested_question.trim(),
    }
    setSubmitting('approve')
    setActionError('')
    try {
      const approved = await api<Summary>(
        `/cases/${targetCaseId}/summaries/${current.id}/approve`,
        {
          method: 'POST',
          body: JSON.stringify(payload),
        },
      )
      if (
        !mountedRef.current ||
        activeCaseIdRef.current !== targetCaseId ||
        mutationSeqRef.current !== myMutationSeq
      ) {
        return
      }
      setView({
        summary: approved,
        draft: summaryToDraft(approved),
        dirty: false,
      })
    } catch (e) {
      if (!mountedRef.current || activeCaseIdRef.current !== targetCaseId) {
        return
      }
      setActionError(e instanceof Error ? e.message : 'تایید خلاصه انجام نشد.')
    } finally {
      if (mountedRef.current && activeCaseIdRef.current === targetCaseId) {
        setSubmitting(null)
      }
    }
  }

  async function handleReject() {
    const current = viewRef.current.summary
    if (
      !current ||
      submitting !== null ||
      generatingRef.current ||
      !canRejectSummary(current)
    ) {
      return
    }
    const targetCaseId = caseId
    const myMutationSeq = ++mutationSeqRef.current
    setSubmitting('reject')
    setActionError('')
    try {
      const rejected = await api<Summary>(
        `/cases/${targetCaseId}/summaries/${current.id}/reject`,
        {
          method: 'POST',
        },
      )
      if (
        !mountedRef.current ||
        activeCaseIdRef.current !== targetCaseId ||
        mutationSeqRef.current !== myMutationSeq
      ) {
        return
      }
      setView((prev) => ({
        summary: rejected,
        draft:
          rejected.item_details ||
          rejected.unclear_points ||
          rejected.suggested_question
            ? summaryToDraft(rejected)
            : prev.draft,
        dirty: false,
      }))
    } catch (e) {
      if (!mountedRef.current || activeCaseIdRef.current !== targetCaseId) {
        return
      }
      setActionError(e instanceof Error ? e.message : 'رد خلاصه انجام نشد.')
    } finally {
      if (mountedRef.current && activeCaseIdRef.current === targetCaseId) {
        setSubmitting(null)
      }
    }
  }

  function updateField(field: keyof SummaryApprovePayload, value: string) {
    if (generatingRef.current) {
      editedDuringGenerationRef.current = true
    }
    setActionError('')
    setView((prev) => ({
      ...prev,
      draft: {
        ...prev.draft,
        [field]: value,
      },
      dirty: true,
    }))
  }

  const summary = view.summary
  const outdated = isSummaryOutdated(summary, messages)
  const approveEnabled = canApproveSummary(
    summary,
    messages,
    view.draft,
    view.dirty,
  )
  const rejectEnabled = canRejectSummary(summary)
  const showEditableFields =
    summary !== null &&
    (summary.status === 'ready' ||
      summary.status === 'approved' ||
      summary.status === 'rejected')
  const fieldsReadOnly = summary?.status === 'rejected'
  const showOutageNotice =
    Boolean(generateError) || summary?.status === 'failed'
  const generateButtonLabel = generating
    ? 'در حال خلاصه‌سازی…'
    : summary
      ? 'خلاصه‌سازی مجدد'
      : 'تولید خلاصه'

  return (
    <section className='summary-box' aria-label='خلاصه پرونده'>
      <div className='summary-head'>
        <div className='summary-title'>
          <h3>خلاصه هوشمند پرونده</h3>
          {summary && (
            <span className={`summary-badge ${summary.status}`}>
              {summaryStatusLabel[summary.status]}
            </span>
          )}
          {outdated && summary?.status !== 'failed' && (
            <span className='summary-badge outdated'>نیاز به به‌روزرسانی</span>
          )}
        </div>
        <button
          type='button'
          className='secondary'
          disabled={generating || submitting !== null}
          onClick={() => void handleGenerate()}
        >
          {generateButtonLabel}
        </button>
      </div>

      {loading && <p className='muted'>در حال بارگذاری خلاصه…</p>}

      {!loading && loadError && !summary && (
        <div className='summary-notice' role='alert'>
          <span>{loadError}</span>
          <button
            type='button'
            className='secondary'
            onClick={() => void fetchSummary(caseId, true)}
          >
            تلاش مجدد
          </button>
        </div>
      )}

      {showOutageNotice && (
        <div className='summary-notice' role='status'>
          <span>
            خلاصه‌ساز در دسترس نیست؛ می‌توانید از روی گفت‌وگو ادامه دهید.
            {generateError ? ` (${generateError})` : ''}
          </span>
          <button
            type='button'
            className='secondary'
            disabled={generating || submitting !== null}
            onClick={() => void handleGenerate()}
          >
            تلاش مجدد
          </button>
        </div>
      )}

      {!loading && !loadError && !summary && !showOutageNotice && (
        <p className='empty small'>هنوز خلاصه‌ای تولید نشده است.</p>
      )}

      {summary?.status === 'pending' && (
        <p className='muted'>
          خلاصه در حال آماده‌سازی است. در صورت نیاز می‌توانید دوباره تلاش کنید
          یا آن را رد کنید.
        </p>
      )}

      {outdated &&
        summary &&
        summary.status !== 'failed' &&
        summary.status !== 'pending' && (
          <div className='summary-warning' role='status'>
            پیام جدیدی در گفت‌وگو ثبت شده و خلاصه به‌روز نیست. تا پیش از
            خلاصه‌سازی مجدد، امکان تایید وجود ندارد.
          </div>
        )}

      {showEditableFields && (
        <div className='summary-fields'>
          <label htmlFor={`summary-item-details-${caseId}`}>
            جزئیات وسیله
            <textarea
              id={`summary-item-details-${caseId}`}
              rows={2}
              value={view.draft.item_details}
              readOnly={fieldsReadOnly}
              onChange={(e) => updateField('item_details', e.target.value)}
              placeholder='جزئیات شناسایی‌شده وسیله…'
            />
          </label>

          <label htmlFor={`summary-unclear-points-${caseId}`}>
            نکات نامشخص
            <textarea
              id={`summary-unclear-points-${caseId}`}
              rows={2}
              value={view.draft.unclear_points}
              readOnly={fieldsReadOnly}
              onChange={(e) => updateField('unclear_points', e.target.value)}
              placeholder='نکات یا ابهامات باقی‌مانده…'
            />
          </label>

          <label htmlFor={`summary-suggested-question-${caseId}`}>
            سؤال پیشنهادی بعدی
            <textarea
              id={`summary-suggested-question-${caseId}`}
              rows={2}
              value={view.draft.suggested_question}
              readOnly={fieldsReadOnly}
              onChange={(e) =>
                updateField('suggested_question', e.target.value)
              }
              placeholder='سؤال پیشنهادی برای پرسش از مسافر…'
            />
          </label>

          {!hasValidSummaryDraft(view.draft) &&
            summary.status !== 'rejected' && (
              <p className='muted'>
                برای تایید، هر سه بخش خلاصه باید دارای متن باشند.
              </p>
            )}
        </div>
      )}

      {actionError && (
        <p className='error' role='alert'>
          {actionError}
        </p>
      )}

      {summary && summary.status !== 'failed' && (
        <div className='summary-actions'>
          {summary.status !== 'pending' && (
            <button
              type='button'
              disabled={!approveEnabled || generating || submitting !== null}
              onClick={() => void handleApprove()}
            >
              {submitting === 'approve' ? 'در حال تایید…' : 'تایید خلاصه'}
            </button>
          )}
          <button
            type='button'
            className='danger'
            disabled={!rejectEnabled || generating || submitting !== null}
            onClick={() => void handleReject()}
          >
            {submitting === 'reject' ? 'در حال رد…' : 'رد خلاصه'}
          </button>
        </div>
      )}
    </section>
  )
}
