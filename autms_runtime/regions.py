"""Versioned candidate geometry. Data declares bounds; never grants flight authority."""
import copy
import hashlib
import json
import math
from pathlib import Path

AXES=('x','y','z')


def finite(value):
    return type(value) in (int,float) and math.isfinite(value)


def point(value):
    if not isinstance(value,dict) or set(value)!=set(AXES) or not all(finite(value[k]) and abs(value[k])<=1_000_000 for k in AXES):
        raise ValueError('路径点必须包含有限数值 x/y/z（NED 米，绝对值不超过 1000000）。')
    return [float(value[k]) for k in AXES]


def box(value):
    if (not isinstance(value,dict) or not all(isinstance(value.get(k),list) and len(value[k])==3 and
        all(finite(v) and abs(v)<=1_000_000 for v in value[k]) for k in ('min','max')) or
        not all(a<b for a,b in zip(value['min'],value['max']))):
        raise ValueError('Invalid 3D volume bounds')
    return value


def region_digest(region):
    return hashlib.sha256(json.dumps(region,sort_keys=True,separators=(',',':'),ensure_ascii=False,
        allow_nan=False).encode('utf-8')).hexdigest()


def validate_region(region):
    if (not isinstance(region,dict) or region.get('schemaVersion')!='1.0' or
        not all(isinstance(region.get(k),str) and region[k] for k in ('id','label','sceneVersion','mapVersion')) or
        region.get('frame')!='airsim_ned' or region.get('units')!='meters' or region.get('unlistedSpace')!='unknown'):
        raise ValueError('Unsupported region identity/coordinate/unknown-space policy')
    box(region.get('bounds'))
    ids=set()
    for group in ('freeVolumes','obstacleVolumes','noEntryVolumes','unknownVolumes'):
        volumes=region.get(group)
        if not isinstance(volumes,list) or len(volumes)>128:
            raise ValueError('Invalid/bounded volume list: '+group)
        for volume in volumes:
            box(volume)
            if not isinstance(volume.get('id'),str) or not volume['id'] or volume['id'] in ids:
                raise ValueError('Region volume IDs must be unique')
            ids.add(volume['id'])
    envelope=region.get('envelope')
    if (not isinstance(envelope,dict) or not all(finite(envelope.get(k)) and 0<=envelope[k]<=10
        for k in ('bodyRadiusMeters','localizationXYMeters','localizationZMeters','safetyMeters')) or
        envelope['bodyRadiusMeters']<=0 or envelope.get('reviewState') not in ('provisional','reviewed')):
        raise ValueError('Invalid body/localization envelope')
    review=region.get('review',{})
    if review.get('state') not in ('pending','reviewed') or not isinstance(review.get('evidenceRefs'),list):
        raise ValueError('Invalid region review state')
    if review['state']=='reviewed' and not review['evidenceRefs']:
        raise ValueError('Reviewed regions require review provenance')


def load_region(workspace,region_id):
    if not isinstance(region_id,str) or not region_id:
        raise ValueError('regionId must name a registered region')
    root=(Path(workspace)/'research/mainline_20261020/assets/regions').resolve()
    index=json.loads((root/'index.json').read_text(encoding='utf-8'))
    if index.get('schemaVersion')!='1.0':
        raise ValueError('Unsupported region registry')
    entries=[e for e in index['regions'] if e.get('id')==region_id]
    if len(entries)!=1:
        raise ValueError('Unknown or ambiguous regionId')
    file=(root/entries[0]['file']).resolve()
    file.relative_to(root)
    if file.stat().st_size>2_000_000:
        raise ValueError('Region asset too large')
    region=json.loads(file.read_text(encoding='utf-8'))
    validate_region(region)
    if region['id']!=region_id:
        raise ValueError('Region registry identity mismatch')
    return region


def list_regions(workspace):
    root=Path(workspace)/'research/mainline_20261020/assets/regions'
    index=json.loads((root/'index.json').read_text(encoding='utf-8'))
    result=[]
    for item in index['regions']:
        region=load_region(workspace,item['id'])
        result.append(dict(region=region,digest=region_digest(region)))
    return result


