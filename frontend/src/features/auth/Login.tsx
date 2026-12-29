import { FormEvent, useState } from 'react'
import { errorText } from '../../lib/api'

type Props = {
  onLogin: (username: string, password: string) => Promise<void>
  notice: string
}

export default function Login({ onLogin, notice }: Props) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await onLogin(username, password)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  const message = error || notice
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
            dir='ltr'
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
            dir='ltr'
            autoComplete='current-password'
          />
        </label>
        {message && (
          <p className='error' role='alert'>
            {message}
          </p>
        )}
        <button disabled={busy}>{busy ? 'در حال ورود…' : 'ورود'}</button>
      </form>
    </main>
  )
}
