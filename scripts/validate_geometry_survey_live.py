"""Read-only preservation audit around a main-service historical RGBD survey."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
from validate_path_geometry_live import snapshot,get,DATA


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',required=True)
    parser.add_argument('--baseline',action='store_true')
    parser.add_argument('--mission-id')
    parser.add_argument('--survey-id')
    args=parser.parse_args()
    folder=Path(args.output).resolve(); folder.mkdir(parents=True,exist_ok=True)
    current=snapshot()
    if args.baseline:
        file=folder/'baseline.json'
        if file.exists(): raise RuntimeError('Baseline already exists')
        file.write_text(json.dumps(current,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(dict(saved=True,missions=len(current['missions']),events=len(current['events']),sourceArtifacts=len(current['artifactHashes']))))
        return
    before=json.loads((folder/'baseline.json').read_text(encoding='utf-8'))
    checks={k:all(current[k].get(key)==value for key,value in before[k].items()) for k in ('missions','events','diagnostics','artifactHashes')}
    checks.update(sceneIdentityUnchanged=current['scene']==before['scene'],perceptionPidUnchanged=
        current['services']['perception']['pid']==before['services']['perception']['pid'],
        versionsReady=all(current['services'][k]['version']=='0.4.5' for k in ('runtime','executor')),
        idle=current['leaseCount']==0 and not current['services']['runtime'].get('surveyPending'))
    evidence=get('/api/runtime/missions/'+args.mission_id+'/surveys/'+args.survey_id)
    record,dossier=evidence['survey'],evidence['dossier']
    mission=get('/api/runtime/missions/'+args.mission_id)
    checks.update(historicalSourcesOnly=dossier['summary']['observationCount']==3 and dossier['summary']['uniqueViewCount']==1,
        noFlightClearance=record['executionEligible'] is False and record['controlApplied'] is False and dossier['reviewState']=='pending',
        viewsUnconfirmed=record['summary']['unknownCount']==record['summary']['candidateCount'],
        noCaptureOrModelCostsChanged=current['missions'][args.mission_id]==before['missions'][args.mission_id],
        unknownTask=mission['result']['mission_success']=='unknown',
        reviewBound=bool(record['reviews']) and all(r['evidenceSha256']==record['artifactSha256'] for r in record['reviews']))
    path=DATA/'missions'/args.mission_id/'surveys'/args.survey_id/'dossier.json'
    checks['artifactHashMatches']=hashlib.sha256(path.read_bytes()).hexdigest()==record['artifactSha256']
    with sqlite3.connect((DATA/'runtime.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        survey_count=db.execute('SELECT COUNT(*) FROM geometry_surveys').fetchone()[0]
    result=dict(passed=all(checks.values()),checks=checks,after=current,survey=evidence,
        counts=dict(missions=len(current['missions']),events=len(current['events']),surveys=survey_count,sourceArtifacts=len(current['artifactHashes'])))
    (folder/'preservation_and_live_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(passed=result['passed'],checks=checks,counts=result['counts'])))
    if not result['passed']: raise RuntimeError('Survey live audit failed')


if __name__=='__main__': main()
