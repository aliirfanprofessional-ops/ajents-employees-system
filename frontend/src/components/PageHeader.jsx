import React from 'react'

export default function PageHeader({ title, subtitle, right }) {
  return (
    <div className="flex items-start justify-between px-8 py-6 border-b border-vault-border">
      <div>
        <h1 className="font-display font-semibold text-xl text-slate-100">{title}</h1>
        {subtitle && <p className="text-sm text-slate-500 mt-1">{subtitle}</p>}
      </div>
      {right}
    </div>
  )
}