def interval(a,b,volume):
    """Exact slab intersection, including tangencies and zero-length segments."""
    lower,upper=0.,1.
    for i in range(3):
        delta=b[i]-a[i]
        if delta==0:
            if not volume['min'][i]<=a[i]<=volume['max'][i]: return None
        else:
            first=(volume['min'][i]-a[i])/delta
            last=(volume['max'][i]-a[i])/delta
            lower=max(lower,min(first,last))
            upper=min(upper,max(first,last))
            if lower>upper: return None
    return [lower,upper]


def expanded(volume,margins,sign=1):
    result=dict(min=[v-sign*m for v,m in zip(volume['min'],margins)],
                max=[v+sign*m for v,m in zip(volume['max'],margins)])
    return result if all(a<=b for a,b in zip(result['min'],result['max'])) else None


def uncovered(intervals):
    cursor=0.
    gaps=[]
    for lo,hi in sorted(intervals):
        if lo>cursor: gaps.append([cursor,lo])
        cursor=max(cursor,hi)
    if cursor<1: gaps.append([cursor,1.])
    return gaps


def check_path(region,waypoints,frame='airsim_ned'):
    validate_region(region)
    if frame!='airsim_ned': raise ValueError('仅支持明确的 airsim_ned 米坐标。')
    if not isinstance(waypoints,list) or not 2<=len(waypoints)<=64:
        raise ValueError('路径必须包含 2–64 个完整路径点。')
    points=[point(p) for p in waypoints]
    env=region['envelope']
    xy=env['bodyRadiusMeters']+env['localizationXYMeters']+env['safetyMeters']
    z=env['bodyRadiusMeters']+env['localizationZMeters']+env['safetyMeters']
    margins=[xy,xy,z]
    bounds=expanded(region['bounds'],margins,-1)
    segments=[]
    for index,(a,b) in enumerate(zip(points,points[1:])):
        reasons=[]
        hits=[]
        if bounds is None or not all(bounds['min'][i]<=p[i]<=bounds['max'][i] for p in (a,b) for i in range(3)):
            reasons.append('outside_region_envelope')
        for group,reason in (('obstacleVolumes','obstacle_intersection'),('noEntryVolumes','no_entry_intersection'),('unknownVolumes','explicit_unknown_intersection')):
            for volume in region[group]:
                overlap=interval(a,b,expanded(volume,margins))
                if overlap is not None:
                    reasons.append(reason)
                    hits.append(dict(volumeId=volume['id'],kind=group,interval=overlap))
        covered=[]
        for volume in region['freeVolumes']:
            safe=expanded(volume,margins,-1)
            overlap=interval(a,b,safe) if safe else None
            if overlap is not None: covered.append(overlap)
        gaps=uncovered(covered)
        if gaps: reasons.append('unverified_free_space')
        blocked=any(reason in reasons for reason in ('outside_region_envelope','obstacle_intersection','no_entry_intersection'))
        state='blocked' if blocked else ('unknown' if reasons else 'clear')
        segments.append(dict(index=index,state=state,reasons=sorted(set(reasons)),hits=hits,
            uncoveredIntervals=gaps,lengthMeters=math.sqrt(sum((y-x)**2 for x,y in zip(a,b)))))
    state='blocked' if any(s['state']=='blocked' for s in segments) else ('unknown' if any(s['state']=='unknown' for s in segments) else 'clear')
    gates=['read_only_path_diagnostic']
    if region['review']['state']!='reviewed': gates.append('region_review_pending')
    if env['reviewState']!='reviewed': gates.append('envelope_not_measured')
    return dict(schemaVersion='1.0',geometryState=state,segments=segments,waypoints=copy.deepcopy(waypoints),
        regionId=region['id'],regionDigest=region_digest(region),sceneVersion=region['sceneVersion'],mapVersion=region['mapVersion'],
        frame=frame,marginsMeters=dict(x=xy,y=xy,z=z),envelopeSource=copy.deepcopy(env),
        regionReview=region['review']['state'],executionEligible=False,controlApplied=False,executionMode='shadow',
        blockingReasons=gates,algorithm='piecewise_linear_aabb_slab_with_conservative_body_envelope_v1',
        scope='geometric diagnostic; no flight clearance, observed trajectory or completion evidence')
