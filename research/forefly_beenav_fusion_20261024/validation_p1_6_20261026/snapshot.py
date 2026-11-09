"""Read-only acceptance snapshot. Run from E:/AUTMS; no AirSim writes."""
import datetime
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import urllib.request

WORKSPACE=Path(__file__).resolve().parents[3]
ROOT=WORKSPACE/'research/mainline_20261020/runtime_data'
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def digest(value):
    return hashlib.sha256(value).hexdigest()
def snapshot():
    result=dict(recordedAt=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
                workspace=str(WORKSPACE),services={})
    for name,port,prefix in [('runtime',5180,'runtime'),('executor',5182,'executor'),('perception',5181,'perception')]:
        try:
            with HTTP.open('http://127.0.0.1:'+str(port)+'/api/'+prefix+'/health',timeout=2) as response:
                result['services'][name]=json.load(response)
        except OSError:
            result['services'][name]=dict(available=False)
    with sqlite3.connect((ROOT/'runtime.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        for table,key in [('missions','id'),('events','seq'),('execution_diagnostics','id'),('geometry_surveys','id')]:
            rows=db.execute('SELECT * FROM '+table).fetchall()
            result[table]={str(row[0]):digest(json.dumps(row,ensure_ascii=False).encode('utf-8')) for row in rows}
        result['leaseCount']=db.execute('SELECT count(*) FROM control_lease').fetchone()[0]
        exists=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='camera_jobs'").fetchone()
        result['cameraJobs']=[json.loads(row[0]) for row in db.execute('SELECT data FROM camera_jobs')] if exists else []
    files=[p for p in (ROOT/'missions').rglob('*') if p.is_file() and 'observations' in p.parts]
    result['artifactHashes']={str(p.relative_to(ROOT)):digest(p.read_bytes()) for p in sorted(files)}
    settings=Path.home()/'Documents/AirSim/settings.json'
    result['globalSettingsSha256']=digest(settings.read_bytes())
    command="Get-CimInstance Win32_Process -Filter \"Name='CityEnviron.exe'\" | Select-Object ProcessId,ExecutablePath,CreationDate | ConvertTo-Json -Compress"
    raw=subprocess.check_output(['powershell.exe','-NoProfile','-Command',command],text=True,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).strip()
    result['scene']=json.loads(raw) if raw else None
    return result

if __name__=='__main__':
    destination=Path(__file__).with_name(sys.argv[1]+'.json')
    data=snapshot()
    destination.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(file=str(destination),missions=len(data['missions']),events=len(data['events']),
        artifacts=len(data['artifactHashes']),leases=data['leaseCount'],cameraJobs=len(data['cameraJobs']),
        versions={k:v.get('version') for k,v in data['services'].items()})))
