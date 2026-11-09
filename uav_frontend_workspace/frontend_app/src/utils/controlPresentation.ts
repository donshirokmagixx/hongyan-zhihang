import type { MissionEvent, MissionScenario } from '@/types/mission'

interface PresentationSummaryItem {
  label: string
  value: string
  helper: string
}

const hiddenEventPattern =
  /(phase|adapter|bridge|local|fallback|emulator|eval|api\/|replay attached|representative episode|latest run|connected|ue4|pyqt|mission report|catalog|formal poi|mock|results\.npy|traj_eval|planned_path|trajectory|第二阶段|第三阶段|已预留|外部窗口|外部视图|细节视图已同步|接口|调试|脚本|命令行)/i

const phaseLabelMap = {
  route_locked: '路径已锁定',
  monitoring: '执行监测',
  showcase: '演示中',
  planned: '待命',
  ground_ready: '地面就绪',
  takeoff: '起飞阶段',
  climb_to_cruise: '爬升至巡航',
  rl_cruise: '自主巡航',
  goal_reached: '到达目标',
  scripted_landing: '收尾阶段',
  completed: '任务完成',
} as const

function findMetric(
  scenario: MissionScenario,
  matchers: RegExp[],
) {
  return scenario.report.metrics.find((metric) =>
    matchers.some((matcher) => matcher.test(metric.label)),
  )
}

function currentTaskTitle(scenario: MissionScenario) {
  return (
    scenario.parsedMission.tasks.find((task) => task.status === 'active')?.title ??
    scenario.parsedMission.tasks[0]?.title ??
    '待命'
  )
}

function nextTaskTitle(scenario: MissionScenario) {
  return scenario.parsedMission.tasks.find((task) => task.status === 'queued')?.title ?? '等待结果汇总'
}

function buildAstarSummary(scenario: MissionScenario): PresentationSummaryItem[] {
  const durationMetric = findMetric(scenario, [/运行耗时/, /总耗时/, /最新运行耗时/])
  const pathMetric = findMetric(scenario, [/路径长度/, /规划路径长度/, /任务路径/])
  const queueProgress = scenario.report.queueProgress

  return [
    {
      label: '当前任务',
      value: currentTaskTitle(scenario),
      helper: '当前 active 任务',
    },
    {
      label: '下一任务',
      value: nextTaskTitle(scenario),
      helper: '当前任务完成后自动推进',
    },
    {
      label: '队列进度',
      value: queueProgress
        ? `${queueProgress.completedTasks}/${queueProgress.totalTasks}`
        : `${scenario.report.completedTargets}/${Math.max(scenario.parsedMission.tasks.length, 1)}`,
      helper: '已完成任务数',
    },
    {
      label: '结果概览',
      value: pathMetric?.value ?? durationMetric?.value ?? '等待结果',
      helper: scenario.report.success ? '主链结果已写入报告' : '执行结果将同步到报告层',
    },
  ]
}

function buildRlSummary(scenario: MissionScenario): PresentationSummaryItem[] {
  const stepMetric = findMetric(scenario, [/关键响应步数/, /平均成功步数/, /步数/])
  const statusValue = scenario.report.success
    ? '主体任务完成'
    : phaseLabelMap[scenario.runtime.executionPhase]

  return [
    {
      label: '当前任务',
      value: currentTaskTitle(scenario),
      helper: '标准增强演示路线',
    },
    {
      label: '链路定位',
      value: '智能增强演示',
      helper: '不承担当前主闭环执行',
    },
    {
      label: '当前阶段',
      value: statusValue,
      helper: '阶段状态持续回流',
    },
    {
      label: '结果概览',
      value: stepMetric?.value ?? '增强回放',
      helper: scenario.report.success
        ? '主体任务已完成'
        : '用于说明实时响应与动态避障',
    },
  ]
}

function buildSimpleAvoidSummary(scenario: MissionScenario): PresentationSummaryItem[] {
  return [
    {
      label: '展示定位',
      value: '次要 Showcase',
      helper: '作为补充展示入口',
    },
    {
      label: '当前任务',
      value: currentTaskTitle(scenario),
      helper: '补充展示场景',
    },
    {
      label: '摘要结果',
      value: scenario.report.success ? '结果稳定' : '结果已同步',
      helper: '轻量展示摘要',
    },
    {
      label: '展示状态',
      value: scenario.report.success ? '任务完成' : '推进中',
      helper: '补充展示入口',
    },
  ]
}

