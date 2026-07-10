import React, { useState } from 'react'
import { api } from '../services/api.js'

export default function Login({ onSuccess }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const { token } = await api.login(password)
      localStorage.setItem('ed_token', token)
      onSuccess()
    } catch (err) {
      setError('Incorrect password. Try again.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center px-4">
      <div className="w-full max-w-sm">
        <div className="flex flex-col items-center mb-8">
          <div className="w-12 h-12 rounded-full bg-gradient-to-br from-signal-coin to-signal-coin2 flex items-center justify-center coin-pulse mb-4">
            <span className="text-vault-950 font-display font-bold">ED</span>
          </div>
          <h1 className="font-display font-semibold text-xl text-slate-100">Earn Daily Control Panel</h1>
          <p className="text-xs text-slate-500 font-mono mt-1">Earn today, secure tomorrow</p>
        </div>

        <form onSubmit={handleSubmit} className="bg-vault-900 border border-vault-border rounded-xl p-6 space-y-4">
          <div>
            <label className="block text-xs font-medium text-slate-400 mb-1.5">Admin password</label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full bg-vault-800 border border-vault-border rounded-lg px-3 py-2.5 text-sm text-slate-100 focus:outline-none focus:ring-2 focus:ring-signal-coin/40 focus:border-signal-coin/50"
              placeholder="••••••••••••"
              autoFocus
            />
          </div>
          {error && <p className="text-xs text-signal-red">{error}</p>}
          <button
            type="submit"
            disabled={loading}
            className="w-full bg-signal-coin hover:bg-signal-coin2 disabled:opacity-50 text-vault-950 font-medium text-sm py-2.5 rounded-lg transition-colors"
          >
            {loading ? 'Verifying…' : 'Enter control panel'}
          </button>
        </form>
        <p className="text-center text-[11px] text-slate-600 mt-4">
          Set via <span className="font-mono text-slate-500">ADMIN_PASSWORD</span> in your .env file
        </p>
      </div>
    </div>
  )
}
