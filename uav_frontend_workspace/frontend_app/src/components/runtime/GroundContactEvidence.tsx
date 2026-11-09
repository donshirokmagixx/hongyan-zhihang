import { useEffect, useState } from 'react'
import { runtimeRequest } from '@/services/runtimeClient'
import { FeedbackButton } from '@/components/ui/FeedbackButton'
import { runtimeTime } from './runtimePresentation'
import './GroundContactEvidence.css'

type CollisionStatus = 'blocked' | 'free_sampled' | 'unknown'
interface Point { x: number; y: number; z: number }
interface AirborneCheck {
  riseMeters: number
  result: { status: CollisionStatus; occupiedIntersectionCount: number; coverageComplete: boolean }
}
interface ContactRecord {
  id: string
  recordedAt: string
  artifactSha256: string
  currentProcessAssociation: 'same_process_generation' | 'historical_or_unknown'
  scope: 'ground_contact_diagnostic_only'
  executionEligible: false
  summary: {
    sourceEnvironmentId: string
    probeMode: 'refined_current' | 'offline_parent'
    resolutionMeters: number
    supportCandidate: {
      state: 'candidate' | 'unknown'
      terrainSurfaceIntervalNed?: [number, number] | null
      resolutionUncertaintyMeters: number
      expectedColumns: number
      coveredColumns: number
      supportedColumns: number
      reasons: string[]
    }
    handoverSuggestion: {
      state: 'candidate' | 'unknown'
      minimumTestedRiseMeters?: number | null
      pose?: Point | null
      reason: string
    }
    contactStatus: CollisionStatus
    airborneCandidates: AirborneCheck[]
    unresolved: string[]
    envelopeReviewState: 'provisional' | 'reviewed'
    vehicleEnvelope?: {
      originalRadiusMeters: number
      assetLocalRadiusXYMeters?: number | null
      actorScale?: Point | null
      reviewState: 'provisional'
      reason: string
    } | null
  }
}
interface ReadResult { requestKey: string; evidence: ContactRecord | null; error?: string }

