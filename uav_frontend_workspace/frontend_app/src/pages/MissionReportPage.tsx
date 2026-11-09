import { useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import { MissionMemoryPanel } from '@/components/innovation/MissionMemoryPanel'
import { RobustnessBenchmarkPanel } from '@/components/innovation/RobustnessBenchmarkPanel'
import { SecurityOverlayPanel } from '@/components/innovation/SecurityOverlayPanel'
import type { AppShellContext } from '@/components/layout/AppShell'
import { EventTimeline } from '@/components/mission/EventTimeline'
import { LlmReportPanel } from '@/components/report/LlmReportPanel'
import { MetricsPanel } from '@/components/report/MetricsPanel'
import { MissionSummaryCard } from '@/components/report/MissionSummaryCard'
import { RouteReplayPanel } from '@/components/report/RouteReplayPanel'
import { useMissionStore } from '@/stores/missionStore'
import { buildJudgeReportViewModel } from '@/utils/reportPresentation'
import { formatStrategyLabel } from '@/utils/uiText'

export function MissionReportPage() {
  const { snapshot, activeScenario } = useOutletContext<AppShellContext>()
  const selectedScenarioId = useMissionStore((state) => state.selectedScenarioId)
  const isScenarioPrimed = useMissionStore((state) => Boolean(state.scenarios[selectedScenarioId]))
  const refreshReportSummary = useMissionStore((state) => state.refreshReportSummary)
  const presentation = buildJudgeReportViewModel(activeScenario)
  const [requestingSummary, setRequestingSummary] = useState(false)
  const [summaryError, setSummaryError] = useState('')

  async function requestSummary() {
    setRequestingSummary(true)
    setSummaryError('')
    try { await refreshReportSummary(activeScenario) }
    catch (error) { setSummaryError(error instanceof Error ? error.message : String(error)) }
    finally { setRequestingSummary(false) }
  }

  return (
    <div className="page-shell report-detail-page">
      <section className="page-hero report-detail-page__hero">
        <div>
          <p className="page-eyebrow">Detailed Replay / 详细复盘页</p>
          <h1>Mission Report 详细复盘</h1>
          <p className="page-copy">
            这里保留完整路径回放、时间线、关键帧和 AI 长总结，用于在主页面讲完主流程后继续展开说明。
          </p>
        </div>
        <div className="page-hero__meta report-detail-page__meta">
          <span>策略：{formatStrategyLabel(activeScenario.id)}</span>
          <span>任务：{presentation.hero.currentTaskTitle}</span>
          <span>结果：{presentation.hero.statusLabel}</span>
          <span>时长：{activeScenario.report.durationSec.toFixed(1)}s</span>
        </div>
      </section>

      <div className="report-layout report-layout--detail">
        <section className="report-layout__main">
          <RouteReplayPanel catalog={snapshot.poiCatalog} scenario={activeScenario} />
          <EventTimeline presentationMode events={presentation.events} title="执行纪要" />
        </section>

        <aside className="report-layout__side">
          <MissionSummaryCard scenario={activeScenario} />
          <section className="surface-card" style={{ padding: 20, borderRadius: 16 }}>
            <p>当前为旧版展示内容。仅点击后重新请求 AI 总结，可能调用已配置的在线模型。</p>
            <button type="button" disabled={!isScenarioPrimed || requestingSummary} onClick={() => void requestSummary()}>{requestingSummary ? '正在请求总结……' : '手动生成旧版 AI 总结'}</button>
            {summaryError && <p role="alert">{summaryError}</p>}
          </section>
          <LlmReportPanel scenario={activeScenario} />
          <MetricsPanel scenario={activeScenario} />
        </aside>
      </div>

      <section className="report-detail-page__innovation">
        <MissionMemoryPanel scenario={activeScenario} />
        <SecurityOverlayPanel />
        <RobustnessBenchmarkPanel />
      </section>
    </div>
  )
}
