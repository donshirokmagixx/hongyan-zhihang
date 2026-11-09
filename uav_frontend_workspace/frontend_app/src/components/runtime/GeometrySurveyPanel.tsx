import { useEffect, useId, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import type { RuntimeEvent } from '@/types/runView'
import { runtimeRequest } from '@/services/runtimeClient'
import { FeedbackButton } from '@/components/ui/FeedbackButton'
import { runtimeTime } from './runtimePresentation'
import './GeometrySurveyPanel.css'

export interface SurveyReview {
  reviewer: string
  verdict: 'needs_more_evidence' | 'reject'
  comment: string
  recordedAt: string
}

export interface SurveySummaryData {
  observationCount: number
  uniqueViewCount: number
  cameraBaselineMeters: number
  candidateCount: number
  supportedCount: number
  unknownCount: number
  blockedCount: number
  gates: Array<{ id: string; label: string; state: string; reason: string }>
  recommendations: Array<{ candidateId: string; yawDegrees: number; pitchDegrees: number; reason: string }>
}

export interface SurveyRecord {
  id: string
  missionId: string
  runId: string | null
  state: 'building' | 'ready' | 'failed' | 'interrupted'
  createdAt: string
  summary?: SurveySummaryData
  usage: { buildRequests: number; sourceObservationsRequested: number; artifactBytes: number }
  artifactSha256?: string
  reviews: SurveyReview[]
  error?: string
}

interface GeometrySurveyPanelProps {
  missionId: string
  runId: string | null
  enabled: boolean
  events: RuntimeEvent[]
  refresh: () => void
}

interface RequestScope {
  active: boolean
  controllers: Set<AbortController>
  busy: boolean
}

const stateNames: Record<string, string> = {
  building: '正在整理', ready: '已整理，待复核', failed: '整理失败', interrupted: '整理中断',
}
const gateNames: Record<string, string> = {
  met: '已具备', verified: '已核实', satisfied: '已满足', supported: '有观测支持',
  pending: '待核实', unknown: '未知', missing: '尚缺证据', blocked: '存在阻挡',
  provisional: '暂定', unreviewed: '待复核', not_verified: '尚未核实',
}
const verdictNames: Record<SurveyReview['verdict'], string> = {
  needs_more_evidence: '需要更多证据', reject: '不采纳本份证据',
}

function numberText(value: number | undefined, digits = 0) {
  return typeof value === 'number' && Number.isFinite(value)
    ? value.toLocaleString('zh-CN', { maximumFractionDigits: digits }) : '未记录'
}

function surveyUrl(missionId: string, surveyId?: string) {
  return `/api/runtime/missions/${encodeURIComponent(missionId)}/surveys${surveyId ? `/${encodeURIComponent(surveyId)}` : ''}`
}

function messageOf(error: unknown) {
  return error instanceof Error ? error.message : String(error)
}

/** Each operation retains its original mount and selection, including across a fast switch back. */
function useRequestScope(key: string) {
  const scopeRef = useRef<RequestScope>({ active: false, controllers: new Set(), busy: false })
  useEffect(() => {
    const scope: RequestScope = { active: true, controllers: new Set(), busy: false }
    scopeRef.current = scope
    return () => {
      scope.active = false
      for (const controller of scope.controllers) controller.abort()
    }
  }, [key])
  return scopeRef
}

/** Report/replay callers pass the survey from their event prefix; this component makes no requests. */
export function SurveySummary({ survey }: { survey?: SurveyRecord }) {
  if (!survey) return <p className="runtime-note">当前事件范围内尚无同次运行的低空几何证据整理记录。</p>
  const summary = survey.summary
  return <div className="geometry-survey-summary">
    <p className="runtime-note">证据整理 {survey.id.slice(-8)} · {stateNames[survey.state] || survey.state} · {runtimeTime(survey.createdAt)}</p>
    {survey.error ? <p className="runtime-warning">{survey.error}</p> : null}
    {summary ? <>
      <dl className="runtime-facts runtime-facts--compact">
        <div><dt>来源观测／不同视角</dt><dd>{numberText(summary.observationCount)} 帧／{numberText(summary.uniqueViewCount)} 个</dd></div>
        <div><dt>相机位置基线</dt><dd>{numberText(summary.cameraBaselineMeters, 3)} m</dd></div>
        <div><dt>候选体积</dt><dd>{numberText(summary.candidateCount)} 个</dd></div>
        <div><dt>候选诊断：支持／未知／阻挡</dt><dd>{numberText(summary.supportedCount)}／{numberText(summary.unknownCount)}／{numberText(summary.blockedCount)}</dd></div>
      </dl>
      <p className="runtime-note">观测点及局部视线支持不构成自由空间地图，也不证明整段飞行路径可通行。同一视角的重复观测不增加多视角覆盖。</p>
      <h4>前提核查与缺口</h4>
      {summary.gates.length ? <ul className="geometry-survey-list">{summary.gates.map(gate => <li key={gate.id}>
        <strong>{gate.label}</strong> · {gateNames[gate.state] || gate.state}{gate.reason ? <p className="runtime-note">{gate.reason}</p> : null}
      </li>)}</ul> : <p className="runtime-note">未记录前提核查项，保持待复核。</p>}
      {summary.recommendations.length ? <details>
        <summary>查看待复核的视角建议</summary>
        <p className="runtime-note">以下为世界坐标中的指向建议，尚未转换成相机命令；位置连接与起飞过渡走廊仍需独立核查。</p>
        <ul className="geometry-survey-list">{summary.recommendations.map((item, index) => <li key={`${item.candidateId}:${index}`}>
          {item.candidateId} · 偏航 {numberText(item.yawDegrees, 1)}° · 俯仰 {numberText(item.pitchDegrees, 1)}°
          <p className="runtime-note">{item.reason}</p>
        </li>)}</ul>
      </details> : null}
    </> : <p className="runtime-note">{survey.state === 'building' ? '正在读取已保存观测并整理证据。' : '本份记录尚无可用的证据摘要。'}</p>}
    <details>
      <summary>查看本次整理用量与完整性</summary>
      <dl className="runtime-facts runtime-facts--compact">
        <div><dt>整理请求</dt><dd>{numberText(survey.usage.buildRequests)} 次</dd></div>
        <div><dt>请求读取来源观测</dt><dd>{numberText(survey.usage.sourceObservationsRequested)} 帧</dd></div>
        <div><dt>证据工件字节</dt><dd>{numberText(survey.usage.artifactBytes)} B</dd></div>
        <div><dt>证据 SHA-256</dt><dd><code>{survey.artifactSha256 || '尚未生成'}</code></dd></div>
      </dl>
    </details>
    {survey.reviews.length ? <details>
      <summary>已保存复核意见（{survey.reviews.length}）</summary>
      <ol className="geometry-survey-list">{survey.reviews.map((review, index) => <li key={`${review.recordedAt}:${index}`}>
        <strong>{review.reviewer}</strong> · {verdictNames[review.verdict] || review.verdict} · {runtimeTime(review.recordedAt)}
        <p>{review.comment}</p>
      </li>)}</ol>
    </details> : null}
  </div>
}

function DossierJson({ dossier }: { dossier: Record<string, unknown> }) {
  const contents = useMemo(() => JSON.stringify(dossier, null, 2), [dossier])
  return <pre className="geometry-survey-json">{contents}</pre>
}

interface SurfaceFrame {
  observationId: string
  points: Array<[number, number, number]>
}

function objectValue(value: unknown): Record<string, unknown> | undefined {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown> : undefined
}

function readSurfaceFrames(dossier: Record<string, unknown>): SurfaceFrame[] {
  if (!Array.isArray(dossier.frames)) return []
  const frames: SurfaceFrame[] = []
  for (const value of dossier.frames) {
    const frame = objectValue(value)
    const geometry = objectValue(frame?.geometry)
    if (typeof frame?.observationId !== 'string' || geometry?.frame !== 'airsim_ned' || !Array.isArray(geometry.surfacePoints)) continue
    const points: SurfaceFrame['points'] = []
    for (const sample of geometry.surfacePoints) {
      const point = objectValue(sample)?.pointNed
      if (Array.isArray(point) && point.length === 3 && point.every(axis => typeof axis === 'number' && Number.isFinite(axis))) {
        points.push(point as [number, number, number])
      }
    }
    frames.push({ observationId: frame.observationId, points })
  }
  return frames
}

function SurfacePlot({ frame }: { frame: SurfaceFrame }) {
  const titleId = useId()
  const plot = useMemo(() => {
    if (!frame.points.length) return null
    // Keep the same meter scale on both axes; sample only the already recorded surface points.
    const count = Math.min(750, frame.points.length)
    const points = Array.from({ length: count }, (_, index) => frame.points[Math.floor(index * frame.points.length / count)])
    let minX = Infinity, maxX = -Infinity, minZ = Infinity, maxZ = -Infinity
    for (const [x, , z] of frame.points) {
      minX = Math.min(minX, x); maxX = Math.max(maxX, x)
      minZ = Math.min(minZ, z); maxZ = Math.max(maxZ, z)
    }
    const width = Math.max(1, maxX - minX), height = Math.max(1, maxZ - minZ)
    const scale = Math.min(520 / width, 180 / height)
    const centerX = (minX + maxX) / 2, centerZ = (minZ + maxZ) / 2
    return { points, minX, maxX, minZ, maxZ, x: (value: number) => 320 + (value - centerX) * scale, z: (value: number) => 114 + (value - centerZ) * scale }
  }, [frame])
  if (!plot) return <p className="runtime-note">此观测没有可绘制的有限 NED 表面采样点。</p>
  return <figure className="geometry-survey-surfaces">
    <svg viewBox="0 0 620 260" role="img" aria-labelledby={titleId}>
      <title id={titleId}>已记录表面采样点的 NED X-Z 投影，Z 正方向向下，Y 轴折叠；空白不代表自由空间。</title>
      <path className="geometry-survey-axis" d="M 52 20 V 222 H 588" />
      <text x="56" y="16">Z ↓（m）</text><text x="574" y="251">X（m）</text>
      <text x={plot.x(plot.minX)} y="240" textAnchor="middle">{numberText(plot.minX, 1)}</text>
      {plot.maxX !== plot.minX ? <text x={plot.x(plot.maxX)} y="240" textAnchor="middle">{numberText(plot.maxX, 1)}</text> : null}
      <text x="46" y={plot.z(plot.minZ) + 4} textAnchor="end">{numberText(plot.minZ, 1)}</text>
      {plot.maxZ !== plot.minZ ? <text x="46" y={plot.z(plot.maxZ) + 4} textAnchor="end">{numberText(plot.maxZ, 1)}</text> : null}
      {plot.points.map(([x, y, z], index) => <circle key={index} cx={plot.x(x)} cy={plot.z(z)} r="1.7">
        <title>NED（m）：{numberText(x, 3)}，{numberText(y, 3)}，{numberText(z, 3)}</title>
      </circle>)}
    </svg>
    <figcaption className="runtime-note">显示 {plot.points.length}／{frame.points.length} 个已记录表面采样点，X、Z 轴按相同比例绘制，Y 轴折叠。空白表示未绘制样本，不能认定为自由空间。</figcaption>
  </figure>
}

function SurfacePointProjection({ dossier }: { dossier: Record<string, unknown> }) {
  const selectId = useId()
  const [open, setOpen] = useState(false)
  const [selected, setSelected] = useState('')
  const frames = useMemo(() => readSurfaceFrames(dossier), [dossier])
  const frame = frames.find(item => item.observationId === selected) || frames[0]
  return <details className="geometry-survey-projection" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>查看已记录表面采样点投影（非自由空间地图）</summary>
    {open ? <>
      <label className="runtime-field" htmlFor={selectId}>来源观测
        <select id={selectId} value={frame?.observationId || ''} disabled={!frames.length} onChange={event => setSelected(event.target.value)}>
          {frames.map(item => <option key={item.observationId} value={item.observationId}>{item.observationId}</option>)}
        </select>
      </label>
      {frame ? <SurfacePlot frame={frame} /> : <p className="runtime-note">证据中没有带有明确 NED 坐标的表面采样点。</p>}
      <p className="runtime-note">仅显示已保存深度经相机针孔假设反算的表面样本，未补全遮挡或未观测区域。</p>
    </> : null}
  </details>
}

function SurveyEntry({ survey, enabled, onChanged }: { survey: SurveyRecord; enabled: boolean; onChanged: (survey: SurveyRecord) => void }) {
  const formId = useId()
  const scopeRef = useRequestScope(`${survey.missionId}:${survey.runId}:${survey.id}`)
  const [reviewer, setReviewer] = useState('')
  const [comment, setComment] = useState('')
  const [verdict, setVerdict] = useState<SurveyReview['verdict']>('needs_more_evidence')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const [dossier, setDossier] = useState<Record<string, unknown> | null>(null)
  const [reading, setReading] = useState(false)
  const [readError, setReadError] = useState('')
  const readController = useRef<AbortController | null>(null)
  const canReview = survey.state === 'ready' && Boolean(survey.artifactSha256)

  async function readDossier() {
    const scope = scopeRef.current
    if (!scope.active || readController.current) return
    const controller = new AbortController()
    readController.current = controller
    scope.controllers.add(controller)
    setReading(true)
    setReadError('')
    try {
      const result = await runtimeRequest<{ survey: SurveyRecord; dossier: Record<string, unknown> }>(surveyUrl(survey.missionId, survey.id), undefined, controller.signal)
      if (result.survey.id !== survey.id || result.survey.missionId !== survey.missionId || result.survey.runId !== survey.runId || result.survey.artifactSha256 !== survey.artifactSha256) throw new Error('证据身份或完整性标识不匹配，请重新读取列表。')
      if (scope.active && !controller.signal.aborted) setDossier(result.dossier)
    } catch (error) {
      if (scope.active && !controller.signal.aborted) setReadError(messageOf(error))
    } finally {
      scope.controllers.delete(controller)
      if (readController.current === controller) readController.current = null
      if (scope.active) setReading(false)
    }
  }

  async function saveReview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const scope = scopeRef.current
    if (!scope.active || scope.busy || !enabled || !canReview || !reviewer.trim() || !comment.trim()) return
    scope.busy = true
    const controller = new AbortController()
    scope.controllers.add(controller)
    setPending(true)
    setError('')
    setSaved(false)
    try {
      const updated = await runtimeRequest<SurveyRecord>(`${surveyUrl(survey.missionId, survey.id)}/reviews`, {
        reviewer: reviewer.trim(), verdict, comment: comment.trim(), evidenceSha256: survey.artifactSha256,
      }, controller.signal)
      if (updated.id !== survey.id || updated.missionId !== survey.missionId || updated.runId !== survey.runId || updated.artifactSha256 !== survey.artifactSha256) throw new Error('复核回执与当前证据不匹配，请重新读取。')
      if (scope.active && !controller.signal.aborted) {
        onChanged(updated)
        setComment('')
        setSaved(true)
      }
    } catch (error) {
      if (scope.active && !controller.signal.aborted) setError(messageOf(error))
    } finally {
      scope.busy = false
      scope.controllers.delete(controller)
      if (scope.active) setPending(false)
    }
  }

  return <details className="geometry-survey-entry">
    <summary>{runtimeTime(survey.createdAt)} · {stateNames[survey.state] || survey.state} · {survey.id.slice(-8)}</summary>
    <SurveySummary survey={survey} />
    {canReview ? <>
      <div className="geometry-survey-actions">
        <a className="runtime-inline-link" href={`${surveyUrl(survey.missionId, survey.id)}/artifact`} download>下载完整证据 JSON</a>
        <FeedbackButton className="runtime-button" pending={reading} loadingLabel="正在读取证据" disabled={dossier !== null} onClick={() => void readDossier()}>{dossier ? '完整证据已读取' : '读取完整证据'}</FeedbackButton>
      </div>
      {readError ? <p className="runtime-warning" role="alert">{readError}</p> : null}
      {dossier ? <SurfacePointProjection dossier={dossier} /> : null}
      {dossier ? <details><summary>查看原始证据内容</summary><DossierJson dossier={dossier} /></details> : null}
      <form className="geometry-survey-review" onSubmit={event => void saveReview(event)}>
        <h4>记录复核意见</h4>
        <p className="runtime-note">意见绑定本份证据 SHA-256。保存意见后，区域、基地、包络和动作权限仍保持原状态。</p>
        <label htmlFor={`${formId}-reviewer`}>复核人</label>
        <input id={`${formId}-reviewer`} value={reviewer} required maxLength={80} autoComplete="name" disabled={!enabled || pending} onChange={event => { setReviewer(event.target.value); setSaved(false) }} />
        <label htmlFor={`${formId}-verdict`}>复核结论</label>
        <select id={`${formId}-verdict`} value={verdict} disabled={!enabled || pending} onChange={event => { setVerdict(event.target.value as SurveyReview['verdict']); setSaved(false) }}>
          <option value="needs_more_evidence">需要更多证据</option><option value="reject">不采纳本份证据</option>
        </select>
        <label htmlFor={`${formId}-comment`}>依据与仍需补充的证据</label>
        <textarea id={`${formId}-comment`} rows={3} value={comment} required maxLength={2000} disabled={!enabled || pending} onChange={event => { setComment(event.target.value); setSaved(false) }} />
        <FeedbackButton type="submit" className="runtime-button" pending={pending} loadingLabel="正在保存复核意见" disabled={!enabled || !reviewer.trim() || !comment.trim()}>保存复核意见</FeedbackButton>
        {error ? <p className="runtime-warning" role="alert">{error}</p> : null}
        {saved ? <p className="runtime-note" role="status">复核意见已保存，并绑定当前证据工件。</p> : null}
      </form>
    </> : null}
  </details>
}

