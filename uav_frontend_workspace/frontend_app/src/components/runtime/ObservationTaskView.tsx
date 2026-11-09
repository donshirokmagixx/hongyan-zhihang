import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import type { ObservationTaskReport, ObservationTaskEvent, MotionObservation } from '@/types/observationTask'
import { useRunSelection } from '@/hooks/useRunSelection'
import { runtimeRequest } from '@/services/runtimeClient'
import { motionArtifactUrl, observationCommandId, observationResultText, observationTaskStateNames } from '@/services/observationTasks'
import { FeedbackButton } from '@/components/ui/FeedbackButton'
import { DetailDrawer } from '@/components/ui/DetailDrawer'
import { ImageLightbox } from '@/components/ui/ImageLightbox'
import { TaskEvidenceVerificationPanel } from './TaskEvidenceVerificationPanel'
import './runtimeViews.css'
import './observationTask.css'

const resultLabels = { motion: '受限运动', capture: '真实采集', controlSession: '飞行控制会话', semanticMission: '语义巡检结果' }
const eventNames: Record<string, string> = {
  created: '契约已保存', task_created: '契约已保存', start_attempted: '已持久记录启动请求',
  accepted: '执行请求已接受', task_accepted: '已关联真实运行', abort_requested: '中止请求已提交',
  reconciled: '过程与工件已核对', interrupted: '服务中断，未重放动作', dispatch_unknown: '启动回执不确定',
  capture_window_opened: '实际停稳观察窗口开放', capture_window_closed: '观察窗口关闭',
  native_run_accepted: '已关联真实飞行运行', native_start_rejected_before_dispatch: '原生执行在接受前拒绝启动',
  dispatch_outcome_unconfirmed: '启动结果不确定，等待核对', abort_receipt_unconfirmed: '中止回执尚未确认',
  task_reconciled: '任务过程与控制占用已核对', runtime_interrupted: '运行时中断，未重放动作',
}
const timeText = (value?: string) => value ? new Date(value).toLocaleString('zh-CN', { hour12: false }) : '未记录'
const isTerminal = (state?: string) => Boolean(state && ['passed', 'failed_landed', 'preflight_rejected', 'interrupted_landed', 'interrupted_scene_ended', 'quarantined'].includes(state))
const trialStateNames: Record<string, string> = { queued: '等待动作监管', ascending: '升至审核高度', hovering: '停稳核对', horizontal: '短距离往返与观察', stopping: '停止运动并核对', landing: '返回后降落', ground_stopping: '地面停止核对', confirming_ground: '确认原生接地', releasing: '释放飞行控制', passed: '受限运动通过', failed_landed: '运动未通过，已降落', interrupted_landed: '任务中断，已核对降落', interrupted_scene_ended: '任务中断，原场景已退出', quarantined: '执行状态隔离，需核查', preflight_rejected: '执行前检查拒绝' }

