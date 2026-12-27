import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import {
  ChartColumn, Filter, LoaderCircle, PanelLeftOpen, Play, Plus, ShoppingBag, Sparkles, Users,
} from 'lucide-react'
import { api } from './api'
import { Header } from './Connection'
import { useConnection } from './useConnection'
import { SchemaExplorer } from './SchemaExplorer'
import { Output, type Run } from './Output'

const examples = [
  { name: 'First customers', icon: Users, question: 'List the id, name and country of the first three customers ordered by id.' },
  { name: 'Products over $400', icon: Filter, question: 'Show the names and prices of products priced above 400 dollars.' },
  { name: 'Orders by status', icon: ChartColumn, question: 'Show each order status and the number of orders in it, sorted by status.' },
  { name: 'Product category', icon: ShoppingBag, question: 'Show the product name and category name for the product named Laptop.' },
]

const desktop = window.matchMedia('(min-width: 768px)')
function onLayoutChange(notify: () => void) {
  desktop.addEventListener('change', notify)
  return () => desktop.removeEventListener('change', notify)
}

export default function App() {
  const { connection, refresh } = useConnection()
  const wide = useSyncExternalStore(onLayoutChange, () => desktop.matches)
  const [collapsed, setCollapsed] = useState(false)
  const drawer = useRef<HTMLDialogElement>(null)
  const [question, setQuestion] = useState('')
  const [run, setRun] = useState<Run>({ state: 'idle' })
  const input = useRef<HTMLTextAreaElement>(null)
  const active = useRef<AbortController | null>(null)
  const busy = run.state === 'loading'
  const ready = connection?.ready.data?.status === 'ready' && !!connection.health.data
  const schema = { schema: connection?.schema, retry: refresh }

  useEffect(() => () => active.current?.abort(), [])

  function edit() {
    input.current?.focus()
    input.current?.setSelectionRange(question.length, question.length)
  }

  function startDraft(value: string) {
    const previous = active.current
    active.current = null
    previous?.abort()
    setRun({ state: previous ? 'stopped' : 'idle' })
    setQuestion(value)
    input.current?.focus()
  }

  async function submit() {
    const submitted = question.trim()
    if (active.current || !submitted || !ready) return
    const controller = new AbortController()
    active.current = controller
    setQuestion(submitted)
    setRun({ state: 'loading' })
    const result = await api.query(submitted, controller.signal)
    // A reset, unmount or subsequent run invalidates this response, even if
    // the fetch implementation completed despite our abort.
    if (controller !== active.current || controller.signal.aborted) return
    active.current = null
    setRun(result.error
      ? { state: 'failed', problem: result.error }
      : { state: 'success', answer: result.data })
  }

  return (
    <div className="app-shell">
      <Header connection={connection} refresh={refresh} />
      <div className="workspace">
        {wide && !collapsed && <aside className="schema-desktop">
          <SchemaExplorer {...schema} close={() => setCollapsed(true)} />
        </aside>}
        {!wide && <dialog ref={drawer} aria-label="Database schema" className="drawer">
          <SchemaExplorer {...schema} close={() => drawer.current?.close()} />
        </dialog>}
        <main>
          <div className="content">
            <div className="flex items-center gap-3">
              {(!wide || collapsed) && <button className="icon-button" aria-label="Open schema"
                onClick={() => {
                  if (wide) setCollapsed(false)
                  else drawer.current?.showModal()
                }}><PanelLeftOpen size={19} /></button>}
              <h1 className="flex-1">Query workspace</h1>
              <button type="button" className="secondary" onClick={() => startDraft('')}>
                <Plus size={16} /> New query
              </button>
            </div>

            <div>
              <form className="card composer" onSubmit={event => { event.preventDefault(); void submit() }}>
                <label className="flex items-center gap-2 font-semibold" htmlFor="question">
                  <Sparkles size={18} className="text-blue-600" /> Your question
                </label>
                <textarea ref={input} id="question" rows={2} readOnly={busy} value={question}
                  aria-keyshortcuts="Control+Enter Meta+Enter"
                  placeholder="Ask a question about your data in plain English…"
                  onChange={event => {
                    setQuestion(event.target.value)
                    if (run.state === 'success') setRun({ state: 'idle' })
                  }}
                  onKeyDown={event => {
                    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !event.nativeEvent.isComposing) {
                      event.preventDefault()
                      void submit()
                    }
                  }} />
                <div className="flex flex-wrap items-center justify-end gap-3">
                  {busy ? <button type="button" className="link mr-auto" onClick={() => startDraft(question)}>
                    Stop waiting
                  </button> : !ready ? <span className="mr-auto text-xs text-slate-500">
                    {connection ? 'Check the connection to run queries.' : 'Checking readiness…'}
                  </span> : <span className="shortcut">
                    <kbd>{/mac/i.test(navigator.platform) ? '⌘' : 'Ctrl'}</kbd><kbd>Enter</kbd> to run
                  </span>}
                  <button className="primary" type="submit" disabled={busy || !ready || !question.trim()}>
                    {busy ? <LoaderCircle className="motion-safe:animate-spin" size={16} /> : <Play fill="currentColor" size={14} />}
                    {busy ? 'Running…' : 'Run query'}
                  </button>
                </div>
              </form>
              <div className="examples">
                <span className="mr-1 text-[13px] font-medium text-slate-500">Try an example</span>
                {examples.map(({ icon: Icon, name, question: sample }) =>
                  <button key={name} disabled={busy} title={sample} type="button" onClick={() => startDraft(sample)}>
                    <Icon size={14} /> {name}
                  </button>)}
              </div>
            </div>
            <Output run={run} edit={edit} />
          </div>
        </main>
      </div>
    </div>
  )
}
