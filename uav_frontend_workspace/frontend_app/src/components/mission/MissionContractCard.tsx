import type { MissionContract } from '@/domain/missionContract'

export function MissionContractCard({ contract }: { contract?: MissionContract }) {
  if (!contract) return null
  return (
    <details className="panel" style={{ padding: '1rem', marginTop: '1rem' }}>
      <summary>任务契约 · {contract.executionReadiness === 'blocked' ? '有待接通条件' : '仅到点导航'} · {contract.persistence === 'stored' ? '已留档' : '留档不可用'}</summary>
      <p>{contract.originalText}</p>
      <p>当前为初步规则检查；未识别出的条件不代表已经满足。视觉取证与过程监测尚未接通。</p>
      <ul>{contract.constraints.map((constraint, index) => <li key={index}>{constraint.sourceText} — 待验证</li>)}</ul>
      <p>任务编号：{contract.missionId}</p>
      {contract.persistence === 'stored' && <a href={`/api/m0/events?missionId=${encodeURIComponent(contract.missionId)}`} target="_blank" rel="noreferrer">查看原始事件记录</a>}
    </details>
  )
}
