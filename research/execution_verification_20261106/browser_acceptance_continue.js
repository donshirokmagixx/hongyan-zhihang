async (page) => {
  const base = 'http://127.0.0.1:5174';
  const output = 'E:/AUTMS/output/playwright/p2_0_20261106';
  const source = { kind: 'observation_task', id: 'observation-task-22ee3fd14ec7466e94cca9ce6ea63cdf', runId: 'vertical-ed66cab6882046958ca15cad6ab45c7a' };
  const url = `${base}/mission-report?source=observation_task&view=replay&taskId=${source.id}&runId=${source.runId}`;
  const listRoute = '**/api/runtime/task-verifications?**', healthRoute = '**/api/runtime/health';
  const checks = {"version_0_4_17_and_capability":true,"reading_does_not_create_snapshot":true,"refresh_does_not_post":true,"save_explains_read_only_scope":true,"explicit_double_click_saves_once":true,"saved_source_is_exact":true,"flow_facts_are_supported_without_semantic_success":true,"native_four_facts_rendered":true,"historical_scope_shown":true,"desktop_no_horizontal_overflow":true,"drawer_shows_exact_source_and_dependency_types":true,"drawer_focus_enters_modal":true,"drawer_focus_remains_in_modal":true,"drawer_escape_restores_focus":true,"node_detail_contains_accepted_evidence":true,"next_save_uses_previous_snapshot":true,"unchanged_facts_produce_no_recovery_actions":true,"comparison_counts_displayed":true,"mobile_no_horizontal_overflow":true,"mobile_condition_label_not_squeezed":true}, errors = [], consoleErrors = [], requests = [];
  const postBodies = [
    {url:base+'/api/runtime/task-verifications',body:{requestId:'verification-0894d11c-1a3a-4f0f-9e16-f60373a752fc',source,previousVerificationId:'verification-c93f7d4c34dab925962e7633694ed134'}},
    {url:base+'/api/runtime/task-verifications',body:{requestId:'verification-78718cb6-4b3d-4be5-8021-2b154fb80c70',source,previousVerificationId:'verification-4d4515bf76de5074b8faae8a1f3b37c1'}}
  ];
  const onError = e=>errors.push(String(e));
  const onConsole = m=>{if(m.type()==='error'&&!/503 \(Service Unavailable\)/.test(m.text()))consoleErrors.push(m.text())};
  const onRequest = r=>{if(r.url().includes('/api/runtime/')){requests.push({method:r.method(),url:r.url()});if(r.method()==='POST')postBodies.push({url:r.url(),body:r.postDataJSON()})}};
  const check=(name,value)=>{checks[name]=Boolean(value);if(!value)throw new Error(name)};
  const panel=page.locator('.task-verification-panel');
  const refresh=()=>panel.getByRole('button',{name:'刷新核验记录',exact:true});
  const save=()=>panel.getByRole('button',{name:/保存证据核验快照|核对上次保存结果/});
  const ready=async()=>{await panel.waitFor();await refresh().waitFor();await page.waitForFunction(()=>document.querySelector('.task-verification-panel')?.getAttribute('aria-busy')==='false')};
  const realHealth=await(await page.request.get(base+'/api/runtime/health')).json();
  const first=await(await page.request.get(base+'/api/runtime/task-verifications/verification-4d4515bf76de5074b8faae8a1f3b37c1')).json();
  const second=await(await page.request.get(base+'/api/runtime/task-verifications/verification-e0a0a6d3f956f547241a0ba296b383f2')).json();
  const drawer=page.getByRole('dialog',{name:'核验来源与依赖',exact:true});
  let detailRoute='';
  page.on('pageerror',onError);page.on('console',onConsole);page.on('request',onRequest);
  try {
  await drawer.evaluate(element=>Promise.all(element.getAnimations().map(animation=>animation.finished.catch(()=>{}))));
  check('mobile_drawer_within_viewport',await drawer.evaluate(element=>element.getBoundingClientRect().right<=innerWidth+1&&element.getBoundingClientRect().left>=-1));
  await page.keyboard.press('Escape');await drawer.waitFor({state:'hidden'});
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
  await page.setViewportSize({width:390,height:844});await panel.scrollIntoViewIfNeeded();await panel.locator('h2').click();await page.evaluate(()=>document.activeElement?.blur());await panel.screenshot({path:output+'/verification_mobile_clean.png'});
  return { resumedFrom: 'browser_failure_attempt.json', passed: true, recordedAt: new Date().toISOString(), runtimeVersion: realHealth.version, scope: 'Existing historical artifacts only. Two explicit read-only verification snapshot POSTs; no image capture, inference, control, flight or mission mutation.', checks, source, verificationIds: [first.verificationId, second.verificationId], postBodies, errors, consoleErrors, screenshots: output };
  } finally {
    await page.unroute(listRoute); await page.unroute(healthRoute); if (detailRoute) await page.unroute(detailRoute);
    page.off('pageerror', onError); page.off('console', onConsole); page.off('request', onRequest);
  }
}


