import { Link } from 'react-router-dom'
import { CircleAlert, FileSearch } from 'lucide-react'
import { useRunSelection } from '@/hooks/useRunSelection'
import { RuntimeMissionControl } from '@/components/runtime/RuntimeMissionControl'
import { RuntimeMissionReport } from '@/components/runtime/RuntimeMissionReport'
import { ObservationTaskView } from '@/components/runtime/ObservationTaskView'

function OtherSourceView() {
  const { ref, search, legacyRecords, diagnostic, selectedConfirmedAt } = useRunSelection()
  if (ref?.source === 'diagnostic' && diagnostic) {
    const d = diagnostic.diagnostic
    return <section className="run-data-state">
      <h1>原地起降诊断</h1>
      <p className="ui-state-label">真实独立诊断 · {ref.view === 'live' ? '实时订阅' : '保存记录'}</p>
      <p>诊断范围为原地起飞、悬停、降落及恢复。巡检、目标核验与归巢指标不适用。</p>
      <dl><dt>诊断编号</dt><dd>{d.id}</dd><dt>诊断结果</dt><dd>{d.state === 'passed' ? '原地起降通过' : d.state}</dd><dt>原因</dt><dd>{d.reason || '无额外原因记录'}</dd><dt>最大相对高度</dt><dd>{d.maxHeight == null ? '未记录' : `${d.maxHeight.toFixed(2)} m`}</dd><dt>最大水平漂移</dt><dd>{d.maxHorizontalDrift == null ? '未记录' : `${d.maxHorizontalDrift.toFixed(2)} m`}</dd><dt>记录时间</dt><dd>{d.updatedAt || d.createdAt || '未知'}</dd><dt>最后读取</dt><dd>{selectedConfirmedAt}</dd></dl>
      <p><Link to={`/research${search}`}>在研究页查看诊断工具</Link> · <a href={`/api/runtime/executor/diagnostics/${d.id}/report`} target="_blank" rel="noreferrer">原始诊断报告</a></p>
      <details><summary>原始分阶段诊断事件（{diagnostic.events.length} 条）</summary><pre>{JSON.stringify(diagnostic.events, null, 2)}</pre></details>
    </section>
  }
  if (ref?.source === 'legacy_verified') {
    const record = legacyRecords.find(r => r.id === ref.legacyId)
    return <section className="run-data-state"><h1>{record?.title || '旧记录不可用'}</h1><p className="ui-state-label">本地原始文件核实 · 旧导航记录</p>
      {record ? <><p>此处只展示旧导航实验本身能支持的结论，巡检取证及总体任务完成保持未知。</p>
        <dl><dt>运行编号</dt><dd>{record.runId}</dd><dt>导航到达</dt><dd>{record.navigationSuccess == null ? '未知' : record.navigationSuccess ? '原日志记为到达' : '原日志记为未到达'}</dd><dt>巡检完成</dt><dd>未知</dd><dt>总体任务完成</dt><dd>未知</dd><dt>运行时间</dt><dd>{record.durationSeconds == null ? '未知' : `${record.durationSeconds} s`}</dd><dt>计划长度</dt><dd>{record.plannedLengthM == null ? '未知' : `${record.plannedLengthM} m（非实飞长度）`}</dd><dt>实际航迹</dt><dd>本适配器未核实可关联的机体航迹</dd><dt>原始文件</dt><dd>{record.sourcePath}</dd><dt>SHA-256</dt><dd>{record.sha256}</dd></dl>
        <ul>{record.limitations.map(item => <li key={item}>{item}</li>)}</ul></> : <p role="alert">没有找到经当前文件核实的记录。不会替换为相似运行。</p>}
    </section>
  }
  if (ref?.source === 'design_example' || ref?.source === 'legacy_unverified') return <section className="run-data-state">
    <h1>{ref.source === 'design_example' ? '规划中的完整任务链' : `旧版 ${ref.scenarioId} 展示`}</h1>
    <p className="ui-state-label">{ref.source === 'design_example' ? '设计示例 · 不计入实测' : '旧展示 · 尚未逐项核实'}</p>
    <p>{ref.source === 'design_example' ? '自然语言要求 → 可执行性检查 → 前往观察 → 真实取证与补看 → 合法返航 → 视觉归巢 → 分项结算。' : '旧快照包含历史数据与展示内容的组合；本页保留其独立来源，不将快照整体转换成真实巡检结果。'}</p>
    <p>当前已接通真实采集与模型诊断；运动扩展、证据校准、前瞻与视觉归巢将按后续阶段验收。</p>
    {ref.source === 'legacy_unverified' && <p><Link to="/legacy-demo/control">打开旧版独立演示入口</Link>（研究运行模式会锁定此入口）。</p>}
  </section>
  return null
}

