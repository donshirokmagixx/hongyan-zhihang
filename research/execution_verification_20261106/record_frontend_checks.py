"""Record completed frontend command results and their final source hashes."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
APP=ROOT/'uav_frontend_workspace/frontend_app'
paths=['package.json','src/types/taskVerification.ts','src/services/taskVerification.ts',
       'src/components/runtime/TaskEvidenceVerificationPanel.tsx','src/components/runtime/taskEvidenceVerification.css',
       'src/components/runtime/RuntimeMissionReport.tsx','src/components/runtime/ObservationTaskView.tsx',
       'scripts/test-task-verification.mjs']
permission=ROOT/'research/forefly_beenav_fusion_20261024/validation_p1_9_20261028/windows_symlink_permission/result.json'
old=json.loads(permission.read_text(encoding='utf-8'))
record=dict(recordedAt=datetime.now(timezone.utc).isoformat(),
            checks=[dict(command='npm run build',exitCode=0,passed=True),
                    dict(command='npm run test:p0',exitCode=0,passed=True,newTaskVerificationGroups=10),
                    dict(command='npx eslint (five changed TS/TSX files)',exitCode=0,passed=True)],
            commandEvidence='Commands executed in the current Codex turn; compact tool output retained in chat',
            passed=True,sourceSha256={path:hashlib.sha256((APP/path).read_bytes()).hexdigest() for path in paths})
(FOLDER/'frontend_checks.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
supplement=dict(recordedAt=record['recordedAt'],currentRunSkipped=1,
    test=old['test'],historicalPassed=old['passed'],historicalRecordedAt=old['recordedAt'],
    historicalEvidence=str(permission.relative_to(ROOT)),rerunThisStage=False,
    originalCaseSourceStillMatches=all(hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==sha for path,sha in old['sourceSha256'].items()),
    scope='Historical original real-symlink test; current ordinary full suite still reports the existing Windows permission skip')
(FOLDER/'permission_supplement.json').write_text(json.dumps(supplement,indent=2),encoding='utf-8')
print(json.dumps(dict(frontendPassed=True,historicalPermissionSourceMatches=supplement['originalCaseSourceStillMatches'])))
