import type {
  AssistantMessage,
  AssistantState,
  DeployMode,
  MissionTaskStatus,
  RuntimePhase,
  SceneId,
  StrategyId,
  TaskLifecycle,
  WindowSurfaceState,
} from '@/types/mission'

const sceneLabelMap: Record<SceneId, string> = {
  CityEnviron: '城市任务环境',
  SimpleAvoid: '避障实验环境',
}

const lifecycleLabelMap: Record<TaskLifecycle, string> = {
  idle: '待命',
  parsing: '解析中',
  planned: '已就绪',
  running: '执行中',
  completed: '已完成',
  failed: '未完成',
}

const assistantStateLabelMap: Record<AssistantState, string> = {
  idle: '待命',
  listening: '监听中',
  parsing: '理解中',
  clarification_needed: '待补充',
  planned: '已整理',
}

const taskStatusLabelMap: Record<MissionTaskStatus, string> = {
  queued: '待执行',
  active: '当前执行',
  completed: '已完成',
  failed: '未完成',
  reserved: '保留',
}

const signalLabelMap: Record<'stable' | 'adaptive' | 'preview', string> = {
  stable: '稳定',
  adaptive: '自适应',
  preview: '预览',
}

const windowStateLabelMap: Record<WindowSurfaceState, string> = {
  hidden: '隐藏',
  optional: '可选',
  requested: '准备中',
  live: '已就绪',
  reserved: '保留',
}

const executionPhaseLabelMap: Record<RuntimePhase, string> = {
  route_locked: '路线已确认',
  monitoring: '执行监测',
  showcase: '演示中',
  planned: '待命',
  ground_ready: '起飞准备',
  takeoff: '起飞阶段',
  climb_to_cruise: '爬升阶段',
  rl_cruise: '自主巡航',
  goal_reached: '到达目标',
  scripted_landing: '收尾阶段',
  completed: '任务完成',
}

const roleLabelMap: Record<AssistantMessage['role'], string> = {
  user: '用户',
  agent: '智能助手',
  system: '系统',
}

const deployModeLabelMap: Record<DeployMode, string> = {
  Simulation: '仿真',
  HITL: '半实物',
  'Real-Ready': '真机预留',
}

const strategyLabelMap: Record<StrategyId, string> = {
  astar: '稳定执行链',
  rl: '智能增强链',
  simpleavoid: '避障演示',
  hybrid: '融合方向',
}

const judgeNotePattern =
  /(phase|local|remote|emulator|adapter|bridge|fallback|successfully|\/api\/|websocket|ws\/|showcase|preview|live|planned|handoff|copilot|命令行|脚本|调试|接口|active|queued)/i

export function formatScene(scene: SceneId) {
  return sceneLabelMap[scene]
}

export function formatLifecycle(status: TaskLifecycle) {
  return lifecycleLabelMap[status]
}

export function formatAssistantState(state: AssistantState) {
  return assistantStateLabelMap[state]
}

export function formatTaskStatus(status: MissionTaskStatus) {
  return taskStatusLabelMap[status]
}

export function formatSignal(signal: 'stable' | 'adaptive' | 'preview') {
  return signalLabelMap[signal]
}

export function formatWindowState(state: WindowSurfaceState) {
  return windowStateLabelMap[state]
}

export function formatExecutionPhase(phase: RuntimePhase) {
  return executionPhaseLabelMap[phase]
}

export function formatStrategyLabel(strategy: StrategyId) {
  return strategyLabelMap[strategy]
}

export function formatAssistantRole(role: AssistantMessage['role']) {
  return roleLabelMap[role]
}

export function formatDeployMode(mode: DeployMode) {
  return deployModeLabelMap[mode]
}

export function formatJudgeRuntimeNote(
  note: string | undefined,
  lifecycleStatus: TaskLifecycle,
) {
  if (note && !judgeNotePattern.test(note)) {
    return note
  }

  switch (lifecycleStatus) {
    case 'parsing':
      return '系统正在理解任务意图，并整理目标顺序。'
    case 'running':
      return '当前任务正在推进，系统会持续同步阶段状态与结果。'
    case 'completed':
      return '本轮结果已整理完成，可直接查看任务结论与关键结果。'
    case 'failed':
      return '本次执行未完整结束，系统已保留轨迹与阶段状态。'
    default:
      return '系统已准备就绪，可直接输入任务并开始本轮演示。'
  }
}
