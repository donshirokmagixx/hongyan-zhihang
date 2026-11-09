"""Read-only check of the prior promises, archive and current service identities."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import socket
import sys
import urllib.request

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
sys.path.insert(0,str(ROOT))
from autms_runtime.process_identity import identity

OLD=ROOT/'research/execution_verification_20261106'
DATA=ROOT/'research/mainline_20261020/runtime_data'
def read(path):return json.loads(path.read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def port(port):
    with socket.socket() as client:
        client.settimeout(.3);return client.connect_ex(('127.0.0.1',port))==0
def snapshot():
    current={}
    for path in sorted(DATA.rglob('*')):
        if not path.is_file():continue
        key=path.relative_to(DATA).as_posix()
        if key in ('runtime.sqlite3-shm','runtime.sqlite3-wal'):continue
        current[key]='ownership-lock-size:'+str(path.stat().st_size) if path.suffix=='.lock' else sha(path)
    return current

def audit():
    progress=read(OLD/'progress.json');review=read(OLD/'review_services.json')
    prior=read(OLD/'final_manifest.json');actual=snapshot()
    hashes=read(OLD/'checks/checks.json')['sourceSha256']
    record=dict(recordedAt=datetime.now(timezone.utc).isoformat(),
        previousStage=progress['stage'],previousState=progress['state'],previousVersion=progress['sourceVersion'],
        previousCommitment='Semantic evidence calibration and constrained recovery interfaces',
        remainingP20Closeout=[],newStage='P2.1A labels, global partition protocol and offline checks',
        modifiedPriorSource=[key for key,value in hashes.items() if sha(ROOT/key)!=value],
        dataDelta=dict(changed=[key for key in prior if key in actual and prior[key]!=actual[key]],
                       removed=sorted(set(prior)-set(actual)),added=sorted(set(actual)-set(prior))),
        ports={str(p):port(p) for p in (5174,5180,5181,5182,41451)},services={},
        newFlight=False,newCapture=False,newPaidApi=False,newTraining=False)
    for name,service in review['started'].items():
        expected=service['processIdentity'];current=identity(expected['pid'])
        record['services'][name]=dict(current=current,matchesPreviousIdentity=current==expected)
    if record['ports']['5180']:
        http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with http.open('http://127.0.0.1:5180/api/runtime/health',timeout=5) as response:health=json.load(response)
        record['runtimeHealth']=health
        record['runtimeMatchesPrevious']=health['instanceId']==review['runtimeInstance']
    record['noPriorArtifactChanges']=not any(record['dataDelta'].values())
    record['previousCloseoutComplete']=progress['state']=='complete' and not record['modifiedPriorSource']
    return record

if __name__=='__main__':
    result=audit()
    path=FOLDER/'context_audit.json'
    with path.open('x',encoding='utf-8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2)
    print(json.dumps(dict(previousComplete=result['previousCloseoutComplete'],dataUnchanged=result['noPriorArtifactChanges'],ports=result['ports'])))
