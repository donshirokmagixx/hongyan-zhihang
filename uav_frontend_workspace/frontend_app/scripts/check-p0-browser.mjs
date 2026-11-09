/** Browser acceptance helpers; pass a Playwright Page. Fixtures never reach write APIs. */
import assert from 'node:assert/strict'
const mainId = 'mission-22cc2425e7d74b31b5c08c93eeaca8ba'
const mainRun = 'run-2ca311549a39456a83a97a8b0ad121df'
const diagnosticA = 'diagnostic-e60fbe6d9e9c45c3a7f1bd2df9c5c584'
const diagnosticB = 'diagnostic-1819fab19c094cf3a98e9b5d6ff097e1'
const search = (view = 'replay') => `?source=runtime&view=${view}&missionId=${mainId}&runId=${mainRun}`
const sleep = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds))
const json = (route, value, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(value) })

export async function checkSavedRecords(page, base = 'http://127.0.0.1:5174') {
  const checks = []
  const writes = []
  const check = (condition, name) => { assert.ok(condition, name); checks.push(name) }
  const listener = request => { if (request.method() !== 'GET') writes.push({ method: request.method(), url: request.url() }) }
  page.on('request', listener)
  try {
    await page.goto(base + '/mission-control' + search())
    await page.getByRole('heading', { name: '任务、观测与当前证据' }).waitFor()
    check((await page.locator('.runtime-result-grid strong').allTextContents()).every(value => value === '未确认'), 'unconfirmed_result_preserved')
    await page.waitForFunction(() => { const image = document.querySelector('.runtime-evidence img'); return image?.complete && image.naturalWidth === 640 })
    check(true, 'real_640_image_available')
    await page.getByRole('button', { name: '显示对应候选框' }).click()
    check(await page.locator('.runtime-evidence__image svg rect').count() > 0, 'source_bound_dino_overlay')
    await page.locator('#runtime-control-observation').selectOption(await page.locator('#runtime-control-observation option').first().getAttribute('value'))
    check(await page.locator('.runtime-evidence__image svg').count() === 0, 'observation_switch_clears_overlay')
    await page.getByRole('navigation').getByRole('link', { name: '任务报告' }).click()
    await page.getByRole('heading', { name: '结果、证据与事件复盘' }).waitFor()
    check(new URL(page.url()).searchParams.get('runId') === mainRun, 'control_report_same_run')
    await page.locator('.runtime-timeline button').first().click()
    check(await page.locator('.runtime-replay-evidence img').count() === 0, 'prefix_excludes_future_image')
    check(await page.locator('.runtime-replay-evidence .runtime-evidence__analysis').count() === 0, 'prefix_excludes_future_analysis')
    await page.getByRole('navigation').getByRole('link', { name: '研究运行' }).click()
    await page.getByRole('link', { name: '查看同次运行事实报告' }).waitFor()
    check(await page.locator('#research-history').inputValue() === mainId, 'research_uses_shared_selection')
    await page.reload()
    await page.getByRole('link', { name: '查看同次运行事实报告' }).waitFor()
    check(await page.locator('#research-history').inputValue() === mainId, 'refresh_revalidates_selection')
    await page.goto(base + '/mission-report?source=diagnostic&view=replay&diagnosticId=' + diagnosticA)
    await page.getByRole('heading', { name: '原地起降诊断', exact: true }).waitFor()
    check((await page.locator('main').innerText()).includes('巡检、目标核验与归巢指标不适用'), 'diagnostic_not_inspection')
    const { records } = await page.request.get(base + '/api/runtime/legacy-records').then(response => response.json())
    await page.goto(base + '/mission-report?source=legacy_verified&view=replay&legacyId=' + records[0].id)
    await page.getByRole('heading', { name: records[0].title, exact: true }).waitFor()
    check((await page.locator('main').innerText()).includes(records[0].sha256), 'legacy_hash_provenance')
    await page.goto(base + '/mission-report?source=runtime&view=replay&missionId=' + mainId + '&runId=run-' + '0'.repeat(32))
    await page.getByRole('heading', { name: '无法核查所选记录' }).waitFor()
    check((await page.locator('main').innerText()).includes('运行 ID 不属于此任务'), 'wrong_run_no_fallback')
    await page.goto(base + '/mission-report?source=runtime&missionId=' + mainId + '&diagnosticId=' + diagnosticA)
    await page.getByRole('heading', { name: '无法核查所选记录' }).waitFor()
    check(new URL(page.url()).searchParams.has('diagnosticId'), 'conflicting_url_stays_invalid')
    await page.goto(base + '/' + search())
    await page.getByRole('heading', { name: '任务、观测与当前证据' }).waitFor()
    check(new URL(page.url()).pathname === '/mission-control' && new URL(page.url()).searchParams.get('runId') === mainRun, 'root_redirect_keeps_identity')
    await page.goto(base + '/legacy-demo/control')
    await page.getByRole('heading', { name: '旧演示已锁定' }).waitFor()
    check(await page.locator('.mission-console').count() === 0, 'research_mode_cannot_mount_legacy_control')
    await page.goto(base + '/mission-control' + search())
    await page.getByRole('heading', { name: '任务、观测与当前证据' }).waitFor()
    check(writes.length === 0, 'read_only_navigation_zero_posts')
    return { passed: true, scope: 'saved records; no flight, model or capture requests', checks, writes }
  } finally { page.off('request', listener) }
}

