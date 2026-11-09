import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useRunSelection } from '@/hooks/useRunSelection'
import { runtimeRequest as request } from '@/services/runtimeClient'
import { runKey } from '@/services/runProjection'
import type { ResearchMission } from '@/types/runView'
import { FeedbackButton } from '@/components/ui/FeedbackButton'
import { DetailDrawer } from '@/components/ui/DetailDrawer'
import { RuntimeEvidence } from '@/components/runtime/RuntimeEvidence'
import { PathCheckTool } from '@/components/runtime/PathCheckTool'
import { GeometrySurveyPanel } from '@/components/runtime/GeometrySurveyPanel'
import { GroundCameraCollection, GroundCameraMissionStatus, GroundCameraStatus } from '@/components/runtime/GroundCameraCollection'
import { EnvironmentEvidence } from '@/components/runtime/EnvironmentEvidence'
import { GroundContactEvidence } from '@/components/runtime/GroundContactEvidence'
import { ObservationTaskForm } from '@/components/runtime/ObservationTaskForm'
import { observationResultText, observationTaskStateNames } from '@/services/observationTasks'
import '@/components/runtime/observationTask.css'
import { runtimeEventNames } from '@/components/runtime/runtimePresentation'
import '@/components/runtime/runtimeViews.css'
import './researchRuntime.css'

const phaseNames: Record<string, string> = {
  idle: '空闲', reserved: '已预留', queued: '待执行', taking_off: '正在起飞', ascending: '升至诊断高度', hovering: '正在悬停',
  landing: '正在降落', recovery_hold: '停止动作并保持', quarantined: '状态待人工核查',
  confirming_ground: '停桨后核对原生降落状态', releasing: '核对控制已释放',
  passed: '原地起降通过', failed_landed: '诊断未通过，已降落', preflight_rejected: '起飞前检查未通过',
  interrupted_landed: '已核对地面状态，原诊断中断',
}
const diagnosticReasons: Record<string, string> = {
  runtime_heartbeat_lost: '任务运行时失联，按恢复策略结束', operator_abort: '操作员中止',
  takeoff_timeout: '默认起飞未达到检查条件', climb_timeout: '升高超时',
  executor_rpc_or_storage_failure: '执行接口或记录异常', diagnostic_envelope_exceeded: '超出诊断范围',
}

const stateNames: Record<string, string> = {
  draft: '待启动', running: '采集中', paused: '已暂停', unconfirmed: '采集结束，任务未确认',
  failed: '执行失败', aborted: '已中止', interrupted: '服务中断，未自动续接',
}
const constraintNames: Record<string, string> = {
  no_landing: '不降落', landing: '要求降落', order: '按顺序执行', dwell: '停留', avoid: '避开指定区域', numeric_limit: '数值限制',
}
const eventNames: Record<string, string> = {
  ...runtimeEventNames,
  mission_created: '任务已保存', mission_started: '开始只读采集', observation_captured: '收到真实观测',
  shadow_decision: '记录观察建议', foresight_unavailable: '预测模型尚未就绪', shadow_collection_complete: '达到观察预算',
  task_paused: '暂停采集', task_resumed: '恢复采集', task_aborted: '中止采集', runtime_error: '运行异常',
  evidence_unconfirmed: '视觉证据尚未满足完成条件',
  perception_diagnostic: '保存模型或几何诊断结果',
  time_budget_exhausted: '时间预算耗尽', observation_after_budget: '预算结束后的观测未采用',
  observation_ignored_after_state_change: '状态改变后的观测未采用', runtime_recovered_without_replay: '恢复记录，未重放动作',
}