function SelectedRunPage({ report }: { report: boolean }) {
  const selection = useRunSelection()
  const { ref, model, diagnostic, observationTaskReport, selectionError, search, connected, refresh } = selection
  const focusSelection = () => document.getElementById('global-run-selection')?.focus()
  if (selectionError && !model && !diagnostic && !observationTaskReport) return <section className="run-data-state" role="alert"><CircleAlert className="run-data-state__icon" size={24} aria-hidden="true" /><h1>无法核查所选记录</h1><p>{selectionError}</p><p>链接与原始记录保留。可重新读取，或在顶栏选择其他运行。</p><div className="ui-inline-actions"><button type="button" onClick={refresh}>重新读取</button><button type="button" onClick={focusSelection}>选择其他运行</button></div></section>
  if (!ref) return <section className="run-data-state"><FileSearch className="run-data-state__icon" size={28} aria-hidden="true" /><h1>选择一条运行记录</h1><p>总控、报告与研究页会共享同一次运行。从已有记录开始，或建立一项新的采集任务。</p><div className="ui-inline-actions"><button type="button" onClick={focusSelection}>选择已有运行</button><Link className="runtime-inline-link" to="/research">前往研究页建立任务</Link></div></section>
  if (ref.source === 'observation_task') return <>{selectionError && <p role="alert" className="run-connection">{selectionError}。保留最后确认记录。</p>}{observationTaskReport ? <ObservationTaskView key={`${ref.taskId}:${ref.runId}`} report={observationTaskReport} reportMode={report} /> : <section className="run-data-state" role="status" aria-busy="true"><p>正在核查有限观察契约与实际运行……</p><div className="ui-skeleton" aria-hidden="true" /></section>}</>
  if (ref.source !== 'runtime') {
    if (ref.source === 'diagnostic' && !diagnostic) return <section className="run-data-state" role="status" aria-busy="true"><p>正在读取独立诊断记录……</p><div className="ui-skeleton" aria-hidden="true" /><div className="ui-skeleton" aria-hidden="true" /></section>
    return <>{selectionError && <p role="alert" className="run-connection">{selectionError}。保留最后确认的记录：{selection.selectedConfirmedAt || '未知'}。</p>}<OtherSourceView /></>
  }
  if (!model) return <section className="run-data-state" role="status" aria-busy="true"><p>正在核查任务与运行归属……</p><div className="ui-loading-layout" aria-hidden="true"><div><span className="ui-skeleton" /><span className="ui-skeleton" /></div><div className="ui-skeleton ui-skeleton--image" /><div><span className="ui-skeleton" /><span className="ui-skeleton" /></div></div></section>
  const props = { model, search, connected, view: ref.view }
  return <>{selectionError && <p role="alert" className="run-connection">{selectionError}，当前保留最后确认的记录。</p>}{report ? <RuntimeMissionReport key={`${ref.missionId}:${ref.runId}`} {...props} /> : <RuntimeMissionControl key={`${ref.missionId}:${ref.runId}`} {...props} />}</>
}

export function SelectedRunControlPage() { return <SelectedRunPage report={false} /> }
export function SelectedRunReportPage() { return <SelectedRunPage report /> }