function ObservationImage({ packet }: { packet: MotionObservation | null | undefined }) {
  const [failed, setFailed] = useState(false)
  const [lightbox, setLightbox] = useState(false)
  const [detail, setDetail] = useState(false)
  if (!packet) return <div className="runtime-empty"><strong>尚无已核对归属的真实观测</strong><p>等待实际停稳窗口、采集返回及进程退出核对。未采用或残缺工件保留在账本中。</p></div>
  const imageUrl = motionArtifactUrl(packet.runId, packet.observationId, 'rgb.png')
  return <div className="runtime-evidence">
    <div className="runtime-evidence__toolbar"><span>原始 RGB · {packet.intrinsics.width} × {packet.intrinsics.height}</span><button type="button" className="runtime-button" disabled={failed} onClick={() => setLightbox(true)} aria-haspopup="dialog">放大原图</button></div>
    <figure>{failed ? <div className="runtime-empty" role="status"><strong>原始图像暂不可读取</strong><p>请核对服务连接、工件归属及完整性。当前帧不会替换为其他图像。</p><button type="button" className="runtime-button" onClick={() => setFailed(false)}>重新读取原图</button></div> : <div className="runtime-evidence__image" style={{ aspectRatio: `${packet.intrinsics.width} / ${packet.intrinsics.height}` }}><img src={imageUrl} alt={`受限观察 ${packet.observationId} 的真实相机图像`} onError={() => setFailed(true)} /></div>}<figcaption><code>{packet.observationId}</code> · 独立只读采集进程 · 目标未核验</figcaption></figure>
    <div className="observation-task-artifacts"><a className="runtime-inline-link" href={motionArtifactUrl(packet.runId, packet.observationId, 'depth_planar.npy')} download>下载对应深度</a><a className="runtime-inline-link" href={motionArtifactUrl(packet.runId, packet.observationId, 'metadata.json')} target="_blank" rel="noreferrer">读取观测元数据</a><button type="button" className="runtime-button" onClick={() => setDetail(true)}>查看采集来源</button></div>
    <p className="runtime-note">图像与深度绑定同一观测。机体估计采用前后异步配对，相机外参尚未标定，当前图像不作为目标完成证据。</p>
    <ImageLightbox open={lightbox} onClose={() => setLightbox(false)} src={imageUrl} alt={`真实观测 ${packet.observationId}`} />
    <DetailDrawer open={detail} onClose={() => setDetail(false)} title="采集来源与完整性" description="原始元数据来自当前运行的同一观测。"><pre>{JSON.stringify(packet, null, 2)}</pre></DetailDrawer>
  </div>
}

function TaskActions({ report, enabled }: { report: ObservationTaskReport; enabled: boolean }) {
  const { refresh, select } = useRunSelection()
  const { task } = report
  const [pending, setPending] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [submitted, setSubmitted] = useState(() => { try { return Boolean(localStorage.getItem(`autms.observation-task.${task.id}.start`)) } catch { return false } })
  const inFlight = useRef(false)
  const live = useRef(true)
  useEffect(() => { live.current = true; return () => { live.current = false } }, [])
  async function act(action: 'start' | 'abort' | 'reconcile') {
    if (inFlight.current) return
    inFlight.current = true; setPending(action); setError(''); setNotice('')
    try {
      const payload = action === 'reconcile' ? {} : { requestId: observationCommandId(task.id, action) }
      if (action === 'start') setSubmitted(true)
      await runtimeRequest(`/api/runtime/observation-tasks/${task.id}/${action}`, payload)
      if (!live.current) return
      setNotice(action === 'abort' ? '中止请求已提交，等待实际动作和控制状态确认。' : action === 'start' ? '启动请求已提交，正在读取实际执行记录。' : '核对请求已处理，请查看更新后的过程与占用状态。')
      select({ source: 'observation_task', taskId: task.id, runId: task.runId, view: 'live' })
    } catch (reason) { if (live.current) setError(`${reason instanceof Error ? reason.message : String(reason)}。请刷新核对实际记录；不会自动重发动作。`) }
    finally { if (live.current) setPending(''); inFlight.current = false; refresh() }
  }
  const running = task.runId && !isTerminal(report.execution?.trial.state) && task.state !== 'reconciled'
  return <div className="observation-task-actions">
    <FeedbackButton type="button" className="runtime-action-link" disabled={!enabled || Boolean(pending) || task.state !== 'draft' || submitted || task.contract.landingPolicy !== 'return_and_land'} pending={pending === 'start'} loadingLabel="请求启动中" onClick={() => void act('start')}>启动受限飞行与取证</FeedbackButton>
    <FeedbackButton type="button" className="runtime-button" disabled={!enabled || Boolean(pending) || !running || task.state === 'abort_requested'} pending={pending === 'abort'} loadingLabel="请求中止中" onClick={() => void act('abort')}>请求中止并按审核路线结束</FeedbackButton>
    <FeedbackButton type="button" className="runtime-button" disabled={!enabled || Boolean(pending) || ['draft', 'blocked', 'rejected', 'reconciled'].includes(task.state)} pending={pending === 'reconcile'} loadingLabel="核对过程与工件中" onClick={() => void act('reconcile')}>核对结束状态</FeedbackButton>
    {submitted && task.state === 'draft' && <p className="runtime-note" role="status">本浏览器已提交过启动请求。请读取任务状态，不会再次发送飞行请求。</p>}
    {notice && <p className="runtime-note" role="status">{notice}</p>}
    {error && <p className="runtime-warning" role="alert">{error}</p>}
  </div>
}

