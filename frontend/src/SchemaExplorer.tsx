import { useState } from 'react'
import {
  ChevronDown, ChevronRight, Database, Hash, KeyRound, Link2, LockKeyhole, PanelLeftClose,
  Search, Table2, Type, X,
} from 'lucide-react'
import type { Remote } from './api'
import type { Table } from './contracts'

function TableDetails({ table, expanded }: { table: Table; expanded: boolean }) {
  const [open, setOpen] = useState(expanded)
  return (
    <li>
      <button type="button" className={'schema-row ' + (open ? 'active' : '')}
        aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
        <Table2 size={16} />
        <span className="min-w-0 flex-1 break-words text-left">{table.name}</span>
        <span className="text-xs font-normal tabular-nums text-slate-500">{table.columns.length}</span>
      </button>
      {open && <ul className="ml-4 my-1 border-l border-slate-200 pl-4">
        {table.columns.map(column => {
          const pk = table.primary_key.includes(column.name)
          const links = table.foreign_keys.filter(key => key.column === column.name)
          const Icon = /text|char|clob/i.test(column.type) ? Type : Hash
          return (
            <li key={column.name} className="py-2 pr-2 text-[13px] text-slate-600">
              <div className="flex items-center gap-2">
                {pk && <KeyRound size={14} className="text-amber-600" aria-label="Primary key" />}
                {links.length > 0 && <Link2 size={14} className="text-blue-600" aria-label="Foreign key" />}
                {!pk && !links.length && <Icon size={14} className="text-slate-400" />}
                <span className="min-w-0 flex-1 break-words">{column.name}</span>
                <span className="text-[11px] font-medium text-slate-500">{column.type || '—'}</span>
              </div>
              {links.map(fk => <div className="ml-5 mt-1 break-words text-xs text-blue-700" key={fk.referenced_table + fk.referenced_column}>
                → {fk.referenced_table}.{fk.referenced_column}
              </div>)}
              {column.generated && <span className="ml-5 text-xs text-slate-500">Generated</span>}
            </li>
          )
        })}
      </ul>}
    </li>
  )
}

interface SchemaProps {
  schema?: Remote<{ tables: Table[] }>
  close: () => void
  retry: () => void
}

export function SchemaExplorer({ schema, close, retry }: SchemaProps) {
  const [term, setTerm] = useState('')
  const search = term.trim().toLowerCase()
  const tables = schema?.data?.tables ?? []
  const visible = tables.filter(table => table.name.toLowerCase().includes(search)
    || table.columns.some(column => column.name.toLowerCase().includes(search)))
  const widest = tables.toSorted((a, b) => b.columns.length - a.columns.length)[0]
  return (
    <div className="flex h-full flex-col bg-white">
      <div className="flex items-center gap-2 px-5 pb-5 pt-6">
        <Database size={18} className="text-slate-500" />
        <h2 className="flex-1 text-[15px] font-semibold">Database schema</h2>
        <button className="icon-button" aria-label="Close schema" onClick={close}>
          <PanelLeftClose className="hidden md:block" size={17} />
          <X className="md:hidden" size={18} />
        </button>
      </div>
      {!schema ? <p className="px-5 text-slate-600" role="status">Loading tables…</p>
        : schema.error ? <div className="px-5 text-sm text-slate-600" role="alert">
          <p className="mb-2 font-semibold text-slate-900">Schema unavailable</p>
          <p>{schema.error.message}</p>
          <button className="link mt-3" onClick={retry}>Retry connection</button>
        </div>
        : <>
          <label className="mx-5 flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 focus-within:ring-2 focus-within:ring-blue-500">
            <Search size={15} className="text-slate-500" />
            <input type="search" className="w-full min-w-0 bg-transparent py-2 text-[13px] outline-none"
              value={term} onChange={event => setTerm(event.target.value)} aria-label="Search tables and columns"
              placeholder="Search tables and columns" />
          </label>
          <div className="mb-2 mt-6 flex items-center gap-2 px-5 text-[11px] font-semibold uppercase tracking-widest text-slate-500">
            Tables <span className="rounded bg-slate-100 px-1.5 py-0.5 tracking-normal">{visible.length}</span>
          </div>
          <ul className="min-h-0 flex-1 space-y-1 overflow-y-auto px-3 pb-4">
            {visible.map(table => <TableDetails key={table.name + Boolean(search)} table={table}
              expanded={!!search || table === widest} />)}
            {!visible.length && <li className="p-2 text-slate-500">{search ? 'No matching tables or columns.' : 'No tables available.'}</li>}
          </ul>
        </>}
      <div className="mt-auto border-t border-slate-200 px-5 py-4 text-xs text-slate-600">
        <div className="flex items-center gap-2"><LockKeyhole size={14} /> Read-only SQLite access</div>
      </div>
    </div>
  )
}
