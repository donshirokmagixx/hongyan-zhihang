"""Check handoff links and refresh the artifact manifest after memory writeback."""
import hashlib
import json
from pathlib import Path
import re

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
paths=[ROOT/'GLOSSARY.md',ROOT/'autms_runtime/README.md']
paths+=list((ROOT/'docs/memory').glob('*.md'))
paths+=[ROOT/'docs/memory/LOGS/2026-11-06-p20-evidence-foundation.md',
        FOLDER/'P2.0_任务证据与依赖核验协议.md',FOLDER/'P2.0_阶段验收与续接.md',
        ROOT/'research/mainline_20261020/实施进度.md']
broken=[];checked=0
for path in paths:
    text=path.read_text(encoding='utf-8')
    if path.name=='实施进度.md':text=text.split('## 2026-11-06 P1.12：',1)[0]
    for target in re.findall(r'!?\[[^\]]+\]\(([^)\n]+)\)',text):
        target=target.strip().strip('<>').split('#',1)[0]
        if not target or re.match(r'^[a-z]+://',target):continue
        resolved=Path(target)
        if not resolved.is_absolute():resolved=path.parent/resolved
        checked+=1
        if not resolved.exists():broken.append(dict(file=path.relative_to(ROOT).as_posix(),target=target))
record=dict(passed=not broken,linksChecked=checked,broken=broken,
    scope='Memory pages, new glossary/protocol/acceptance, runtime manual and current mainline section; historical mainline sections excluded')
(FOLDER/'docs_link_audit.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
assert not broken,broken
regression=json.loads((FOLDER/'checks/checks.json').read_text(encoding='utf-8'))
assert all(hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==sha for path,sha in regression['sourceSha256'].items())
browser=json.loads((FOLDER/'browser_acceptance.json').read_text(encoding='utf-8'))
assert browser['passed'] and all(value is True for value in browser['checks'].values())
progress=json.loads((FOLDER/'progress.json').read_text(encoding='utf-8'))
assert progress['state']=='complete'
manifest={p.relative_to(FOLDER).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
    for p in sorted(FOLDER.rglob('*')) if p.is_file() and '__pycache__' not in p.parts and p.name!='artifact_manifest.json'}
(FOLDER/'artifact_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(dict(passed=True,linksChecked=checked,stageComplete=True,sourceStillMatches=True)))
