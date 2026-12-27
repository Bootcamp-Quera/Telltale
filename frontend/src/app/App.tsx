import { useEffect, useState } from 'react'
import { api, tokenKey } from '../lib/api'
import type { User } from '../lib/types'
import Login from '../features/auth/Login'
import Passenger from '../features/chat/Passenger'
import Panel from '../features/panel/Panel'

export default function App() {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(
    Boolean(localStorage.getItem(tokenKey)),
  )
  const [error, setError] = useState('')
  async function loadUser() {
    try {
      setUser(await api<User>('/auth/me'))
      setError('')
    } catch (e) {
      localStorage.removeItem(tokenKey)
      setUser(null)
      setError(e instanceof Error ? e.message : 'خطا')
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => {
    if (localStorage.getItem(tokenKey)) void loadUser()
    else setLoading(false)
    const handler = () => {
      localStorage.removeItem(tokenKey)
      setUser(null)
      setError('نشست شما منقضی شده است. دوباره وارد شوید.')
    }
    window.addEventListener('telltale:unauthorized', handler)
    return () => window.removeEventListener('telltale:unauthorized', handler)
  }, [])
  if (loading) return <main className='center'>در حال بارگذاری…</main>
  if (!user) return <Login onLogin={loadUser} error={error} />
  return (
    <div className='shell'>
      <header className='topbar'>
        <div className='brand'>
          telltale<span>●</span>
        </div>
        <div>
          {user.display_name}{' '}
          <small>{user.role === 'agent' ? 'کارشناس پشتیبانی' : 'مسافر'}</small>
        </div>
        <button
          className='ghost'
          onClick={() => {
            localStorage.removeItem(tokenKey)
            setUser(null)
          }}
        >
          خروج
        </button>
      </header>
      {user.role === 'agent' ? (
        <Panel user={user} />
      ) : (
        <Passenger user={user} />
      )}
    </div>
  )
}
