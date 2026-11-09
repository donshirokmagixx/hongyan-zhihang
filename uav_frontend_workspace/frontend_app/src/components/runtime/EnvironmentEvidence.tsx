import { useEffect, useState } from 'react'
import { runtimeRequest } from '@/services/runtimeClient'
import { FeedbackButton } from '@/components/ui/FeedbackButton'
import { runtimeTime } from './runtimePresentation'
import './EnvironmentEvidence.css'

interface CandidateCheck {
  candidateId: string
  status: 'blocked' | 'free_sampled' | 'unknown'
  coverageComplete: boolean
  reasons: string[]
}

interface EvidenceGate {
  id: string
  label: string
  state: 'recorded' | 'verified' | 'unknown' | 'blocked'
  reason: string
}

interface EvidenceRecord {
  id: string
  recordedAt: string
  artifactSha256: string
  currentProcessAssociation: 'same_process_generation' | 'historical_or_unknown'
  executionEligible: false
  scope: 'current_simulator_diagnostic_only'
  summary: {
    deploymentComplete: boolean
    deploymentFileCount: number
    deploymentBytesHashed: number
    frameRegistrationState: string
    voxelCellCount: number
    occupiedCellCount: number
    candidates: CandidateCheck[]
    gates: EvidenceGate[]
  }
}

interface ReadResult {
  requestKey: string
  evidence: EvidenceRecord | null
  error?: string
}

const gateNames: Record<EvidenceGate['state'], string> = {
  recorded: '已记录', verified: '已核对', unknown: '待补依据', blocked: '存在阻碍',
}
const candidateNames: Record<CandidateCheck['status'], string> = {
  blocked: '检测到碰撞', free_sampled: '采样内未检出碰撞', unknown: '依据不足',
}
const candidateLabels: Record<string, string> = {
  'view-origin': '原点观察位', 'view-north': '北侧观察位', 'view-east': '东侧观察位',
  'takeoff-transition': '起降过渡体积', 'connection-1': '观察位连接 1', 'connection-2': '观察位连接 2',
}
const reasonLabels: Record<string, string> = {
  no_pawn_blocking_overlap_in_sampled_cells: '本次取样单元未检出阻挡',
  snapshot_only_not_a_motion_authorization: '仅为环境诊断，尚未完成通行审核',
  sampled_pawn_blocking_collision_intersection: '候选体积与阻挡碰撞相交，可能包括飞机自身',
  global_vehicle_frame_unregistered: '全局与车辆坐标尚未对应',
  candidate_outside_sampled_grid: '候选体积位于查询范围之外',
  candidate_not_fully_covered_by_sampled_grid: '取样范围未覆盖完整候选体积',
}

function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}
function count(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
}
function boundedText(value: unknown, maximum = 2000): value is string {
  return typeof value === 'string' && value.length > 0 && value.length <= maximum
}

/** Reject malformed diagnostics instead of displaying invented zeroes or clearance. */
function readEvidence(value: unknown): EvidenceRecord | null {
  if (value === null) return null
  if (!object(value) || !boundedText(value.id, 160) || !boundedText(value.recordedAt, 100) ||
    !Number.isFinite(Date.parse(value.recordedAt)) || typeof value.artifactSha256 !== 'string' ||
    !/^[a-f0-9]{64}$/.test(value.artifactSha256) || value.executionEligible !== false ||
    value.scope !== 'current_simulator_diagnostic_only' ||
    !['same_process_generation', 'historical_or_unknown'].includes(String(value.currentProcessAssociation)) ||
    !object(value.summary)) throw new Error('环境证据的来源或格式不完整，未采用该响应。')
  const summary = value.summary
  if (typeof summary.deploymentComplete !== 'boolean' || !boundedText(summary.frameRegistrationState, 100) ||
    !['deploymentFileCount', 'deploymentBytesHashed', 'voxelCellCount', 'occupiedCellCount'].every(key => count(summary[key])) ||
    Number(summary.occupiedCellCount) > Number(summary.voxelCellCount) ||
    !Array.isArray(summary.candidates) || summary.candidates.length > 64 ||
    !summary.candidates.every(candidate => object(candidate) && boundedText(candidate.candidateId, 160) &&
      ['blocked', 'free_sampled', 'unknown'].includes(String(candidate.status)) && typeof candidate.coverageComplete === 'boolean' &&
      Array.isArray(candidate.reasons) && candidate.reasons.length <= 32 && candidate.reasons.every(reason => boundedText(reason))) ||
    !Array.isArray(summary.gates) || summary.gates.length > 32 ||
    !summary.gates.every(gate => object(gate) && boundedText(gate.id, 160) && boundedText(gate.label, 160) &&
      ['recorded', 'verified', 'unknown', 'blocked'].includes(String(gate.state)) && boundedText(gate.reason))) {
    throw new Error('环境证据摘要不完整，未替换最后确认的记录。')
  }
  return value as unknown as EvidenceRecord
}

function byteText(bytes: number) {
  const unit = bytes >= 1024 ** 3 ? ['GiB', 1024 ** 3] as const
    : bytes >= 1024 ** 2 ? ['MiB', 1024 ** 2] as const : ['KiB', 1024] as const
  return bytes < 1024 ? `${bytes} B` : `${(bytes / unit[1]).toLocaleString('zh-CN', { maximumFractionDigits: 2 })} ${unit[0]}`
}

