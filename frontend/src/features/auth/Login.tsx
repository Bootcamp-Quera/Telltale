import { FormEvent, useState } from 'react'
import { api, tokenKey } from '../../lib/api'
type Props = { onLogin: () => Promise<void>; error: string }
export default function Login({ onLogin, error }: Props) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(error)
  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setMessage('')
    try {
      const result = await api<{ access_token: string }>('/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username, password }),
      })
      localStorage.setItem(tokenKey, result.access_token)
      await onLogin()
    } catch (e) {
      setMessage(e instanceof Error ? e.message : 'ورود انجام نشد')
    } finally {
      setBusy(false)
    }
  }
  return (
    <main className='login-wrap'>
      <form className='login-card' onSubmit={submit}>
        <div className='brand large'>
          telltale<span>●</span>
        </div>
        <h1>خوش آمدید</h1>
        <p>برای ادامه وارد حساب کاربری شوید.</p>
        <label>
          نام کاربری
          <input
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            required
            autoComplete='username'
          />
        </label>
        <label>
          رمز عبور
          <input
            type='password'
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            autoComplete='current-password'
          />
        </label>
        {message && <p className='error'>{message}</p>}
        <button disabled={busy}>{busy ? 'در حال ورود…' : 'ورود'}</button>
      </form>
    </main>
  )
}
