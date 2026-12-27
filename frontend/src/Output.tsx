import { useState } from 'react'
import {
  AlertTriangle, Check, ChevronDown, CircleCheck, CircleHelp, Clock3, Copy, Download,
  Info, LoaderCircle, SquareTerminal, Table2,
} from 'lucide-react'
import type { Problem, QueryMetadata, QueryResult } from './contracts'
import { csv, duration, sqlLines } from './format'

export type Run =
  | { state: 'idle' | 'stopped' }
  | { state: 'loading' }
  | { state: 'failed'; problem: Problem }
  | { state: 'success'; answer: QueryResult }

const titles: Record<string, string> = {
  invalid_request: 'Check your question',
  invalid_sql: 'Generated SQL is invalid',
  unauthorized_sql: 'SQL blocked by the read-only policy',
  provider_unavailable: 'Model provider unavailable',
  provider_timeout: 'Model provider timed out',
  model_unavailable: 'Model unavailable',
  generation_busy: 'Model busy',
  clarification_required: 'Clarification needed',
  unsupported: 'Unsupported question',
  sql_deadline_exceeded: 'SQL execution timed out',
  sql_limit_exceeded: 'Query limit reached',
  sql_execution_error: 'SQL execution failed',
  invalid_model_output: 'Unusable model output',
  invalid_provider_response: 'Invalid provider response',
  provider_http_error: 'Model provider error',
  database_configuration_error: 'Database unavailable',
  network: 'Connection failed',
  unexpected_response: 'Unexpected response',
  http_error: 'HTTP error',
  client_timeout: 'Browser timeout',
  internal_error: 'Unexpected application error',
}

function Failure({ problem, edit }: { problem: Problem; edit: () => void }) {
  const clarify = problem.code === 'clarification_required'
  const title = Object.hasOwn(titles, problem.code) ? titles[problem.code] : 'Request failed'
  return (
    <section role="alert" className={'feedback ' + (clarify ? 'clarify' : '')}>
      {clarify ? <CircleHelp size={22} /> : <AlertTriangle size={20} />}
      <div className="min-w-0 flex-1">
        <h2 className="font-semibold">{title}</h2>
        <p className="mt-1 break-words">{problem.message}</p>
        {clarify && <p className="mt-2">Add that detail to the question above and run it again. Each request stands alone.</p>}
        {problem.request_id && <p className="mt-3 break-all font-mono text-xs">Request ID {problem.request_id}</p>}
        <button className="mt-4 font-semibold underline underline-offset-4" onClick={edit}>
          {clarify ? 'Revise question' : 'Edit question'}
        </button>
      </div>
    </section>
  )
}

function SqlPanel({ answer, loading }: { answer?: QueryResult; loading: boolean }) {
  const [copy, setCopy] = useState('Copy SQL')
  async function copySql() {
    if (!answer) return
    try {
      await navigator.clipboard.writeText(answer.generated_sql)
      setCopy('Copied')
    } catch {
      setCopy('Copy unavailable')
    }
  }

  return (
    <section className="sql-panel" aria-label="Generated SQL">
      <div className="flex items-center justify-between px-5 pb-2 pt-3">
        <h2 className="flex items-center gap-2 font-medium"><SquareTerminal size={17} className="text-blue-300" /> Generated SQL</h2>
        <button className="sql-copy" disabled={!answer} onClick={copySql} aria-live="polite">
          {copy === 'Copied' ? <Check size={14} /> : <Copy size={14} />} {copy}
        </button>
      </div>
      <div className="sql-body">
        {answer ? sqlLines(answer.generated_sql).map((line, i) =>
          <div key={i}>
            <span className="line-no" aria-hidden="true">{i + 1}</span>
            <code>{line.map((part, j) => <span key={j} className={part.color}>{part.value}</span>)}</code>
          </div>)
          : <div><span className="line-no" aria-hidden="true">1</span>
            <code className="text-slate-400">{loading ? '-- Waiting for the server…' : '-- Your generated SQL will appear here'}</code>
          </div>}
      </div>
      {copy === 'Copy unavailable' && <p role="status" className="px-5 pb-4 text-xs">
        Allow clipboard access or select the displayed SQL to copy it manually.
      </p>}
    </section>
  )
}

