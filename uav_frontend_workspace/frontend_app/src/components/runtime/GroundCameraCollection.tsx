import { useEffect, useId, useMemo, useRef, useState } from 'react'
import type { ResearchMission, RuntimeEvent } from '@/types/runView'
import { runtimeRequest } from '@/services/runtimeClient'
import { cameraJobForMission, latestGroundCameraJob } from '@/services/cameraProjection'
import { FeedbackButton } from '@/components/ui/FeedbackButton'
import './GroundCameraCollection.css'

export interface GroundCameraJob {
  id: string
  missionId: string
  state: string
  viewIndex?: number
  restoreVerified?: boolean
  pointingVerified?: boolean
  reason?: string
  restoreCheck?: unknown
  lastPoseComparison?: unknown
  plan?: Array<{ yawDegrees: number; pitchDegrees: number }>
}

interface GroundCameraCollectionProps {
  enabled: boolean
  unavailableReason?: string
  onCreated: (mission: ResearchMission) => void
  refresh: () => void
}

interface RequestScope {
  active: boolean
  busy: boolean
  controller: AbortController | null
}

const stateNames: Record<string, string> = {
  reserved: '已预留相机资源',
  queued: '已排队',
  waiting: '等待相机采集',
  pointing: '正在转动相机',
  pointed: '已转到采集视角',
  restore_pending: '等待恢复原始相机姿态',
  recovery_pending: '等待核查并恢复原始相机姿态',
  restoring: '正在恢复原始相机姿态',
  cancelled: '相机操作已取消',
  quarantined: '已隔离，需检查相机状态',
}

function numberText(value: unknown, digits = 1) {
  return typeof value === 'number' && Number.isFinite(value)
    ? value.toLocaleString('zh-CN', { maximumFractionDigits: digits }) : '未记录'
}

function verificationText(value: boolean | undefined) {
  return value === true ? '已通过' : value === false ? '尚未通过' : '未记录'
}

/** Reports only the supplied record; report and replay views do not start collection. */
export function GroundCameraStatus({ job }: { job?: GroundCameraJob | null }) {
  if (!job) return <p className="runtime-note">尚无地面多方向相机采集记录。</p>
  const stateLabel = job.state === 'completed'
    ? job.restoreVerified === true ? '相机操作已结束，原始姿态已验证恢复' : '相机操作结束，原始姿态恢复尚未验证'
    : stateNames[job.state] || job.state
  const hasView = typeof job.viewIndex === 'number' && Number.isInteger(job.viewIndex) && job.viewIndex >= 0
  const restoreValue = job.restoreCheck ?? (job.restoreVerified === true ? job.lastPoseComparison : undefined)
  const restoreCheck = restoreValue !== null && typeof restoreValue === 'object' && !Array.isArray(restoreValue)
    ? restoreValue as Record<string, unknown> : undefined

  return <div className="ground-camera-status">
    <p className="runtime-note" role="status">地面相机采集：{stateLabel}</p>
    <dl className="runtime-facts runtime-facts--compact">
      <div><dt>采集记录</dt><dd><code>{job.id}</code></dd></div>
      {hasView ? <div><dt>当前视角</dt><dd>第 {(job.viewIndex as number) + 1} 个{job.plan?.length ? `／共 ${job.plan.length} 个` : ''}</dd></div> : null}
      <div><dt>当前取证指向</dt><dd>{job.restoreVerified === true ? '已恢复原始视角' : verificationText(job.pointingVerified)}</dd></div>
      <div><dt>原始姿态恢复</dt><dd>{verificationText(job.restoreVerified)}</dd></div>
    </dl>
    {job.reason ? <p className={job.state === 'quarantined' ? 'runtime-warning' : 'runtime-note'}>{job.restoreVerified === true ? '已恢复，保留原中断原因：' : '原因：'}{job.reason}</p> : null}
    {restoreCheck ? <details>
      <summary>查看原始姿态恢复核验</summary>
      <dl className="runtime-facts runtime-facts--compact">
        <div><dt>姿态匹配</dt><dd>{verificationText(typeof restoreCheck.matches === 'boolean' ? restoreCheck.matches : undefined)}</dd></div>
        <div><dt>位置误差</dt><dd>{numberText(restoreCheck.positionErrorMeters, 4)}{typeof restoreCheck.positionErrorMeters === 'number' && Number.isFinite(restoreCheck.positionErrorMeters) ? ' m' : ''}</dd></div>
        <div><dt>方向误差</dt><dd>{numberText(restoreCheck.orientationErrorDegrees, 3)}{typeof restoreCheck.orientationErrorDegrees === 'number' && Number.isFinite(restoreCheck.orientationErrorDegrees) ? '°' : ''}</dd></div>
      </dl>
    </details> : null}
    {job.plan?.length ? <details>
      <summary>查看采集视角计划</summary>
      <ol className="ground-camera-plan">{job.plan.map((view, index) => <li key={index}>
        世界偏航 {numberText(view.yawDegrees)}° · 俯仰 {numberText(view.pitchDegrees)}°
      </li>)}</ol>
    </details> : null}
    <p className="runtime-note">此状态描述相机采集与姿态恢复；任务目标是否满足仍以实际观测证据为准。</p>
  </div>
}