function buildFallbackEvents(scenario: MissionScenario): MissionEvent[] {
  const fallbackByScenario: Record<MissionScenario['id'], MissionEvent[]> = {
    astar: [
      {
        id: 'astar-summary-1',
        title: '主执行链已就绪',
        detail: '当前主链围绕稳定任务闭环展开，便于讲解语言解析、优先级排序、执行与结果报告。',
        timestamp: '当前',
        severity: 'success',
        status: 'completed',
      },
      {
        id: 'astar-summary-2',
        title: '关键结果已同步',
        detail: '路径结果、任务时长与安全余量已同步到展示层，可直接用于答辩讲解。',
        timestamp: '当前',
        severity: 'info',
        status: 'active',
      },
    ],
    rl: [
      {
        id: 'rl-summary-1',
        title: '标准演示路线已确认',
        detail: '当前 RL Live 围绕中心喷泉草坪至楼顶太阳能板群展开，便于展示短路线增强执行过程。',
        timestamp: '当前',
        severity: 'success',
        status: 'completed',
      },
      {
        id: 'rl-summary-2',
        title: '动态巡航阶段可视化',
        detail: '页面会持续展示起飞、巡航、目标接近与收尾阶段，用于说明实时响应能力。',
        timestamp: '当前',
        severity: 'info',
        status: 'completed',
      },
      {
        id: 'rl-summary-3',
        title: scenario.report.success ? '主体任务结果已记录' : '增强演示结果可回放',
        detail: scenario.report.success
          ? '本次增强演示已完成主体任务，系统已同步目标接近结果与收尾状态。'
          : '即使本次执行未完整结束，系统也会保留当前轨迹与阶段状态，便于继续讲解。',
        timestamp: '当前',
        severity: scenario.report.success ? 'success' : 'info',
        status: 'active',
      },
    ],
    simpleavoid: [
      {
        id: 'simple-summary-1',
        title: '展示结果已同步',
        detail: '浏览器侧已整理轻量结果摘要，便于快速查看展示结果。',
        timestamp: '当前',
        severity: 'success',
        status: 'completed',
      },
      {
        id: 'simple-summary-2',
        title: '补充展示定位清晰',
        detail: '该入口继续作为次级展示内容，不与城市主展示争夺视觉中心。',
        timestamp: '当前',
        severity: 'info',
        status: 'active',
      },
    ],
    hybrid: [
      {
        id: 'hybrid-summary-1',
        title: '未来能力入口',
        detail: '该入口用于说明未来系统能力方向，当前保持展示定位。',
        timestamp: '当前',
        severity: 'info',
        status: 'pending',
      },
    ],
  }

  return fallbackByScenario[scenario.id]
}

function humanizeEventTitle(title: string) {
  const normalized = title.trim()

  if (/ground_ready/i.test(normalized)) return '起飞准备完成'
  if (/takeoff/i.test(normalized)) return '起飞阶段推进'
  if (/climb_to_cruise/i.test(normalized)) return '爬升至巡航高度'
  if (/rl_cruise/i.test(normalized)) return '自主巡航进行中'
  if (/goal_reached/i.test(normalized)) return '已接近目标区域'
  if (/scripted_landing/i.test(normalized)) return '收尾阶段同步中'
  if (/route_locked|路径/i.test(normalized)) return '任务路径已确认'
  if (/monitoring/i.test(normalized)) return '执行监测进行中'
  if (/showcase/i.test(normalized)) return '展示链路已启动'
  if (/mission report/i.test(normalized)) return '结果整理中'
  if (/poi/i.test(normalized)) return '任务目标已确认'

  return normalized
}

function humanizeEventDetail(detail: string) {
  const normalized = detail.replace(/\s+/g, ' ').trim()

  if (!normalized || hiddenEventPattern.test(normalized)) {
    return '系统已记录当前任务状态，并将其同步到展示层与结果报告。'
  }

  return normalized
}

export function buildJudgeControlSummary(scenario: MissionScenario): PresentationSummaryItem[] {
  const summaryBuilders: Record<MissionScenario['id'], () => PresentationSummaryItem[]> = {
    astar: () => buildAstarSummary(scenario),
    rl: () => buildRlSummary(scenario),
    simpleavoid: () => buildSimpleAvoidSummary(scenario),
    hybrid: () => [
      {
        label: '当前阶段',
        value: phaseLabelMap[scenario.runtime.executionPhase],
        helper: '未来能力预览',
      },
      {
        label: '当前任务',
        value: currentTaskTitle(scenario),
        helper: '任务视图',
      },
      {
        label: '展示状态',
        value: '能力预览',
        helper: '维持入口可见',
      },
      {
        label: '当前策略',
        value: scenario.label,
        helper: '面向未来融合能力',
      },
    ],
  }

  return summaryBuilders[scenario.id]()
}

export function buildJudgeControlEvents(scenario: MissionScenario): MissionEvent[] {
  const safeEvents = scenario.events
    .map((event) => ({
      ...event,
      title: humanizeEventTitle(event.title),
      detail: humanizeEventDetail(event.detail),
    }))
    .filter((event) => !hiddenEventPattern.test(`${event.title} ${event.detail}`))
    .slice(0, 4)

  return safeEvents.length ? safeEvents : buildFallbackEvents(scenario)
}
