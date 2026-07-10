import React, { useEffect, useRef, useState } from 'react'
import { api } from '../services/api.js'

const LEVEL_COLOR = {
  info: 'text-slate-400',
  warn: 'text-signal-amber',
  error: 'text-signal-red',
}

const AGENT_COLOR = {
  'Research Agent': 'text-signal-ice',
  'GEO/AEO Agent': 'text-signal-mint',
  'Backlink Agent': 'text-signal-coin',
  'Content Agent': 'text-signal-ice',
  'Publisher Bot': 'text-signal-mint',
  'Social Media Agent': 'text-signal-coin',
  'Finance Agent': 'text-signal-amber',
}

export default function LiveLogs({ maxHeight = '520px' }) {
  const [events, setEvents] = useState([])
  const [connected, setConnected] = useState(false)
  const scrollRef = useRef(null)

  useEffect(() => {
    let ws
    let retryTimer
    function connect() {
      try {
        ws = new WebSocket(api.wsUrl())
        ws.onopen = () => setConnected(true)
        ws.onclose = () => {
          setConnected(false)
          retryTimer = setTimeout(connect, 3000)
        }
        ws.onerror = () => ws.close()
        ws.onmessage = (msg) => {
          const evt = JSON.parse(msg.data)
          setEvents((prev) => [...prev.slice(-199), evt])
        }
      } catch {
        retryTimer = setTimeout(connect, 3000)
      }
    }
    connect()
    return () => {
      clearTimeout(retryTimer)
      ws && ws.close()
    }
  }, [])

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight
  }, [events])

  return (
    <div className="bg-vault-900 border border-vault-border rounded-xl overflow-hidden flex flex-col">
      <div className="flex items-center justify-between px-4 py-3 border-b border-vault-border">
        <span className="text-xs font-medium text-slate-300 uppercase tracking-wide">Live agent logs</span>
        <div className="flex items-center gap-1.5">
          <span className={`status-dot w-1.5 h-1.5 rounded-full ${connected ? 'bg-signal-mint text-signal-mint' : 'bg-signal-red text-signal-red'}`} />
          <span className="text-[11px] text-slate-500">{connected ? 'Streaming' : 'Reconnecting…'}</span>
        </div>
      </div>
      <div ref={scrollRef} className="overflow-y-auto p-4 space-y-1.5 font-mono text-[12.5px]" style={{ maxHeight }}>
        {events.length === 0 && (
          <p className="text-slate-600 italic">Waiting for agent activity…</p>
        )}
        {events.map((evt, i) => (
          <div key={i} className="log-line flex gap-2 leading-relaxed">
            <span className="text-slate-600 shrink-0">{new Date(evt.timestamp).toLocaleTimeString()}</span>
            <span className={`shrink-0 ${AGENT_COLOR[evt.agent] || 'text-slate-300'}`}>[{evt.agent}]</span>
            <span className={LEVEL_COLOR[evt.level] || 'text-slate-400'}>{evt.action}</span>
            {evt.detail && <span className="text-slate-500 truncate">— {evt.detail}</span>}
          </div>
        ))}
      </div>
    </div>
  )
}
