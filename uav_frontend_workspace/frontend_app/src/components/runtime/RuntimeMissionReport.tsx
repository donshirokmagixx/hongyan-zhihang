import { useState } from 'react'
import { Link } from 'react-router-dom'
import type { PerceptionPacket, RuntimeEvent } from '@/types/runView'
import { DetailDrawer } from '@/components/ui/DetailDrawer'
import type { RuntimeViewProps } from './RuntimeMissionControl'
import { RuntimeEvidence } from './RuntimeEvidence'
import { PathCheckSummary } from './PathCheckSummary'
import { latestPathCheck } from '@/services/pathChecks'
import { latestSurvey } from '@/services/surveyProjection'
import { SurveySummary } from './GeometrySurveyPanel'
import { GroundCameraStatus } from './GroundCameraCollection'
import { TaskEvidenceVerificationPanel } from './TaskEvidenceVerificationPanel'
import { latestGroundCameraJob } from '@/services/cameraProjection'
import { runtimeEventNames, runtimeResultLabels, runtimeResultText, runtimeStateNames, runtimeTime } from './runtimePresentation'
import './runtimeViews.css'

function matchesAnalysis(event: RuntimeEvent, packet: PerceptionPacket) {
  const payload = event.payload
  return event.eventType === 'perception_diagnostic' && payload.observationId === packet.observationId && payload.backend === packet.backend && ((typeof packet.perceptionId === 'string' && payload.perceptionId === packet.perceptionId) || (Boolean(packet.artifactSha256) && payload.artifactSha256 === packet.artifactSha256))
}
const versionNames: Record<string, string> = { runtimeVersion: '运行时', schemaVersion: '任务契约格式', taskVersion: '任务', planVersion: '计划', sceneVersion: '场景', mapVersion: '地图', sensorVersion: '传感器', homeVersion: '基地', runConfigId: '运行配置', runConfigDigest: '配置 SHA-256', commandVersion: '指令' }
const usageNames: Record<string, string> = { sensorFrameRequests: 'RGBD 采集请求', sensorFramesPersisted: '已存 RGBD 帧组', acceptedObservations: '已采用观测', discardedObservations: '未采用观测', captureFailures: '采集请求失败', featureEncodeRequests: '特征编码请求', dinoRequests: '检测请求', llmRequests: 'LLM 请求', geometryRequests: '几何诊断请求', pathCheckRequests: '路径核验次数', artifactBytes: '观测工件字节', elapsedSeconds: '采集会话耗时（秒）' }
const recoveryNames = { pending: '待核对', reconciled: '已核对', blocked: '阻塞' }

