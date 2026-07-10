import React, { useState } from 'react'
import PageHeader from '../components/PageHeader.jsx'
import LiveLogs from '../components/LiveLogs.jsx'
import { api } from '../services/api.js'

function Field({ label, ...props }) {
  return (
    <div>
      <label className="block text-[11px] font-medium text-slate-500 mb-1">{label}</label>
      <input
        {...props}
        className="w-full bg-vault-800 border border-vault-border rounded-lg px-3 py-2 text-xs text-slate-200 focus:outline-none focus:ring-2 focus:ring-signal-coin/40 focus:border-signal-coin/50"
      />
    </div>
  )
}

function AgentCard({ title, description, children, onRun, running, result }) {
  return (
    <div className="bg-vault-900 border border-vault-border rounded-xl p-5">
      <div className="flex items-start justify-between mb-3">
        <div>
          <h3 className="font-display font-semibold text-sm text-slate-200">{title}</h3>
          <p className="text-[11px] text-slate-500 mt-0.5">{description}</p>
        </div>
        <button
          onClick={onRun}
          disabled={running}
          className="shrink-0 bg-signal-coin hover:bg-signal-coin2 disabled:opacity-50 text-vault-950 text-xs font-medium px-3 py-1.5 rounded-lg transition-colors"
        >
          {running ? 'Running…' : 'Run now'}
        </button>
      </div>
      <div className="space-y-2.5">{children}</div>
      {result && (
        <pre className="mt-3 bg-vault-950 border border-vault-border rounded-lg p-3 text-[10.5px] text-slate-400 overflow-x-auto max-h-40 overflow-y-auto">
          {typeof result === 'string' ? result : JSON.stringify(result, null, 2)}
        </pre>
      )}
    </div>
  )
}

