const base = import.meta.env.VITE_API_BASE_URL ?? ''
export const tokenKey = 'telltale.token'
export const unauthorizedEvent = 'telltale:unauthorized'

export const getToken = () => localStorage.getItem(tokenKey)
export const setToken = (token: string) => localStorage.setItem(tokenKey, token)
export const clearToken = () => localStorage.removeItem(tokenKey)

export class ApiError extends Error {
  constructor(
    /** 0 when no response arrived, so the result of the request is unknown. */
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message)
  }
}

// The backend's messages are for developers. Users see these instead.
const messages: Record<string, string> = {
  invalid_credentials: 'نام کاربری یا رمز عبور اشتباه است.',
  token_expired: 'نشست شما منقضی شده است. دوباره وارد شوید.',
  unauthorized: 'برای ادامه دوباره وارد شوید.',
  forbidden: 'اجازهٔ این کار را ندارید. ممکن است مسئول پرونده تغییر کرده باشد.',
  not_found: 'موردی که دنبالش هستید پیدا نشد.',
  conflict: 'وضعیت این مورد تغییر کرده است. آن را دوباره باز کنید.',
  item_merged:
    'این وسیله با وسیلهٔ دیگری یکی شده است. گزارش‌های هر دو کد را ببینید و دوباره تصمیم بگیرید.',
  both_items_reserved:
    'هر دو وسیله رزرو یا تحویل شده‌اند. اول کارشناس مسئول باید یکی از رزروها را لغو کند.',
  different_vehicles:
    'این گزارش‌ها برای دو خودروی متفاوت‌اند. اگر خودرو اشتباه ثبت شده، اول گزارش را اصلاح کنید.',
  validation_error: 'اطلاعات واردشده درست نیست. آن را بررسی کنید.',
  assistant_failed:
    'پاسخ دستیار کامل نشد. دوباره تلاش کنید یا کارشناس بخواهید.',
  network: 'پاسخی از سرور نرسید. اتصال خود را بررسی و دوباره تلاش کنید.',
}
const unknownError = 'خطایی در سرور رخ داد. دوباره تلاش کنید.'

export function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : unknownError
}

async function toApiError(response: Response, token: string | null) {
  const data = (await response.json().catch(() => null)) as {
    code?: string
  } | null
  const code = data?.code ?? 'unknown'
  // A wrong password is not an expired session, and a late answer to an old
  // session must not end the current one.
  if (
    response.status === 401 &&
    code !== 'invalid_credentials' &&
    token !== null &&
    token === getToken()
  ) {
    window.dispatchEvent(new Event(unauthorizedEvent))
  }
  return new ApiError(response.status, code, messages[code] ?? unknownError)
}

async function send(path: string, init: RequestInit, token: string | null) {
  const headers = new Headers(init.headers)
  headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', `Bearer ${token}`)
  let response: Response
  try {
    response = await fetch(`${base}/api${path}`, { ...init, headers })
  } catch (error) {
    if (init.signal?.aborted) throw error
    throw new ApiError(0, 'network', messages.network)
  }
  if (!response.ok) throw await toApiError(response, token)
  return response
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await send(path, init, getToken())
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export function draftKey(
  userId: number,
  caseId: number,
  kind: 'reply' | 'note',
) {
  return `telltale.draft.${userId}.${caseId}.${kind}`
}
/** The description of a report that has not been submitted yet. */
export function reportDraftKey(userId: number) {
  return `telltale.draft.${userId}.new`
}
/** Read server-sent events. One network chunk can hold part of an event or several. */
export async function readEvents(
  stream: ReadableStream<Uint8Array>,
  onEvent: (event: string, data: unknown) => void,
  /** Called for everything received, also when it is only a sign of life. */
  onActivity?: () => void,
) {
  const reader = stream.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    onActivity?.()
    buffer += decoder.decode(value, { stream: true })
    const blocks = buffer.split('\n\n')
    buffer = blocks.pop() ?? ''
    for (const block of blocks) {
      const event = block.match(/^event: (.+)$/m)?.[1] ?? 'message'
      const data = block.match(/^data: (.+)$/m)?.[1]
      if (data) onEvent(event, JSON.parse(data))
    }
  }
}
/** The live updates of the logged-in user. See liveUpdates.ts. */
export async function openEvents(signal: AbortSignal) {
  const response = await send('/events', { signal }, getToken())
  if (!response.body) throw new ApiError(0, 'network', messages.network)
  return response.body
}
export async function consumeSSE(
  path: string,
  body: unknown,
  onToken: (text: string) => void,
  onState: (state: string) => void,
  signal?: AbortSignal,
) {
  const response = await send(
    path,
    { method: 'POST', body: JSON.stringify(body), signal },
    getToken(),
  )
  if (!response.body) throw new Error('ارتباط با دستیار برقرار نشد')
  await readEvents(response.body, (event, payload) => {
    const data = payload as { text?: string }
    if (event === 'token' && data.text) onToken(data.text)
    else if (event === 'error')
      throw new ApiError(0, 'assistant_failed', messages.assistant_failed)
    else onState(event)
  })
}
