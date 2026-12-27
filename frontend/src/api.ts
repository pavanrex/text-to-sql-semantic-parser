import { errorEnvelope, isHealthy, isQueryResult, isReadiness, isSchema } from './contracts'
import type { Problem, QueryResult } from './contracts'

const base = (import.meta.env.VITE_API_BASE_URL?.trim() || 'http://127.0.0.1:8000').replace(/\/+$/, '')

type Guard<T> = (body: unknown) => body is T
export type Remote<T> = { data: T; error?: never } | { error: Problem; data?: never }

async function request<T>(
  path: string, validate: Guard<T>, signal: AbortSignal, question?: string,
): Promise<Remote<T>> {
  const timer = AbortSignal.timeout(question === undefined ? 8_000 : 210_000)
  const combined = AbortSignal.any([signal, timer])
  try {
    const url = new URL(base + path, window.location.origin)
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) {
      return { error: { code: 'configuration', message: 'Check the public API base URL.' } }
    }
    const response = await fetch(url, {
      signal: combined, credentials: 'omit', cache: 'no-store', redirect: 'error',
      ...(question === undefined ? {} : {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: question }),
      }),
    })
    const id = response.headers.get('X-Request-ID') ?? undefined
    const raw = await response.text()
    let body: unknown
    try {
      body = JSON.parse(raw)
    } catch {
      // Keep non-JSON error pages and server diagnostics out of the workspace.
      body = undefined
    }
    if (path === '/ready' && response.status === 503 && isReadiness(body)
      && body.status === 'not_ready' && validate(body)) return { data: body }
    if (!response.ok) {
      return { error: errorEnvelope(body) ?? {
        code: 'http_error', message: 'The API returned HTTP ' + response.status + '.', request_id: id,
      } }
    }
    if (!validate(body)) {
      return { error: {
        code: 'unexpected_response', message: 'The response did not match the expected API format.', request_id: id,
      } }
    }
    return { data: body }
  } catch {
    if (timer.aborted) return { error: {
      code: 'client_timeout',
      message: question === undefined ? 'The connection check timed out.' : 'The browser timed out. The model may still be running.',
    } }
    if (signal.aborted) return { error: { code: 'cancelled', message: 'Stopped waiting for the response.' } }
    return { error: { code: 'network', message: 'Cannot reach the API. Check the server and connection, then retry.' } }
  }
}

export const api = {
  health: (signal: AbortSignal) => request('/health', isHealthy, signal),
  ready: (signal: AbortSignal) => request('/ready', isReadiness, signal),
  schema: (signal: AbortSignal) => request('/schema', isSchema, signal),
  query: (question: string, signal: AbortSignal) => request('/query',
    (body): body is QueryResult => isQueryResult(body) && body.user_query === question,
    signal, question),
}