/** A project-wide environment snapshot; independent of the selected historical task. */
export function EnvironmentEvidence({ connected, serviceInstance }: { connected: boolean; serviceInstance: string }) {
  const [revision, setRevision] = useState(0)
  const [result, setResult] = useState<ReadResult>()
  const requestKey = `${serviceInstance}:${connected}:${revision}`
  const pending = connected && result?.requestKey !== requestKey
  const evidence = result?.evidence
  const current = connected && result?.requestKey === requestKey && !result?.error

  useEffect(() => {
    if (!connected) return
    const controller = new AbortController()
    runtimeRequest<{ evidence: unknown }>('/api/runtime/environment-evidence', undefined, controller.signal)
      .then(response => {
        const evidence = readEvidence(response.evidence)
        if (!controller.signal.aborted) setResult({ requestKey, evidence })
      })
      .catch(error => {
        if (!controller.signal.aborted) setResult(previous => ({ requestKey, evidence: previous?.evidence ?? null,
          error: error instanceof Error ? error.message : String(error) }))
      })
    return () => controller.abort()
  }, [connected, requestKey])

  return <section className="research-panel environment-evidence" id="environment-evidence" aria-labelledby="environment-evidence-heading">
    <div className="environment-evidence__heading">
      <h2 id="environment-evidence-heading">部署与走廊依据</h2>
      <FeedbackButton disabled={!connected} pending={pending} loadingLabel="正在读取快照" onClick={() => setRevision(value => value + 1)}>重新读取环境快照</FeedbackButton>
    </div>
    <p className="runtime-note">查看已登记的部署指纹、坐标对应与局部碰撞检查。本次环境快照独立于所选历史任务，不代表任务当时的环境身份。</p>
    {!connected && <p className="runtime-note" role="status">运行时连接已断开。{evidence ? '下方保留最后读取的快照，当前进程状态待重新核对。' : '连接研究运行时后可读取已登记快照。'}</p>}
    {result?.error && <p className="runtime-warning" role="alert">读取失败：{result.error} {evidence ? '已保留上次记录，可重新读取。' : '请检查服务连接后重新读取。'}</p>}
    {pending && !evidence && <p className="runtime-note" role="status">正在读取已保存的环境证据，不启动新的空间查询。</p>}
    {current && !evidence && <div className="environment-evidence__empty"><strong>尚无已登记的环境快照</strong><p>完成环境取证后，可在这里查看部署文件、坐标对应和候选走廊的检查结果。</p></div>}
    {evidence && <>
      <dl className="environment-evidence__facts">
        <div><dt>快照时间</dt><dd>{runtimeTime(evidence.recordedAt)}</dd></div>
        <div><dt>进程对应</dt><dd>{current ? evidence.currentProcessAssociation === 'same_process_generation' ? '同一进程代际' : '历史快照或尚未核对' : '等待重新核对'}</dd></div>
        <div><dt>部署登记</dt><dd>{evidence.summary.deploymentComplete ? '清单指纹已记录' : '清单依据尚不完整'}</dd></div>
      </dl>
      <ul className="environment-evidence__gates" aria-label="部署与走廊检查项">
        {evidence.summary.gates.map(gate => <li key={gate.id}>
          <div className="environment-evidence__gate-heading"><strong>{gate.label}</strong><span className={gate.state === 'blocked' ? 'environment-evidence__blocked' : 'runtime-note'}>{gateNames[gate.state]}</span></div>
          <p>{gate.reason}</p>
        </li>)}
      </ul>
      {evidence.summary.candidates.length > 0 && <details>
        <summary>查看候选体积的碰撞检查（{evidence.summary.candidates.length}）</summary>
        <p className="runtime-note">“采样内未检出碰撞”只描述此次查询；查询依次完成，期间动态物体可能移动。机体包络、定位裕量和起降接触阶段仍需各自的审核依据。</p>
        <table className="environment-evidence__candidates">
          <caption className="ui-visually-hidden">本次快照中的候选体积与查询覆盖</caption>
          <thead><tr><th scope="col">候选体积</th><th scope="col">采样结果</th><th scope="col">查询覆盖</th></tr></thead>
          <tbody>{evidence.summary.candidates.map(candidate => <tr key={candidate.candidateId}>
            <th scope="row">{candidateLabels[candidate.candidateId] || candidate.candidateId}</th>
            <td className={candidate.status === 'blocked' ? 'environment-evidence__blocked' : undefined}>{candidateNames[candidate.status]}</td>
            <td>{candidate.coverageComplete ? '已覆盖候选体积' : '未覆盖完整体积'}{candidate.reasons.length > 0 && <details><summary>查看依据</summary><ul>{candidate.reasons.map((reason, index) => <li key={index}>{reasonLabels[reason] || reason}</li>)}</ul></details>}</td>
          </tr>)}</tbody>
        </table>
      </details>}
      <details>
        <summary>查看快照范围与完整性</summary>
        <dl className="runtime-facts runtime-facts--compact environment-evidence__integrity">
          <div><dt>记录编号</dt><dd><code>{evidence.id}</code></dd></div>
          <div><dt>工件 SHA-256</dt><dd><code>{evidence.artifactSha256}</code></dd></div>
          <div><dt>已记录文件</dt><dd>{evidence.summary.deploymentFileCount.toLocaleString('zh-CN')} 个 · {byteText(evidence.summary.deploymentBytesHashed)}</dd></div>
          <div><dt>坐标对应</dt><dd>{evidence.summary.frameRegistrationState === 'verified' ? '已核对' : '尚未核对'}</dd></div>
          <div><dt>体素采样</dt><dd>{evidence.summary.voxelCellCount.toLocaleString('zh-CN')} 个，其中 {evidence.summary.occupiedCellCount.toLocaleString('zh-CN')} 个检出碰撞</dd></div>
        </dl>
      </details>
      <p className="runtime-note">本记录用于环境诊断，不授予飞行许可，也不改写任务结果或已审核自由空间。</p>
    </>}
  </section>
}
