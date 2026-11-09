import { Cpu, RadioTower, Satellite, ShieldHalf } from 'lucide-react'
import type { BridgeStatus } from '@/types/mission'
import { formatDeployMode } from '@/utils/uiText'

interface HardwareReadinessCardProps {
  bridgeStatus: BridgeStatus[]
}

const icons = [Satellite, RadioTower, ShieldHalf]

export function HardwareReadinessCard({
  bridgeStatus,
}: HardwareReadinessCardProps) {
  const connectedCount = bridgeStatus
    .flatMap((surface) => surface.nodes)
    .filter((node) => node.status === 'connected').length

  return (
    <section className="surface-card">
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">部署就绪度</p>
          <h2>Simulation / HITL / Real-Ready</h2>
        </div>
        <span className="panel-meta">
          <Cpu size={14} />
          已接入 {connectedCount} 项
        </span>
      </div>

      <div className="hardware-stack">
        {bridgeStatus.map((surface, index) => {
          const Icon = icons[index] ?? Cpu

          return (
            <article key={surface.deployTarget} className="hardware-card">
              <div className="hardware-card__header">
                <div className="hardware-card__title">
                  <Icon size={16} />
                  <strong>{formatDeployMode(surface.deployTarget)}</strong>
                </div>
              </div>
              <ul>
                {surface.nodes.map((node) => (
                  <li key={node.label}>
                    <span>{node.label}</span>
                    <strong>{node.value}</strong>
                    <small>{node.detail}</small>
                  </li>
                ))}
              </ul>
            </article>
          )
        })}
      </div>
    </section>
  )
}