const statusNames: Record<CollisionStatus, string> = {
  blocked: '检测到碰撞相交', free_sampled: '取样内未检出碰撞', unknown: '依据不足',
}
const unresolvedNames: Record<string, string> = {
  ground_attribution: '碰撞表面是否为基地地面',
  own_vehicle_collision: '飞机自身与环境碰撞的区分',
  motion_localization: '运动过程中的定位误差界限',
  deployed_envelope: '部署机体与旋翼的真实包络',
  deployed_collision_envelope: '部署机体与旋翼的真实包络',
  motion_localization_bounds: '运动过程中的定位误差界限',
  contact_and_liftoff_dynamics: '接地与离地阶段的动力学',
}
const reasonNames: Record<string, string> = {
  global_vehicle_frame_unregistered: '全局与车辆坐标尚未对应',
  annulus_not_fully_covered: '查询没有覆盖完整环带',
  insufficient_supported_columns: '环带内有表面支持的列不足',
  surface_not_flat_enough: '表面高差超出本次候选判据',
  snapshot_only_not_a_motion_authorization: '本次结果只用于诊断',
  flat_annular_surface_candidate_only: '环带内发现平整表面候选',
  ground_and_own_vehicle_attribution_unverified: '尚未完成地面与飞机自身碰撞的区分',
  annulus_or_search_band_not_fully_covered: '环带或高度搜索范围没有完整覆盖',
  insufficient_annular_columns: '环带采样列不足',
  insufficient_annular_surface_support: '环带表面支持不足',
  some_candidate_columns_lack_free_cell_above: '部分候选列上方未确认无碰撞',
  annular_surface_not_flat_at_grid_resolution: '表面高差超出当前分辨率',
  surface_candidate_is_above_body_center: '表面候选位于机体中心上方',
  surface_column_budget_exceeded: '表面搜索超出计算预算',
}
function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}
function text(value: unknown, maximum = 2000): value is string {
  return typeof value === 'string' && value.length > 0 && value.length <= maximum
}
function finite(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && Math.abs(value) <= 1_000_000
}
function count(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
}
function strings(value: unknown): value is string[] {
  return Array.isArray(value) && value.length <= 32 && value.every(item => text(item))
}
function status(value: unknown): value is CollisionStatus {
  return value === 'blocked' || value === 'free_sampled' || value === 'unknown'
}
function point(value: unknown): value is Point {
  return object(value) && finite(value.x) && finite(value.y) && finite(value.z)
}
function readContact(value: unknown): ContactRecord | null {
  if (value === null) return null
  if (!object(value) || !text(value.id, 160) || !text(value.recordedAt, 100) ||
    !Number.isFinite(Date.parse(value.recordedAt)) || typeof value.artifactSha256 !== 'string' ||
    !/^[a-f0-9]{64}$/.test(value.artifactSha256) || value.executionEligible !== false ||
    value.scope !== 'ground_contact_diagnostic_only' ||
    !['same_process_generation', 'historical_or_unknown'].includes(String(value.currentProcessAssociation)) ||
    !object(value.summary)) throw new Error('接触证据的来源或格式不完整，未采用该响应。')
  const summary = value.summary
  const support = summary.supportCandidate
  const handover = summary.handoverSuggestion
  const vehicleEnvelope = summary.vehicleEnvelope
  if (!text(summary.sourceEnvironmentId, 160) || !['refined_current', 'offline_parent'].includes(String(summary.probeMode)) ||
    !finite(summary.resolutionMeters) || summary.resolutionMeters <= 0 || summary.resolutionMeters > 1 ||
    !['provisional', 'reviewed'].includes(String(summary.envelopeReviewState)) || !status(summary.contactStatus) ||
    !object(support) || !['candidate', 'unknown'].includes(String(support.state)) ||
    !finite(support.resolutionUncertaintyMeters) || support.resolutionUncertaintyMeters < 0 ||
    !['expectedColumns', 'coveredColumns', 'supportedColumns'].every(key => count(support[key])) ||
    Number(support.coveredColumns) > Number(support.expectedColumns) ||
    Number(support.supportedColumns) > Number(support.coveredColumns) || !strings(support.reasons) ||
    !object(handover) || !['candidate', 'unknown'].includes(String(handover.state)) || !text(handover.reason) ||
    !strings(summary.unresolved) || !Array.isArray(summary.airborneCandidates) || summary.airborneCandidates.length > 64 ||
    !summary.airborneCandidates.every(item => object(item) && finite(item.riseMeters) && item.riseMeters >= 0 &&
      object(item.result) && status(item.result.status) && count(item.result.occupiedIntersectionCount) &&
      typeof item.result.coverageComplete === 'boolean')) {
    throw new Error('接触证据摘要不完整，未替换最后确认的记录。')
  }
  const interval = support.terrainSurfaceIntervalNed
  if ((interval !== undefined && interval !== null && (!Array.isArray(interval) || interval.length !== 2 ||
      !interval.every(finite) || interval[0] > interval[1])) ||
    (support.state === 'candidate' && !Array.isArray(interval)) ||
    (handover.minimumTestedRiseMeters !== undefined && handover.minimumTestedRiseMeters !== null &&
      (!finite(handover.minimumTestedRiseMeters) || handover.minimumTestedRiseMeters < 0)) ||
    (handover.pose !== undefined && handover.pose !== null && !point(handover.pose)) ||
    (handover.state === 'candidate' && (!finite(handover.minimumTestedRiseMeters) || !point(handover.pose)))) {
    throw new Error('地表区间或空中后段候选缺少实际数值，未采用该响应。')
  }
  if (vehicleEnvelope !== undefined && vehicleEnvelope !== null &&
    (!object(vehicleEnvelope) || !finite(vehicleEnvelope.originalRadiusMeters) || vehicleEnvelope.originalRadiusMeters <= 0 ||
      vehicleEnvelope.reviewState !== 'provisional' || !text(vehicleEnvelope.reason) ||
      (vehicleEnvelope.assetLocalRadiusXYMeters !== undefined && vehicleEnvelope.assetLocalRadiusXYMeters !== null &&
        (!finite(vehicleEnvelope.assetLocalRadiusXYMeters) || vehicleEnvelope.assetLocalRadiusXYMeters <= 0)) ||
      (vehicleEnvelope.actorScale !== undefined && vehicleEnvelope.actorScale !== null && !point(vehicleEnvelope.actorScale)))) {
    throw new Error('部署资产包络资料不完整，未采用该响应。')
  }
  return value as unknown as ContactRecord
}
function numberText(value: number) {
  return value.toLocaleString('zh-CN', { maximumFractionDigits: 3 })
}

