import { Play, Square } from 'lucide-react'
import { createPhaseThreeRuntimeState } from '@/services/phaseThreeLocalBridge'
import { useMissionStore } from '@/stores/missionStore'
import type { LocalDemoAdapterReservation } from '@/types/integration'
import type { MissionScenario } from '@/types/mission'
import { formatJudgeRuntimeNote, formatLifecycle, formatStrategyLabel } from '@/utils/uiText'

interface ExecutionControlPanelProps {
  scenario: MissionScenario
  phaseTwoAdapters: LocalDemoAdapterReservation[]
  presentationMode?: boolean
}

function buildPhaseLabel(status: MissionScenario['runtime']['status']) {
  if (status === 'running') {
    return '任务执行中'
  }

  if (status === 'completed') {
    return '结果已记录'
  }

  if (status === 'failed') {
    return '结果已记录'
  }

  return '等待启动'
}

export function ExecutionControlPanel({
  scenario,
  phaseTwoAdapters: _phaseTwoAdapters,
  presentationMode = false,
}: ExecutionControlPanelProps) {
  const runtime =
    useMissionStore((state) => state.phaseThreeRuntime[scenario.id]) ??
    createPhaseThreeRuntimeState()
  const handleControlAction = useMissionStore((state) => state.handleControlAction)

  const currentTask =
    scenario.parsedMission.tasks.find((task) => task.status === 'active') ??
    scenario.parsedMission.tasks[0]

  return (
    <section
      className={`surface-card execution-panel ${presentationMode ? 'execution-panel--presentation' : ''}`}
    >
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">执行控制</p>
          <h2>启动与监控</h2>
        </div>
        <span className="panel-meta">{formatStrategyLabel(scenario.id)}</span>
      </div>

      <div className="control-actions control-actions--compact">
        {scenario.controls.map((action) => (
          <button
            key={action.id}
            className={`control-button control-button--${action.state}`}
            disabled={action.state === 'disabled'}
            onClick={() => handleControlAction(scenario, action.id)}
            type="button"
          >
            {action.state === 'primary' ? <Play size={14} /> : <Square size={14} />}
            <span>{action.label}</span>
            <small>{action.hint}</small>
          </button>
        ))}
      </div>

      <div className="control-notes control-notes--compact">
        <article className="summary-card">
          <span>当前状态</span>
          <strong>{buildPhaseLabel(scenario.runtime.status)}</strong>
          <em>{formatLifecycle(scenario.runtime.status)}</em>
        </article>
        <article className="summary-card">
          <span>当前任务</span>
          <strong>{currentTask?.title ?? '等待任务输入'}</strong>
          <em>
            {runtime.streamStatus === 'connecting'
              ? '系统正在准备执行环境。'
              : '系统会持续同步本轮任务状态。'}
          </em>
        </article>
      </div>

      <div className="reserved-banner reserved-banner--presentation">
        {formatJudgeRuntimeNote(runtime.lastNote, scenario.runtime.status)}
      </div>
    </section>
  )
}
