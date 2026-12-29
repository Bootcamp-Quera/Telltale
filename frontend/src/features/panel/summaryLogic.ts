import type {
  Message,
  Summary,
  SummaryApprovePayload,
  SummaryStatus,
} from '../../lib/types'

export function emptySummaryDraft(): SummaryApprovePayload {
  return {
    item_details: '',
    unclear_points: '',
    suggested_question: '',
  }
}

export function summaryToDraft(summary: Summary): SummaryApprovePayload {
  return {
    item_details: summary.item_details ?? '',
    unclear_points: summary.unclear_points ?? '',
    suggested_question: summary.suggested_question ?? '',
  }
}

export function isSummaryOutdated(
  summary: Summary | null,
  messages: readonly Message[],
): boolean {
  if (!summary) return false
  if (summary.is_outdated) return true
  return messages.some(
    (m) =>
      (m.sender_type === 'passenger' || m.sender_type === 'agent') &&
      m.id > summary.last_message_id,
  )
}

export function hasValidSummaryDraft(draft: SummaryApprovePayload): boolean {
  return (
    draft.item_details.trim().length > 0 &&
    draft.unclear_points.trim().length > 0 &&
    draft.suggested_question.trim().length > 0
  )
}

export function canApproveSummary(
  summary: Summary | null,
  messages: readonly Message[],
  draft: SummaryApprovePayload,
  dirty: boolean,
): boolean {
  if (!summary) return false
  if (
    summary.status === 'pending' ||
    summary.status === 'rejected' ||
    summary.status === 'failed'
  ) {
    return false
  }
  if (summary.status === 'approved' && !dirty) return false
  if (isSummaryOutdated(summary, messages)) return false
  return hasValidSummaryDraft(draft)
}

export function canRejectSummary(summary: Summary | null): boolean {
  if (!summary) return false
  return summary.status !== 'rejected' && summary.status !== 'failed'
}

export const summaryStatusLabel: Record<SummaryStatus, string> = {
  pending: 'در حال تولید',
  ready: 'آماده بررسی',
  approved: 'تاییدشده',
  rejected: 'ردشده',
  failed: 'ناموفق',
}

export type SummaryViewState = {
  summary: Summary | null
  draft: SummaryApprovePayload
  dirty: boolean
}

export function resolveSummaryRefresh(
  current: SummaryViewState,
  incoming: Summary | null,
): SummaryViewState {
  if (incoming === null) {
    if (current.summary === null) {
      return {
        summary: null,
        draft: emptySummaryDraft(),
        dirty: false,
      }
    }
    return current
  }

  const existing = current.summary
  if (!existing) {
    if (current.dirty) {
      return {
        summary: incoming,
        draft: current.draft,
        dirty: true,
      }
    }
    return {
      summary: incoming,
      draft: summaryToDraft(incoming),
      dirty: false,
    }
  }

  if (incoming.id < existing.id) {
    return current
  }

  if (incoming.id === existing.id) {
    const keepApproved =
      existing.status === 'approved' && incoming.status !== 'approved'
    const mergedSummary: Summary = keepApproved
      ? {
          ...existing,
          is_outdated: existing.is_outdated || incoming.is_outdated,
          latest_message_id:
            incoming.latest_message_id ?? existing.latest_message_id,
        }
      : incoming

    if (current.dirty) {
      return {
        summary: mergedSummary,
        draft: current.draft,
        dirty: true,
      }
    }

    return {
      summary: mergedSummary,
      draft: keepApproved ? current.draft : summaryToDraft(mergedSummary),
      dirty: false,
    }
  }

  if (current.dirty || existing.status === 'approved') {
    const propagatedOutdated =
      existing.is_outdated ||
      incoming.is_outdated ||
      (incoming.latest_message_id !== null &&
        incoming.latest_message_id > existing.last_message_id)
    return {
      summary: {
        ...existing,
        is_outdated: propagatedOutdated,
        latest_message_id:
          incoming.latest_message_id ?? existing.latest_message_id,
      },
      draft: current.draft,
      dirty: current.dirty,
    }
  }

  return {
    summary: incoming,
    draft: summaryToDraft(incoming),
    dirty: false,
  }
}

export function resolveGeneratedSummary(
  current: SummaryViewState,
  generated: Summary,
  editedDuringGeneration: boolean,
): SummaryViewState {
  if (editedDuringGeneration) {
    if (!current.summary) return current
    const propagatedOutdated =
      current.summary.is_outdated ||
      generated.is_outdated ||
      (generated.latest_message_id !== null &&
        generated.latest_message_id > current.summary.last_message_id)
    return {
      summary: {
        ...current.summary,
        is_outdated: propagatedOutdated,
        latest_message_id:
          generated.latest_message_id ?? current.summary.latest_message_id,
      },
      draft: current.draft,
      dirty: current.dirty,
    }
  }

  if (generated.status === 'failed') {
    return {
      summary: generated,
      draft: emptySummaryDraft(),
      dirty: false,
    }
  }

  return {
    summary: generated,
    draft: summaryToDraft(generated),
    dirty: false,
  }
}
