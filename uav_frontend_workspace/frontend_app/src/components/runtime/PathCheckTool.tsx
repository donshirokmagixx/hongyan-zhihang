import { useState } from 'react'
import type { ResearchMission, RuntimeEvent } from '@/types/runView'
import { runtimeRequest } from '@/services/runtimeClient'
import { latestPathCheck, parsePathLines } from '@/services/pathChecks'
import { FeedbackButton } from '@/components/ui/FeedbackButton'
import { PathCheckSummary } from './PathCheckSummary'

export function PathCheckTool({ mission, events, enabled, refresh }: { mission: ResearchMission; events: RuntimeEvent[]; enabled: boolean; refresh: () => void }) {
  const profile = mission.contract.runConfiguration
  const [source, setSource] = useState<'hypothetical' | 'recorded_body'>('hypothetical')
  const [lines, setLines] = useState('0, 0, -1.5\n2, 0, -1.5')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  if (!profile?.regionSnapshot) return null
  async function submit() {
    setPending(true)
    setError('')
    try {
      await runtimeRequest(`/api/runtime/missions/${mission.id}/check-path`, { startSource: source, frame: 'airsim_ned', waypoints: parsePathLines(lines, source), ...(source === 'recorded_body' ? { observationId: mission.latestObservation?.observationId } : {}) })
      refresh()
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
    finally { setPending(false) }
  }
  return <details className="research-path-tool" id="research-path-check">
    <summary>低空区域与路径预检查（只读）</summary>
    <p>{profile.regionSnapshot.label}。候选观察点尚未放行。</p>
    <details><summary>查看候选观察点</summary><ul>{profile.regionSnapshot.observationCandidates.map(p => <li key={p.id}>{p.id} · ({p.position.x}, {p.position.y}, {p.position.z}) m · 未审核</li>)}</ul></details>
    <label htmlFor="research-path-source">路径起点来源</label>
    <select id="research-path-source" value={source} disabled={pending} onChange={e => { setSource(e.target.value as typeof source); setError('') }}>
      <option value="hypothetical">假设路径（首行是起点）</option><option value="recorded_body">真实机体估计（自动加入已记录起点）</option>
    </select>
    <label htmlFor="research-path-lines">路径点（每行 x, y, z，单位米）</label>
    <textarea id="research-path-lines" rows={3} maxLength={8000} value={lines} disabled={pending} onChange={e => setLines(e.target.value)} aria-describedby="research-path-help" />
    <p id="research-path-help" className="runtime-note">NED 正 z 向下。真实起点模式只填写后续目的点；相机位置不会替代机体位置。核验整条折线及机体、定位和安全裕量。</p>
    <FeedbackButton disabled={!enabled || (source === 'recorded_body' && !mission.latestObservation?.bodyEstimateAfter?.available)} pending={pending} loadingLabel="正在核验路径" onClick={() => void submit()}>核验整段路径</FeedbackButton>
    {error && <p className="runtime-warning" role="alert">{error}</p>}
    <PathCheckSummary check={latestPathCheck(mission, events)} />
  </details>
}
