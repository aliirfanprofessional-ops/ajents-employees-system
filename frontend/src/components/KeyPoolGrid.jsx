import React, { useEffect, useState } from 'react'
import { api } from '../services/api.js'

const STATUS_STYLE = {
  active: { color: 'text-signal-mint', bg: 'bg-signal-mint/10', border: 'border-signal-mint/30', label: 'Active' },
  rate_limited: { color: 'text-signal-amber', bg: 'bg-signal-amber/10', border: 'border-signal-amber/30', label: 'Rate-Limited' },
  exhausted: { color: 'text-signal-red', bg: 'bg-signal-red/10', border: 'border-signal-red/30', label: 'Exhausted' },
  disabled: { color: 'text-slate-500', bg: 'bg-vault-800', border: 'border-vault-border', label: 'Disabled' },
}

const PROVIDER_META = {
  openai: { label: 'OpenAI', color: 'text-signal-ice' },
  gemini: { label: 'Gemini', color: 'text-signal-mint' },
  groq: { label: 'Groq', color: 'text-signal-coin' },
}

export default function KeyPoolGrid({ pollMs = 5000 }) {
  const [keys, setKeys] = useState([])
  const [error, setError] = useState('')

  useEffect(() => {
    let timer
    async function load() {
      try {
        const { keys } = await api.getKeyStatus()
        setKeys(keys)
        setError('')
      } catch (e) {
        setError('Could not reach backend — is the API running?')
      }
      timer = setTimeout(load, pollMs)
    }
    load()
    return () => clearTimeout(timer)
  }, [pollMs])

  const providers = ['openai', 'gemini', 'groq']

  return (
    <div className="space-y-6">
      {error && (
        <div className="text-xs text-signal-red bg-signal-red/10 border border-signal-red/30 rounded-lg px-3 py-2">
          {error}
        </div>
      )}
      {providers.map((provider) => {
        const providerKeys = keys.filter((k) => k.provider === provider).sort((a, b) => a.slot - b.slot)
        const meta = PROVIDER_META[provider]
        const activeCount = providerKeys.filter((k) => k.status === 'active').length
        return (
          <div key={provider} className="bg-vault-900 border border-vault-border rounded-xl p-5">
            <div className="flex items-center justify-between mb-4">
              <h3 className={`font-display font-semibold text-sm ${meta.color}`}>{meta.label} pool</h3>
              <span className="text-[11px] text-slate-500 font-mono">{activeCount}/3 active</span>
            </div>
            <div className="grid grid-cols-3 gap-3">
              {[1, 2, 3].map((slot) => {
                const k = providerKeys.find((kk) => kk.slot === slot)
                const status = k ? k.status : 'disabled'
                const style = STATUS_STYLE[status] || STATUS_STYLE.disabled
                return (
                  <div key={slot} className={`rounded-lg border ${style.border} ${style.bg} p-3`}>
                    <div className="flex items-center justify-between mb-2">
                      <span className="text-[11px] font-mono text-slate-500">Key {slot}</span>
                      <span className={`status-dot w-1.5 h-1.5 rounded-full ${style.color.replace('text-', 'bg-')} ${style.color}`} />
                    </div>
                    <div className={`text-xs font-medium ${style.color}`}>{style.label}</div>
                    {k?.cooldown_until && status === 'rate_limited' && (
                      <div className="text-[10px] text-slate-500 mt-1">
                        until {new Date(k.cooldown_until).toLocaleTimeString()}
                      </div>
                    )}
                    {!k && <div className="text-[10px] text-slate-600 mt-1">Not configured</div>}
                  </div>
                )
              })}
            </div>
          </div>
        )
      })}
    </div>
  )
}
