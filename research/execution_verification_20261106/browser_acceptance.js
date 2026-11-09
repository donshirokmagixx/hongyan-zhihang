async (page) => {
  const base = 'http://127.0.0.1:5174';
  const output = 'E:/AUTMS/output/playwright/p2_0_20261106';
  const source = { kind: 'observation_task', id: 'observation-task-22ee3fd14ec7466e94cca9ce6ea63cdf', runId: 'vertical-ed66cab6882046958ca15cad6ab45c7a' };
  const url = `${base}/mission-report?source=observation_task&view=replay&taskId=${source.id}&runId=${source.runId}`;
  const listRoute = '**/api/runtime/task-verifications?**';
  const healthRoute = '**/api/runtime/health';
  const checks = {}, errors = [], consoleErrors = [], requests = [], postBodies = [];
  const onError = error => errors.push(String(error));
  const onConsole = entry => { if (entry.type() === 'error' && !/503 \(Service Unavailable\)/.test(entry.text())) consoleErrors.push(entry.text()); };
  const onRequest = request => {
    if (!request.url().includes('/api/runtime/')) return;
    requests.push({ method: request.method(), url: request.url() });
    if (request.method() === 'POST') postBodies.push({ url: request.url(), body: request.postDataJSON() });
  };
  page.on('pageerror', onError); page.on('console', onConsole); page.on('request', onRequest);
  let detailRoute = '';
  try {
  const check = (name, value) => { checks[name] = Boolean(value); if (!value) throw new Error(name); };
  const panel = page.locator('.task-verification-panel');
  const refresh = () => panel.getByRole('button', { name: '刷新核验记录', exact: true });
  const save = () => panel.getByRole('button', { name: /保存证据核验快照|核对上次保存结果/ });
  const ready = async () => { await panel.waitFor(); await refresh().waitFor({ state: 'visible' }); await page.waitForFunction(() => document.querySelector('.task-verification-panel')?.getAttribute('aria-busy') === 'false'); };
  const getSnapshot = async () => {
    const id = await panel.locator('.task-verification-footer a').getAttribute('href');
    return (await page.request.get(base + id)).json();
  };
  const realHealth = await (await page.request.get(base + '/api/runtime/health')).json();
  check('version_0_4_17_and_capability', realHealth.version === '0.4.17' && realHealth.capabilities.taskEvidenceVerification === true);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(url); await ready();
  check('reading_does_not_create_snapshot', postBodies.length === 0);
  await refresh().click(); await ready();
  check('refresh_does_not_post', postBodies.length === 0);
  check('save_explains_read_only_scope', (await panel.innerText()).includes('保存快照只读取已有记录，不采图或执行动作。'));
  await save().evaluate(element => { element.click(); element.click(); });
  await panel.getByText('证据核验快照已保存，原任务结果仍按原始记录展示。', { exact: true }).waitFor(); await ready();
  const first = await getSnapshot();
  check('explicit_double_click_saves_once', postBodies.length === 1 && new Set(postBodies.map(entry => entry.body.requestId)).size === 1);
  check('saved_source_is_exact', ['kind', 'id', 'runId'].every(key => first.source[key] === source[key]));
  check('flow_facts_are_supported_without_semantic_success', first.evaluation.overallState === 'satisfied' && first.semanticSummary.state === 'unknown' && first.acceptedAsCompletionEvidence === false && first.executionEligible === false && (await panel.innerText()).includes('流程事实有支持') && (await panel.innerText()).includes('语义目标：尚未核验'));
  check('native_four_facts_rendered', await panel.locator('tbody tr').count() === 4);
  check('historical_scope_shown', (await panel.innerText()).includes('已记录的历史事实'));
  check('desktop_no_horizontal_overflow', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await panel.scrollIntoViewIfNeeded(); await panel.screenshot({ path: output + '/verification_desktop.png' });

  const details = panel.getByRole('button', { name: '来源、依赖与快照详情', exact: true });
  await details.click();
  const drawer = page.getByRole('dialog', { name: '核验来源与依赖', exact: true });
  await drawer.waitFor();
  check('drawer_shows_exact_source_and_dependency_types', (await drawer.innerText()).includes(source.id) && (await drawer.innerText()).includes(source.runId) && (await drawer.innerText()).includes('"kind": "order"'));
  check('drawer_focus_enters_modal', await drawer.evaluate(element => element.contains(document.activeElement)));
  await page.keyboard.press('Tab'); await page.keyboard.press('Shift+Tab');
  check('drawer_focus_remains_in_modal', await drawer.evaluate(element => element.contains(document.activeElement)));
  await page.keyboard.press('Escape'); await drawer.waitFor({ state: 'hidden' });
  check('drawer_escape_restores_focus', await details.evaluate(element => element === document.activeElement));
  await panel.getByRole('button', { name: /查看.*的核验依据/ }).first().click();
  const nodeDrawer = page.getByRole('dialog', { name: '条件核验依据', exact: true });
  await nodeDrawer.waitFor();
  check('node_detail_contains_accepted_evidence', (await nodeDrawer.innerText()).includes('acceptedEvidenceIds'));
  await page.keyboard.press('Escape'); await nodeDrawer.waitFor({ state: 'hidden' });

  await save().click();
  await panel.getByText('证据核验快照已保存，原任务结果仍按原始记录展示。', { exact: true }).waitFor(); await ready();
  const second = await getSnapshot();
  check('next_save_uses_previous_snapshot', postBodies.length === 2 && postBodies[1].body.previousVerificationId === first.verificationId && second.comparison.previousVerificationId === first.verificationId);
  check('unchanged_facts_produce_no_recovery_actions', second.comparison.changedNodeIds.length === 0 && second.comparison.impact.unaffectedNodeIds.length === 4 && second.comparison.impact.executionEligible === false && second.comparison.impact.actionsSelected.length === 0);
  await panel.getByText(/与前份快照比较/).waitFor();
  check('comparison_counts_displayed', (await panel.innerText()).includes('0 个条件变化'));
  await page.setViewportSize({ width: 390, height: 844 });
  await panel.scrollIntoViewIfNeeded();
  check('mobile_no_horizontal_overflow', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  check('mobile_condition_label_not_squeezed', await panel.locator('tbody th').first().evaluate(element => element.getBoundingClientRect().width > element.closest('tr').getBoundingClientRect().width * .9));
  await page.evaluate(() => document.activeElement?.blur());
  await panel.screenshot({ path: output + '/verification_mobile.png' });
  await details.click(); await drawer.waitFor();
  await drawer.evaluate(element => Promise.all(element.getAnimations().map(animation => animation.finished.catch(() => {}))));
  check('mobile_drawer_within_viewport', await drawer.evaluate(element => element.getBoundingClientRect().right <= innerWidth + 1 && element.getBoundingClientRect().left >= -1));
  await page.keyboard.press('Escape'); await drawer.waitFor({ state: 'hidden' });

  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.route(listRoute, route => route.fulfill({ status: 503, contentType: 'application/json', body: '{"error":"synthetic_read_failure"}' }));
  await refresh().click(); await panel.getByRole('alert').waitFor(); await ready();
  check('read_failure_preserves_confirmed_snapshot', await panel.locator('tbody tr').count() === 4 && (await panel.innerText()).includes('当前保留最后确认的快照'));
  await panel.screenshot({ path: output + '/verification_error.png' });
  await page.unroute(listRoute);
  await refresh().click(); await ready();

  detailRoute = `**/api/runtime/task-verifications/${second.verificationId}`;
  const wrong = structuredClone(second); wrong.graph.source = { ...source, runId: 'vertical-' + 'f'.repeat(32) };
  await page.route(detailRoute, route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(wrong) }));
  await refresh().click(); await panel.getByRole('alert').waitFor(); await ready();
  check('foreign_graph_rejected_and_previous_snapshot_preserved', await panel.locator('tbody tr').count() === 4 && !(await panel.innerText()).includes('f'.repeat(32)));
  await page.unroute(detailRoute);
  await refresh().click(); await ready();

  await page.route(listRoute, route => route.fulfill({ status: 200, contentType: 'application/json', body: '{"verifications":[]}' }));
  await page.reload(); await ready();
  check('empty_state_has_no_invented_conditions', (await panel.innerText()).includes('尚无已保存的证据核验') && await panel.locator('tbody tr').count() === 0);
  check('empty_state_get_does_not_create_snapshot', postBodies.length === 2);
  await panel.screenshot({ path: output + '/verification_empty.png' });
  await page.unroute(listRoute); await refresh().click(); await ready();

  const beforeOld = requests.filter(item => item.url.includes('/task-verifications')).length;
  const oldHealth = structuredClone(realHealth); delete oldHealth.capabilities.taskEvidenceVerification;
  await page.route(healthRoute, route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(oldHealth) }));
  await page.reload(); await page.getByRole('heading', { name: '受限观察任务报告', exact: true }).waitFor();
  await page.waitForTimeout(600);
  check('old_service_hides_panel_without_optional_requests', await panel.count() === 0 && requests.filter(item => item.url.includes('/task-verifications')).length === beforeOld);
  await page.unroute(healthRoute); await page.reload(); await ready();

  await page.route(healthRoute, route => route.fulfill({ status: 503, contentType: 'application/json', body: '{"error":"synthetic_disconnect"}' }));
  await page.waitForFunction(() => document.querySelector('.task-verification-panel')?.innerText.includes('运行时未连接'));
  check('disconnect_preserves_snapshot_and_disables_save', await panel.locator('tbody tr').count() === 4 && await save().isDisabled());
  check('disconnect_does_not_retry_post', postBodies.length === 2);
  await page.unroute(healthRoute);
  await page.waitForFunction(() => !document.querySelector('.task-verification-panel')?.innerText.includes('运行时未连接'));
  await ready();
  check('reconnect_keeps_same_source', page.url() === url && await panel.locator('tbody tr').count() === 4);

  const missions = (await (await page.request.get(base + '/api/runtime/missions')).json()).missions;
  const mission = missions.find(item => item.runId && !['running', 'paused'].includes(item.state));
  if (mission) {
    const missionUrl = `${base}/mission-report?source=runtime&view=replay&missionId=${mission.id}&runId=${mission.runId}`;
    await page.goto(missionUrl); await ready();
    check('mission_report_has_separate_read_only_verification', await panel.count() === 1 && page.url() === missionUrl && postBodies.length === 2);
    check('mission_panel_does_not_inherit_other_source_snapshot', !(await panel.innerText()).includes('执行事实核验：流程事实有支持'));
  }
  await page.goto(url); await ready();
  await panel.scrollIntoViewIfNeeded();
  check('all_posts_are_explicit_snapshot_saves', postBodies.length === 2 && postBodies.every(item => item.url === base + '/api/runtime/task-verifications' && Object.keys(item.body).every(key => ['source', 'requestId', 'previousVerificationId'].includes(key))));
  check('no_page_errors', errors.length === 0);
  check('no_unexpected_console_errors', consoleErrors.length === 0);
  return { passed: true, recordedAt: new Date().toISOString(), runtimeVersion: realHealth.version, scope: 'Existing historical artifacts only. Two explicit read-only verification snapshot POSTs; no image capture, inference, control, flight or mission mutation.', checks, source, verificationIds: [first.verificationId, second.verificationId], postBodies, errors, consoleErrors, screenshots: output };
  } finally {
    await page.unroute(listRoute); await page.unroute(healthRoute); if (detailRoute) await page.unroute(detailRoute);
    page.off('pageerror', onError); page.off('console', onConsole); page.off('request', onRequest);
  }
}