/** Research view confirms the persisted job; request replies are scoped to one selection. */
export function GroundCameraMissionStatus({ mission, events, connected }: { mission: ResearchMission; events: RuntimeEvent[]; connected: boolean }) {
  const identity = useMemo(() => ({ id: mission.id, runId: mission.runId, cameraJobId: mission.cameraJobId }), [mission.id, mission.runId, mission.cameraJobId])
  const [record, setRecord] = useState<{ identity: typeof identity; job?: GroundCameraJob; error?: string }>()
  const sequence = events.at(-1)?.seq
  useEffect(() => {
    if (!identity.cameraJobId || !connected) return
    const controller = new AbortController()
    runtimeRequest<{ cameraJob: unknown }>(`/api/runtime/missions/${encodeURIComponent(identity.id)}/camera-job`, undefined, controller.signal)
      .then(response => {
        const job = cameraJobForMission(identity, response.cameraJob)
        if (!job) throw new Error('相机记录归属或格式不完整，未采用该响应。')
        if (!controller.signal.aborted) setRecord({ identity, job })
      })
      .catch(error => {
        if (!controller.signal.aborted) setRecord(previous => ({ identity, job: previous?.identity === identity ? previous.job : undefined, error: error instanceof Error ? error.message : String(error) }))
      })
    return () => controller.abort()
  }, [identity, sequence, connected])
  const current = record?.identity === identity ? record : undefined
  return <section className="ground-camera-mission-status">
    <h3>地面相机操作与恢复</h3>
    <GroundCameraStatus job={current?.job ?? latestGroundCameraJob(mission, events)} />
    {current?.error && <p className="runtime-warning" role="status">状态读取失败：{current.error} 可使用页面的重新读取操作重试。</p>}
  </section>
}

export function GroundCameraCollection({ enabled, unavailableReason, onCreated, refresh }: GroundCameraCollectionProps) {
  const headingId = useId()
  const scopeRef = useRef<RequestScope>({ active: false, busy: false, controller: null })
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [createdId, setCreatedId] = useState('')

  useEffect(() => {
    const scope: RequestScope = { active: true, busy: false, controller: null }
    scopeRef.current = scope
    return () => {
      scope.active = false
      scope.controller?.abort()
    }
  }, [])

  async function collect() {
    const scope = scopeRef.current
    if (!scope.active || scope.busy || !enabled) return
    const controller = new AbortController()
    scope.busy = true
    scope.controller = controller
    setPending(true)
    setError('')
    setCreatedId('')
    let receipt: { mission: ResearchMission; cameraJob: GroundCameraJob }
    try {
      receipt = await runtimeRequest('/api/runtime/camera-collections', {}, controller.signal)
      if (!receipt.mission?.id || !receipt.cameraJob?.id || typeof receipt.cameraJob.state !== 'string') {
        throw new Error('采集回执不完整，请重新读取运行时状态后确认。')
      }
    } catch (failure) {
      if (scope.active && !controller.signal.aborted) {
        setError(failure instanceof Error ? failure.message : String(failure))
      }
      return
    } finally {
      scope.busy = false
      scope.controller = null
      if (scope.active && !controller.signal.aborted) setPending(false)
    }
    if (!scope.active || controller.signal.aborted) return
    setCreatedId(receipt.cameraJob.id)
    onCreated(receipt.mission)
    if (scope.active && !controller.signal.aborted) refresh()
  }

  return <section className="ground-camera-collection" aria-labelledby={headingId}>
    <h3 id={headingId}>地面多方向相机采集</h3>
    <p className="runtime-note">实际原地转动相机，采集 3 帧后恢复原始姿态；不飞行、不调用大模型。</p>
    <FeedbackButton className="runtime-button" pending={pending} loadingLabel="正在创建采集任务" disabled={!enabled || pending} onClick={() => void collect()}>执行地面相机采集</FeedbackButton>
    {!enabled ? <p className="runtime-note">{unavailableReason || '当前条件不允许执行地面相机采集。'}</p> : null}
    {error ? <p className="runtime-warning" role="alert">{error}</p> : null}
    {createdId ? <p className="runtime-note" role="status">已创建采集记录 <code>{createdId}</code>，采集与姿态恢复结果以实时状态为准。</p> : null}
  </section>
}
