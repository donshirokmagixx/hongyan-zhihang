import { useEffect, useMemo, useState } from 'react'
import { Link, useOutletContext } from 'react-router-dom'
import { HybridRuntimeCard } from '@/components/innovation/HybridRuntimeCard'
import type { AppShellContext } from '@/components/layout/AppShell'
import { LlmAssistantPanel } from '@/components/llm/LlmAssistantPanel'
import { MissionMapPanel } from '@/components/map/MissionMapPanel'
import { ExecutionControlPanel } from '@/components/mission/ExecutionControlPanel'
import { MissionContractCard } from '@/components/mission/MissionContractCard'
import { VisualEvidenceWorkbench } from '@/components/mission/VisualEvidenceWorkbench'
import { useMissionStore } from '@/stores/missionStore'
import { buildJudgeReportViewModel } from '@/utils/reportPresentation'
import { formatLifecycle, formatStrategyLabel } from '@/utils/uiText'

type StageMode = 'auto' | 'live' | 'map' | 'replay'

function buildQueueLabel(current: number, total: number) {
  return `第 ${current}/${total} 项`
}

export function MissionControlPage() {
  const { snapshot, activeScenario } = useOutletContext<AppShellContext>()
  const selectScenario = useMissionStore((state) => state.selectScenario)
  const selectedScenarioId = useMissionStore((state) => state.selectedScenarioId)
  const [stageMode, setStageMode] = useState<StageMode>('auto')

  useEffect(() => {
    setStageMode('auto')
  }, [activeScenario.id])

  const currentTask =
    activeScenario.parsedMission.tasks.find((task) => task.status === 'active') ??
    activeScenario.parsedMission.tasks[0]
  const nextTask = activeScenario.parsedMission.tasks.find((task) => task.status === 'queued')
  const queueProgress = activeScenario.report.queueProgress
  const reportPresentation = buildJudgeReportViewModel(activeScenario)
  const compactSummary = useMemo(
    () =>
      reportPresentation.metrics.slice(0, 2).map((metric) => ({
        label: metric.label,
        value: metric.value,
        helper: metric.note,
      })),
    [reportPresentation.metrics],
  )

  const queueLabel = queueProgress
    ? buildQueueLabel(queueProgress.currentTaskIndex, queueProgress.totalTasks)
    : `第 1/${Math.max(activeScenario.parsedMission.tasks.length, 1)} 项`

  return (
    <div className="page-shell mission-console">
      <section className="page-hero mission-console__hero mission-console__hero--compact">
        <div className="mission-console__hero-copy">
          <p className="page-eyebrow">智能无人机任务协同系统</p>
          <h1>任务总览</h1>
          <p className="page-copy">
            在同一页内展示任务理解、执行过程与结果摘要，便于比赛现场快速讲清完整闭环。
          </p>
        </div>

        <div className="mission-console__hero-status">
          <span>{formatStrategyLabel(activeScenario.id)}</span>
          <span>{formatLifecycle(activeScenario.runtime.status)}</span>
          <span>{queueLabel}</span>
          <span>{currentTask?.title ?? activeScenario.parsedMission.intent}</span>
        </div>
      </section>

      <div className="mission-console__mode-bar" role="tablist" aria-label="执行链切换">
        {Object.values(snapshot.scenarios).map((scenario) => (
          <button
            key={scenario.id}
            aria-selected={scenario.id === selectedScenarioId}
            className={`mission-console__mode-pill ${
              scenario.id === selectedScenarioId ? 'mission-console__mode-pill--active' : ''
            }`}
            onClick={() => selectScenario(scenario.id)}
            role="tab"
            type="button"
          >
            <span>{formatStrategyLabel(scenario.id)}</span>
          </button>
        ))}
      </div>

      <section className="mission-console__workspace mission-console__workspace--compact">
        <aside className="mission-console__copilot">
          <LlmAssistantPanel
            catalog={snapshot.poiCatalog}
            phaseThreeBridges={snapshot.integrations.phaseThreeBridges}
            presentationMode
            scenario={activeScenario}
          />
          <MissionContractCard contract={activeScenario.parsedMission.contract} />
          <VisualEvidenceWorkbench contract={activeScenario.parsedMission.contract} />
        </aside>

        <section className="mission-console__stage">
          <MissionMapPanel
            catalog={snapshot.poiCatalog}
            presentation="live"
            presentationMode
            scenario={activeScenario}
            showStageSwitcher
            stageView={stageMode}
            onStageViewChange={setStageMode}
          />
        </section>

        <aside className="mission-console__rail">
          <ExecutionControlPanel
            phaseTwoAdapters={snapshot.integrations.phaseTwoAdapters}
            presentationMode
            scenario={activeScenario}
          />

          <HybridRuntimeCard scenario={activeScenario} />

          <section className="surface-card mission-console__queue">
            <div className="panel-headline">
              <div>
                <p className="panel-eyebrow">任务进程</p>
                <h2>执行顺序</h2>
              </div>
              <span className="panel-meta">{queueLabel}</span>
            </div>

            <div className="mission-console__queue-card">
              <article>
                <span>当前任务</span>
                <strong>{currentTask?.title ?? '等待任务输入'}</strong>
                <p>{formatLifecycle(activeScenario.runtime.status)}</p>
              </article>

              <article>
                <span>下一任务</span>
                <strong>{nextTask?.title ?? '等待结果整理'}</strong>
                <p>
                  {nextTask
                    ? '当前任务结束后，系统会自动切换到下一项目标。'
                    : '本轮任务结束后，将进入结果整理与复盘。'}
                </p>
              </article>

              <article>
                <span>队列进度</span>
                <strong>{queueLabel}</strong>
                <p>
                  已完成 {activeScenario.report.completedTargets} 项
                  {activeScenario.report.failedTargets > 0
                    ? `，未完成 ${activeScenario.report.failedTargets} 项`
                    : ''}
                </p>
              </article>
            </div>
          </section>

          <section className="surface-card mission-console__result-card">
            <div className="panel-headline">
              <div>
                <p className="panel-eyebrow">结果摘要</p>
                <h2>当前结果</h2>
              </div>
              <span className="panel-meta">本轮执行</span>
            </div>

            <div className="mission-console__result-grid">
              {compactSummary.map((item) => (
                <article key={item.label}>
                  <span>{item.label}</span>
                  <strong>{item.value}</strong>
                  <p>{item.helper}</p>
                </article>
              ))}
            </div>
          </section>
        </aside>
      </section>

      <section className="surface-card mission-console__summary-band">
        <div className="mission-console__summary-copy">
          <span>任务结论</span>
          <strong>{reportPresentation.hero.summary}</strong>
        </div>

        <div className="mission-console__summary-metrics">
          {reportPresentation.metrics.slice(0, 3).map((metric) => (
            <article key={metric.label}>
              <span>{metric.label}</span>
              <strong>{metric.value}</strong>
            </article>
          ))}
        </div>

        <Link className="mission-console__summary-link" to="/legacy-demo/report">
          查看详细复盘
        </Link>
      </section>
    </div>
  )
}
