import { test, expect, type Page } from '@playwright/test'

const schema = { tables: [{
  name: 'items', primary_key: ['id'],
  columns: [{ name: 'id', type: 'INTEGER', generated: false }, { name: 'owner', type: 'INTEGER', generated: false }],
  foreign_keys: [{ column: 'owner', referenced_table: 'people', referenced_column: 'id' }],
}] }
const dependencies = { database: 'ok', model: 'available', ollama: 'ok' }
const response = (question: string) => ({
  user_query: question, generated_sql: "SELECT  1 AS name, '<b>X</b>' AS name, NULL AS note",
  columns: ['name', 'name', 'note'],
  results: [[1, '<b>X</b>', null], [1, '<b>X</b>', null]],
  metadata: {
    request_id: 'req-1', row_count: 2, truncated: false, total_ms: 1440, execution_ms: 0.5,
    inference_ms: 1400, model: 'test-model', generation_attempts: 2,
    correction_attempted: true, correction_succeeded: true,
  },
})
function problem(code: string) {
  return { error: { code, message: 'Message from the API', request_id: 'req-err' } }
}

async function open(page: Page) {
  await page.route('**/mock-api/health', route => route.fulfill({ json: { status: 'ok' } }))
  await page.route('**/mock-api/ready', route => route.fulfill({ json: { status: 'ready', dependencies } }))
  await page.route('**/mock-api/schema', route => route.fulfill({ json: schema }))
  await page.goto('/')
  await expect(page.getByText('Model ready')).toBeVisible()
}

const input = (page: Page) => page.getByRole('textbox', { name: 'Your question' })
const run = (page: Page) => page.getByRole('button', { name: 'Run query' })
async function ask(page: Page, question = 'List items') {
  await input(page).fill(question)
  await run(page).click()
}

test('renders the returned labels and rows by index, with safe text, details and a CSV', async ({ page }) => {
  await open(page)
  await expect(page.getByText('No results yet')).toBeVisible()
  await page.route('**/mock-api/query', route => {
    expect(route.request().postDataJSON()).toEqual({ query: 'List items' })
    return route.fulfill({ json: response('List items') })
  })
  await ask(page, ' List items ')
  await expect(page.getByRole('columnheader', { name: 'name' })).toHaveCount(2)
  await expect(page.getByRole('cell', { name: 'NULL' })).toHaveCount(2)
  await expect(page.getByRole('cell', { name: '<b>X</b>' })).toHaveCount(2)
  await expect(page.locator('table b, code b')).toHaveCount(0)
  await expect(page.getByText('2 rows', { exact: true })).toBeVisible()
  await expect(page.getByText('Total 1.44 s')).toBeVisible()
  await page.getByText('Details', { exact: true }).click()
  await expect(page.getByText('test-model')).toBeVisible()
  await expect(page.getByText('req-1')).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export CSV' }).click()
  expect((await download).suggestedFilename()).toBe('query-results.csv')
  await page.getByRole('button', { name: 'New query' }).click()
  await expect(page.locator('table')).toHaveCount(0)
  await expect(input(page)).toHaveValue('')
})

test('zero rows retain headers and differ from the initial state', async ({ page }) => {
  await open(page)
  const result = response('List items')
  await page.route('**/mock-api/query', route => route.fulfill({ json: {
    ...result, results: [], metadata: { ...result.metadata, row_count: 0 },
  } }))
  await ask(page)
  await expect(page.getByText('No matching rows')).toBeVisible()
  await expect(page.getByRole('columnheader', { name: 'note' })).toBeVisible()
  await expect(page.getByText('0 rows', { exact: true })).toBeVisible()
})

test('truncated results disclose the export limit and wide tables stay inside the mobile layout', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 })
  await open(page)
  const result = response('List items')
  result.metadata.truncated = true
  result.results[0][1] = 'a'.repeat(400)
  await page.route('**/mock-api/query', route => route.fulfill({ json: result }))
  await ask(page)
  await expect(page.getByRole('alert')).toContainText('Only the 2 returned rows')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expect(await page.getByRole('region', { name: 'Returned rows' }).evaluate(el => el.scrollWidth > el.clientWidth)).toBe(true)
  await page.getByRole('button', { name: 'Open schema' }).click()
  const drawer = page.getByRole('dialog')
  await expect(drawer.getByText('→ people.id')).toBeVisible()
  await drawer.getByRole('button', { name: /items/ }).click()
  await expect(drawer.getByText('→ people.id')).toBeHidden()
  await page.keyboard.press('Escape')
  await expect(drawer).toBeHidden()
})

test('clarification preserves the original and sends a complete revised question', async ({ page }) => {
  await open(page)
  const questions: string[] = []
  await page.route('**/mock-api/query', route => {
    const { query } = route.request().postDataJSON()
    questions.push(query)
    if (questions.length === 1) return route.fulfill({ status: 422, json: problem('clarification_required') })
    return route.fulfill({ json: response(query) })
  })
  await ask(page, 'Top items')
  await expect(page.getByRole('alert')).toContainText('Clarification needed')
  await expect(input(page)).toHaveValue('Top items')
  await page.getByText('Revise question').click()
  await page.keyboard.type(' by quantity')
  await input(page).press('Control+Enter')
  await expect(page.getByRole('table')).toBeVisible()
  expect(questions).toEqual(['Top items', 'Top items by quantity'])
})

