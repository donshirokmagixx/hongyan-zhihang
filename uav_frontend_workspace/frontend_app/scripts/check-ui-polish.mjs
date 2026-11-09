/** Bounded UI acceptance: pass a Playwright Page; mock writes never reach the server. */
import assert from 'node:assert/strict'
const uiMid = 'mission-22cc2425e7d74b31b5c08c93eeaca8ba'
const uiRid = 'run-2ca311549a39456a83a97a8b0ad121df'
const uiSearch = `?source=runtime&view=replay&missionId=${uiMid}&runId=${uiRid}`

export async function checkUiPolish(page, options = {}) {
  const base = options.base || 'http://127.0.0.1:5174'
  const folder = options.folder || 'E:/AUTMS/output/playwright/ui-20261024'
  const results = []
  const measurements = []
  const pageErrors = []
  const posted = []
  const recordError = error => pageErrors.push(error.message)
  page.on('pageerror', recordError)
  const blockWrites = async route => {
    if (route.request().method() === 'GET') return route.fallback()
    posted.push(route.request().url())
    await new Promise(resolve => setTimeout(resolve, 650))
    return route.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ error: 'UI 测试模拟错误：未向后端提交任务' }) })
  }
  const test = async (name, fn) => {
    try { await fn(); results.push({ name, passed: true }) }
    catch (error) { results.push({ name, passed: false, reason: error.message.slice(0, 500) }); await page.keyboard.press('Escape').catch(() => {}) }
  }
  await page.route('**/api/**', blockWrites)
  try {
    for (const viewport of [{ width: 1440, height: 1000 }, { width: 390, height: 844 }]) {
      await page.setViewportSize(viewport)
      for (const [route, title] of [['mission-control', '任务、观测与当前证据'], ['mission-report', '结果、证据与事件复盘'], ['research', '任务证据与观察记录']]) {
        await test(`${viewport.width}_${route}_layout`, async () => {
          await page.goto(`${base}/${route}${uiSearch}`)
          await page.getByRole('heading', { name: title, exact: true }).waitFor()
          await page.waitForFunction(() => { const img = document.querySelector('.runtime-evidence__image img'); return img?.complete && img.naturalWidth === 640 })
          const measured = await page.evaluate(() => {
            const visible = element => { const rect = element.getBoundingClientRect(); return rect.width > 0 && rect.height > 0 && getComputedStyle(element).visibility !== 'hidden' }
            const shortTargets = [...document.querySelectorAll('.app-shell--research button:not(:disabled),.app-shell--research select:not(:disabled),.app-shell--research a,.app-shell--research summary')]
              .filter(visible).filter(element => element.getBoundingClientRect().height < 43)
              .map(element => ({ text: (element.innerText || element.getAttribute('aria-label') || element.tagName).slice(0, 65), height: element.getBoundingClientRect().height }))
            const shell = document.querySelector('.app-shell--research')
            return { width: innerWidth, overflow: document.documentElement.scrollWidth > innerWidth,
              shortTargets, background: getComputedStyle(shell).backgroundColor,
              titleSize: getComputedStyle(document.querySelector('h1')).fontSize,
              contentPadding: getComputedStyle(document.querySelector('main')).padding,
              ambientDisabled: getComputedStyle(document.body, '::after').display === 'none',
              color: getComputedStyle(shell).getPropertyValue('--ui-text').trim(),
              secondary: getComputedStyle(shell).getPropertyValue('--ui-muted').trim(),
              surface: getComputedStyle(shell).getPropertyValue('--ui-surface').trim() }
          })
          measurements.push({ route, ...measured })
          await page.screenshot({ path: `${folder}/${viewport.width}-${route}.png`, fullPage: true })
          assert.ok(!measured.overflow, 'horizontal overflow')
          assert.ok(measured.shortTargets.length === 0, JSON.stringify(measured.shortTargets))
          assert.ok(measured.ambientDisabled, 'decorative background animation still active')
          assert.ok(Number.parseFloat(measured.titleSize) <= 28, 'oversized heading')
        })
      }
    }
    await page.setViewportSize({ width: 1440, height: 1000 })
    await page.goto(base + '/mission-control' + uiSearch)
    await page.getByRole('heading', { name: '任务、观测与当前证据' }).waitFor()
    await test('drawer_keyboard_focus_escape_restore', async () => {
      const trigger = page.getByRole('button', { name: '观测详情与分析来源' })
      await trigger.focus()
      await page.keyboard.press('Enter')
      const dialog = page.getByRole('dialog', { name: '观测详情', exact: true })
      await dialog.waitFor()
      assert.ok(await dialog.evaluate(node => node.contains(document.activeElement)))
      assert.ok(await page.evaluate(() => document.body.style.overflow === 'hidden'))
      await page.keyboard.press('Escape')
      await dialog.waitFor({ state: 'hidden' })
      assert.ok(await trigger.evaluate(node => node === document.activeElement), 'focus not restored')
      assert.ok(await page.evaluate(() => document.body.style.overflow !== 'hidden'))
    })
    await test('drawer_pointer_backdrop_focus_boundary', async () => {
      await page.getByRole('button', { name: '运行详情', exact: true }).click()
      const dialog = page.getByRole('dialog', { name: '运行详情', exact: true })
      await dialog.waitFor()
      for (let i = 0; i < 4; i++) await page.keyboard.press('Tab')
      assert.ok(await page.evaluate(() => document.activeElement === document.body || Boolean(document.activeElement.closest('dialog[open]'))), 'focus escaped to background control')
      await page.mouse.click(20, 300)
      await dialog.waitFor({ state: 'hidden' })
    })
    await test('lightbox_exact_source_and_lazy_read', async () => {
      assert.ok(await page.locator('.ui-lightbox img').count() === 0, 'hidden lightbox loaded image eagerly')
      const source = await page.locator('.runtime-evidence__image img').getAttribute('src')
      await page.getByRole('button', { name: '放大原图', exact: true }).click()
      const dialog = page.getByRole('dialog', { name: '原始观测', exact: true })
      await dialog.waitFor()
      assert.ok(await dialog.locator('img').getAttribute('src') === source, 'lightbox shows a different frame')
      await page.keyboard.press('Escape')
      await dialog.waitFor({ state: 'hidden' })
    })
    await test('reduced_motion_keeps_modal_function', async () => {
      await page.emulateMedia({ reducedMotion: 'reduce' })
      await page.getByRole('button', { name: '运行详情', exact: true }).click()
      const dialog = page.getByRole('dialog', { name: '运行详情', exact: true })
      await dialog.waitFor()
      assert.ok(await dialog.evaluate(node => node.getAnimations().length === 0))
      await page.keyboard.press('Escape')
      await dialog.waitFor({ state: 'hidden' })
      await page.emulateMedia({ reducedMotion: 'no-preference' })
    })
    await test('event_detail_drawer_bound_to_selected_event', async () => {
      await page.getByRole('navigation', { name: '主要页面' }).getByRole('link', { name: '任务报告' }).click()
      await page.getByRole('heading', { name: '结果、证据与事件复盘' }).waitFor()
      await page.locator('.runtime-timeline button').first().click()
      await page.getByRole('button', { name: '查看此事件的原始依据' }).click()
      const dialog = page.getByRole('dialog', { name: '事件原始依据', exact: true })
      await dialog.waitFor()
      assert.ok((await dialog.innerText()).includes('mission_created') || (await dialog.innerText()).includes('任务契约已保存'))
      await page.keyboard.press('Escape')
      await dialog.waitFor({ state: 'hidden' })
    })
    await test('pending_feedback_preserves_width_and_input_on_error', async () => {
      await page.getByRole('navigation', { name: '主要页面' }).getByRole('link', { name: '研究运行' }).click()
      await page.getByRole('heading', { name: '任务证据与观察记录' }).waitFor()
      await page.locator('#research-text').fill('检查施工路口，悬停5秒，不要降落')
      const button = page.locator('.research-task-form button[type="submit"]')
      const before = await button.boundingBox()
      await button.click()
      await page.waitForFunction(() => document.querySelector('.research-task-form button[type="submit"]')?.getAttribute('aria-busy') === 'true')
      const during = await button.boundingBox()
      assert.ok(Math.abs(before.width - during.width) <= 1, 'pending button changes width')
      assert.ok(await button.isDisabled())
      await page.getByRole('alert').filter({ hasText: 'UI 测试模拟错误' }).waitFor()
      assert.ok(await page.locator('#research-text').inputValue() === '检查施工路口，悬停5秒，不要降落')
    })
    await test('empty_state_has_recovery_actions', async () => {
      const empty = route => route.fulfill({ status: 200, contentType: 'application/json', body: '{"missions":[]}' })
      await page.route('**/api/runtime/missions', empty)
      try {
        await page.evaluate(() => { localStorage.removeItem('autms.run-selection.v1'); localStorage.removeItem('autms.research.selected.v1') })
        await page.goto(base + '/mission-control')
        await page.getByRole('heading', { name: '选择一条运行记录', exact: true }).waitFor()
        await page.getByRole('button', { name: '选择已有运行' }).click()
        assert.ok(await page.locator('#global-run-selection').evaluate(node => document.activeElement === node))
        await page.screenshot({ path: `${folder}/empty-state.png`, fullPage: true })
      } finally { await page.unroute('**/api/runtime/missions', empty) }
    })
    await test('invalid_run_shows_error_and_recovery', async () => {
      await page.goto(base + '/mission-report?source=runtime&view=replay&missionId=' + uiMid + '&runId=run-' + '0'.repeat(32))
      await page.getByRole('heading', { name: '无法核查所选记录' }).waitFor()
      assert.ok(await page.getByRole('button', { name: '选择其他运行' }).isVisible())
      await page.screenshot({ path: `${folder}/error-state.png`, fullPage: true })
    })
    results.push({ name: 'no_unhandled_page_errors', passed: pageErrors.length === 0, errors: pageErrors })
    return { passed: results.every(result => result.passed), results, measurements, posted,
      scope: 'Chromium desktop/mobile viewport and keyboard/pointer simulation; no physical-device test; all writes intercepted' }
  } finally {
    await page.unroute('**/api/**', blockWrites)
    page.off('pageerror', recordError)
    await page.emulateMedia({ reducedMotion: 'no-preference' })
    await page.setViewportSize({ width: 1440, height: 1000 })
    await page.goto(base + '/mission-control' + uiSearch)
  }
}
