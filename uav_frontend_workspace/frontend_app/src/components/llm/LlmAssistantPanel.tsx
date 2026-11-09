import { Mic, SendHorizonal } from 'lucide-react'
import { TaskObjectizationPanel } from '@/components/innovation/TaskObjectizationPanel'
import { createPhaseThreeRuntimeState } from '@/services/phaseThreeLocalBridge'
import { useMissionStore } from '@/stores/missionStore'
import type { AgentBridgeReservation } from '@/types/integration'
import type { AssistantMessage, MissionScenario, PoiCatalog } from '@/types/mission'
import { formatJudgeRuntimeNote, formatStrategyLabel } from '@/utils/uiText'

interface LlmAssistantPanelProps {
  catalog: PoiCatalog
  scenario: MissionScenario
  phaseThreeBridges: AgentBridgeReservation[]
  presentationMode?: boolean
}

const messageSanitizers: Array<[RegExp, string]> = [
  [/A\* Live/gi, '稳定执行链'],
  [/RL Live/gi, '智能增强链'],
  [/SimpleAvoid Showcase/gi, '避障演示'],
  [/Hybrid \(Planned\)/gi, '融合方向'],
  [/POI catalog/gi, '正式目标点目录'],
  [/\bactive\b/gi, '当前任务'],
  [/\bqueued\b/gi, '后续任务'],
  [/\blocal emulator\b/gi, '本地演示链路'],
  [/\bbridge\b/gi, '协同链路'],
  [/\badapter\b/gi, '数据读取层'],
  [/\bfallback\b/gi, '备用处理'],
]

function sanitizeMessageText(value: string) {
  return messageSanitizers.reduce(
    (current, [pattern, replacement]) => current.replace(pattern, replacement),
    value,
  )
}

function formatSpeaker(role: AssistantMessage['role']) {
  return role === 'user' ? '你' : '智能任务助手'
}

function buildDigestRows(scenario: MissionScenario) {
  const currentTask =
    scenario.parsedMission.tasks.find((task) => task.status === 'active') ??
    scenario.parsedMission.tasks[0]

  return [
    {
      label: '识别目标',
      value: `${scenario.parsedMission.tasks.length} 个`,
    },
    {
      label: '推荐执行',
      value: formatStrategyLabel(scenario.id),
    },
    {
      label: '当前任务',
      value: currentTask?.title ?? '等待任务输入',
    },
  ]
}

function buildCurrentSuggestion(scenario: MissionScenario) {
  const currentTask =
    scenario.parsedMission.tasks.find((task) => task.status === 'active') ??
    scenario.parsedMission.tasks[0]
  const nextTask = scenario.parsedMission.tasks.find((task) => task.status === 'queued')

  if (scenario.runtime.status === 'running' && currentTask) {
    return nextTask
      ? `当前正在推进“${currentTask.title}”，完成后系统会自动切换到“${nextTask.title}”。`
      : `当前正在推进“${currentTask.title}”，完成后会自动进入结果整理。`
  }

  if (scenario.runtime.status === 'completed') {
    return '本轮任务已经完成，建议直接结合右侧结果摘要和详细复盘讲解执行表现。'
  }

  if (scenario.parsedMission.clarificationNeeded) {
    return '当前任务信息仍需补充更明确的目标点名称，系统会在确认后重新整理执行顺序。'
  }

  if (currentTask) {
    return `建议优先从“${currentTask.title}”开始，由${formatStrategyLabel(scenario.id)}承接当前执行。`
  }

  return '请输入自然语言任务，系统会自动完成目标识别、排序与执行建议。'
}

function buildEmptyConversation() {
  return [
    {
      id: 'assistant-empty',
      role: 'agent' as const,
      title: '等待任务输入',
      body: '请输入一段自然语言任务，系统会先理解任务目标，再整理执行顺序。',
      timestamp: '--:--',
      tone: 'neutral' as const,
    },
  ]
}

