import { useCallback, useEffect, useRef, useState } from 'react'
import {
  api,
  ApiError,
  clearToken,
  errorText,
  getToken,
  setToken,
  tokenKey,
  unauthorizedEvent,
} from '../../lib/api'
import type { User } from '../../lib/types'

type Options = {
  /** Called when a different account signs in after a session has expired. */
  onAccountChange: () => void
}

export function useSession({ onAccountChange }: Options) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(() => getToken() !== null)
  // Why the user is back on the login page, such as an expired session.
  const [notice, setNotice] = useState('')
  // The server could not be reached, so the token may still be valid.
  const [loadError, setLoadError] = useState('')
  const lastUserId = useRef<number | null>(null)

  const loadUser = useCallback(async () => {
    const token = getToken()
    if (!token) {
      setUser(null)
      setLoadError('')
      setLoading(false)
      return
    }
    setLoading(true)
    setLoadError('')
    try {
      const loaded = await api<User>('/auth/me')
      // Another tab may have changed the account while this was loading.
      if (getToken() !== token) return
      if (lastUserId.current !== null && lastUserId.current !== loaded.id) {
        onAccountChange()
      }
      lastUserId.current = loaded.id
      setNotice('')
      setUser(loaded)
    } catch (error) {
      if (getToken() !== token) return
      if (!(error instanceof ApiError && error.status === 401)) {
        setLoadError(errorText(error))
      }
    }
    setLoading(false)
  }, [onAccountChange])

  useEffect(() => {
    void loadUser()
    const onUnauthorized = () => {
      clearToken()
      setUser(null)
      setLoading(false)
      setNotice('نشست شما منقضی شده است. دوباره وارد شوید.')
    }
    // Tabs share one token, so follow a login or logout made in another tab.
    const onStorage = (event: StorageEvent) => {
      if (event.key === tokenKey || event.key === null) void loadUser()
    }
    window.addEventListener(unauthorizedEvent, onUnauthorized)
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener(unauthorizedEvent, onUnauthorized)
      window.removeEventListener('storage', onStorage)
    }
  }, [loadUser])

  async function login(username: string, password: string) {
    const result = await api<{ access_token: string }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    })
    setToken(result.access_token)
    await loadUser()
  }

  function logout() {
    clearToken()
    lastUserId.current = null
    setNotice('')
    setLoadError('')
    setUser(null)
  }

  return { user, loading, notice, loadError, login, logout, retry: loadUser }
}