export async function checkRecoveryAndRaces(page, base = 'http://127.0.0.1:5174') {
  const checks = []
  const check = (condition, name) => { assert.ok(condition, name); checks.push(name) }
  const mission = await page.request.get(`${base}/api/runtime/missions/${mainId}`).then(response => response.json())
  const { events } = await page.request.get(`${base}/api/runtime/missions/${mainId}/events`).then(response => response.json())
  let offline = false
  let appendEvent = false
  let missingImage = false
  let delayCreate = false
  let createStarted = false
  let delayedReadStarted = false
  let delayRead = false
  let diagnosticFail = false
  const eventQueries = []
  const fakeSeq = Math.max(...events.map(event => event.seq)) + 100
  const fakeEvent = { seq: fakeSeq, missionId: mainId, recordedAt: '2026-10-24T03:00:00Z', eventType: 'p0_test_event', payload: { fixture: true } }
  const guard = async route => {
    const request = route.request()
    const url = new URL(request.url())
    if (request.method() !== 'GET') {
      if (delayCreate && url.pathname === '/api/runtime/missions') {
        createStarted = true
        await sleep(900)
        return json(route, { ...mission, id: 'mission-' + 'd'.repeat(32), runId: null, state: 'draft' }, 201)
      }
      return json(route, { error: 'P0 synthetic rejection; not sent upstream' }, 409)
    }
    if (offline && url.pathname !== '/api/runtime/legacy-records') return json(route, { error: 'P0 simulated disconnect' }, 503)
    if (diagnosticFail && url.pathname === `/api/runtime/executor/diagnostics/${diagnosticA}/report`) return json(route, { error: 'P0 diagnostic read failure' }, 503)
    if (missingImage && url.pathname.endsWith('/image')) return json(route, { error: 'P0 missing artifact fixture' }, 404)
    if (delayRead && url.pathname === `/api/runtime/missions/${mainId}`) {
      delayedReadStarted = true
      await sleep(900)
      return json(route, mission)
    }
    if (url.pathname === `/api/runtime/missions/${mainId}/events`) {
      const after = Number(url.searchParams.get('after') || 0)
      eventQueries.push(after)
      return json(route, { events: [...events, ...(appendEvent ? [fakeEvent] : [])].filter(event => event.seq > after) })
    }
    return route.continue()
  }
  await page.route('**/api/runtime/**', guard)
  try {
    await page.goto(base + '/mission-control' + search('live'))
    await page.getByRole('heading', { name: '任务、观测与当前证据' }).waitFor()
    await page.getByRole('button', { name: '显示对应候选框' }).waitFor()
    const countBefore = await page.locator('.runtime-result-grid strong').allTextContents()
    offline = true
    await page.getByRole('status').filter({ hasText: 'P0 simulated disconnect' }).waitFor()
    check(await page.getByRole('heading', { name: '任务、观测与当前证据' }).isVisible(), 'disconnect_keeps_last_confirmed_model')
    check(JSON.stringify(await page.locator('.runtime-result-grid strong').allTextContents()) === JSON.stringify(countBefore), 'disconnect_keeps_unknown_results')
    offline = false
    appendEvent = true
    await page.waitForFunction(seq => document.querySelector('.runtime-control-grid')?.textContent.includes(String(seq)), fakeSeq)
    check(eventQueries.some(value => value > 0), 'reconnect_requests_incremental_cursor')
    await page.getByRole('navigation').getByRole('link', { name: '任务报告' }).click()
    await page.getByRole('heading', { name: '结果、证据与事件复盘' }).waitFor()
    check(await page.locator('.runtime-timeline button').filter({ hasText: 'p0_test_event' }).count() === 1, 'recovered_event_deduplicated')
    delayRead = true
    await page.goto(base + '/mission-control' + search('live'))
    await page.waitForFunction(() => document.querySelector('#global-run-selection'))
    for (let tries = 0; !delayedReadStarted && tries < 30; tries++) await sleep(30)
    check(delayedReadStarted, 'delayed_old_read_fixture_exercised')
    await page.locator('#global-run-selection').selectOption(`diagnostic:${diagnosticA}`)
    await page.getByRole('heading', { name: '原地起降诊断', exact: true }).waitFor()
    await sleep(1100)
    check(new URL(page.url()).searchParams.get('diagnosticId') === diagnosticA && await page.locator('.runtime-result-grid').count() === 0, 'late_runtime_read_cannot_replace_diagnostic')
    delayRead = false
    await page.goto(base + '/mission-report?source=diagnostic&view=live&diagnosticId=' + diagnosticA)
    await page.getByRole('heading', { name: '原地起降诊断', exact: true }).waitFor()
    diagnosticFail = true
    await page.getByRole('alert').filter({ hasText: 'P0 diagnostic read failure' }).waitFor()
    check(await page.getByRole('heading', { name: '原地起降诊断', exact: true }).isVisible(), 'diagnostic_retains_record_with_explicit_read_error')
    diagnosticFail = false
    await page.goto(base + '/research?source=diagnostic&view=replay&diagnosticId=' + diagnosticA)
    await page.getByRole('button', { name: '生成并保存任务' }).waitFor()
    delayCreate = true
    await page.getByRole('button', { name: '生成并保存任务' }).click()
    for (let tries = 0; !createStarted && tries < 30; tries++) await sleep(30)
    check(createStarted, 'mocked_create_never_sent_upstream')
    await page.locator('#global-run-selection').selectOption(`diagnostic:${diagnosticB}`)
    await sleep(1200)
    check(new URL(page.url()).searchParams.get('diagnosticId') === diagnosticB, 'late_create_does_not_override_new_diagnostic_selection')
    delayCreate = false
    await page.getByRole('button', { name: '生成并保存任务' }).click()
    await page.getByRole('alert').filter({ hasText: 'P0 synthetic rejection' }).waitFor()
    await page.locator('#global-run-selection').selectOption(`diagnostic:${diagnosticA}`)
    await page.waitForURL(url => url.searchParams.get('diagnosticId') === diagnosticA)
    await page.getByRole('alert').filter({ hasText: 'P0 synthetic rejection' }).waitFor({ state: 'hidden' })
    check(await page.getByRole('alert').filter({ hasText: 'P0 synthetic rejection' }).count() === 0, 'operation_error_stays_with_its_source_identity')
    missingImage = true
    await page.goto(base + '/mission-control' + search())
    await page.getByText('原始图像暂不可读取', { exact: true }).waitFor()
    check(await page.locator('.runtime-evidence img').count() === 0, 'missing_artifact_has_no_neighbor_or_sample_fallback')
    await page.setViewportSize({ width: 390, height: 844 })
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'mobile_no_horizontal_overflow')
    await page.setViewportSize({ width: 1440, height: 1000 })
    return { passed: true, scope: 'browser-only fault/race fixtures; all POSTs intercepted, no files or runs added', checks, eventQueries }
  } finally {
    await page.unroute('**/api/runtime/**', guard)
    await page.goto(base + '/mission-control' + search())
  }
}

