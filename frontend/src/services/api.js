const BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'

function authHeaders() {
  const token = localStorage.getItem('ed_token')
  return token ? { Authorization: `Bearer ${token}` } : {}
}

async function request(path, options = {}) {
  const res = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...authHeaders(),
      ...(options.headers || {}),
    },
  })
  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText)
    throw new Error(text || `Request failed: ${res.status}`)
  }
  return res.json()
}

export const api = {
  login: (password) =>
    request('/api/auth/login', { method: 'POST', body: JSON.stringify({ password }) }),

  getKeyStatus: () => request('/api/status/keys'),

  getCredentials: (provider) =>
    request(`/api/credentials${provider ? `?provider=${provider}` : ''}`),

  setCredential: (payload) =>
    request('/api/credentials', { method: 'POST', body: JSON.stringify(payload) }),

  deleteCredential: (id) =>
    request(`/api/credentials/${id}`, { method: 'DELETE' }),

  runResearch: () => request('/api/agents/research/run', { method: 'POST' }),

  runGeoAeo: (payload) =>
    request('/api/agents/geo-aeo/run', { method: 'POST', body: JSON.stringify(payload) }),

  runBacklink: (payload) =>
    request('/api/agents/backlink/run', { method: 'POST', body: JSON.stringify(payload) }),

  runContent: (payload) =>
    request('/api/agents/content/run', { method: 'POST', body: JSON.stringify(payload) }),

  runSocial: (payload) =>
    request('/api/agents/social/run', { method: 'POST', body: JSON.stringify(payload) }),

  runFinance: (payload) =>
    request('/api/agents/finance/process-withdrawal', { method: 'POST', body: JSON.stringify(payload) }),

  wsUrl: () => {
    const token = localStorage.getItem('ed_token') || ''
    return `${BASE_URL.replace('http', 'ws')}/ws/logs?token=${encodeURIComponent(token)}`
  },
}
