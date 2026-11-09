"""Post-browser read-only preservation and stage acceptance."""
import datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import socket
import sys
import urllib.request

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
sys.path.insert(0,str(ROOT))
from autms_runtime.process_identity import identity
spec=importlib.util.spec_from_file_location('p20_sources_audit',FOLDER/'accept_sources.py')
audit=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)

def read(path):return json.loads(path.read_text(encoding='utf-8'))
def save(name,value):
    (FOLDER/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
def occupied(port):
    with socket.socket() as sock:
        sock.settimeout(.3);return sock.connect_ex(('127.0.0.1',port))==0

checks=read(FOLDER/'checks/checks.json');frontend=read(FOLDER/'frontend_checks.json')
sources=read(FOLDER/'acceptance.json');browser=read(FOLDER/'browser_acceptance.json')
assert checks['passed'] and checks['sourceUnchangedDuringChecks'] and frontend['passed']
assert sources['status']=='passed' and browser['passed']
assert all(hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==sha for path,sha in checks['sourceSha256'].items())
app=ROOT/'uav_frontend_workspace/frontend_app'
assert all(hashlib.sha256((app/path).read_bytes()).hexdigest()==sha for path,sha in frontend['sourceSha256'].items())

before=read(FOLDER/'baseline.json');after=audit.snapshot_module().snapshot()
save('final_snapshot.json',after)
changed=[key for key in audit.STABLE_KEYS if before[key]!=after[key]]
assert not changed,changed
before_files=read(FOLDER/'before_manifest.json');after_files=audit.manifest()
save('final_manifest.json',after_files)
delta=audit.differences(before_files,after_files)
assert not delta['changed'] and not delta['removed'],delta
assert all(path.startswith('task_verifications/verification-') for path in delta['added']),delta
post_sources=read(FOLDER/'after_manifest.json')
assert all(after_files.get(key)==sha for key,sha in post_sources.items()),'Browser changed earlier frozen artifacts'
save('final_preservation.json',dict(passed=True,recordedAt=datetime.datetime.now(datetime.timezone.utc).isoformat(),
    stableKeys=list(audit.STABLE_KEYS),changedBaselineKeys=[],fileDelta=delta,
    originalMissionCount=len(after['missions']),originalEventCount=len(after['events']),
    originalObservationArtifacts=len(after['artifactHashes']),originalArchiveFiles=len(after['previousArchiveHashes']),
    sourceRecordsUnchanged=True,existingSnapshotsUnchanged=True,excludedVolatilePhysicalFiles=['runtime.sqlite3-shm','runtime.sqlite3-wal'],
    ownershipLocks='Existing size checked; active Windows byte-range locks not read'))

http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
with http.open('http://127.0.0.1:5180/api/runtime/health',timeout=5) as response:health=json.load(response)
review=read(FOLDER/'review_services.json')
assert health['version']=='0.4.17' and health['instanceId']==review['runtimeInstance']
assert health['pid']==review['started']['runtime']['processIdentity']['pid']
assert all(identity(item['processIdentity']['pid'])==item['processIdentity'] for item in review['started'].values())
assert not health['activeMissionId'] and not health['activeCameraJobId']
assert not any(health[key] for key in ('verticalPreflightPending','verticalTrialPending','motionCapturePending','observationTaskPending'))
assert not any(occupied(port) for port in (5181,5182,41451))
save('final_health.json',health)

progress=read(FOLDER/'progress.json')
progress.update(state='complete',completedAt=datetime.datetime.now(datetime.timezone.utc).isoformat(),
    completedScope='P2.0 evidence/dependency audit foundation only; calibrated semantics and recovery execution remain future work',
    checks=dict(ordinary=1004,ordinaryFailures=0,ordinarySkipped=1,native=531,nativeFailures=0,
                frontend=True,realSources=True,browserChecks=len(browser['checks']),preservation=True),
    evidence=['checks/checks.json','frontend_checks.json','acceptance.json','browser_acceptance.json','final_preservation.json','final_health.json'],
    resume=['Read project memory and check fresh service identity before any next operation',
            'Confirm Q13-Q15 model, recovery action scope and difficult cases; fix labels and evaluation protocol',
            'Then add calibrated semantic verification and constrained recovery interfaces without relabelling old records'])
progress.pop('checksSoFar',None);save('progress.json',progress)
save('artifact_manifest.json',{p.relative_to(FOLDER).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
    for p in sorted(FOLDER.rglob('*')) if p.is_file() and '__pycache__' not in p.parts and p.name!='artifact_manifest.json'})
print(json.dumps(dict(passed=True,stage='P2.0',browserChecks=len(browser['checks']),newSnapshots=len(delta['added']),
                     originalMissions=len(after['missions']),originalEvents=len(after['events']))))