/** Project-wide evidence only: reading this panel never starts a query or action. */
export function GroundContactEvidence({ connected, serviceInstance }: { connected: boolean; serviceInstance: string }) {
  const [revision, setRevision] = useState(0)
  const [result, setResult] = useState<ReadResult>()
  const requestKey = `${serviceInstance}:${connected}:${revision}`
  const pending = connected && result?.requestKey !== requestKey
  const evidence = result?.evidence
  const current = connected && result?.requestKey === requestKey && !result?.error
  const summary = evidence?.summary
  const support = summary?.supportCandidate
  const handover = summary?.handoverSuggestion
  const maximumCount = Math.max(1, ...(summary?.airborneCandidates.map(item => item.result.occupiedIntersectionCount) ?? []))

  useEffect(() => {
    if (!connected) return
    const controller = new AbortController()
    runtimeRequest<{ evidence: unknown }>('/api/runtime/contact-evidence', undefined, controller.signal)
      .then(response => {
        const evidence = readContact(response.evidence)
        if (!controller.signal.aborted) setResult({ requestKey, evidence })
      })
      .catch(error => {
        if (!controller.signal.aborted) setResult(previous => ({ requestKey, evidence: previous?.evidence ?? null,
          error: error instanceof Error ? error.message : String(error) }))
      })
    return () => controller.abort()
  }, [connected, requestKey])

  return <section className="research-panel ground-contact-evidence" id="ground-contact-evidence" aria-labelledby="ground-contact-heading">
    <div className="ground-contact-evidence__heading">
      <h2 id="ground-contact-heading">接地与空中后段诊断</h2>
      <FeedbackButton disabled={!connected} pending={pending} loadingLabel="正在读取诊断" onClick={() => setRevision(value => value + 1)}>重新读取接触证据</FeedbackButton>
    </div>
    <p className="runtime-note">分别查看接地、离地与空中后段的依据。这里读取已保存的诊断，不启动空间查询或飞行动作，也不改写所选历史任务。</p>
    {!connected && <p className="runtime-note" role="status">运行时连接已断开。{evidence ? '保留上次诊断，当前进程状态待重新核对。' : '连接研究运行时后可读取已登记证据。'}</p>}
    {result?.error && <p className="runtime-warning" role="alert">读取失败：{result.error} {evidence ? '上次诊断已保留，可重新读取。' : '请检查服务连接后重新读取。'}</p>}
    {pending && !evidence && <p className="runtime-note" role="status">正在读取已保存的接触阶段证据。</p>}
    {current && !evidence && <div className="ground-contact-evidence__empty"><strong>尚无接触阶段诊断</strong><p>登记接触阶段证据后，可查看地表候选与空中后段的检查结果。</p></div>}
    {evidence && summary && support && handover && <>
      <dl className="ground-contact-evidence__facts">
        <div><dt>整理时间</dt><dd>{runtimeTime(evidence.recordedAt)}</dd></div>
        <div><dt>依据来源</dt><dd>{summary.probeMode === 'refined_current' ? '当前场景细化取证' : '已有环境证据离线整理'}</dd></div>
        <div><dt>进程对应</dt><dd>{current ? evidence.currentProcessAssociation === 'same_process_generation' ? '同一进程代际' : '历史记录或尚未核对' : '等待重新核对'}</dd></div>
      </dl>
      <div className="ground-contact-evidence__finding">
        <h3>完整接地过渡段</h3>
        <p className={summary.contactStatus === 'blocked' ? 'ground-contact-evidence__blocked' : 'runtime-note'}>{statusNames[summary.contactStatus]}</p>
        <p className="runtime-note">保留全部碰撞单元，未自动把相交归因为地面或飞机自身；起点到空中后段候选之间仍需单独核验。</p>
      </div>
      <div className="ground-contact-evidence__finding">
        <h3>环带表面候选</h3>
        {support.state === 'candidate' && support.terrainSurfaceIntervalNed ? <p className="ground-contact-evidence__value">{numberText(support.terrainSurfaceIntervalNed[0])} – {numberText(support.terrainSurfaceIntervalNed[1])} m <span>（NED z）</span></p> : <p className="runtime-note">尚不足以形成表面候选区间。</p>}
        <p className="runtime-note">NED 正 z 向下。环带表面是几何候选，尚未确认为基地地面。</p>
        <dl className="runtime-facts runtime-facts--compact ground-contact-evidence__support">
          <div><dt>查询覆盖</dt><dd>{support.coveredColumns.toLocaleString('zh-CN')}／{support.expectedColumns.toLocaleString('zh-CN')} 列</dd></div>
          <div><dt>表面支持</dt><dd>{support.supportedColumns.toLocaleString('zh-CN')} 列</dd></div>
          <div><dt>分辨率不确定范围</dt><dd>{numberText(support.resolutionUncertaintyMeters)} m</dd></div>
        </dl>
        {support.reasons.length > 0 && <details><summary>查看表面候选依据</summary><ul>{support.reasons.map((reason, index) => <li key={index}>{reasonNames[reason] || reason}</li>)}</ul></details>}
      </div>
      <div className="ground-contact-evidence__finding">
        <h3>空中后段起点候选</h3>
        {handover.state === 'candidate' && typeof handover.minimumTestedRiseMeters === 'number' ? <p className="ground-contact-evidence__value">相对原机体上移 {numberText(handover.minimumTestedRiseMeters)} m</p> : <p className="runtime-note">后段起点候选仍待核对。</p>}
        <p className="runtime-note">{handover.reason}</p>
        <p className="runtime-note">该值是测试网格中的候选上移量，不是离地高度或起飞指令。</p>
      </div>
      {summary.airborneCandidates.length > 0 && <details>
        <summary>查看不同上移量的后段查询（{summary.airborneCandidates.length}）</summary>
        <p className="runtime-note">表内保留原临时包络下的条件对照；部署参数仍需核对。</p>
        <table className="ground-contact-evidence__queries">
          <caption className="ui-visually-hidden">保留完整包络的空中后段查询结果</caption>
          <thead><tr><th scope="col">相对上移</th><th scope="col">后段查询</th><th scope="col">相交单元</th><th scope="col">覆盖</th></tr></thead>
          <tbody>{summary.airborneCandidates.map((item, index) => <tr key={index}>
            <th scope="row">{numberText(item.riseMeters)} m</th>
            <td className={item.result.status === 'blocked' ? 'ground-contact-evidence__blocked' : undefined}>{statusNames[item.result.status]}</td>
            <td><span>{item.result.status === 'unknown' ? '未确认' : item.result.occupiedIntersectionCount.toLocaleString('zh-CN')}</span>{item.result.status !== 'unknown' && <svg className="ground-contact-evidence__bar" viewBox="0 0 100 4" aria-hidden="true"><rect width="100" height="4" className="ground-contact-evidence__bar-track" /><rect width={item.result.occupiedIntersectionCount / maximumCount * 100} height="4" className="ground-contact-evidence__bar-value" /></svg>}</td>
            <td>{item.result.coverageComplete ? '完整' : '不完整'}</td>
          </tr>)}</tbody>
        </table>
      </details>}
      {summary.vehicleEnvelope && <div className="ground-contact-evidence__finding">
        <h3>部署资产包络资料</h3>
        <dl className="runtime-facts runtime-facts--compact ground-contact-evidence__support">
          <div><dt>原临时机体半径</dt><dd>{numberText(summary.vehicleEnvelope.originalRadiusMeters)} m</dd></div>
          <div><dt>资产局部 XY 最大半径</dt><dd>{typeof summary.vehicleEnvelope.assetLocalRadiusXYMeters === 'number' ? `${numberText(summary.vehicleEnvelope.assetLocalRadiusXYMeters)} m` : '未记录'}</dd></div>
          <div><dt>Actor 缩放（x/y/z）</dt><dd>{summary.vehicleEnvelope.actorScale ? `${numberText(summary.vehicleEnvelope.actorScale.x)} / ${numberText(summary.vehicleEnvelope.actorScale.y)} / ${numberText(summary.vehicleEnvelope.actorScale.z)}` : '未记录'}</dd></div>
        </dl>
        <details><summary>查看资产参数对照依据</summary><p className="runtime-note">{summary.vehicleEnvelope.reason}</p></details>
      </div>}
      <details>
        <summary>查看包络与待补依据</summary>
        <p className="runtime-note">{summary.envelopeReviewState === 'provisional' ? '包络仍为待审核假设。' : '包络按源记录标为已复核。'}本次分析不复核或放宽该包络。</p>
        {summary.unresolved.length > 0 ? <ul>{summary.unresolved.map((item, index) => <li key={index}>{unresolvedNames[item] || item}</li>)}</ul> : <p className="runtime-note">此记录未列出待补项，不代表已具备飞行条件。</p>}
      </details>
      <details>
        <summary>查看来源与完整性</summary>
        <dl className="runtime-facts runtime-facts--compact ground-contact-evidence__integrity">
          <div><dt>记录编号</dt><dd><code>{evidence.id}</code></dd></div>
          <div><dt>环境来源</dt><dd><code>{summary.sourceEnvironmentId}</code></dd></div>
          <div><dt>工件 SHA-256</dt><dd><code>{evidence.artifactSha256}</code></dd></div>
          <div><dt>体素分辨率</dt><dd>{numberText(summary.resolutionMeters)} m</dd></div>
          {handover.pose && <div><dt>候选机体位置（NED）</dt><dd>{numberText(handover.pose.x)}, {numberText(handover.pose.y)}, {numberText(handover.pose.z)} m</dd></div>}
        </dl>
      </details>
      <p className="runtime-note">接地段、起点候选和空中后段分别保留结论。本记录不授予飞行许可，不把候选截取后段当作完整起飞验证。</p>
    </>}
  </section>
}
