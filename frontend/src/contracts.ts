export type Cell = string | number | null

export interface QueryMetadata {
  request_id: string
  row_count: number
  truncated: boolean
  model?: string
  prompt_version?: string
  generation_attempts?: number
  correction_attempted?: boolean
  correction_succeeded?: boolean
  inference_ms?: number
  validation_ms?: number
  execution_ms?: number
  total_ms?: number
}

export interface QueryResult {
  user_query: string
  generated_sql: string
  columns: string[]
  results: Cell[][]
  metadata: QueryMetadata
}

export interface Table {
  name: string
  columns: { name: string; type: string; generated: boolean }[]
  primary_key: string[]
  foreign_keys: { column: string; referenced_table: string; referenced_column: string }[]
}

export interface Problem {
  code: string
  message: string
  request_id?: string
}

export interface Readiness {
  status: 'ready' | 'not_ready'
  dependencies: {
    database: 'ok' | 'unavailable'
    ollama: 'ok' | 'timeout' | 'unavailable' | 'invalid_response'
    model: 'available' | 'missing' | 'unknown'
  }
  error?: Problem | null
}

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}
function text(value: unknown): value is string {
  return typeof value === 'string' && !!value.trim()
}
function labels(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(item => typeof item === 'string')
}
function cell(value: unknown): value is Cell {
  return value === null || typeof value === 'string' || Number.isFinite(value)
}

export function isProblem(value: unknown): value is Problem {
  return record(value) && text(value.code) && text(value.message) && text(value.request_id)
}

export function isHealthy(value: unknown): value is { status: 'ok' } {
  return record(value) && value.status === 'ok'
}

export function isReadiness(value: unknown): value is Readiness {
  if (!record(value) || !record(value.dependencies)) return false
  const { database, model, ollama } = value.dependencies
  if (!(database === 'ok' || database === 'unavailable')
    || !(model === 'available' || model === 'missing' || model === 'unknown')
    || !(ollama === 'ok' || ollama === 'unavailable' || ollama === 'timeout' || ollama === 'invalid_response')) return false
  if (value.status === 'not_ready') return isProblem(value.error)
  return value.status === 'ready' && database === 'ok' && ollama === 'ok' && model === 'available' && value.error == null
}

function isTable(value: unknown): value is Table {
  return record(value) && text(value.name) && labels(value.primary_key)
    && Array.isArray(value.columns) && value.columns.every((column: unknown) =>
      record(column) && text(column.name) && typeof column.type === 'string' && typeof column.generated === 'boolean')
    && Array.isArray(value.foreign_keys) && value.foreign_keys.every((fk: unknown) =>
      record(fk) && text(fk.column) && text(fk.referenced_table) && text(fk.referenced_column))
}

export function isSchema(value: unknown): value is { tables: Table[] } {
  return record(value) && Array.isArray(value.tables) && value.tables.every(isTable)
}

// Rows are positional. A dictionary keyed by label would discard duplicate columns.
export function isQueryResult(value: unknown): value is QueryResult {
  if (!record(value) || !text(value.user_query) || !text(value.generated_sql)) return false
  const { columns, results, metadata } = value
  if (!labels(columns) || columns.length === 0 || !Array.isArray(results)
    || !results.every((row: unknown) => Array.isArray(row) && row.length === columns.length && row.every(cell))) return false
  if (!record(metadata) || !text(metadata.request_id) || metadata.row_count !== results.length
    || typeof metadata.truncated !== 'boolean') return false
  return ['model', 'prompt_version'].every(key => metadata[key] === undefined || text(metadata[key]))
    && ['correction_attempted', 'correction_succeeded'].every(key =>
      metadata[key] === undefined || typeof metadata[key] === 'boolean')
    && [undefined, 1, 2].some(count => metadata.generation_attempts === count)
    && ['inference_ms', 'validation_ms', 'execution_ms', 'total_ms'].every(key => {
      const ms = metadata[key]
      return ms === undefined || (typeof ms === 'number' && Number.isFinite(ms) && ms >= 0)
    })
}

export function errorEnvelope(value: unknown) {
  return record(value) && isProblem(value.error) ? value.error : undefined
}