export function ResearchRuntimePage() {
  const [text, setText] = useState('检查施工路口，悬停5秒，不要降落')
  const [parser, setParser] = useState('online')
  const [sensorFrames, setSensorFrames] = useState('6')
  const [artifactBytes, setArtifactBytes] = useState('67108864')
  const [configurations, setConfigurations] = useState<Array<{ id: string; label: string }>>([])
  const [runConfigId, setRunConfigId] = useState('')
  const [configurationError, setConfigurationError] = useState('')
  const { ref, search, model, health, perception, execution, missions, observationTaskReport, connected, selectionError: taskError, select, refresh, diagnostic: selectedDiagnostic } = useRunSelection()
  const rawMission = ref?.source === 'runtime' ? model?.mission ?? null : null
  const mission = rawMission && { ...rawMission, latestObservation: model?.observations.find(o => o.observationId === rawMission.latestObservation?.observationId) }
  const selected = ref?.source === 'runtime' ? ref.missionId : ''
  const events = model?.events ?? []
  const [queries, setQueries] = useState('a city street, a rooftop with solar panels, a fountain')
  const [analysisBackend, setAnalysisBackend] = useState<string | null>(null)
  const analyzing = analysisBackend !== null
  const [diagnosticAction, setDiagnosticAction] = useState<string | null>(null)
  const diagnosticBusy = diagnosticAction !== null
  const selectionKey = ref ? runKey(ref) : ''
  const [errorRecord, setErrorRecord] = useState({ key: '', message: '' })
  const error = errorRecord.key === selectionKey ? errorRecord.message : ''
  function setError(message: string) { setErrorRecord({ key: selectionKey, message }) }
  const [missionAction, setMissionAction] = useState<string | null>(null)
  const busy = missionAction !== null
  const [eventDetail, setEventDetail] = useState<{ key: string; seq: number } | null>(null)
  const detailEvent = eventDetail?.key === selectionKey ? events.find(e => e.seq === eventDetail.seq) : undefined
  const selectionRef = useRef(selectionKey)
  useEffect(() => { selectionRef.current = selectionKey }, [selectionKey])
  const configurationService = health?.capabilities.pathCheck ? health.instanceId : undefined
  const cameraAvailable = Boolean(health?.capabilities.groundCameraCollection)
  const environmentInstance = health?.capabilities.environmentEvidence && health.instanceId
  const contactInstance = health?.capabilities.contactEvidence && health.instanceId
  const cameraTelemetry = execution?.executor.telemetry
  const cameraUnavailableReason = !connected || !execution?.executor.connected ? '请先连接运行时与执行服务。'
    : health?.maintenance ? '服务正在维护，完成后可提交。'
    : execution?.executor.quarantined || execution?.executor.cameraQuarantined ? '执行状态已隔离，请先核查并恢复。'
    : health?.activeCameraJobId || execution?.executor.activeCameraJobId ? '已有相机操作占用，等待其结束与原始姿态核验。'
    : health?.activeMissionId || execution?.activeDiagnosticId ? '已有任务或起降诊断占用，请等待结束。'
    : health?.captureRecoveryPending?.length ? '存在待核对的采集占用，请先完成恢复核对。'
    : cameraTelemetry?.landed !== true || cameraTelemetry?.apiControl !== false || typeof cameraTelemetry?.speed !== 'number' || !Number.isFinite(cameraTelemetry.speed) || cameraTelemetry.speed < 0 || cameraTelemetry.speed >= .1 ? '需要确认飞机着地、静止且飞行控制已释放。'
    : execution?.executor.phase !== 'idle' ? '等待执行服务空闲。' : ''
  useEffect(() => {
    if (!configurationService) return
    const controller = new AbortController()
    request<{ profiles: Array<{ id: string; label: string }> }>('/api/runtime/configurations', undefined, controller.signal)
      .then(result => { setConfigurations(result.profiles); setConfigurationError('') })
      .catch(e => { if (!controller.signal.aborted) setConfigurationError(e instanceof Error ? e.message : String(e)) })
    return () => controller.abort()
  }, [configurationService])

  async function act(action: 'create' | 'start' | 'pause' | 'resume' | 'abort') {
    setMissionAction(action)
    setError('')
    const origin = selectionRef.current
    try {
      if (action === 'create') {
        const m = await request<ResearchMission>('/api/runtime/missions', { text, parser, mode: 'shadow', ...(configurationService && runConfigId ? { runConfigId } : {}), budget: { maxSensorFrames: Number(sensorFrames), maxArtifactBytes: Number(artifactBytes) } })
        if (selectionRef.current === origin) select({ source: 'runtime', missionId: m.id, runId: m.runId, view: 'live' })
        refresh()
      } else if (mission) {
        const base = `/api/runtime/missions/${mission.id}`
        const updated = await request<ResearchMission>(action === 'start' ? `${base}/start` : `${base}/commands`, action === 'start' ? {} : { command: action })
        if (selectionRef.current === origin) select({ source: 'runtime', missionId: updated.id, runId: updated.runId, view: 'live' })
        refresh()
      }
    } catch (e) { if (selectionRef.current === origin) setError(String(e instanceof Error ? e.message : e)) }
    finally { setMissionAction(null) }
  }

  async function analyze(backend: 'openclip' | 'grounding_dino' | 'geometry') {
    if (!mission?.latestObservation) return
    const id = mission.id
    const origin = selectionKey
    setAnalysisBackend(backend)
    setError('')
    try {
      const queryList = queries.split(/[,，]/).map(q => q.trim()).filter(Boolean)
      const k = mission.latestObservation.intrinsics
      const body = backend === 'geometry'
        ? { backend, mode: 'historical', observationId: mission.latestObservation.observationId, pixel: [Math.floor(k.width / 2), Math.floor(k.height * .75)] }
        : { backend, mode: 'historical', observationId: mission.latestObservation.observationId, queries: queryList }
      await request(`/api/runtime/missions/${id}/analyze`, body)
      refresh()
    } catch (e) { if (selectionRef.current === origin) setError(String(e instanceof Error ? e.message : e)) }
    finally { setAnalysisBackend(null) }
  }

  async function diagnostic(action: 'start' | 'abort' | 'reconcile' | 'recover-ground' | 'camera-recover') {
    const origin = selectionKey
    setDiagnosticAction(action)
    setError('')
    try {
      const base = '/api/runtime/executor'
      if (action === 'start') await request(`${base}/diagnostics`, { kind: 'in_place_takeoff_hover_land_v1' })
      if (action === 'abort' && execution?.activeDiagnosticId) await request(`${base}/diagnostics/${execution.activeDiagnosticId}/abort`, {})
      if (action === 'reconcile') await request(`${base}/reconcile`, {})
      if (action === 'recover-ground') await request(`${base}/recover-ground`, {})
      if (action === 'camera-recover') await request('/api/runtime/camera-recover', {})
      refresh()
    } catch (e) { if (selectionRef.current === origin) setError(`执行诊断：${e instanceof Error ? e.message : String(e)}`) }
    finally { setDiagnosticAction(null) }
  }

  return <div className="page-shell research-page">
    <section className="page-hero">
      <h1>任务证据与观察记录</h1>
      <p>建立任务、采集观测并运行模型诊断。巡检采集与独立起降分别记录。</p>
      <p className="ui-meta" role="status">{connected ? '独立服务已连接 · 关闭网页后采集继续' : '运行服务未连接 · 请打开研究启动入口'}</p>
    </section>
    <nav className="research-section-nav" aria-label="研究工具">{health?.capabilities.boundedObservationTasks && <a href="#bounded-observation-task">受限观察</a>}<a href="#research-task-capture">任务与采集</a>{mission?.latestObservation && <a href="#research-perception">感知分析</a>}{cameraAvailable && <a href="#ground-camera-collection">地面相机</a>}{environmentInstance && <a href="#environment-evidence">环境依据</a>}{contactInstance && <a href="#ground-contact-evidence">接触诊断</a>}<a href="#execution-diagnostics">执行诊断</a><a href="#research-events">事件记录</a></nav>
    {(error || taskError) && <div className="research-error" role="alert">{error || taskError}<button type="button" onClick={() => { setError(''); refresh() }}>重新读取</button></div>}
    {health?.capabilities.boundedObservationTasks && <ObservationTaskForm />}
    {ref?.source === 'observation_task' && observationTaskReport && <section className="research-panel"><h2>当前有限观察任务</h2><p>{observationTaskStateNames[observationTaskReport.task.derivedState || observationTaskReport.task.state] || observationTaskReport.task.state}</p><dl className="runtime-facts runtime-facts--horizontal">{(['motion', 'capture', 'controlSession', 'semanticMission'] as const).map((key, index) => <div key={key}><dt>{['受限运动', '真实采集', '飞行控制会话', '语义巡检结果'][index]}</dt><dd>{observationResultText(key, observationTaskReport.result[key])}</dd></div>)}</dl><p><Link className="runtime-inline-link" to={`/mission-control${search}`}>打开本次任务总控与操作</Link> · <Link className="runtime-inline-link" to={`/mission-report${search}`}>核对原图、过程与报告</Link></p></section>}
    <div className="research-columns" id="research-task-capture">
      <section className="research-panel research-task-form">
        <h2>建立任务</h2>
        <p className="runtime-note">保留目标、顺序与限制，生成任务后检查解析结果。</p>
        <form onSubmit={e => { e.preventDefault(); if (!busy && connected && text.trim()) void act('create') }}>
        <label htmlFor="research-text">任务指令</label>
        <textarea id="research-text" value={text} onChange={e => setText(e.target.value)} rows={4} maxLength={8000} />
        <label htmlFor="research-parser">解析方式</label>
        <select id="research-parser" value={parser} onChange={e => setParser(e.target.value)}>
          <option value="online">在线语义解析（调用已配置模型）</option>
          <option value="offline">离线规则检查（部分语义覆盖）</option>
        </select>
        {configurationService && <><label htmlFor="research-run-config">运行配置</label><select id="research-run-config" value={runConfigId} disabled={busy} onChange={e => setRunConfigId(e.target.value)}><option value="">默认只读采集</option>{configurations.map(c => <option key={c.id} value={c.id}>{c.label}</option>)}</select>{configurationError && <p className="runtime-warning" role="status">配置读取失败：{configurationError}。默认只读配置仍可使用。</p>}</>}
        <details><summary>采集预算</summary>
          <label htmlFor="research-sensor-frames">RGBD 请求上限</label>
          <input id="research-sensor-frames" type="number" required min="1" max="120" step="1" value={sensorFrames} onChange={e => setSensorFrames(e.target.value)} />
          <label htmlFor="research-artifact-bytes">观测文件上限（字节）</label>
          <input id="research-artifact-bytes" type="number" required min="1" max="268435456" step="1" value={artifactBytes} onChange={e => setArtifactBytes(e.target.value)} />
          <p className="runtime-note">默认 64 MiB。未采用和失败的采集也计入请求次数；文件上限覆盖 RGB、深度和观测元数据。</p>
        </details>
        <FeedbackButton type="submit" className="research-primary" pending={missionAction === 'create'} loadingLabel="正在生成任务" disabled={busy || !connected || !text.trim()}>生成并保存任务</FeedbackButton>
        </form>
        <label htmlFor="research-history">历史任务</label>
        <select id="research-history" value={selected} onChange={e => { const m = missions.find(item => item.id === e.target.value); if (m) select({ source: 'runtime', missionId: m.id, runId: m.runId, view: ['draft', 'running', 'paused'].includes(m.state) ? 'live' : 'replay' }) }}>
          <option value="" disabled>选择已保存任务（与顶栏同步）</option>
          {missions.map(m => <option key={m.id} value={m.id}>{m.contract.originalText.slice(0, 32)} · {stateNames[m.state] || m.state} · {m.id.slice(-8)}</option>)}
          {selected && !missions.some(m => m.id === selected) && <option value={selected}>正在读取所选任务</option>}
        </select>
      </section>
      <section className="research-panel research-current-record">
        <h2>当前任务与证据</h2>
        {mission ? <>
          <p><strong>{stateNames[mission.state] || mission.state}</strong> · 已采集 {mission.observationCount} 次</p>
          <p>{mission.contract.originalText}</p>
          <ol>{mission.contract.targets.map((target, i) => <li key={i}>{target.description}{!target.candidatePoiIds.length && '（需要视觉搜索）'}</li>)}</ol>
          <p>约束：{mission.contract.constraints.map(c => `${constraintNames[c.kind] || c.kind}${c.seconds ? ` ${c.seconds} 秒` : ''}`).join('、') || '未提取到额外约束'}</p>
          {mission.contract.semanticReviewRequired && <p>离线解析仅覆盖部分语义，当前任务不会据此自动飞行。</p>}
          {mission.contract.issues.length > 0 && <p role="alert">需补充说明：{mission.contract.issues.join('；')}。修改完整指令后建立新任务，原记录保留。</p>}
          <div className="research-actions">
            <FeedbackButton type="button" disabled={busy || !connected || Boolean(taskError) || Boolean(health?.maintenance) || Boolean(health?.activeCameraJobId) || Boolean(mission.cameraJobId) || mission.state !== 'draft' || mission.contract.issues.length > 0} pending={missionAction === 'start'} loadingLabel="请求启动中" onClick={() => void act('start')}>开始只读采集</FeedbackButton>
            <FeedbackButton type="button" disabled={busy || !connected || Boolean(taskError) || mission.state !== 'running'} pending={missionAction === 'pause'} loadingLabel="请求暂停中" onClick={() => void act('pause')}>暂停</FeedbackButton>
            <FeedbackButton type="button" disabled={busy || !connected || Boolean(taskError) || mission.state !== 'paused'} pending={missionAction === 'resume'} loadingLabel="请求继续中" onClick={() => void act('resume')}>继续</FeedbackButton>
            <FeedbackButton type="button" disabled={busy || !connected || Boolean(taskError) || !['draft', 'running', 'paused'].includes(mission.state)} pending={missionAction === 'abort'} loadingLabel="请求中止中" onClick={() => void act('abort')}>中止</FeedbackButton>
          </div>
          <p>运行编号：{mission.runId || '尚未开始'}</p>
          <p>巡检完成：{mission.result.inspection_complete === 'satisfied' ? '已确认' : '未确认'}</p>
          {mission.cameraJobId && <GroundCameraMissionStatus key={`camera:${selectionKey}`} mission={mission} events={events} connected={connected && !taskError} />}
          <RuntimeEvidence key={`${mission.id}:${mission.latestObservation?.observationId || ''}`} missionId={mission.id} observation={mission.latestObservation} analyses={model?.analyses || []} />
          {health?.capabilities.pathCheck && <PathCheckTool key={`${mission.id}:${mission.runId || ''}`} mission={mission} events={events} enabled={connected && !taskError} refresh={refresh} />}
          {health?.capabilities.geometrySurvey && mission.contract.runConfiguration?.regionSnapshot && <GeometrySurveyPanel key={`survey:${mission.id}:${mission.runId || ''}`} missionId={mission.id} runId={mission.runId} events={events} enabled={connected && !taskError && !['draft', 'running', 'paused'].includes(mission.state)} refresh={refresh} />}
          {mission.latestObservation && <section className="research-perception" id="research-perception">
            <h3>感知与几何诊断</h3>
            <p>{perception?.available ? '独立感知服务已连接' : '感知服务未连接'}。结果先用于诊断，尚不作为巡检完成依据。</p>
            <label htmlFor="research-queries">候选描述或检测对象（英文，逗号分隔）</label>
            <input id="research-queries" value={queries} maxLength={1000} onChange={e => setQueries(e.target.value)} />
            <div className="research-actions">
              <FeedbackButton type="button" disabled={analyzing || !connected || Boolean(taskError) || !perception?.models?.openclip?.configured} pending={analysisBackend === 'openclip'} loadingLabel="正在分析" onClick={() => void analyze('openclip')}>提取视觉特征与排序</FeedbackButton>
              <FeedbackButton type="button" disabled={analyzing || !connected || Boolean(taskError) || !perception?.models?.grounding_dino?.configured} pending={analysisBackend === 'grounding_dino'} loadingLabel="正在分析" onClick={() => void analyze('grounding_dino')}>开放词汇检测</FeedbackButton>
              <FeedbackButton type="button" disabled={analyzing || !connected || Boolean(taskError) || !perception?.available} pending={analysisBackend === 'geometry'} loadingLabel="正在分析" onClick={() => void analyze('geometry')}>检查图像下方采样点几何</FeedbackButton>
            </div>
            {analyzing && <p role="status">正在本机计算，首次加载可能需要约一分钟；采集与暂停操作仍可独立进行……</p>}
          </section>}
          <p><Link to={`/mission-control${search}`}>查看同次运行总控</Link> · <Link to={`/mission-report${search}`}>查看同次运行事实报告</Link></p>
          <a href={`/api/runtime/missions/${mission.id}/report`} target="_blank" rel="noreferrer">查看完整原始报告</a>
        </> : <p>生成任务或选择历史记录后，查看契约、采集进度和真实证据。</p>}
      </section>
    </div>
    {cameraAvailable && <section className="research-panel" id="ground-camera-collection">
      <GroundCameraCollection enabled={!cameraUnavailableReason} unavailableReason={cameraUnavailableReason} refresh={refresh} onCreated={created => {
        if (selectionRef.current === selectionKey) select({ source: 'runtime', missionId: created.id, runId: created.runId, view: 'live' })
      }} />
      {execution?.executor.cameraJob && execution.executor.cameraJob.id === execution.executor.activeCameraJobId && <GroundCameraStatus job={execution.executor.cameraJob} />}
      {execution?.executor.cameraQuarantined && <FeedbackButton type="button" disabled={diagnosticBusy || !connected || !execution.executor.connected || Boolean(health?.maintenance)} pending={diagnosticAction === 'camera-recover'} loadingLabel="提交相机恢复核查中" onClick={() => void diagnostic('camera-recover')}>核查并恢复原始相机姿态</FeedbackButton>}
    </section>}
    {environmentInstance && <EnvironmentEvidence key={`environment:${environmentInstance}`} connected={connected} serviceInstance={environmentInstance} />}
    {contactInstance && <GroundContactEvidence key={`contact:${contactInstance}`} connected={connected} serviceInstance={contactInstance} />}
    <section className="research-panel" id="execution-diagnostics">
      <h2>独立执行与原地起降诊断</h2>
      {ref?.source === 'diagnostic' && <p>当前共享选择：{ref.diagnosticId} · {selectedDiagnostic?.diagnostic.state || '正在读取'}。<Link to={`/mission-report${search}`}>查看这次诊断报告</Link></p>}
      <p>此操作会实际控制仿真无人机原地起飞、悬停并降落。它独立于上方巡检任务，不使用位姿钳制，诊断通过也不代表巡检完成。</p>
      <p>{execution?.executor.available ? `执行服务已连接 · ${phaseNames[execution.executor.phase || 'idle'] || execution.executor.phase}` : '执行服务未连接，请使用研究启动入口。'}{execution?.executor.quarantined && ' · 请先核查实际飞机状态。'}</p>
      <div className="research-actions">
        <FeedbackButton type="button" disabled={diagnosticBusy || !connected || !execution?.executor.connected || execution.executor.quarantined || Boolean(health?.maintenance) || Boolean(health?.activeMissionId) || Boolean(health?.activeCameraJobId) || Boolean(execution.executor.activeCameraJobId) || Boolean(execution.activeDiagnosticId)} pending={diagnosticAction === 'start'} loadingLabel="提交诊断中" onClick={() => void diagnostic('start')}>执行原地起飞—悬停—降落诊断</FeedbackButton>
        <FeedbackButton type="button" disabled={diagnosticBusy || !connected || !execution?.activeDiagnosticId} pending={diagnosticAction === 'abort'} loadingLabel="请求中止中" onClick={() => void diagnostic('abort')}>中止诊断并恢复降落</FeedbackButton>
        <FeedbackButton type="button" disabled={diagnosticBusy || !connected || !execution?.executor.connected || Boolean(health?.activeCameraJobId) || Boolean(execution.executor.activeCameraJobId) || !['idle', 'quarantined'].includes(execution.executor.phase || '')} pending={diagnosticAction === 'reconcile'} loadingLabel="核对中" onClick={() => void diagnostic('reconcile')}>只核对地面状态，清理中断占用</FeedbackButton>
        <FeedbackButton type="button" disabled={diagnosticBusy || !connected || !execution?.executor.quarantined || !execution.activeDiagnosticId} pending={diagnosticAction === 'recover-ground'} loadingLabel="请求恢复中" onClick={() => void diagnostic('recover-ground')}>检查原起飞地面接触并恢复停桨</FeedbackButton>
      </div>
      {execution?.diagnostics[0] && <div>
        <p>{phaseNames[execution.diagnostics[0].state] || execution.diagnostics[0].state}{execution.diagnostics[0].reason ? ` · ${diagnosticReasons[execution.diagnostics[0].reason] || execution.diagnostics[0].reason}` : ''}</p>
        <p>最大相对高度 {execution.diagnostics[0].maxHeight?.toFixed(2) ?? '待测'} 米；最大水平漂移 {execution.diagnostics[0].maxHorizontalDrift?.toFixed(2) ?? '待测'} 米。</p>
        <a href={`/api/runtime/executor/diagnostics/${execution.diagnostics[0].id}/report`} target="_blank" rel="noreferrer">查看起降诊断与控制记录</a>
      </div>}
      {Boolean(execution?.diagnostics.length) && <details><summary>查看最近起降诊断记录</summary><ul>{execution?.diagnostics.slice(0, 5).map(item => <li key={item.id}>
        <button type="button" onClick={() => select({ source: 'diagnostic', diagnosticId: item.id, view: 'replay' })}>选择并跨页查看</button>{' '}
        <a href={`/api/runtime/executor/diagnostics/${item.id}/report`} target="_blank" rel="noreferrer">{phaseNames[item.state] || item.state} · {item.id.slice(-8)}</a>
        {item.reason && ` · ${diagnosticReasons[item.reason] || item.reason}`}
      </li>)}</ul></details>}
    </section>
    <section className="research-panel" id="research-events">
      <h2>决策与观测轨迹</h2>
      {!events.length && <p>尚无任务事件。</p>}
      <ol className="research-events">{events.map(e => <li key={e.seq}>
        <time>{new Date(e.recordedAt).toLocaleTimeString('zh-CN')}</time><strong>{eventNames[e.eventType] || e.eventType}</strong>
        <button type="button" className="research-event-detail" aria-haspopup="dialog" onClick={() => setEventDetail({ key: selectionKey, seq: e.seq })}>查看事件依据</button>
      </li>)}</ol>
    </section>
    <DetailDrawer open={Boolean(detailEvent)} onClose={() => setEventDetail(null)} title="研究事件依据" description={detailEvent ? `#${detailEvent.seq} · ${eventNames[detailEvent.eventType] || detailEvent.eventType}` : undefined}><pre>{detailEvent && JSON.stringify(detailEvent.payload, null, 2)}</pre></DetailDrawer>
  </div>
}
