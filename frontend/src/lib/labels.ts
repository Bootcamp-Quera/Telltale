import type { Case } from './types'

export const itemTypeLabels: Record<string, string> = {
  headphones: 'هدفون',
  phone: 'موبایل',
  bag: 'کیف',
  wallet: 'کیف پول',
  keys: 'کلید',
  clothing: 'لباس',
  other: 'سایر',
}

export const caseStatusLabels: Record<Case['status'], string> = {
  assistant: 'گفت‌وگو با دستیار',
  waiting_agent: 'در انتظار کارشناس',
  in_progress: 'در حال پیگیری',
  closed: 'بسته‌شده',
}
