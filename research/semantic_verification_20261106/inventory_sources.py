"""P2.1 bounded inventory: original files + SQLite mode=ro, no service or model.

Only new JSON inventories are written beside this script.  No Store/Runtime,
AirSim, HTTP client, image encoder, feature extractor or model is imported.
"""
import ast
from collections import Counter, defaultdict
import datetime
import hashlib
import json
from pathlib import Path
import sqlite3
import struct


FOLDER = Path(__file__).resolve().parent
ROOT = FOLDER.parents[1]
LEGACY = ROOT / 'research/vln_integration_20260910'
MAIN = ROOT / 'research/mainline_20261020'
DATA = MAIN / 'runtime_data'
POI = 'poi_construction_intersection_01'
READS = {}
ISSUES = []


def relative(path):
    return Path(path).resolve().relative_to(ROOT).as_posix()


def raw(path):
    path = Path(path).resolve()
    path.relative_to(ROOT)
    value = path.read_bytes()
    READS[relative(path)] = dict(sha256=hashlib.sha256(value).hexdigest(), bytes=len(value))
    return value


def load(path):
    return json.loads(raw(path).decode('utf-8-sig'))


def canonical(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def png_shape(value):
    return list(struct.unpack('>II', value[16:24])) if value.startswith(b'\x89PNG\r\n\x1a\n') else None


def npy_header(value):
    if not value.startswith(b'\x93NUMPY'):
        return dict(validHeader=False)
    major = value[6]
    offset, length = (10, struct.unpack('<H', value[8:10])[0]) if major == 1 else (12, struct.unpack('<I', value[8:12])[0])
    header = ast.literal_eval(value[offset:offset + length].decode('latin1'))
    return dict(validHeader=True, dtype=header['descr'], shape=list(header['shape']),
                fortranOrder=header['fortran_order'], payloadBytes=len(value) - offset - length)


def observations(metadata_paths, kind, mission_map, event_map, confirmation):
    result = []
    for path in sorted(metadata_paths):
        metadata = load(path)
        folder = path.parent
        identifier = metadata['observationId']
        image = folder / ('image.png' if kind == 'legacy_m1' else 'rgb.png')
        rgb = raw(image) if image.exists() else None
        depth = folder / 'depth_planar.npy'
        depth_raw = raw(depth) if depth.exists() else None
        review_path = folder / 'review_history.jsonl'
        review_history = [json.loads(line) for line in raw(review_path).decode('utf-8').splitlines() if line] if review_path.exists() else []
        checks = dict(imagePresent=rgb is not None,
                      imageSha256Matches=(hashlib.sha256(rgb).hexdigest() == metadata.get('sha256') if rgb is not None else False),
                      depthPresent=depth_raw is not None,
                      depthSha256Matches=(hashlib.sha256(depth_raw).hexdigest() == metadata['depthSha256']
                                          if depth_raw is not None and metadata.get('depthSha256') else None))
        missing = []
        if not checks['imagePresent'] or not checks['imageSha256Matches']:
            missing.append('missing_or_hash_mismatched_rgb')
        if depth_raw is None:
            missing.append('depth_not_recorded')
        elif not metadata.get('depthSha256'):
            missing.append('depth_integrity_hash_not_recorded')
        elif checks['depthSha256Matches'] is False:
            missing.append('depth_hash_mismatch')
        pose = metadata.get('cameraPosition', metadata.get('pose'))
        orientation = metadata.get('cameraOrientation', metadata.get('orientation'))
        intrinsics = metadata.get('intrinsics')
        if not intrinsics:
            missing.append('numeric_intrinsics_not_recorded')
        if not pose or not orientation:
            missing.append('camera_pose_incomplete')
        confirmed = identifier in confirmation['referenceRois']
        if not confirmed:
            missing.append('target_identity_not_individually_human_confirmed')
        missing.extend(['semantic_sufficiency_labels_not_recorded', 'independent_calibration_label_not_recorded'])
        mission = mission_map.get(metadata.get('missionId'), {})
        events = event_map.get(identifier, [])
        feature_records = []
        for sidecar in sorted(folder.glob('perception-*.json')):
            item = load(sidecar)
            feature = item.get('feature')
            detections = item.get('detections', item.get('candidates', item.get('boxes')))
            prior = [event for event in event_map.get('perception:' + identifier, [])
                     if Path(event['packet'].get('artifactRef', '')).resolve() == sidecar.resolve()]
            feature_records.append(dict(path=relative(sidecar), sha256=READS[relative(sidecar)]['sha256'],
                encoderVersion=item.get('encoderVersion'), backend=item.get('backend'),
                featureDimension=len(feature) if isinstance(feature, list) else 0,
                detections=detections, detectionsCount=len(detections) if isinstance(detections, list) else None,
                rankedTextCandidates=item.get('rankedTextCandidates'), calibrated=item.get('calibrated'),
                sourceImageSha256Matches=item.get('sourceImageSha256') == metadata.get('sha256'),
                recordedPerceptionEventSeq=[event['seq'] for event in prior],
                recordedArtifactSha256Matches=any(event['packet'].get('artifactSha256') == READS[relative(sidecar)]['sha256'] for event in prior),
                controlEligible=item.get('controlEligible'), visualGoalVerified=item.get('visualGoalVerified'),
                keys=sorted(item), authority='uncalibrated_diagnostic_only'))
        run = metadata.get('runId') or metadata.get('acquisitionRunId')
        record = dict(kind=kind, observationId=identifier, metadataPath=relative(path),
            metadataSha256=READS[relative(path)]['sha256'], imagePath=relative(image) if image.exists() else None,
            imageSha256=hashlib.sha256(rgb).hexdigest() if rgb is not None else None,
            imageSize=png_shape(rgb) if rgb is not None else None,
            depthPath=relative(depth) if depth.exists() else None,
            depthSha256=hashlib.sha256(depth_raw).hexdigest() if depth_raw is not None else None,
            recordedDepthSha256=metadata.get('depthSha256'),
            depthHeader=npy_header(depth_raw) if depth_raw is not None else None,
            missionId=metadata.get('missionId'), runId=run, sessionId=metadata.get('sessionId'),
            acquisitionRunProvenance=metadata.get('acquisitionRunProvenance'),
            sceneVersion=metadata.get('sceneVersion'), mapVersion=metadata.get('mapVersion'),
            sensorVersion=metadata.get('sensorVersion'), homeVersion=metadata.get('homeVersion'),
            runConfigId=metadata.get('runConfigId'), runConfigDigest=metadata.get('runConfigDigest'),
            sensorTimestampNs=metadata.get('sensorTimestampNs'), depthTimestampNs=metadata.get('depthTimestampNs'),
            sensorSkewNs=metadata.get('sensorSkewNs'), receivedAt=metadata.get('receivedAt'),
            clockSessionId=metadata.get('clockSessionId'), sourceMode=metadata.get('sourceMode'),
            cameraPose=dict(position=pose, orientation=orientation,
                frame=metadata.get('poseFrame', metadata.get('frame')),
                source=metadata.get('poseKind', metadata.get('poseSource'))),
            intrinsics=intrinsics, intrinsicsAssumption=metadata.get('intrinsicsAssumption'),
            captureSetup=metadata.get('captureSetup'), declaredSplit=metadata.get('split'),
            candidatePoiId=metadata.get('candidatePoiId'), missionRequestedTargets=mission.get('contract', {}).get('targets'),
            binding=metadata.get('binding'), quality=metadata.get('quality'), review=metadata.get('review'),
            reviewHistory=review_history, identityConfirmation=dict(
                confirmed=confirmed, scope='reference_target_identity_only' if confirmed else 'none',
                source=relative(LEGACY / 'm1_validation_confirmed/user-confirmation.json') if confirmed else None,
                roiAuthority='Codex annotation, not an additional human bounding-box review' if confirmed else None,
                roi=confirmation['referenceRois'].get(identifier)),
            perceptionSidecars=feature_records, integrity=checks,
            recordedObservationEventSeq=[event['seq'] for event in events],
            authoritativeEventPacketMatchesMetadata=any(event['packet'] == metadata for event in events) if events else None,
            eventMetadataDifferences=[dict(seq=event['seq'], differingKeys=sorted(
                key for key in set(event['packet']) | set(metadata) if event['packet'].get(key) != metadata.get(key)))
                for event in events if event['packet'] != metadata],
            semanticTruth='not_established', missing=missing,
            groupCandidate='run:' + run if run else 'unresolved:' + identifier)
        if rgb is not None and not checks['imageSha256Matches']:
            ISSUES.append(dict(code='rgb_hash_mismatch', observationId=identifier, path=relative(image)))
        if depth_raw is not None and checks['depthSha256Matches'] is False:
            ISSUES.append(dict(code='depth_hash_mismatch', observationId=identifier, path=relative(depth)))
        result.append(record)
    return result


def main():
    READS.clear()
    ISSUES.clear()
    confirmation_path = LEGACY / 'm1_validation_confirmed/user-confirmation.json'
    confirmation = load(confirmation_path)
    catalog_path = ROOT / 'uav_frontend_workspace/city_environ_poi_catalog.v1.json'
    catalog = load(catalog_path)
    poi = next(item for item in catalog['formal_pois'] if item['id'] == POI)
    index = load(LEGACY / 'm1_visual/index.json')
    manifest_path = LEGACY / 'm1_validation_20260911/evidence-manifest.json'
    old_manifest = load(manifest_path)
    query_results = load(LEGACY / 'm1_validation_confirmed/query-results.json')
    forward = load(LEGACY / 'm1_validation_confirmed/forward-diagnostic.json')
    raw(LEGACY / 'm1_validation_confirmed/结果与续接.md')
    for optional in ('m1_validation_confirmed/provenance-backfill.json',):
        path = LEGACY / optional
        if path.exists():
            load(path)
    assets = []
    for path in (MAIN / 'assets/run_configurations.json', MAIN / 'assets/knowledge.jsonl'):
        if path.exists():
            raw(path)
            assets.append(relative(path))

    database = DATA / 'runtime.sqlite3'
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        mission_rows = db.execute('SELECT id,data FROM missions').fetchall()
        event_rows = db.execute('SELECT seq,mission_id,kind,payload,time FROM events ORDER BY seq').fetchall()
        leases = db.execute('SELECT * FROM control_lease').fetchall()
    missions = {identifier: json.loads(value) for identifier, value in mission_rows}
    event_map = defaultdict(list)
    for seq, mid, kind, payload, timestamp in event_rows:
        if kind == 'observation_captured':
            packet = json.loads(payload)
            event_map[packet.get('observationId')].append(dict(seq=seq, missionId=mid, timestamp=timestamp, packet=packet))
        elif kind == 'perception_diagnostic':
            packet = json.loads(payload)
            event_map['perception:' + str(packet.get('observationId'))].append(dict(seq=seq, missionId=mid, timestamp=timestamp, packet=packet))
    rows = observations((LEGACY / 'm1_visual/observations').glob('*/metadata.json'), 'legacy_m1', missions, event_map, confirmation)
    rows += observations((DATA / 'missions').glob('*/observations/*/metadata.json'), 'runtime_mission', missions, event_map, confirmation)
    rows += observations((DATA / 'motion_captures').glob('*/observations/*/metadata.json'), 'motion_capture', missions, event_map, confirmation)
    by_id = {item['observationId']: item for item in rows}
    stale = [dict(observationId=item['observationId'], oldManifestState=item.get('reviewState'),
                  currentMetadataState=by_id[item['observationId']].get('review', {}).get('state'))
             for item in old_manifest['observations'] if item['observationId'] in by_id
             and item.get('reviewState') != (by_id[item['observationId']].get('review') or {}).get('state')]

    groups = defaultdict(list)
    duplicates = defaultdict(list)
    for item in rows:
        groups[item['groupCandidate']].append(item['observationId'])
        if item['imageSha256']:
            duplicates[item['imageSha256']].append(item['observationId'])
    pose_bounds = {}
    for group, ids in groups.items():
        members = [item for item in rows if item['observationId'] in ids]
        poses = [item['cameraPose']['position'] for item in members if item['cameraPose']['position']]
        pose_bounds[group] = dict(sceneVersions=sorted({item['sceneVersion'] for item in members}),
            poseFrames=sorted({str(item['cameraPose']['frame']) for item in members}),
            positionBounds={axis: [min(p[axis] for p in poses), max(p[axis] for p in poses)] for axis in ('x', 'y', 'z')} if poses else None,
            authority='recorded_pose_range_only; not an independent route-cluster assignment')
    grouping = dict(completeRunGroups=dict(groups), recordedPoseBounds=pose_bounds,
        exactDuplicateImages={key: ids for key, ids in duplicates.items() if len(ids) > 1},
        finalSplitAssigned=False, sceneVersionCounts=dict(Counter(item['sceneVersion'] for item in rows)),
        rules=['Keep complete acquisition/run and all near-neighbor frames together.',
               'Merge exact image-hash duplicates even when run IDs differ.',
               'The legacy reference/query views overlap one construction site; separate run IDs alone do not establish generalization.',
               'Scene strings city-v1/city_environ_v1/scene-hash have no frozen cross-version visual-equivalence proof here.',
               'Do not train/calibrate/test by a random frame split or reuse Codex/ORB predictions as human truth.'],
        historicalConstructionRoles=dict(referenceRun='20260911_183203', queryRun='20260911_190137',
            referenceIdentityHumanConfirmed=True, querySemanticLabelsHumanConfirmed=False,
            interpretation='Two historical capture groups at one overlapping site; insufficient independent labeled calibration/test groups.'))
    evidence_files = []
    for path in sorted((LEGACY / 'm1_visual/evidence').glob('*.json')):
        item = load(path)
        evidence_files.append(dict(path=relative(path), sha256=READS[relative(path)]['sha256'],
            observationId=item.get('observationId'), backend=item.get('backend'),
            state=item.get('state'), verified=item.get('verified'), calibration=item.get('calibration'),
            candidates=item.get('candidates'), authority='historic_uncalibrated_ORB_diagnostic'))
    native = []
    for path in sorted((DATA / 'observation_tasks').glob('*.json')):
        item = load(path)
        native.append(dict(path=relative(path), sha256=READS[relative(path)]['sha256'],
            id=item.get('id'), runId=item.get('runId'), state=item.get('state'),
            contract=item.get('contract'), semanticTruth='unknown'))
    logical_before = dict(missions=canonical(mission_rows), events=canonical(event_rows), leases=canonical(leases))
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        logical_after = dict(missions=canonical(db.execute('SELECT id,data FROM missions').fetchall()),
            events=canonical(db.execute('SELECT seq,mission_id,kind,payload,time FROM events ORDER BY seq').fetchall()),
            leases=canonical(db.execute('SELECT * FROM control_lease').fetchall()))
    unchanged = all(hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == value['sha256'] for name, value in READS.items())
    summary = dict(recordedAt=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
        stage='P2.1', status='read_only_inventory_complete', target=dict(id=POI, name='施工路口',
            userStatement=confirmation['userStatement'], confirmationSource=relative(confirmation_path), catalog=poi,
            catalogPath=relative(catalog_path), catalogStatus=catalog.get('catalog_status'),
            targetIdentityConfirmed=True, sufficientEvidenceLabelsConfirmed=False),
        scope=dict(metadataRoots=[relative(LEGACY / 'm1_visual/observations'), relative(DATA / 'missions'),
                relative(DATA / 'motion_captures')], database=relative(database), sqliteMode='ro+query_only',
            excluded=['CityEnviron binaries/maps/textures', 'model weights/cache', 'backups', 'generated UI images'],
            servicesUsed=False, apiCalls=0, sensorCalls=0, modelCalls=0, originalWrites=0),
        counts=dict(observations=len(rows), byKind=dict(Counter(item['kind'] for item in rows)),
            imageResolution=dict(Counter('x'.join(map(str, item['imageSize'])) if item['imageSize'] else 'unknown' for item in rows)),
            approvedReferenceIdentities=sum(item['identityConfirmation']['confirmed'] for item in rows),
            rgbd=sum(item['integrity']['depthPresent'] for item in rows),
            rgbdResolution=dict(Counter('x'.join(map(str, item['imageSize'])) for item in rows if item['integrity']['depthPresent'])),
            recordedDepthHashMissing=sum(item['integrity']['depthPresent'] and item['recordedDepthSha256'] is None for item in rows),
            perceptionSidecars=sum(len(item['perceptionSidecars']) for item in rows),
            featureVectors=sum(side['featureDimension'] > 0 for item in rows for side in item['perceptionSidecars']),
            observationsWithFeatures=sum(any(side['featureDimension'] > 0 for side in item['perceptionSidecars']) for item in rows),
            observationsWithCandidateBoxes=sum(any(side['detectionsCount'] for side in item['perceptionSidecars']) for item in rows),
            completeRunGroups=len(groups),
            runtimeMetadataExactlyMatchesRecordedEvent=sum(item['kind'] == 'runtime_mission' and item['authoritativeEventPacketMatchesMetadata'] is True for item in rows),
            runtimeMetadataDiffersFromRecordedEvent=sum(item['kind'] == 'runtime_mission' and item['authoritativeEventPacketMatchesMetadata'] is False for item in rows),
            nativeObservationTaskRecords=len(native), readSourceFiles=len(READS), readSourceBytes=sum(v['bytes'] for v in READS.values())),
        referenceIds=list(confirmation['referenceRois']), priorQueryResults=query_results, forwardDiagnostic=forward,
        legacyIndexStatus=index.get('status'), staleReviewManifest=stale,
        gaps=['Only reference target identity is human-confirmed; ROI boxes were selected by Codex.',
              'Three approved 256x144 references lack depth/numeric intrinsics and have one overlapping capture run.',
              'Three historic query views and one forward facade diagnostic lack independent per-condition labels.',
              'No similar-intersection hard negatives, occlusion labels, necessary-region definitions or independent calibration/test set.',
              'Modern 256x144/640x360 RGBD mainly documents ground/home-region runs; requested target names do not confirm what is in the image.',
              'Existing 512-D OpenCLIP features cover three frames from one ground run; two DINO sidecars repeat five boxes on one frame (tree/building), not construction-target labels.',
              'Legacy and modern scene/config versions cannot be silently merged; no verified same-view cross-version bridge.',
              'Stored model/ORB diagnostics are not calibrated semantic truth; no production threshold selected.'],
        assetsRead=assets, integrityIssues=ISSUES,
        preservation=dict(allReadSourcesByteIdentical=unchanged, databaseLogicalRowsUnchanged=logical_before == logical_after,
            databaseFingerprintsBefore=logical_before, databaseFingerprintsAfter=logical_after),
        outputs=['inventory.json', 'source_observations.json', 'group_candidates.json', 'source_manifest.json', 'diagnostic_inventory.json'])
    FOLDER.mkdir(parents=True, exist_ok=True)
    for name, value in [('inventory.json', summary), ('source_observations.json', rows),
                        ('group_candidates.json', grouping), ('source_manifest.json', READS),
                        ('diagnostic_inventory.json', dict(legacyOrb=evidence_files, observationTasks=native))]:
        (FOLDER / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(dict(status=summary['status'], counts=summary['counts'], preservation=summary['preservation'],
                          integrityIssues=ISSUES), ensure_ascii=False))
    return 0 if unchanged and logical_before == logical_after and not ISSUES else 1


if __name__ == '__main__':
    raise SystemExit(main())
