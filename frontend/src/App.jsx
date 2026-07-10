import React, { useState, useEffect } from 'react'
import { Routes, Route, NavLink, useNavigate, Navigate } from 'react-router-dom'
import Overview from './pages/Overview.jsx'
import Agents from './pages/Agents.jsx'
import KeyPool from './pages/KeyPool.jsx'
import Credentials from './pages/Credentials.jsx'
import Login from './pages/Login.jsx'

const NAV = [
  { to: '/', label: 'Overview', glyph: '◆', end: true },
  { to: '/agents', label: 'Agent Workspace', glyph: '▣' },
  { to: '/keys', label: '9-Key Pool', glyph: '⬡' },
  { to: '/credentials', label: 'Credentials', glyph: '⚿' },
]

export default function App() {
  const [authed, setAuthed] = useState(!!localStorage.getItem('ed_token'))
  const navigate = useNavigate()

  useEffect(() => {
    if (!authed) navigate('/login')
  }, [])

  function handleLoginSuccess() {
    setAuthed(true)
    navigate('/')
  }

  function handleLogout() {
    localStorage.removeItem('ed_token')
    setAuthed(false)
    navigate('/login')
  }

  return (
    <div className="min-h-screen bg-vault-950 grid-glow">
      <Routes>
        <Route path="/login" element={<Login onSuccess={handleLoginSuccess} />} />
        <Route
          path="/*"
          element={
            authed ? (
              <Shell onLogout={handleLogout}>
                <Routes>
                  <Route index element={<Overview />} />
                  <Route path="agents" element={<Agents />} />
                  <Route path="keys" element={<KeyPool />} />
                  <Route path="credentials" element={<Credentials />} />
                </Routes>
              </Shell>
            ) : (
              <Navigate to="/login" replace />
            )
          }
        />
      </Routes>
    </div>
  )
}

function Shell({ children, onLogout }) {
  return (
    <div className="flex min-h-screen">
      <aside className="w-64 shrink-0 border-r border-vault-border bg-vault-900/60 backdrop-blur-sm flex flex-col">
        <div className="px-6 py-6 border-b border-vault-border">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-full bg-gradient-to-br from-signal-coin to-signal-coin2 flex items-center justify-center coin-pulse">
              <span className="text-vault-950 font-display font-bold text-sm">ED</span>
            </div>
            <div>
              <div className="font-display font-semibold text-slate-100 text-sm leading-tight">Earn Daily</div>
              <div className="text-[10px] text-slate-500 tracking-wide uppercase">Employee Ecosystem</div>
            </div>
          </div>
          <div className="mt-3 text-[11px] text-slate-500 font-mono italic">"Earn today, secure tomorrow"</div>
        </div>

        <nav className="flex-1 px-3 py-4 space-y-1">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm transition-colors ${
                  isActive
                    ? 'bg-signal-coin/10 text-signal-coin border border-signal-coin/30'
                    : 'text-slate-400 hover:text-slate-200 hover:bg-vault-800 border border-transparent'
                }`
              }
            >
              <span className="text-base leading-none">{item.glyph}</span>
              <span className="font-medium">{item.label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="px-3 py-4 border-t border-vault-border">
          <button
            onClick={onLogout}
            className="w-full text-left px-3 py-2 rounded-lg text-sm text-slate-500 hover:text-signal-red hover:bg-vault-800 transition-colors"
          >
            Sign out
          </button>
        </div>
      </aside>

      <main className="flex-1 overflow-y-auto">{children}</main>
    </div>
  )
}
