import React from 'react'
import PageHeader from '../components/PageHeader.jsx'
import KeyPoolGrid from '../components/KeyPoolGrid.jsx'

export default function KeyPool() {
  return (
    <div>
      <PageHeader
        title="9-Key Failover Pool"
        subtitle="OpenAI → Gemini → Groq rotation. Auto-recovers from rate limits, never crashes an agent loop."
      />
      <div className="p-8 max-w-3xl">
        <KeyPoolGrid pollMs={4000} />
        <div className="mt-6 bg-vault-900 border border-vault-border rounded-xl p-5 text-xs text-slate-400 leading-relaxed">
          <h4 className="font-display font-semibold text-slate-200 text-sm mb-2">How rotation works</h4>
          <p>
            Every LLM call tries OpenAI keys 1→3, then Gemini 1→3, then Groq 1→3. A rate-limit or
            5xx error puts that key into cooldown (exponential backoff, capped at 15 minutes) and
            moves to the next key automatically. An invalid/auth error marks a key "Exhausted" until
            you replace it on the Credentials page. If all 9 keys are unavailable, the call fails
            loudly instead of crashing the background loop — the agent logs the failure and retries
            on its next scheduled cycle.
          </p>
        </div>
      </div>
    </div>
  )
}
