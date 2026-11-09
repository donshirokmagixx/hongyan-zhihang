(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const hash = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
  const text = value => typeof value === 'string' && value.length > 0;
  const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const element = (tag, content, className) => { const node = document.createElement(tag); if (content !== undefined) node.textContent = content; if (className) node.className = className; return node; };
  const message = error => error instanceof Error ? error.message : String(error);
  const conditions = new Map();
  const rows = new Map();
  const annotations = new Map();
  const controls = new Map();
  const imageProblems = new Set();
  let data, storageKey, currentId, activeRows = [], dirty = false, returnTarget = null;

  function validateData(value) {
    if (!record(value) || value.schemaVersion !== '1.0' || !['parentPackageSha256', 'parentTargetSpecHash', 'criterionSha256'].every(key => hash(value[key]))) throw new Error('审核数据包或来源摘要不完整，请重新生成审核页。');
    if (!record(value.criterion) || value.criterion.authority !== 'user_confirmed' || value.criterion.scope !== 'required_region_only' || !text(value.criterion.definition)) throw new Error('缺少经用户确认的必要区域标准。');
    if (!Array.isArray(value.conditions) || value.conditions.length !== 3 || !Array.isArray(value.rows) || value.rows.length > 4096 || !Array.isArray(value.referenceIds) || !Array.isArray(value.groups)) throw new Error('审核图像、条件或分组格式不完整。');
    for (const condition of value.conditions) {
      if (!record(condition) || !['target_identity', 'required_region', 'image_quality'].includes(condition.id) || conditions.has(condition.id) || !text(condition.label) || !text(condition.help)) throw new Error('审核条件重复或缺失。');
      conditions.set(condition.id, condition);
    }
    for (const row of value.rows) {
      if (!record(row) || !text(row.rowId) || rows.has(row.rowId) || !hash(row.imageSha256) || !/^data:image\/(?:png|jpeg);base64,[A-Za-z0-9+/]+=*$/.test(row.imageDataUrl) || !Number.isInteger(row.width) || !Number.isInteger(row.height) || row.width < 1 || row.height < 1 || !record(row.source) || !['sample', 'reference'].includes(row.role) || typeof row.firstBatch !== 'boolean') throw new Error('图像编号、原图或来源格式不完整。');
      rows.set(row.rowId, row);
    }
    if (value.referenceIds.some(id => !rows.has(id) || rows.get(id).role !== 'reference') || new Set(value.referenceIds).size !== value.referenceIds.length) throw new Error('参考图像与当前数据包不一致。');
    const grouped = new Set();
    for (const group of value.groups) {
      if (!record(group) || !text(group.componentId) || !Array.isArray(group.rowIds)) throw new Error('只读分组格式不完整。');
      for (const id of group.rowIds) { if (!rows.has(id) || grouped.has(id)) throw new Error('只读分组存在重复或未知图像。'); grouped.add(id); }
    }
    if (grouped.size !== rows.size) throw new Error('只读分组未覆盖全部图像。');
  }

  function current() { return rows.get(currentId); }
  function key(rowId, condition) { return rowId + ':' + condition; }
  function valueFor(rowId, condition) { return annotations.get(key(rowId, condition)) || { rowId, imageSha256: rows.get(rowId).imageSha256, condition, verdict: 'unknown', reason: '', evidenceSufficient: false, roi: null }; }
  function validRoi(roi, row) { return Array.isArray(roi) && roi.length === 4 && roi.every(Number.isInteger) && roi[0] >= 0 && roi[1] >= 0 && roi[2] > 0 && roi[3] > 0 && roi[0] + roi[2] <= row.width && roi[1] + roi[3] <= row.height; }
  function validateAnnotation(value, requireReason, human) {
    const row = rows.get(value?.rowId);
    if (!record(value) || !row || value.imageSha256 !== row.imageSha256 || !conditions.has(value.condition) || !['satisfied', 'violated', 'unknown'].includes(value.verdict) || typeof value.reason !== 'string' || value.reason.length > 2000 || typeof value.evidenceSufficient !== 'boolean' || !Object.prototype.hasOwnProperty.call(value, 'roi')) throw new Error('保存的草稿与当前原图或审核条件不一致。');
    if (Object.keys(value).sort().join(',') !== 'condition,evidenceSufficient,imageSha256,reason,roi,rowId,verdict') throw new Error('草稿包含当前协议未定义的字段。');
    if (value.roi !== null) {
      const editable = Array.isArray(value.roi) && value.roi.length === 4 && value.roi.every(number => number === null || typeof number === 'number' && Number.isFinite(number));
      if (value.condition !== 'required_region' || value.verdict !== 'satisfied' || !editable) throw new Error('保存的区域草稿格式不完整，请清空区域后继续。');
      if (requireReason && !validRoi(value.roi, row)) throw new Error('导出前请补齐原图范围内的整数区域坐标；也可清空区域保留未完成草稿。');
    }
    if (value.verdict === 'unknown' && value.evidenceSufficient) throw new Error('未知判断不能标为证据充分。');
    if (requireReason && !value.reason.trim()) throw new Error('请为所有已编辑判断填写理由，或将未准备好的判断留在本机草稿。');
    if (human && value.verdict !== 'unknown' && !value.evidenceSufficient) throw new Error('人工审核包中的二值判断须明确勾选依据足够；证据不足时请改为未知。');
    if (human && value.verdict !== 'unknown' && imageProblems.has(value.rowId)) throw new Error('这张原图无法正确读取，不能批准二值判断；请先核对审核页数据包。');
    if (human && value.condition === 'required_region' && value.verdict === 'satisfied' && !value.roi) throw new Error('必要区域的有支持判断须填写矩形，或明确选择整图区域。');
  }
  function sortedAnnotations() { return data.rows.flatMap(row => data.conditions.flatMap(condition => { const value = annotations.get(key(row.rowId, condition.id)); return value ? [{ ...value, reason: value.reason.trim(), roi: value.roi && [...value.roi] }] : []; })); }
  function updateProgress() {
    const edited = new Set([...annotations.values()].map(value => value.rowId));
    $('review-progress').textContent = `已编辑 ${edited.size} / ${data.rows.length} 张图像，共 ${annotations.size} 项判断。${data.groups.length} 个只读连通分量。`;
    $('human-summary').textContent = `本次提交 ${annotations.size} 项已编辑判断；未编辑项保持待审核。每次导出使用新的请求编号。`;
    $('row-status').textContent = annotations.size && [...annotations.values()].some(value => value.rowId === currentId) ? '已编辑 · 尚未批准' : '未审核';
    $('export-human').disabled = !annotations.size || !$('reviewer-id').value.trim() || !$('human-confirm').checked;
    $('export-draft').disabled = !annotations.size;
    $('save-draft').disabled = !annotations.size;
  }
  function changed(condition, update) {
    const value = { ...valueFor(currentId, condition), ...update };
    if (value.verdict === 'unknown') value.evidenceSufficient = false;
    if (condition !== 'required_region' || value.verdict !== 'satisfied') value.roi = null;
    annotations.set(key(currentId, condition), value); dirty = true;
    $('human-confirm').checked = false;
    $('save-status').textContent = '有未保存修改';
    $('export-error').hidden = true;
    updateProgress(); updateRoi(false);
  }

  function buildConditions() {
    for (const condition of data.conditions) {
      const field = element('fieldset'); field.append(element('legend', condition.label));
      const help = element('p', condition.help, 'condition-definition'); help.id = `help-${condition.id}`; field.append(help);
      const options = element('div', undefined, 'verdict-options'); const radios = [];
      for (const [verdict, label] of [['satisfied', '有支持'], ['violated', '不满足'], ['unknown', '未知']]) {
        const wrap = element('label'); const input = element('input'); input.type = 'radio'; input.name = condition.id; input.value = verdict; input.setAttribute('aria-describedby', help.id); wrap.append(input, document.createTextNode(label)); options.append(wrap); radios.push(input);
        input.addEventListener('change', () => { changed(condition.id, { verdict }); const control = controls.get(condition.id); control.enough.disabled = verdict === 'unknown'; control.enough.checked = valueFor(currentId, condition.id).evidenceSufficient; updateRoi(true); });
      }
      field.append(options);
      const reasonLabel = element('label', '判断依据（导出时必填）', 'reason-label'); const reason = element('textarea'); reason.rows = 2; reason.maxLength = 2000; reason.placeholder = '写出可辨识结构、缺失部分，或无法判断的具体原因'; reason.addEventListener('input', () => changed(condition.id, { reason: reason.value })); reasonLabel.append(reason); field.append(reasonLabel);
      const sufficientLabel = element('label', undefined, 'sufficient-label'); const enough = element('input'); enough.type = 'checkbox'; sufficientLabel.append(enough, document.createTextNode('这些依据足以支持当前二值判断')); enough.addEventListener('change', () => changed(condition.id, { evidenceSufficient: enough.checked })); field.append(sufficientLabel);
      controls.set(condition.id, { radios, reason, enough }); $('condition-fields').append(field);
    }
  }
  function updateRoi(fillInputs) {
    const row = current(); if (!row) return;
    const value = valueFor(currentId, 'required_region'); const visible = value.verdict === 'satisfied';
    $('roi-editor').hidden = !visible; $('roi-actions').hidden = !visible;
    const roi = value.roi;
    if (fillInputs) ['x', 'y', 'w', 'h'].forEach((name, i) => { $(`roi-${name}`).value = roi && Number.isFinite(roi[i]) ? String(roi[i]) : ''; });
    const valid = visible && validRoi(roi, row);
    $('roi-overlay').hidden = !valid;
    if (valid) { $('roi-overlay').style.left = `${roi[0] / row.width * 100}%`; $('roi-overlay').style.top = `${roi[1] / row.height * 100}%`; $('roi-overlay').style.width = `${roi[2] / row.width * 100}%`; $('roi-overlay').style.height = `${roi[3] / row.height * 100}%`; }
    $('roi-error').textContent = !visible || roi === null ? '' : valid ? '' : `请填写整数坐标，宽高大于 0，且矩形须在 ${row.width} × ${row.height} 原图内。`;
  }
  function openImage(row, label) {
    returnTarget = document.activeElement; $('dialog-title').textContent = label; $('dialog-image').src = row.imageDataUrl; $('dialog-image').alt = label; $('dialog-caption').textContent = `${row.rowId} · ${row.width} × ${row.height} 原始像素`;
    $('image-dialog').showModal();
  }
  function renderRow() {
    const row = current();
    $('row-picker').value = currentId; $('position').textContent = `${activeRows.findIndex(item => item.rowId === currentId) + 1} / ${activeRows.length}`;
    $('previous').disabled = activeRows[0]?.rowId === currentId; $('next').disabled = activeRows[activeRows.length - 1]?.rowId === currentId;
    $('current-title').textContent = row.role === 'reference' ? '当前图像 · 参考原图' : '当前图像 · 查询原图';
    $('current-meta').textContent = `${row.sourceLabel || row.source.kind} · ${row.width} × ${row.height}`;
    $('current-image').src = row.imageDataUrl; $('current-image').alt = `待审核原图 ${row.rowId}`; $('image-status').textContent = '';
    const details = $('source-details'); details.replaceChildren();
    const group = data.groups.find(item => item.rowIds.includes(row.rowId));
    for (const [label, content] of [['图像编号', row.rowId], ['原图摘要', row.imageSha256], ['来源', row.source.kind], ['来源编号', row.source.id || '未记录'], ['采集运行', row.source.runId || '未记录'], ['只读分组', group?.componentId || '未记录'], ['分组说明', group?.summary || '空间、模板及近重复关系仍待审核'], ['身份依据', row.hints?.identityScope || '尚无逐图人工确认'], ['源包摘要', data.parentPackageSha256]]) { details.append(element('dt', label)); const dd = element('dd'); dd.append(element('code', String(content))); details.append(dd); }
    document.querySelectorAll('.assistant-hint').forEach(node => node.remove());
    if (row.hints?.assistantDraft) { const hint = element('details', undefined, 'assistant-hint'); hint.append(element('summary', '查看助手草稿（未采纳）'), element('pre', JSON.stringify(row.hints.assistantDraft, null, 2))); $('source-details').parentElement.append(hint); }
    for (const condition of data.conditions) { const value = valueFor(currentId, condition.id), control = controls.get(condition.id); control.radios.forEach(input => { input.checked = input.value === value.verdict; }); control.reason.value = value.reason; control.enough.checked = value.evidenceSufficient; control.enough.disabled = value.verdict === 'unknown'; }
    updateRoi(true); updateProgress();
  }
  function applyScope() {
    activeRows = data.rows.filter(row => $('scope').value === 'all' || row.firstBatch);
    if (!activeRows.length) { $('scope').value = 'all'; activeRows = data.rows; }
    const picker = $('row-picker'); picker.replaceChildren();
    activeRows.forEach((row, index) => { const option = element('option', `${index + 1}. ${row.sourceLabel || row.rowId}${row.role === 'reference' ? ' · 参考' : ''}`); option.value = row.rowId; picker.append(option); });
    if (!activeRows.some(row => row.rowId === currentId)) currentId = activeRows[0]?.rowId;
    if (currentId) renderRow();
  }
  function restoreDraft() {
    try {
      const raw = localStorage.getItem(storageKey); if (!raw) return;
      const saved = JSON.parse(raw);
      if (!record(saved) || saved.schemaVersion !== '1.0' || saved.parentPackageSha256 !== data.parentPackageSha256 || saved.parentTargetSpecHash !== data.parentTargetSpecHash || saved.criterionSha256 !== data.criterionSha256 || !Array.isArray(saved.annotations) || saved.annotations.length > data.rows.length * 3) throw new Error('本机草稿与当前数据来源不一致。');
      const checked = new Map();
      saved.annotations.forEach(value => { validateAnnotation(value, false, false); const id = key(value.rowId, value.condition); if (checked.has(id)) throw new Error('本机草稿含重复判断。'); checked.set(id, value); });
      checked.forEach((value, id) => annotations.set(id, value)); $('save-status').textContent = '已恢复本机草稿';
    } catch (error) { $('storage-error').hidden = false; $('storage-error').textContent = `无法读取本机草稿：${message(error)} 当前从未批准状态开始；旧内容未被覆盖。`; }
  }
  function saveDraft() {
    try {
      const list = sortedAnnotations(); list.forEach(value => validateAnnotation(value, false, false));
      const raw = JSON.stringify({ schemaVersion: '1.0', parentPackageSha256: data.parentPackageSha256, parentTargetSpecHash: data.parentTargetSpecHash, criterionSha256: data.criterionSha256, annotations: list });
      localStorage.setItem(storageKey, raw); if (localStorage.getItem(storageKey) !== raw) throw new Error('写入后未能读回同一草稿。');
      dirty = false; $('save-status').textContent = '已保存本机草稿'; $('storage-error').hidden = true;
    } catch (error) { $('storage-error').hidden = false; $('storage-error').textContent = `本机草稿未保存：${message(error)} 可继续编辑或导出文件保留进度。`; }
  }
  function exportReview(mode) {
    try {
      const list = sortedAnnotations(); if (!list.length) throw new Error('尚无已编辑判断，请先填写至少一项理由。');
      list.forEach(value => validateAnnotation(value, true, mode === 'human_review'));
      const human = mode === 'human_review', reviewerId = $('reviewer-id').value.trim();
      if (human && (!reviewerId || !$('human-confirm').checked)) throw new Error('请填写审核者标识，并明确确认已亲自逐项核对。');
      const bytes = new Uint8Array(16); crypto.getRandomValues(bytes);
      const payload = { schemaVersion: '1.0', requestId: 'review-' + [...bytes].map(value => value.toString(16).padStart(2, '0')).join(''), parentPackageSha256: data.parentPackageSha256, parentTargetSpecHash: data.parentTargetSpecHash, criterionSha256: data.criterionSha256, mode, reviewer: { kind: human ? 'human' : 'assistant', id: human ? reviewerId : null, reviewedAt: human ? new Date().toISOString() : null }, reviewAcknowledged: human, annotations: list };
      const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }));
      const link = element('a'); link.href = url; link.download = `${human ? '人工审核包' : '审核草稿'}_${payload.requestId}.json`; document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 30000);
      $('export-error').hidden = true; $('save-status').textContent = human ? '已导出人工审核包 · 未放行校准' : '已导出 assistant／pending 草稿';
    } catch (error) { $('export-error').hidden = false; $('export-error').textContent = `暂不能导出：${message(error)}`; $('export-error').scrollIntoView({ block: 'nearest' }); }
  }

  try {
    data = JSON.parse($('review-data').textContent); validateData(data);
    storageKey = `autms.semantic-review.v1:${data.parentPackageSha256}:${data.parentTargetSpecHash}:${data.criterionSha256}`;
    $('region-criterion').textContent = `已确认的必要区域：${data.criterion.definition}。`;
    $('scope').options[0].textContent = `首批 ${data.rows.filter(row => row.firstBatch).length} 张`; $('scope').options[1].textContent = `全部 ${data.rows.length} 张`;
    buildConditions(); restoreDraft();
    for (const [index, id] of data.referenceIds.entries()) { const row = rows.get(id), figure = element('figure'), button = element('button'); button.type = 'button'; button.setAttribute('aria-label', `放大参考图 ${index + 1}`); const image = element('img'); image.src = row.imageDataUrl; image.alt = `已确认身份的参考图 ${index + 1}`; button.append(image); button.addEventListener('click', () => openImage(row, `参考图 ${index + 1}`)); figure.append(button, element('figcaption', `参考 ${index + 1} · 身份依据`)); $('references').append(figure); }
    if (!data.rows.length) { throw new Error('当前审核包没有图像。请重新生成包含原图的数据包。'); }
    applyScope(); $('review-workspace').hidden = false;
    $('scope').addEventListener('change', applyScope); $('row-picker').addEventListener('change', event => { currentId = event.target.value; renderRow(); });
    for (const [name, direction] of [['previous', -1], ['next', 1]]) $(name).addEventListener('click', () => { const i = activeRows.findIndex(row => row.rowId === currentId); if (activeRows[i + direction]) { currentId = activeRows[i + direction].rowId; renderRow(); } });
    $('current-image').addEventListener('error', () => { imageProblems.add(currentId); $('image-status').textContent = '原图无法解码，请保留未知判断并重新生成审核页。'; });
    $('current-image').addEventListener('load', () => { const img = $('current-image'), row = current(); if (img.naturalWidth !== row.width || img.naturalHeight !== row.height) { imageProblems.add(currentId); $('image-status').textContent = '原图尺寸与清单不一致；请勿批准，先核对数据包。'; } else imageProblems.delete(currentId); });
    $('enlarge-current').addEventListener('click', () => openImage(current(), '当前原图'));
    $('close-dialog').addEventListener('click', () => $('image-dialog').close()); $('image-dialog').addEventListener('close', () => returnTarget?.isConnected && returnTarget.focus());
    $('image-dialog').addEventListener('click', event => { if (event.target !== $('image-dialog')) return; const bounds = event.target.getBoundingClientRect(); if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) event.target.close(); });
    $('review-form').addEventListener('submit', event => event.preventDefault());
    for (const name of ['x', 'y', 'w', 'h']) $(`roi-${name}`).addEventListener('input', () => { const raw = ['x', 'y', 'w', 'h'].map(field => $(`roi-${field}`).value); changed('required_region', { roi: raw.every(value => value === '') ? null : raw.map(value => value === '' ? null : Number(value)) }); });
    $('whole-image').addEventListener('click', () => { changed('required_region', { roi: [0, 0, current().width, current().height] }); updateRoi(true); });
    $('clear-roi').addEventListener('click', () => { changed('required_region', { roi: null }); updateRoi(true); });
    $('save-draft').addEventListener('click', saveDraft); $('export-draft').addEventListener('click', () => exportReview('draft')); $('export-human').addEventListener('click', () => exportReview('human_review'));
    $('reviewer-id').addEventListener('input', () => { $('human-confirm').checked = false; updateProgress(); }); $('human-confirm').addEventListener('change', updateProgress);
    window.addEventListener('beforeunload', event => { if (dirty) { event.preventDefault(); event.returnValue = ''; } });
  } catch (error) { $('fatal-error').hidden = false; $('fatal-error').textContent = `无法打开审核工作区：${message(error)}`; }
})();
