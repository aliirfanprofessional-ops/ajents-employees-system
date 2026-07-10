import React from 'react'
import PageHeader from '../components/PageHeader.jsx'
import LiveLogs from '../components/LiveLogs.jsx'
import KeyPoolGrid from '../components/KeyPoolGrid.jsx'

const AGENTS = [
  { name: 'Research Agent', role: 'SEO keyword discovery', glyph: '◈' },
  { name: 'GEO/AEO Agent', role: 'AI-citation schema', glyph: '◇' },
  { name: 'Backlink Agent', role: 'Outreach & authority', glyph: '⬡' },
  { name: 'Content Agent', role: 'Article generation', glyph: '✎' },
  { name: 'Publisher Bot', role: 'CMS publishing', glyph: '⇪' },
  { name: 'Social Media Agent', role: 'Pinterest / X / FB', glyph: '◐' },
  { name: 'Finance Agent', role: 'Sheets, PDF, payouts', glyph: '⌘' },
]

export default function Overview() {
  return (
    <div>
      <PageHeader
        title="Mission Control"
        subtitle="Live status across the AI employee ecosystem for Earn Daily"
      />
      <div className="p-8 grid grid-cols-1 xl:grid-cols-3 gap-6">
        <div className="xl:col-span-2 space-y-6">
          <div className="bg-vault-900 border border-vault-border rounded-xl p-5">
            <h3 className="font-display font-semibold text-sm text-slate-200 mb-4">Active workforce</h3>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
              {AGENTS.map((a) => (
                <div key={a.name} className="border border-vault-border rounded-lg p-3 bg-vault-800/50">
                  <div className="flex items-center gap-2 mb-1">
                    <span className="text-signal-coin text-sm">{a.glyph}</span>
                    <span className="status-dot w-1.5 h-1.5 rounded-full bg-signal-mint text-signal-mint" />
                  </div>
                  <div className="text-xs font-medium text-slate-200 leading-tight">{a.name}</div>
                  <div className="text-[10px] text-slate-500 mt-0.5">{a.role}</div>
                </div>
              ))}
            </div>
          </div>
          <LiveLogs maxHeight="420px" />
        </div>
        <div>
          <KeyPoolGrid />
        </div>
      </div>
    </div>
  )
}
