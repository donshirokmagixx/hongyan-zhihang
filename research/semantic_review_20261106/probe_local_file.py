"""Check the embedded page in local Edge file mode, using a disposable profile."""
import html
import json
from pathlib import Path
import re
import subprocess
import tempfile

FOLDER=Path(__file__).resolve().parent;OUT=FOLDER/'validation_20261108'
EDGE=Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
probe=r'''<script>
setTimeout(() => {
 const checks = {};
 try {
  checks.workspaceRendered = !document.getElementById('review-workspace').hidden;
  checks.imageDecoded = document.getElementById('current-image').naturalWidth > 0;
  const data = JSON.parse(document.getElementById('review-data').textContent);
  const key = `autms.semantic-review.v1:${data.parentPackageSha256}:${data.parentTargetSpecHash}:${data.criterionSha256}`;
  const prior = localStorage.getItem(key);
  const field = document.querySelector('#condition-fields fieldset');
  const reason = field.querySelector('textarea');
  reason.value = '本地文件模式自动环境核验草稿，未作人工标签审核。';
  reason.dispatchEvent(new Event('input', {bubbles:true}));
  document.getElementById('save-draft').click();
  const saved = JSON.parse(localStorage.getItem(key));
  checks.localDraftSaved = saved.annotations.length === 1 && saved.annotations[0].verdict === 'unknown';
  checks.originBindingsSaved = saved.parentPackageSha256 === data.parentPackageSha256 && saved.criterionSha256 === data.criterionSha256;
  checks.humanApprovalStillOff = !document.getElementById('human-confirm').checked && document.getElementById('export-human').disabled;
  checks.cryptoAndBlobAvailable = typeof crypto.getRandomValues === 'function' && typeof URL.createObjectURL === 'function';
  if (prior === null) localStorage.removeItem(key); else localStorage.setItem(key, prior);
 } catch (error) { checks.error = String(error); }
 const passed = Object.keys(checks).length === 6 && Object.values(checks).every(value=>value === true);
 document.body.setAttribute('data-file-probe', JSON.stringify({passed,checks}));
}, 700);
</script>'''
source=(FOLDER/'workspace_v2/index.html').read_text(encoding='utf-8')
target=OUT/'local_file_probe.html';target.write_text(source.replace('</body>',probe+'</body>'),encoding='utf-8')
with tempfile.TemporaryDirectory(prefix='autms-review-edge-') as profile:
    command=[str(EDGE),'--headless','--disable-gpu','--no-first-run','--no-default-browser-check',
        '--disable-background-networking','--disable-component-update','--disable-sync',
        '--user-data-dir='+profile,'--dump-dom','--virtual-time-budget=2500',target.as_uri()]
    with (OUT/'local_file_dom.log').open('wb') as out,(OUT/'local_file_edge.log').open('wb') as err:
        result=subprocess.run(command,stdout=out,stderr=err,timeout=25,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
content=(OUT/'local_file_dom.log').read_text(encoding='utf-8',errors='replace')
match=re.search(r'data-file-probe="([^"]+)"',content)
record=json.loads(html.unescape(match.group(1))) if match else dict(passed=False,error='Local file probe did not complete')
record.update(exitCode=result.returncode,scope='Same embedded UI plus diagnostic probe; fresh local Edge profile, file URL, no human approval')
(OUT/'local_file_checks.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(record,ensure_ascii=False))
raise SystemExit(not record['passed'])
