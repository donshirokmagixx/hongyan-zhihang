import type { AgentBridgeReservation } from '@/types/integration'

export const phaseThreeBridges: AgentBridgeReservation[] = [
  {
    id: 'phase3-llm-parse',
    title: '任务解析接口',
    endpoint: '/api/task/parse',
    method: 'POST',
    status: 'connected',
    purpose: '统一承接文本任务输入，并返回结构化任务解析与目标排序结果。',
  },
  {
    id: 'phase3-report-summary',
    title: '任务总结接口',
    endpoint: '/api/report/summary',
    method: 'POST',
    status: 'connected',
    purpose: '基于当前任务结果生成中文系统汇报摘要，供 Mission Report 直接展示。',
  },
  {
    id: 'phase3-voice-transcribe',
    title: '语音转写接口',
    endpoint: '/api/voice/transcribe',
    method: 'POST',
    status: 'reserved',
    purpose: '后续先把语音输入转写成文本，再统一进入同一条任务解析链。',
  },
  {
    id: 'phase3-voice-speak',
    title: '语音播报接口',
    endpoint: '/api/voice/speak',
    method: 'POST',
    status: 'reserved',
    purpose: '后续用于任务播报与系统提示音频输出，不改变现有页面结构。',
  },
  {
    id: 'phase3-mission-stream',
    title: '执行状态流接口',
    endpoint: '/ws/mission/:id',
    method: 'WS',
    status: 'reserved',
    purpose: '后续在执行侧准备好后流式同步任务状态、位置与回放标记。',
  },
]
