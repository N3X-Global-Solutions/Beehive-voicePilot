import { useState, type FormEvent } from 'react'
import { Icon } from '@/components/Icon'
import { api, type Me } from '@/lib/api'
import { AuthFrame, AuthHead } from '@/vp/auth/AuthFrame'
import s from '@/vp/auth/auth.module.css'
import { Button, Field, TextInput } from '@/vp/components'

const YEAR = new Date().getFullYear()

export function LoginPage({ onSignedIn }: { onSignedIn: (me: Me) => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      onSignedIn(await api.login(email.trim(), password))
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      setBusy(false)
    }
  }

  return (
    <AuthFrame
      brandBy="Voice agent platform"
      pitchTitle={['Voice agents that speak', "your customers' language."]}
      pitchText="Design, test and deploy phone agents in English and nine Indian languages, from one console."
      asideFoot={`© ${YEAR} N3X Global Solutions`}
    >
      <AuthHead title="Welcome back">Sign in to manage your voice agents, phone numbers and calls.</AuthHead>

      {error && (
        <div className={`${s.alert} ${s.alertErr}`} role="alert">
          <Icon name="alert" size={18} />
          <span>{error}</span>
        </div>
      )}

      <form className={s.form} onSubmit={submit} noValidate>
        <Field label="Email address" className={s.field}>
          <TextInput
            type="email"
            autoComplete="username"
            autoFocus
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@company.com"
            className={s.input}
          />
        </Field>
        <Field label="Password" className={s.field}>
          <div className={s.pw}>
            <TextInput
              type={show ? 'text' : 'password'}
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter your password"
              className={s.input}
            />
            <button type="button" className={s.show} onClick={() => setShow((v) => !v)} aria-label={show ? 'Hide password' : 'Show password'} aria-pressed={show}>
              {show ? 'Hide' : 'Show'}
            </button>
          </div>
        </Field>
        <Button
          type="submit"
          variant="primary"
          fullWidth
          className={s.btn}
          busy={busy}
          busyLabel="Signing in…"
          disabled={!email.trim() || !password}
        >
          Sign in
          <span className={s.btnArrow}>
            <Icon name="arrowRight" size={16} />
          </span>
        </Button>
      </form>

      <div className={s.note}>
        <Icon name="shield" size={18} />
        <span className={s.noteText}>Use the login your administrator gave you. Forgot your password? Ask them to reset it.</span>
      </div>
    </AuthFrame>
  )
}
