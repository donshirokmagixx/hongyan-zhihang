import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import ts from 'typescript'

const temp = await fs.mkdtemp(path.join(os.tmpdir(),'autms-path-projection-'))
try {
  const source = await fs.readFile(new URL('../src/services/pathChecks.ts',import.meta.url),'utf8')
  const file = path.join(temp,'projection.mjs')
  await fs.writeFile(file,ts.transpileModule(source,{ compilerOptions:{ target:ts.ScriptTarget.ES2023,module:ts.ModuleKind.ES2022 } }).outputText)
  const { latestPathCheck,parsePathLines } = await import(pathToFileURL(file).href)
  const mission = { id:'m1',runId:'r1',contract:{ runConfigDigest:'config1',runConfiguration:{ regionId:'region1',regionDigest:'digest1' } } }
  const check = { pathCheckId:'p1',missionId:'m1',runId:'r1',runConfigDigest:'config1',regionId:'region1',regionDigest:'digest1',geometryState:'unknown',controlApplied:false,executionEligible:false,startSource:'hypothetical',marginsMeters:{ x:1.25,y:1.25,z:1.05 },blockingReasons:['region_review_pending'],segments:[{ index:0,state:'unknown',lengthMeters:2,reasons:['unverified_free_space'] }] }
  const event = (seq,payload) => ({ seq,eventType:'path_check_completed',payload })
  assert.equal(latestPathCheck(mission,[]),undefined)
  assert.equal(latestPathCheck(mission,[event(1,check)]),check)
  for (const patch of [{ missionId:'other' },{ runId:'other' },{ runConfigDigest:'old' },{ regionDigest:'old' },{ regionId:'other' },{ controlApplied:true },{ geometryState:'success' },{ segments:[{}] },{ marginsMeters:{ x:NaN } },{ startSource:'camera' }]) {
    assert.equal(latestPathCheck(mission,[event(1,check),event(2,{ ...check,...patch })]),check)
  }
  const later = { ...check,pathCheckId:'p2',geometryState:'blocked' }
  const timeline = [event(1,check),event(2,later)]
  assert.equal(latestPathCheck(mission,timeline.filter(e => e.seq<=1)),check)
  assert.equal(latestPathCheck(mission,timeline),later)
  assert.equal(latestPathCheck({ ...mission,contract:{} },timeline),undefined)
  assert.equal(latestPathCheck(mission,[event(1,{ ...check,runId:null })]),undefined)
  const created = { ...event(0,{}),eventType:'mission_created' }
  const draftEvent = event(1,{ ...check,runId:null })
  const startedEvent = { ...event(2,{}),eventType:'mission_started' }
  assert.equal(latestPathCheck(mission,[created,draftEvent]),draftEvent.payload)
  assert.equal(latestPathCheck(mission,[created,draftEvent,startedEvent]),undefined)
  assert.deepEqual(parsePathLines('0, 0, -1.5\n2 0 -1.5','hypothetical'),[{ x:0,y:0,z:-1.5 },{ x:2,y:0,z:-1.5 }])
  assert.equal(parsePathLines('2，0，-1.5','recorded_body').length,1)
  for (const value of ['','0,0,0','0,0,0\n1,0,Infinity','0,0,0\n1,2','0,0,0\n1e308,0,0',Array(65).fill('0,0,0').join('\n')]) assert.throws(() => parsePathLines(value,'hypothetical'))
  assert.throws(() => parsePathLines(Array(64).fill('0,0,0').join('\n'),'recorded_body'))
  console.log(JSON.stringify({ passed:true,groups:5,scope:'path input, identity, malformed data, run boundary and event-prefix isolation; synthetic only' }))
} finally {
  assert.ok(temp.startsWith(path.join(os.tmpdir(),'autms-path-projection-')))
  await fs.rm(temp,{ recursive:true,force:true })
}