export function RuntimeMissionReport({ model, view, search, connected }: RuntimeViewProps) {
  const { mission } = model
  const [cursor, setCursor] = useState<{ missionId: string; seq: number } | null>(null)
  const [selectedObservationId, setSelectedObservationId] = useState('')
  const [detailSeq, setDetailSeq] = useState<number | null>(null)
  const chosenCursor = cursor?.missionId === mission.id && model.events.some(event => event.seq === cursor.seq) ? cursor.seq : null
  const prefix = chosenCursor === null ? model.events : model.events.filter(event => event.seq <= chosenCursor)
  const prefixObservationIds = new Set(prefix.filter(event => event.eventType === 'observation_captured').map(event => event.payload.observationId))
  const observations = model.observations.filter(packet => prefixObservationIds.has(packet.observationId))
  const analyses = model.analyses.filter(packet => prefix.some(event => matchesAnalysis(event, packet)))
  const selectedObservation = selectedObservationId ? observations.find(packet => packet.observationId === selectedObservationId) : observations.at(-1)
  const selectedEvent = chosenCursor === null ? undefined : prefix.at(-1)
  const selectedSurvey = latestSurvey(mission, prefix)
  function selectEvent(event: RuntimeEvent) {
    setCursor({ missionId: mission.id, seq: event.seq })
    setSelectedObservationId(typeof event.payload.observationId === 'string' ? event.payload.observationId : '')
  }
  return <div className="page-shell runtime-view">
    <section className="page-hero runtime-view__hero"><div><h1>结果、证据与事件复盘</h1><p>{mission.contract.originalText}</p></div><span className="ui-state-label">{view === 'live' ? '实时查看' : '历史回放'}{!connected && ' · 保留最后确认记录'}</span></section>
    <section className="runtime-panel runtime-report-result">
      <div className="runtime-panel__heading"><h2>{runtimeStateNames[mission.state] || mission.state}</h2><Link className="runtime-inline-link" to={`/mission-control${search}`}>返回同次运行总控</Link></div>
      <div className="runtime-result-grid">{Object.entries(runtimeResultLabels).map(([key, label]) => <article key={key}><span>{label}</span><strong>{runtimeResultText(model.result[key])}</strong></article>)}</div>
      <p className="runtime-note">分项结果来自整次运行的持久记录。选择下方事件可回看当时的观测，不会改写最终结果。</p>
      {mission.error && <p className="runtime-warning">{mission.error}</p>}
    </section>
    <TaskEvidenceVerificationPanel source={{ kind: 'mission', id: mission.id, runId: mission.runId }} />
    <section className="runtime-panel runtime-replay-panel">
      <div className="runtime-panel__heading"><h2>事件与对应观测</h2><button type="button" className="runtime-button" onClick={() => { setCursor(null); setSelectedObservationId('') }} disabled={chosenCursor === null}>回到最新记录</button></div>
      <p className="runtime-note">{chosenCursor === null ? `展示全部 ${prefix.length} 条已记录事件。` : `游标 #${chosenCursor}，只展示截至此事件的 ${prefix.length} 条记录与分析。`}</p>
      <div className="runtime-replay-grid">
        <div className="runtime-timeline" aria-label="任务事件时间线">
          {model.events.length ? <ol>{model.events.map(event => <li key={event.seq} className={chosenCursor !== null && event.seq > chosenCursor ? 'runtime-timeline__future' : ''}>
            <button type="button" aria-pressed={chosenCursor === event.seq} onClick={() => selectEvent(event)}><span className="runtime-timeline__sequence">#{event.seq}</span><strong>{runtimeEventNames[event.eventType] || event.eventType}</strong><time dateTime={event.recordedAt}>{runtimeTime(event.recordedAt)}</time></button>
          </li>)}</ol> : <div className="runtime-empty"><strong>尚无任务事件</strong><p>创建或开始采集后，事件会在此保存；也可在顶栏选择已有运行。</p></div>}
        </div>
        <div className="runtime-replay-evidence">
          {selectedEvent && <div className="runtime-selected-event"><div><strong>#{selectedEvent.seq} · {runtimeEventNames[selectedEvent.eventType] || selectedEvent.eventType}</strong><p>{runtimeTime(selectedEvent.recordedAt)}</p></div><button type="button" className="runtime-button" aria-haspopup="dialog" onClick={() => setDetailSeq(selectedEvent.seq)}>查看此事件的原始依据</button></div>}
          <label className="runtime-field" htmlFor="runtime-report-observation">在当前事件范围内选择观测
            <select id="runtime-report-observation" value={selectedObservationId || selectedObservation?.observationId || ''} disabled={!observations.length} onChange={event => setSelectedObservationId(event.target.value)}>
              {!observations.length && <option value="">当前游标之前尚无观测</option>}
              {selectedObservationId && !selectedObservation && <option value={selectedObservationId}>事件对应观测不可用 · {selectedObservationId.slice(-8)}</option>}
              {observations.map((packet, index) => <option key={packet.observationId} value={packet.observationId}>第 {index + 1} 帧 · {packet.observationId.slice(-8)}</option>)}
            </select>
          </label>
          {selectedObservationId && !selectedObservation && <p className="runtime-warning" role="status">该事件对应观测在当前记录范围内不可用，未替换为其他帧。</p>}
          <RuntimeEvidence key={`${mission.id}:${chosenCursor}:${selectedObservation?.observationId || ''}`} missionId={mission.id} observation={selectedObservation} analyses={analyses} />
        </div>
      </div>
    </section>
    <details className="runtime-record-details"><summary>成本、版本与原始记录</summary>
      {mission.contract.runConfiguration?.regionSnapshot && <section className="runtime-panel"><h2>当前事件范围内的路径核验</h2><PathCheckSummary check={latestPathCheck(mission, prefix)} /></section>}
      {selectedSurvey && <section className="runtime-panel"><h2>当前事件范围内的低空几何证据</h2><SurveySummary survey={selectedSurvey} /></section>}
      {mission.cameraJobId && <section className="runtime-panel"><h2>当前事件范围内的相机操作</h2><GroundCameraStatus job={latestGroundCameraJob(mission, prefix)} /></section>}
      {mission.usageRecovery && <section className="runtime-panel"><h2>采集中断与成本核对</h2><dl className="runtime-facts"><div><dt>核对状态</dt><dd>{recoveryNames[mission.usageRecovery.state] || '未记录'}</dd></div><div><dt>核对时间</dt><dd>{runtimeTime(mission.usageRecovery.checkedAt)}</dd></div><div><dt>本次核查字节</dt><dd>{mission.usageRecovery.observedArtifactBytes ?? '未完成核查'}</dd></div></dl>{mission.usageRecovery.reasons?.length > 0 && <p className="runtime-note">原因：{mission.usageRecovery.reasons.join('、')}</p>}{Boolean(mission.usageRecovery.artifactIssues?.length) && <p className="runtime-note">部分工件不完整或已损坏，原文件及请求成本保留。</p>}<p className="runtime-note">核对仅处理采集占用和成本，未采用的图像不会自动成为完成证据。</p></section>}
      <div className="runtime-report-facts">
        <section className="runtime-panel"><h2>采集与本地推理</h2><dl className="runtime-facts"><div><dt>观测次数</dt><dd>{model.costs.observations ?? '未记录'}</dd></div><div><dt>已保存感知结果</dt><dd>{model.costs.localPerceptionRequests ?? '未记录'}</dd></div><div><dt>计费金额</dt><dd>未统计</dd></div><div><dt>航行时长／路程</dt><dd>未记录实际机体轨迹</dd></div></dl>{mission.usage && <dl className="runtime-facts">{Object.entries(usageNames).map(([key,label]) => <div key={key}><dt>{label}</dt><dd>{typeof mission.usage?.[key] === 'number' && Number.isFinite(mission.usage[key]) ? mission.usage[key].toLocaleString('zh-CN',{ maximumFractionDigits:2 }) : '未记录'}</dd></div>)}</dl>}<p className="runtime-note">新账本计入失败和未采用的请求。工件字节仅含观测 RGB、深度和元数据，不含数据库、日志和模型结果文件。本页不触发推理；旧记录缺失成本保持未记录。</p></section>
        <section className="runtime-panel"><h2>版本与能力范围</h2><dl className="runtime-facts runtime-facts--compact">{Object.entries(model.versions).map(([key, value]) => <div key={key}><dt>{versionNames[key] || key}</dt><dd><code>{value}</code></dd></div>)}</dl>{!Object.keys(model.versions).length && <p className="runtime-note">未记录版本。</p>}<p className="runtime-note">{mission.cameraJobId ? '本次实际执行地面相机转动和采集，巡检建议保持影子模式。' : '当前为只读影子运行。'}模型诊断未经完成判定校准。约束满足、返航、前瞻及视觉归巢尚无独立结算记录。</p></section>
      </div>
      <dl className="runtime-facts runtime-facts--horizontal"><div><dt>任务编号</dt><dd><code>{mission.id}</code></dd></div><div><dt>运行编号</dt><dd><code>{mission.runId || '尚未启动'}</code></dd></div><div><dt>开始保存</dt><dd>{runtimeTime(mission.createdAt)}</dd></div><div><dt>最后更新</dt><dd>{runtimeTime(mission.updatedAt)}</dd></div><div><dt>数据来源</dt><dd>{model.provenance.label}</dd></div></dl>
    </details>
    {model.projectionIssues.length > 0 && <section className="runtime-warning"><h2>已隔离的记录</h2><p>以下记录不参与证据展示；已发生的请求仍计入记录成本。</p><ul>{model.projectionIssues.map((issue, index) => <li key={index}><code>{issue.code}</code>{issue.seq !== undefined && ` · 事件 #${issue.seq}`}{issue.observationId && ` · ${issue.observationId}`}</li>)}</ul></section>}
    <footer className="runtime-report-footer"><a className="runtime-inline-link" href={`/api/runtime/missions/${encodeURIComponent(mission.id)}/report`} target="_blank" rel="noreferrer">打开原始 JSON 报告</a><Link className="runtime-inline-link" to={`/research${search}`}>打开同次运行研究页</Link></footer>
    <DetailDrawer open={Boolean(selectedEvent) && detailSeq === selectedEvent?.seq} onClose={() => setDetailSeq(null)} title="事件原始依据" description={selectedEvent ? `#${selectedEvent.seq} · ${runtimeEventNames[selectedEvent.eventType] || selectedEvent.eventType}` : undefined}><pre>{selectedEvent && JSON.stringify(Object.fromEntries(Object.entries(selectedEvent.payload).filter(([key]) => key !== 'feature')), null, 2)}</pre></DetailDrawer>
  </div>
}
