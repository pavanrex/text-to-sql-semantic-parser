import { expect, test } from '@playwright/test'
import { errorEnvelope, isQueryResult, isReadiness, isSchema } from '../src/contracts'
import { csv, duration, sqlLines } from '../src/format'

test('validates row shape, primitive values, count, and timing metadata', () => {
  const metadata = { request_id: 'abc', row_count: 1, truncated: false }
  const answer = {
    user_query: 'List IDs', generated_sql: 'SELECT id, id FROM users',
    columns: ['id', 'id'], results: [[2, null]], metadata,
  }
  expect(isQueryResult(answer)).toBe(true)
  for (const override of [
    { columns: ['id'] }, { columns: [] }, { results: [[1, false]] }, { results: [[1, NaN]] },
    { results: [[{}, 'text']] }, { results: [] }, { generated_sql: null },
    { metadata: { ...metadata, inference_ms: -1 } }, { metadata: { ...metadata, truncated: 'false' } },
  ]) expect(isQueryResult({ ...answer, ...override })).toBe(false)
})

test('requires structured errors, valid readiness and complete schema fields', () => {
  const error = { code: 'not_ready', message: 'Unavailable', request_id: 'a' }
  const dependencies = { database: 'unavailable', model: 'available', ollama: 'ok' }
  expect(isReadiness({ status: 'not_ready', dependencies, error })).toBe(true)
  expect(isReadiness({ status: 'ready', dependencies })).toBe(false)
  expect(errorEnvelope({ error })).toEqual(error)
  expect(errorEnvelope({ error: 'raw stack trace' })).toBeUndefined()
  expect(isSchema({ tables: [{ name: 'items', columns: [{}] }] })).toBe(false)
})

test('CSV preserves duplicates, quoting, line breaks, numbers and guards formula prefixes', () => {
  const text = csv(['=sum(1)', 'a', 'a'], [['tab\t', 'a"b,\nc', -10], [null, '  +1', '\t@run']])
  expect(text).toBe('"\u0027=sum(1)","a","a"\r\n"tab\t","a""b,\nc",-10\r\n,"\u0027  +1","\u0027\t@run"\r\n')
  for (const value of ['=x', '-1', '+abc', '@data', '\rhello', '\nnotes', '\u200b=1', '＋2']) {
    expect(csv([value], [[value]])).toBe(('"\u0027' + value + '"\r\n').repeat(2))
  }
})

test('SQL formatting leaves quoted content intact and timings retain units', () => {
  const lines = sqlLines("SELECT 'Bob''s FROM' AS \"where\" FROM items WHERE n >= 2")
  expect(lines).toHaveLength(3)
  expect(lines[0].map(t => t.value).join('').trim()).toBe("SELECT 'Bob''s FROM' AS \"where\"")
  expect(duration(0.012)).toBe('0.012 ms')
  expect(duration(1300)).toBe('1.30 s')
  expect(duration()).toBe('—')
})