test('an error replaces prior results and exposes only the structured API message and ID', async ({ page }) => {
  await open(page)
  await page.route('**/mock-api/query', route => route.fulfill({ json: response('List items') }))
  await ask(page)
  await expect(page.getByRole('table')).toBeVisible()
  await page.route('**/mock-api/query', route => route.fulfill({ status: 429, json: problem('generation_busy') }))
  await run(page).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('Model busy')
  await expect(alert).toContainText('Message from the API')
  await expect(alert).toContainText('req-err')
  await expect(page.locator('table, code')).toHaveCount(0)
  await page.route('**/mock-api/query', route => route.fulfill({ status: 500, body: 'private trace' }))
  await run(page).click()
  await expect(alert).toContainText('HTTP 500')
  await expect(page.getByText('private trace')).toHaveCount(0)
  await page.route('**/mock-api/query', route => route.fulfill({ json: response('Another question') }))
  await run(page).click()
  await expect(alert).toContainText('Unexpected response')
  await page.route('**/mock-api/query', route => route.abort())
  await run(page).click()
  await expect(alert).toContainText('Connection failed')
})

test('loading blocks duplicate submissions, and late completion cannot replace a later answer', async ({ page }) => {
  await open(page)
  // Simulate a transport that ignores AbortSignal and still delivers the old response.
  await page.evaluate((old) => {
    const fetchNow = window.fetch
    window.fetch = (url, options) => {
      if (options?.body !== JSON.stringify({ query: 'Old' })) return fetchNow(url, options)
      console.count('Old request')
      return new Promise(resolve => {
        window.addEventListener('deliver-old', () => resolve(Response.json(old)), { once: true })
      })
    }
  }, { ...response('Old'), generated_sql: 'SELECT 999' })
  let attempts = 0
  page.on('console', message => { if (message.text().startsWith('Old request')) attempts++ })
  await page.route('**/mock-api/query', route => route.fulfill({ json: response('New') }))
  await ask(page, 'Old')
  await expect(page.getByRole('button', { name: 'Running…' })).toBeDisabled()
  await input(page).press('Control+Enter')
  await expect(page.getByText('Running your query…')).toBeVisible()
  await page.getByText('Stop waiting').click()
  await expect(page.getByText(/backend may still/)).toBeVisible()
  await ask(page, 'New')
  await expect(page.getByRole('table')).toBeVisible()
  await page.evaluate(async () => {
    window.dispatchEvent(new Event('deliver-old'))
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
  })
  expect(attempts).toBe(1)
  await expect(input(page)).toHaveValue('New')
  await expect(page.locator('code').first()).toContainText('AS name')
  await expect(page.getByText('999')).toHaveCount(0)
})

test('unavailable connections and schema errors can be retried without a reload', async ({ page }) => {
  await open(page)
  await page.route('**/mock-api/ready', route => route.fulfill({ status: 503, json: {
    status: 'not_ready', dependencies: { ...dependencies, model: 'missing' }, ...problem('not_ready'),
  } }), { times: 1 })
  await page.route('**/mock-api/schema', route => route.fulfill({ status: 503, json: problem('database_configuration_error') }), { times: 1 })
  await page.getByRole('button', { name: 'Refresh connection and schema' }).click()
  await expect(page.getByText('Model missing')).toBeVisible()
  await expect(page.getByText('Schema unavailable')).toBeVisible()
  await input(page).fill('List items')
  await expect(run(page)).toBeDisabled()
  await page.getByText('Retry connection').click()
  await expect(run(page)).toBeEnabled()
  await expect(page.getByText('→ people.id')).toBeVisible()
})

test('distinguishes policy, provider and execution failures by error code', async ({ page }) => {
  await open(page)
  const cases = [
    [422, 'invalid_request', 'Check your question'],
    [422, 'invalid_sql', 'Generated SQL is invalid'],
    [422, 'unsupported', 'Unsupported question'],
    [403, 'unauthorized_sql', 'SQL blocked by the read-only policy'],
    [503, 'provider_unavailable', 'Model provider unavailable'],
    [504, 'provider_timeout', 'Model provider timed out'],
    [504, 'sql_deadline_exceeded', 'SQL execution timed out'],
    [500, 'internal_error', 'Unexpected application error'],
  ] as const
  for (const [status, code, heading] of cases) {
    await page.route('**/mock-api/query', route => route.fulfill({ status, json: problem(code) }), { times: 1 })
    await ask(page)
    await expect(page.getByRole('heading', { name: heading })).toBeVisible()
    await expect(page.getByRole('alert')).toContainText('Message from the API')
  }
})

test('browser timeout does not report a stopped inference or show an old answer', async ({ page }) => {
  await open(page)
  await page.evaluate(() => {
    // Expire only the client deadline, without waiting several minutes.
    AbortSignal.timeout = () => AbortSignal.abort(new DOMException('Timeout', 'TimeoutError'))
  })
  await ask(page)
  await expect(page.getByRole('alert')).toContainText('The model may still be running')
  await expect(page.locator('table')).toHaveCount(0)
  await expect(run(page)).toBeEnabled()
})
