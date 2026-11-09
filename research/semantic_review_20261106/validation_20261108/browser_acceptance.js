async (page) => {
  const url = 'http://127.0.0.1:59226/';
  const output = 'E:/AUTMS/research/semantic_review_20261106/validation_20261108';
  const checks = {}, errors = [], requests = [];
  const check = (name, value) => { checks[name] = Boolean(value); if (!value) throw new Error(name); };
  const onError = error => errors.push(String(error));
  const onRequest = request => { if (/^https?:/.test(request.url())) requests.push({method:request.method(),url:request.url()}); };
  page.on('pageerror',onError);page.on('request',onRequest);
  let storageKey,originalDraft;
  const fillReason = (target, condition, text) => target.locator(`#condition-fields fieldset`).filter({has:target.locator(`input[name="${condition}"]`)}).locator('textarea').fill(text);
  const select = (target, condition, verdict) => target.locator(`input[name="${condition}"][value="${verdict}"]`).check();
  const ready = async target => { await target.locator('#review-workspace').waitFor({state:'visible'}); await target.waitForFunction(()=>document.getElementById('current-image').complete && document.getElementById('current-image').naturalWidth>0); };
  try {
    await page.setViewportSize({width:1440,height:1050});await page.goto(url);await ready(page);
    const data = await page.evaluate(()=>JSON.parse(document.getElementById('review-data').textContent));
    storageKey=`autms.semantic-review.v1:${data.parentPackageSha256}:${data.parentTargetSpecHash}:${data.criterionSha256}`;
    originalDraft=await page.evaluate(key=>localStorage.getItem(key),storageKey);
    check('real_package_74_rows_7_priority_3_references',data.rows.length===74 && data.rows.filter(row=>row.firstBatch).length===7 && data.referenceIds.length===3);
    check('criterion_user_confirmed_without_preapproved_labels',data.criterion.authority==='user_confirmed' && await page.locator('#human-confirm').isChecked()===false && await page.locator('#export-human').isDisabled());
    check('references_decode_original_images',await page.locator('#references img').evaluateAll(images=>images.length===3&&images.every(image=>image.complete&&image.naturalWidth>0)));
    check('desktop_no_horizontal_overflow',await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    check('no_automatic_annotations', (await page.locator('#review-progress').innerText()).includes('共 0 项判断'));
    await page.screenshot({path:output+'/review_desktop.png',fullPage:true});

    const first=await page.locator('#row-picker').inputValue();
    await fillReason(page,'target_identity','自动化验收草稿：本次仅检查导出与来源绑定，未作人工身份审核。');
    await page.locator('#next').click();
    check('switching_rows_does_not_inherit_annotations',await page.locator('input[name="target_identity"][value="unknown"]').isChecked() && await page.locator('#condition-fields fieldset').first().locator('textarea').inputValue()==='');
    await page.locator('#previous').click();
    check('returning_restores_row_draft',await page.locator('#row-picker').inputValue()===first && (await page.locator('#condition-fields fieldset').first().locator('textarea').inputValue()).includes('自动化验收草稿'));
    await select(page,'required_region','satisfied');await fillReason(page,'required_region','自动化验收草稿：只检查原像素ROI表单，不批准此图区域。');
    await page.locator('#roi-w').fill('20');await page.locator('#roi-h').fill('20');
    check('partial_roi_is_invalid_not_implicit_zero',(await page.locator('#roi-error').innerText()).includes('整数坐标') && !(await page.locator('#roi-overlay').isVisible()));
    await page.locator('#save-draft').click();
    check('partial_roi_saves_as_unapproved_local_draft',(await page.locator('#save-status').innerText()).includes('已保存'));
    await page.reload();await ready(page);
    const partial=await page.evaluate(key=>JSON.parse(localStorage.getItem(key)).annotations.find(value=>value.condition==='required_region'),storageKey);
    check('partial_roi_nulls_survive_reload',partial.roi[0]===null&&partial.roi[1]===null&&partial.roi[2]===20&&partial.roi[3]===20);
    await page.locator('#export-draft').click();
    check('partial_roi_cannot_export_as_legal_coordinates',(await page.locator('#export-error').innerText()).includes('补齐'));
    await page.locator('#whole-image').click();
    const expected=data.rows.find(row=>row.rowId===first);
    check('whole_image_is_explicit_original_pixel_roi',await page.locator('#roi-x').inputValue()==='0'&&await page.locator('#roi-w').inputValue()===String(expected.width)&&await page.locator('#roi-h').inputValue()===String(expected.height));
    const downloadPromise=page.waitForEvent('download');await page.locator('#export-draft').click();const download=await downloadPromise;await download.saveAs(output+'/draft_export.json');
    const draft=await page.evaluate(async()=>{const anchor=document.createElement('a');return document.getElementById('save-status').textContent;});
    check('real_page_exports_draft_only',draft.includes('assistant／pending'));
    check('actual_human_export_remains_disabled',await page.locator('#export-human').isDisabled());

    await page.locator('#enlarge-current').click();
    check('dialog_focus_enters_and_keyboard_traps',await page.locator('#image-dialog').evaluate(dialog=>dialog.open&&dialog.contains(document.activeElement)));
    await page.keyboard.press('Tab');await page.keyboard.press('Shift+Tab');
    check('dialog_focus_stays_inside',await page.locator('#image-dialog').evaluate(dialog=>dialog.contains(document.activeElement)));
    await page.keyboard.press('Escape');
    check('dialog_escape_restores_trigger',await page.locator('#enlarge-current').evaluate(button=>document.activeElement===button));
    await page.setViewportSize({width:390,height:844});await page.locator('#current-title').scrollIntoViewIfNeeded();
    check('mobile_no_horizontal_overflow',await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    await page.locator('#enlarge-current').click();
    check('mobile_dialog_within_viewport',await page.locator('#image-dialog').evaluate(dialog=>{const b=dialog.getBoundingClientRect();return b.left>=-1&&b.right<=innerWidth+1;}));
    await page.keyboard.press('Escape');await page.locator('#current-title').click();await page.evaluate(()=>document.activeElement?.blur());
    await page.screenshot({path:output+'/review_mobile.png',fullPage:true});

    const badStorage=await page.context().newPage();
    await badStorage.addInitScript(()=>{Storage.prototype.setItem=function(){throw new Error('synthetic-storage-denied')};});
    await badStorage.goto(url);await ready(badStorage);await fillReason(badStorage,'target_identity','临时页存储失败测试，不写入真实标签。');await badStorage.locator('#save-draft').click();
    check('storage_failure_keeps_input_and_offers_export',(await badStorage.locator('#storage-error').innerText()).includes('可继续编辑或导出')&&(await badStorage.locator('#condition-fields fieldset').first().locator('textarea').inputValue()).includes('存储失败测试'));
    await badStorage.close();

    // Use a separate synthetic document. Its hashes and row IDs cannot import
    // against the real package, and no human-approved download is written.
    const syntheticHtml=await page.evaluate(()=>{
      const doc=document.cloneNode(true),value=JSON.parse(doc.getElementById('review-data').textContent);
      value.parentPackageSha256='a'.repeat(64);value.parentTargetSpecHash='b'.repeat(64);value.criterionSha256='c'.repeat(64);
      const row=value.rows[0];row.rowId='synthetic-review-row';row.imageSha256='d'.repeat(64);row.role='reference';row.firstBatch=true;row.source={kind:'synthetic_fixture',id:'synthetic-source',runId:'synthetic-run'};row.sourceLabel='合成测试数据';row.hints={identityScope:'synthetic_only'};
      value.rows=[row];value.referenceIds=[row.rowId];value.groups=[{componentId:'synthetic-group',rowIds:[row.rowId],summary:'synthetic_only'}];
      doc.getElementById('condition-fields').replaceChildren();doc.getElementById('references').replaceChildren();doc.getElementById('review-data').textContent=JSON.stringify(value);return '<!doctype html>'+doc.documentElement.outerHTML;
    });
    const synthetic=await page.context().newPage();const syntheticUrl=url+'synthetic-review';await synthetic.route(syntheticUrl,route=>route.fulfill({status:200,contentType:'text/html; charset=utf-8',body:syntheticHtml}));await synthetic.goto(syntheticUrl);await ready(synthetic);
    await select(synthetic,'target_identity','satisfied');await fillReason(synthetic,'target_identity','合成接口测试，不属于任何真实人工审核。');await synthetic.locator('#human-export').evaluate(details=>details.open=true);await synthetic.locator('#reviewer-id').fill('synthetic-operator');await synthetic.locator('#human-confirm').check();await synthetic.locator('#export-human').click();
    check('synthetic_binary_human_requires_evidence',(await synthetic.locator('#export-error').innerText()).includes('依据足够'));
    await synthetic.locator('#condition-fields fieldset').first().locator('input[type="checkbox"]').check();
    check('editing_resets_human_acknowledgment',await synthetic.locator('#human-confirm').isChecked()===false);
    await select(synthetic,'required_region','satisfied');await fillReason(synthetic,'required_region','合成接口测试中的区域正例。');await synthetic.locator('#condition-fields fieldset').nth(1).locator('input[type="checkbox"]').check();await synthetic.locator('#human-confirm').check();await synthetic.locator('#export-human').click();
    check('synthetic_positive_region_requires_roi',(await synthetic.locator('#export-error').innerText()).includes('填写矩形'));
    await synthetic.locator('#whole-image').click();await synthetic.locator('#human-confirm').check();
    await synthetic.evaluate(()=>{window.__syntheticPayloads=[];URL.createObjectURL=function(blob){window.__syntheticPayloads.push(blob.text());return 'blob:synthetic-disabled-download'};HTMLAnchorElement.prototype.click=function(){};});
    await synthetic.locator('#export-human').click();
    const human=await synthetic.evaluate(async()=>JSON.parse(await window.__syntheticPayloads[0]));
    check('synthetic_human_payload_has_exact_schema',Object.keys(human).sort().join(',')==='annotations,criterionSha256,mode,parentPackageSha256,parentTargetSpecHash,requestId,reviewAcknowledged,reviewer,schemaVersion'&&human.mode==='human_review'&&human.reviewAcknowledged===true&&human.reviewer.kind==='human'&&human.annotations.every(item=>item.rowId==='synthetic-review-row'));
    check('synthetic_payload_never_matches_real_package',human.parentPackageSha256!==data.parentPackageSha256&&human.annotations.every(item=>!data.rows.some(row=>row.rowId===item.rowId)));
    await synthetic.close();
    check('no_page_errors',errors.length===0);
    check('no_runtime_or_external_requests',requests.every(request=>{const target=new URL(request.url);return request.method==='GET'&&target.origin===new URL(url).origin&&['/','/favicon.ico'].includes(target.pathname);}));
    return {passed:true,dateAsiaShanghai:'2026-11-08',checks,errors,requests,draftExport:output+'/draft_export.json',scope:'One actual assistant draft export; human validation only in non-importable synthetic page, no real human approval or network APIs.'};
  } finally {
    if (storageKey && await page.locator('#save-draft').isEnabled().catch(()=>false)) await page.locator('#save-draft').click();
    if(storageKey)await page.evaluate(({key,original})=>{if(original===null)localStorage.removeItem(key);else localStorage.setItem(key,original);},{key:storageKey,original:originalDraft});
    page.off('pageerror',onError);page.off('request',onRequest);
    await page.reload().catch(()=>{});
  }
}
