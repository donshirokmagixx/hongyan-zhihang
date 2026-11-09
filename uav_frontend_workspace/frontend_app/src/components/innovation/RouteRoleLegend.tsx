import type { MissionScenario } from '@/types/mission'

interface RouteRoleLegendProps {
  scenario: MissionScenario
}

export function RouteRoleLegend({ scenario }: RouteRoleLegendProps) {
  const residualLabel =
    scenario.id === 'rl' || scenario.id === 'hybrid'
      ? 'RL residual 局部修正'
      : '智能增强链待命'

  return (
    <div className="innovation-route-legend" aria-label="路径分层说明">
      <article>
        <span className="innovation-route-legend__line innovation-route-legend__line--astar" />
        <strong>A* 主路径骨架</strong>
      </article>
      <article>
        <span className="innovation-route-legend__line innovation-route-legend__line--safety" />
        <strong>安全执行链跟踪</strong>
      </article>
      <article>
        <span className="innovation-route-legend__line innovation-route-legend__line--residual" />
        <strong>{residualLabel}</strong>
      </article>
    </div>
  )
}
