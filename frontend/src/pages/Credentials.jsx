import React, { useEffect, useState } from 'react'
import PageHeader from '../components/PageHeader.jsx'
import { api } from '../services/api.js'

const SECTIONS = [
  {
    title: 'LLM failover pool (9 keys)',
    description: 'OpenAI, Gemini, and Groq — 3 keys each. Powers every agent.',
    entries: [
      { provider: 'openai', slot: 1, label: 'OpenAI — Key 1' },
      { provider: 'openai', slot: 2, label: 'OpenAI — Key 2' },
      { provider: 'openai', slot: 3, label: 'OpenAI — Key 3' },
      { provider: 'gemini', slot: 1, label: 'Gemini — Key 1' },
      { provider: 'gemini', slot: 2, label: 'Gemini — Key 2' },
      { provider: 'gemini', slot: 3, label: 'Gemini — Key 3' },
      { provider: 'groq', slot: 1, label: 'Groq — Key 1' },
      { provider: 'groq', slot: 2, label: 'Groq — Key 2' },
      { provider: 'groq', slot: 3, label: 'Groq — Key 3' },
    ],
  },
  {
    title: 'Google Sheets',
    description: 'Paste the full service-account JSON (used for finance bookkeeping).',
    entries: [{ provider: 'google_sheets', slot: 1, label: 'Service account JSON', textarea: true }],
  },
  {
    title: 'Voiceover API',
    description: 'ElevenLabs-compatible key for withdrawal audio confirmations.',
    entries: [{ provider: 'voiceover', slot: 1, label: 'Voiceover API key' }],
  },
  {
    title: 'Website REST API',
    description: 'Bearer token for the CMS (e.g. WordPress application password) used by Publisher Bot.',
    entries: [{ provider: 'web_rest', slot: 1, label: 'CMS bearer token' }],
  },
  {
    title: 'Social platforms',
    description: 'Used by the n8n scheduler workflow to post on your behalf.',
    entries: [
      { provider: 'social_pinterest', slot: 1, label: 'Pinterest access token' },
      { provider: 'social_twitter', slot: 1, label: 'X (Twitter) bearer token' },
      { provider: 'social_facebook', slot: 1, label: 'Facebook page access token' },
    ],
  },
  {
    title: 'Email delivery',
    description: 'Used by n8n to send invoices and confirmations.',
    entries: [{ provider: 'email', slot: 1, label: 'SMTP / email provider API key' }],
  },
]

export default function Credentials() {
  const [existing, setExisting] = useState([])
  const [values, setValues] = useState({})
  const [saving, setSaving] = useState({})
  const [savedFlash, setSavedFlash] = useState({})

  async function load() {
    try {
      const { keys } = await api.getCredentials()
      setExisting(keys)
    } catch (e) {
      // silent — status shown per-field as "not configured"
    }
  }

  useEffect(() => {
    load()
  }, [])

  function keyFor(provider, slot) {
    return `${provider}:${slot}`
  }

  function findExisting(provider, slot) {
    return existing.find((k) => k.provider === provider && k.slot === slot)
  }

  async function handleSave(provider, slot, label) {
    const k = keyFor(provider, slot)
    const value = values[k]
    if (!value) return
    setSaving((s) => ({ ...s, [k]: true }))
    try {
      await api.setCredential({ provider, slot, value, label })
      setValues((v) => ({ ...v, [k]: '' }))
      setSavedFlash((f) => ({ ...f, [k]: true }))
      setTimeout(() => setSavedFlash((f) => ({ ...f, [k]: false })), 2000)
      await load()
    } catch (e) {
      alert(`Failed to save: ${e.message}`)
    } finally {
      setSaving((s) => ({ ...s, [k]: false }))
    }
  }

  async function handleDelete(id) {
    if (!confirm('Remove this key? Agents using it will fall back to the next in the pool.')) return
    await api.deleteCredential(id)
    await load()
  }

  return (
    <div>
      <PageHeader
        title="Credentials Management"
        subtitle="Keys are encrypted at rest and never displayed in full once saved."
      />
      <div className="p-8 max-w-3xl space-y-8">
        {SECTIONS.map((section) => (
          <div key={section.title} className="bg-vault-900 border border-vault-border rounded-xl p-5">
            <h3 className="font-display font-semibold text-sm text-slate-200">{section.title}</h3>
            <p className="text-[11px] text-slate-500 mt-0.5 mb-4">{section.description}</p>
            <div className="space-y-3">
              {section.entries.map((entry) => {
                const k = keyFor(entry.provider, entry.slot)
                const existingRec = findExisting(entry.provider, entry.slot)
                const InputTag = entry.textarea ? 'textarea' : 'input'
                return (
                  <div key={k} className="border border-vault-border rounded-lg p-3 bg-vault-800/40">
                    <div className="flex items-center justify-between mb-2">
                      <label className="text-xs font-medium text-slate-300">{entry.label}</label>
                      {existingRec ? (
                        <div className="flex items-center gap-2">
                          <span className="text-[10px] font-mono text-signal-mint bg-signal-mint/10 border border-signal-mint/30 px-2 py-0.5 rounded">
                            {existingRec.masked_value}
                          </span>
                          <button
                            onClick={() => handleDelete(existingRec.id)}
                            className="text-[10px] text-signal-red hover:underline"
                          >
                            Remove
                          </button>
                        </div>
                      ) : (
                        <span className="text-[10px] text-slate-600">Not configured</span>
                      )}
                    </div>
                    <div className="flex gap-2">
                      <InputTag
                        type={entry.textarea ? undefined : 'password'}
                        rows={entry.textarea ? 3 : undefined}
                        value={values[k] || ''}
                        onChange={(e) => setValues((v) => ({ ...v, [k]: e.target.value }))}
                        placeholder={existingRec ? 'Enter a new value to replace it' : 'Paste key here'}
                        className="flex-1 bg-vault-950 border border-vault-border rounded-lg px-3 py-2 text-xs text-slate-200 font-mono focus:outline-none focus:ring-2 focus:ring-signal-coin/40 focus:border-signal-coin/50"
                      />
                      <button
                        onClick={() => handleSave(entry.provider, entry.slot, entry.label)}
                        disabled={saving[k] || !values[k]}
                        className="shrink-0 bg-signal-coin hover:bg-signal-coin2 disabled:opacity-40 text-vault-950 text-xs font-medium px-4 rounded-lg transition-colors"
                      >
                        {savedFlash[k] ? 'Saved ✓' : saving[k] ? 'Saving…' : 'Save'}
                      </button>
                    </div>
                  </div>
                )
              })}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
