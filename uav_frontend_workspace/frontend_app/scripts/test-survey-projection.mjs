import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import ts from 'typescript'

const temp=await fs.mkdtemp(path.join(os.tmpdir(),'autms-survey-projection-'))
try {
  const source=await fs.readFile(new URL('../src/services/surveyProjection.ts',import.meta.url),'utf8')
  const file=path.join(temp,'projection.mjs')
  await fs.writeFile(file,ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2023,module:ts.ModuleKind.ES2022}}).outputText)
  const {latestSurvey}=await import(pathToFileURL(file).href)
  const mission={id:'m1',runId:'r1',contract:{runConfigDigest:'c1',runConfiguration:{regionDigest:'g1'}}}
  const payload={id:'survey-'+ 'a'.repeat(32),missionId:'m1',runId:'r1',runConfigDigest:'c1',regionDigest:'g1',state:'ready',controlApplied:false,executionEligible:false,artifactSha256:'b'.repeat(64),reviews:[],
    usage:{buildRequests:1,sourceObservationsRequested:3,artifactBytes:1000},summary:{observationCount:3,uniqueViewCount:1,cameraBaselineMeters:0,candidateCount:6,supportedCount:0,unknownCount:6,blockedCount:0,gates:[{id:'calibration',label:'标定',state:'pending',reason:'待核验'}],recommendations:[]}}
  const event=(seq,p=payload,eventType='geometry_survey_ready')=>({seq,eventType,payload:p})
  assert.equal(latestSurvey(mission,[]),undefined)
  assert.equal(latestSurvey(mission,[event(1)]),payload)
  for(const patch of [{missionId:'other'},{runId:'other'},{regionDigest:'old'},{runConfigDigest:'old'},{executionEligible:true},{controlApplied:true},{state:'approved'},{summary:{}},{usage:{}},{reviews:[null]}])
    assert.equal(latestSurvey(mission,[event(1),event(2,{...payload,...patch})]),payload)
  const reviewed={...payload,reviews:[{reviewer:'自动核验',verdict:'needs_more_evidence',comment:'缺少走廊观测',recordedAt:'2026-10-25T00:00:00Z'}]}
  const events=[event(1),event(2,reviewed,'geometry_survey_reviewed')]
  assert.equal(latestSurvey(mission,events.filter(e=>e.seq<=1)),payload)
  assert.equal(latestSurvey(mission,events),reviewed)
  assert.equal(latestSurvey({...mission,runId:null},events),undefined)
  const failed={...payload,state:'failed',summary:undefined}
  assert.equal(latestSurvey(mission,[event(3,failed,'geometry_survey_failed')]),failed)
  assert.equal(latestSurvey(mission,[event(3,{...failed,reviews:[null]},'geometry_survey_failed')]),undefined)
  const before=JSON.stringify({mission,events})
  latestSurvey(mission,events)
  assert.equal(JSON.stringify({mission,events}),before)
  console.log(JSON.stringify({passed:true,groups:4,scope:'survey identity, prefix/review isolation, malformed states and immutability; no processing or network'}))
} finally {
  assert.ok(temp.startsWith(path.join(os.tmpdir(),'autms-survey-projection-')))
  await fs.rm(temp,{recursive:true,force:true})
}