function download(answer: QueryResult) {
  const blob = new Blob(['\uFEFF', csv(answer.columns, answer.results)], { type: 'text/csv;charset=utf-8' })
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = answer.metadata.truncated ? 'returned-rows.csv' : 'query-results.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}

function Results({ answer, loading }: { answer?: QueryResult; loading: boolean }) {
  const count = answer?.metadata.row_count
  return (
    <section className="card overflow-hidden" aria-label="Query results">
      <div className="result-title">
        <Table2 size={17} className="text-blue-600" />
        <h2 className="font-semibold">Results</h2>
        {count !== undefined && <span className="row-badge">{count} {count === 1 ? 'row' : 'rows'}</span>}
        <button className="secondary ml-auto" disabled={!answer} onClick={() => answer && download(answer)}>
          <Download size={15} /> Export CSV
        </button>
      </div>
      {answer?.metadata.truncated && <p role="alert" className="border-t border-amber-200 bg-amber-50 px-5 py-3 text-amber-900">
        Results truncated. Only the {count} returned rows are shown and included in the CSV.
      </p>}
      {answer && <div className="table-scroll" role="region" tabIndex={0} aria-label="Returned rows">
        <table>
          <thead><tr><th scope="col" aria-label="Row number">#</th>
            {answer.columns.map((label, i) => <th scope="col" key={i}>{label}</th>)}
          </tr></thead>
          <tbody>
            {answer.results.map((row, i) =>
              <tr key={i}>
                <th scope="row">{i + 1}</th>
                {row.map((cell, j) => <td key={j}>
                  {cell === null ? <span className="null">NULL</span> : cell}
                </td>)}
              </tr>)}
          </tbody>
        </table>
      </div>}
      {!count && <div className="empty-state" role="status">
        {loading ? <LoaderCircle size={30} className="mb-4 text-blue-600 motion-safe:animate-spin" />
          : <img src="/results.svg" width="100" height="72" alt="" />}
        <h3>{loading ? 'Running your query…' : answer ? 'No matching rows' : 'No results yet'}</h3>
        <p>{loading ? 'Waiting for the API to return the SQL and results.' : answer
          ? 'The query ran successfully and returned zero rows.' : 'Ask a question or try an example to see results here.'}</p>
      </div>}
    </section>
  )
}

function Metrics({ metadata: m }: { metadata: QueryMetadata }) {
  return (
    <details className="metrics">
      <summary>
        <span className="flex items-center gap-1.5 font-medium text-emerald-700"><CircleCheck size={15} /> Executed</span>
        <span className="flex items-center gap-1.5"><Clock3 size={14} /> Total {duration(m.total_ms)}</span>
        <span>Inference {duration(m.inference_ms)}</span>
        <span>SQL {duration(m.execution_ms)}</span>
        <span className="ml-auto flex items-center gap-1 font-medium text-blue-700">Details <ChevronDown size={14} /></span>
      </summary>
      <dl>
        <div><dt>Model</dt><dd>{m.model ?? '—'}</dd></div>
        <div><dt>Strategy</dt><dd>{m.prompt_version ?? '—'}</dd></div>
        <div><dt>Attempts</dt><dd>{m.generation_attempts ?? '—'}</dd></div>
        <div><dt>Correction</dt><dd>{m.correction_attempted === undefined ? '—' : !m.correction_attempted ? 'None'
          : m.correction_succeeded ? 'Executed' : 'Attempted'}</dd></div>
        <div><dt>Validation</dt><dd>{duration(m.validation_ms)}</dd></div>
        <div className="col-span-full"><dt>Request ID</dt><dd className="break-all font-mono">{m.request_id}</dd></div>
      </dl>
    </details>
  )
}

export function Output({ run, edit }: { run: Run; edit: () => void }) {
  if (run.state === 'failed') return <Failure problem={run.problem} edit={edit} />
  const answer = run.state === 'success' ? run.answer : undefined
  const loading = run.state === 'loading'
  return (
    <>
      {run.state === 'stopped' && <p role="status" className="text-sm text-amber-800">
        Stopped waiting in this browser. The backend may still be generating a response.
      </p>}
      {answer && <p className="sr-only" role="status">
        Query executed. {answer.metadata.row_count} rows returned for {answer.user_query}
      </p>}
      <div>
        <SqlPanel key={answer?.metadata.request_id} answer={answer} loading={loading} />
        {answer && <Metrics metadata={answer.metadata} />}
      </div>
      <Results answer={answer} loading={loading} />
      <p className="notice"><Info size={14} /> Generated SQL can run successfully and still give the wrong answer. Review it before relying on the results.</p>
    </>
  )
}
