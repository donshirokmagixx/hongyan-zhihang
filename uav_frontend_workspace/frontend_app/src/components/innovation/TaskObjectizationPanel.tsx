import { languagePoiMap } from '@/mocks/innovation'
import type { MissionScenario, MissionTask, PoiCatalog, StrategyId } from '@/types/mission'
import { formatStrategyLabel } from '@/utils/uiText'

interface TaskObjectizationPanelProps {
  catalog: PoiCatalog
  scenario: MissionScenario
}

const taskStatusLabel: Record<MissionTask['status'], string> = {
  active: '当前',
  completed: '完成',
  failed: '未完成',
  queued: '待执行',
  reserved: '预留',
}

function formatRecommendedStrategy(value: string | undefined, fallback: StrategyId) {
  if (value === 'residual_hybrid') {
    return 'Residual Hybrid'
  }

  if (value === 'astar' || value === 'rl' || value === 'simpleavoid' || value === 'hybrid') {
    return formatStrategyLabel(value)
  }

  return formatStrategyLabel(fallback)
}

function findPoiRecord(task: MissionTask, catalog: PoiCatalog) {
  const languageRecord = languagePoiMap.find((item) => item.poi_id === task.poiId)
  const catalogRecord = catalog.formalPois.find((poi) => poi.id === task.poiId)

  return {
    coord: languageRecord?.coord ?? task.coord,
    displayName: languageRecord?.display_name ?? catalogRecord?.displayName ?? task.title,
    history: languageRecord?.historical_missions ?? 0,
    recommendedStrategy: languageRecord?.recommended_strategy ?? catalogRecord?.preferredStrategy,
    riskTags: languageRecord?.risk_tags ?? [],
    semanticTags: languageRecord?.semantic_tags ?? [],
  }
}

export function TaskObjectizationPanel({ catalog, scenario }: TaskObjectizationPanelProps) {
  const tasks = scenario.parsedMission.tasks.slice(0, 4)
  const hasTasks = tasks.length > 0

  return (
    <section className="innovation-panel innovation-task-objectization">
      <div className="innovation-panel__head">
        <div>
          <span>自然语言 → 任务对象</span>
          <strong>任务对象化结果</strong>
        </div>
        <em>{hasTasks ? `${scenario.parsedMission.tasks.length} 个目标` : '等待输入'}</em>
      </div>

      <p className="innovation-panel__summary">{scenario.parsedMission.reasoningSummary}</p>

      <div className="innovation-task-list">
        {hasTasks ? (
          tasks.map((task) => {
            const poi = findPoiRecord(task, catalog)
            const recommendedStrategy = formatRecommendedStrategy(
              poi.recommendedStrategy,
              scenario.id,
            )

            return (
              <article className="innovation-task-item" key={task.id}>
                <div className="innovation-task-item__index">
                  <span>{task.priority}</span>
                </div>
                <div className="innovation-task-item__body">
                  <div className="innovation-task-item__title">
                    <strong>{task.title}</strong>
                    <em>{taskStatusLabel[task.status]}</em>
                  </div>
                  <p>{task.reason}</p>
                  <div className="innovation-task-item__meta">
                    <span>{poi.displayName}</span>
                    <span>
                      {poi.coord[0].toFixed(0)}, {poi.coord[1].toFixed(0)}, {poi.coord[2].toFixed(0)}m
                    </span>
                    <span>{recommendedStrategy}</span>
                  </div>
                  <div className="innovation-tags">
                    {[...poi.semanticTags.slice(0, 2), ...poi.riskTags.slice(0, 2)].map((tag) => (
                      <span key={`${task.id}-${tag}`}>{tag}</span>
                    ))}
                    {poi.history > 0 ? <span>{poi.history} 次历史任务</span> : null}
                  </div>
                </div>
              </article>
            )
          })
        ) : (
          <article className="innovation-empty-state">输入任务后，这里会显示目标、约束、风险标签与推荐执行策略。</article>
        )}
      </div>
    </section>
  )
}
