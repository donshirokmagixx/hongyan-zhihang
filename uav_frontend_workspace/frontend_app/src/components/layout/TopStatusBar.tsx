import { useState } from 'react'
import { NavLink } from 'react-router-dom'
import { ArrowUpRight, RefreshCw } from 'lucide-react'
import { useRunSelection } from '@/hooks/useRunSelection'
import { runKey } from '@/services/runProjection'
import { DetailDrawer } from '@/components/ui/DetailDrawer'
import type { RunRef } from '@/types/runView'

function choiceKey(ref: RunRef | null) {
  if (!ref) return ''
  if (ref.source === 'runtime') return `runtime:${ref.missionId}`
  if (ref.source === 'observation_task') return `observation_task:${ref.taskId}`
  if (ref.source === 'diagnostic') return `diagnostic:${ref.diagnosticId}`
  if (ref.source === 'legacy_verified') return `legacy_verified:${ref.legacyId}`
  return `${ref.source}:${ref.scenarioId}`
}

export function TopStatusBar() {
  const { ref, search, missions, observationTasks, legacyRecords, execution, connected, select, selectedConfirmedAt, refresh } = useRunSelection()
  const [detailFor, setDetailFor] = useState('')
  const identity = ref ? runKey(ref) : ''
  const choices: Array<{ ref: RunRef; label: string; group: string }> = [
    ...observationTasks.map(task => ({ ref: { source: 'observation_task' as const, taskId: task.id, runId: task.runId, view: ['reconciled', 'blocked', 'rejected'].includes(task.state) ? 'replay' as const : 'live' as const }, label: `单点 RGBD 观察 · ${task.id.slice(-8)}`, group: '有限观察任务' })),
    ...missions.map(m => ({ ref: { source: 'runtime' as const, missionId: m.id, runId: m.runId, view: ['draft', 'running', 'paused'].includes(m.state) ? 'live' as const : 'replay' as const }, label: `${m.contract.originalText.slice(0, 28)} · ${m.id.slice(-8)}`, group: '真实任务记录' })),
    ...(execution?.diagnostics || []).map(d => ({ ref: { source: 'diagnostic' as const, diagnosticId: d.id, view: execution?.activeDiagnosticId === d.id ? 'live' as const : 'replay' as const }, label: `原地起降 · ${d.state} · ${d.id.slice(-8)}`, group: '独立执行诊断' })),
    ...legacyRecords.map(r => ({ ref: { source: 'legacy_verified' as const, legacyId: r.id, view: 'replay' as const }, label: r.title, group: '已核实旧导航记录' })),
    ...['astar', 'rl', 'simpleavoid', 'hybrid'].map(id => ({ ref: { source: 'legacy_unverified' as const, scenarioId: id, view: 'replay' as const }, label: `${id} · 旧展示待逐项核实`, group: '旧展示与设计' })),
    { ref: { source: 'design_example', scenarioId: 'workflow', view: 'replay' }, label: '完整链路设计示例', group: '旧展示与设计' },
  ]
  const value = choiceKey(ref)
  const sourceLabel = ref?.source === 'observation_task' ? '有限观察任务' : ref?.source === 'runtime' ? '真实任务记录' : ref?.source === 'diagnostic' ? '独立起降诊断'
    : ref?.source === 'legacy_verified' ? '已核实旧导航记录' : ref?.source === 'design_example' ? '设计示例 · 不计实测' : ref?.source === 'legacy_unverified' ? '旧展示 · 尚未核实' : '尚未选择记录'
  return <header className="top-status-bar run-topbar">
    <div className="run-topbar-main">
      <div className="top-status-bar__brand"><div className="top-status-bar__logo" aria-hidden="true">AU</div><strong>AUTMS <span>巡检工作台</span></strong></div>
      <nav className="top-status-bar__nav" aria-label="主要页面">
        {[['/mission-control', '任务总控'], ['/mission-report', '任务报告'], ['/research', '研究运行']].map(([path, label]) => <NavLink key={path} className={({ isActive }) => `top-status-bar__link ${isActive ? 'top-status-bar__link--active' : ''}`} to={{ pathname: path, search }}>{label}</NavLink>)}
      </nav>
      <div className="run-header-actions">
        {ref && (ref.source === 'runtime' || ref.source === 'diagnostic' || ref.source === 'observation_task') && <button type="button" onClick={() => select({ ...ref, view: ref.view === 'live' ? 'replay' : 'live' })}>{ref.view === 'live' ? '读取历史快照' : '订阅实时更新'}</button>}
        <button type="button" onClick={refresh}><RefreshCw size={15} aria-hidden="true" />刷新记录</button>
      </div>
    </div>
    <div className="run-contextbar">
      <div className="run-selection">
        <label htmlFor="global-run-selection">当前运行</label>
        <select id="global-run-selection" aria-label="当前任务 / 运行" value={value} onChange={e => { const choice = choices.find(c => choiceKey(c.ref) === e.target.value); if (choice) select(choice.ref) }}>
          <option value="" disabled>选择真实任务或独立诊断</option>
          {ref && !choices.some(c => choiceKey(c.ref) === value) && <option value={value}>正在核查深链接记录 · {value.slice(-12)}</option>}
          {['有限观察任务', '真实任务记录', '独立执行诊断', '已核实旧导航记录', '旧展示与设计'].map(group => <optgroup key={group} label={group}>{choices.filter(c => c.group === group).map(c => <option key={choiceKey(c.ref)} value={choiceKey(c.ref)}>{c.label}</option>)}</optgroup>)}
        </select>
      </div>
      <div className="run-source-status">
        <span>{sourceLabel}<span className="run-view-label">{ref?.view === 'live' ? '实时订阅' : '历史 / 只读'}</span></span>
        <span className="run-connection-status" data-connected={connected}><span className="run-status-dot" aria-hidden="true" />{connected ? '运行时已连接' : '运行时未连接'}{selectedConfirmedAt && <time dateTime={selectedConfirmedAt}>读取于 {new Date(selectedConfirmedAt).toLocaleTimeString('zh-CN', { hour12: false })}</time>}</span>
      </div>
      <button type="button" className="run-detail-trigger" aria-haspopup="dialog" disabled={!ref} onClick={() => setDetailFor(identity)}>运行详情<ArrowUpRight size={15} aria-hidden="true" /></button>
    </div>
    <DetailDrawer open={Boolean(identity) && detailFor === identity} onClose={() => setDetailFor('')} title="运行详情" description="来源与运行身份由保存记录核对；切换页面不会改变任务。">
      <dl className="runtime-facts">
        <div><dt>数据来源</dt><dd>{sourceLabel}</dd></div>
        <div><dt>查看方式</dt><dd>{ref?.view === 'live' ? '实时订阅，按事件游标更新' : '保存记录，只读回看'}</dd></div>
        {ref?.source === 'runtime' && <><div><dt>任务编号</dt><dd><code>{ref.missionId}</code></dd></div><div><dt>运行编号</dt><dd><code>{ref.runId || '尚未启动'}</code></dd></div></>}
        {ref?.source === 'observation_task' && <><div><dt>观察任务编号</dt><dd><code>{ref.taskId}</code></dd></div><div><dt>实际运行编号</dt><dd><code>{ref.runId || '尚未关联实际运行'}</code></dd></div></>}
        {ref?.source === 'diagnostic' && <div><dt>诊断编号</dt><dd><code>{ref.diagnosticId}</code></dd></div>}
        {ref?.source === 'legacy_verified' && <div><dt>旧记录编号</dt><dd><code>{ref.legacyId}</code></dd></div>}
        {ref && (ref.source === 'design_example' || ref.source === 'legacy_unverified') && <div><dt>展示编号</dt><dd>{ref.scenarioId}</dd></div>}
        <div><dt>最后确认读取</dt><dd>{selectedConfirmedAt ? new Date(selectedConfirmedAt).toLocaleString('zh-CN', { hour12: false }) : '尚无确认记录'}</dd></div>
      </dl>
    </DetailDrawer>
  </header>
}
