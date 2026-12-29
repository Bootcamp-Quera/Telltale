const base = import.meta.env.VITE_API_BASE_URL ?? ''
export const tokenKey = 'telltale.token'
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = localStorage.getItem(tokenKey)
  const headers = new Headers(init.headers)
  headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(`${base}/api${path}`, { ...init, headers })
  if (response.status === 401) {
    window.dispatchEvent(new Event('telltale:unauthorized'))
    throw new Error('نشست شما منقضی شده است. دوباره وارد شوید.')
  }
  if (!response.ok) {
    const data = (await response
      .json()
      .catch(() => ({ message: 'خطای نامشخص' }))) as { message?: string }
    throw new Error(data.message ?? 'درخواست انجام نشد')
  }
  return response.json() as Promise<T>
}
export function draftKey(
  userId: number,
  caseId: number,
  kind: 'reply' | 'note',
) {
  return `telltale.draft.${userId}.${caseId}.${kind}`
}
export async function consumeSSE(
  path: string,
  body: unknown,
  onToken: (text: string) => void,
  onState: (state: string) => void,
  signal?: AbortSignal,
) {
  const token = localStorage.getItem(tokenKey)
  const response = await fetch(`${base}/api${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token ?? ''}`,
    },
    body: JSON.stringify(body),
    signal,
  })
  if (!response.ok || !response.body)
    throw new Error('ارتباط با دستیار برقرار نشد')
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const blocks = buffer.split('\n\n')
    buffer = blocks.pop() ?? ''
    for (const block of blocks) {
      const event = block.match(/^event: (.+)$/m)?.[1] ?? 'message'
      const dataText = block.match(/^data: (.+)$/m)?.[1]
      if (!dataText) continue
      const data = JSON.parse(dataText) as { text?: string; message?: string }
      if (event === 'token' && data.text) onToken(data.text)
      else if (event === 'error') throw new Error(data.message ?? 'خطای دستیار')
      else onState(event)
    }
  }
}
