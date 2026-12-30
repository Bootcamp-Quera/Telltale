import { useEffect, useRef } from 'react'

import { ApiError, openEvents, readEvents } from './api'

export type Change = {
  /** After connecting. Anything may have changed while there was no connection. */
  connected: boolean
  caseIds: Set<number>
  /** A found item, its reports or its reservation changed. Agents only. */
  items: boolean
}

// The server sends something at least every 10 seconds, so a longer silence means the
// connection is dead, for example after the computer slept.
const silenceLimit = 25_000
const longestWait = 5_000

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

const noChange = (): Change => ({
  connected: false,
  caseIds: new Set(),
  items: false,
})

/** Call onChange after every change on the server, reconnecting until stopped.
 *
 * Calls never overlap. Changes that arrive during one are combined into the next. */
export function listenForChanges(onChange: (change: Change) => unknown) {
  const stopped = new AbortController()
  let waiting: Change | null = null
  let running = false

  async function report(add: (change: Change) => void) {
    waiting ??= noChange()
    add(waiting)
    if (running) return
    running = true
    while (waiting && !stopped.signal.aborted) {
      const change: Change = waiting
      waiting = null
      // A failed refresh must not end the live connection.
      // A request that never ends must not hold back later changes either.
      try {
        await Promise.race([onChange(change), sleep(silenceLimit)])
      } catch {
        /* the next change tries again */
      }
    }
    running = false
  }

  async function connect() {
    const connection = new AbortController()
    const end = () => connection.abort()
    stopped.signal.addEventListener('abort', end)
    let silence = setTimeout(end, silenceLimit)
    try {
      const stream = await openEvents(connection.signal)
      failures = 0
      void report((change) => (change.connected = true))
      await readEvents(
        stream,
        (event, data) => {
          if (event === 'case_update') {
            const { case_id } = data as { case_id: number }
            void report((change) => change.caseIds.add(case_id))
          } else if (event === 'items_update') {
            void report((change) => (change.items = true))
          }
        },
        () => {
          clearTimeout(silence)
          silence = setTimeout(end, silenceLimit)
        },
      )
    } finally {
      clearTimeout(silence)
      stopped.signal.removeEventListener('abort', end)
    }
  }

  let failures = 0
  async function run() {
    while (!stopped.signal.aborted) {
      try {
        await connect()
      } catch (error) {
        // The session is over, and the login page is already on its way.
        if (error instanceof ApiError && error.status === 401) return
      }
      // Always wait, or a server that is down gets hundreds of requests per second.
      failures += 1
      await sleep(Math.min(failures * 1_000, longestWait))
    }
  }

  void run()
  return () => stopped.abort()
}

/** Listen while the component is on screen, always calling the latest onChange. */
export function useLiveUpdates(onChange: (change: Change) => unknown) {
  const latest = useRef(onChange)
  useEffect(() => {
    latest.current = onChange
  })
  useEffect(() => listenForChanges((change) => latest.current(change)), [])
}
