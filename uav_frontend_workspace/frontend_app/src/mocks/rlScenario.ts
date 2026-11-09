import type { MissionScenario } from '@/types/mission'
import {
  metric,
  report,
  rlGoal,
  sharedBridgeStatus,
  sharedPoints,
} from '@/mocks/sharedMissionData'

export const rlScenario: MissionScenario = {
  id: 'rl',
  label: 'RL Live',
  scene: 'CityEnviron',
  shortSummary:
    '面向短路线城市任务的智能增强演示，突出实时巡航、动态避障与目标接近过程。',
  systemNote:
    'RL Live 用于展示实时响应与智能执行能力，不承担当前系统的稳定主闭环。',
  modeCard: {
    id: 'rl',
    label: 'RL Live',
    eyebrow: '智能增强演示',
    description:
      '围绕标准短路线展示自主巡航、动态避障与目标接近，用于增强说明系统的智能执行能力。',
    badge: '增强链路',
    accent: 'amber',
    availability: 'ready',
    note:
      '推荐作为对比或增强演示使用，重点讲解实时响应、局部避障与目标接近能力。',
    stats: [
      { label: '展示定位', value: '智能增强演示' },
      { label: '标准路线', value: '喷泉草坪 -> 太阳能板群' },
      { label: '展示重点', value: '实时响应' },
    ],
  },
  taskInput: {
    text: '从中心喷泉草坪起飞后前往楼顶太阳能板群，展示 RL 在短路线中的实时巡航、动态避障与目标接近过程。',
    voiceText: '',
    scene: 'CityEnviron',
    constraints: {
      preferStableRoute: false,
      needObstacleAvoidanceDemo: true,
    },
  },
  assistantState: 'planned',
  assistantMessages: [
    {
      id: 'rl-user',
      role: 'user',
      title: '智能增强演示请求',
      body: '需要围绕标准短路线展示实时巡航、动态避障与目标接近过程。',
      timestamp: 'T+00:04',
      tone: 'neutral',
    },
    {
      id: 'rl-agent',
      role: 'agent',
      title: '演示任务已确认',
      body: '系统将围绕中心喷泉草坪至楼顶太阳能板群的标准路线展示 RL 增强执行过程。',
      timestamp: 'T+00:10',
      tone: 'highlight',
    },
  ],
  parsedMission: {
    missionId: 'mission_rl_city_001',
    intent: '城市智能巡航增强演示',
    tasks: [
      {
        id: 'rl-standard-showcase',
        title: '前往楼顶太阳能板群',
        priority: 1,
        poiId: rlGoal.id,
        coord: [rlGoal.coordXyM[0], rlGoal.coordXyM[1], rlGoal.altitudeProfiles.rl],
        reason:
          '该目标距离适中、视觉辨识度高，适合展示 RL 在城市短路线中的实时响应与目标接近能力。',
        status: 'active',
      },
    ],
    clarificationNeeded: false,
    reasoningSummary:
      '中心喷泉草坪至楼顶太阳能板群的短路线更适合展示 RL 的阶段推进、动态避障与目标接近过程。',
    commandHint: '启动 RL Live 后即可查看实时状态、轨迹推进与结果汇总。',
  },
  runtime: {
    missionId: 'mission_rl_city_001',
    strategy: 'rl',
    scene: 'CityEnviron',
    status: 'planned',
    executionPhase: 'planned',
    position: sharedPoints.rlStart,
    velocity: { vxy: 0, vz: 0 },
    yawRate: 0,
    goalDistance: 85.2,
    headingError: 0,
    nearestObstacleM: 0,
    progress: 0.06,
    signal: 'adaptive',
    windowState: {
      ue4: 'optional',
      pyqt: 'optional',
    },
    autoFlowNote: '当前增强演示任务已就绪，可直接启动 RL 城市演示。',
  },
  telemetry: [
    metric('rl-speed', '巡航速度', 'm/s', 0, '0.0', [0, 0, 0, 0, 0], 'amber'),
    metric('rl-yaw', '偏航角速度', 'deg/s', 0, '0.0', [0, 0, 0, 0, 0], 'cyan'),
    metric('rl-goal', '目标距离', 'm', 85.2, '0.0', [85.2, 85.2, 85.2, 85.2, 85.2], 'amber'),
    metric('rl-clearance', '障碍间距', 'm', 0, '0.0', [0, 0, 0, 0, 0], 'slate'),
    metric('rl-progress', '阶段进度', '%', 6, '0', [6, 6, 6, 6, 6], 'cyan'),
  ],
  historyMetrics: [
    {
      label: '展示定位',
      value: '增强演示',
      helper: '不承担当前主闭环执行',
      trend: [1, 1, 1, 1, 1],
    },
    {
      label: '标准路线',
      value: '85.2m',
      helper: '中心喷泉草坪 -> 楼顶太阳能板群',
      trend: [85.2, 85.2, 85.2, 85.2, 85.2],
    },
    {
      label: '执行状态',
      value: '待启动',
      helper: '等待真实增强演示启动',
      trend: [0, 0, 0, 0, 0],
    },
  ],
  route: {
    start: sharedPoints.rlStart,
    goal: sharedPoints.rlGoal,
    live: sharedPoints.rlStart,
    altitudeBand: 90,
    planned: [
      sharedPoints.rlStart,
      { x: 47, y: -26, z: 90 },
      { x: 68, y: -44, z: 90 },
      sharedPoints.rlGoal,
    ],
    actual: [sharedPoints.rlStart],
  },
  events: [
    {
      id: 'rl-e1',
      title: '标准演示路线已确认',
      detail: '当前 RL Live 围绕中心喷泉草坪至楼顶太阳能板群的短路线展开，便于评委理解目标推进过程。',
      timestamp: '当前',
      severity: 'success',
      status: 'completed',
    },
    {
      id: 'rl-e2',
      title: '增强执行链待启动',
      detail: '系统已准备好外部场景、实时状态与结果回流链路，可直接进入 RL 智能增强演示。',
      timestamp: '当前',
      severity: 'info',
      status: 'active',
    },
  ],
  controls: [
    { id: 'rl-open-scene', label: '打开场景', hint: '启动城市演示环境', state: 'secondary' },
    { id: 'rl-start', label: '开始任务', hint: '启动 RL 增强演示', state: 'primary' },
    { id: 'rl-stop', label: '停止任务', hint: '结束当前 RL 演示', state: 'muted' },
    { id: 'rl-reset', label: '重置展示', hint: '恢复当前展示状态', state: 'muted' },
  ],
  bridgeStatus: sharedBridgeStatus,
  report: report({
    missionId: 'report_rl_city_001',
    strategy: 'rl',
    scene: 'CityEnviron',
    success: false,
    durationSec: 0,
    completedTargets: 0,
    failedTargets: 0,
    highlights: [
      '当前页面用于承接真实 RL 增强演示结果。',
      '任务启动后会同步展示实时状态、轨迹推进与结果汇总。',
      '适合用于讲解动态避障、实时响应与目标接近能力。',
    ],
    metrics: [
      { label: '总耗时', value: '未开始', note: '等待真实执行', trend: [0, 0, 0, 0, 0] },
      { label: '主体任务结果', value: '待同步', note: '等待目标推进结果', trend: [0, 0, 0, 0, 0] },
      { label: '最小障碍距离', value: '待同步', note: '等待真实执行结果', trend: [0, 0, 0, 0, 0] },
      { label: '关键响应步数', value: '待同步', note: '等待真实执行结果', trend: [0, 0, 0, 0, 0] },
    ],
    factSummary: [
      { label: '场景', value: 'CityEnviron / 智能增强演示' },
      { label: '策略', value: 'RL Live' },
      { label: '任务状态', value: '等待启动' },
      { label: '展示路线', value: '中心喷泉草坪 -> 楼顶太阳能板群' },
    ],
    llmSummary:
      '当前页面已准备好承接真实 RL 增强演示结果，任务启动后会自动刷新为系统汇报风格总结。',
    nextStep: '启动 RL Live 后可自动回写 Mission Report。',
  }),
}
