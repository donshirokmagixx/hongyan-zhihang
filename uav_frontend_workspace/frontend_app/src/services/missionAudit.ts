import { buildMissionContract } from '@/domain/missionContract'
import type { MissionContract } from '@/domain/missionContract'
import { getFormalPoiCatalog } from '@/services/poiCatalog'
import type { MissionScenario } from '@/types/mission'

export async function attachMissionContract(scenario: MissionScenario, originalText: string, sourceMode: 'parsed_request' | 'local_fallback') {
  const missionId = `m0-${crypto.randomUUID()}`
  const input = {
    missionId, originalText, sceneId: scenario.scene, strategy: scenario.id,
    tasks: scenario.parsedMission.tasks.map((task) => ({ poiId: task.poiId ?? '', title: task.title, priority: task.priority })),
  }
  let contract = buildMissionContract(input, getFormalPoiCatalog().formalPois.map((poi) => poi.id))
  try {
    const response = await fetch('/api/m0/contracts', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...input, sourceMode }), signal: AbortSignal.timeout(5000),
    })
    if (!response.ok) throw new Error('Audit persistence unavailable')
    contract = await response.json() as MissionContract
  } catch { contract.persistence = 'unavailable' }
  if (sourceMode === 'local_fallback' && !contract.issues.includes('fallback_requires_review')) {
    contract.issues.push('fallback_requires_review')
    contract.executionReadiness = 'blocked'
  }
  scenario.parsedMission.contract = contract
  scenario.parsedMission.missionId = missionId
  scenario.runtime.missionId = missionId
  scenario.report.missionId = missionId
  scenario.runtime.status = 'planned'
  scenario.runtime.executionPhase = 'planned'
  scenario.runtime.progress = 0
  scenario.runtime.velocity = { vxy: 0, vz: 0 }
  scenario.controls = scenario.controls.map((control) => control.id === 'astar-start' || control.id === 'rl-start'
    ? { ...control, label: '开始任务', state: 'primary' as const }
    : control)
  scenario.route.actual = []
  scenario.events = []
  scenario.report.success = false
  scenario.report.durationSec = 0
  scenario.report.completedTargets = 0
  scenario.report.failedTargets = 0
  scenario.report.taskResults = []
  scenario.report.queueProgress = undefined
  scenario.report.aiSummary = undefined
  scenario.report.metrics = []
  scenario.report.factSummary = []
  scenario.report.highlights = []
  scenario.report.llmSummary = '本次任务尚未产生执行结果。'
  if (contract.executionReadiness === 'blocked') {
    scenario.parsedMission.clarificationNeeded = true
    scenario.assistantState = 'clarification_needed'
    scenario.parsedMission.commandHint = '已记录任务约束；相关执行适配尚未完成，当前不自动启动。'
    scenario.assistantMessages.unshift({
      id: `${missionId}-contract`, role: 'agent', title: '任务条件已记录，执行能力待补齐',
      body: '原始指令和条件已保留。M0 尚未接通视觉取证、方向参照和过程约束的执行，请查看任务契约；纯到点任务可继续使用已有导航链。',
      timestamp: new Date().toLocaleTimeString('zh-CN'), tone: 'warning',
    })
  }
  return scenario
}

const recorded = new Set<string>()
export async function recordRuntimeRun(missionId: string | null, strategy: 'astar' | 'rl', runId?: string) {
  if (!missionId?.startsWith('m0-') || !runId) return
  const key = `${missionId}:${strategy}:${runId}`
  if (recorded.has(key)) return
  recorded.add(key)
  try {
    const response = await fetch('/api/m0/import-run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ missionId, strategy, runId }), signal: AbortSignal.timeout(5000),
    })
    if (!response.ok) throw new Error('Run audit failed')
  } catch { recorded.delete(key); console.warn('M0 run audit unavailable; source flight logs remain authoritative.') }
}
