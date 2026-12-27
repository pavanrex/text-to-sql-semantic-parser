import type { Cell } from './contracts'

export function duration(ms?: number) {
  if (ms === undefined) return '—'
  if (ms >= 1000) return (ms / 1000).toFixed(2) + ' s'
  return (ms > 0 && ms < 0.001 ? '<0.001' : String(Number(ms.toFixed(3)))) + ' ms'
}

function field(value: Cell) {
  if (value === null) return ''
  if (typeof value === 'number') return String(value)
  // Guard untrusted header labels too. Quoting alone doesn't prevent formulas.
  const protect = /^[\t\r\n]|^[\s\p{Cc}\p{Cf}]*[=+\-@＝＋－＠]/u.test(value)
  return '"' + (protect ? "'" : '') + value.replaceAll('"', '""') + '"'
}

export function csv(columns: string[], rows: Cell[][]) {
  return [columns, ...rows].map(row => row.map(field).join(',')).join('\r\n') + '\r\n'
}

// Visual tokens only. Preserve quoted identifiers and literals, including doubled quotes.
const token = /'(?:''|[^'])*'|"(?:""|[^"])*"|\[[^\]]*\]|\x60[^\x60]*\x60|\b[A-Za-z_]\w*|\b\d+(?:\.\d+)?|\s+|./gu
const keywords = /^(select|from|as|and|or|where|by|on|order|limit|offset|group|having|inner|left|right|outer|cross|join|distinct|desc|asc|is|null|in|like|between|not|with|exists|union|all|case|when|then|else|end)$/i
const functions = /^(sum|avg|min|max|count|coalesce|round|date|strftime|length)$/i

export function sqlLines(sql: string) {
  const lines: { value: string; color: string }[][] = [[]]
  let prev = ''
  for (const value of sql.match(token) ?? []) {
    const keyword = keywords.test(value)
    const color = keyword ? 'text-blue-300' : functions.test(value) ? 'text-violet-300'
      : value.startsWith("'") ? 'text-emerald-300' : /^\d/.test(value) ? 'text-amber-200' : ''
    const split = /^(select|from|where|order|group|having|limit|union|left|right|inner|cross)$/i.test(value)
      || (/^join$/i.test(value) && !/^(inner|left|right|outer|cross)$/i.test(prev))
    const line = lines[lines.length - 1]
    if (line.length && (split || value.includes('\n') && !value.trim())) lines.push([])
    const current = lines[lines.length - 1]
    if (value.trim() || current.length) current.push({ value, color })
    if (value.trim()) prev = value
  }
  return lines.filter(line => line.length)
}