export function LlmAssistantPanel(props: LlmAssistantPanelProps) {
  const { catalog, scenario, presentationMode = false } = props
  const runtime =
    useMissionStore((state) => state.phaseThreeRuntime[scenario.id]) ??
    createPhaseThreeRuntimeState()
  const updateDraftText = useMissionStore((state) => state.updateDraftText)
  const runTaskParse = useMissionStore((state) => state.runTaskParse)
  const triggerVoiceTranscript = useMissionStore((state) => state.triggerVoiceTranscript)

  const conversation =
    scenario.assistantMessages.length > 0
      ? [...scenario.assistantMessages].reverse().slice(-6)
      : buildEmptyConversation()
  const digestRows = buildDigestRows(scenario)
  const currentSuggestion = buildCurrentSuggestion(scenario)
  const runtimeNote = formatJudgeRuntimeNote(runtime.lastNote, scenario.runtime.status)
  const latestAssistantId = [...conversation].reverse().find((message) => message.role !== 'user')?.id

  return (
    <section
      className={`surface-card assistant-panel ${presentationMode ? 'assistant-panel--presentation' : ''}`}
    >
      <div className="panel-headline assistant-panel__header">
        <div>
          <p className="panel-eyebrow">智能任务助手</p>
          <h2>任务对话</h2>
        </div>
        <span className="panel-meta">
          {runtime.parseStatus === 'parsing'
            ? '正在理解任务'
            : scenario.runtime.status === 'running'
              ? '伴随执行中'
              : scenario.runtime.status === 'completed'
                ? '已生成任务结论'
                : '等待任务输入'}
        </span>
      </div>

      <div className="assistant-chat-stream" role="log" aria-live="polite">
        {conversation.map((message) => (
          <article
            key={message.id}
            className={`assistant-chat-bubble assistant-chat-bubble--${message.role}`}
          >
            <div className="assistant-chat-bubble__meta">
              <span>{formatSpeaker(message.role)}</span>
              <small>{message.timestamp}</small>
            </div>
            <strong>{sanitizeMessageText(message.title)}</strong>
            <p>{sanitizeMessageText(message.body)}</p>

            {message.id === latestAssistantId && message.role !== 'user' ? (
              <div className="assistant-chat-attachment">
                <div className="assistant-chat-attachment__grid">
                  {digestRows.map((item) => (
                    <article key={item.label} className="assistant-chat-attachment__item">
                      <span>{item.label}</span>
                      <strong>{item.value}</strong>
                    </article>
                  ))}
                </div>
                <div className="assistant-chat-attachment__suggestion">
                  <span>当前建议</span>
                  <strong>{currentSuggestion}</strong>
                </div>
              </div>
            ) : null}
          </article>
        ))}
      </div>

      <TaskObjectizationPanel catalog={catalog} scenario={scenario} />

      <div className="assistant-panel__composer">
        <textarea
          id="mission-input"
          onChange={(event) => updateDraftText(scenario, event.target.value)}
          placeholder={
            presentationMode
              ? '例如：请优先巡检楼顶光伏板，再确认任务调度中心塔视角，最后观察施工路口。'
              : '输入任务指令'
          }
          value={scenario.taskInput.text}
        />

        <div className="assistant-panel__composer-actions">
          <button
            className="primary-button"
            disabled={runtime.parseStatus === 'parsing'}
            onClick={() => void runTaskParse(scenario)}
            type="button"
          >
            <SendHorizonal size={15} />
            {runtime.parseStatus === 'parsing' ? '整理中...' : '发送任务'}
          </button>

          <button
            className="secondary-button"
            onClick={() => void triggerVoiceTranscript(scenario)}
            type="button"
          >
            <Mic size={15} />
            语音
          </button>
        </div>

        <p className="assistant-panel__parse-feedback">{runtimeNote}</p>
      </div>
    </section>
  )
}
