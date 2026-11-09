import { useTransition } from 'react'
import type { MissionScenario, StrategyId } from '@/types/mission'

interface MissionModeCardStripProps {
  scenarios: Record<StrategyId, MissionScenario>
  selectedId: StrategyId
  onSelect: (scenarioId: StrategyId) => void
  presentationMode?: boolean
}

export function MissionModeCardStrip({
  scenarios,
  selectedId,
  onSelect,
  presentationMode = false,
}: MissionModeCardStripProps) {
  const [isPending, startTransition] = useTransition()
  const presentationDescriptionMap: Record<StrategyId, string> = {
    astar: '城市主展示链路，突出稳定规划、优先级排序与完整任务闭环。',
    rl: '智能增强演示链，围绕标准短路线展示动态避障、实时响应与目标接近。',
    simpleavoid: '紧凑避障场景补充展示，用更短链路说明避障能力。',
    hybrid: '未来系统能力预览，用于说明后续融合方向与扩展空间。',
  }
  const presentationSummaryMap: Record<StrategyId, string> = {
    astar: '稳定主执行链，承接任务解析后的主任务执行与结果报告。',
    rl: '智能增强演示，适合对比说明实时响应与动态避障能力。',
    simpleavoid: '紧凑赛道辅助展示，补充说明避障收敛效果。',
    hybrid: '未来融合链路预览，用于说明后续系统扩展方向。',
  }

  return (
    <section className={`surface-card mode-strip ${presentationMode ? 'mode-strip--presentation' : ''}`}>
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">{presentationMode ? '任务模式' : '执行模式'}</p>
          <h2>{presentationMode ? '当前展示视图' : '演示入口'}</h2>
        </div>
        <span className="panel-meta">
          {isPending ? '切换中...' : presentationMode ? '默认展示模式' : '第一阶段 mock 数据'}
        </span>
      </div>

      <div className="mode-strip__grid">
        {Object.values(scenarios).map((scenario) => {
          const isSelected = selectedId === scenario.id
          const card = scenario.modeCard

          return (
            <button
              key={scenario.id}
              className={`mode-card mode-card--${card.accent} ${
                presentationMode ? 'mode-card--presentation' : ''
              } ${isSelected ? 'mode-card--selected' : ''}`}
              onClick={() => {
                startTransition(() => onSelect(scenario.id))
              }}
              type="button"
            >
              <div className="mode-card__topline">
                <span>{presentationMode && isSelected ? '当前模式' : card.eyebrow}</span>
                <strong>{presentationMode ? (isSelected ? '展示中' : '切换') : card.badge}</strong>
              </div>
              <div className="mode-card__title">{card.label}</div>
              <p>{presentationMode ? presentationDescriptionMap[scenario.id] : card.description}</p>
              {presentationMode ? (
                <div className="mode-card__presentation-foot">
                  <span>{presentationSummaryMap[scenario.id]}</span>
                  <strong>{isSelected ? '当前展示' : '进入视图'}</strong>
                </div>
              ) : (
                <div className="mode-card__stats">
                  {card.stats.map((stat) => (
                    <div key={stat.label}>
                      <span>{stat.label}</span>
                      <strong>{stat.value}</strong>
                    </div>
                  ))}
                </div>
              )}
            </button>
          )
        })}
      </div>
    </section>
  )
}