export function ObservationTaskView({ report: data, reportMode = false }: { report: ObservationTaskReport; reportMode?: boolean }) {
  const { search, connected, ref, health, selectionError } = useRunSelection()
  const [detail, setDetail] = useState(false)
  const [eventDetail, setEventDetail] = useState<ObservationTaskEvent | null>(null)
  const { task, execution, observationCapture: capture, result } = data
  const trial = execution?.trial
  const events = [...data.events, ...(execution?.events || [])]
  const enabled = connected && !selectionError && ref?.view === 'live' && !health?.maintenance
  return <div className="page-shell runtime-view observation-task-view">
    <section className="page-hero runtime-view__hero"><div><h1>{reportMode ? '受限观察任务报告' : '单点观察与实际执行'}</h1><p>核对契约、运动、原始观测与控制占用。语义目标留待独立证据验证。</p></div><span className="ui-state-label">有限观察任务 · {ref?.view === 'live' ? '实时订阅' : '只读回看'}{!connected && ' · 保留最后确认记录'}</span></section>
    <div className="runtime-control-grid">
      <aside className="runtime-column runtime-side-panel"><section className="runtime-panel"><h2>冻结任务契约</h2><p className="runtime-instruction">{task.contract.landingPolicy === 'no_landing' ? '要求观察采集后返回基地且不降落。当前空中保持能力未验证，契约保持阻塞。' : '起飞，沿 NED 固定 +X 方向、相对原基地移动 0.4 m，停稳时采一组 RGBD，返回原基地。移动方向与机头朝向无关。'}</p><dl className="runtime-facts"><div><dt>结束要求</dt><dd>{task.contract.landingPolicy === 'no_landing' ? '禁止降落，当前能力阻塞' : '原基地降落并释放控制'}</dd></div><div><dt>观察窗口</dt><dd>原有停稳窗口 1 秒，不为采集延长</dd></div><div><dt>RGBD 请求</dt><dd>{task.contract.captureBudget.maxFrames} 次</dd></div><div><dt>文件预算</dt><dd>{(task.contract.captureBudget.maxArtifactBytes / 1048576).toFixed(2)} MiB</dd></div><div><dt>请求期限</dt><dd>{task.contract.captureBudget.maxRequestSeconds} 秒</dd></div></dl><button type="button" className="runtime-button" onClick={() => setDetail(true)} aria-haspopup="dialog">契约、版本与原始记录</button></section><section className="runtime-panel runtime-section-divider"><h2>能力范围</h2><p className="runtime-note">固定已审路线与前视相机。不支持任意飞行、相机自由调整、不降落保持或空中任务接续。</p><p className="runtime-note">导航到访和图像采集独立结算，不能推导出施工路口或其他对象已核验。</p></section></aside>
      <section className="runtime-panel runtime-observation-stage"><div className="runtime-panel__heading"><h2>本次运行的真实观测</h2><span className="runtime-note">{capture?.packet ? '1 组 RGBD' : '尚无可用帧'}</span></div><ObservationImage key={`${task.id}:${capture?.packet?.observationId || ''}`} packet={capture?.packet} />{capture?.usageRecovery && <p className="runtime-note">采集恢复核对：{({ pending: '待核对', reconciled: '已核对', blocked: '阻塞' })[capture.usageRecovery.state] || capture.usageRecovery.state}{capture.usageRecovery.reasons?.length ? ` · ${capture.usageRecovery.reasons.join('；')}` : ''}</p>}</section>
      <aside className="runtime-column runtime-side-panel runtime-state-panel"><section className="runtime-panel"><h2>实际执行状态</h2><p className="runtime-current-state">{observationTaskStateNames[task.derivedState || task.state] || task.derivedState || task.state}</p><dl className="runtime-facts"><div><dt>原生动作阶段</dt><dd>{trialStateNames[trial?.state || ''] || trial?.state || '尚无实际运行'}</dd></div><div><dt>控制释放</dt><dd>{observationResultText('controlSession', result.controlSession)}</dd></div><div><dt>契约记录时间</dt><dd>{timeText(task.updatedAt)}</dd></div><div><dt>已核账文件</dt><dd>{capture?.usage?.artifactBytes === undefined ? '尚未核对' : `${capture.usage.artifactBytes.toLocaleString('zh-CN')} 字节`}</dd></div></dl>{task.blockingReasons.length > 0 && <div className="runtime-warning" role="status"><ul>{task.blockingReasons.map((issue, index) => <li key={index}>{issue}</li>)}</ul></div>}{trial?.reason && <p className="runtime-warning">原生记录原因：{trial.reason}</p>}<TaskActions key={task.id} report={data} enabled={enabled} /><p className="runtime-note">结束核对只检查记录、进程和工件。页面关闭后由独立运行时与执行器继续监管。</p></section></aside>
    </div>
    <section className="runtime-panel runtime-result-band"><div className="runtime-result-grid observation-task-results">{Object.entries(resultLabels).map(([key, label]) => <article key={key}><span>{label}</span><strong>{observationResultText(key as keyof typeof resultLabels, result[key as keyof typeof resultLabels])}</strong></article>)}</div><Link className="runtime-inline-link" to={`${reportMode ? '/mission-control' : '/mission-report'}${search}`}>{reportMode ? '回到本次任务总控' : '查看本次事实报告'}</Link></section>
    {reportMode && <TaskEvidenceVerificationPanel source={{ kind: 'observation_task', id: task.id, runId: task.runId }} />}
    {reportMode && <section className="runtime-panel observation-task-events"><div className="runtime-panel__heading"><h2>任务与实际动作事件</h2><span className="runtime-note">{events.length} 条原始记录</span></div><p className="runtime-note">按各自记录顺序展示任务事件与原生执行事件；未将跨进程时间强行转换为同一时钟。</p>{events.length ? <ol>{events.map((event, index) => <li key={index}><span><time>{timeText(event.recordedAt)}</time><strong>{eventNames[event.eventType || event.kind || ''] || event.eventType || event.kind || '原始执行记录'}</strong></span><button type="button" className="runtime-button" onClick={() => setEventDetail(event)}>查看依据</button></li>)}</ol> : <div className="runtime-empty">当前任务没有可展示的事件记录。</div>}</section>}
    <DetailDrawer open={detail} onClose={() => setDetail(false)} title="任务契约与运行来源" description="任务契约与真实飞行运行一对一关联；旧记录保持原样。"><dl className="runtime-facts"><div><dt>任务 ID</dt><dd><code>{task.id}</code></dd></div><div><dt>实际运行 ID</dt><dd><code>{task.runId || '尚未关联'}</code></dd></div><div><dt>冻结配置 ID</dt><dd><code>{task.contract.profileReference.profileId}</code></dd></div><div><dt>配置 SHA-256</dt><dd><code>{task.contract.profileReference.artifactSha256}</code></dd></div><div><dt>执行器实例</dt><dd><code>{task.contract.profileReference.expectedExecutorInstance}</code></dd></div></dl><a className="runtime-inline-link" href={`/api/runtime/observation-tasks/${task.id}/report`} target="_blank" rel="noreferrer">读取完整原始报告</a><details><summary>查看冻结契约 JSON</summary><pre>{JSON.stringify(task.contract, null, 2)}</pre></details></DetailDrawer>
    <DetailDrawer open={Boolean(eventDetail)} onClose={() => setEventDetail(null)} title="实际事件依据"><pre>{eventDetail && JSON.stringify(eventDetail, null, 2)}</pre></DetailDrawer>
  </div>
}
