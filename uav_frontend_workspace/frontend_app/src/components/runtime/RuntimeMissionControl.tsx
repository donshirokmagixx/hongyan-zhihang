import { useState } from 'react'
import { Link } from 'react-router-dom'
import type { MissionRunViewModel } from '@/types/runView'
import { RuntimeEvidence } from './RuntimeEvidence'
import { GroundCameraStatus } from './GroundCameraCollection'
import { latestGroundCameraJob } from '@/services/cameraProjection'
import { runtimeResultLabels, runtimeResultText, runtimeStateNames, runtimeTime } from './runtimePresentation'
import './runtimeViews.css'

export interface RuntimeViewProps { model: MissionRunViewModel; view: 'live' | 'replay'; search: string; connected: boolean }
const constraintNames: Record<string, string> = { no_landing: '禁止降落', landing: '要求降落', order: '按顺序执行', dwell: '停留', avoid: '避开指定区域', numeric_limit: '数值限制' }

export function RuntimeMissionControl({ model, view, search, connected }: RuntimeViewProps) {
  const { mission } = model
  const [selectedObservationId, setSelectedObservationId] = useState('')
  const selectedObservation = selectedObservationId ? model.observations.find(packet => packet.observationId === selectedObservationId) : model.observations.at(-1)
  const contract = mission.contract
  return <div className="page-shell runtime-view">
    <section className="page-hero runtime-view__hero">
      <div><h1>任务、观测与当前证据</h1><p>查看任务要求，对照真实观测，确认还缺少哪些证据。</p></div>
      <span className="ui-state-label">{view === 'live' ? '实时查看' : '历史回放'}{!connected && ' · 保留最后确认记录'}</span>
    </section>
    <div className="runtime-control-grid">
      <aside className="runtime-column runtime-side-panel">
        <section className="runtime-panel">
          <h2>任务契约</h2><blockquote className="runtime-instruction">{contract.originalText}</blockquote>
          <p className="runtime-note">解析来源：{contract.sourceMode || '未记录'}{contract.semanticReviewRequired && ' · 需要语义复核'}</p>
          <h3>目标与候选</h3>
          {contract.targets.length ? <ol className="runtime-targets">{contract.targets.map((target, index) => <li key={index}><strong>{target.description}</strong>{target.candidatePoiIds.length ? <details><summary>查看资料候选</summary><p>{target.candidatePoiIds.join('、')}</p></details> : <p>尚无资料候选，需要视觉搜索</p>}</li>)}</ol> : <p className="runtime-note">尚无可执行目标。请在研究页检查指令与解析结果。</p>}
          <p className="runtime-note">资料候选尚未得到本次观测核验。</p>
        </section>
        <section className="runtime-panel runtime-section-divider">
          <h2>约束与预算</h2>
          {contract.constraints.length ? <ul className="runtime-constraints">{contract.constraints.map((constraint, index) => <li key={index}>{constraintNames[constraint.kind] || constraint.kind}{typeof constraint.seconds === 'number' ? ` ${constraint.seconds} 秒` : ''}</li>)}</ul> : <p className="runtime-note">未提取到额外约束。</p>}
          <dl className="runtime-facts runtime-facts--compact"><div><dt>观察预算</dt><dd>{contract.budget?.maxObservations ?? '未记录'} 次</dd></div><div><dt>时间预算</dt><dd>{contract.budget?.maxSeconds ?? '未记录'} 秒</dd></div></dl>
          {contract.issues.length > 0 && <div className="runtime-warning" role="status"><strong>需要澄清</strong><ul>{contract.issues.map((issue, index) => <li key={index}>{issue}</li>)}</ul></div>}
        </section>
      </aside>
      <section className="runtime-panel runtime-observation-stage">
        <div className="runtime-panel__heading"><h2>真实观测与分析</h2><span className="runtime-note">{model.observations.length} 帧可用</span></div>
        <label className="runtime-field" htmlFor="runtime-control-observation">选择本次运行的观测
          <select id="runtime-control-observation" value={selectedObservationId || selectedObservation?.observationId || ''} disabled={!model.observations.length} onChange={event => setSelectedObservationId(event.target.value)}>
            {!model.observations.length && <option value="">暂无真实观测</option>}
            {selectedObservationId && !selectedObservation && <option value={selectedObservationId}>所选观测不可用 · {selectedObservationId.slice(-8)}</option>}
            {model.observations.map((packet, index) => <option key={packet.observationId} value={packet.observationId}>第 {index + 1} 帧 · {packet.observationId.slice(-8)}</option>)}
          </select>
        </label>
        {selectedObservationId && !selectedObservation && <p className="runtime-warning" role="status">所选观测不可用，未替换为其他帧。</p>}
        <RuntimeEvidence key={`${mission.id}:${selectedObservation?.observationId || ''}`} missionId={mission.id} observation={selectedObservation} analyses={model.analyses} />
      </section>
      <aside className="runtime-column runtime-side-panel runtime-state-panel">
        <section className="runtime-panel">
          <h2>当前状态</h2><p className="runtime-current-state">{runtimeStateNames[mission.state] || mission.state}</p>
          <dl className="runtime-facts"><div><dt>运行模式</dt><dd>{mission.cameraJobId ? '地面相机采集与影子建议' : mission.mode === 'shadow' ? '只读采集与影子建议' : mission.mode}</dd></div><div><dt>更新时间</dt><dd>{runtimeTime(mission.updatedAt)}</dd></div><div><dt>事件游标</dt><dd>{model.eventCursor}</dd></div></dl>
          {mission.error && <p className="runtime-warning">{mission.error}</p>}
          {mission.cameraJobId && <details><summary>查看地面相机操作与恢复</summary><GroundCameraStatus job={latestGroundCameraJob(mission, model.events)} /></details>}
          <Link className="runtime-action-link" to={`/research${search}`}>到研究页查看与操作本次运行</Link><p className="runtime-note">本页只读，采集与诊断在研究页操作。</p>
        </section>
        <section className="runtime-panel runtime-section-divider">
          <h3>当前仍缺少什么</h3><ul className="runtime-missing">
            {model.result.visual_goal_verified !== 'satisfied' && <li>经校准的目标身份与可见性核验。</li>}
            {model.result.inspection_complete !== 'satisfied' && <li>满足契约要求的巡检证据。</li>}
            {model.result.navigation_success !== 'satisfied' && <li>导航到达的实际执行记录。</li>}
          </ul>
          <details><summary>查看能力与航迹范围</summary><p className="runtime-note">当前版本保存真实采集及模型诊断；前瞻模型、巡检自主导航和完成验证尚未接管。本次任务没有机体连续遥测航迹，相机位姿只用于观测来源与几何检查。</p></details>
        </section>
      </aside>
    </div>
    {model.projectionIssues.length > 0 && <div className="runtime-warning" role="status">{model.projectionIssues.length} 条记录存在归属或结构问题，已隔离。详细原因见任务报告。</div>}
    <section className="runtime-panel runtime-result-band">
      <div className="runtime-result-grid">{Object.entries(runtimeResultLabels).map(([key, label]) => <article key={key}><span>{label}</span><strong>{runtimeResultText(model.result[key])}</strong></article>)}</div>
      <Link className="runtime-inline-link" to={`/mission-report${search}`}>查看本次运行的事实报告</Link>
    </section>
  </div>
}
