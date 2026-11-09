"""Export observed feature rows. No invented future labels and no implicit train/test split."""
import argparse
import json
import math
from pathlib import Path

from .artifacts import observation, perception_result, depth_file
from .store import Store


def validate_splits(rows):
    assignments={}
    for row in rows:
        split=row.get('split','unassigned')
        if split not in ('train','calibration','test','unassigned'):
            raise ValueError('Invalid dataset split')
        if split=='unassigned':
            continue
        for key in ('routeGroup','runId','sourceImageSha256'):
            if not isinstance(row.get(key),str) or not row[key].strip():
                raise ValueError('Assigned splits require nonempty identifiers: '+key)
            identity=(key,row[key])
            if identity in assignments and assignments[identity]!=split:
                raise ValueError('Cross-split leakage: '+key)
            assignments[identity]=split


def export_rows(store, mid, route_group=None, split='unassigned'):
    rows=[]
    seen=set()
    for event in store.events(mid):
        if event['eventType']!='perception_diagnostic':
            continue
        result=event['payload']
        if result.get('backend')!='openclip' or not result.get('feature'):
            continue
        key=(result['observationId'],result['encoderVersion'])
        if key in seen:
            continue
        packet,_=observation(store,mid,result['observationId'])
        perception_result(store,result,packet)
        feature=result['feature']
        if (len(feature)!=result['featureDimension'] or
            not all(type(v) in (float,int) and math.isfinite(v) for v in feature)):
            raise ValueError('Invalid feature')
        if packet.get('depthSha256'):
            depth_file(store,packet)
        rows.append(dict(rowId=packet['observationId']+':'+result['encoderVersion'],
            missionId=mid,runId=packet['runId'],observationId=packet['observationId'],
            sceneVersion=packet['sceneVersion'],mapVersion=packet['mapVersion'],
            taskVersion=packet['taskVersion'],planVersion=packet.get('planVersion'),
            sensorTimestampNs=packet['sensorTimestampNs'],clockSessionId=packet['clockSessionId'],
            receivedMonotonicNs=packet['receivedMonotonicNs'],
            pose=packet['pose'],orientation=packet['orientation'],
            featureAvailableAtMonotonicNs=result['finishedMonotonicNs'],
            featureComputedMode=result['mode'],sourceMode=packet['sourceMode'],
            encoderVersion=result['encoderVersion'],feature=feature,
            sourceImageSha256=packet['sha256'],routeGroup=route_group,split=split,
            futureEventLabel=None,futureEvidenceLabel=None,labelStatus='not_reviewed',
            geometryInputCheck=packet.get('geometryInputCheck'),intrinsics=packet['intrinsics']))
        # Optional on old records; never infer a body trajectory from camera pose.
        for field in ('sensorVersion','homeVersion','runConfigId','runConfigDigest','commandVersion','taskIndex',
                    'poseSource','bodyEstimateBefore','bodyEstimateAfter','captureTiming','cameraExtrinsics'):
            if field in packet:
                rows[-1][field] = packet[field]
        rows[-1]['observationAvailableAtMonotonicNs'] = packet.get('workerReceivedMonotonicNs')
        seen.add(key)
    rows.sort(key=lambda r:int(r['sensorTimestampNs']))
    validate_splits(rows)
    return rows


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--data-root',required=True)
    parser.add_argument('--mission',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--route-group')
    parser.add_argument('--split',choices=['train','calibration','test','unassigned'],default='unassigned')
    args=parser.parse_args()
    output=Path(args.output)
    if output.exists():
        raise ValueError('Refusing to overwrite an existing dataset')
    rows=export_rows(Store(args.data_root),args.mission,args.route_group,args.split)
    if not rows:
        raise ValueError('No integrity-checked OpenCLIP features recorded; export not created')
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8') as stream:
        stream.write(''.join(json.dumps(row,ensure_ascii=False,allow_nan=False)+'\n' for row in rows))
    print(json.dumps(dict(rows=len(rows),split=args.split,labels='not_reviewed',output=str(output))))


if __name__=='__main__':
    main()