export default function Agents() {
  const [running, setRunning] = useState({})
  const [results, setResults] = useState({})

  const [geoAeo, setGeoAeo] = useState({ topic: 'How to withdraw earnings via EasyPaisa', site_url: 'https://earndaily.example', logo_url: 'https://earndaily.example/logo.png' })
  const [backlink, setBacklink] = useState({ sitemaps: 'https://competitor.example/sitemap.xml' })
  const [content, setContent] = useState({ topic: 'Top 5 tips to maximize daily coin earnings', cms_base_url: 'https://earndaily.example', auto_publish: false })
  const [social, setSocial] = useState({ article_title: '', article_url: '', article_summary: '' })
  const [finance, setFinance] = useState({ spreadsheet_id: '', request_id: '', user_id: '', user_name: '', user_email: '', coins_redeemed: 1000, method: 'EasyPaisa' })

  async function run(key, fn) {
    setRunning((r) => ({ ...r, [key]: true }))
    try {
      const res = await fn()
      setResults((r) => ({ ...r, [key]: res }))
    } catch (e) {
      setResults((r) => ({ ...r, [key]: `Error: ${e.message}` }))
    } finally {
      setRunning((r) => ({ ...r, [key]: false }))
    }
  }

  return (
    <div>
      <PageHeader title="Agent Workspace" subtitle="Trigger any agent manually, or leave scheduling to n8n" />
      <div className="p-8 grid grid-cols-1 xl:grid-cols-2 gap-6">
        <div className="space-y-5">
          <AgentCard
            title="Research Agent"
            description="Discovers high-volume keywords via automated browser research"
            onRun={() => run('research', api.runResearch)}
            running={running.research}
            result={results.research}
          />

          <AgentCard
            title="GEO / AEO Specialist"
            description="Generates FAQ + Organization JSON-LD so AI engines cite Earn Daily"
            onRun={() => run('geoAeo', () => api.runGeoAeo(geoAeo))}
            running={running.geoAeo}
            result={results.geoAeo}
          >
            <Field label="Topic" value={geoAeo.topic} onChange={(e) => setGeoAeo({ ...geoAeo, topic: e.target.value })} />
            <Field label="Site URL" value={geoAeo.site_url} onChange={(e) => setGeoAeo({ ...geoAeo, site_url: e.target.value })} />
            <Field label="Logo URL" value={geoAeo.logo_url} onChange={(e) => setGeoAeo({ ...geoAeo, logo_url: e.target.value })} />
          </AgentCard>

          <AgentCard
            title="Backlink Agent"
            description="Scrapes competitor sitemaps and drafts outreach emails"
            onRun={() => run('backlink', () => api.runBacklink({ competitor_sitemaps: backlink.sitemaps.split(',').map((s) => s.trim()).filter(Boolean) }))}
            running={running.backlink}
            result={results.backlink}
          >
            <Field label="Competitor sitemap URLs (comma-separated)" value={backlink.sitemaps} onChange={(e) => setBacklink({ sitemaps: e.target.value })} />
          </AgentCard>
        </div>

        <div className="space-y-5">
          <AgentCard
            title="Content Creator + Publisher"
            description="Writes an EEAT/AdSense-safe article and optionally publishes as draft"
            onRun={() => run('content', () => api.runContent(content))}
            running={running.content}
            result={results.content}
          >
            <Field label="Topic" value={content.topic} onChange={(e) => setContent({ ...content, topic: e.target.value })} />
            <Field label="CMS base URL" value={content.cms_base_url} onChange={(e) => setContent({ ...content, cms_base_url: e.target.value })} />
            <label className="flex items-center gap-2 text-[11px] text-slate-400">
              <input type="checkbox" checked={content.auto_publish} onChange={(e) => setContent({ ...content, auto_publish: e.target.checked })} />
              Auto-publish as draft to CMS
            </label>
          </AgentCard>

          <AgentCard
            title="Social Media Manager"
            description="Generates Pinterest / X / Facebook captions for new content"
            onRun={() => run('social', () => api.runSocial(social))}
            running={running.social}
            result={results.social}
          >
            <Field label="Article title" value={social.article_title} onChange={(e) => setSocial({ ...social, article_title: e.target.value })} />
            <Field label="Article URL" value={social.article_url} onChange={(e) => setSocial({ ...social, article_url: e.target.value })} />
            <Field label="Article summary" value={social.article_summary} onChange={(e) => setSocial({ ...social, article_summary: e.target.value })} />
          </AgentCard>

          <AgentCard
            title="Finance & Operations Manager"
            description="Logs withdrawal, generates PDF invoice + voiceover, dispatches email"
            onRun={() => run('finance', () => api.runFinance({ ...finance, coins_redeemed: Number(finance.coins_redeemed) }))}
            running={running.finance}
            result={results.finance}
          >
            <div className="grid grid-cols-2 gap-2">
              <Field label="Spreadsheet ID" value={finance.spreadsheet_id} onChange={(e) => setFinance({ ...finance, spreadsheet_id: e.target.value })} />
              <Field label="Request ID" value={finance.request_id} onChange={(e) => setFinance({ ...finance, request_id: e.target.value })} />
              <Field label="User ID" value={finance.user_id} onChange={(e) => setFinance({ ...finance, user_id: e.target.value })} />
              <Field label="User name" value={finance.user_name} onChange={(e) => setFinance({ ...finance, user_name: e.target.value })} />
              <Field label="User email" value={finance.user_email} onChange={(e) => setFinance({ ...finance, user_email: e.target.value })} />
              <Field label="Coins redeemed" type="number" value={finance.coins_redeemed} onChange={(e) => setFinance({ ...finance, coins_redeemed: e.target.value })} />
            </div>
            <div>
              <label className="block text-[11px] font-medium text-slate-500 mb-1">Payout method</label>
              <select
                value={finance.method}
                onChange={(e) => setFinance({ ...finance, method: e.target.value })}
                className="w-full bg-vault-800 border border-vault-border rounded-lg px-3 py-2 text-xs text-slate-200"
              >
                <option>EasyPaisa</option>
                <option>JazzCash</option>
                <option>SadaPay</option>
              </select>
            </div>
          </AgentCard>
        </div>
      </div>
      <div className="px-8 pb-8">
        <LiveLogs maxHeight="300px" />
      </div>
    </div>
  )
}
