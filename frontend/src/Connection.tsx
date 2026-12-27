import { RefreshCw } from 'lucide-react'
import type { useConnection } from './useConnection'

function Indicator({ label, ok }: { label: string; ok?: boolean }) {
  return <span className="inline-flex items-center gap-2 whitespace-nowrap">
    <span className={'dot ' + (ok === undefined ? 'pending' : ok ? 'online' : 'offline')} />
    {label}
  </span>
}

export function Header({ connection, refresh }: ReturnType<typeof useConnection>) {
  const ready = connection?.ready.data
  const deps = ready?.dependencies
  const model = deps?.model === 'available'
  const backend = !!connection?.health.data
  const issue = connection?.health.error ?? connection?.ready.error ?? ready?.error
  return (
    <>
      <header className="topbar">
        <div className="flex items-center gap-2.5">
          <img src="/favicon.svg" width="34" height="34" alt="" />
          <span className="brand">Query Studio</span>
          <span className="ml-2 hidden border-l border-slate-200 pl-5 text-sm text-slate-500 lg:inline">Text to SQL</span>
        </div>
        <div className="statusline">
          <Indicator ok={connection && backend}
            label={!connection ? 'Checking API' : backend ? 'Backend online' : 'Backend offline'} />
          <Indicator ok={connection && model}
            label={!connection ? 'Checking model' : model ? 'Model ready' : deps?.model === 'missing' ? 'Model missing' : 'Model unavailable'} />
          <button type="button" className="icon-button" aria-label="Refresh connection and schema"
            title="Refresh connection and schema" disabled={!connection} onClick={refresh}>
            <RefreshCw size={16} className={!connection ? 'motion-safe:animate-spin' : ''} />
          </button>
        </div>
      </header>
      {issue && <div role="alert" className="connection-error">
        <strong>{!backend ? 'Backend unavailable.' : deps?.database === 'unavailable' ? 'Database unavailable.'
          : deps?.ollama === 'timeout' ? 'Model provider timed out.' : 'Connection issue.'}</strong>{' '}
        {issue.message}{' '}
        <button className="link" type="button" onClick={refresh}>Retry</button>
      </div>}
    </>
  )
}