export function GeometrySurveyPanel({ missionId, runId, enabled, events, refresh }: GeometrySurveyPanelProps) {
  const scopeKey = `${missionId}:${runId ?? ''}`
  const scopeRef = useRequestScope(scopeKey)
  const [revision, setRevision] = useState(0)
  const [listing, setListing] = useState<{ scope: string; request: string; surveys: SurveyRecord[]; error: string } | null>(null)
  const [action, setAction] = useState<{ scope: string; pending: boolean; error: string } | null>(null)
  let eventCursor = 0
  for (const event of events) {
    if (event.missionId === missionId && event.eventType.includes('survey')) eventCursor = Math.max(eventCursor, event.seq)
  }
  const requestKey = `${scopeKey}:${revision}:${eventCursor}`
  const surveys = listing?.scope === scopeKey ? listing.surveys : []
  const loading = listing?.request !== requestKey
  const listError = listing?.scope === scopeKey ? listing.error : ''
  const pending = action?.scope === scopeKey && action.pending
  const actionError = action?.scope === scopeKey ? action.error : ''
  const latestReady = surveys.find(survey => survey.state === 'ready')
  const building = surveys.some(survey => survey.state === 'building')

  useEffect(() => {
    const controller = new AbortController()
    let mounted = true
    runtimeRequest<{ surveys: SurveyRecord[] }>(surveyUrl(missionId), undefined, controller.signal)
      .then(result => {
        if (!Array.isArray(result.surveys)) throw new Error('未收到有效的证据列表。')
        const matching = result.surveys.filter(survey => survey.missionId === missionId && survey.runId === runId)
          .sort((a, b) => b.createdAt.localeCompare(a.createdAt) || b.id.localeCompare(a.id))
        if (mounted && !controller.signal.aborted) setListing({ scope: scopeKey, request: requestKey, surveys: matching, error: '' })
      })
      .catch(error => {
        if (mounted && !controller.signal.aborted) setListing(previous => ({ scope: scopeKey, request: requestKey, surveys: previous?.scope === scopeKey ? previous.surveys : [], error: messageOf(error) }))
      })
    return () => { mounted = false; controller.abort() }
  }, [missionId, runId, scopeKey, requestKey])

  function acceptRecord(record: SurveyRecord) {
    if (record.missionId !== missionId || record.runId !== runId) throw new Error('证据记录与所选运行不匹配。')
    setListing(previous => ({
      scope: scopeKey, request: previous?.request || requestKey, error: '',
      surveys: [record, ...(previous?.scope === scopeKey ? previous.surveys.filter(item => item.id !== record.id) : [])]
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt) || b.id.localeCompare(a.id)),
    }))
    setRevision(value => value + 1)
    refresh()
  }

  async function buildSurvey() {
    const scope = scopeRef.current
    if (!scope.active || scope.busy || !enabled || !runId || building) return
    scope.busy = true
    const controller = new AbortController()
    scope.controllers.add(controller)
    setAction({ scope: scopeKey, pending: true, error: '' })
    try {
      const record = await runtimeRequest<SurveyRecord>(surveyUrl(missionId), { clientRequestId: crypto.randomUUID() }, controller.signal)
      if (scope.active && !controller.signal.aborted) acceptRecord(record)
    } catch (error) {
      if (scope.active && !controller.signal.aborted) setAction({ scope: scopeKey, pending: false, error: messageOf(error) })
    } finally {
      scope.busy = false
      scope.controllers.delete(controller)
      if (scope.active) setAction(previous => previous?.scope === scopeKey ? { ...previous, pending: false } : previous)
    }
  }

  return <details className="geometry-survey-panel" id="research-geometry-survey">
    <summary>低空几何证据整理与复核（只读）</summary>
    <p className="runtime-note">整理本次运行已保存的 RGBD 观测与几何记录；仅读取已有文件，不采集新图像、不调用模型、不执行运动。</p>
    <p className="runtime-note">观测点不构成自由空间地图；同一视角的重复观测不构成多视角覆盖。</p>
    <div className="geometry-survey-actions">
      <FeedbackButton className="runtime-button" pending={Boolean(pending)} loadingLabel="正在整理证据" disabled={!enabled || !runId || loading || building} onClick={() => void buildSurvey()}>整理低空几何证据</FeedbackButton>
      <FeedbackButton className="runtime-button" pending={loading} loadingLabel="正在读取列表" onClick={() => setRevision(value => value + 1)}>重新读取</FeedbackButton>
    </div>
    {!runId ? <p className="runtime-note">任务开始并保存真实观测后，可整理对应运行的证据。</p> : null}
    {loading ? <p className="runtime-note" role="status">正在读取本次运行的证据整理记录。</p> : null}
    {listError ? <p className="runtime-warning" role="alert">读取证据列表失败：{listError}</p> : null}
    {actionError ? <p className="runtime-warning" role="alert">{actionError}</p> : null}
    {building ? <p className="runtime-note" role="status">已有证据正在整理；结果随本次运行事件更新，也可重新读取。</p> : null}
    {!loading && !listError && !surveys.length ? <p className="runtime-note">本次运行尚无证据整理记录。整理结果保留为独立证据，不改写原始观测与已有路径核验。</p> : null}
    {latestReady ? <><h3>最近一份完整证据</h3><SurveySummary survey={latestReady} /></> : null}
    {surveys.length ? <details className="geometry-survey-history">
      <summary>查看证据记录与填写复核意见（{surveys.length}）</summary>
      {surveys.map(survey => <SurveyEntry key={survey.id} survey={survey} enabled={enabled && !pending} onChanged={acceptRecord} />)}
    </details> : null}
  </details>
}