export async function checkLegacyUiCompatibility(page, base = 'http://127.0.0.1:5174') {
  const writes = []
  const guard = async route => {
    if (route.request().method() === 'GET') return route.fallback()
    writes.push(route.request().url())
    return json(route, { error: 'P0 compatibility fixture blocked all writes' }, 409)
  }
  const bridge = route => json(route, { researchMode: false })
  await page.route('**/api/**', guard)
  await page.route('**/api/runtime/bridge', bridge)
  try {
    await page.goto(base + '/legacy-demo/control')
    await page.getByRole('heading', { name: '任务总览', exact: true }).waitFor()
    await page.getByRole('navigation', { name: '旧演示页面' }).getByRole('link', { name: '旧版报告', exact: true }).click()
    await page.getByRole('heading', { name: 'Mission Report 详细复盘', exact: true }).waitFor()
    assert.ok(await page.getByRole('button', { name: '手动生成旧版 AI 总结' }).isVisible())
    await sleep(500)
    assert.ok(writes.length === 0, 'legacy views must not automatically invoke models or controls')
    assert.ok((await page.request.get(base + '/api/runtime/health')).ok(), 'BFF survives unavailable legacy camera')
    return { passed: true, scope: 'browser-only old-mode UI fixture; real BFF stays in research mode; no legacy flight verified',
      checks: ['legacy_control_compatible', 'legacy_report_requires_explicit_ai_request', 'bff_remains_available'], writes }
  } finally {
    await page.unroute('**/api/runtime/bridge', bridge)
    await page.unroute('**/api/**', guard)
    await page.goto(base + '/mission-control' + search())
  }
}
